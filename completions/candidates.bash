# Completed arguments arrive NUL-separated on stdin. The adapter passes
# only the type of the current prefix, never user input, in argv.
# Split grammar rows into words without treating [ROOM] as a file glob.
set -f

# Mirrors git-cinch help commands. Checked by tests/completions.py.
flags='--json --path --help -h --version --details --include-heartbeats --watch --table --fast --sandbox --probe-remote --dry-run --apply --legacy-stopped'
values='--source --pool --name --base-branch --remote --sync --repo --owner --session --limit --stale-minutes --before --root --interval --width --color --time-zone'
vocabulary() {
    offer 'book TASK' '--repo --session --json'
    offer 'room' '--path --session --json'
    offer 'resume' '--session --json'
    offer 'leave' '--session --json'
    offer 'retry' '--session --json'
    offer 'status [ROOM]' '--fast --stale-minutes --repo --details --table --json --watch --interval --width --color'
    offer 'history [ROOM]' '--owner --limit --before --include-heartbeats --repo --details --table --json --watch --interval --width --color'
    offer 'doctor' '--sandbox --session --probe-remote --json'
    offer 'pool' '--json'
    offer 'pool create SOURCE [N]' '--name --time-zone --repo --base-branch --remote --sync --json'
    offer 'pool expand to N' '--repo --source --json'
    offer 'pool register PATH' '--name --repo --base-branch --remote --sync --json'
    offer 'pool set-sync POLICY' '--repo --dry-run --json'
    offer 'pool import FILE' '--root --legacy-stopped --repo --base-branch --remote --sync --json'
    offer 'maintenance' '--repo --json'
    offer 'maintenance remove [ROOM BRANCH]' '--dry-run --apply --json'
    offer 'instructions' '--repo'
    offer 'help [COMMAND]' ''
    offer 'help commands' ''
    offer '--version' '--details'
}

mode=${1:-all}
used=' '
pending=
args=()
policies='on-book both none'
fixed_values() {
    case $1 in
        --sync) echo "$policies" ;;
        --color) echo 'auto always never' ;;
    esac
}
has() { [[ $used == *" $1 "* ]]; }
while IFS= read -r -d '' word; do
    if [[ $pending ]]; then
        [[ $word && $word != --* && $word != -h ]] || exit 0
        choices=$(fixed_values "$pending")
        if [[ $choices ]]; then
            [[ $word != *[[:space:]]* && " $choices " == *" $word "* ]] || exit 0
        fi
        pending=
        continue
    fi
    case $word in
        -*) [[ $word != *[[:space:]]* ]] || exit 0
            if [[ " $values " == *" $word "* ]]; then
                pending=$word
            elif [[ " $flags " != *" $word "* ]]; then
                exit 0
            fi ;;
        *) args+=("$word"); continue ;;
    esac
    has "$word" && exit 0
    used+="$word "
done
if has --help || has -h; then exit 0; fi
if has --version; then
    [[ $used == ' --version ' && ! $pending && ${#args[@]} == 0 && $mode != empty ]] && echo --details
    exit 0
fi
excluded=$used
exclusive() {
    local option chosen=
    for option; do
        if has "$option"; then
            [[ -z $chosen ]] || exit 0
            chosen=$option
            excluded+="$* "
        fi
    done
}
exclusive --path --json
exclusive --apply --dry-run
exclusive --json --watch --table
exclusive --interval --json --table

# A help topic accepts command names only. Other patterns can include free
# arguments, a fixed "to", a policy, or repeated selections for scripts.
topic=
if [[ ${args[0]} == help ]]; then
    topic=1
    args=("${args[@]:1}")
fi
offer() {
    local pattern=$1 options="--pool $2" i=0 part option next=
    [[ $pattern != --version ]] || return 0
    if [[ $topic ]]; then
        [[ $pattern != help* ]] || return 0
        options='--pool'
    fi
    for option in $used $pending; do
        [[ " $options " == *" $option "* ]] || return 0
    done
    if [[ $pattern == 'maintenance remove '* ]]; then
        pattern='maintenance remove'
        if (( ${#args[@]} > 1 )); then
            [[ ${args[0]} == maintenance && ${args[1]} == remove ]] || return 0
            [[ ! $topic ]] && (( ${#args[@]} > 2 && (${#args[@]} - 2) % 3 == 0 )) || return 0
            i=${#args[@]}
            pattern=
        fi
    fi
    for part in $pattern; do
        case $part in
            [A-Z]*|'['*) [[ ! $topic ]] || break ;;
            to) [[ ! $topic ]] || break ;;
        esac
        if (( i == ${#args[@]} )); then
            case $part in
                POLICY) next=$policies ;;
                [A-Z]*|'['*) ;;
                *) next=$part ;;
            esac
            break
        fi
        case $part in
            POLICY) [[ ${args[i]} != *[[:space:]]* && " $policies " == *" ${args[i]} "* ]] || return 0 ;;
            [A-Z]*|'['*) ;;
            *) [[ $part == "${args[i]}" ]] || return 0 ;;
        esac
        ((++i))
    done
    (( i == ${#args[@]} )) || return 0
    if [[ $pending ]]; then
        fixed_values "$pending"
        return 0
    fi
    [[ -z $next ]] || echo "$next"
    [[ ! $topic ]] || return 0
    for option in $options; do
        [[ $excluded == *" $option "* ]] && continue
        case $option in
            --apply|--dry-run) [[ $pattern != 'maintenance remove' ]] || continue ;;
            --interval) has --watch || continue ;;
            --probe-remote) has --sandbox || continue ;;
            --session) [[ $pattern != doctor ]] || has --sandbox || continue ;;
        esac
        echo "$option"
    done
}

choices() {
    if (( ! ${#args[@]} )) && [[ ! $pending ]]; then
        if [[ $topic ]]; then echo commands
        elif [[ $used == ' ' ]]; then echo '-h --help --version'; fi
    fi
    vocabulary
}
declare -A emitted
for candidate in $(choices); do
    if [[ ! $pending ]]; then
        case $mode in
            options) [[ $candidate == -* ]] || continue ;;
            commands|empty)
                [[ $candidate != -* ]] || continue
                if [[ $mode == empty && ! $topic && ${#args[@]} == 0 && $used == ' ' ]]; then
                    case $candidate in book|room|resume|leave|status|help) ;; *) continue ;; esac
                fi ;;
        esac
    fi
    if [[ ! ${emitted[$candidate]} ]]; then
        printf '%s\n' "$candidate"
        emitted[$candidate]=1
    fi
done
