#!/usr/bin/env bash
# Adapted from the Git Inn 0.8.0 shell tests. See NOTICES.md.
set -euo pipefail

root=$PWD
cli=$root/bin/git-cinch
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cd "$tmp"
unset GIT_INN_SESSION CODEX_THREAD_ID REPO_POOL BASH_ENV ENV
export REPO_POOL="$tmp/never-created"
export HOME=$tmp XDG_CONFIG_HOME=$tmp/config XDG_DATA_HOME=$tmp/data
export HISTFILE=/dev/null INPUTRC=/dev/null TERM=dumb CODEX_THREAD_ID=private-session
export GIT_COMPLETION=${GIT_COMPLETION:-/usr/share/bash-completion/completions/git}
fail() { echo "$*" >&2; exit 1; }

"$cli" -h >help
"$cli" help commands >catalog
python3 "$root/tests/completions.py" "$root"

# Load stock Git completion and use a real Tab. Stub the submitted lines,
# allowing Git's own command-name lookup. Catch accidental CLI invocations.
export adapters="$HOME/.local/share/git-cinch/completions"
mkdir -p "$adapters" bin
cp "$root"/completions/* "$adapters/"
printf '#!/bin/sh\ntouch "$HOME/invoked"\nexit 1\n' >bin/git-cinch
chmod +x bin/git-cinch
export PATH="$tmp/bin:$PATH"
# Loading from the current directory should survive a later cd.
(
    cd "$adapters"
    source git-cinch.bash
    cd "$tmp"
    words=(git-cinch room --pa)
    cword=2
    _git_cinch_direct
    [[ ${COMPREPLY[*]} == --path ]]
)
touch private-session
export removal="maintenance remove demo refs/heads/topic $(printf '%040d' 1)"
cat >capture <<'SHELL'
git-cinch() { echo "DIRECT $*"; }
git() {
    case $1 in
        cinch|stat*) echo "GIT $*" ;;
        *) command git "$@" ;;
    esac
}
SHELL
for shell in bash zsh; do
    if [[ $shell == bash ]]; then
        run='bash --norc --noprofile -i'
        echo 'source "$GIT_COMPLETION"' >init
    else
        run='zsh -f -i'
        cat >init <<'ZSH'
if [[ -n $CINCH_ZSH_ROOT ]]; then
    module_path=($CINCH_ZSH_ROOT/lib*/zsh/*(/N) $CINCH_ZSH_ROOT/lib/*/zsh/*(/N))
    fpath=($CINCH_ZSH_ROOT/share/zsh/functions/Completion{,/*(/)})
fi
autoload -Uz compinit
compinit -D -u
ZSH
    fi
    echo "source \"\$adapters/git-cinch.$shell\"" >>init
    cat capture >>init
    {
        printf 'source ./init\n'
        for form in git-cinch 'git cinch'; do
            printf '%s room --pa\t\n' "$form"
            printf '%s room --json --pa\t\n' "$form"
            printf '%s room --path --js\t\n' "$form"
            printf '%s maintenance rem\t\n' "$form"
            printf '%s maintenance remove priv\t\n' "$form"
            printf '%s %s --ap\t\n' "$form" "$removal"
            printf '%s %s --dry\t\n' "$form" "$removal"
            printf '%s %s --dry-run --ap\t\n' "$form" "$removal"
            printf '%s bo\t\n' "$form"
            printf '%s pool set\t\n' "$form"
            printf '%s --pool "missing pool" pool set-sync on\t\n' "$form"
            printf '%s book "my task" --ses\t\n' "$form"
            printf '%s pool expand t\t\n' "$form"
            printf '%s book --session priv\t\n' "$form"
            printf '%s status --fast --json --sho\t\n' "$form"
        done
        printf 'git statu\t\nexit\n'
    } | script -qec "$run" /dev/null >session
    tr -d '\r' <session >lines
    check_line() { grep -Fxq -- "$1" lines || { cat lines; fail "$shell expected $1"; }; }
    for prefix in DIRECT 'GIT cinch'; do
        check_line "$prefix room --path"
        check_line "$prefix room --json --pa"
        check_line "$prefix room --path --js"
        check_line "$prefix maintenance remove"
        check_line "$prefix maintenance remove priv"
        check_line "$prefix $removal --apply"
        check_line "$prefix $removal --dry-run"
        check_line "$prefix $removal --dry-run --ap"
        check_line "$prefix book"
        check_line "$prefix pool set-sync"
        check_line "$prefix --pool missing pool pool set-sync on-book"
        check_line "$prefix book my task --session"
        check_line "$prefix pool expand to"
        check_line "$prefix book --session priv"
        check_line "$prefix status --fast --json --sho"
    done
    check_line 'GIT status'
done

fish --no-config -c '
    # Fish 3 skips its standard search paths under --no-config.
    set -l stock $__fish_data_dir
    if set -q CINCH_FISH_DATA
        set stock "$CINCH_FISH_DATA"
    end
    set -p fish_complete_path "$stock/completions"
    set -p fish_function_path "$stock/functions"
    complete -C "git statu"
    source "$adapters/git-cinch.fish"
    for form in git-cinch "git cinch"
        for line in "room --pa" "room --json --pa" "room --path --js" "maintenance rem" "maintenance remove priv" "$removal --ap" "$removal --dry" "$removal --dry-run --ap"
            complete -C "$form $line"
        end
        for line in bo "pool set" "--pool \"missing pool\" pool set-sync on" "book \"my task\" --ses" "pool expand t" "book --session priv" "status --fast --json --sho"
            complete -C "$form $line"
        end
    end
    complete -C "git statu"
' | cut -f1 >fish-results
expected=(--path remove --apply --dry-run book set-sync on-book --session to)
printf '%s\n' status "${expected[@]}" "${expected[@]}" status | cmp - fish-results
[[ ! -e $REPO_POOL && ! -e invoked ]]
echo 'PASS Bash, Zsh and Fish completion'

# Test the optional directory helper separately. Use the actual binary
# with an independent, local-only pool even when another version is installed.
export PATH="$root/bin:$PATH" GIT_CONFIG_NOSYSTEM=1 GIT_ALLOW_PROTOCOL=file
export GIT_EXEC_PATH=$root/bin
unset REPO_POOL CODEX_THREAD_ID
git init -q -b main seed
git -C seed -c user.email=example@example.invalid -c user.name=Tester commit -qm initial --allow-empty
git clone -q --bare --no-local seed "$tmp/example.git"
pool="$tmp/test pool"
git cinch --pool "$pool" pool create "$tmp/example.git" 1 --sync none --json >/dev/null
git cinch --pool "$pool" book test --session alice --json >/dev/null
source "$adapters/cinch-cd.bash"
(
    git() { printf '%s\n' "$reply"; }
    for reply in bin "$tmp"$'\n'"$tmp/bin"; do
        if cinch-cd; then fail 'Accepted a relative or multiline reply'; fi
        [[ $PWD == "$tmp" ]]
    done
)
if cinch-cd --pool "$pool" --session bob >/dev/null 2>&1; then fail 'Entered another room'; fi
[[ $PWD == "$tmp" ]]
cinch-cd --pool "$pool" --session alice
[[ $PWD == "$pool/repo-0" ]]
cd "$tmp"
git cinch --pool "$pool" leave --session alice --json >/dev/null
echo 'PASS cinch-cd'
