# Same-platform image reproducibility

Issue [#62](https://github.com/egohygiene/realm/issues/62) owns a bounded canary
for the current **base profile on native Linux AMD64**. The source implementation
and synthetic controls do not establish that an actual Realm image is
reproducible. Native ARM64, emulated and other hosts remain unverified.

The normal image Task and this canary share
[one build adapter](../tools/realm_image_build.py), the canonical base recipe,
the profile resolver, signed snapshot configuration and committed package lock.
The canary obtains its bounded context from the existing Dev Container
projection's validated source graph. It copies only canonical recipe, scripts,
catalog, base profile, config, license and selected architecture lock.
Normal image:build retains its default command contract; existing installed-lock
verification and smoke gates remain.

## Explicit verification

Select an immutable, reviewed moby/buildkit image reference, including its digest.
For example, resolve a reviewed version with docker buildx imagetools inspect,
inspect that manifest and use the resulting exact digest for both builders.
The canary never resolves a mutable builder tag itself.

Run from the exact committed producer checkout, with Docker, Buildx and a local
native Linux AMD64 Docker daemon already available:

~~~bash
task image:reproducibility \
  SOURCE_REVISION="$(git rev-parse HEAD)" \
  BUILDKIT_IMAGE="$REVIEWED_BUILDKIT_IMAGE_AT_DIGEST" \
  OUTPUT="$PWD/.cache/realm/reproducibility/new-run"
~~~

The output parent must already exist; the selected directory must be new.
No scanner installation, registry credentials or publication permission is
required. The collector isolates Docker/Buildx configuration and selects the
local Unix socket. It accepts only a digest-pinned moby/buildkit reference.
This canary currently has no custom CA/secret transport adapter; environments
requiring one are inconclusive until separately supported. TLS verification,
signed snapshot verification and existing image policy remain enabled.

The command:

1. Validates canonical inputs and the resolved base profile, checking relevant
   source bytes and executable roles against the exact selected Git commit.
2. Freezes two equal bounded contexts. Source file and directory mtimes,
   SOURCE_DATE_EPOCH and IMAGE_CREATED use the selected commit's committer
   timestamp. IMAGE_REVISION and IMAGE_VERSION are equal in both runs.
3. Runs the negative and repaired synthetic comparator controls.
4. Records Docker client/server and Buildx versions, builder-image digest,
   both BuildKit versions, source/context/resolved-profile hashes, exact build
   arguments, snapshot/lock identities, locale and cache policy.
5. Creates a separate disposable docker-container builder for each run.
   Both builds use --pull and --no-cache with no imported/exported build cache.
   OCI exports stay local; --load, --push and registry tags are absent.
   Attestations are disabled for this output-content canary.
6. Compares both OCI exports and removes only each named disposable builder.

CLI command deadlines terminate owned process groups. Each build defaults to
30 minutes, with a bounded --build-timeout override. Cleanup failure or a missing
tool never becomes success. Inspect private local logs and the named builder
record when cleanup is incomplete; do not use broad image/container/cache prune.
Builder state, OCI archives and context copies remain in the private local
directory for diagnosis. The new task is explicit; task check runs only the
dependency-free semantic unit tests and existing offline gates.

## Comparison and status

reproducibility.json is machine-readable. Exit 0 means pass, exit 1 means an
observed mismatch, and exit 2 means inconclusive/unavailable. It records three
independent axes:

| Axis | This canary establishes |
| --- | --- |
| reproducibility | Result from the two actual selected-image builds, or inconclusive |
| vulnerability_sbom | unverified; use separate #60/#7 installed-image evidence |
| runtime_isolation_smoke | unverified; run existing image verification/smoke separately |

The [v1 schema](../schemas/image-reproducibility.v1.schema.json) describes the
comparison/canary report. Input hashes, run observations and checks are local
claims: this is not producer authentication or a cryptographic attestation.

The report separates raw archive, OCI index, manifest, config, compressed layer
and uncompressed layer identities from normalized merged filesystem equality and
runtime configuration equality. Passing requires equal manifests, normalized
filesystems and runtime configuration. OCI index and raw tar bytes are reported
separately: archive member ordering or export-wrapper annotations can change
those without changing the intended selected image. A docker save tar or gzip
checksum alone is not an image-content proof.

Normalization removes tar transport ordering, archive user/group names and
atime/ctime bookkeeping. It retains filesystem type, content hash, size, mode,
numeric UID/GID, precise mtime, symlink target hash, hardlink topology, device
numbers and xattr value hashes. Timestamps are **not** ignored. OCI descriptor
digest/size and config diff_ids must agree with actual bytes. Equal filesystem
content with different image config or manifest remains a failed image verdict.

The parser never extracts image layers to the host. It rejects traversal,
duplicate paths, ambiguous/unsupported metadata, unresolved hardlinks, unexpected
OCI inventory and excessive members/bytes. OCI whiteouts apply to lower-layer
entries before additions; opaque directory markers do not erase same-layer
new files. Unsupported semantics, compressed formats other than gzip, multiple
manifests/attestations and resource-limit failures are inconclusive.

Differences contain escaped paths, changed field names, candidate causes and
record hashes, with a 1,000-path report budget and total difference count.
Payloads, symlink target strings, xattr values and inherited environment values
are absent from the structured comparison. Full exports and private logs can
contain sensitive image content; keep them outside public source and review
before sharing. The canary performs no artifact upload or cache publication.

## Diagnosing a mismatch

Layer records retain the first filesystem hash divergence and compressed versus
uncompressed identities. Inspect retained local OCI exports, starting with
the first differing layer and listed paths. An independently installed
diffoscope can compare those archives locally; diffoscope is optional and this
producer never claims it ran. Review its output before sharing because it can
include image file contents.

Classifications are hypotheses, not automatic root-cause proof:

| Evidence | Causes to investigate |
| --- | --- |
| mtime | build clock, package maintainer scripts, SOURCE_DATE_EPOCH handling |
| UID/GID or mode | umask, archive ownership, user creation |
| content hash | download drift, generated IDs, embedded build/path prefixes |
| same filesystem, differing layers/manifest | archive order, config/history timestamps, toolchain metadata |
| hardlink/xattr/device differences | filesystem construction or exporter semantics |

Do not repair a failure by excluding the changed path or discarding metadata.
First establish the cause, apply a bounded recipe/tool fix, then repeat both
independent clean builds with newly recorded source/toolchain identity.

## Deliberate defect and controlled repair

~~~bash
task image:reproducibility:controls OUTPUT="$PWD/.cache/realm/repro-controls-new"
~~~

The small deterministic fixture creates two synthetic OCI images whose payload
is identical but whose build-stamp filesystem mtime embeds different build-clock
values (1 and 2). The comparator must fail and identify only mtime at that path.
The controlled repair uses SOURCE_DATE_EPOCH=1 for both mtimes and must pass.
controls.json retains both comparisons and marks the subject as synthetic.
These four tiny archives exercise the detector; they are not independent Realm
image builds and cannot satisfy #62's selected-image acceptance criterion.

## Relationship to other evidence

Existing [installed-image evidence](image-evidence.md) remains authoritative
for scanner pins, SBOMs, vulnerability findings, installed-lock checks and its
own exact local config identity. This canary does not modify or regenerate
historical receipts. Bind any new scanner capture to the actual selected image
identity independently; never transfer a clean scanner exit or historical smoke
result to a new image.

Package/version locks constrain input selection. Provenance describes or
authenticates where an output came from. Runtime hardening/smoke verifies
execution behavior. None independently demonstrates repeated-build content
equality. Registry identity, signatures, release readiness, image publication
and security policy remain outside this local comparison.

The selected cloud workspace failed startup before any commands could run
there. The actual image observations below ran separately in read-only public
GitHub Actions. Their receipts bind their own exact source/toolchain identities;
current-head offline, native smoke and canary results are linked in the pull
request. Source generation and synthetic controls alone establish no image proof.

The candidate PR also contains a branch-scoped read-only public Linux probe.
It resolves official moby/buildkit:v0.35.1 once to a digest before invoking the
same Task, retains bounded comparison/log evidence in the workflow log, and
uploads no artifacts or caches. Its actual exit and report decide qualification;
queued, skipped or failed setup steps establish no two-build result.

## First actual selected-image observation

The [safe first-probe receipt](evidence/image-reproducibility-first-probe.v1.json)
records two actual native AMD64 builds of source a37b0277e343ecbf011781aeb2ccf1af1094dd2b
in [public run 47632740895](https://github.com/egohygiene/realm/actions/runs/47632740895).
Both fresh uncached builders used official BuildKit v0.35.1 at
sha256:baf6138eb8c37644800c7c913fba051e840ebb9ba13eaf92d92ef9a1712d0b4c;
Docker was 28.0.4 and Buildx 0.39.1. Both built and both owned builders were removed.
The real image verdict was **fail**, with 58 filesystem paths differing.
Most changed fields were mtimes; content also differed in /etc/gitconfig,
ldconfig's aux-cache and apt/dpkg logs. Runtime config was equal, while OCI
manifests/config/layers differed. The timestamp-defect and repaired fixture
controls passed separately. No scanner or image smoke result is inferred.

This is an observed nondeterministic image, not a reproducibility success.
The receipt retains exact source/context/tool identities and safe differences;
it indexes workflow observations and is not an authenticated producer receipt
or the complete local OCI bundle. The structured evidence preserves all mtime
differences. Repairing package-generated clock/host metadata requires a reviewed
recipe change and a new pair of independent builds, rather than excluding files
or normalizing the comparator to conceal differences.

The next controlled exporter policy uses BuildKit's standard
rewrite-timestamp=true OCI output option with SOURCE_DATE_EPOCH. This changes
the exported image timestamps themselves; the comparator still compares every
mtime and the negative timestamp control must still fail. It does not remove
content differences. A bounded Git config diagnostic records only unique-key
ordering and hashes, never config values, before selecting any recipe fix.

The [second actual probe](evidence/image-reproducibility-exporter-probe.v1.json),
source d5783f68bf35569ab7f0a5a905bf92c1208d861f, confirmed that the controlled
exporter repair removes observed mtime differences. Four content differences
remained: /var/cache/ldconfig/aux-cache and apt history/term plus dpkg logs.
The canonical installer now removes those disposable transaction logs and
host-dependent auxiliary cache after recording package evidence; it retains
/etc/ld.so.cache. Installed-image verification checks that boundary. These are
image construction fixes; the comparator continues checking their full metadata.
/etc/gitconfig ordering is diagnosed separately and is never blanket-deleted.

The [third actual probe](evidence/image-reproducibility-cleanup-probe.v1.json),
source 7085ad3d7b3705f0afffc5c5a6d798b213260ed2, passed after disposable-state
cleanup: two independent builders produced equal OCI identity, filesystem
content/metadata, runtime config and raw tar bytes. Both builders were removed.
The archive SHA-256 was 5c9d111c291c863bb4ca8a30993fc374066b4b9798d1df8e0c03cc64551003e3.
This is a bounded observation for that exact source/toolchain pair. That pair's /etc/gitconfig key order and entry hashes matched; later repeated
qualification below exposed and diagnosed the remaining intermittent defect.
A passing bounded pair does not establish universal repeated-build determinism.

The [later failing LFS-order probe](evidence/image-reproducibility-lfs-order-probe.v1.json)
at source 7e42b2d67b6ca3b7c5dbe57f989932c09cb39774 isolated the remaining
/etc/gitconfig content difference. Both actual files contained unique keys and
had the same sorted-entry hash; safe key-order observations differed as
smudge/process/required/clean versus required/clean/smudge/process. Values were
not output. This establishes a key-order-only defect consistent with Git LFS
3.6.1's [map iteration during installation](https://github.com/git-lfs/git-lfs/blob/v3.6.1/lfs/attribute.go).

The installer now validates the exact four expected LFS filter values and
canonicalizes only their order within the existing LFS section. It preserves
other configuration, comments, section position, inode ownership and modes;
unexpected values/keys or unsupported section forms fail before replacement.
Real Bash/Git controls verify byte stability across input orders, unchanged Git
semantics and fail-closed preservation of unexpected configuration. This is a
recipe repair; filesystem comparison still compares the complete config bytes.

The [actual repaired LFS probe](evidence/image-reproducibility-lfs-repair-probe.v1.json)
at source 85f87afd752e024542902d458bc51875f26e4fb7 passed all comparisons.
Both independent builders produced archive SHA-256
623555bdec5a1ad1a1913f4cf8b337bdd7233c3d2d3d95e8284535a076983758,
including equal manifest/config/layers and full filesystem metadata. Safe
config diagnostics confirm clean/process/required/smudge order in both outputs,
with unchanged sorted-entry hashes from the failing case. Bash/ShellCheck and
23 focused controls passed before the builds. Both builders were removed.
Final current-head aggregate/native qualification is recorded in the PR.

Independent review then strengthened frozen-input binding: every frozen source
record and copied context byte/mode must match the selected Git commit before
Docker starts. A regression models dirty frozen bytes/modes followed by clean
live reads. The LFS section reader also preserves whitespace-indented unrelated
Git sections, including their clean/required keys. Both regressions passed in
the [reviewed source probe](evidence/image-reproducibility-reviewed-probe.v1.json)
at 9e22f814294e954499b60c73e94a07b464069e31: 24 focused controls and two real
independent builds passed with archive SHA-256
0178f7d6e62b5324d233b9fb9769f926f0a0bd29a3690490a0c9228a3dd83d18.
