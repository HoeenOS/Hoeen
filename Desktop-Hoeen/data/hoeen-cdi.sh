# cdi: a folder chosen in the terminal, with the mouse or the keys, and gone to (Hoeen, package hoeen-defaults).
#   cdi          from the current folder        cdi FOLDER   from that one
# The picker (/usr/lib/hoeen-defaults/hoeen-cdi) shows the folder's folders, this terminal's folders (how often it
# was in each) and those gone to most in all terminals: each change of folder is noted at the next prompt, in this
# shell and in ~/.local/state/hoeen/cd-history (the picker keeps that file short).

# interactive bash only, and once
[ -n "${BASH_VERSION:-}" ] && [[ $- == *i* ]] || return 0
declare -F __hoeen_cd_note > /dev/null && return 0

declare -gA __hoeen_cd_seen=()
__hoeen_cd_last=

__hoeen_cd_note() {
    [ "$PWD" = "$__hoeen_cd_last" ] && return
    __hoeen_cd_last=$PWD
    __hoeen_cd_seen["$PWD"]=$(( ${__hoeen_cd_seen["$PWD"]:-0} + 1 ))
    local state=${XDG_STATE_HOME:-$HOME/.local/state}/hoeen
    [ -d "$state" ] || mkdir -p "$state" 2>/dev/null
    printf '%s\t%s\n' "${EPOCHSECONDS:-$(date +%s)}" "$PWD" >> "$state/cd-history" 2>/dev/null
}

if [[ "$(declare -p PROMPT_COMMAND 2>/dev/null)" == "declare -a"* ]]; then
    PROMPT_COMMAND+=(__hoeen_cd_note)
else
    PROMPT_COMMAND="__hoeen_cd_note${PROMPT_COMMAND:+;$PROMPT_COMMAND}"
fi

cdi() {
    local out folder dir
    out=$(mktemp "${XDG_RUNTIME_DIR:-/tmp}/cdi.XXXXXX") || return
    for folder in "${!__hoeen_cd_seen[@]}"; do
        printf '%s\t%s\n' "${__hoeen_cd_seen["$folder"]}" "$folder"
    done > "$out.session"
    /usr/lib/hoeen-defaults/hoeen-cdi "$out" "${1:-$PWD}" "$out.session"
    dir=$(<"$out")
    rm -f -- "$out" "$out.session"
    [ -n "$dir" ] && cd -- "$dir"
}
complete -d cdi
