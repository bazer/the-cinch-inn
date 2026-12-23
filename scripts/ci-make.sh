#!/usr/bin/env bash
# Even a cold run primes the strict base library before invoking Make.
set -euo pipefail
log=$(mktemp)
trap 'rm -f -- "$log"' EXIT
CINCH_DEBUG_BASE_ARTIFACT=1 make "$@" 2>&1 | tee "$log"
if grep -q '^cinch: base artifact: miss ' "$log" || ! grep -q '^cinch: base artifact: hit ' "$log"; then
    echo '::warning::Cinch did not consistently reuse the prepared base library. Check the compiler environment and cache keys.'
fi
