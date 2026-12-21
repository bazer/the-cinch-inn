# Linux development

## Toolchain

[The bootstrap script](../scripts/toolchain.sh) verifies SHA-256 digests
before extracting [Cinch 65ea4ee](https://github.com/iand675/cinch/tree/65ea4eeaa34be0b5844f7129146261ee3b74182a)
and Tree-sitter CLI 0.25.10. It builds the Rust seed compiler and runtime
with the upstream Cargo lockfiles. The compiler uses the standard library
from the same source tree. We use the seed because the Linux Stage 3
nightlies for 65ea4ee and 2b438d1 exited 1 without diagnostics on a minimal
program during setup. The seed supports linking native objects for probes.

Run `make toolchain` to build just the compiler and runtime. Run `make clean`
to discard project outputs. A fresh checkout with empty Cargo and Cinch
caches reproduces the cold build. Use `make test` to exercise installation
and Git dispatch with each executable alone and both PATH orders. The
[reference download](../scripts/reference.sh) pins the Linux x86-64 release
separately. Building the application needs no reference client.

The compiler runs with `--deny-todo`. Inspect the generated manifest in
`src/build/` for the trust boundary, including the standard library and
native primitives. Stage 1A declares no application axioms or proofs.

### Initial measurements

On Linux x86-64 in a Debian container (Rust 1.99.1, Clang 21), one
`/usr/bin/time -v` run of the seed build took 114 s with 6,131,552 KiB
peak RSS. The first CLI build took 79.57 s and 568,056 KiB. After editing
the usage error and keeping the standard library cache, a clean application
build plus CLI tests took 14.57 s and 394,124 KiB. The unstripped executable
was 10,936,096 bytes. These single observations guide development. Stage 7
will measure distributions under controlled conditions.
