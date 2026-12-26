---
schema: egohygiene.architecture-decision/v1
id: ADR-0008
title: Use one explicit portable local OCI canary with ownership-checked cleanup
status: proposed
date: '2026-12-13'
decision_scope: repository
visibility: public
owners:
  - egohygiene/realm
issue: https://github.com/egohygiene/realm/issues/68
pull_request: null
related: []
supersedes: []
superseded_by: []
affected_repositories:
  - egohygiene/realm
affected_contracts: []
implementation_status: in_progress
evidence:
  - type: issue
    url: https://github.com/egohygiene/realm/issues/68
    description: Owns runtime and native acceptance beyond this source checkpoint.
exceptions: []
approval: null
---

# ADR-0008: Use one explicit portable local OCI canary with ownership-checked cleanup

## Context

Docker and Podman qualification needs comparable local observations without implicit downloads, host mounts or ambiguous cleanup.

## Decision

Propose one engine-neutral Python canary with explicit engine, immutable local image, platform and source revision. Keep planning inert. Admit a clean source-labeled non-root image, run one bounded networkless container and require exact run ownership before cleanup.

## Alternatives considered and rejected

Separate Docker/Podman scripts drift. Pulling mutable tags hides image selection. Blind name-based cleanup can remove unrelated containers. Treating fixtures as native execution manufactures support evidence.

## Consequences and tradeoffs

Selected engine endpoint access remains caller authority. Image labels do not prove provenance. Indeterminate creation or ownership changes require manual inspection. Real engine/native lanes remain unrun for this source checkpoint.

## Implementation and evidence links

The [source guide](../oci-canary.md) documents the exact interface and qualification
limits. The foundation roadmap is egohygiene/.github#96. Authoring follows
accepted Hygiene policy1.2.0 at `a05b14f8b9e2772124f879f818e09a911e996ad8`
through Aether source `dc8a16851f452763ef4f7fbe4bf057d4500b1921`.
No source merge or metadata check supplies human disposition. Legacy records
and their labels remain intact; historical adoption stays issue42.

## Replacement or exit strategy

Stop selecting the canary. Inspect only its reported recovery container when cleanup is indeterminate; retain local evidence independently.

## Follow-up work

Complete actual runtime/native acceptance in issue68 and #25/#60 before
promoting support or closing the parent. Keep publication and release separate.
