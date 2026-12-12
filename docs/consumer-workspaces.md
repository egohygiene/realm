# Consumer and composed local workspaces

Status: **proposed source interface; Linux local projection**. Tracking:
[#36](https://github.com/egohygiene/realm/issues/36). Decision:
[ADR-0006](decisions/ADR-0006-consumer-workspace-admission.md).

The existing [workspace engine](organization-workspaces.md) accepts either its
original Ego Hygiene catalog/receipt or a consumer-owned Realm workspace catalog
with actual Hygiene profile/distribution/overview declaration validation. Both
paths use the same Git inspection, discovery, relative projection, ownership,
apply, refresh, doctor and unregister implementation.

## Catalog and declaration ownership

Hygiene's `repository_catalog` artifact is opaque. This adapter recognizes only
`realm.consumer-workspace-catalog/v1`, whose actual schema URI is
`https://schemas.egohygiene.io/realm/consumer-workspace-catalog.v1.schema.json`.
The [closed schema](../schemas/consumer-workspace-catalog.v1.schema.json) carries
stable `consumer_id`, GitHub provider login/kind, immutable revision, visibility,
observation clock and full repository coordinates/visibility/archive status.
The consumer owns its inventory data. Realm owns this finite projection format;
it does not define native repository policy, maturity or environment admission.

The catalog contains no profile digest: the profile already contains the raw
catalog byte SHA-256, so a reverse digest would be cyclic. Admission verifies
that exact raw hash, revision, visibility, consumer/provider and repository set.
Profile/distribution bindings and the generated overview use Hygiene's canonical
JSON digest, separately from raw artifact hashing. Organization and User provider
kinds preserve identity and imply no permission or credential availability.

[`catalog/portable-foundation-owner.v1.json`](../catalog/portable-foundation-owner.v1.json)
pins the actual Hygiene helper and its three schemas at
`567ec67757feb259a932a8967af75efc7c6ac681`. Supply those files locally using
`--hygiene-source`. The helper's existing `jsonschema` runtime is an explicit
prerequisite for this optional consumer path. Realm does not install it, fetch
source or copy validator semantics. All four files are read and hash-verified,
then retained in an isolated temporary tree; only retained Python source bytes
are compiled. Caller bytecode and later source/schema replacement cannot supply
validated code. Missing runtime or rejected declarations return coded refusals.

A valid source-preview distribution permits a useful local view of existing
clones. Plans retain the owner diagnostics and selected Realm native profile/
artifact/availability as **declarations-only**, `native_conformance: not-verified`.
An unavailable environment artifact is not installed by generating a workspace.
The portable profile does not supply local absolute paths or credentials.

## Configure and use one consumer

Keep configuration, plans, generated workspace and status outside Git. Their
files are created exclusively with mode 0600; state directories require 0700.
Input profiles/catalogs may be in a private local checkout and are never
published. Replace these illustrative paths with your local inputs.

~~~sh
python3 tools/realm_workspace.py configure-consumer \
  --config /absolute/private/consumer.json --consumer-id example.consumer \
  --root /absolute/clones --state-directory /absolute/private/workspaces \
  --profile /absolute/inputs/consumer.json \
  --distribution /absolute/inputs/distribution.json \
  --state /absolute/inputs/state.json --catalog /absolute/inputs/catalog.json \
  --hygiene-source /absolute/verified-hygiene \
  --as-of 2026-12-07T00:00:00Z \
  --existing example-consumer/shared=/absolute/existing/shared

python3 tools/realm_workspace.py plan \
  --config /absolute/private/consumer.json --catalog /absolute/inputs/catalog.json \
  --include-private --offline --as-of 2026-12-07T00:00:00Z \
  --output /absolute/private/plan.json

python3 tools/realm_workspace.py apply \
  --config /absolute/private/consumer.json --catalog /absolute/inputs/catalog.json \
  --plan /absolute/private/plan.json
~~~

The consumer path derives its catalog validation provenance from actual local
admission; it does not accept a fabricated Hygiene receipt. The original Ego
adapter still requires its explicit receipt and recognizes the actual Hygiene
schema URI `https://egohygiene.io/schemas/hygiene/repository-catalog.v1.schema.json`.
Hygiene's Ego-specific producer catalog is not relabeled as an external catalog.

Consumer configuration stores input locations privately, plus canonical profile
and distribution references. Every plan/apply rechecks owner bytes and current
profile/lock/overview/catalog bindings. Even a repeated no-op refuses a changed
overview. Refresh uses the existing engine and preserves finite local overlays.
Changing the profile/lock requires updating their private config bindings first.
Doctor's private plan identifies provider, catalog revision, profile, distribution,
overview digest, selected Realm input and source diagnostics. Stdout emits only
status/codes. Use ordinary `open`, `refresh` and `unregister` as in the base guide.

External source catalogs authorize existing-clone projection only. Missing public
clones report `workspace.consumer-clone-unqualified` when online; missing private
clones report unavailable authentication. Even `--clone-missing` cannot promote
this adapter to a remote clone authority. The existing explicitly approved public
Ego clone path retains its original behavior. No private credentials are stored.

## Explicit local composition

Single-consumer generation remains the default. To compose already generated
workspaces, create a private 0600 document matching the
[composition input schema](../schemas/workspace-composition.v1.schema.json):

~~~json
{
  "schema_version": "realm.workspace-composition/v1",
  "id": "selected-local",
  "state_directory": "/absolute/private/composed",
  "members": [
    {"config": "/absolute/private/ego.json", "catalog": "/absolute/ego-catalog.json", "catalog_receipt": "/absolute/ego-receipt.json"},
    {"config": "/absolute/private/external.json", "catalog": "/absolute/external-catalog.json", "catalog_receipt": null}
  ]
}
~~~

~~~sh
python3 tools/realm_workspace.py compose --config /absolute/private/composition.json
python3 tools/realm_workspace.py compose-refresh --config /absolute/private/composition.json
python3 tools/realm_workspace.py compose-unregister --config /absolute/private/composition.json
~~~

Every member must independently pass generated ownership and current input/plan
checks; refresh stale member plans before composing. Two through sixteen explicit
members are supported. Duplicate consumers and duplicate full repository identities
refuse. Identical short repository names in different provider namespaces remain
distinct full-coordinate folders. Hash-derived clone slots remain unchanged.

The output is `composition-<id>.code-workspace` plus two private ownership/input
files. Its [manifest](../schemas/composed-workspace.v1.schema.json) retains each
member's consumer/catalog/profile/distribution provenance with authority
`local-projection-only`. Relative folders and explicit Task listing are reused;
settings default to disabled autofetch/automatic tasks, and extension recommendations
are combined without installation. Member settings remain in their original views.
Composition does not rewrite any member file or repository. Repeat apply preserves
bytes; refresh uses the same staged-payload recovery; unregister removes only its
three verified files. Open the generated file explicitly in an installed editor.

## Qualification and remaining acceptance

The checked-in Organization/User fixtures contain synthetic inventory, including
public/private/unavailable entries and duplicate short names. Their distribution
is the actual pinned Hygiene source-preview example, with unavailable environment
inputs preserved. Offline tests use an explicit owner seam stub; the separate
[source receipt](evidence/consumer-workspace-source-qualification-2026-12-07.json)
records execution of the actual four-file owner validator and real disposable Git
workspaces. These are source/fixture observations, not real consumer adoption.

The existing Ego path and its original receipt remain qualified independently.
Actual private Incompris catalog/workspace, real Ego+Incompris composition, editor
launch, host mounts, macOS/Windows, released native environments and external
provider cloning remain acceptance gates in #36/#25/#60. Private inventory is not
needed for the source proof and is absent from public fixtures/evidence.

~~~sh
python3 -m unittest discover -s tests -p 'test_realm*workspace.py' -v
task ci:contracts
# Optional actual-owner replay; requires the explicit owner checkout/runtime:
task workspace:consumer:qualify HYGIENE_SOURCE=/absolute/verified-hygiene OUTPUT=/absolute/private/new-receipt.json
~~~
