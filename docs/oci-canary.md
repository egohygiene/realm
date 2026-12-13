# Local Docker and Podman canary

The same bounded canary accepts an explicitly selected local Docker or Podman
engine. Its default is an inert plan. It never pulls or builds an image.

```sh
python3 tools/realm_oci_canary.py --engine docker \
  --image sha256:FULL_64_HEX_LOCAL_IMAGE_ID --platform linux/amd64 \
  --source-revision FULL_40_HEX_COMMIT
# Repeat the same command with --execute only when the local lane is prepared.
```

Use `--engine podman` for Podman and `linux/arm64` for ARM64. The source
checkout must be clean at the selected commit. The locally present image must
match the requested platform and full source revision label and declare a
non-root default user. A source label is an admission check, not provenance.
Engine client/server and host/image architecture observations stay distinct;
emulated execution is never relabeled native.

The owned disposable container has no network or host mounts, a read-only root,
dropped capabilities, no-new-privileges and a 16 MiB temporary filesystem. It
checks ordinary-user identity, Bash availability, platform observations and a
temporary write. Every engine operation has a deadline and output bound.
Cleanup rechecks the exact container ID, image, generated name and nonce label;
changed ownership refuses removal. If creation or cleanup is indeterminate,
the report retains a recovery name and requires local inspection. It never
claims that an unconfirmed container was removed.

Local reports may identify a source revision and engine configuration; review
them before sharing. Engine endpoint authority is supplied by the caller.
There is no registry authentication, mount discovery, daemon configuration,
service exposure or automatic publication.

The automated controls use closed engine fixtures to exercise actual argv,
ownership, failure and cleanup transitions. Neither a real Docker nor Podman
container ran for this source checkpoint. Native image/host acceptance remains
[#68](https://github.com/egohygiene/realm/issues/68), #25/#60 and the
[foundation roadmap](https://github.com/egohygiene/.github/issues/96).
