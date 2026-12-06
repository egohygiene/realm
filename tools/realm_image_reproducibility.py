#!/usr/bin/env python3
"""Bounded, local same-platform OCI reproducibility canary; publishes no images."""

from __future__ import annotations

import argparse
import datetime as dt
import decimal
import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import signal
import stat
import subprocess
import tarfile
import time
import uuid

from realm_devcontainer import (
    COPY_PATHS, json_bytes, projection_files, read_regular, strict_json, write_bundle,
)
from realm_image_build import build_command

ROOT = Path(__file__).resolve().parents[1]
PLATFORM = "linux/amd64"
MAX_ARCHIVE = 4 * 1024**3
MAX_BLOB = 2 * 1024**3
MAX_EXPANDED = 8 * 1024**3
MAX_MEMBERS = 500000
INDEX = "application/vnd.oci.image.index.v1+json"
MANIFEST = "application/vnd.oci.image.manifest.v1+json"
CONFIG = "application/vnd.oci.image.config.v1+json"
LAYERS = {
    "application/vnd.oci.image.layer.v1.tar",
    "application/vnd.oci.image.layer.v1.tar+gzip",
}
LIMITATIONS = [
    "native-linux-amd64-base-only", "local-unsigned-observations",
    "no-registry-identity-or-publication", "no-producer-authentication",
    "fixture-controls-do-not-qualify-realm-images",
]


class Inconclusive(ValueError):
    """Unsupported or unavailable evidence cannot become a passing comparison."""


def sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def hash_file(path: Path, maximum: int = MAX_ARCHIVE) -> str:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > maximum:
        raise Inconclusive("expected a bounded ordinary file")
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024**2), b""):
            result.update(block)
    return "sha256:" + result.hexdigest()


def safe_path(name: str, *, root: bool = False) -> str:
    if not isinstance(name, str) or len(name) > 4096 or "\x00" in name:
        raise Inconclusive("unsafe archive path")
    while name.startswith("./"):
        name = name[2:]
    name = name.rstrip("/")
    if root and name in ("", "."):
        return "."
    if (
        not name or name.startswith("/") or "\\" in name
        or any(part in ("", ".", "..") for part in name.split("/"))
    ):
        raise Inconclusive("unsafe archive path")
    return name


def timestamp_value(value: object) -> str:
    """Canonicalize decimal spelling without dropping fractional precision."""
    text = str(value)
    if len(text) > 128:
        raise Inconclusive("filesystem timestamp exceeds budget")
    number = decimal.Decimal(text)
    if not number.is_finite() or abs(number.as_tuple().exponent) > 128:
        raise Inconclusive("unsupported filesystem timestamp")
    with decimal.localcontext() as context:
        context.prec = max(28, len(number.as_tuple().digits))
        return format(number.normalize(), "f")


def record_hash(value: object) -> str:
    return sha(json_bytes(value))


def decode(data: bytes) -> dict:
    try:
        return strict_json(data)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise Inconclusive("invalid bounded JSON") from error


