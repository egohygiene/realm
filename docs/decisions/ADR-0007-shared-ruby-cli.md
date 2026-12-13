---
schema: egohygiene.architecture-decision/v1
id: ADR-0007
title: Keep shared Ruby CLIs in an explicit Realm-owned tooling layer
status: proposed
date: '2026-12-13'
decision_scope: repository
visibility: public
owners:
  - egohygiene/realm
issue: https://github.com/egohygiene/realm/issues/76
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
    url: https://github.com/egohygiene/realm/issues/76
    description: Owns runtime and native acceptance beyond this source checkpoint.
exceptions: []
approval: null
---

# ADR-0007: Keep shared Ruby CLIs in an explicit Realm-owned tooling layer

## Context

Image tooling should be usable from non-Ruby repositories without manufacturing application Gemfiles.

## Decision

Propose an experimental ruby-tools profile over the complete existing base projection. Pin the dependency-free YARD gem and Ruby snapshot roots; admit explicitly supplied archive bytes offline. Scope gem environment variables to fixed CLI wrappers and preserve the ordinary development user. Base/full selections remain unchanged.

## Alternatives considered and rejected

Consumer-owned Gemfiles duplicate shared tooling intent. A global GEM_HOME interferes with application Bundler. Enabling Ruby in every base image broadens unrelated consumers.

## Consequences and tradeoffs

The source generator and artifact admission can be checked now. Installed dependency closure, actual image builds, native platforms and integrated terminals still require separate evidence. Future transitive gem dependencies require an owned lock before upgrade.

## Implementation and evidence links

The [source guide](../shared-ruby-cli.md) documents the exact interface and qualification
limits. The foundation roadmap is egohygiene/.github#96. Authoring follows
accepted Hygiene policy1.2.0 at `a05b14f8b9e2772124f879f818e09a911e996ad8`
through Aether source `dc8a16851f452763ef4f7fbe4bf057d4500b1921`.
No source merge or metadata check supplies human disposition. Legacy records
and their labels remain intact; historical adoption stays issue42.

## Replacement or exit strategy

Remove the explicit profile selection and its newly generated bundle; preserve consumer manifests and authored configuration.

## Follow-up work

Complete actual runtime/native acceptance in issue76 and #25/#60 before
promoting support or closing the parent. Keep publication and release separate.
