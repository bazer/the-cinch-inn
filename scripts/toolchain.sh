#!/usr/bin/env bash
# Build the Cinch seed compiler, runtime and matching standard library locally.
set -euo pipefail
cd "$(dirname "$0")/.."
revision=65ea4eeaa34be0b5844f7129146261ee3b74182a
source_sha=808f5999bb8e0ed37814dcf4b114fa219008a9ad92c9dcbfac065d44d6a2a166
parser_sha=8283ddba69253c698f6e987ba0e2f9285e079c8db4d36ebe1394b5bb3a0ebdfd
if [[ $(uname -sm) != 'Linux x86_64' ]]; then
    echo 'The pinned toolchain currently targets Linux x86_64.' >&2
    exit 1
fi

profile=${1:-dev}
case "$profile" in
    dev) target=debug ;;
    release) target=release ;;
    --prepare) ;;
    *) echo "Unknown compiler profile: $profile" >&2; exit 2 ;;
esac

mkdir -p .tools
tmp=$(mktemp -d "$PWD/.tools/download.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT

download() {
    curl -fsSL --retry 3 --proto '=https' "$1" -o "$tmp/$2"
    echo "$3  $tmp/$2" | sha256sum --check >&2
}

root=.tools/cinch-$revision
if [[ ! -d $root ]]; then
    download "https://codeload.github.com/iand675/cinch/tar.gz/$revision" source.tar.gz "$source_sha"
    mkdir "$tmp/source"
    tar -xzf "$tmp/source.tar.gz" -C "$tmp/source" --strip-components=1
    mv -T "$tmp/source" "$root"
fi
export TREE_SITTER="$PWD/.tools/tree-sitter-0.25.10"
if [[ ! -x $TREE_SITTER ]]; then
    download https://github.com/tree-sitter/tree-sitter/releases/download/v0.25.10/tree-sitter-linux-x64.gz parser.gz "$parser_sha"
    gzip -dc "$tmp/parser.gz" > "$tmp/tree-sitter"
    chmod +x "$tmp/tree-sitter"
    mv "$tmp/tree-sitter" "$TREE_SITTER"
fi

if [[ $profile == --prepare ]]; then
    # The profile study builds both compilers from this one verified tree.
    printf '%s\n' "$root" "$TREE_SITTER"
    exit 0
fi
cd "$root"
export CARGO_PROFILE_DEV_DEBUG=0 CARGO_INCREMENTAL=0
cargo build --locked --profile "$profile" --manifest-path seed/Cargo.toml --bin cinch
cargo build --locked --release --manifest-path seed/runtime/Cargo.toml
# Switching back to a previously built compiler must invalidate Make outputs.
test -x "seed/target/$target/cinch"
touch "seed/target/$target/cinch"
ln -s "cinch-$revision/seed/target/$target/cinch" "$tmp/cinch"
mv -Tf "$tmp/cinch" ../cinch
