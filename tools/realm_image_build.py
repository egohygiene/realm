#!/usr/bin/env python3
"""One Realm base-image build adapter, shared by normal and verification Tasks."""

from __future__ import annotations

import argparse
import datetime as dt
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build_command(
    *, context: Path, architecture: str, revision: str, version: str,
    image: str = "realm-base:validation", builder: str | None = None,
    output: Path | None = None, epoch: int | None = None,
) -> list[str]:
    if architecture not in ("amd64", "arm64"):
        raise ValueError("unsupported architecture")
    command = ["docker"]
    if output is None:
        if builder is not None or epoch is not None:
            raise ValueError("verification options require an OCI output")
        command += ["build"]
    else:
        if not builder or epoch is None or not 0 <= epoch <= 253402300799:
            raise ValueError("OCI verification requires a builder and bounded epoch")
        command += [
            "buildx", "build", "--builder", builder, "--no-cache",
            "--provenance=false", "--sbom=false",
            "--output", "type=oci,dest=" + str(output) + ",rewrite-timestamp=true",
            "--build-arg", "SOURCE_DATE_EPOCH=" + str(epoch),
            "--build-arg", "IMAGE_CREATED=" + dt.datetime.fromtimestamp(
                epoch, dt.timezone.utc
            ).isoformat(timespec="seconds").replace("+00:00", "Z"),
        ]
    command += [
        "--file", str(context / "images/base/Dockerfile"),
        "--platform", "linux/" + architecture, "--progress", "plain", "--pull",
        "--build-arg", "IMAGE_REVISION=" + revision,
        "--build-arg", "IMAGE_VERSION=" + version,
    ]
    if output is None:
        command += ["--tag", image]
    return command + [str(context)]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--architecture", required=True)
    parser.add_argument("--revision", default="local")
    parser.add_argument("--version", default="0.0.0-dev")
    parser.add_argument("--image", default="realm-base:validation")
    args = parser.parse_args()
    try:
        command = build_command(
            context=ROOT, architecture=args.architecture, revision=args.revision,
            version=args.version, image=args.image,
        )
        os.execvp(command[0], command)
    except (ValueError, OSError) as error:
        parser.exit(1, "Realm image build unavailable: " + str(error) + "\n")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
