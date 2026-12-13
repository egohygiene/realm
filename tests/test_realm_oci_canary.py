# Copyright 2026 Ego Hygiene
# SPDX-License-Identifier: MIT
"""Closed engine fixtures exercise actual argv, identity and cleanup transitions."""
import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import realm_oci_canary as OCI

REVISION = "a" * 40
IMAGE = "sha256:" + "b" * 64
CONTAINER = "c" * 64


class Engine:
    def __init__(self, engine):
        self.engine = engine
        self.calls = []
        self.name = self.nonce = None
        self.dirty = False
        self.user = "1000:1000"
        self.source = REVISION
        self.uid = 1000
        self.fail_start = False
        self.change_owner = False
        self.inspect_count = 0
        self.creation_response = CONTAINER
        self.mounts = []

    def __call__(self, arguments, timeout=20):
        self.calls.append(arguments)
        if arguments[0] == "git":
            return REVISION + "\n" if arguments[-1] == "HEAD" else "M file\n" if self.dirty else ""
        operation = arguments[1]
        if operation == "--version":
            return self.engine + " version 28.3.2\n"
        if operation == "info":
            return json.dumps({"host": {"arch": "amd64"}} if self.engine == "podman" else {"Architecture": "x86_64"})
        if operation == "image":
            return json.dumps([{"Id": IMAGE, "Os": "linux", "Architecture": "amd64",
                "Config": {"User": self.user, "Labels": {"org.opencontainers.image.revision": self.source}}}])
        if operation == "create":
            self.name = arguments[arguments.index("--name") + 1]
            self.nonce = arguments[arguments.index("--label") + 1].split("=", 1)[1]
            return self.creation_response + "\n"
        if operation == "inspect":
            self.inspect_count += 1
            nonce = "changed-owner" if self.change_owner and self.inspect_count > 1 else self.nonce
            return json.dumps([{"Id": CONTAINER, "Name": "/" + self.name, "Image": IMAGE,
                "Config": {"Labels": {OCI.LABEL: nonce}}, "Mounts": self.mounts,
                "HostConfig": {"NetworkMode": "none", "ReadonlyRootfs": True, "Privileged": False,
                               "CapDrop": ["ALL"], "SecurityOpt": ["no-new-privileges"]}}])
        if operation == "start":
            if self.fail_start:
                raise OCI.CanaryError("ENGINE_DEADLINE")
            return json.dumps({"uid": self.uid, "os": "Linux", "architecture": "x86_64",
                "bash_available": True, "temporary_write": True})
        if operation == "rm":
            return CONTAINER
        raise AssertionError(arguments)


class OciCanaryTests(unittest.TestCase):
    def selection(self, engine="docker"):
        return OCI.plan(engine, IMAGE, "linux/amd64", REVISION)

    def test_plan_has_no_engine_or_git_effects(self):
        def unavailable(*_args, **_kwargs):
            raise AssertionError("Plan executed a command")
        self.assertEqual(OCI.run(self.selection(), runner=unavailable)["status"], "planned")

    def test_docker_and_podman_use_the_same_bounded_workload_and_own_cleanup(self):
        results = []
        for engine in ("docker", "podman"):
            provider = Engine(engine)
            result = OCI.run(self.selection(engine), execute=True, runner=provider)
            self.assertEqual(result["status"], "passed", result)
            self.assertEqual(result["cleanup"], "removed-owned-container")
            self.assertEqual(result["execution_relation"], "native")
            create = next(call for call in provider.calls if call[1] == "create")
            self.assertIn("--pull=never", create)
            self.assertIn("--read-only", create)
            self.assertEqual(create[create.index("--network") + 1], "none")
            self.assertNotIn("--mount", create)
            self.assertEqual(create[-1], OCI.SCRIPT)
            self.assertEqual(provider.calls[-1], [engine, "rm", "--force", CONTAINER])
            results.append(result["observations"])
        self.assertEqual(*results)

    def test_dirty_source_wrong_label_and_root_default_never_create_a_container(self):
        for field, value in [("dirty", True), ("source", "d" * 40), ("user", "root"), ("user", "root:1000"), ("user", "0:1000"), ("user", "000:1000")]:
            with self.subTest(field=field):
                provider = Engine("docker")
                setattr(provider, field, value)
                result = OCI.run(self.selection(), execute=True, runner=provider)
                self.assertEqual(result["status"], "unavailable")
                self.assertFalse(any(call[1] == "create" for call in provider.calls))
                self.assertEqual(result["cleanup"], "not-required")

    def test_root_runtime_or_deadline_still_cleans_up_only_the_owned_container(self):
        for field, value in [("uid", 0), ("fail_start", True)]:
            provider = Engine("docker")
            setattr(provider, field, value)
            result = OCI.run(self.selection(), execute=True, runner=provider)
            self.assertEqual(result["status"], "unavailable")
            self.assertEqual(result["cleanup"], "removed-owned-container")

    def test_changed_owner_is_preserved_and_cannot_be_reported_as_clean_success(self):
        provider = Engine("podman")
        provider.change_owner = True
        result = OCI.run(self.selection("podman"), execute=True, runner=provider)
        self.assertEqual(result["status"], "unavailable")
        self.assertFalse(any(call[1] == "rm" for call in provider.calls))
        self.assertTrue(result["recovery_container_name"].startswith("realm-oci-canary-"))

    def test_unknown_creation_id_retains_an_explicit_bounded_recovery_name(self):
        provider = Engine("docker")
        provider.creation_response = "truncated"
        result = OCI.run(self.selection(), execute=True, runner=provider)
        self.assertEqual(result["status"], "unavailable")
        self.assertFalse(any(call[1] == "rm" for call in provider.calls))

    def test_unexpected_host_mount_is_refused_before_execution_then_owned_cleanup_runs(self):
        provider = Engine("docker")
        provider.mounts = [{"Type": "bind", "Destination": "/private-host"}]
        result = OCI.run(self.selection(), execute=True, runner=provider)
        self.assertEqual(result["diagnostic"], "HOST_MOUNT_REFUSED")
        self.assertFalse(any(call[1] == "start" for call in provider.calls))
        self.assertEqual(result["cleanup"], "removed-owned-container")

    def test_mutable_images_platforms_and_engines_are_not_implicit_defaults(self):
        for engine, image, platform in [("docker", "realm:latest", "linux/amd64"),
                                        ("shell", IMAGE, "linux/amd64"), ("docker", IMAGE, "windows/amd64")]:
            with self.subTest(engine=engine, image=image, platform=platform), self.assertRaises(OCI.CanaryError):
                OCI.plan(engine, image, platform, REVISION)


if __name__ == "__main__":
    unittest.main()
