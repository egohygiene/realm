#!/usr/bin/env python3
"""Explicit offline native cheat acceptance in a disposable home and real PTY.

Copyright 2026 Ego Hygiene
SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import pty
import select
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import realm_cheat as owner

ROOT = Path(__file__).resolve().parents[1]


def interactive(startup: Path, environment: dict[str, str]) -> bytes:
    """Give Readline an actual Tab without attaching to the user's terminal."""
    pid, master = pty.fork()
    if pid == 0:
        os.execve(
            "/bin/bash",
            ["/bin/bash", "--noprofile", "--rcfile", str(startup), "-i"],
            environment,
        )
    transcript = bytearray()
    try:
        os.write(
            master,
            b'cheat --v\t\ncomplete -p cheat\nsource "$HOME/.bashrc"\n'
            b'source "$HOME/.bashrc"\ncomplete -p cheat\nexit\n',
        )
        deadline = time.monotonic() + 15
        eof = False
        while time.monotonic() < deadline:
            if not eof and select.select([master], [], [], 0.1)[0]:
                try:
                    chunk = os.read(master, 65536)
                except OSError:
                    chunk = b""
                if chunk:
                    transcript.extend(chunk)
                    if len(transcript) > 1024 * 1024:
                        raise ValueError("interactive output exceeded its bound")
                else:
                    eof = True
            elif eof:
                time.sleep(0.01)
            ended, status = os.waitpid(pid, os.WNOHANG)
            if ended:
                pid = None
                if os.waitstatus_to_exitcode(status) != 0:
                    raise ValueError("interactive Bash returned a nonzero status")
                return bytes(transcript)
        raise ValueError("interactive Bash timed out")
    finally:
        if pid is not None:
            os.killpg(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
        os.close(master)


def qualify(archives: dict[str, Path]) -> dict:
    """Exercise only the pinned native release; never download or emulate."""
    target = owner.native_platform()
    pin = owner.load_pin()
    checks = []

    def require(name: str, condition: bool) -> None:
        if not condition:
            raise ValueError(name)
        checks.append({"name": name, "outcome": "passed"})

    artifacts = {}
    for platform_name, archive in archives.items():
        data = owner.read_archive(archive)
        selected = pin["artifacts"][platform_name]
        require(
            platform_name + ": independent archive checksum",
            hashlib.sha256(data).hexdigest() == selected["sha256"],
        )
        payload = owner.executable(data, selected, platform_name)
        artifacts[platform_name] = {
            "archive_sha256": hashlib.sha256(data).hexdigest(),
            "executable_sha256": hashlib.sha256(payload).hexdigest(),
            "archive_bytes": len(data),
            "executable_bytes": len(payload),
            "execution": "not-run",
        }

    with tempfile.TemporaryDirectory(prefix="realm-cheat-canary-") as temporary:
        home = Path(temporary)
        environment = {
            "HOME": str(home),
            "XDG_DATA_HOME": str(home / "data"),
            "XDG_CONFIG_HOME": str(home / "config"),
            "PATH": "/usr/bin:/bin",
            "TERM": "xterm-256color",
            "PS1": "realm-proof> ",
            "PAGER": "cat",
            "EDITOR": "true",
            "LC_ALL": "C.UTF-8",
        }

        def invoke(
            arguments: list[str], expected: int = 0
        ) -> subprocess.CompletedProcess:
            result = subprocess.run(
                arguments,
                cwd=ROOT,
                env=environment,
                capture_output=True,
                timeout=30,
                check=False,
            )
            require("controlled subprocess status", result.returncode == expected)
            return result

        startup = home / ".bashrc"
        startup.write_text("# synthetic local preamble\n", encoding="utf-8")
        command = [sys.executable, str(ROOT / "tools/realm_cheat.py")]
        for platform_name, archive in archives.items():
            result = invoke(
                command
                + ["verify", "--platform", platform_name, "--archive", str(archive)]
            )
            require(
                platform_name + ": owner CLI admission",
                json.loads(result.stdout)["status"] == "verified",
            )
        install = command + ["bootstrap", "--archive", str(archives[target])]
        first = json.loads(invoke(install).stdout)
        require(
            "fresh native bootstrap",
            first["status"] == "installed" and first["configuration"] == "created",
        )
        prefix = Path(first["prefix"])
        binary = prefix / "bin/cheat"
        config = home / "config/cheat/conf.yml"
        personal = home / "data/cheat/personal/synthetic-personal"
        version = invoke([str(binary), "--version"]).stdout.decode().strip()
        require("native version", version == pin["version"])
        require(
            "native sheet listing", b"realm" in invoke([str(binary), "--list"]).stdout
        )
        require(
            "native bundled example",
            b"Realm command reference" in invoke([str(binary), "realm"]).stdout,
        )
        completion = invoke([str(binary), "--completion", "bash"]).stdout
        require(
            "native upstream completion identity",
            hashlib.sha256(completion).hexdigest() == pin["completion_sha256"],
        )
        require("private configuration mode", config.stat().st_mode & 0o777 == 0o600)
        require(
            "private personal directory mode",
            personal.parent.stat().st_mode & 0o777 == 0o700,
        )
        config.write_text(
            config.read_text(encoding="utf-8") + "# synthetic annotation\n",
            encoding="utf-8",
        )
        personal.write_text(
            "# Synthetic personal sheet\nprintf synthetic\n", encoding="utf-8"
        )
        preserved = {path: path.read_bytes() for path in (startup, config, personal)}
        inode = binary.stat().st_ino
        second = json.loads(invoke(install).stdout)
        require(
            "repeat installation unchanged",
            second["status"] == "unchanged" and binary.stat().st_ino == inode,
        )
        require(
            "configuration personal sheet and startup preserved",
            all(path.read_bytes() == data for path, data in preserved.items()),
        )
        require(
            "one managed startup block",
            startup.read_text(encoding="utf-8").count(owner.BEGIN) == 1,
        )
        require(
            "personal sheet listed",
            b"synthetic-personal" in invoke([str(binary), "--list"]).stdout,
        )
        require(
            "personal sheet readable",
            b"printf synthetic" in invoke([str(binary), "synthetic-personal"]).stdout,
        )
        result = invoke(
            [
                "/bin/bash",
                "--noprofile",
                "--norc",
                "-c",
                'before=$PATH; . "$1"; test "$before" = "$PATH" && test -z "${_REALM_CHEAT_LOADED-}"',
                "proof",
                str(prefix / "activate.bash"),
            ]
        )
        require(
            "noninteractive activation quiet", not result.stdout and not result.stderr
        )
        transcript = interactive(startup, environment)
        require("actual Tab completes version", version.encode() in transcript)
        require(
            "completion survives repeated sourcing",
            transcript.count(b"complete -o default -F __start_cheat cheat") == 2,
        )
        require(
            "no interactive helper errors",
            not any(
                marker in transcript
                for marker in (
                    b"command not found",
                    b"syntax error",
                    b"No such file",
                    b"cannot set terminal",
                    b"no job control",
                )
            ),
        )
        corrupted = home / "corrupted.gz"
        corrupted.write_bytes(b"corrupted synthetic archive")
        refused = home / "refused-install"
        result = invoke(
            command
            + ["bootstrap", "--archive", str(corrupted), "--prefix", str(refused)],
            2,
        )
        require(
            "changed archive refused before install",
            not refused.exists() and b"SHA-256 mismatch" in result.stderr,
        )
        require(
            "refusal preserves user state",
            all(path.read_bytes() == data for path, data in preserved.items()),
        )
        artifacts[target]["execution"] = "native-passed"
        artifacts[target]["version_output"] = version
        artifacts[target]["interactive_transcript_sha256"] = hashlib.sha256(
            transcript
        ).hexdigest()

    revision = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    producers = ["tools/realm_cheat.py", "config/cheat.v1.json"]
    producers.extend(
        str(path.relative_to(ROOT))
        for path in sorted((ROOT / "config/cheat").iterdir())
        if path.is_file()
    )
    producer_hashes = {
        path: hashlib.sha256((ROOT / path).read_bytes()).hexdigest()
        for path in producers
    }
    for path in producers:
        committed = subprocess.check_output(
            ["git", "show", revision + ":" + path], cwd=ROOT
        )
        require(
            "owner input matches recorded revision: " + path,
            hashlib.sha256(committed).hexdigest() == producer_hashes[path],
        )
    return {
        "schema_version": "realm.cheat-source-qualification/v1",
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "owner_source_revision": revision,
        "owner_files_sha256": producer_hashes,
        "canary_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "platform": target,
        "artifacts": artifacts,
        "checks": checks,
        "limitations": [
            "Only the actual native Linux architecture executes; other archive admission is not native execution.",
            "No new Realm image build, Dev Container, Nix/workstation renderer or host-editor acceptance.",
            "No publication, signature or independent publisher authentication.",
            "Disposable user state, private paths and raw PTY transcript excluded.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-amd64", type=Path, required=True)
    parser.add_argument("--archive-arm64", type=Path, required=True)
    parser.add_argument(
        "--output", type=Path, required=True, help="New JSON receipt; never overwritten"
    )
    arguments = parser.parse_args()
    try:
        if os.path.lexists(arguments.output):
            raise ValueError("receipt already exists")
        report = qualify(
            {
                "linux/amd64": arguments.archive_amd64.absolute(),
                "linux/arm64": arguments.archive_arm64.absolute(),
            }
        )
        descriptor = os.open(
            arguments.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
        )
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, sort_keys=True)
            stream.write("\n")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        # Paths and subprocess output remain outside the public diagnostic.
        detail = str(error) if type(error) is ValueError else type(error).__name__
        print("cheat native canary failed: " + detail, file=sys.stderr)
        return 2
    print(
        json.dumps(
            {
                "status": "passed",
                "platform": report["platform"],
                "checks": len(report["checks"]),
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
