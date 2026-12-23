#!/usr/bin/env bash
# Run in a fresh checkout after make client-inputs and the cache lookup.
set -euo pipefail
archive=${RUNNER_TEMP:?}/cinch-client.tar
client=bin/git-cinch
manifest=src/build/main.manifest.json
objects=.tools/shared/instantiation

if [[ ${REUSE_CLIENT:?} == true ]]; then
    # Use extraction time for Make's fresh checkout prerequisites.
    tar -xmf "$archive" "$client" "$manifest"
    test -x "$client"
    test -s "$manifest"
    make -q all
    exit 0
fi

if [[ -f $archive ]]; then
    # Never extract another revision's executable, manifest or query cache.
    tar -xf "$archive" "$objects"
    echo "Restored compiler objects. Building a new client."
fi
bash scripts/ci-make.sh all
# Keep just the object and interface pairs this link actually needed.
# The pinned seed lists absolute paths under CINCH_SHARED_CACHE.
mkdir -p "$objects"
files=()
list=$client.ll.query-cache.json.instantiations
if [[ -f $list ]]; then
    while IFS= read -r path; do
        dir=${path%/instantiation.o}
        key=${dir##*/}
        [[ $key =~ ^[0-9a-f]{64}$ && $path == "$PWD/$objects/$key/instantiation.o" ]]
        files+=("$objects/$key/instantiation.o" "$objects/$key/build/package.cpk")
    done < "$list"
fi
echo "Saving ${#files[@]} files from linked instantiations."
tar --no-recursion -cf "$archive" "$client" "$manifest" "$objects" "${files[@]}"
