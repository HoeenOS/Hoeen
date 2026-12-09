#!/bin/bash
# hoeen-guardd in a fake /sys and /proc (HOEEN_GUARD_ROOT), on a private session bus (no notification reaches the
# desktop), --dry-run: what it sees (--status, the same as the Python one's), that apps get marked for the OOM killer,
# and an emergency: the largest app asked to quit after two looks, killed five seconds later
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
trap 'rm -rf "${T:?}"' EXIT
uid=$(id -u)
apps=$T/sys/fs/cgroup/user.slice/user-$uid.slice/user@$uid.service/app.slice
mkdir -p "$T/proc/pressure"
app() {  # group, MB, pid, comm
    mkdir -p "$apps/$1" "$T/proc/$3"
    echo $(( $2 * 1048576 )) > "$apps/$1/memory.current"; echo 0 > "$apps/$1/memory.swap.current"
    echo "$3" > "$apps/$1/cgroup.procs"
    printf 'Name:\t%s\nVmRSS:\t%d kB\n' "$4" $(( $2 * 1024 )) > "$T/proc/$3/status"
    echo "$4" > "$T/proc/$3/comm"; echo 100 > "$T/proc/$3/oom_score_adj"
}
app 'app-gnome-io.github.rettungsreifen.Files-1234.scope' 300 101 python3
app 'app-gnome-unknown\x2dthing-99.scope' 1200 102 bigthing
app 'vte-spawn-abc.scope' 50 103 make
mkdir -p "$apps/session-stuff.service"
calm() { printf 'some avg10=0.00 avg60=0.00 avg300=0.00 total=0\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=0\n' > "$T/proc/pressure/memory"
         printf 'MemTotal: 8000000 kB\nMemAvailable: 4000000 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n' > "$T/proc/meminfo"; }
pressed() { printf 'some avg10=60.00 avg60=0.00 avg300=0.00 total=0\nfull avg10=45.00 avg60=0.00 avg300=0.00 total=0\n' > "$T/proc/pressure/memory"
            printf 'MemTotal: 8000000 kB\nMemAvailable: 400000 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n' > "$T/proc/meminfo"; }
calm
fail=0
check() { if eval "$2"; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }

out=$(HOEEN_GUARD_ROOT=$T "$HERE/hoeen-guardd" --status)
echo "$out"
check "status lists the apps, largest first" "[ \"\$(echo \"\$out\" | sed -n 2p | grep -o 'app-gnome-unknown')\" = app-gnome-unknown ]"
check "an unknown launcher's app goes by its largest program" "echo \"\$out\" | grep -q '  bigthing  '"
check "a terminal's program says so" "echo \"\$out\" | grep -q 'make (in the terminal)'"
check "not an emergency when calm" "echo \"\$out\" | grep -q 'emergency: no'"
if [ -x "$HERE/../daemons/hoeen-guardd" ]; then
    py=$(HOEEN_GUARD_ROOT=$T python3 "$HERE/../daemons/hoeen-guardd" --status 2>/dev/null || true)
    check "the same as the Python guard's --status" "[ \"\$out\" = \"\$py\" ]"
fi

# running: polling (a fake /proc has no trigger), dry run, on a private bus
pressed
log=$T/log
env -u DISPLAY -u WAYLAND_DISPLAY HOEEN_GUARD_ROOT=$T timeout 12 dbus-run-session -- "$HERE/hoeen-guardd" --dry-run > "$log" 2>&1 || true
cat "$log"
check "the apps are marked for the kernel's OOM killer" "[ \"\$(cat $T/proc/101/oom_score_adj)\" = 600 ] && [ \"\$(cat $T/proc/103/oom_score_adj)\" = 600 ]"
check "without a trigger it says it looks on a timer" "grep -q 'looking every 2 s' $log"
check "the largest app is asked to quit" "grep -q 'SIGTERM to app-gnome-unknown\\\\x2dthing-99.scope' $log"
check "and killed five seconds later" "grep -q 'SIGKILL to app-gnome-unknown\\\\x2dthing-99.scope' $log"
check "only that one" "[ \$(grep -c 'SIGTERM' $log) = 1 ]"
exit $fail
