#!/usr/bin/env python3
# Copyright 2026 Ego Hygiene
# SPDX-License-Identifier: MIT
"""Plan or explicitly run a bounded, source-labeled local Docker/Podman canary.

No image is pulled or built, no host directory is mounted, and no service is
exposed. Local image/label checks do not establish registry provenance or a
whole-profile support verdict. Cleanup requires this run's exact ownership.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
IMAGE = re.compile(r"(?:[a-z0-9][a-z0-9./:_-]{0,255}@)?sha256:[0-9a-f]{64}")
IDENTIFIER = re.compile(r"[0-9a-f]{64}")
LABEL = "io.egohygiene.realm.oci-canary"
SCRIPT = '''set -eu
canary_uid=$(id -u)
test "$canary_uid" != 0
test -x /bin/bash
test -d /tmp
: > /tmp/realm-canary-write
rm /tmp/realm-canary-write
printf '{"uid":%s,"os":"%s","architecture":"%s","bash_available":true,"temporary_write":true}\\n' "$canary_uid" "$(uname -s)" "$(uname -m)"
'''


class CanaryError(ValueError):
    pass


def require(value, code):
    if not value:
        raise CanaryError(code)


def image_id(value):
    require(isinstance(value, str), "IMAGE_ID_UNAVAILABLE")
    value = value.removeprefix("sha256:")
    require(IDENTIFIER.fullmatch(value), "IMAGE_ID_INVALID")
    return "sha256:" + value


def architecture(value):
    return {"amd64": "amd64", "x86_64": "amd64", "arm64": "arm64", "aarch64": "arm64"}.get(value)


def command(arguments, timeout=20):
    require(os.name == "posix", "POSIX_CAPTURE_UNAVAILABLE")
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen(arguments, stdin=subprocess.DEVNULL, stdout=output,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        deadline = time.monotonic() + timeout
        try:
            while process.poll() is None:
                require(time.monotonic() < deadline, "ENGINE_DEADLINE")
                require(os.fstat(output.fileno()).st_size <= 1024 * 1024, "ENGINE_OUTPUT_LIMIT")
                time.sleep(0.02)
            require(os.fstat(output.fileno()).st_size <= 1024 * 1024, "ENGINE_OUTPUT_LIMIT")
            require(process.returncode == 0, "ENGINE_OPERATION_FAILED")
            output.seek(0)
            return output.read().decode("utf-8")
        finally:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=5)


def object_result(raw):
    value = json.loads(raw)
    if isinstance(value, list):
        require(len(value) == 1, "ENGINE_INSPECTION_COUNT")
        value = value[0]
    require(isinstance(value, dict), "ENGINE_INSPECTION_SHAPE")
    return value


def plan(engine, image, platform, revision):
    require(engine in ("docker", "podman"), "ENGINE_UNSUPPORTED")
    require(isinstance(image, str) and IMAGE.fullmatch(image), "IMMUTABLE_IMAGE_REQUIRED")
    require(platform in ("linux/amd64", "linux/arm64"), "PLATFORM_UNSUPPORTED")
    require(isinstance(revision, str) and re.fullmatch(r"[0-9a-f]{40}", revision), "SOURCE_REVISION_REQUIRED")
    return {"schema": "realm.oci-canary-plan/v1", "engine": engine, "image": image,
            "platform": platform, "source_revision": revision,
            "effects": ["explicit temporary local container", "ownership-checked cleanup"],
            "pull": "never", "network": "none", "host_mounts": [], "root_filesystem": "read-only",
            "ordinary_user_required": True, "source_binding": "image-label-check-not-provenance",
            "script_sha256": hashlib.sha256(SCRIPT.encode()).hexdigest()}


def owned(record, identifier, name, nonce, expected_image):
    require(isinstance(record.get("Id"), str) and isinstance(record.get("Name"), str), "CONTAINER_IDENTITY_UNAVAILABLE")
    require(record.get("Id", "").removeprefix("sha256:") == identifier, "CONTAINER_ID_MISMATCH")
    observed_name = record.get("Name", "").removeprefix("/")
    require(observed_name == name, "CONTAINER_NAME_MISMATCH")
    require(image_id(record.get("Image")) == expected_image, "CONTAINER_IMAGE_MISMATCH")
    require(record.get("Config", {}).get("Labels", {}).get(LABEL) == nonce, "CONTAINER_OWNER_MISMATCH")


def runtime_policy(record):
    require(all(mount.get("Type") == "tmpfs" and mount.get("Destination") == "/tmp"
                for mount in record.get("Mounts", [])), "HOST_MOUNT_REFUSED")
    host = record.get("HostConfig", {})
    require(host.get("NetworkMode") == "none" and host.get("ReadonlyRootfs") is True
            and host.get("Privileged") is not True and "ALL" in host.get("CapDrop", [])
            and any(item in ("no-new-privileges", "no-new-privileges:true") for item in host.get("SecurityOpt", [])),
            "CONTAINER_BOUNDARY_MISMATCH")


def run(selection, *, execute=False, runner=command, source_root=ROOT):
    report = {"schema": "realm.oci-canary-report/v1", "status": "planned", "selection": selection,
              "qualification": "bounded-local-canary-only", "publication_authorized": False,
              "registry_provenance": "not-established", "cleanup": "not-required"}
    if not execute:
        return report
    engine = selection["engine"]
    name, nonce = "realm-oci-canary-" + uuid.uuid4().hex, uuid.uuid4().hex
    identifier = None
    expected_image = None
    creation_attempted = False
    try:
        # Source labels and clean caller source are explicit checks, not inferred attestation.
        revision = runner(["git", "-C", str(source_root), "rev-parse", "HEAD"]).strip()
        require(revision == selection["source_revision"], "SOURCE_REVISION_MISMATCH")
        require(not runner(["git", "-C", str(source_root), "status", "--porcelain"]).strip(), "SOURCE_DIRTY")
        version = runner([engine, "--version"]).strip()
        require(len(version) <= 256 and "\n" not in version, "ENGINE_VERSION_INVALID")
        report["client_version"] = version
        info = object_result(runner([engine, "info", "--format", "json" if engine == "podman" else "{{json .}}"] ))
        host = info.get("host", {}) if engine == "podman" else info
        host_architecture = architecture(host.get("arch") if engine == "podman" else host.get("Architecture"))
        require(host_architecture is not None, "ENGINE_ARCHITECTURE_UNAVAILABLE")
        image = object_result(runner([engine, "image", "inspect", selection["image"]]))
        expected_image = image_id(image.get("Id"))
        if selection["image"].startswith("sha256:"):
            require(expected_image == selection["image"], "LOCAL_IMAGE_ID_MISMATCH")
        else:
            require(selection["image"] in image.get("RepoDigests", []), "REGISTRY_REFERENCE_UNAVAILABLE_LOCALLY")
        require(image.get("Os") == "linux" and architecture(image.get("Architecture")) == selection["platform"].split("/")[1],
                "IMAGE_PLATFORM_MISMATCH")
        config = image.get("Config", {})
        require(not config.get("Volumes"), "IMAGE_VOLUMES_REFUSED")
        user = config.get("User")
        user_name = user.partition(":")[0] if isinstance(user, str) else ""
        require(user_name and user_name != "root" and
                (not user_name.isdecimal() or int(user_name) > 0), "ORDINARY_IMAGE_USER_REQUIRED")
        require(config.get("Labels", {}).get("org.opencontainers.image.revision") == revision,
                "IMAGE_SOURCE_LABEL_MISMATCH")
        report["local_config_id"] = expected_image
        report["execution_relation"] = "native" if host_architecture == selection["platform"].split("/")[1] else "emulated-or-cross-architecture"
        arguments = [engine, "create", "--pull=never", "--name", name, "--label", LABEL + "=" + nonce,
                     "--network", "none", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                     "--tmpfs", "/tmp:rw,nosuid,nodev,size=16777216", "--platform", selection["platform"],
                     "--entrypoint", "/bin/sh", selection["image"], "-c", SCRIPT]
        creation_attempted = True
        identifier = runner(arguments).strip().removeprefix("sha256:")
        require(IDENTIFIER.fullmatch(identifier), "CREATION_ID_UNAVAILABLE")
        record = object_result(runner([engine, "inspect", identifier]))
        owned(record, identifier, name, nonce, expected_image)
        runtime_policy(record)
        observed = object_result(runner([engine, "start", "--attach", identifier], timeout=30))
        require(set(observed) == {"uid", "os", "architecture", "bash_available", "temporary_write"}
                and type(observed["uid"]) is int and observed["uid"] > 0 and observed["os"] == "Linux"
                and architecture(observed["architecture"]) == selection["platform"].split("/")[1]
                and observed["bash_available"] is True and observed["temporary_write"] is True,
                "CANARY_OBSERVATION_INVALID")
        report.update(status="passed", observations=observed)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError) as error:
        report["status"] = "unavailable"
        report["diagnostic"] = str(error) if isinstance(error, CanaryError) else "ENGINE_OR_SOURCE_UNAVAILABLE"
    finally:
        if identifier is not None:
            try:
                require(IDENTIFIER.fullmatch(identifier), "CREATION_ID_UNAVAILABLE")
                record = object_result(runner([engine, "inspect", identifier], timeout=10))
                owned(record, identifier, name, nonce, expected_image)
                runner([engine, "rm", "--force", identifier], timeout=10)
                report["cleanup"] = "removed-owned-container"
            except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError):
                report["status"] = "unavailable"
                report["cleanup"] = "ownership-or-cleanup-unavailable; inspect-selected-run-manually"
                report["recovery_container_name"] = name
        elif creation_attempted:
            # Creation may have succeeded even when its stdout/transport was lost.
            report["cleanup"] = "creation-not-confirmed; inspect-selected-run-manually"
            report["recovery_container_name"] = name
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("docker", "podman"), required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--platform", choices=("linux/amd64", "linux/arm64"), required=True)
    parser.add_argument("--source-revision", required=True)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    try:
        selection = plan(args.engine, args.image, args.platform, args.source_revision)
        result = run(selection, execute=args.execute)
    except (ValueError, TypeError):
        print(json.dumps({"schema": "realm.oci-canary-report/v1", "status": "unavailable", "diagnostic": "SELECTION_INVALID"}))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 2 if result["status"] == "unavailable" else 0


if __name__ == "__main__":
    raise SystemExit(main())
