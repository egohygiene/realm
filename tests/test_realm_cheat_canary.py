"""Refuse unsafe native-canary inputs before executing an external artifact.

Copyright 2026 Ego Hygiene
SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import realm_cheat_canary as canary


class CheatCanaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.archive = self.directory / "archive.gz"
        self.archive.write_bytes(b"unverified synthetic archive")
        self.output = self.directory / "receipt.json"

    def invoke(self, archive: Path | None = None) -> tuple[int, str]:
        arguments = [
            "realm_cheat_canary.py",
            "--archive-amd64",
            str(archive or self.archive),
            "--archive-arm64",
            str(self.archive),
            "--output",
            str(self.output),
        ]
        errors = io.StringIO()
        with patch.object(sys, "argv", arguments), contextlib.redirect_stderr(errors):
            return canary.main(), errors.getvalue()

    def test_existing_receipt_survives_without_running_qualification(self) -> None:
        self.output.write_bytes(b"existing receipt\n")
        with patch.object(canary, "qualify") as qualify:
            status, _ = self.invoke()
        self.assertEqual(status, 2)
        self.assertEqual(self.output.read_bytes(), b"existing receipt\n")
        qualify.assert_not_called()

    def test_unverified_archive_never_executes_a_payload_or_writes_a_receipt(
        self,
    ) -> None:
        with (
            patch.object(canary.owner, "native_platform", return_value="linux/amd64"),
            patch.object(canary.subprocess, "run") as run,
        ):
            status, errors = self.invoke()
        self.assertEqual(status, 2)
        self.assertIn("independent archive checksum", errors)
        self.assertFalse(self.output.exists())
        run.assert_not_called()

    def test_cli_preserves_owner_symlink_refusal(self) -> None:
        link = self.directory / "linked.gz"
        link.symlink_to(self.archive)
        with (
            patch.object(canary.owner, "native_platform", return_value="linux/amd64"),
            patch.object(canary.subprocess, "run") as run,
        ):
            status, errors = self.invoke(link)
        self.assertEqual(status, 2)
        self.assertIn("bounded regular non-symlink", errors)
        self.assertFalse(self.output.exists())
        run.assert_not_called()

    def test_missing_archive_diagnostic_omits_private_paths(self) -> None:
        with patch.object(canary.owner, "native_platform", return_value="linux/amd64"):
            status, errors = self.invoke(self.directory / "private-missing.gz")
        self.assertEqual(status, 2)
        self.assertIn("FileNotFoundError", errors)
        self.assertNotIn(str(self.directory), errors)
        self.assertFalse(self.output.exists())

    def test_unavailable_native_host_never_executes_an_artifact(self) -> None:
        with (
            patch.object(
                canary.owner,
                "native_platform",
                side_effect=ValueError("native host unavailable"),
            ),
            patch.object(canary.subprocess, "run") as run,
        ):
            status, errors = self.invoke()
        self.assertEqual(status, 2)
        self.assertIn("native host unavailable", errors)
        self.assertFalse(self.output.exists())
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
