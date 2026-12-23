#!/usr/bin/env bash
# The seed embeds the installation path. Restore only an exact cache hit
# in a clean CI workspace and refresh the two Make prerequisites.
set -euo pipefail
archive=${RUNNER_TEMP:?}/cinch-tools.tar
if [[ ${1:-} == true ]]; then
    tar xf "$archive"
    test -x .tools/cinch
    test -x .tools/reference/git-inn
    touch -c .tools/cinch .tools/reference/git-inn
else
    make toolchain-release .tools/reference/git-inn
    # The base-artifact command uses the default profile. Warm the strict
    # profile used by every parallel build and check instead.
    probe=$(mktemp -d "$RUNNER_TEMP/cinch-base.XXXXXXXX")
    trap 'rm -rf -- "$probe"' EXIT
    printf 'main: Int\nmain = 0\n' > "$probe/main.cinch"
    CINCH_DEBUG_BASE_ARTIFACT=1 .tools/cinch check --deny-todo "$probe/main.cinch"
    # Keep only installed dependencies, before compiling any project code.
    root=.tools/$(readlink .tools/cinch | cut -d/ -f1)
    tar cf "$archive" .tools/cinch .tools/reference .tools/shared/base-artifact \
        "$root"/{LICENSE,tooling/data/unicode17-BSD-LICENSE.txt,packages} \
        "$root"/seed/target/release/cinch "$root"/seed/runtime/target/release/libcinchruntime.a
fi
