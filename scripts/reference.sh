#!/usr/bin/env bash
# Install only in this checkout. Never resolve a reference from the caller's PATH.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .tools/reference
tmp=$(mktemp .tools/reference/inn.XXXXXXXX)
trap 'rm -f "$tmp"' EXIT
curl -fsSL --retry 3 --proto '=https' \
    https://github.com/bazer/the-git-inn/releases/download/v0.8.0/git-inn-v0.8.0-linux-x86_64 -o "$tmp"
echo "5ebf5762ac11767b3bca9c1cf3e20b9663fa7bd0892090234e784de789f0e464  $tmp" | sha256sum --check
chmod +x "$tmp"
mv "$tmp" .tools/reference/git-inn
