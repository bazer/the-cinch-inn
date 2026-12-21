#!/usr/bin/env bash
# Install only in this checkout. Never resolve a reference from the caller's PATH.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .tools/reference
cd .tools/reference
tmp=$(mktemp -d ./build.XXXXXXXX)
trap 'rm -rf "$tmp"' EXIT

download() {
    curl -fsSL --retry 3 --proto '=https' "$1" -o "$tmp/$2"
    echo "$3  $tmp/$2" | sha256sum --check
}

download https://github.com/bazer/the-git-inn/releases/download/v0.8.0/git-inn-v0.8.0-linux-x86_64 \
    git-inn.bin 5ebf5762ac11767b3bca9c1cf3e20b9663fa7bd0892090234e784de789f0e464

# Git Inn loads SQLite dynamically. Its detailed tables use json_pretty,
# which is missing from Ubuntu 24.04's libsqlite3 3.45.1.
download https://www.sqlite.org/2024/sqlite-amalgamation-3460100.zip \
    sqlite.zip 77823cb110929c2bcb0f5d48e4833b5c59a8a6e40cdea3936b99e199dbbe5784
python3 -m zipfile -e "$tmp/sqlite.zip" "$tmp"
cc -shared -fPIC -DSQLITE_THREADSAFE=1 -Wl,-soname,libsqlite3.so.0 \
    -o "$tmp/libsqlite3.so.0" "$tmp/sqlite-amalgamation-3460100/sqlite3.c" -lpthread -ldl -lm

# Only the reference uses the pinned library. exec preserves the PID and
# terminal descriptors that the interrupt and watch tests exercise.
cat > "$tmp/git-inn" <<'LAUNCHER'
#!/bin/sh
dir=${0%/*}
export LD_LIBRARY_PATH="$dir"
exec "$dir/git-inn.bin" "$@"
LAUNCHER
chmod 755 "$tmp/git-inn" "$tmp/git-inn.bin" "$tmp/libsqlite3.so.0"
mv "$tmp/libsqlite3.so.0" "$tmp/git-inn.bin" .
mv "$tmp/git-inn" .