def oci_image(path: Path, selected_platform: str) -> dict:
    """Validate descriptor closure, never extract a tar member to the host."""
    archive_hash = hash_file(path)
    blobs: dict[str, tarfile.TarInfo] = {}
    with tarfile.open(path, "r:") as archive:
        for count, member in enumerate(archive, 1):
            if count > MAX_MEMBERS:
                raise Inconclusive("OCI inventory exceeds budget")
            name = safe_path(member.name)
            if member.isdir():
                continue
            if not member.isfile() or member.size > MAX_BLOB or name in blobs:
                raise Inconclusive("unsupported or duplicate OCI member")
            if name not in ("index.json", "oci-layout") and not re.fullmatch(
                r"blobs/sha256/[0-9a-f]{64}", name
            ):
                raise Inconclusive("unexpected OCI member")
            blobs[name] = member

        def read(name: str, limit: int = MAX_BLOB) -> bytes:
            member = blobs.get(name)
            if member is None or member.size > limit:
                raise Inconclusive("missing or oversized OCI member")
            stream = archive.extractfile(member)
            if stream is None:
                raise Inconclusive("unreadable OCI member")
            data = stream.read(limit + 1)
            if len(data) > limit:
                raise Inconclusive("OCI member exceeds budget")
            return data

        if decode(read("oci-layout", 4096)) != {"imageLayoutVersion": "1.0.0"}:
            raise Inconclusive("unsupported OCI layout")
        index_bytes = read("index.json", 1024**2)
        index = decode(index_bytes)
        if index.get("schemaVersion") != 2 or index.get("mediaType", INDEX) != INDEX:
            raise Inconclusive("unsupported OCI index")

        def descriptor(value: dict, media_types: set[str]) -> bytes:
            if (
                not isinstance(value, dict)
                or value.get("mediaType") not in media_types
                or not isinstance(value.get("digest"), str)
                or not re.fullmatch(r"sha256:[0-9a-f]{64}", value["digest"])
                or type(value.get("size")) is not int
                or value["size"] < 0 or value["size"] > MAX_BLOB
                or value.get("urls") or value.get("data")
            ):
                raise Inconclusive("unsupported OCI descriptor")
            data = read("blobs/sha256/" + value["digest"][7:])
            if len(data) != value["size"] or sha(data) != value["digest"]:
                raise Inconclusive("OCI descriptor integrity mismatch")
            return data

        manifests = index.get("manifests")
        if not isinstance(manifests, list) or len(manifests) != 1:
            raise Inconclusive("exactly one image manifest is required")
        manifest_descriptor = manifests[0]
        if not isinstance(manifest_descriptor, dict):
            raise Inconclusive("invalid manifest descriptor")
        selected = manifest_descriptor.get("platform")
        os_name, architecture = selected_platform.split("/")
        if selected is not None and (
            not isinstance(selected, dict) or selected.get("os") != os_name
            or selected.get("architecture") != architecture
            or selected.get("variant")
        ):
            raise Inconclusive("OCI platform differs from selected platform")
        manifest = decode(descriptor(manifest_descriptor, {MANIFEST}))
        if manifest.get("schemaVersion") != 2 or manifest.get("mediaType") != MANIFEST:
            raise Inconclusive("unsupported image manifest")
        config_descriptor = manifest.get("config")
        config = decode(descriptor(config_descriptor, {CONFIG}))
        if (
            config.get("os") != os_name or config.get("architecture") != architecture
            or config.get("variant")
        ):
            raise Inconclusive("image configuration platform mismatch")
        layers = manifest.get("layers")
        if not isinstance(config.get("rootfs"), dict):
            raise Inconclusive("invalid image root filesystem")
        diff_ids = config["rootfs"].get("diff_ids")
        if (
            not isinstance(layers, list) or len(layers) > 256
            or config.get("rootfs", {}).get("type") != "layers"
            or not isinstance(diff_ids, list) or len(diff_ids) != len(layers)
        ):
            raise Inconclusive("unsupported image root filesystem")
        filesystem: dict[str, dict] = {}
        layer_records = []
        expanded = 0
        for number, value in enumerate(layers):
            data = descriptor(value, LAYERS)
            if value["mediaType"].endswith("+gzip"):
                with gzip.GzipFile(fileobj=io.BytesIO(data)) as compressed:
                    raw = compressed.read(MAX_EXPANDED - expanded + 1)
            else:
                raw = data
            expanded += len(raw)
            if expanded > MAX_EXPANDED:
                raise Inconclusive("expanded layers exceed budget")
            diff_id = sha(raw)
            if diff_id != diff_ids[number]:
                raise Inconclusive("uncompressed layer identity mismatch")
            filesystem = apply_layer(filesystem, raw)
            layer_records.append({
                "number": number, "digest": value["digest"], "diff_id": diff_id,
                "bytes": value["size"], "filesystem_sha256": record_hash(
                    filesystem_records(filesystem)
                ),
            })
    return {
        "archive_sha256": archive_hash, "index_sha256": sha(index_bytes),
        "manifest_digest": manifest_descriptor["digest"],
        "config_digest": config_descriptor["digest"], "layers": layer_records,
        "runtime_config_sha256": record_hash({
            key: value for key, value in config.items()
            if key not in ("created", "history", "rootfs")
        }),
        "filesystem_sha256": record_hash(filesystem_records(filesystem)),
        "filesystem": filesystem_records(filesystem),
    }


