#!/usr/bin/env bash
# Build the SSH test fixture without sending the checkout to the builder.
set -euo pipefail
cd "$(dirname "$0")/.."
runner=${CONTAINER_ENGINE:-docker}
tmp=$(mktemp -d)
image="localhost/cinch-ssh-test:${tmp##*/}"
archive=${CINCH_SSH_ARCHIVE:-}
if [[ -n $archive ]]; then
    digest=$(sha256sum tests/ssh.Dockerfile)
    image="localhost/cinch-ssh-test:${digest%% *}"
fi
built=false
cleanup() {
    if "$built"; then
        "$runner" image rm "$image" >/dev/null
    fi
    rmdir "$tmp"
}
trap cleanup EXIT
if "$runner" image inspect "$image" >/dev/null 2>&1; then
    echo "Expected an unused SSH test image tag." >&2
    exit 1
fi
if [[ -n $archive && -f $archive ]]; then
    "$runner" load -i "$archive"
    "$runner" image inspect "$image" >/dev/null
else
    "$runner" build -t "$image" -f - "$tmp" < tests/ssh.Dockerfile
fi
built=true
# Only save the empty fixture, before it sees either binary or any keys.
if [[ -n $archive && ! -f $archive ]]; then
    "$runner" save -o "$archive" "$image"
fi

# Each client gets its own loopback network, home, host keys and SSH agent.
run_client() {
    local client=$1
    shift
    tar cf - "$@" comparison/{compare,ssh_loopback}.py |
        "$runner" run --rm --network=none --cap-drop=ALL -i --env "TEST_SSH_CLIENT=$client" "$image"
}
run_client git-cinch bin/git-cinch &
cinch_pid=$!
run_client git-inn .tools/reference/{git-inn,git-inn.bin,libsqlite3.so.0} &
inn_pid=$!
# Reap both before removing the image, even when the first client fails.
status=0
wait "$cinch_pid" || status=1
wait "$inn_pid" || status=1
((status == 0))
