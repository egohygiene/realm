# Copyright 2026 Ego Hygiene
# SPDX-License-Identifier: MIT
"""Offline admission controls; real artifact generation has a separate receipt."""
import copy
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import realm_shared_ruby_cli as RUBY
from realm_profiles import load_profiles, resolve_profile


class SharedRubyTests(unittest.TestCase):
    def test_explicit_profile_preserves_base_and_is_not_selected_by_default(self):
        catalog = json.loads((RUBY.ROOT / "catalog/capabilities.json").read_text())
        profiles = load_profiles(RUBY.ROOT / "profiles")
        for platform in ("linux/amd64", "linux/arm64"):
            selected = RUBY.plan(RUBY.ROOT, "ruby-tools", platform)
            base, errors = resolve_profile(catalog, profiles, "base", platform, "devcontainer")
            self.assertEqual(errors, [])
            self.assertEqual(set(selected["resolved"]["packages"]),
                             set(base["packages"]) | {"apt:ruby3.3", "apt:libruby3.3"})
            self.assertNotIn("ruby-yard", base["capabilities"])
            self.assertEqual(selected["native_image_qualification"], "not-run")
            self.assertFalse(selected["consumer_manifest_required"])
            self.assertFalse(selected["global_gem_environment_changed"])
            self.assertFalse(selected["publication_authorized"])

    def test_non_explicit_profile_and_unsupported_platform_refuse(self):
        for profile, platform in (("base", "linux/amd64"), ("ruby-tools", "darwin/arm64")):
            with self.assertRaises(ValueError):
                RUBY.plan(RUBY.ROOT, profile, platform)

    def test_unknown_gem_or_added_transitive_dependency_refuses(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            (source / "config").mkdir()
            original = json.loads((RUBY.ROOT / RUBY.PIN).read_text())
            for field, changed in (("version", "0.9.38"), ("runtime_dependencies", ["new-dependency"])):
                value = copy.deepcopy(original)
                value["gem"][field] = changed
                (source / RUBY.PIN).write_text(json.dumps(value))
                with self.assertRaises(ValueError):
                    RUBY.load_pin(source)

    def test_missing_short_wrong_hash_and_symlink_artifacts_refuse_without_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            short = source / "short.gem"
            short.write_bytes(b"synthetic invalid gem")
            wrong = source / "wrong.gem"
            wrong.write_bytes(b"x" * 750592)
            link = source / "link.gem"
            link.symlink_to(wrong)
            for artifact in (source / "absent.gem", short, wrong, link):
                with self.assertRaises(ValueError):
                    RUBY.bundle(RUBY.ROOT, "ruby-tools", "linux/amd64", artifact)
            self.assertEqual(short.read_bytes(), b"synthetic invalid gem")

    def test_undeclared_extra_package_is_not_silently_dropped(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            for name in ("config", "catalog", "profiles"):
                shutil.copytree(RUBY.ROOT / name, source / name)
            profile = source / "profiles/ruby-tools.profile.json"
            value = json.loads(profile.read_text())
            value["include"].append("node-runtime")
            profile.write_text(json.dumps(value))
            with self.assertRaises(ValueError):
                RUBY.plan(source, "ruby-tools", "linux/amd64")
