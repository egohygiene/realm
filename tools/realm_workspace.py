#!/usr/bin/env python3
"""Local catalog-to-workspace projection. Existing repositories remain read-only.

Catalog validation is a separately supplied, exact-input owner declaration.
Realm neither refreshes the canonical registry nor resolves native environments.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import ctypes
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

# The consumer adapter imports this engine. Keep one error/type identity when
# this file is invoked as a script, so coded refusals never escape as tracebacks.
if __name__ == "__main__":
    sys.modules.setdefault("realm_workspace", sys.modules[__name__])

ROOT = Path(__file__).resolve().parents[1]
LIMIT = 2 * 1024 * 1024
REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
IDENTITY = re.compile(r"^[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*$")
HEX40 = re.compile(r"^[a-f0-9]{40}$")
HEX64 = re.compile(r"^[a-f0-9]{64}$")


class WorkspaceError(ValueError):
    """Errors contain stable codes, never input text, paths or Git stderr."""


def require(condition, code="workspace.invalid-input"):
    if not condition:
        raise WorkspaceError(code)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "workspace.duplicate-key")
        result[key] = value
    return result


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def sha(value):
    return hashlib.sha256(value).hexdigest()


def no_links(path):
    path = Path(os.path.abspath(path))
    for part in (path, *path.parents):
        if part.exists() or part.is_symlink():
            require(not part.is_symlink(), "workspace.symlink")
    return path


def read_bytes(path):
    require(hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_NONBLOCK"), "workspace.host-unqualified")
    path = no_links(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= LIMIT)
        raw = stream.read(LIMIT + 1)
    require(len(raw) <= LIMIT)
    return raw


def load(path):
    return decode(read_bytes(path))


def decode(raw):
    return json.loads(raw, object_pairs_hook=unique,
                      parse_constant=lambda _: require(False))


def grammar(value, schema, definitions=None):
    """Small closed evaluator for these trusted local schemas only."""
    require(set(schema) <= {"$schema", "$id", "title", "type", "const", "enum", "$ref", "$defs",
                            "anyOf", "properties", "required", "additionalProperties", "items",
                            "maxItems", "maxLength", "pattern", "minimum", "maximum"},
            "workspace.unsupported-schema-keyword")
    definitions = definitions or schema.get("$defs", {})
    if "$ref" in schema:
        reference = schema["$ref"]
        if reference.startswith("#/$defs/"):
            return grammar(value, definitions[reference.split("/")[-1]], definitions)
        require(reference in {"consumer-workspace-context.v1.schema.json", "generated-workspace.v1.schema.json"},
                "workspace.unsupported-schema-reference")
        return grammar(value, load(ROOT / "schemas" / reference))
    if "anyOf" in schema:
        for option in schema["anyOf"]:
            try:
                grammar(value, option, definitions)
                return
            except WorkspaceError:
                pass
        raise WorkspaceError("workspace.invalid-input")
    kind = schema.get("type")
    matches = {"object": isinstance(value, dict), "array": isinstance(value, list),
               "string": isinstance(value, str), "integer": type(value) is int,
               "boolean": type(value) is bool, "null": value is None}
    require(kind is None or matches.get(kind, False))
    if "const" in schema:
        require(type(value) is type(schema["const"]) and value == schema["const"])
    if "enum" in schema:
        require(value in schema["enum"])
    if isinstance(value, dict):
        props = schema.get("properties", {})
        require(set(schema.get("required", [])) <= value.keys())
        require(schema.get("additionalProperties", True) or value.keys() <= props.keys())
        for key in value.keys() & props.keys():
            grammar(value[key], props[key], definitions)
    elif isinstance(value, list):
        require(len(value) <= schema.get("maxItems", LIMIT))
        for item in value:
            grammar(item, schema.get("items", {}), definitions)
    elif isinstance(value, str):
        require(len(value) <= schema.get("maxLength", LIMIT))
        require("pattern" not in schema or re.search(schema["pattern"], value) is not None)
    elif type(value) is int:
        require(schema.get("minimum", -LIMIT) <= value <= schema.get("maximum", LIMIT))


def check(value, name):
    grammar(value, load(ROOT / "schemas" / (name + ".v1.schema.json")))
    return value


def repository(value):
    require(isinstance(value, str) and REPOSITORY.fullmatch(value))
    owner, name = value.lower().split("/")
    require(owner not in {".", ".."} and name not in {".", ".."})
    return owner + "/" + name


def slot(value):
    value = repository(value)
    return value.replace("/", "--") + "--" + sha(value.encode())[:12]


def utc(value):
    require(isinstance(value, str) and value.endswith("Z"), "workspace.clock")
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00")
        require(parsed.tzinfo is not None, "workspace.clock")
        return parsed
    except ValueError:
        raise WorkspaceError("workspace.clock") from None


def external_path(path):
    """Local machine configuration/projections cannot enter any repository."""
    path = no_links(path)
    for parent in (path.parent, *path.parent.parents):
        require(not (parent / ".git").exists(), "workspace.output-inside-repository")
    return path


def new_file(path, raw):
    require(hasattr(os, "O_NOFOLLOW"), "workspace.host-unqualified")
    path = external_path(path)
    require(path.parent.is_dir(), "workspace.output-parent-missing")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(raw)


def load_config(path):
    path = external_path(path)
    require(os.name != "posix" or path.stat().st_mode & 0o077 == 0,
            "workspace.config-permissions")
    return validate_config(check(load(path), "workspace-local-config"))


def validate_config(config):
    check(config, "workspace-local-config")
    require(config["profile"] is None or config["profile"]["id"] == config["consumer_id"],
            "workspace.consumer-binding")
    require((config["profile"] is None) == (config["distribution"] is None),
            "workspace.incomplete-bindings")
    for key in ("root", "state_directory"):
        require(Path(config[key]).is_absolute(), "workspace.absolute-local-root-required")
        external_path(Path(config[key]) / "placeholder")
    seen = set()
    for item in config["existing_clones"]:
        name = repository(item["repository"])
        require(name not in seen, "workspace.duplicate-repository")
        require(Path(item["root"]).is_absolute(), "workspace.absolute-local-root-required")
        no_links(item["root"])
        seen.add(name)
    require(len({repository(x["repository"]) for x in config["classifications"]})
            == len(config["classifications"]), "workspace.duplicate-repository")
    require(len(config["extensions"]) == len(set(config["extensions"])))
    require(no_links(config["root"]) != no_links(config["state_directory"]),
            "workspace.root-state-collision")
    if "consumer_inputs" in config:
        require(config["profile"] is not None, "workspace.incomplete-bindings")
        for path in config["consumer_inputs"].values():
            require(Path(path).is_absolute(), "workspace.absolute-local-root-required")
            no_links(path)
    return config


def git_env():
    env = {key: os.environ[key] for key in ("PATH", "LANG", "LC_ALL", "TMPDIR",
                                          "SSL_CERT_FILE", "SSL_CERT_DIR", "GIT_SSL_CAINFO",
                                          "HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY",
                                          "https_proxy", "http_proxy", "all_proxy", "no_proxy")
           if key in os.environ}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0",
               GIT_ASKPASS="false", GIT_SSH_COMMAND="false")
    return env


def process(command, *, timeout=10, env=None):
    """Bound both pipes and terminate only the process group created here."""
    child = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             stdin=subprocess.DEVNULL, env=env, start_new_session=True)
    buffers = {child.stdout: bytearray(), child.stderr: bytearray()}
    selector = selectors.DefaultSelector()
    for pipe in buffers:
        os.set_blocking(pipe.fileno(), False)
        selector.register(pipe, selectors.EVENT_READ)
    deadline = time.monotonic() + timeout
    completed = False
    try:
        while selector.get_map():
            require(time.monotonic() < deadline, "workspace.process-timeout")
            for key, _ in selector.select(min(0.1, max(0, deadline - time.monotonic()))):
                chunk = os.read(key.fileobj.fileno(), 65536)
                if not chunk:
                    selector.unregister(key.fileobj)
                else:
                    buffers[key.fileobj].extend(chunk)
                    require(sum(map(len, buffers.values())) <= LIMIT, "workspace.process-output-limit")
        result = child.wait(timeout=max(0.01, deadline - time.monotonic())), bytes(buffers[child.stdout])
        completed = True
        return result
    finally:
        selector.close()
        if not completed or child.poll() is None:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait()
        for pipe in buffers:
            pipe.close()


def git(path, *arguments, extra=()):
    command = ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=" + os.devnull,
               "-c", "credential.helper=", "-c", "core.attributesFile=" + os.devnull,
               "-c", "protocol.ext.allow=never", "-c", "protocol.file.allow=never",
               "-c", "protocol.ssh.allow=never", *extra, "-C", str(path), *arguments]
    return process(command, env=git_env())


def origin_identity(value):
    value = value.strip()
    if value.startswith("git@github.com:"):
        name = value[len("git@github.com:"):]
    else:
        parsed = urlsplit(value)
        require(parsed.scheme == "https" and parsed.hostname == "github.com"
                and parsed.username is None and parsed.password is None
                and not parsed.query and not parsed.fragment, "workspace.remote-mismatch")
        name = parsed.path.lstrip("/")
    if name.endswith(".git"):
        name = name[:-4]
    return repository(name)


def empty_inspection(status, diagnostic):
    return {"status": status, "head": None, "branch": None, "dirty": False,
            "ahead": None, "behind": None, "worktree": False,
            "fingerprint": sha((status + diagnostic).encode()),
            "diagnostics": [diagnostic]}


def inspect_repository(path, expected_repository):
    try:
        path = no_links(path)
        if not path.exists():
            return empty_inspection("missing", "workspace.missing")
        require(path.is_dir() and (path / ".git").exists(), "workspace.not-clone")
        code, top = git(path, "rev-parse", "--show-toplevel")
        require(code == 0 and Path(os.fsdecode(top).strip()) == path, "workspace.not-root")
        require(not (path / ".git").is_symlink(), "workspace.symlink")
        code, raw = git(path, "config", "--local", "--get", "remote.origin.url")
        require(code == 0 and origin_identity(os.fsdecode(raw)) == repository(expected_repository),
                "workspace.remote-mismatch")
        worktree = (path / ".git").is_file()
        if worktree:
            code, common = git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
            code2, gitdir = git(path, "rev-parse", "--path-format=absolute", "--git-dir")
            common, gitdir = no_links(os.fsdecode(common).strip()), no_links(os.fsdecode(gitdir).strip())
            require(code == code2 == 0 and gitdir.is_relative_to(common / "worktrees"),
                    "workspace.unsafe-worktree")
        # Local filters are user programs. Read their names, then explicitly disable
        # all clean/process/smudge hooks before asking Git to inspect working files.
        code, filters = git(path, "config", "--includes", "--name-only", "--get-regexp",
                            r"^filter\..*\.(clean|process|smudge|required)$")
        extra = []
        for key in os.fsdecode(filters).splitlines():
            require(re.fullmatch(r"filter[.][A-Za-z0-9_.-]+[.](clean|process|smudge|required)", key))
            extra += ["-c", key + ("=false" if key.endswith(".required") else "=")]
        code, status_raw = git(path, "status", "--porcelain=v1", "-z", extra=extra)
        require(code == 0, "workspace.git-unavailable")
        code, head = git(path, "rev-parse", "--verify", "HEAD")
        require(code == 0 and re.fullmatch(rb"[a-f0-9]{40,64}\n?", head), "workspace.unborn")
        _, branch = git(path, "symbolic-ref", "--quiet", "--short", "HEAD")
        code, counts = git(path, "rev-list", "--left-right", "--count", "HEAD...@{upstream}")
        ahead = behind = None
        diagnostics = []
        if code == 0:
            ahead, behind = map(int, counts.split())
        else:
            diagnostics.append("workspace.upstream-unknown")
        dirty = bool(status_raw)
        divergent = bool(ahead and behind)
        if divergent:
            diagnostics.append("workspace.divergent")
        if behind:
            diagnostics.append("workspace.behind-upstream")
        if dirty:
            diagnostics.append("workspace.dirty")
        state = "dirty" if dirty else "divergent" if divergent else "ready"
        return {"status": state, "head": head.decode().strip(),
                "branch": os.fsdecode(branch).strip() or None, "dirty": dirty,
                "ahead": ahead, "behind": behind, "worktree": worktree,
                "fingerprint": sha(status_raw + head + branch + raw + counts),
                "diagnostics": sorted(set(diagnostics))}
    except (WorkspaceError, OSError, ValueError, subprocess.SubprocessError):
        return empty_inspection("invalid", "workspace.invalid-clone")


def locate(config, name):
    explicit = {repository(x["repository"]): Path(x["root"]) for x in config["existing_clones"]}
    if name in explicit:
        result = inspect_repository(explicit[name], name)
        if result["status"] == "missing":
            result = empty_inspection("moved", "workspace.explicit-root-missing")
        return explicit[name], "explicit", result
    owner, short = name.split("/")
    root = Path(config["root"])
    candidates = [(root / slot(name), "slot"), (root / owner / short, "owner-name"),
                  (root / short, "short-name")]
    found = [(p, label, inspect_repository(p, name)) for p, label in candidates if p.exists() or p.is_symlink()]
    valid = [item for item in found if item[2]["status"] in {"ready", "dirty", "divergent"}]
    if len(valid) == 1:
        return valid[0]
    if len(valid) > 1:
        return candidates[0][0], "slot", empty_inspection("invalid", "workspace.ambiguous-clones")
    if found:
        return found[0]
    return candidates[0][0], "slot", empty_inspection("missing", "workspace.missing")


def catalog_input(catalog_path, receipt_path, config=None, as_of=None):
    raw = read_bytes(catalog_path)
    catalog = decode(raw)
    if isinstance(catalog, dict) and catalog.get("schema_version") == "realm.consumer-workspace-catalog/v1":
        require(config is not None and "consumer_inputs" in config, "workspace.consumer-inputs-required")
        require(no_links(catalog_path) == no_links(config["consumer_inputs"]["catalog"]),
                "workspace.consumer-catalog-binding")
        import realm_consumer_workspace
        return realm_consumer_workspace.catalog_input(raw, config, as_of)
    require(config is None or "consumer_inputs" not in config, "workspace.unsupported-catalog-dialect")
    require(receipt_path is not None, "workspace.catalog-receipt")
    receipt = load(receipt_path)
    require(set(receipt) == {"schema_version", "catalog_contract", "validator_owner",
                            "validator_sha256", "source_revision", "source_sha256",
                            "result", "visibility", "validation_scope"}, "workspace.catalog-receipt")
    require(receipt["schema_version"] == "realm.workspace-catalog-validation/v1"
            and receipt["result"] == "valid"
            and HEX40.fullmatch(receipt["source_revision"])
            and HEX64.fullmatch(receipt["validator_sha256"])
            and receipt["source_sha256"] == sha(raw), "workspace.catalog-binding")
    require(receipt["catalog_contract"] == "https://egohygiene.io/schemas/hygiene/repository-catalog.v1.schema.json"
            and repository(receipt["validator_owner"]) == "egohygiene/hygiene",
            "workspace.unsupported-catalog-dialect")
    require(receipt["validation_scope"] in {"owner-native-source", "synthetic-adapter-fixture"},
            "workspace.catalog-receipt")
    require(receipt["visibility"] in {"public", "private", "internal"}, "workspace.catalog-receipt")
    require(isinstance(catalog, dict) and catalog.get("schema_version") == "1.0.0"
            and isinstance(catalog.get("repositories"), list)
            and len(catalog["repositories"]) <= 256, "workspace.catalog-shape")
    names = [repository(item["full_name"]) for item in catalog["repositories"]]
    require(len(names) == len(set(names)), "workspace.duplicate-repository")
    require(catalog.get("repository_count") == len(names), "workspace.catalog-shape")
    for item, name in zip(catalog["repositories"], names):
        require(isinstance(item, dict) and isinstance(item.get("name"), str)
                and item["name"].lower() == name.split("/")[1]
                and item.get("visibility") in {"public", "private", "internal"}
                and isinstance(item.get("public_observation", {}), dict),
                "workspace.catalog-shape")
    owner = catalog.get("organization")
    require(isinstance(owner, str) and all(n.split("/")[0] == owner.lower() for n in names),
            "workspace.catalog-owner")
    require(receipt["validation_scope"] != "owner-native-source" or owner == "egohygiene",
            "workspace.catalog-owner")
    return catalog, receipt


def make_plan(config, catalog_path, receipt_path, filters, as_of):
    validate_config(config)
    clock = utc(as_of)
    catalog, receipt = catalog_input(catalog_path, receipt_path, config, as_of)
    require(set(filters) == {"include", "exclude", "classes", "include_archived", "include_private", "offline"})
    include, exclude = set(map(repository, filters["include"])), set(map(repository, filters["exclude"]))
    names = {repository(x["full_name"]) for x in catalog["repositories"]}
    require(include <= names and exclude <= names and not include & exclude, "workspace.unknown-filter")
    require(len(filters["include"]) == len(include) and len(filters["exclude"]) == len(exclude))
    hints = {repository(x["repository"]): x["class"] for x in config["classifications"]}
    require(hints.keys() <= names, "workspace.unknown-classification")
    freshness = "not-assessed"
    observed = catalog.get("observed_at", "")
    if config["catalog_max_age_days"] is not None:
        try:
            observation = datetime.fromisoformat(observed.replace("Z", "+00:00"))
            observation = observation.replace(tzinfo=timezone.utc) if observation.tzinfo is None else observation.astimezone(timezone.utc)
            age = (clock - observation).days
            freshness = "stale" if age < 0 or age > config["catalog_max_age_days"] else "fresh"
        except (ValueError, TypeError):
            freshness = "unknown"
    source = {"revision": receipt["source_revision"], "sha256": receipt["source_sha256"],
              "contract": receipt["catalog_contract"], "validator_owner": receipt["validator_owner"],
              "validator_sha256": receipt["validator_sha256"], "observed_at": observed,
              "visibility": receipt["visibility"], "freshness": freshness,
              "validation": "owner-declaration-not-authenticated",
              "validation_scope": receipt["validation_scope"]}
    entries = []
    for item in sorted(catalog["repositories"], key=lambda x: repository(x["full_name"])):
        name = repository(item["full_name"])
        visibility = item.get("visibility", "unknown")
        require(visibility in {"public", "private", "internal", "unknown"})
        archived = item.get("public_observation", {}).get("archived", item.get("archived"))
        require(type(archived) is bool or archived is None)
        klass = hints.get(name, item.get("repository_class"))
        require(klass is None or isinstance(klass, str) and IDENTITY.fullmatch(klass))
        selected, reason = True, "workspace.selected"
        if (include and name not in include) or name in exclude:
            selected, reason = False, "workspace.filtered"
        elif filters["classes"] and klass not in filters["classes"]:
            selected, reason = False, "workspace.class-filtered"
        elif archived is True and not filters["include_archived"]:
            selected, reason = False, "workspace.archived"
        elif visibility != "public" and not filters["include_private"]:
            selected, reason = False, "workspace.visibility-filtered"
        path, location, inspection = locate(config, name) if selected else (
            Path(config["root"]) / slot(name), "slot", empty_inspection("missing", "workspace.not-inspected"))
        action = "exclude"
        if selected:
            if inspection["status"] in {"ready", "dirty", "divergent"}:
                action = "reuse"
            elif inspection["status"] == "missing" and visibility == "public" and archived is False and not filters["offline"]:
                if receipt["validation_scope"] == "consumer-local-source":
                    action = "blocked"
                    inspection = empty_inspection("inaccessible", "workspace.consumer-clone-unqualified")
                else:
                    action = "clone"
            else:
                action = "blocked"
                if visibility != "public" and inspection["status"] == "missing":
                    inspection = empty_inspection("inaccessible", "workspace.private-auth-unavailable")
                elif archived is None and inspection["status"] == "missing":
                    inspection = empty_inspection("inaccessible", "workspace.archive-state-unknown")
        entries.append({"repository": name, "class": klass,
                        "class_source": "consumer-local-hint" if name in hints else "catalog" if klass else "unknown",
                        "visibility": visibility, "archived": archived, "slot": slot(name),
                        "location": location, "selected": selected, "reason": reason,
                        "action": action, "inspection": inspection})
    host = "linux" if sys.platform == "linux" else "blocked-macos" if sys.platform == "darwin" else "blocked-windows" if os.name == "nt" else "blocked-other"
    plan = {"schema_version": "realm.workspace-plan/v1", "consumer_id": config["consumer_id"],
            "profile": config["profile"], "distribution": config["distribution"],
            "catalog": source, "config_sha256": sha(canonical(config)), "filters": filters,
            "as_of": as_of, "host": host, "repositories": entries,
            "native_context": "unqualified-bindings" if config["profile"] else "not-selected"}
    if "consumer_context" in receipt:
        plan["consumer_context"] = receipt["consumer_context"]
        plan["native_context"] = "consumer-declarations-only"
    plan["plan_id"] = sha(canonical(plan))
    return check(plan, "workspace-plan")


def verify_plan(plan):
    check(plan, "workspace-plan")
    require(("consumer_context" in plan) == (plan["native_context"] == "consumer-declarations-only"),
            "workspace.consumer-context")
    require(plan["plan_id"] == sha(canonical({k: v for k, v in plan.items() if k != "plan_id"})),
            "workspace.plan-integrity")


def state_paths(config):
    directory = no_links(config["state_directory"])
    identity = config["consumer_id"]
    return directory, directory / (identity + ".code-workspace"), directory / (identity + ".realm-workspace.json"), directory / (identity + ".plan.json")


@contextmanager
def workspace_lock(config):
    directory, *_ = state_paths(config)
    external_path(directory / "placeholder")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    require(directory.stat().st_mode & 0o077 == 0, "workspace.state-permissions")
    lock = directory / ".realm-workspace.lock"
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    try:
        yield
    finally:
        lock.unlink()


def clone_repository(name, destination):
    """Only called from explicit apply --clone-missing, never from planning."""
    destination = no_links(destination)
    require(not destination.exists(), "workspace.clone-target-exists")
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = Path(tempfile.mkdtemp(prefix=".realm-clone-", dir=destination.parent))
    clone = temporary / "clone"
    templates = temporary / "templates"
    templates.mkdir()
    try:
        command = ["git", "-c", "credential.helper=", "-c", "core.fsmonitor=false",
                   "-c", "core.hooksPath=" + os.devnull, "-c", "protocol.ext.allow=never",
                   "-c", "protocol.file.allow=never", "-c", "protocol.ssh.allow=never",
                   "-c", "submodule.recurse=false", "clone", "--quiet", "--depth=1", "--no-recurse-submodules",
                   "--template=" + str(templates), "https://github.com/" + repository(name) + ".git", str(clone)]
        code, _ = process(command, timeout=120, env=git_env())
        require(code == 0, "workspace.clone-unavailable")
        require(inspect_repository(clone, name)["status"] in {"ready", "dirty"}, "workspace.clone-invalid")
        require(not destination.exists(), "workspace.clone-target-exists")
        # Linux's exclusive rename also refuses an empty directory created by a
        # concurrent writer. A check followed by ordinary rename would overwrite it.
        libc = ctypes.CDLL(None, use_errno=True)
        rename = getattr(libc, "renameat2", None)
        require(rename is not None, "workspace.exclusive-rename-unavailable")
        rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        rename.restype = ctypes.c_int
        require(rename(-100, os.fsencode(clone), -100, os.fsencode(destination), 1) == 0,
                "workspace.exclusive-rename-refused")
    finally:
        shutil.rmtree(temporary)


def owned_projection(config):
    _, workspace, state, saved_plan = state_paths(config)
    if not any(p.exists() or p.is_symlink() for p in (workspace, state, saved_plan)):
        return None
    require(all(p.is_file() and not p.is_symlink() for p in (workspace, state, saved_plan)),
            "workspace.partial-generated-state")
    manifest = check(load(state), "generated-workspace")
    previous = load(saved_plan)
    verify_plan(previous)
    require(manifest["consumer_id"] == config["consumer_id"]
            and previous["consumer_id"] == config["consumer_id"]
            and manifest["workspace_file"] == workspace.name
            and manifest["plan_id"] == previous["plan_id"]
            and manifest["config_sha256"] == previous["config_sha256"]
            and manifest["catalog"] == previous["catalog"]
            and manifest["profile"] == previous["profile"]
            and manifest["distribution"] == previous["distribution"]
            and manifest["native_context"] == previous["native_context"]
            and manifest.get("consumer_context") == previous.get("consumer_context")
            and [(x["repository"], x["slot"]) for x in manifest["repositories"]]
                == [(x["repository"], x["slot"]) for x in previous["repositories"] if x["selected"]]
            and manifest["workspace_sha256"] == sha(read_bytes(workspace)), "workspace.generated-drift")
    return manifest


def render(config, plan):
    directory, workspace, _, _ = state_paths(config)
    folders, tasks, records, diagnostics = [], [], [], set()
    for item in plan["repositories"]:
        if not item["selected"]:
            continue
        path, _, inspection = locate(config, item["repository"])
        records.append({"repository": item["repository"], "slot": item["slot"],
                        "status": inspection["status"], "head": inspection["head"],
                        "diagnostics": inspection["diagnostics"]})
        if inspection["status"] not in {"ready", "dirty", "divergent"}:
            diagnostics.add("workspace.repository-unavailable")
            continue
        relative = os.path.relpath(path, directory)
        require(not Path(relative).is_absolute() and "\\" not in relative, "workspace.host-path-unqualified")
        folders.append({"name": item["repository"], "path": relative})
        if (path / "Taskfile.yml").is_file() and not (path / "Taskfile.yml").is_symlink():
            tasks.append({"label": item["repository"] + ": list tasks", "type": "process",
                          "command": "task", "args": ["--list"],
                          "options": {"cwd": chr(36) + "{workspaceFolder:" + item["repository"] + "}"},
                          "runOptions": {"runOn": "default"}})
    if not records:
        diagnostics.add("workspace.no-selected-repositories")
    settings = {"git.autofetch": False, "task.allowAutomaticTasks": "off", **config["settings"]}
    projection = {"folders": folders, "settings": settings,
                  "extensions": {"recommendations": sorted(set(config["extensions"]))},
                  "tasks": {"version": "2.0.0", "tasks": tasks}}
    check(projection, "vscode-workspace")
    raw = json.dumps(projection, indent=2, ensure_ascii=False).encode() + b"\n"
    manifest = {"schema_version": "realm.generated-workspace/v1", "consumer_id": config["consumer_id"],
                "plan_id": plan["plan_id"], "config_sha256": plan["config_sha256"], "catalog": plan["catalog"],
                "profile": plan["profile"], "distribution": plan["distribution"],
                "native_context": plan["native_context"],
                "workspace_file": workspace.name, "workspace_sha256": sha(raw),
                "status": "partial" if diagnostics else "complete",
                "repositories": records, "diagnostics": sorted(diagnostics)}
    if "consumer_context" in plan:
        manifest["consumer_context"] = plan["consumer_context"]
    return raw, check(manifest, "generated-workspace")


def publish_payloads(payloads, *, replace):
    """Stage completely, publish only our files, and recover our unchanged writes."""
    directory = payloads[0][0].parent
    before = {path: read_bytes(path) for path, _ in payloads} if replace else {}
    published = []
    with tempfile.TemporaryDirectory(prefix=".realm-publish-", dir=directory) as temporary:
        staging = Path(temporary)
        staged = []
        for i, (path, raw) in enumerate(payloads):
            incoming = staging / ("new-" + str(i))
            incoming.write_bytes(raw)
            incoming.chmod(0o600)
            if replace:
                backup = staging / ("old-" + str(i))
                backup.write_bytes(before[path])
                backup.chmod(0o600)
            staged.append(incoming)
        try:
            for i, ((path, raw), incoming) in enumerate(zip(payloads, staged)):
                if replace:
                    require(read_bytes(path) == before[path], "workspace.generated-drift")
                    os.replace(incoming, path)
                else:
                    os.link(incoming, path)  # Exclusive even against empty files.
                published.append((i, path, sha(raw)))
        except BaseException:
            for i, path, after in reversed(published):
                # Never erase an edit written after our publication.
                if path.is_file() and not path.is_symlink() and sha(read_bytes(path)) == after:
                    if replace:
                        os.replace(staging / ("old-" + str(i)), path)
                    else:
                        path.unlink()
            raise


def apply(config, plan, catalog_path, receipt_path, *, clone_missing=False, refresh=False):
    validate_config(config)
    verify_plan(plan)
    require(plan["host"] == "linux" and sys.platform == "linux", "workspace.host-unqualified")
    _, receipt = catalog_input(catalog_path, receipt_path, config, plan["as_of"])
    require(plan["config_sha256"] == sha(canonical(config))
            and plan["catalog"]["revision"] == receipt["source_revision"]
            and plan["catalog"]["sha256"] == receipt["source_sha256"]
            and plan.get("consumer_context") == receipt.get("consumer_context"), "workspace.stale-plan")
    previous = owned_projection(config)
    retry = previous is not None and previous["plan_id"] == plan["plan_id"] and clone_missing
    if previous is None or previous["plan_id"] != plan["plan_id"]:
        require(plan == make_plan(config, catalog_path, receipt_path, plan["filters"], plan["as_of"]),
                "workspace.stale-plan")
    with workspace_lock(config):
        old = owned_projection(config)
        if old is not None and old["plan_id"] == plan["plan_id"] and not retry:
            # A repeated application is an output no-op, not a new Git observation.
            return old
        require(old is not None if refresh or retry else old is None, "workspace.registration-state")
        current = make_plan(config, catalog_path, receipt_path, plan["filters"], plan["as_of"])
        if retry:
            # Previous successful clones are now user-owned existing repositories.
            # Reuse them; only missing approved slots may receive another clone.
            for before, after in zip(plan["repositories"], current["repositories"]):
                if before["action"] == "clone" and after["action"] == "reuse":
                    require(before["repository"] == after["repository"] and after["location"] == "slot",
                            "workspace.stale-plan")
                    after["action"], after["inspection"] = before["action"], before["inspection"]
            current["plan_id"] = sha(canonical({k: v for k, v in current.items() if k != "plan_id"}))
        require(plan == current, "workspace.stale-plan")
        clone_failures = {}
        if clone_missing:
            for item in plan["repositories"]:
                if item["action"] == "clone" and locate(config, item["repository"])[2]["status"] == "missing":
                    require(plan["catalog"]["validation_scope"] == "owner-native-source",
                            "workspace.synthetic-clone-forbidden")
                    try:
                        clone_repository(item["repository"], Path(config["root"]) / item["slot"])
                    except (WorkspaceError, OSError, subprocess.SubprocessError):
                        clone_failures[item["repository"]] = "workspace.clone-unavailable"
        raw, manifest = render(config, plan)
        if clone_failures:
            for item in manifest["repositories"]:
                if item["repository"] in clone_failures:
                    item["status"] = "inaccessible"
                    item["diagnostics"] = sorted(set(item["diagnostics"] + [clone_failures[item["repository"]]]))
            manifest["diagnostics"] = sorted(set(manifest["diagnostics"] + ["workspace.clone-unavailable"]))
            manifest["status"] = "partial"
        _, workspace, state, saved_plan = state_paths(config)
        if old == manifest:
            return old
        payloads = [(workspace, raw), (saved_plan, canonical(plan) + b"\n"), (state, canonical(manifest) + b"\n")]
        publish_payloads(payloads, replace=old is not None)
        return manifest


def unregister(config):
    validate_config(config)
    require(sys.platform == "linux", "workspace.host-unqualified")
    require(owned_projection(config) is not None, "workspace.not-registered")
    with workspace_lock(config):
        require(owned_projection(config) is not None, "workspace.not-registered")
        for path in state_paths(config)[1:]:
            path.unlink()
    return {"status": "unregistered", "repositories_removed": False, "configuration_removed": False}


def validate_fixtures():
    results = []
    fixtures = ROOT / "fixtures/workspaces"
    with tempfile.TemporaryDirectory(prefix="realm-workspace-fixtures-") as temporary:
        for stem, receipt_name in [("synthetic.catalog.json", "synthetic.receipt.json"),
                                   ("hygiene.repositories.v1.json", "hygiene.receipt.v1.json")]:
            config = {"schema_version": "realm.workspace-local-config/v1", "consumer_id": "fixture.consumer",
                      "root": str(Path(temporary) / "clones"), "state_directory": str(Path(temporary) / "state"),
                      "existing_clones": [], "classifications": [], "extensions": [], "settings": {},
                      "profile": None, "distribution": None, "catalog_max_age_days": None}
            filters = {"include": [], "exclude": [], "classes": [], "include_archived": True,
                       "include_private": True, "offline": True}
            plan = make_plan(config, fixtures / stem, fixtures / receipt_name, filters, "2026-12-06T00:00:00Z")
            verify_plan(plan)
            _, manifest = render(config, plan)
            require(manifest["status"] == "partial")
            results.append(stem)
    return {"valid": True, "scope": "offline-fixture-declarations-only",
            "fixtures": len(results), "native_environment_conformance": "not-assessed"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["configure", "configure-consumer", "compose", "compose-refresh", "compose-unregister", "plan", "apply", "refresh", "doctor", "open", "unregister", "validate-fixtures"])
    parser.add_argument("--config", type=Path)
    parser.add_argument("--consumer-id")
    parser.add_argument("--root", type=Path)
    parser.add_argument("--state-directory", type=Path)
    parser.add_argument("--existing", action="append", default=[])
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--catalog-receipt", type=Path)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--distribution", type=Path)
    parser.add_argument("--state", type=Path)
    parser.add_argument("--hygiene-source", type=Path)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--as-of")
    parser.add_argument("--include", action="append", default=[])
    parser.add_argument("--exclude", action="append", default=[])
    parser.add_argument("--class", dest="classes", action="append", default=[])
    parser.add_argument("--include-archived", action="store_true")
    parser.add_argument("--include-private", action="store_true")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--clone-missing", action="store_true")
    parser.add_argument("--launch", action="store_true")
    args = parser.parse_args(argv)
    try:
        require(sys.platform == "linux" and hasattr(os, "O_NOFOLLOW")
                and hasattr(os, "killpg"), "workspace.host-unqualified")
        require(args.command == "validate-fixtures" or args.config is not None)
        if args.command == "validate-fixtures":
            result = validate_fixtures()
        elif args.command in {"compose", "compose-refresh", "compose-unregister"}:
            require(external_path(args.config).stat().st_mode & 0o077 == 0,
                    "workspace.config-permissions")
            import realm_consumer_workspace
            composition = load(args.config)
            if args.command == "compose-unregister":
                result = realm_consumer_workspace.unregister_composition(composition)
            else:
                realm_consumer_workspace.apply_composition(composition,
                    refresh=args.command == "compose-refresh")
                result = {"status": "composed", "authority": "local-projection-only"}
        elif args.command in {"configure", "configure-consumer"}:
            require(args.consumer_id and IDENTITY.fullmatch(args.consumer_id)
                    and args.root and args.state_directory)
            existing = []
            for value in args.existing:
                name, path = value.split("=", 1)
                existing.append({"repository": repository(name), "root": str(Path(path).absolute())})
            config = {"schema_version": "realm.workspace-local-config/v1", "consumer_id": args.consumer_id,
                      "root": str(args.root.absolute()), "state_directory": str(args.state_directory.absolute()),
                      "existing_clones": existing, "classifications": [],
                      "extensions": ["ms-vscode-remote.remote-containers"],
                      "settings": {}, "profile": None, "distribution": None, "catalog_max_age_days": None}
            if args.command == "configure-consumer":
                require(all((args.profile, args.distribution, args.state, args.catalog,
                             args.hygiene_source, args.as_of)), "workspace.consumer-inputs-required")
                import realm_consumer_workspace
                config = realm_consumer_workspace.configure(config, profile=args.profile,
                    distribution=args.distribution, state=args.state, catalog=args.catalog,
                    hygiene_source=args.hygiene_source, as_of=args.as_of)
            validate_config(config)
            new_file(args.config, canonical(config) + b"\n")
            load_config(args.config)
            result = {"status": "configured"}
        else:
            config = load_config(args.config)
            if args.command in {"plan", "doctor"}:
                require(args.catalog and (args.catalog_receipt or "consumer_inputs" in config)
                        and args.as_of and args.output)
                filters = {"include": args.include, "exclude": args.exclude, "classes": args.classes,
                           "include_archived": args.include_archived, "include_private": args.include_private,
                           "offline": args.offline}
                plan = make_plan(config, args.catalog, args.catalog_receipt, filters, args.as_of)
                if args.command == "doctor":
                    # Doctor never repairs or writes an existing projection.
                    try:
                        projection = "absent" if owned_projection(config) is None else "verified"
                    except WorkspaceError:
                        projection = "drifted"
                    report = {"schema_version": "realm.workspace-doctor/v1", "plan": plan,
                              "projection": projection, "native_environment_conformance": "not-assessed"}
                else:
                    report = plan
                new_file(args.output, canonical(report) + b"\n")
                result = {"status": "planned" if args.command == "plan" else "inspected"}
            elif args.command in {"apply", "refresh"}:
                require(args.plan and args.catalog and (args.catalog_receipt or "consumer_inputs" in config))
                manifest = apply(config, load(args.plan), args.catalog, args.catalog_receipt,
                                 clone_missing=args.clone_missing, refresh=args.command == "refresh")
                result = {"status": manifest["status"], "native_environment_conformance": "not-assessed"}
            elif args.command == "unregister":
                result = unregister(config)
            else:
                require(owned_projection(config) is not None, "workspace.not-registered")
                require(shutil.which("code") is not None, "workspace.editor-unavailable")
                if args.launch:
                    code, _ = process(["code", "--new-window", str(state_paths(config)[1])], timeout=30)
                    require(code == 0, "workspace.editor-failed")
                result = {"status": "opened" if args.launch else "open-ready"}
        print(json.dumps(result, sort_keys=True))
        return 0
    except WorkspaceError as error:
        print(json.dumps({"status": "blocked", "diagnostics": [str(error)]}))
        return 2
    except (OSError, ValueError, TypeError, KeyError, RecursionError, subprocess.SubprocessError):
        print(json.dumps({"status": "blocked", "diagnostics": ["workspace.invalid-or-unavailable"]}))
        return 2


if __name__ == "__main__":
    sys.exit(main())