def apply_layer(lower: dict[str, dict], data: bytes) -> dict[str, dict]:
    """Apply OCI whiteouts first and model regular-file inode aliases in memory."""
    entries: list[tuple[str, tarfile.TarInfo, str | None]] = []
    seen: set[str] = set()
    removed: list[tuple[str, bool]] = []
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as layer:
        for count, item in enumerate(layer, 1):
            if count > MAX_MEMBERS:
                raise Inconclusive("layer inventory exceeds budget")
            name = safe_path(item.name, root=True)
            if name in seen:
                raise Inconclusive("duplicate layer path")
            seen.add(name)
            basename = PurePosixPath(name).name
            parent = str(PurePosixPath(name).parent)
            if basename.startswith(".wh."):
                if not item.isfile() or item.size != 0:
                    raise Inconclusive("unsupported whiteout")
                if basename == ".wh..wh..opq":
                    removed.append((parent, True))
                else:
                    removed.append((safe_path(
                        str(PurePosixPath(parent) / basename[4:])
                    ), False))
                continue
            if item.sparse is not None or not (
                item.isfile() or item.isdir() or item.issym() or item.islnk()
                or item.ischr() or item.isblk() or item.isfifo()
            ):
                raise Inconclusive("unsupported layer entry")
            # Unknown PAX fields could alter metadata; never silently drop them.
            known = {"path", "linkpath", "size", "mtime", "atime", "ctime"}
            if any(
                key not in known and not key.startswith("SCHILY.xattr.")
                for key in item.pax_headers
            ):
                raise Inconclusive("unsupported PAX metadata")
            content = None
            if item.isfile():
                stream = layer.extractfile(item)
                if stream is None:
                    raise Inconclusive("unreadable layer entry")
                digest = hashlib.sha256()
                total = 0
                for block in iter(lambda: stream.read(1024**2), b""):
                    total += len(block)
                    if total > MAX_BLOB:
                        raise Inconclusive("file exceeds budget")
                    digest.update(block)
                if total != item.size:
                    raise Inconclusive("truncated layer file")
                content = "sha256:" + digest.hexdigest()
            entries.append((name, item, content))
    filesystem = dict(lower)
    for target, opaque in removed:
        for name in list(filesystem):
            if (
                (not opaque and name == target)
                or (target == "." and name != ".")
                or name.startswith(target + "/")
            ):
                del filesystem[name]
    for name, item, content in entries:
        # Traversing an existing symlink/non-directory has host-dependent meaning.
        for parent in PurePosixPath(name).parents:
            ancestor = filesystem.get(str(parent))
            if ancestor is not None and ancestor["type"] != "directory":
                raise Inconclusive("layer traverses a non-directory")
        old = filesystem.get(name)
        if old is not None and old["type"] == "directory" and not item.isdir():
            for child in list(filesystem):
                if child.startswith(name + "/"):
                    del filesystem[child]
        if item.islnk():
            target = safe_path(item.linkname)
            inode = filesystem.get(target)
            if inode is None or inode["type"] != "file":
                raise Inconclusive("hardlink target is unavailable or unsupported")
            expected_metadata = (
                item.mode, item.uid, item.gid,
                timestamp_value(item.pax_headers.get("mtime", item.mtime)),
            )
            link_xattrs = dict(sorted(
                (key[13:], sha(value.encode("utf-8", "surrogateescape")))
                for key, value in item.pax_headers.items()
                if key.startswith("SCHILY.xattr.")
            ))
            if expected_metadata != (
                inode["mode"], inode["uid"], inode["gid"], inode["mtime"]
            ) or link_xattrs != inode["xattrs"]:
                raise Inconclusive("hardlink metadata conflicts with its target")
            filesystem[name] = inode
            continue
        kind = (
            "file" if item.isfile() else "directory" if item.isdir()
            else "symlink" if item.issym() else "character" if item.ischr()
            else "block" if item.isblk() else "fifo"
        )
        mtime = timestamp_value(item.pax_headers.get("mtime", item.mtime))
        metadata = {
            "type": kind, "mode": item.mode, "uid": item.uid, "gid": item.gid,
            "mtime": mtime,
            "xattrs": dict(sorted(
                (key[13:], sha(value.encode("utf-8", "surrogateescape")))
                for key, value in item.pax_headers.items()
                if key.startswith("SCHILY.xattr.")
            )),
        }
        if kind == "file":
            metadata |= {"size": item.size, "content_sha256": content}
        if kind == "symlink":
            metadata["link_sha256"] = sha(
                item.linkname.encode("utf-8", "surrogateescape")
            )
        if kind in ("character", "block"):
            metadata |= {"major": item.devmajor, "minor": item.devminor}
        # atime/ctime are transport/runtime bookkeeping, not OCI filesystem mtime.
        filesystem[name] = metadata
    if len(filesystem) > MAX_MEMBERS:
        raise Inconclusive("merged filesystem exceeds inventory budget")
    return filesystem


