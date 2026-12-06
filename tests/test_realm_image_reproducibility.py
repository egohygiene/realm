"""Semantic OCI comparison controls; synthetic fixtures are not image-build proof."""

import argparse
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import realm_image_build as builder
import realm_image_reproducibility as repro


def layer(entries):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for name, options in entries:
            entry = tarfile.TarInfo(name)
            data = options.get("data", b"")
            entry.size = len(data)
            entry.mode, entry.uid, entry.gid = 0o644, 0, 0
            for key, value in options.items():
                if key != "data":
                    setattr(entry, key, value)
            archive.addfile(entry, io.BytesIO(data) if entry.isfile() else None)
    return output.getvalue()


def rewrite_oci(path, transform):
    """Repack fixtures to test container order independent of image descriptors."""
    with tarfile.open(path, "r:") as archive:
        members = [(item, archive.extractfile(item).read()) for item in archive]
    members = transform(members)
    with tarfile.open(path, "w") as archive:
        for item, data in members:
            item.size = len(data)
            archive.addfile(item, io.BytesIO(data))


class ImageBuildTests(unittest.TestCase):
    def test_normal_adapter_preserves_base_build_behavior(self):
        command = builder.build_command(
            context=Path("/source"), architecture="arm64", revision="local",
            version="0.0.0-dev", image="realm-base:test",
        )
        self.assertEqual(command[:2], ["docker", "build"])
        self.assertIn("linux/arm64", command)
        self.assertIn("--pull", command)
        self.assertIn("realm-base:test", command)
        self.assertNotIn("--no-cache", command)
        self.assertEqual(command[-1], "/source")

    def test_verification_uses_same_recipe_without_image_load_or_push(self):
        command = builder.build_command(
            context=Path("/source"), architecture="amd64", revision="a" * 40,
            version="0.0.0-dev", builder="owned-builder",
            output=Path("/evidence/image.tar"), epoch=1,
        )
        self.assertEqual(command[:3], ["docker", "buildx", "build"])
        for value in (
            "--no-cache", "--pull", "--provenance=false", "--sbom=false",
            "type=oci,dest=/evidence/image.tar,rewrite-timestamp=true",
            "/source/images/base/Dockerfile", "SOURCE_DATE_EPOCH=1",
            "IMAGE_CREATED=1970-01-01T00:00:01Z",
        ):
            self.assertIn(value, command)
        self.assertFalse(set(command) & {"--tag", "--push", "--load", "--cache-to", "--cache-from"})

    def test_verification_requires_explicit_builder_epoch_and_output(self):
        for options in ({"builder": "builder"}, {"epoch": 1},
                        {"output": Path("/evidence/image.tar")}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                builder.build_command(
                    context=Path("/source"), architecture="amd64",
                    revision="a" * 40, version="0.0.0-dev", **options,
                )


class LayerTests(unittest.TestCase):
    def test_timestamp_and_ownership_are_not_normalized_away(self):
        first = repro.apply_layer({}, layer([("file", {"data": b"payload", "mtime": 1})]))
        second = repro.apply_layer({}, layer([
            ("file", {"data": b"payload", "mtime": 2, "uid": 1000, "gid": 1001})
        ]))
        self.assertEqual(first["file"]["content_sha256"], second["file"]["content_sha256"])
        self.assertNotEqual(first["file"]["mtime"], second["file"]["mtime"])
        self.assertNotEqual(first["file"]["uid"], second["file"]["uid"])
        self.assertNotEqual(first["file"]["gid"], second["file"]["gid"])

    def test_pax_fractional_mtime_and_xattrs_are_preserved(self):
        value = repro.apply_layer({}, layer([("file", {
            "data": b"payload", "pax_headers": {
                "mtime": "1.000000001", "SCHILY.xattr.security.capability": "capability",
            },
        })]))
        self.assertEqual(value["file"]["mtime"], "1.000000001")
        self.assertEqual(value["file"]["xattrs"], {
            "security.capability": repro.sha(b"capability")
        })

    def test_decimal_timestamp_precision_is_not_rounded_by_decimal_context(self):
        left = "1.000000000000000000000000000000000000001"
        right = "1.000000000000000000000000000000000000002"
        self.assertNotEqual(repro.timestamp_value(left), repro.timestamp_value(right))
        self.assertEqual(repro.timestamp_value("1000.000"), "1000")
        for value in ("NaN", "Infinity", "1e99999"):
            with self.subTest(value=value), self.assertRaises(repro.Inconclusive):
                repro.timestamp_value(value)

    def test_hardlink_metadata_conflict_is_inconclusive(self):
        for change in ({"uid": 1000}, {"pax_headers": {
            "SCHILY.xattr.security.capability": "different"
        }}):
            with self.subTest(change=change), self.assertRaises(repro.Inconclusive):
                repro.apply_layer({}, layer([
                    ("a", {"data": b"same"}),
                    ("b", {"type": tarfile.LNKTYPE, "linkname": "a", **change}),
                ]))

    def test_whiteouts_apply_to_lower_layer_independent_of_tar_order(self):
        lower = repro.apply_layer({}, layer([
            ("directory", {"type": tarfile.DIRTYPE}),
            ("directory/old", {"data": b"old"}),
            ("other", {"data": b"retained"}),
        ]))
        upper = repro.apply_layer(lower, layer([
            ("directory/new", {"data": b"new"}),
            ("directory/.wh..wh..opq", {}),
            (".wh.other", {}),
        ]))
        self.assertIn("directory/new", upper)
        self.assertIn("directory", upper)
        self.assertNotIn("directory/old", upper)
        self.assertNotIn("other", upper)
        self.assertIn("directory/old", lower)

    def test_whiteout_can_replace_a_lower_file_in_the_same_layer(self):
        lower = repro.apply_layer({}, layer([("file", {"data": b"old"})]))
        upper = repro.apply_layer(lower, layer([
            ("file", {"data": b"new"}), (".wh.file", {}),
        ]))
        self.assertEqual(upper["file"]["content_sha256"], repro.sha(b"new"))

    def test_hardlink_topology_survives_target_replacement(self):
        lower = repro.apply_layer({}, layer([
            ("a", {"data": b"same"}),
            ("b", {"type": tarfile.LNKTYPE, "linkname": "a"}),
        ]))
        records = repro.filesystem_records(lower)
        self.assertEqual(records["a"]["hardlinks"], ["a", "b"])
        self.assertEqual(records["b"]["hardlinks"], ["a", "b"])
        upper = repro.apply_layer(lower, layer([("a", {"data": b"changed"})]))
        records = repro.filesystem_records(upper)
        self.assertNotIn("hardlinks", records["a"])
        self.assertNotIn("hardlinks", records["b"])
        self.assertEqual(records["b"]["content_sha256"], repro.sha(b"same"))
        self.assertEqual(lower["a"]["content_sha256"], repro.sha(b"same"))

    def test_directory_replacement_removes_children(self):
        lower = repro.apply_layer({}, layer([
            ("dir", {"type": tarfile.DIRTYPE}), ("dir/file", {"data": b"old"}),
        ]))
        upper = repro.apply_layer(lower, layer([("dir", {"data": b"replacement"})]))
        self.assertEqual(upper["dir"]["type"], "file")
        self.assertNotIn("dir/file", upper)

    def test_traversal_duplicates_unknown_pax_and_symlink_traversal_are_inconclusive(self):
        bad_layers = [
            [("../escape", {"data": b"bad"})],
            [("/absolute", {"data": b"bad"})],
            [("same", {}), ("same", {})],
            [("entry", {"pax_headers": {"unsupported": "metadata"}})],
            [("link", {"type": tarfile.SYMTYPE, "linkname": "/outside"}),
             ("link/child", {"data": b"bad"})],
            [("hard", {"type": tarfile.LNKTYPE, "linkname": "../escape"})],
        ]
        for entries in bad_layers:
            with self.subTest(entries=entries), self.assertRaises(repro.Inconclusive):
                repro.apply_layer({}, layer(entries))

    def test_unresolved_hardlink_does_not_become_equivalent_regular_file(self):
        with self.assertRaises(repro.Inconclusive):
            repro.apply_layer({}, layer([
                ("hard", {"type": tarfile.LNKTYPE, "linkname": "missing"})
            ]))


class OciTests(unittest.TestCase):
    def test_deliberate_timestamp_defect_fails_and_epoch_repair_passes(self):
        with tempfile.TemporaryDirectory() as temporary:
            result = repro.controls(Path(temporary) / "controls")
            self.assertEqual(result["status"], "pass")
            self.assertEqual(result["negative"]["status"], "fail")
            self.assertEqual(result["negative"]["differences"][0]["path"], "build-stamp")
            self.assertEqual(result["negative"]["differences"][0]["fields"], ["mtime"])
            self.assertEqual(result["repaired"]["status"], "pass")
            self.assertIn("not-realm-image-builds", result["subject"])
            self.assertEqual(result["repaired"]["axes"]["vulnerability_sbom"], "unverified")
            self.assertEqual(result["repaired"]["axes"]["runtime_isolation_smoke"], "unverified")

    def test_container_order_changes_raw_bytes_without_changing_intended_oci_image(self):
        with tempfile.TemporaryDirectory() as temporary:
            first, second = [Path(temporary) / name for name in ("a.tar", "b.tar")]
            repro.fixture_image(first, 1)
            repro.fixture_image(second, 1)
            rewrite_oci(second, lambda members: list(reversed(members)))
            result = repro.compare(first, second)
            self.assertEqual(result["status"], "pass")
            self.assertFalse(result["comparisons"]["raw_archive_bytes"])
            self.assertTrue(result["comparisons"]["oci_manifest"])
            self.assertTrue(result["comparisons"]["normalized_filesystem"])

    def test_descriptor_corruption_and_platform_mismatch_are_inconclusive(self):
        with tempfile.TemporaryDirectory() as temporary:
            first, second = [Path(temporary) / name for name in ("a.tar", "b.tar")]
            repro.fixture_image(first, 1)
            repro.fixture_image(second, 1)

            def corrupt(members):
                for item, data in members:
                    if item.name.startswith("blobs/"):
                        return [(entry, payload + b"x" if entry is item else payload)
                                for entry, payload in members]
                return members

            rewrite_oci(second, corrupt)
            with self.assertRaisesRegex(repro.Inconclusive, "integrity"):
                repro.compare(first, second)
            with self.assertRaisesRegex(repro.Inconclusive, "platform"):
                repro.oci_image(first, "linux/arm64")

    def test_uncompressed_layer_digest_is_verified(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "a.tar"
            repro.fixture_image(path, 1)
            with mock.patch.object(repro, "apply_layer") as apply:
                # Descriptor hashing remains real; mismatch is observed before layer parsing.
                real_decode = repro.decode

                def wrong_diff_id(data):
                    value = real_decode(data)
                    if "rootfs" in value:
                        value["rootfs"]["diff_ids"] = ["sha256:" + "0" * 64]
                    return value

                with mock.patch.object(repro, "decode", side_effect=wrong_diff_id):
                    with self.assertRaisesRegex(repro.Inconclusive, "uncompressed"):
                        repro.oci_image(path, repro.PLATFORM)
                apply.assert_not_called()

    def test_runtime_config_is_independent_of_filesystem(self):
        with tempfile.TemporaryDirectory() as temporary:
            first, second = [Path(temporary) / name for name in ("a.tar", "b.tar")]
            repro.fixture_image(first, 1)
            repro.fixture_image(second, 1)
            original = repro.oci_image

            def observed(path, selected_platform):
                value = original(path, selected_platform)
                if path == second:
                    value["runtime_config_sha256"] = repro.sha(b"different command")
                return value

            with mock.patch.object(repro, "oci_image", side_effect=observed):
                result = repro.compare(first, second)
            self.assertEqual(result["status"], "fail")
            self.assertTrue(result["comparisons"]["normalized_filesystem"])
            self.assertFalse(result["comparisons"]["runtime_configuration"])

    def test_output_contains_no_payload_or_symlink_target_contents(self):
        value = repro.apply_layer({}, layer([
            ("file", {"data": b"sensitive payload"}),
            ("link", {"type": tarfile.SYMTYPE, "linkname": "private-target"}),
        ]))
        serialized = json.dumps(repro.filesystem_records(value))
        self.assertNotIn("sensitive payload", serialized)
        self.assertNotIn("private-target", serialized)

    def test_frozen_dirty_input_cannot_bind_to_later_clean_source_reads(self):
        from dataclasses import replace
        from realm_devcontainer import json_bytes, projection_files, read_regular
        with tempfile.TemporaryDirectory() as temporary:
            for change in ("bytes", "mode"):
                with self.subTest(change=change):
                    files = projection_files(repro.ROOT, "base", repro.PLATFORM)
                    name = "images/base/Dockerfile"
                    original = files[name]
                    files[name] = replace(
                        original, data=original.data + b"\n# frozen dirty input\n"
                    ) if change == "bytes" else replace(original, mode=0o755)
                    projection = json.loads(files["projection.v1.json"].data)
                    projection["inputs"][name] = {
                        "sha256": repro.sha(files[name].data)[7:],
                        "mode": "0755" if files[name].mode == 0o755 else "0644",
                    }
                    files["projection.v1.json"] = replace(
                        files["projection.v1.json"], data=json_bytes(projection)
                    )

                    def selected_git(argv, **_kwargs):
                        if argv[3] == "show" and argv[4] == "-s":
                            return b"1\n"
                        if argv[3] == "show":
                            return read_regular(repro.ROOT, argv[4].split(":", 1)[1]).data
                        if argv[3] == "ls-tree":
                            role = read_regular(repro.ROOT, argv[-1]).mode
                            return b"100755 blob object\tfile\n" if role == 0o755 else b"100644 blob object\tfile\n"
                        raise AssertionError("unexpected Git command")

                    args = argparse.Namespace(
                        source_root=repro.ROOT, source_revision="a" * 40,
                        builder_image="moby/buildkit@sha256:" + "b" * 64,
                        output=Path(temporary) / change, build_timeout=60,
                    )
                    with (
                        mock.patch.object(repro.platform, "system", return_value="Linux"),
                        mock.patch.object(repro.platform, "machine", return_value="x86_64"),
                        mock.patch.object(repro, "projection_files", return_value=files),
                        mock.patch.object(repro.subprocess, "check_output", side_effect=selected_git),
                        mock.patch.object(repro, "execute", side_effect=repro.Inconclusive("Docker must not start")) as execute,
                    ):
                        result = repro.canary(args)
                    self.assertEqual(result["status"], "inconclusive")
                    self.assertEqual(result["runs"], [])
                    execute.assert_not_called()

    def test_cli_unavailable_input_keeps_machine_status_axes_without_private_path(self):
        import subprocess
        with tempfile.TemporaryDirectory() as temporary:
            private = Path(temporary) / "private-missing-archive"
            process = subprocess.run(
                [sys.executable, str(Path(repro.__file__)), "compare",
                 "--left", str(private), "--right", str(private)],
                capture_output=True, text=True, timeout=15,
            )
        self.assertEqual(process.returncode, 2, process.stderr)
        result = json.loads(process.stdout)
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["axes"], {
            "reproducibility": "inconclusive", "vulnerability_sbom": "unverified",
            "runtime_isolation_smoke": "unverified",
        })
        self.assertNotIn(str(private), process.stdout)

    def test_canary_refuses_unsupported_host_before_writing_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "evidence"
            args = argparse.Namespace(
                source_revision="a" * 40,
                builder_image="moby/buildkit@sha256:" + "b" * 64,
                output=output,
            )
            with mock.patch.object(repro.platform, "system", return_value="Darwin"):
                with self.assertRaises(repro.Inconclusive):
                    repro.canary(args)
            self.assertFalse(output.exists())


class GitLfsConfigurationTests(unittest.TestCase):
    def run_repair(self, path):
        import subprocess
        installer = Path(__file__).resolve().parents[1] / "images/base/scripts/install-apt-packages"
        return subprocess.run(
            ["bash", "-c", 'source "$1"; canonicalize_git_lfs_configuration "$2"',
             "realm-lfs-config-test", str(installer), str(path)],
            capture_output=True, text=True, timeout=15,
        )

    def test_randomized_lfs_key_order_repairs_without_changing_git_semantics(self):
        import os
        import subprocess
        lines = [
            "\tclean = git-lfs clean -- %f\n",
            "\tprocess = git-lfs filter-process\n",
            "\trequired = true\n",
            "\tsmudge = git-lfs smudge -- %f\n",
        ]
        prefix = "# preserved system prose\n[core]\n\tautocrlf = false\n[filter \"lfs\"]\n"
        suffix = (
            "# preserved LFS prose\n  [other]\n"
            "\tclean = unrelated-clean\n\trequired = false\n"
            "[include]\n\tpath = optional-system-config\n"
        )
        with tempfile.TemporaryDirectory() as temporary:
            results = []
            for number, ordered in enumerate((lines, list(reversed(lines)), lines[2:] + lines[:2])):
                path = Path(temporary) / ("config-" + str(number))
                path.write_text(prefix + "".join(ordered) + suffix)
                os.chmod(path, 0o640)
                identity = path.stat()
                before = subprocess.check_output(
                    ["git", "config", "--file", str(path), "--null", "--list"]
                ).split(b"\0")
                repaired = self.run_repair(path)
                self.assertEqual(repaired.returncode, 0, repaired.stderr)
                after = subprocess.check_output(
                    ["git", "config", "--file", str(path), "--null", "--list"]
                ).split(b"\0")
                self.assertEqual(sorted(before), sorted(after))
                self.assertEqual(path.stat().st_ino, identity.st_ino)
                self.assertEqual(path.stat().st_mode, identity.st_mode)
                self.assertEqual(path.stat().st_uid, identity.st_uid)
                self.assertEqual(path.stat().st_gid, identity.st_gid)
                self.assertEqual(path.read_text(), prefix + "".join(lines) + suffix)
                results.append(path.read_bytes())
                repeated = self.run_repair(path)
                self.assertEqual(repeated.returncode, 0, repeated.stderr)
                self.assertEqual(path.read_bytes(), results[-1])
            self.assertEqual(results[0], results[1])
            self.assertEqual(results[1], results[2])

    def test_unexpected_lfs_values_or_keys_reject_without_replacing_config(self):
        base = (
            '[filter "lfs"]\n'
            '\tclean = git-lfs clean -- %f\n'
            '\tprocess = git-lfs filter-process\n'
            '\trequired = true\n'
            '\tsmudge = git-lfs smudge -- %f\n'
        )
        variants = [
            base.replace("required = true", "required = false"),
            base.replace("clean = git-lfs clean -- %f", 'clean = "git-lfs clean -- %f\\n"'),
            base + "\tcustom = preserve-me\n",
            base + "\tclean = duplicate\n",
            base.replace('[filter "lfs"]', '[filter "other"]'),
        ]
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "config"
            for value in variants:
                with self.subTest(value=value):
                    path.write_text(value)
                    repaired = self.run_repair(path)
                    self.assertNotEqual(repaired.returncode, 0)
                    self.assertEqual(path.read_text(), value)
                    self.assertEqual(list(path.parent.glob("config.realm.*")), [])


if __name__ == "__main__":
    unittest.main()
