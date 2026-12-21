# Source after Git's Bash completion. Git dispatches "git cinch" to _git_cinch.
_git_cinch_candidates=candidates.bash
if [[ ${BASH_SOURCE[0]} == */* ]]; then
    _git_cinch_candidates=${BASH_SOURCE[0]%/*}/candidates.bash
fi
[[ $_git_cinch_candidates == /* ]] || _git_cinch_candidates=$PWD/$_git_cinch_candidates

_git_cinch_direct() {
    local start=${1:-1} candidate mode=empty
    [[ -z ${words[cword]-} ]] || mode=commands
    [[ ${words[cword]-} != -* ]] || mode=options
    COMPREPLY=()
    while IFS= read -r candidate; do
        [[ $candidate == "${words[cword]-}"* ]] && COMPREPLY+=("$candidate")
    done < <(
        if (( cword > start )); then
            printf '%s\0' "${words[@]:start:cword-start}"
        fi | /bin/bash -p "$_git_cinch_candidates" "$mode"
    )
    return 0
}
_git_cinch() {
    compopt +o default +o bashdefault +o nospace 2>/dev/null || :
    _git_cinch_direct "$(( ${__git_cmd_idx:-1} + 1 ))"
}
_git_cinch_standalone() {
    local cur words cword prev
    _get_comp_words_by_ref -n =: cur words cword prev
    _git_cinch_direct 1
}
complete -F _git_cinch_standalone git-cinch