def filesystem_records(filesystem: dict[str, dict]) -> dict[str, dict]:
    aliases: dict[int, list[str]] = {}
    for name, value in filesystem.items():
        if value["type"] == "file":
            aliases.setdefault(id(value), []).append(name)
    return {
        name: value | (
            {"hardlinks": sorted(aliases[id(value)])}
            if value["type"] == "file" and len(aliases[id(value)]) > 1 else {}
        )
        for name, value in sorted(filesystem.items())
    }


def compare(left: Path, right: Path, selected_platform: str = PLATFORM) -> dict:
    images = [oci_image(path, selected_platform) for path in (left, right)]
    first, second = images
    differences = []
    for name in sorted(set(first["filesystem"]) | set(second["filesystem"])):
        a, b = first["filesystem"].get(name), second["filesystem"].get(name)
        if a != b:
            fields = sorted(
                key for key in set(a or {}) | set(b or {})
                if (a or {}).get(key) != (b or {}).get(key)
            )
            categories = []
            for field in fields:
                category = {
                    "mtime": "timestamps", "uid": "uid-gid", "gid": "uid-gid",
                    "content_sha256": "content-download-drift-generated-ids-or-path-prefix",
                    "hardlinks": "hardlink-topology",
                }.get(field, "filesystem-metadata")
                if category not in categories:
                    categories.append(category)
            differences.append({
                "path": name, "fields": fields, "possible_causes": categories,
                "left_sha256": record_hash(a), "right_sha256": record_hash(b),
            })
    same_filesystem = not differences
    same_runtime = first["runtime_config_sha256"] == second["runtime_config_sha256"]
    same_manifest = first["manifest_digest"] == second["manifest_digest"]
    return {
        "contract": "realm.image-reproducibility/v1", "platform": selected_platform,
        "status": "pass" if same_filesystem and same_runtime and same_manifest else "fail",
        "comparisons": {
            "oci_index": first["index_sha256"] == second["index_sha256"],
            "oci_manifest": same_manifest,
            "oci_config": first["config_digest"] == second["config_digest"],
            "compressed_layers": [x["digest"] for x in first["layers"]]
            == [x["digest"] for x in second["layers"]],
            "uncompressed_layers": [x["diff_id"] for x in first["layers"]]
            == [x["diff_id"] for x in second["layers"]],
            "normalized_filesystem": same_filesystem,
            "runtime_configuration": same_runtime,
            "raw_archive_bytes": first["archive_sha256"] == second["archive_sha256"],
        },
        "images": [
            {key: value for key, value in image.items() if key != "filesystem"}
            for image in images
        ],
        "differences": differences[:1000],
        "difference_count": len(differences),
        "oci_difference_possible_causes": [] if same_manifest else [
            "timestamps", "archive-order", "toolchain-build-metadata",
            "download-drift", "generated-ids",
        ],
        "difference_limit": 1000,
        "diagnostic_policy": "paths-fields-and-hashes-only-no-file-content",
        "axes": {
            "reproducibility": "pass" if same_filesystem and same_runtime
            and same_manifest else "fail",
            "vulnerability_sbom": "unverified", "runtime_isolation_smoke": "unverified",
        },
        "limitations": LIMITATIONS,
    }


