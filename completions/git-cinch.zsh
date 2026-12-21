# Zsh's _git dispatches external subcommands to _git-<name>.
_git_cinch_candidates=${${(%):-%x}:A:h}/candidates.bash
_git-cinch() {
    local -a candidates
    local mode=empty
    [[ -z ${words[CURRENT]} ]] || mode=commands
    [[ ${words[CURRENT]} != -* ]] || mode=options
    candidates=("${(@f)$(
        if (( CURRENT > 2 )); then
            printf '%s\0' "${(@Q)words[2,CURRENT-1]}"
        fi | /bin/bash -p "$_git_cinch_candidates" "$mode"
    )}")
    [[ -n $candidates[1] ]] && compadd -- "${candidates[@]}"
}
compdef _git-cinch git-cinch
