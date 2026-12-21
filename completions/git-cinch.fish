set -g __git_cinch_candidates (path dirname (path resolve (status filename)))/candidates.bash
function __git_cinch_complete
    set -l mode empty
    set -l current (commandline -ct)
    test -z "$current"; or set mode commands
    string match -q -- '-*' "$current"; and set mode options
    set -l words (commandline -opc)
    set -e words[1]
    if test "$argv[1]" = git
        set -e words[1]
    end
    begin
        if count $words >/dev/null
            printf '%s\0' $words
        end
    end | /bin/bash -p "$__git_cinch_candidates" "$mode"
end
complete -c git-cinch -f -a '(__git_cinch_complete git-cinch)'
complete -c git -n 'string match -q -- cinch (commandline -opc)[2]' -f -a '(__git_cinch_complete git)'
