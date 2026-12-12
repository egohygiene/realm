---
schema: egohygiene.architecture-decision/v1
id: ADR-0006
title: Admit consumer-owned catalogs through one local workspace engine
status: proposed
date: '2026-12-07'
decision_scope: repository
visibility: public
owners:
  - egohygiene/realm
issue: https://github.com/egohygiene/realm/issues/36
pull_request: null
related:
  - ADR-0005
supersedes: []
superseded_by: []
affected_repositories:
  - egohygiene/realm
affected_contracts:
  - egohygiene.organization-consumer/v1
  - egohygiene.foundation-distribution/v1
  - egohygiene.organization-resolved-state/v1
implementation_status: in_progress
evidence:
  - type: issue
    url: https://github.com/egohygiene/realm/issues/36
    description: Defines isolation, portability and explicit local composition acceptance.
exceptions: []
approval: null
---

# ADR-0006: Admit consumer-owned catalogs through one local workspace engine

## Context

Hygiene's consumer profile references an opaque repository catalog artifact;
its current native producer catalog remains Ego-specific. Realm issue36 requires
external Organization/User identity without another workspace/environment engine.
Catalog/profile/lock binding must avoid a digest cycle and preserve private input.

## Decision

Propose a Realm-owned closed workspace catalog format with stable consumer and
provider coordinates under the actual Realm schema URI
`https://schemas.egohygiene.io/realm/consumer-workspace-catalog.v1.schema.json`.
Bind exact raw catalog bytes/revision/visibility to the
validated Hygiene profile, and canonical profile/lock/overview hashes separately.
Verify and execute retained pinned owner source/schema bytes. Reuse the issue26
engine for local Git, plans, ownership and projection. Permit useful local source
views while retaining unverified environment/clone gates. Compose only explicitly
selected independently current local manifests; composition is not canonical org
state and owns no member file.

## Alternatives considered and rejected

- Relabeling the Ego-only Hygiene dialect would invent owner conformance.
- Treating any opaque catalog as a universal inventory would invent its semantics.
- Embedding the profile digest in its catalog would create a digest cycle.
- Blocking all local views on a released whole platform would prevent independent
  source qualification without proving environment safety.
- A second workspace compiler or implicit provider discovery would duplicate
  ownership and broaden authority.

## Consequences and tradeoffs

Consumers may choose this precise carrier or supply a future reviewed adapter;
unsupported payloads fail closed. Local private state gains namespace/provenance
checks without publishing inventory. Reusing existing clones is useful now;
external provider cloning, real private adoption and IDE/host proof remain gated.
An external Hygiene checkout/runtime is required rather than vendoring semantics.

## Implementation and evidence links

The [consumer guide](../consumer-workspaces.md), owner pin, schemas and
[dated source receipt](../evidence/consumer-workspace-source-qualification-2026-12-07.json)
separate actual owner validation from offline seam fixtures. ADR-0005 and the
original Ego adapter remain intact. Authoring follows accepted Hygiene policy1.2.0
at `a05b14f8b9e2772124f879f818e09a911e996ad8`, via Aether's source authoring and
continuity skills at `dc8a16851f452763ef4f7fbe4bf057d4500b1921`. Realm's explicit
prose continuity choice is preserved. This proposal has no human disposition.

## Replacement or exit strategy

Retain private inputs and per-consumer views. Unregister the verified composition
before removing its local intent, without deleting clones or member workspaces.
A new dialect or provider adapter needs its own compatibility/qualification slice;
existing consumers do not change native authority through a format upgrade.

## Follow-up work

Keep [#36](https://github.com/egohygiene/realm/issues/36) open for the actual private
consumer and real cross-organization/IDE/provider acceptance. #25/#60 retain native
environment and supported-host requirements; #42 retains historical ADR adoption.
