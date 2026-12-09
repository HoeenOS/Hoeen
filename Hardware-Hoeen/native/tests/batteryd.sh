#!/bin/bash
# hoeen-batteryd (C) on private buses with fake UPower and BlueZ: its estimate the same as the Python service's
# (--estimate), and as a service: the earbuds' helper started (D-Bus activation) because a Bluetooth audio device is
# connected, its buds merged into the headset UPower lists, a pair UPower doesn't list as an entry of its own
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
pids=()
cleanup() { for p in "${pids[@]}"; do kill "$p" 2>/dev/null || true; done; rm -rf "${T:?}"; }
trap cleanup EXIT
fail=0
check() { if eval "$2"; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
system_bus() {  # [nobluez]: a private "system" bus with the fakes; prints its address
    local started; started=$(dbus-daemon --session --fork --print-address=1 --print-pid=1)
    pids+=("$(echo "$started" | sed -n 2p)")
    DBUS_SYSTEM_BUS_ADDRESS=$(echo "$started" | sed -n 1p) python3 "$HERE/tests/fake-system.py" "$@" > /dev/null 2>&1 &
    pids+=($!)
    sleep 1
    echo "$started" | sed -n 1p
}

# the estimate, C against Python, without BlueZ
addr=$(system_bus nobluez)
c=$(DBUS_SYSTEM_BUS_ADDRESS=$addr XDG_STATE_HOME=$T/c "$HERE/hoeen-batteryd" --estimate)
py=$(DBUS_SYSTEM_BUS_ADDRESS=$addr XDG_STATE_HOME=$T/py python3 "$HERE/../daemons/hoeen-batteryd" --estimate 2>/dev/null)
norm() { python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin), sort_keys=True))'; }
check "--estimate is the same as the Python service's" "[ \"\$(echo \"\$c\" | norm)\" = \"\$(echo \"\$py\" | norm)\" ]"
echo "$c" | python3 -c 'import json,sys; [print("   ", d["model"], d["percentage"], d["seconds"], d["estimating"]) for d in json.load(sys.stdin)]'
mouse=$(echo "$c" | python3 -c 'import json,sys; print([d["seconds"] for d in json.load(sys.stdin) if d["model"] == "MX Master"][0])')
check "the mouse: about 5 h 47 min left (52 % at 1.5 % in 10 minutes)" "[ \$mouse -ge 20790 ] && [ \$mouse -le 20830 ]"
check "the line power and the display device are left out" "! echo \"\$c\" | grep -q 'line_power\\|DisplayDevice'"

# as a service, with BlueZ: the earbuds' helper started by D-Bus activation
addr=$(system_bus)
mkdir -p "$T/services"
printf '[D-BUS Service]\nName=io.github.rettungsreifen.Earbuds\nExec=/usr/bin/env EARBUDS_LOG=%s python3 %s\n' \
    "$T/earbuds.log" "$HERE/tests/fake-earbuds.py" > "$T/services/io.github.rettungsreifen.Earbuds.service"
cat > "$T/session.conf" <<CONF
<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN"
 "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig><type>session</type><listen>unix:tmpdir=$T</listen><servicedir>$T/services</servicedir>
<policy context="default"><allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/></policy>
</busconfig>
CONF
call() { gdbus call --session --dest io.github.rettungsreifen.Batteries --object-path /io/github/rettungsreifen/Batteries --method "io.github.rettungsreifen.Batteries1.$1"; }
export -f call
env -u DISPLAY -u WAYLAND_DISPLAY DBUS_SYSTEM_BUS_ADDRESS=$addr XDG_STATE_HOME=$T/svc dbus-run-session --config-file="$T/session.conf" -- bash -c "
    '$HERE/hoeen-batteryd' & sleep 3
    call GetEstimates > '$T/estimates'; call GetParts > '$T/parts'; call GetDevices > '$T/devices'; call GetEarbuds > '$T/earbuds'
    kill %1; wait" > /dev/null 2>&1 || true
cat "$T/estimates" "$T/parts"
check "the earbuds' helper was started (a Bluetooth audio device is connected)" "grep -q started $T/earbuds.log 2>/dev/null"
check "estimates: the mouse's seconds, the headset still estimating" "grep -Eq \"mouse_dev_1': (int64 )?208[0-2][0-9]\" $T/estimates && grep -q \"headset_dev_AA': -1\" $T/estimates"
check "the headset's buds as its parts" "grep -q \"headset_dev_AA': (70, false, 60, false, -1, false)\" $T/parts"
check "a pair UPower doesn't list is an entry of its own, at its lower bud" "grep -q 'Other Buds' $T/devices && grep -q 'dev_11' $T/devices"
check "GetEarbuds passes the helper's list on" "[ \$(grep -o '\"address\"' $T/earbuds | wc -l) = 2 ]"
check "the history is kept" "[ -s $T/svc/hoeen-batteries/history.json ]"

# without a Bluetooth audio device the helper isn't started; the real helper ends by itself without one
rm -f "$T/earbuds.log"
addr=$(system_bus nobluez)
env -u DISPLAY -u WAYLAND_DISPLAY DBUS_SYSTEM_BUS_ADDRESS=$addr XDG_STATE_HOME=$T/svc2 dbus-run-session --config-file="$T/session.conf" -- bash -c "
    '$HERE/hoeen-batteryd' & sleep 3; kill %1; wait" > /dev/null 2>&1 || true
check "no Bluetooth audio device: the earbuds' helper isn't started" "[ ! -e $T/earbuds.log ]"
start=$(date +%s)
env -u DISPLAY -u WAYLAND_DISPLAY DBUS_SYSTEM_BUS_ADDRESS=$addr HOEEN_EARBUDS_IDLE=2 timeout 20 dbus-run-session -- \
    python3 "$HERE/../daemons/hoeen-earbuds" > /dev/null 2>&1 && ended=yes || ended=no
check "hoeen-earbuds ends by itself without an audio device (after $(( $(date +%s) - start )) s)" "[ \$ended = yes ]"
exit $fail