def git_config_diagnostic(paths: list[Path]) -> dict:
    """Diagnose unique-key ordering without exposing config or credential values."""
    observations = []
    for path in paths:
        selected = None
        with tarfile.open(path, "r:") as archive:
            index = decode(archive.extractfile("index.json").read())
            manifest = decode(archive.extractfile(
                "blobs/sha256/" + index["manifests"][0]["digest"][7:]
            ).read())
            for descriptor in manifest["layers"]:
                payload = archive.extractfile(
                    "blobs/sha256/" + descriptor["digest"][7:]
                ).read()
                if descriptor["mediaType"].endswith("+gzip"):
                    payload = gzip.decompress(payload)
                with tarfile.open(fileobj=io.BytesIO(payload), mode="r:") as layer:
                    for item in layer:
                        name = safe_path(item.name, root=True)
                        if name == "etc/.wh.gitconfig":
                            selected = None
                        if name == "etc/gitconfig":
                            if not item.isfile() or item.size > 65536:
                                raise Inconclusive("gitconfig diagnostic requires a small regular file")
                            selected = layer.extractfile(item).read()
        if selected is None:
            raise Inconclusive("gitconfig diagnostic input missing")
        parsed = subprocess.check_output(
            ["git", "config", "--file", "-", "--null", "--list"],
            input=selected, timeout=30,
        )
        pairs = [
            tuple(entry.split(b"\n", 1)) for entry in parsed.split(b"\0") if entry
        ]
        if any(len(pair) != 2 for pair in pairs):
            raise Inconclusive("gitconfig diagnostic parsing unavailable")
        keys = [key for key, _ in pairs]
        observations.append({
            "unique_keys": len(set(keys)) == len(keys),
            "ordered_entries_sha256": sha(parsed),
            "sorted_entries_sha256": sha(b"\0".join(
                key + b"\n" + value for key, value in sorted(pairs)
            )),
            "safe_lfs_key_order": [
                key.decode() for key in keys if key in (
                    b"filter.lfs.clean", b"filter.lfs.smudge",
                    b"filter.lfs.process", b"filter.lfs.required",
                )
            ],
            "value_policy": "values-never-output-only-entire-entry-hashes",
        })
    return {
        "path": "etc/gitconfig", "observations": observations,
        "unique_key_order_only": all(item["unique_keys"] for item in observations)
        and observations[0]["sorted_entries_sha256"] == observations[1]["sorted_entries_sha256"]
        and observations[0]["ordered_entries_sha256"] != observations[1]["ordered_entries_sha256"],
    }


def fixture_image(path: Path, timestamp: int) -> None:
    """Synthetic OCI image with the deliberate defect in filesystem mtime."""
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as archive:
        entry = tarfile.TarInfo("build-stamp")
        data = b"same payload\n"
        entry.size, entry.mtime, entry.mode = len(data), timestamp, 0o644
        archive.addfile(entry, io.BytesIO(data))
    layer = stream.getvalue()
    config = json_bytes({
        "architecture": "amd64", "os": "linux", "config": {},
        "rootfs": {"type": "layers", "diff_ids": [sha(layer)]},
    })
    def desc(data: bytes, media_type: str) -> dict:
        return {"mediaType": media_type, "digest": sha(data), "size": len(data)}
    manifest = json_bytes({
        "schemaVersion": 2, "mediaType": MANIFEST,
        "config": desc(config, CONFIG), "layers": [desc(layer, next(
            media_type for media_type in LAYERS if not media_type.endswith("+gzip")
        ))],
    })
    index = json_bytes({
        "schemaVersion": 2, "mediaType": INDEX,
        "manifests": [desc(manifest, MANIFEST) | {
            "platform": {"os": "linux", "architecture": "amd64"}
        }],
    })
    with tarfile.open(path, "w") as archive:
        for name, data in [
            ("oci-layout", json_bytes({"imageLayoutVersion": "1.0.0"})),
            ("index.json", index),
            *[("blobs/sha256/" + sha(data)[7:], data)
              for data in (config, layer, manifest)],
        ]:
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode, entry.mtime = len(data), 0o644, 0
            archive.addfile(entry, io.BytesIO(data))


def controls(directory: Path) -> dict:
    directory.mkdir(exist_ok=False)
    for name, epoch in (("negative-a", 1), ("negative-b", 2),
                        ("repaired-a", 1), ("repaired-b", 1)):
        fixture_image(directory / (name + ".oci.tar"), epoch)
    negative = compare(directory / "negative-a.oci.tar", directory / "negative-b.oci.tar")
    repaired = compare(directory / "repaired-a.oci.tar", directory / "repaired-b.oci.tar")
    if (
        negative["status"] != "fail" or negative["difference_count"] != 1
        or negative["differences"][0]["fields"] != ["mtime"]
        or repaired["status"] != "pass"
    ):
        raise Inconclusive("negative/repaired comparator controls did not behave as required")
    result = {
        "subject": "synthetic-comparator-controls-not-realm-image-builds",
        "status": "pass", "negative": negative, "repaired": repaired,
        "repair": "Use the same SOURCE_DATE_EPOCH for build-stamp mtime in both inputs.",
    }
    (directory / "controls.json").write_bytes(json_bytes(result))
    return result


