---
schema: egohygiene.architecture-decision/v1
id: ADR-0005
title: Project pinned catalogs into consumer-local workspaces
status: proposed
date: '2026-12-06'
decision_scope: repository
visibility: public
owners:
  - egohygiene/realm
issue: https://github.com/egohygiene/realm/issues/26
pull_request: https://github.com/egohygiene/realm/pull/73
related: []
supersedes: []
superseded_by: []
affected_repositories:
  - egohygiene/realm
affected_contracts:
  - egohygiene.organization-consumer/v1
  - egohygiene.foundation-distribution/v1
implementation_status: in_progress
evidence:
  - type: issue
    url: https://github.com/egohygiene/realm/issues/26
    description: Defines the local catalog/workspace lifecycle and acceptance boundary.
exceptions: []
approval: null
---

# ADR-0005: Project pinned catalogs into consumer-local workspaces

## Context

Realm owns local environment/workspace composition. Hygiene owns the catalog
and portable consumer envelope; Holon owns materialization. A reviewable
multi-root view must preserve existing Git state and native environments.
Machine roots and protected metadata stay outside public intent.
The catalog dialect uses the actual upstream schema identity
https://egohygiene.io/schemas/hygiene/repository-catalog.v1.schema.json;
no additional Hygiene semantic contract ID is invented.

## Decision

Propose one bounded local workspace lifecycle over a pinned, owner-declared
valid catalog. Separate private config from path-free plans and relative
editor output. Use stable consumer/full repository identities, explicit filters
and clone approval, deterministic output and guarded generated ownership.
Native profile/lock references remain unqualified, without a second resolver.

## Alternatives considered and rejected

- A new organization compiler would duplicate Hygiene/Holon ownership.
- Automatic fetch/reset/branch repair would expand workspace authority.
- Committed machine roots or credentials would prevent safe portability.
- One universal Dev Container would replace independently owned environments.
- Treating receipts as authenticated conformance would hide missing evidence.

## Consequences and tradeoffs

Existing clones and partial/offline workspaces remain useful without environment
installation. Only explicitly approved new clones receive writes. Source
qualification is Linux-local; editor/other-host proof is separate. Local
generated state grants no publication, policy or native-adoption authority.

## Implementation and evidence links

The [guide](../organization-workspaces.md), four schemas and
[receipt](../evidence/workspace-source-qualification-2026-12-06.json) record
behavior and limits. Aether authoring workflows were read at
`dc8a16851f452763ef4f7fbe4bf057d4500b1921`; accepted Hygiene policy1.2.0 at
`a05b14f8b9e2772124f879f818e09a911e996ad8` governs this proposal.
No released skill installation or full historical ADR adoption under Realm #42
is claimed. Existing inline records and dispositions are preserved.

## Replacement or exit strategy

Retain prior private config and source catalog/receipt/plan. Preview root,
filter and overlay changes before refresh. Unregister only verified generated
projections. Future catalog/host adapters need explicit compatibility and
recovery proof.
