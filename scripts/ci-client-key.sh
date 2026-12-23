#!/usr/bin/env bash
# Run after make client-inputs. Hash names as well as contents so moves,
# deletions and edits all invalidate the pair of executable and manifest.
set -euo pipefail
root=.tools/$(readlink .tools/cinch | cut -d/ -f1)
{
    printf '%s\n' "${ImageVersion:-local}" "${CINCH_CLANG:?}"
    git ls-files -z -- src Makefile scripts .github/workflows/linux.yml | xargs -0 sha256sum
    sha256sum .tools/cinch "$root/seed/runtime/target/release/libcinchruntime.a" \
        "$(command -v "$CINCH_CLANG")" src/build/width.cinch bin/*.o "$(cc -print-file-name=libsqlite3.so)"
} | sha256sum | cut -d' ' -f1
