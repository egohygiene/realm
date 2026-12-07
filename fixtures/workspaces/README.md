# Workspace source inputs

`hygiene.repositories.v1.json` is the exact public Hygiene catalog at
`567ec67757feb259a932a8967af75efc7c6ac681`. Its byte digest and externally
executed native-validator hash are in `hygiene.receipt.v1.json`. This is a
versioned contract data artifact, not copied sibling implementation.
Its original observation clock and source limitations are unchanged.

`synthetic.catalog.json` uses invented organization/repository identities.
Its receipt explicitly says `synthetic-adapter-fixture`; the current Hygiene
validator does not claim external-organization conformance. That scope cannot
authorize provider clones. No fixture includes machine roots, credentials or
real private inventory.

`realm_workspace.py validate-fixtures` checks adapter intake and offline partial
projections in disposable local directories. It does not download, clone,
refresh the registry or certify native environments. A forged receipt is not
independent validation evidence.
