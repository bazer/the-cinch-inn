#!/usr/bin/env bash
# Stage the binary already tested by CI and verify its version and notices.
set -euo pipefail
cd "$(dirname "$0")/.."
tag=${1:?expected a release tag}
[[ $tag =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ && $(uname -sm) == 'Linux x86_64' ]] ||
    { echo 'Expected a vX.Y.Z tag and Linux x86-64.' >&2; exit 1; }

seed=$(sed -n 's/^revision=//p' scripts/toolchain.sh)
[[ $seed =~ ^[0-9a-f]{40}$ ]]
expected="git-cinch ${tag#v}
cinch seed $seed
schema 5"
[[ $(bin/git-cinch --version --details) == "$expected" ]] ||
    { echo 'Release tag, compiler revision or schema mismatch.' >&2; exit 1; }

asset=git-cinch-$tag-linux-x86_64
mkdir -p build
work=$(mktemp -d build/package.XXXXXXXX)
trap 'rm -rf -- "$work"' EXIT
install -m755 bin/git-cinch "$work/$asset"
{
    cat NOTICES.md
    printf '\n## Cinch runtime, standard library and terminal width implementation\n\n'
    cat ".tools/cinch-$seed/LICENSE"
    printf '\n## Unicode character tables distributed with Cinch\n\n'
    cat ".tools/cinch-$seed/tooling/data/unicode17-BSD-LICENSE.txt"
} > "$work/NOTICES.txt"
(
    cd "$work"
    sha256sum "$asset" NOTICES.txt > SHA256SUMS
    sha256sum --strict -c SHA256SUMS
)
mkdir -p build/release
mv -f "$work/$asset" "$work/NOTICES.txt" "$work/SHA256SUMS" build/release/
