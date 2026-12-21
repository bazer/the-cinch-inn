# Source this file in Bash to enter your own verified room.
cinch-cd() {
    local dir
    dir=$(git cinch room --path "$@") || return
    [[ $dir == /* && $dir != *$'\n'* ]] || return 1
    builtin cd -- "$dir"
}
