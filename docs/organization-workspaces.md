# Catalog-driven local workspaces

Status: **proposed v1 source interface; qualified Linux local-filesystem slice**.
Owner: Realm. Tracking: [#26](https://github.com/egohygiene/realm/issues/26).
Decision: [ADR-0005](decisions/ADR-0005-catalog-workspaces.md).

Realm projects a supplied, pinned repository catalog into one local VS Code
multi-root workspace. Each repository retains its Git history, branches,
settings, Taskfile, Dev Container, instructions and environment contracts.
Planning and inspection do not clone, fetch, checkout or execute repository code.

## Inputs and authority

- A catalog and exact-input validation receipt. The current adapter recognizes
  `https://egohygiene.io/schemas/hygiene/repository-catalog.v1.schema.json`, owned by Hygiene, and records full source
  revision, actual-byte SHA-256 and the original observation boundary. It admits
  the fields needed by this projection. A receipt is a declaration, not
  authenticated validation or an instruction to execute the owner helper.
- Private consumer-local configuration with stable consumer ID, absolute machine
  roots, explicit existing clones and bounded workspace preferences. Keep it
  outside Git, mode 0600. Credentials are not a supported config field.
- Optional profile/distribution `{id, version, sha256}` references. The profile
  ID must equal the consumer ID; supply the pair together. They remain opaque
  owner references with `native_context: unqualified-bindings`. Generation does
  not qualify a source-preview or unavailable native artifact.

The Ego fixture is an exact public Hygiene catalog at
`567ec67757feb259a932a8967af75efc7c6ac681`. Its native validator ran outside
Realm source; the receipt binds both hashes. Its November 9 observation remains
unchanged. The default freshness is `not-assessed`; an optional local maximum-age
policy reports `fresh`, `stale` or `unknown`.

Hygiene's current catalog validator requires the Ego organization. External
synthetics therefore say `synthetic-adapter-fixture`, never fabricated owner
conformance. That scope cannot authorize provider cloning.
The proposed [consumer adapter and explicit local composition](consumer-workspaces.md)
reuse this engine under [#36](https://github.com/egohygiene/realm/issues/36). Actual
private consumer and real cross-organization acceptance remain open.

## Configure, preview and apply

Replace example paths with local absolute locations whose parents already exist.
Do not commit private config, generated workspace, plans or status reports.

~~~sh
python3 tools/realm_workspace.py configure \
  --config /absolute/private/egohygiene.json \
  --consumer-id egohygiene --root /absolute/repos \
  --state-directory /absolute/private/workspaces \
  --existing egohygiene/realm=/absolute/existing/realm

python3 tools/realm_workspace.py plan \
  --config /absolute/private/egohygiene.json \
  --catalog fixtures/workspaces/hygiene.repositories.v1.json \
  --catalog-receipt fixtures/workspaces/hygiene.receipt.v1.json \
  --include egohygiene/realm --include egohygiene/holon \
  --as-of 2026-12-06T12:00:00Z --output /absolute/private/plan.json

python3 tools/realm_workspace.py apply \
  --config /absolute/private/egohygiene.json \
  --catalog fixtures/workspaces/hygiene.repositories.v1.json \
  --catalog-receipt fixtures/workspaces/hygiene.receipt.v1.json \
  --plan /absolute/private/plan.json
~~~

Initial apply without `--clone-missing` generates a partial view from available
clones. An additional explicit `apply --clone-missing` approves new clones,
including after that partial apply. Repeat apply preserves bytes and never
updates an existing clone. New clones become ordinary user-owned repositories.

The first adapter supports canonical public GitHub HTTPS clones. It uses a
bounded depth-one clone into a new temporary directory and exclusive Linux
rename, refusing even a concurrently created empty target. Global/system
credentials, prompts, hooks, submodules and filters are disabled. Runtime proxy
and CA transport stays outside portable intent; TLS verification remains enabled.
`--include-private` permits supplied existing private clones; missing private
repositories report unavailable authentication.

Discovery checks finite identity-derived paths: an explicit mapping, hash slot,
`owner/name` or short name. It never recursively inventories a parent folder.
Ambiguous clones, wrong remotes, symlinks, unsupported Git indirections and moved
explicit roots block reuse. Linked worktrees, dirty/divergent state and available
upstream counts are observed without repair. Included Git filters and fsmonitor
programs are disabled.

Use `--include`, `--exclude`, `--class`, `--include-archived` and
`--include-private` explicitly. `classifications` are consumer-local workspace
grouping hints, not native Holon class policy. Missing native classes stay
unknown. `--offline` prevents missing-repository clone actions and keeps the
last verified catalog useful with available clones.

## Generated files and local overrides

| Source contract | Meaning |
| --- | --- |
| [workspace-plan](../schemas/workspace-plan.v1.schema.json) | Catalog/filter/config bindings and per-repository observations/actions |
| [local-config](../schemas/workspace-local-config.v1.schema.json) | Private roots, clone mappings and bounded preferences |
| [generated-workspace](../schemas/generated-workspace.v1.schema.json) | Ownership/provenance manifest, not an IDE certificate |
| [VS Code projection](../schemas/vscode-workspace.v1.schema.json) | Finite emitted folders/settings/extensions/tasks shape |

The `.code-workspace` contains relative folders and no credential fields.
Defaults disable automatic Git fetch and automatic tasks. Extension
recommendations do not install extensions. Shared tasks expose explicit
`task --list` processes for existing regular Taskfiles and never run on open.
Repository settings, containers and instructions are untouched.

Edit local `settings`, `extensions`, `classifications` or clone mappings, create
a new plan, then `refresh` with apply's catalog/config/plan arguments. Supported
settings are finite; arbitrary commands and unknown fields are rejected.
Direct generated-file edits cause drift refusal, not silent merging.
A writer lock, staged payloads and guarded preimage recovery protect cooperating
writers. Later external edits are preserved and require reconciliation; this
does not claim a filesystem transaction against arbitrary concurrent editors.

## Inspect, open and unregister

`doctor` takes plan's config/catalog/filter/clock and new output arguments. Its
private report records represented catalog/profile/lock references, current Git
observations and `verified`, `absent` or `drifted` generated state. It repairs
nothing. Stdout contains stable status/codes, not names, counts, paths or stderr.

~~~sh
python3 tools/realm_workspace.py open --config /absolute/private/egohygiene.json
# Launch an installed VS Code CLI only when desired:
python3 tools/realm_workspace.py open --config /absolute/private/egohygiene.json --launch
python3 tools/realm_workspace.py unregister --config /absolute/private/egohygiene.json
~~~

An absent editor is `workspace.editor-unavailable`. Unregister checks ownership
and drift, removing only the three known projection/manifest/plan files. It
retains repositories, private config and unrelated files. To restore an earlier
view, restore retained config/catalog inputs, preview again and refresh; no
repository rollback or history change occurs.

## Qualification and remaining scope

The [source receipt](evidence/workspace-source-qualification-2026-12-06.json)
records existing Realm/Holon clones and an explicitly cloned Sanctuary, partial
then complete output, repeated apply, override refresh, doctor and unregister.
Existing Git index/config/HEAD stayed identical; unregister preserved all clones.
Native owner validation and actual hashes remain separate from synthetic checks.

The observed host is Linux AMD64, Python 3.12.14 and Git 2.52. The CLI explicitly
blocks macOS, Windows and missing POSIX features. Actual editor launch, Dev
Container-to-host mount integration and other hosts remain unqualified. The
finite projection schema is Realm source policy, not official VS Code runtime
certification. Environment installation, Mantle/Aether availability and image
publication retain their existing owners and gates.

~~~sh
task workspace:check
python3 -m unittest discover -s tests -p test_realm_workspace.py -v
task ci:contracts
~~~

Keep the original #26 criteria and #25/#60 consolidated requirements visible
when reviewing this source checkpoint. It creates no release, image, hosted
control plane, private fleet or multi-organization acceptance.
