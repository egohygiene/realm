#!/usr/bin/env python3
# Copyright 2026 Ego Hygiene
# SPDX-License-Identifier: MIT
"""Emit an opt-in YARD/Ruby Dev Container layer over the existing Realm base.

Gem bytes are supplied explicitly and verified offline. Existing base intent,
snapshot trust and the ordinary development user are retained. No application
Gemfile, shell-global gem configuration, pull, build or publication is performed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

from realm_devcontainer import BundleFile, check_bundle, json_bytes, projection_files, read_regular, write_bundle
from realm_profiles import load_profiles, resolve_profile

ROOT = Path(__file__).resolve().parents[1]
PIN = "config/shared-ruby-cli.v1.json"
PROFILE = "ruby-tools"
GEM_SHA256 = "a6e910399e78e613f80ba9add9ba7c394b1a935f083cccbef82903a3d2a26992"


def require(value, message):
    if not value:
        raise ValueError(message)


def load_pin(source):
    raw = read_regular(source, PIN).data
    value = json.loads(raw)
    require(value["schema"] == "realm.shared-ruby-cli/v1" and value["status"] == "experimental"
            and value["profile"] == PROFILE and value["capability"] == "ruby-yard", "shared CLI pin is unsupported")
    gem, runtime = value["gem"], value["runtime"]
    require(gem["name"] == "yard" and gem["version"] == "0.9.37" and gem["license"] == "MIT"
            and gem["sha256"] == GEM_SHA256 and gem["bytes"] == 750592 and gem["runtime_dependencies"] == []
            and gem["url"] == "https://rubygems.org/downloads/yard-0.9.37.gem", "only the reviewed dependency-free YARD pilot is supported")
    require(runtime["version"] == "3.3.8" and runtime["packages"] == {"ruby3.3": "3.3.8-2", "libruby3.3": "3.3.8-2"}
            and runtime["snapshot"] == "https://snapshot.debian.org/archive/debian/20260829T120000Z/",
            "Ruby runtime or snapshot is unsupported")
    return value, raw


def plan(source, profile, platform):
    require(profile == PROFILE, "shared CLI projection requires explicit ruby-tools selection")
    require(platform in ("linux/amd64", "linux/arm64"), "unsupported shared CLI platform")
    pin, raw = load_pin(source)
    catalog = json.loads(read_regular(source, "catalog/capabilities.json").data)
    profiles = load_profiles(source / "profiles")
    resolved, errors = resolve_profile(catalog, profiles, profile, platform, "devcontainer")
    require(not errors and resolved is not None, "shared CLI profile does not resolve")
    base, errors = resolve_profile(catalog, profiles, "base", platform, "devcontainer")
    require(not errors and base is not None, "base profile does not resolve")
    require(set(resolved["packages"]) == set(base["packages"]) | {"apt:ruby3.3", "apt:libruby3.3"},
            "shared CLI projection would drop or add undeclared package intent")
    expected = {"name": "yard-gem", "capability": "ruby-yard", "version": pin["gem"]["version"],
                "source": pin["gem"]["url"] + "@sha256:" + pin["gem"]["sha256"]}
    require(resolved["artifacts"] == [expected], "shared CLI artifacts differ from the reviewed gem")
    return {"schema": "realm.shared-ruby-cli-plan/v1", "status": "source-plan",
            "profile": profile, "platform": platform, "resolved": resolved,
            "pin_sha256": hashlib.sha256(raw).hexdigest(), "gem": pin["gem"], "runtime": pin["runtime"],
            "consumer_manifest_required": False, "global_gem_environment_changed": False,
            "native_image_qualification": "not-run", "publication_authorized": False}


def bundle(source, profile, platform, gem_archive):
    selected = plan(source, profile, platform)
    pin, pin_raw = load_pin(source)
    require(not gem_archive.is_symlink() and gem_archive.is_file()
            and gem_archive.stat().st_size == pin["gem"]["bytes"], "gem must be the exact bounded regular artifact")
    gem = gem_archive.read_bytes()
    require(hashlib.sha256(gem).hexdigest() == pin["gem"]["sha256"], "gem artifact SHA-256 mismatch")
    files = projection_files(source, "base", platform)
    # Verify that the base and new projections observed the same canonical catalog.
    base_manifest = json.loads(files["projection.v1.json"].data)
    catalog_raw = read_regular(source, "catalog/capabilities.json").data
    require(files["catalog/capabilities.json"].data == catalog_raw,
            "canonical catalog changed during projection")
    base_packages = json.loads(files["resolved-profile.v1.json"].data)["packages"]
    require(set(selected["resolved"]["packages"]) == set(base_packages) | {"apt:ruby3.3", "apt:libruby3.3"},
            "base package intent changed during projection")
    files[PIN] = BundleFile(pin_raw)
    profile_path = "profiles/" + PROFILE + ".profile.json"
    files[profile_path] = read_regular(source, profile_path)
    files["tooling/yard-0.9.37.gem"] = BundleFile(gem)
    for executable in ("yard", "yardoc"):
        wrapper = ("#!/bin/sh\n# Copyright 2026 Ego Hygiene\n# SPDX-License-Identifier: MIT\n"
            "GEM_HOME=/opt/realm/shared-gems GEM_PATH=/opt/realm/shared-gems \\\n"
            "exec /usr/bin/ruby3.3 /opt/realm/shared-gems/gems/yard-0.9.37/bin/" + executable + ' "$@"\n')
        files["tooling/bin/" + executable] = BundleFile(wrapper.encode(), 0o755)
    packages = " ".join(name + "=" + version for name, version in sorted(pin["runtime"]["packages"].items()))
    require(re.fullmatch(r"[A-Za-z0-9:.=+ -]+", packages), "invalid fixed runtime package arguments")
    snapshot = pin["runtime"]["snapshot"]
    sources = ("Types: deb\nURIs: " + snapshot + "\nSuites: trixie\nComponents: main\n"
               "Signed-By: /usr/share/keyrings/debian-archive-keyring.pgp\nCheck-Valid-Until: no\n")
    files["tooling/ruby.sources"] = BundleFile(sources.encode())
    layer = ("\n\n# Explicit experimental shared CLI layer; preserve the complete Realm base above.\n"
        "USER root\nCOPY tooling /tmp/realm-shared-cli\n"
        "RUN set -eu; \\\n"
        "    apt-get -o Dir::Etc::sourcelist=/tmp/realm-shared-cli/ruby.sources -o Dir::Etc::sourceparts=- update; \\\n"
        "    apt-get -o Dir::Etc::sourcelist=/tmp/realm-shared-cli/ruby.sources -o Dir::Etc::sourceparts=- install --yes --no-install-recommends " + packages + "; \\\n"
        "    printf '%s  %s\\n' '" + GEM_SHA256 + "' /tmp/realm-shared-cli/yard-0.9.37.gem | sha256sum --check --strict; \\\n"
        "    /usr/bin/gem3.3 install --local --no-document --install-dir /opt/realm/shared-gems --bindir /opt/realm/shared-gems/bin /tmp/realm-shared-cli/yard-0.9.37.gem; \\\n"
        "    install --mode=0755 /tmp/realm-shared-cli/bin/yard /usr/local/bin/yard; \\\n"
        "    install --mode=0755 /tmp/realm-shared-cli/bin/yardoc /usr/local/bin/yardoc; \\\n"
        "    rm -rf /tmp/realm-shared-cli /var/lib/apt/lists/*\n"
        'LABEL org.opencontainers.image.title="Realm Ruby tools (experimental)"\n'
        "USER vscode\n"
        "RUN set -eu; yard --version; \\\n"
        "    mkdir /tmp/realm-yard-smoke; cd /tmp/realm-yard-smoke; \\\n"
        "    printf '%s\\n' '# A disposable shared-tool fixture.' 'class RealmFixture; end' > fixture.rb; \\\n"
        "    yardoc --no-output --no-save fixture.rb; cd /; rm -rf /tmp/realm-yard-smoke\n")
    files["images/base/Dockerfile"] = BundleFile(files["images/base/Dockerfile"].data + layer.encode())
    config = json.loads(files[".devcontainer/devcontainer.json"].data)
    config["name"] = "Realm Ruby tools (experimental; " + platform + ")"
    files[".devcontainer/devcontainer.json"] = BundleFile(json_bytes(config))
    files["resolved-profile.v1.json"] = BundleFile(json_bytes(selected["resolved"]))
    files["README.md"] = BundleFile(("# Experimental Realm shared YARD CLI\n\n"
        "Build this generated Dev Container on its selected native platform. The ordinary vscode user\n"
        "must run `yard --version` and the embedded disposable documentation smoke.\n"
        "The language-neutral base is retained; Ruby3.3.8 and YARD0.9.37 are image tooling, not application dependencies.\n"
        "The fixed gem has no runtime dependencies; no consumer Gemfile is created. GEM_HOME/GEM_PATH apply only to each wrapper process.\n"
        "Source generation and checksum verification are not an image, terminal or native-platform result.\n").encode())
    # Replace the base-only result marker rather than relabeling it as new image proof.
    files.pop("projection.v1.json")
    manifest = {"schema": "realm.shared-ruby-cli-bundle/v1", "status": "generated-source",
                "profile": profile, "platform": platform, "base_source_identity": base_manifest["source_identity"],
                "pin_sha256": selected["pin_sha256"], "resolved_sha256": hashlib.sha256(files["resolved-profile.v1.json"].data).hexdigest(),
                "files": [{"path": name, "sha256": hashlib.sha256(item.data).hexdigest(), "mode": f"{item.mode:04o}"}
                          for name, item in sorted(files.items())],
                "native_image_qualification": "not-run", "published": False}
    files["shared-cli-bundle.v1.json"] = BundleFile(json_bytes(manifest))
    require(sum(len(item.data) for item in files.values()) <= 8 * 1024 * 1024, "shared CLI bundle exceeds its byte limit")
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "generate", "check"))
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--platform", required=True)
    parser.add_argument("--gem-archive", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "plan":
            print(json.dumps(plan(args.source, args.profile, args.platform), sort_keys=True))
        else:
            require(args.gem_archive is not None and args.output is not None, "generation/check require explicit artifact and output")
            files = bundle(args.source, args.profile, args.platform, args.gem_archive)
            if args.action == "generate":
                write_bundle(args.output, files)
            else:
                errors = check_bundle(args.output, files)
                require(not errors, "shared CLI bundle differs from current selected inputs")
        return 0
    except (ValueError, OSError, KeyError, TypeError):
        print("Realm shared Ruby CLI selection or source is unavailable; no image was built", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
