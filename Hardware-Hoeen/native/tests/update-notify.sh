#!/bin/bash
# hoeen-update-notify on private buses (a session bus with a fake notification service that writes down what it is
# asked to show, a "system" bus with a fake update service): an update ready is told once, in German, with Restart Now;
# the NVIDIA key's notification; what was told is remembered across a restart
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
cleanup() { [ -n "${sysbus:-}" ] && kill "$sysbus" 2>/dev/null; rm -rf "${T:?}"; }
trap cleanup EXIT
fail=0
check() { if eval "$2"; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
echo '{"current": {"version": "45.1"}}' > "$T/status"
started=$(dbus-daemon --session --fork --print-address=1 --print-pid=1)
sysaddr=$(echo "$started" | sed -n 1p); sysbus=$(echo "$started" | sed -n 2p)
export DBUS_SYSTEM_BUS_ADDRESS=$sysaddr
run() {  # seconds
    env -u DISPLAY -u WAYLAND_DISPLAY XDG_STATE_HOME="$T/state" LANG=de_DE.UTF-8 LANGUAGE=de dbus-run-session -- bash -c "
        python3 '$HERE/tests/fake-notifications.py' '$T/shown' '$T/commands' & python3 '$HERE/tests/fake-updates.py' '$T/status' &
        sleep 1; timeout $1 '$HERE/hoeen-update-notify' || true; kill %1 %2" > /dev/null 2>&1
}
( sleep 2; echo '{"next": {"kind": "update", "version": "45.20261120", "image": "hoeen"}, "key": "pending"}' > "$T/status"
  sleep 1.5; touch "$T/status" ) &
run 6
cat "$T/shown"
check "an update ready is told, in German" "grep -q 'Update bereit' $T/shown && grep -q 'Hoeen OS 45.20261120 wird beim' $T/shown"
check "with Restart Now and Later" "grep -q '\"restart\", \"Jetzt neu starten\", \"later\", \"Später\"' $T/shown"
check "the NVIDIA key's notification" "grep -q 'Schlüssel bestätigen' $T/shown"
check "each once, though the status came again" "[ \$(wc -l < $T/shown) = 2 ]"
check "what was told is kept" "grep -q '45.20261120hoeen' $T/state/hoeen-updates/notified.json"
: > "$T/shown"
( sleep 2; echo '{"next": {"kind": "update", "version": "45.20261120", "image": "hoeen"}}' > "$T/status" ) &
run 5
check "after a restart the same update isn't told again" "[ ! -s $T/shown ]"
check "the key, confirmed, is forgotten" "! grep -q '\"key\"' $T/state/hoeen-updates/notified.json"
exit $fail