def execute(command: list[str], directory: Path, name: str, timeout: int = 120) -> bytes:
    """Keep local logs private and terminate the owned CLI process group on deadline."""
    log = directory / (name + ".log")
    environment = {
        key: value for key, value in os.environ.items()
        if not key.startswith(("DOCKER_", "BUILDX_", "BUILDKIT_"))
    } | {
        "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8", "TZ": "Etc/UTC",
        "BUILDX_NO_DEFAULT_ATTESTATIONS": "1",
        "DOCKER_HOST": "unix:///var/run/docker.sock",
        "DOCKER_CONFIG": str(directory / "docker-config"),
        "BUILDX_CONFIG": str(directory / "buildx-config"),
    }
    with log.open("xb") as stream:
        os.chmod(log, 0o600)
        process = subprocess.Popen(
            command, stdout=stream, stderr=subprocess.STDOUT, start_new_session=True,
            env=environment,
        )
        try:
            code = process.wait(timeout=timeout)
        except BaseException:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
            raise
    if code:
        raise Inconclusive("command failed; inspect local " + log.name)
    if log.stat().st_size > MAX_BLOB:
        raise Inconclusive("command log exceeds budget")
    return log.read_bytes()


def canary(args: argparse.Namespace) -> dict:
    if not re.fullmatch(r"[0-9a-f]{40}", args.source_revision):
        raise Inconclusive("source revision must be a full Git commit")
    if not re.fullmatch(r"moby/buildkit(?:[:][A-Za-z0-9._-]+)?@sha256:[0-9a-f]{64}",
                        args.builder_image):
        raise Inconclusive("builder must be a digest-pinned moby/buildkit image")
    if platform.system() != "Linux" or platform.machine() not in ("x86_64", "amd64"):
        raise Inconclusive("only native Linux AMD64 canary execution is implemented")
    args.output.mkdir(exist_ok=False)
    os.chmod(args.output, 0o700)
    result = {
        "contract": "realm.image-reproducibility/v1", "status": "inconclusive",
        "platform": PLATFORM, "runs": [], "limitations": LIMITATIONS,
        "axes": {"reproducibility": "inconclusive", "vulnerability_sbom": "unverified",
                 "runtime_isolation_smoke": "unverified"},
    }
    try:
        source = args.source_root.resolve()
        if source != ROOT:
            raise Inconclusive("run the producer from the selected source checkout")
        (args.output / "docker-config").mkdir()
        (args.output / "buildx-config").mkdir()
        files = projection_files(source, "base", PLATFORM)
        # Bind the exact bounded graph and producer to the selected immutable source.
        frozen_inputs = decode(files["projection.v1.json"].data)["inputs"]
        source_paths = set(frozen_inputs)
        source_paths |= {
            "tools/realm_image_reproducibility.py", "tools/realm_image_build.py",
            "tools/realm_devcontainer.py", "tools/realm_profiles.py",
            "tools/realm_apt_packages.py",
        }
        for name in sorted(source_paths):
            expected = subprocess.check_output(
                ["git", "-C", str(source), "show", args.source_revision + ":" + name],
                timeout=30,
            )
            item = read_regular(source, name)
            role = subprocess.check_output(
                ["git", "-C", str(source), "ls-tree", args.source_revision, "--", name],
                timeout=30,
            ).split(b" ", 1)[0]
            if item.data != expected or role != (
                b"100755" if item.mode == 0o755 else b"100644"
            ):
                raise Inconclusive("source input or executable role differs from commit: " + name)
            frozen = frozen_inputs.get(name)
            if frozen is not None and (
                frozen["sha256"] != sha(expected)[7:]
                or frozen["mode"] != ("0755" if role == b"100755" else "0644")
            ):
                raise Inconclusive("frozen projection input differs from selected commit")
            projected_file = files.get(name)
            if projected_file is not None and (
                projected_file.data != expected or projected_file.mode != item.mode
            ):
                raise Inconclusive("frozen build context differs from selected commit")
        epoch = int(subprocess.check_output(
            ["git", "-C", str(source), "show", "-s", "--format=%ct", args.source_revision],
            timeout=30,
        ))
        lock_name = "images/base/packages/locks/debian-trixie-amd64.lock.json"
        context_files = {name: files[name] for name in (*COPY_PATHS, lock_name)}
        context_records = {
            name: {"sha256": sha(value.data), "mode": value.mode}
            for name, value in sorted(context_files.items())
        }
        result["inputs"] = {
            "repository": "egohygiene/realm", "source_revision": args.source_revision,
            "producer_sha256": sha(read_regular(ROOT, "tools/realm_image_reproducibility.py").data),
            "context_sha256": record_hash(context_records), "context": context_records,
            "resolved_profile_sha256": sha(files["resolved-profile.v1.json"].data),
            "builder_image": args.builder_image,
            "source_date_epoch": epoch, "epoch_policy": "selected-Git-commit-committer-time",
            "build_args": {"IMAGE_REVISION": args.source_revision,
                           "IMAGE_VERSION": "0.0.0-dev", "SOURCE_DATE_EPOCH": str(epoch),
                           "IMAGE_CREATED": dt.datetime.fromtimestamp(
                               epoch, dt.timezone.utc
                           ).isoformat(timespec="seconds").replace("+00:00", "Z")},
            "environment": {"LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TZ": "Etc/UTC"},
            "network": "pinned-base-frontend-and-signed-Debian-snapshots",
            "docker_endpoint": "local-unix-socket",
            "docker_configuration": "empty-isolated-no-inherited-docker-or-buildkit-selectors",
            "transport_proxy_present": any(
                key.lower() in ("http_proxy", "https_proxy", "all_proxy")
                for key in os.environ
            ),
            "cache": "two-new-docker-container-builders-no-cache-no-import-or-export",
            "attestations": "disabled-for-output-content-comparison",
            "export_timestamp_policy": "BuildKit-rewrite-timestamp=true-clamps-to-SOURCE_DATE_EPOCH",
        }
        result["controls"] = controls(args.output / "controls")["status"]
        result["tools"] = {}
        for name, command in [
            ("docker", ["docker", "version", "--format", "{{json .}}"]),
            ("buildx", ["docker", "buildx", "version"]),
            ("daemon", ["docker", "info", "--format", "{{json .}}"]),
        ]:
            data = execute(command, args.output, name)
            result["tools"][name + "_output_sha256"] = sha(data)
            if name == "daemon":
                info = decode(data)
                if info.get("OSType") != "linux" or info.get("Architecture") not in (
                    "x86_64", "amd64"
                ):
                    raise Inconclusive("Docker daemon is not native Linux AMD64")
            elif name == "docker":
                version = decode(data)
                result["tools"]["docker_client_version"] = version.get("Client", {}).get("Version")
                result["tools"]["docker_server_version"] = version.get("Server", {}).get("Version")
                for component in ("Client", "Server"):
                    details = version.get(component)
                    if not isinstance(details, dict) or not all(
                        isinstance(details.get(field), str) and details[field]
                        for field in ("Version", "GitCommit", "Os", "Arch")
                    ):
                        raise Inconclusive("complete Docker toolchain identity is unavailable")
                    result["tools"]["docker_" + component.lower() + "_git_commit"] = details["GitCommit"]
            else:
                result["tools"]["buildx_version"] = data.decode().strip()[:256]
        for number in (1, 2):
            builder = "realm-repro-" + uuid.uuid4().hex
            context = args.output / ("context-" + str(number))
            write_bundle(context, context_files)
            for directory, _, filenames in os.walk(context):
                for filename in filenames:
                    os.utime(Path(directory) / filename, (epoch, epoch))
                os.utime(directory, (epoch, epoch))
            run_record = {"number": number, "builder": builder, "status": "inconclusive"}
            result["runs"].append(run_record)
            created = False
            try:
                execute([
                    "docker", "buildx", "create", "--name", builder,
                    "--driver", "docker-container", "--driver-opt",
                    "image=" + args.builder_image,
                ], args.output, "create-" + str(number))
                created = True
                details = execute(
                    ["docker", "buildx", "inspect", builder, "--bootstrap"],
                    args.output, "builder-" + str(number), 300,
                ).decode()
                version = re.findall(r"BuildKit version:\s*(\S+)", details)
                if len(version) != 1:
                    raise Inconclusive("BuildKit version is unavailable")
                run_record["buildkit_version"] = version[0]
                image_path = args.output / ("build-" + str(number) + ".oci.tar")
                command = build_command(
                    context=context, architecture="amd64", revision=args.source_revision,
                    version="0.0.0-dev", builder=builder, output=image_path, epoch=epoch,
                )
                started = time.monotonic()
                execute(command, args.output, "build-" + str(number), args.build_timeout)
                run_record |= {
                    "status": "built", "seconds": round(time.monotonic() - started, 3),
                    "archive_sha256": hash_file(image_path),
                }
            finally:
                if created:
                    execute(["docker", "buildx", "rm", builder],
                            args.output, "cleanup-" + str(number))
        if len({run["buildkit_version"] for run in result["runs"]}) != 1:
            raise Inconclusive("independent builders have different BuildKit versions")
        comparison = compare(args.output / "build-1.oci.tar", args.output / "build-2.oci.tar")
        result |= comparison
        try:
            result["git_config_diagnostic"] = git_config_diagnostic([
                args.output / "build-1.oci.tar", args.output / "build-2.oci.tar"
            ])
        except (ValueError, OSError, subprocess.SubprocessError, tarfile.TarError):
            result["git_config_diagnostic"] = {"status": "inconclusive"}
        if sha(read_regular(ROOT, "tools/realm_image_reproducibility.py").data) != (
            result["inputs"]["producer_sha256"]
        ):
            raise Inconclusive("producer changed during capture")
        result["observed_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    except (
        ValueError, OSError, subprocess.SubprocessError, tarfile.TarError,
        TypeError, KeyError, AttributeError, IndexError, decimal.InvalidOperation,
    ) as error:
        result["status"] = "inconclusive"
        result["axes"]["reproducibility"] = "inconclusive"
        result["diagnostic"] = type(error).__name__ + ": canary incomplete; inspect private local logs"
    finally:
        (args.output / "reproducibility.json").write_bytes(json_bytes(result))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    comparator = commands.add_parser("compare", help="Compare two local OCI exports.")
    comparator.add_argument("--left", required=True, type=Path)
    comparator.add_argument("--right", required=True, type=Path)
    comparator.add_argument("--platform", default=PLATFORM, choices=(PLATFORM,))
    control = commands.add_parser("controls", help="Run synthetic negative/repaired controls.")
    control.add_argument("--output", required=True, type=Path)
    build = commands.add_parser("canary", help="Explicitly build the selected base image twice.")
    build.add_argument("--source-root", type=Path, default=ROOT)
    build.add_argument("--source-revision", required=True)
    build.add_argument("--builder-image", required=True)
    build.add_argument("--output", required=True, type=Path)
    build.add_argument("--build-timeout", type=int, default=1800, choices=range(60, 3601))
    args = parser.parse_args()
    if args.command == "canary":
        def cancelled(_signal: int, _frame: object) -> None:
            raise Inconclusive("canary cancelled")
        signal.signal(signal.SIGTERM, cancelled)
    try:
        if args.command == "compare":
            result = compare(args.left, args.right, args.platform)
        elif args.command == "controls":
            result = controls(args.output)
        else:
            result = canary(args)
    except (
        ValueError, OSError, subprocess.SubprocessError, tarfile.TarError,
        TypeError, KeyError, AttributeError, IndexError, decimal.InvalidOperation,
    ) as error:
        result = {
            "contract": "realm.image-reproducibility/v1", "status": "inconclusive",
            "platform": PLATFORM,
            "axes": {"reproducibility": "inconclusive", "vulnerability_sbom": "unverified",
                     "runtime_isolation_smoke": "unverified"},
            "diagnostic": type(error).__name__ + ": comparison unavailable or unsupported; inspect inputs locally",
        }
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    return {"pass": 0, "fail": 1}.get(result["status"], 2)


if __name__ == "__main__":
    raise SystemExit(main())
