# Shared Ruby CLI pilot

Select `ruby-tools` explicitly to add YARD 0.9.37 and Ruby 3.3.8 to the
existing language-neutral base Dev Container. Base and full profiles retain
their existing selections. This experimental source projection does not
require a consumer Gemfile or create application dependencies.

```sh
python3 tools/realm_shared_ruby_cli.py plan --profile ruby-tools --platform linux/amd64
# Separately acquire the exact artifact identified in config/shared-ruby-cli.v1.json.
python3 tools/realm_shared_ruby_cli.py generate --profile ruby-tools --platform linux/amd64 \
  --gem-archive /absolute/path/yard-0.9.37.gem --output /absolute/path/new-bundle
python3 tools/realm_shared_ruby_cli.py check --profile ruby-tools --platform linux/amd64 \
  --gem-archive /absolute/path/yard-0.9.37.gem --output /absolute/path/new-bundle
```

Choose `linux/arm64` for ARM64 source. Output must be new; existing authored
configuration is never replaced. Generation verifies the dependency-free gem's
exact size/SHA-256 offline. It reuses the base generator and retains its signed
Debian snapshot, package intent, scripts and ordinary `vscode` user. The additive
layer installs exact Ruby package roots from that same snapshot and the local
gem. Remaining APT dependencies resolve within the pinned signed snapshot;
this is not yet an installed Ruby dependency-closure receipt.

`yard` and `yardoc` wrappers scope `GEM_HOME`/`GEM_PATH` to the shared tool
process. They do not change shell-global gem configuration. The generated
Dockerfile includes ordinary-user version and disposable documentation smoke
steps. Running a documentation parser executes a selected tool against selected
input; use reviewed repositories and keep application Bundler state independent.
The fixed gem has no runtime dependencies. A future dependency or version
change requires a reviewed Realm-owned lock and a new qualification.

On 2026-12-13, actual anonymous RubyGems metadata and downloaded gem bytes
agreed on SHA-256
`a6e910399e78e613f80ba9add9ba7c394b1a935f083cccbef82903a3d2a26992`.
The 750592-byte archive's metadata declares no dependencies and an MIT license.
Hash-bound signed-snapshot package indexes identify Ruby `3.3.8-2` for AMD64
and ARM64; the exact AMD64 package bytes were checked and contain `gem3.3` and
`ruby3.3`. These are artifact observations, not executed Ruby results.

The native image build, ordinary-user YARD smoke, integrated-terminal use,
full installed APT closure and native AMD64/ARM64 Docker/Podman lanes remain
unqualified. No image was built, pulled or published for this checkpoint.
Track those with [#76](https://github.com/egohygiene/realm/issues/76),
[#25](https://github.com/egohygiene/realm/issues/25),
[#60](https://github.com/egohygiene/realm/issues/60) and the
[foundation roadmap](https://github.com/egohygiene/.github/issues/96).
