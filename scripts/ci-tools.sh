#!/usr/bin/env bash
# The seed embeds the installation path. Restore only an exact cache hit
# in a clean CI workspace and refresh the two Make prerequisites.
set -euo pipefail
archive=${RUNNER_TEMP:?}/cinch-tools.tar
prefix=$PWD/.tools/linux
if [[ ${1:-} == true ]]; then
    tar xf "$archive"
    test -x .tools/cinch
    test -x .tools/reference/git-inn
    touch -c .tools/cinch .tools/reference/git-inn
else
    # Extract the missing Ubuntu tools privately. Never unpack a cache as root.
    mkdir -p "$prefix"
    (
        cd "$(mktemp -d "$RUNNER_TEMP/cinch-debs.XXXXXXXX")"
        sudo apt-get update -qq
        apt-get download clang-19 libclang-common-19-dev libclang-cpp19 libllvm19 \
            fish fish-common zsh zsh-common
        for deb in *.deb; do dpkg-deb -x "$deb" "$prefix"; done
    )
fi

export PATH="$prefix/usr/bin:$prefix/bin:$PATH"
export LD_LIBRARY_PATH="$prefix/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
"$CINCH_CLANG" --version
fish --version
zsh --version
test -r /usr/include/sqlite3.h
test -r /usr/share/bash-completion/completions/git
{
    echo "LD_LIBRARY_PATH=$LD_LIBRARY_PATH"
    echo "CINCH_ZSH_ROOT=$prefix/usr"
    echo "CINCH_FISH_DATA=$prefix/usr/share/fish"
} >> "$GITHUB_ENV"
printf '%s\n' "$prefix/usr/bin" "$prefix/bin" >> "$GITHUB_PATH"

if [[ ${1:-} != true ]]; then
    make toolchain-release .tools/reference/git-inn
    # The base-artifact command uses the default profile. Warm the strict
    # profile used by every parallel build and check instead.
    probe=$(mktemp -d "$RUNNER_TEMP/cinch-base.XXXXXXXX")
    trap 'rm -rf -- "$probe"' EXIT
    printf 'main: Int\nmain = 0\n' > "$probe/main.cinch"
    CINCH_DEBUG_BASE_ARTIFACT=1 .tools/cinch check --deny-todo "$probe/main.cinch"
    # Keep only installed dependencies, before compiling any project code.
    root=.tools/$(readlink .tools/cinch | cut -d/ -f1)
    tar cf "$archive" .tools/linux .tools/cinch .tools/reference .tools/shared/base-artifact \
        "$root"/{LICENSE,tooling/data/unicode17-BSD-LICENSE.txt,packages} \
        "$root"/seed/target/release/cinch "$root"/seed/runtime/target/release/libcinchruntime.a
fi
