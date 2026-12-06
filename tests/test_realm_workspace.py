"""Real disposable Git safety and explicit workspace lifecycle acceptance."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import realm_workspace as ws


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.config = {
            "schema_version": "realm.workspace-local-config/v1", "consumer_id": "example.consumer",
            "root": str(self.root / "clones"), "state_directory": str(self.root / "generated"),
            "existing_clones": [], "classifications": [], "extensions": ["example.tools"],
            "settings": {}, "profile": None, "distribution": None, "catalog_max_age_days": None,
        }
        self.catalog = self.root / "catalog.json"
        self.receipt = self.root / "receipt.json"
        self.data = {"schema_version": "1.0.0", "organization": "example", "repository_count": 3,
                     "observed_at": "2026-12-01", "repositories": [
                         {"name": "alpha", "full_name": "example/alpha", "visibility": "public", "archived": False},
                         {"name": "private", "full_name": "example/private", "visibility": "private", "archived": False},
                         {"name": "old", "full_name": "example/old", "visibility": "public", "archived": True}]}
        self.filters = {"include": [], "exclude": [], "classes": [], "include_archived": False,
                        "include_private": False, "offline": True}
        self.write_catalog()

    def write_catalog(self):
        self.catalog.write_bytes(ws.canonical(self.data))
        self.validation = {"schema_version": "realm.workspace-catalog-validation/v1",
                           "catalog_contract": "https://egohygiene.io/schemas/hygiene/repository-catalog.v1.schema.json",
                           "validator_owner": "egohygiene/hygiene", "validator_sha256": "1" * 64,
                           "source_revision": "2" * 40, "source_sha256": ws.sha(self.catalog.read_bytes()),
                           "result": "valid", "visibility": "public",
                           "validation_scope": "synthetic-adapter-fixture"}
        self.receipt.write_bytes(ws.canonical(self.validation))

    def plan(self):
        return ws.make_plan(self.config, self.catalog, self.receipt, self.filters, "2026-12-06T12:00:00Z")

    def git(self, root, *args):
        return subprocess.check_output(["git", "-C", str(root), *args], env=ws.git_env(), stderr=subprocess.DEVNULL)

    def clone(self, name="example/alpha", directory=None):
        root = directory or self.root / "existing"
        root.mkdir(parents=True)
        self.git(root, "init", "--quiet", "--initial-branch=main")
        self.git(root, "config", "user.name", "Workspace fixture")
        self.git(root, "config", "user.email", "fixture@example.invalid")
        (root / "source.txt").write_text("first\n")
        (root / "Taskfile.yml").write_text("version: '3'\ntasks: {}\n")
        self.git(root, "add", ".")
        self.git(root, "commit", "--quiet", "-m", "fixture")
        self.git(root, "remote", "add", "origin", "https://github.com/" + name + ".git")
        self.config["existing_clones"] = [{"repository": name, "root": str(root)}]
        return root

    def test_deterministic_plan_is_read_only_and_relative_projection_is_idempotent(self):
        clone = self.clone()
        index = (clone / ".git/index").read_bytes()
        local = (clone / ".git/config").read_bytes()
        (clone / "source.txt").write_text("user change\n")
        plan = self.plan()
        self.assertEqual(plan, self.plan())
        item = next(x for x in plan["repositories"] if x["repository"] == "example/alpha")
        self.assertEqual(("reuse", "dirty"), (item["action"], item["inspection"]["status"]))
        first = ws.apply(self.config, plan, self.catalog, self.receipt)
        _, workspace, state, saved = ws.state_paths(self.config)
        raw = workspace.read_bytes()
        self.assertEqual(first, ws.apply(self.config, plan, self.catalog, self.receipt))
        self.assertEqual(raw, workspace.read_bytes())
        self.assertEqual(0o600, workspace.stat().st_mode & 0o777)
        projection = json.loads(raw)
        self.assertFalse(Path(projection["folders"][0]["path"]).is_absolute())
        self.assertEqual("off", projection["settings"]["task.allowAutomaticTasks"])
        self.assertEqual("process", projection["tasks"]["tasks"][0]["type"])
        self.assertEqual(index, (clone / ".git/index").read_bytes())
        self.assertEqual(local, (clone / ".git/config").read_bytes())
        self.assertEqual("user change\n", (clone / "source.txt").read_text())
        ws.unregister(self.config)
        self.assertTrue(clone.is_dir())
        self.assertFalse(any(p.exists() for p in (workspace, state, saved)))

    def test_parent_discovery_is_finite_and_collision_slots_are_distinct(self):
        self.clone(directory=Path(self.config["root"]) / "alpha")
        self.config["existing_clones"] = []
        item = next(x for x in self.plan()["repositories"] if x["repository"] == "example/alpha")
        self.assertEqual("short-name", item["location"])
        self.assertEqual("reuse", item["action"])
        self.assertNotEqual(ws.slot("a--b/c"), ws.slot("a/b--c"))
        self.assertNotEqual(ws.slot("first/name"), ws.slot("second/name"))

    def test_linked_worktree_reused_without_changing_git_or_branch(self):
        clone = self.clone()
        worktree = self.root / "linked"
        self.git(clone, "worktree", "add", "--quiet", "-b", "topic", str(worktree))
        self.config["existing_clones"][0]["root"] = str(worktree)
        before = self.git(worktree, "rev-parse", "HEAD")
        result = ws.inspect_repository(worktree, "example/alpha")
        self.assertTrue(result["worktree"])
        self.assertEqual(("ready", "topic"), (result["status"], result["branch"]))
        ws.apply(self.config, self.plan(), self.catalog, self.receipt)
        self.assertEqual(before, self.git(worktree, "rev-parse", "HEAD"))

    def test_nested_included_clean_and_process_filters_and_fsmonitor_never_execute(self):
        clone = self.clone()
        sentinel = self.root / "executed"
        nested = self.root / "nested.config"
        nested.write_text('[filter "hostile"]\n\tclean = touch ' + str(sentinel) +
                          '\n\tprocess = touch ' + str(sentinel) + '\n\trequired = true\n')
        include = self.root / "include.config"
        include.write_text('[include]\n\tpath = ' + str(nested) + '\n')
        self.git(clone, "config", "include.path", str(include))
        self.git(clone, "config", "core.fsmonitor", "touch " + str(sentinel))
        (clone / ".gitattributes").write_text("source.txt filter=hostile\n")
        (clone / "source.txt").write_text("modified\n")
        self.assertEqual("dirty", ws.inspect_repository(clone, "example/alpha")["status"])
        self.assertFalse(sentinel.exists())

    def test_wrong_remote_symlink_subdirectory_and_missing_explicit_root_block(self):
        clone = self.clone("wrong/repository")
        self.assertEqual("invalid", ws.inspect_repository(clone, "example/alpha")["status"])
        alias = self.root / "alias"
        alias.symlink_to(clone, target_is_directory=True)
        self.assertEqual("invalid", ws.inspect_repository(alias, "wrong/repository")["status"])
        nested = clone / "subdirectory"
        nested.mkdir()
        self.assertEqual("invalid", ws.inspect_repository(nested, "wrong/repository")["status"])
        self.config["existing_clones"] = [{"repository": "example/alpha", "root": str(self.root / "moved")}]
        item = next(x for x in self.plan()["repositories"] if x["repository"] == "example/alpha")
        self.assertEqual(("blocked", "moved"), (item["action"], item["inspection"]["status"]))

    def test_divergence_is_reported_without_pull_fetch_reset_or_checkout(self):
        clone = self.clone()
        initial = self.git(clone, "rev-parse", "HEAD").strip().decode()
        (clone / "source.txt").write_text("local\n")
        self.git(clone, "commit", "--quiet", "-am", "local")
        tree = self.git(clone, "rev-parse", "HEAD^{tree}").strip().decode()
        env = ws.git_env() | {"GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
                             "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"}
        foreign = subprocess.check_output(["git", "-C", str(clone), "commit-tree", tree, "-p", initial, "-m", "remote"], env=env).strip().decode()
        self.git(clone, "update-ref", "refs/remotes/origin/main", foreign)
        self.git(clone, "config", "branch.main.remote", "origin")
        self.git(clone, "config", "branch.main.merge", "refs/heads/main")
        before = self.git(clone, "rev-parse", "HEAD")
        result = ws.inspect_repository(clone, "example/alpha")
        self.assertEqual(("divergent", 1, 1), (result["status"], result["ahead"], result["behind"]))
        self.assertEqual(before, self.git(clone, "rev-parse", "HEAD"))

    def test_private_archived_class_offline_and_unavailable_states_are_explicit(self):
        plan = self.plan()
        by_name = {x["repository"]: x for x in plan["repositories"]}
        self.assertEqual("workspace.visibility-filtered", by_name["example/private"]["reason"])
        self.assertEqual("workspace.archived", by_name["example/old"]["reason"])
        self.filters["include_private"] = self.filters["include_archived"] = True
        self.config["classifications"] = [{"repository": "example/private", "class": "library"}]
        self.filters["classes"] = ["library"]
        plan = self.plan()
        selected = [x for x in plan["repositories"] if x["selected"]]
        self.assertEqual(["example/private"], [x["repository"] for x in selected])
        self.assertEqual("consumer-local-hint", selected[0]["class_source"])
        self.assertEqual("inaccessible", selected[0]["inspection"]["status"])
        with patch.object(ws, "clone_repository", side_effect=AssertionError("network used")):
            result = ws.apply(self.config, plan, self.catalog, self.receipt, clone_missing=True)
        self.assertEqual("partial", result["status"])

    def test_catalog_hash_unknown_dialect_owner_and_row_disagreement_are_denied(self):
        for key, value in [("catalog_contract", "unknown/v1"), ("validator_owner", "unknown/owner"),
                           ("source_sha256", "0" * 64), ("result", "invalid")]:
            with self.subTest(key=key):
                saved = self.validation[key]
                self.validation[key] = value
                self.receipt.write_bytes(ws.canonical(self.validation))
                with self.assertRaises(ws.WorkspaceError):
                    self.plan()
                self.validation[key] = saved
        self.receipt.write_bytes(ws.canonical(self.validation))
        self.data["repositories"][0]["full_name"] = "foreign/alpha"
        self.write_catalog()
        with self.assertRaises(ws.WorkspaceError):
            self.plan()

    def test_cross_consumer_profile_and_incomplete_distribution_bindings_fail_before_writes(self):
        self.config["profile"] = {"id": "foreign.consumer", "version": "1.0.0", "sha256": "1" * 64}
        self.config["distribution"] = {"id": "foundation", "version": "1.0.0", "sha256": "2" * 64}
        with self.assertRaisesRegex(ws.WorkspaceError, "consumer-binding"):
            self.plan()
        self.assertFalse(Path(self.config["state_directory"]).exists())
        self.config["profile"]["id"] = self.config["consumer_id"]
        self.config["distribution"] = None
        with self.assertRaisesRegex(ws.WorkspaceError, "incomplete-bindings"):
            self.plan()

    def test_stale_config_git_state_and_forged_plan_cannot_apply(self):
        clone = self.clone()
        plan = self.plan()
        (clone / "new.txt").write_text("after preview\n")
        with self.assertRaisesRegex(ws.WorkspaceError, "stale-plan"):
            ws.apply(self.config, plan, self.catalog, self.receipt)
        plan = self.plan()
        selected = next(x for x in plan["repositories"] if x["selected"])
        selected["repository"] = "another/repository"
        plan["plan_id"] = ws.sha(ws.canonical({k: v for k, v in plan.items() if k != "plan_id"}))
        with self.assertRaisesRegex(ws.WorkspaceError, "stale-plan"):
            ws.apply(self.config, plan, self.catalog, self.receipt)

    def test_refresh_preserves_config_overlays_and_refuses_direct_generated_edits(self):
        self.clone()
        ws.apply(self.config, self.plan(), self.catalog, self.receipt)
        self.config["settings"]["editor.tabSize"] = 7
        self.config["extensions"].append("example.extra")
        ws.apply(self.config, self.plan(), self.catalog, self.receipt, refresh=True)
        workspace = ws.state_paths(self.config)[1]
        generated = json.loads(workspace.read_bytes())
        self.assertEqual(7, generated["settings"]["editor.tabSize"])
        self.assertIn("example.extra", generated["extensions"]["recommendations"])
        workspace.write_text(workspace.read_text() + "USER-EDIT")
        with self.assertRaisesRegex(ws.WorkspaceError, "generated-drift"):
            ws.apply(self.config, self.plan(), self.catalog, self.receipt, refresh=True)
        with self.assertRaisesRegex(ws.WorkspaceError, "generated-drift"):
            ws.unregister(self.config)
        self.assertIn("USER-EDIT", workspace.read_text())

    def test_failed_refresh_rolls_back_only_its_unchanged_generated_writes(self):
        self.clone()
        ws.apply(self.config, self.plan(), self.catalog, self.receipt)
        paths = ws.state_paths(self.config)[1:]
        before = {p: p.read_bytes() for p in paths}
        self.config["settings"]["editor.tabSize"] = 3
        real = os.replace
        calls = []
        def failed_once(source, destination):
            calls.append(destination)
            if len(calls) == 2:
                raise OSError("deliberate failure")
            return real(source, destination)
        with patch.object(ws.os, "replace", side_effect=failed_once):
            with self.assertRaises(OSError):
                ws.apply(self.config, self.plan(), self.catalog, self.receipt, refresh=True)
        self.assertEqual(before, {p: p.read_bytes() for p in paths})
        self.assertFalse((Path(self.config["state_directory"]) / ".realm-workspace.lock").exists())

    def test_foreign_owned_manifest_profile_catalog_and_identity_cannot_verify(self):
        self.clone()
        ws.apply(self.config, self.plan(), self.catalog, self.receipt)
        state = ws.state_paths(self.config)[2]
        original = state.read_bytes()
        for field, value in [
            ("profile", {"id": "foreign", "version": "1.0.0", "sha256": "0" * 64}),
            ("consumer_id", "foreign.consumer"),
            ("catalog", {**json.loads(original)["catalog"], "sha256": "0" * 64}),
        ]:
            with self.subTest(field=field):
                record = json.loads(original)
                record[field] = value
                state.write_bytes(ws.canonical(record))
                with self.assertRaisesRegex(ws.WorkspaceError, "generated-drift"):
                    ws.owned_projection(self.config)
        state.write_bytes(original)

    def test_clone_is_explicit_and_atomic_target_conflict_never_replaced(self):
        self.filters["offline"] = False
        plan = self.plan()
        with patch.object(ws, "clone_repository", side_effect=AssertionError("implicit clone")):
            result = ws.apply(self.config, plan, self.catalog, self.receipt)
        self.assertEqual("partial", result["status"])
        destination = self.root / "clone-target"
        def fake_clone(command, **kwargs):
            target = Path(command[-1])
            target.mkdir()
            self.assertNotIn("HOME", kwargs["env"])
            self.assertEqual("0", kwargs["env"]["GIT_TERMINAL_PROMPT"])
            return 0, b""
        real_rename = ctypes.CDLL(None, use_errno=True).renameat2
        real_rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        real_rename.restype = ctypes.c_int
        def racing_rename(*arguments):
            destination.mkdir()
            return real_rename(*arguments)
        with patch.object(ws, "process", side_effect=fake_clone), patch.object(ws, "inspect_repository", return_value={"status": "ready"}), patch.object(ws.ctypes, "CDLL", return_value=SimpleNamespace(renameat2=racing_rename)):
            with self.assertRaisesRegex(ws.WorkspaceError, "exclusive-rename-refused"):
                ws.clone_repository("example/alpha", destination)
        self.assertTrue(destination.is_dir())
        self.assertFalse(list(destination.iterdir()))
        self.assertFalse(list(self.root.glob(".realm-clone-*")))

    def test_new_explicit_clone_approval_is_not_lost_after_partial_no_clone_apply(self):
        self.data["organization"] = "egohygiene"
        for item in self.data["repositories"]:
            item["full_name"] = item["full_name"].replace("example/", "egohygiene/")
        self.write_catalog()
        self.validation["validation_scope"] = "owner-native-source"
        self.receipt.write_bytes(ws.canonical(self.validation))
        self.filters["offline"] = False
        plan = self.plan()
        ws.apply(self.config, plan, self.catalog, self.receipt)
        def local_clone(name, destination):
            self.clone(name, destination)
        with patch.object(ws, "clone_repository", side_effect=local_clone) as clone:
            # The helper mutates test configuration as a convenience; retain the
            # actual runtime config to prove repeated approved application.
            saved = deepcopy(self.config)
            result = ws.apply(self.config, plan, self.catalog, self.receipt, clone_missing=True)
            self.config = saved
        self.assertEqual(1, clone.call_count)
        self.assertEqual("complete", result["status"])
        with patch.object(ws, "clone_repository", side_effect=AssertionError("duplicate clone")):
            result = ws.apply(self.config, plan, self.catalog, self.receipt, clone_missing=True)
        self.assertEqual("complete", result["status"])

    def test_normalized_root_state_alias_is_rejected(self):
        self.config["state_directory"] = self.config["root"] + "/unused/.."
        with self.assertRaisesRegex(ws.WorkspaceError, "root-state-collision"):
            self.plan()

    def test_catalog_is_parsed_from_the_exact_once_verified_bytes(self):
        real = ws.read_bytes
        count = []
        def switch(path):
            raw = real(path)
            if Path(path) == self.catalog:
                count.append(path)
                self.catalog.write_text('{"unverified":"replacement"}')
            return raw
        with patch.object(ws, "read_bytes", side_effect=switch):
            catalog, _ = ws.catalog_input(self.catalog, self.receipt)
        self.assertEqual(1, len(count))
        self.assertEqual(self.data, catalog)

    def test_strict_input_and_output_private_paths_and_permissions(self):
        config_path = self.root / "config.json"
        config_path.write_bytes(ws.canonical(self.config))
        config_path.chmod(0o644)
        with self.assertRaisesRegex(ws.WorkspaceError, "config-permissions"):
            ws.load_config(config_path)
        config_path.chmod(0o600)
        self.assertEqual(self.config, ws.load_config(config_path))
        duplicate = self.root / "duplicate.json"
        duplicate.write_text('{"id":1,"id":2}')
        with self.assertRaisesRegex(ws.WorkspaceError, "duplicate-key"):
            ws.load(duplicate)
        clone = self.clone()
        with self.assertRaisesRegex(ws.WorkspaceError, "inside-repository"):
            ws.new_file(clone / "must-not-write.json", b"{}")
        self.assertFalse((clone / "must-not-write.json").exists())
        with patch.object(sys, "platform", "darwin"):
            plan = self.plan()
            with self.assertRaisesRegex(ws.WorkspaceError, "host-unqualified"):
                ws.apply(self.config, plan, self.catalog, self.receipt)

    def test_process_output_and_deadline_are_bounded(self):
        with self.assertRaisesRegex(ws.WorkspaceError, "process-output-limit"):
            ws.process([sys.executable, "-c", "import sys;sys.stdout.buffer.write(b'x'*3000000)"])
        with self.assertRaisesRegex(ws.WorkspaceError, "process-timeout"):
            ws.process([sys.executable, "-c", "import time;time.sleep(10)"], timeout=0.05)

    def test_missing_posix_file_features_and_unqualified_cli_hosts_fail_cleanly(self):
        with patch.object(ws.os, "O_NOFOLLOW", create=True) as feature:
            del ws.os.O_NOFOLLOW
            with self.assertRaisesRegex(ws.WorkspaceError, "host-unqualified"):
                ws.read_bytes(self.catalog)
        with patch.object(ws.sys, "platform", "win32"), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(2, ws.main(["plan", "--config", str(self.root / "absent")]))
        self.assertEqual(["workspace.host-unqualified"], json.loads(output.getvalue())["diagnostics"])

    def test_exited_parent_does_not_leave_pipe_holding_descendant_running(self):
        pidfile = self.root / "pid"
        script = ("import os,time,pathlib;pid=os.fork();"
                  "pathlib.Path(" + repr(str(pidfile)) + ").write_text(str(pid)) if pid else None;"
                  "os._exit(0) if pid else time.sleep(10)")
        with self.assertRaisesRegex(ws.WorkspaceError, "process-timeout"):
            ws.process([sys.executable, "-c", script], timeout=0.15)
        pid = int(pidfile.read_text())
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            status = Path("/proc") / str(pid) / "stat"
            if not status.exists() or status.read_text().split()[2] == "Z":
                break
            time.sleep(0.02)
        else:
            self.fail("owned descendant remained running")


if __name__ == "__main__":
    unittest.main()
