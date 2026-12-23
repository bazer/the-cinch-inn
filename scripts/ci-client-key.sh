#!/usr/bin/env bash
# Both keys also include the Linux tools key in the workflow. Cinch selects
# individual instantiations by content within a compatible environment.
set -euo pipefail
root=.tools/$(readlink .tools/cinch | cut -d/ -f1)
objects=$({
    printf '%s\n' "${ImageVersion:-local}" "${CINCH_CLANG:?}"
    sha256sum .tools/cinch "$root/seed/runtime/target/release/libcinchruntime.a" \
        "$(command -v "$CINCH_CLANG")"
} | sha256sum)
# Only an exact match, including source paths and contents, can skip a build.
client=$({
    git ls-files -z -- src Makefile scripts .github/workflows/linux.yml | xargs -0 sha256sum || exit 1
    sha256sum src/build/width.cinch bin/*.o "$(cc -print-file-name=libsqlite3.so)"
} | sha256sum)
printf 'objects=%s\nclient=%s\n' "${objects%% *}" "${client%% *}"
