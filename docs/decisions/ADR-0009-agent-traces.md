---
schema: egohygiene.architecture-decision/v1
id: ADR-0009
title: Defer AgentPrism in Realm after an offline trace comparison
status: proposed
date: '2026-12-26'
decision_scope: repository
visibility: public
owners: [egohygiene/realm]
issue: https://github.com/egohygiene/realm/issues/15
pull_request: null
related: []
supersedes: []
superseded_by: []
affected_repositories: [egohygiene/realm]
affected_contracts: []
implementation_status: not_applicable
evidence: []
exceptions: []
approval: null
---

# ADR-0009: Defer AgentPrism in Realm after an offline trace comparison

## Context

A trace tree could help diagnose nested tool calls and retries. No reviewed
producer, authorized store or live data contract was identified for this
experiment. Installing a UI in a base developer image would leave those
questions unresolved.

## Decision

**Defer AgentPrism.** Realm records the [candidate](../../catalog/tool-evaluations.json)
and retains environment provisioning. No profile, container dependency,
collector or automatic trace capture is selected. Use a local status table
for the current synthetic review. Reconsider a dedicated UI only when a
consumer demonstrates a specific tree-navigation need.

The consumer owns purpose, data minimization, retention, storage, deletion
and access. A runtime such as Relay may emit separately authorized events.
Observatory would own any reviewed normalized cross-repository evidence.
A reusable component belongs in a separate Holon proposal, with theming from
the consumer. This decision does not assign new responsibilities to those
repositories.

## Alternatives considered and rejected

- [AgentPrism at 4fd371b5e](https://github.com/evilmartians/agent-prism/tree/4fd371b5e4f25acd04278e94a0d4b21e543eb42c)
  is an MIT alpha. Its [guide](https://github.com/evilmartians/agent-prism/blob/4fd371b5e4f25acd04278e94a0d4b21e543eb42c/readme.md)
  pairs copied React 19, TypeScript and Tailwind 3 components with published
  data/types packages. OTLP and Langfuse adapters transform source spans.
  The viewer offers search, tree selection and a detail pane. Storybook
  examples and theme variables help development. A copied component needs a
  named maintainer, source pin, preserved MIT notice, dependency inventory,
  upstream diff review and repeating accessibility tests on every update.
  No upstream UI source is vendored here.
- [Jaeger 2.23](https://www.jaegertracing.io/docs/2.23/architecture/) can
  receive OpenTelemetry data and query stored traces through a dedicated UI.
  This brings collector, storage and operational responsibilities beyond
  one offline fixture. Documentation comparison only.
- A native table gives text labels, headers and ordinary browser search at
  lower complexity. It loses nested timing, collapse, zoom and rich details.

## Consequences and tradeoffs

Even span titles, durations, resource names and parent IDs may expose private
activity. Raw records, attributes, query strings, prompts, reasoning, model
output, arguments and credentials must be excluded before display, logging,
caching or export. Reject unknown fields. A future producer needs separate
consent, a closed allowlist, scoped pseudonymous IDs, size and depth limits,
verified deletion and isolation tests. Do not send traces to the public demo.

## Implementation and evidence links

The [fixture](../evaluations/trace-fixture.mjs) creates flat synthetic siblings.
The [probe](../evaluations/trace-probe.jsx) measures the upstream TreeView
component against a native table using the same objects. No service or
telemetry producer ran. Three fresh pages per size and view, Linux AMD64,
Node 24.21.0, Chromium 149.0.7827.55, 1280 × 800, reduced motion. The table
shows median wall time through the first synchronous layout read. Asset loading,
data construction, subsequent effects and human task time are excluded.

| Steps | Native table ms / elements | Tree ms / elements | Tree tab stops |
| --- | --- | --- | --- |
| 10 | 11.5 / 59 | 30.5 / 227 | 10 |
| 100 | 14.7 / 509 | 80.9 / 2,252 | 100 |
| 1,000 | 62.6 / 5,009 | 415.6 / 22,502 | 1,000 |

Tree items exposed labels, roles and selection. Enter selected the first
item. Arrow Down left focus on that item in the ten-row test. Every row
had tabindex zero. Compare [tree keyboard guidance](https://www.w3.org/WAI/ARIA/apg/patterns/treeview/).
These are findings for the isolated component, with a selection callback
and no parent focus controller. Screen readers, nested inputs, the full
viewer, mobile navigation and virtualized alternatives remain unqualified.

To repeat, check out the pinned repository in a disposable directory.
Copy the two probe files into a new `work/` at its root, then from `work/` run
the following with a reviewed dependency source. Installation needs network
access. The browser exercise uses only local files. No project dependencies
are changed. Transitive versions can drift without a retained experiment lock.

```sh
npm init --yes
npm install --ignore-scripts --no-audit --no-fund esbuild@0.25.12 \
  react@19.1.0 react-dom@19.1.0 @radix-ui/react-collapsible@1.1.11 \
  @radix-ui/react-tabs@1.1.13 classnames@2.5.1 lucide-react@0.534.0 \
  react-json-pretty@2.2.0 react-resizable-panels@3.0.6 tailwindcss@3.4.17
export NODE_PATH="$PWD/node_modules"
printf '%s\n' '<!doctype html><html lang="en"><title>Trace probe</title><link rel="stylesheet" href="probe.css"><main id="sample"></main><script src="probe.js"></script></html>' > index.html
node_modules/.bin/esbuild trace-probe.jsx --bundle --minify --jsx=automatic \
  --outfile=probe.js --alias:@evilmartians/agent-prism-data=../packages/data/src/index.ts \
  --alias:@evilmartians/agent-prism-types=../packages/types/src/index.ts
printf '@tailwind base;\n@tailwind components;\n@tailwind utilities;\n' > in.css
node_modules/.bin/tailwindcss -c ../packages/ui/tailwind.config.ts \
  -i in.css --content '../packages/ui/src/**/*.tsx' -o out.css --minify
cat ../packages/ui/src/components/theme/theme.css out.css > probe.css
```

Open `index.html?view=tree&count=10` and repeat for `table` and sizes 100
and 1000. Inspect `window.probe`, verify row count and test keyboard selection.
The combined comparison bundle was 228,307 JS and 46,702 CSS bytes before
transfer compression. The build warned about the order of upstream TypeScript
export conditions and the Browserslist data age. No TypeScript build is claimed.

## Replacement or exit strategy

Discard the disposable checkout and browser state. No runtime or service needs
removal. Keep the registry disposition and evidence for future comparisons.

## Follow-up work

Revisit only with a consented schema, keyboard navigation and focus restoration,
a measured rendering budget, and an owner for copied components. Obtain a
separate human decision before enabling any profile.
