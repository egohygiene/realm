# Synthetic consumer workspace inputs

`catalog.external.json` and `catalog.personal.json` use Realm's closed catalog
schema with synthetic GitHub Organization/User coordinates, duplicate short
names and private/unavailable entries. No real private inventory is represented.

`distribution.source.json` preserves exact public bytes from Hygiene
`567ec67757feb259a932a8967af75efc7c6ac681`, path
`fixtures/portable-foundation/distribution.egohygiene-source.json`. The consumer
and state examples derive from that revision's `consumer.egohygiene-source.json`
and `state.egohygiene-source.json`, rebinding only synthetic consumer/provider,
repository selection/privacy/catalog references and their canonical hashes.

The distribution's source-preview, native producer IDs and unavailable artifacts
remain unchanged. The catalog artifact uses its raw file SHA-256; profile/lock
references use canonical JSON. These are interoperability fixtures, declaration
validation and local source projection inputs, not adopted/released foundations.
The source receipt and guide describe actual pinned owner replay separately from
the offline tests' explicitly synthetic validator seam.
