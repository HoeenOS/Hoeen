#!/bin/bash
# hoeen-fand (C) on a fake /sys/class/hwmon (HOEEN_SYSFS) with its state in a temporary folder, the graphics card left
# alone (HOEEN_NO_NVML), on a private session bus without polkit: what it sees (the same as the Python service's), the
# old settings' names taken over, a curve and a fixed speed driven, the emergency, the slow ramp down, an unreadable
# sensor at 100 %, every fan handed back (to auto, at the end, after a crash) and wrong settings refused
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
trap '[ -n "${KEEP:-}" ] || rm -rf "${T:?}"' EXIT; [ -n "${KEEP:-}" ] && echo "kept: $T"
fail=0
check() { if eval "$2"; then echo "ok   $1"; else echo "FAIL $1"; fail=1; fi; }
H=$T/hwmon
chip() { mkdir -p "$H/$1"; echo "$2" > "$H/$1/name"; }
put() { echo "$3" > "$H/$1/$2"; }                 # chip, file, value
temp() { put "$1" "temp$2_input" "$3"; [ -n "${4:-}" ] && put "$1" "temp$2_label" "$4"; true; }
pwm() { put "$1" "pwm$2" "$3"; put "$1" "pwm$2_enable" "$4"; chmod 644 "$H/$1/pwm$2" "$H/$1/pwm$2_enable"; }
chip hwmon0 nct6798
temp hwmon0 1 35000 SYSTIN; temp hwmon0 2 40000 CPUTIN; temp hwmon0 3 0 AUXTIN0; temp hwmon0 7 50000 "PECI Agent 0"
temp hwmon0 4 41000 "SYS_FAN_TEMP"
pwm hwmon0 1 128 5; put hwmon0 pwm1_min 51; put hwmon0 fan1_input 800
pwm hwmon0 2 64 2
put hwmon0 pwm3 100; put hwmon0 pwm3_enable 2; chmod 444 "$H/hwmon0/pwm3" "$H/hwmon0/pwm3_enable"
chip hwmon1 coretemp; temp hwmon1 1 45000 "Package id 0"; temp hwmon1 2 44000 "Core 0"
chip hwmon2 jc42; temp hwmon2 1 30500
chip hwmon3 jc42; temp hwmon3 1 31000
chip hwmon4 nvme; temp hwmon4 1 38000 Composite; temp hwmon4 2 39000 "Sensor 1"
chip hwmon5 it8689_90040607; temp hwmon5 1 33000; temp hwmon5 7 34000; pwm hwmon5 1 90 2; pwm hwmon5 5 90 2
mkdir -p "$T/state" "$T/run"
# saved under the driver's name, as the earlier it87 driver had it
echo '{"it8689_90040607/pwm1": {"mode": "fixed", "percent": 60}}' > "$T/state/config.json"
export HOEEN_SYSFS=$H STATE_DIRECTORY=$T/state RUNTIME_DIRECTORY=$T/run
board=$(cat /sys/class/dmi/id/board_name 2>/dev/null || true)

# what it sees: the same as the Python service (whose graphics card, if any, is left out of the comparison)
c=$(HOEEN_NO_NVML=1 "$HERE/hoeen-fand" --dump)
py=$(python3 "$HERE/../daemons/hoeen-fand" --dump 2>/dev/null)
shape() { python3 -c 'import json,sys; d=json.load(sys.stdin); print(json.dumps({"s": [s for s in d["sensors"] if s["id"] != "gpu"], "f": [f for f in d["fans"] if f["id"] != "gpu"]}, sort_keys=True))'; }
check "--dump is the same as the Python service's" "[ \"\$(echo \"\$c\" | shape)\" = \"\$(echo \"\$py\" | shape)\" ]"
ids=$(echo "$c" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(" ".join(s["id"]+"="+s["label"].replace(" ","_") for s in d["sensors"]))')
echo "    $ids"
check "Super I/O inputs: named, unconnected and derived ones left out" "echo '$ids' | grep -q 'nct6798/temp1=Motherboard' && echo '$ids' | grep -q 'nct6798/temp2=CPU_Socket' && ! echo '$ids' | grep -q 'temp3\\|temp7=' && echo '$ids' | grep -q 'nct6798/temp4=Sys_Fan_Temp'"
check "the processor is cpu, two memory sticks, the SSD" "echo '$ids' | grep -q 'cpu=Processor' && echo '$ids' | grep -q 'jc42-1/temp1=Memory_1' && echo '$ids' | grep -q 'jc42-2/temp1=Memory_2' && echo '$ids' | grep -q 'nvme/temp1=SSD' && ! echo '$ids' | grep -q 'hwmon1\\|Core'"
fans=$(echo "$c" | python3 -c 'import json,sys; print(" ".join(f["id"]+"="+f["default_name"].replace(" ","_")+":"+str(f["min_percent"]) for f in json.load(sys.stdin)["fans"]))')
echo "    $fans"
check "fans that can be set (not a read-only one), with their minimum" "echo '$fans' | grep -q 'nct6798/pwm1=CPU_Fan:20' && echo '$fans' | grep -q 'nct6798/pwm2=System_Fan_1:0' && ! echo '$fans' | grep -q pwm3"
if [ "$board" = "B760M DS3H DDR4" ]; then
    check "this board's wiring: named inputs, an unwired header hidden" "echo '$fans' | grep -q 'it8689/pwm1=CPU_Fan' && ! echo '$fans' | grep -q 'it8689/pwm5' && echo '$ids' | grep -q 'it8689/temp1=System_1' && ! echo '$ids' | grep -q 'it8689/temp7'"
fi
check "a setting saved under the driver's name is taken over" "echo \"\$c\" | python3 -c 'import json,sys; f=[f for f in json.load(sys.stdin)[\"fans\"] if f[\"id\"]==\"it8689/pwm1\"]; sys.exit(0 if f and f[0][\"settings\"][\"mode\"]==\"fixed\" and f[0][\"settings\"][\"percent\"]==60 else 1)'"

# driving: on a private bus, no polkit
call() { gdbus call --session --dest io.github.rettungsreifen.Fans --object-path /io/github/rettungsreifen/Fans --method "io.github.rettungsreifen.Fans1.$1" "${@:2}"; }
export -f call
v() { cat "$H/$1"; }
env -u DISPLAY -u WAYLAND_DISPLAY HOEEN_NO_NVML=1 HOEEN_FAND_IDLE=3 dbus-run-session -- bash -c "
    '$HERE/hoeen-fand' --session --no-polkit & sleep 1
    call SetFan nct6798/pwm1 '{\"mode\": \"curve\", \"sensor\": \"cpu\", \"points\": [[30, 30], [50, 40], [65, 60], [80, 100]]}' > /dev/null
    vals() { for f; do echo \$(cat \$f); done; }
    sleep 1.5; vals $H/hwmon0/pwm1 $H/hwmon0/pwm1_enable $H/hwmon5/pwm1 > $T/curve; cp $T/run/takeover.json $T/takeover1
    echo 92000 > $H/hwmon1/temp1_input; sleep 1.5; vals $H/hwmon0/pwm1 $H/hwmon5/pwm1 > $T/emergency
    echo 45000 > $H/hwmon1/temp1_input; sleep 3.2; cat $H/hwmon0/pwm1 > $T/ramp
    call SetFan nct6798/pwm2 '{\"mode\": \"curve\", \"sensor\": \"nct6798/temp1\"}' > /dev/null; sleep 0.3
    rm $H/hwmon0/temp1_input; sleep 1.5; cat $H/hwmon0/pwm2 > $T/unreadable; echo 35000 > $H/hwmon0/temp1_input
    call SetFan nct6798/pwm1 '{\"mode\": \"auto\"}' > /dev/null; sleep 0.3; cat $H/hwmon0/pwm1_enable > $T/released; cp $T/run/takeover.json $T/takeover2
    call SetFan nct6798/pwm1 '{\"mode\": \"warp\"}' > $T/bad1 2>&1 || true
    call SetFan nct6798/pwm1 '{\"points\": [[30, 30]]}' > $T/bad2 2>&1 || true
    call SetFan nct6798/pwm1 '{\"sensor\": \"nope\"}' > $T/bad3 2>&1 || true
    call SetFan nowhere/pwm9 '{\"mode\": \"auto\"}' > $T/bad4 2>&1 || true
    call GetHistory > $T/history
    kill -TERM %1; wait %1; vals $H/hwmon0/pwm2_enable $H/hwmon5/pwm1_enable > $T/stopped
" > /dev/null 2>&1 || true
read -r p1 e1 i1 < <(tr '\n' ' ' < "$T/curve"; echo) || true
check "a curve: 45 °C between 30 % at 30 and 40 % at 50 → 38 % (37.5 rounded as Python does) → pwm 97, manual mode" "[ '$p1' = 97 ] && [ '$e1' = 1 ]"
check "a fixed speed: 60 % → pwm 153" "[ '$i1' = 153 ]"
check "what the BIOS had is kept to hand back" "grep -q '\"nct6798/pwm1\" : 5' $T/takeover1"
check "emergency (CPU 92 °C): every driven fan at 100 % (pwm 255)" "[ \"\$(tr '\\n' ' ' < $T/emergency)\" = '255 255 ' ]"
check "back to 45 °C: slowing down 2 % a second, not at once (pwm $(cat $T/ramp))" "[ \$(cat $T/ramp) -ge 235 ] && [ \$(cat $T/ramp) -lt 255 ]"
check "an unreadable sensor means 100 %" "[ \$(cat $T/unreadable) = 255 ]"
check "set to auto: handed back to the BIOS mode it had (5), no longer kept" "[ \$(cat $T/released) = 5 ] && ! grep -q 'nct6798/pwm1' $T/takeover2"
check "wrong settings are refused" "grep -q 'unknown mode' $T/bad1 && grep -q '2 to 8 points' $T/bad2 && grep -q 'unknown sensor' $T/bad3 && grep -q 'unknown fan' $T/bad4"
check "the history has the sensors and fans" "grep -q 'cpu' $T/history && grep -q 'nct6798/pwm1' $T/history"
check "stopped: every fan handed back (pwm2 to its 2, the fixed one to auto)" "[ \"\$(tr '\\n' ' ' < $T/stopped)\" = '2 2 ' ]"

# after a crash: --restore hands back what takeover.json still lists
echo '{"nct6798/pwm2": 5}' > "$T/run/takeover.json"; echo 1 > "$H/hwmon0/pwm2_enable"
HOEEN_NO_NVML=1 "$HERE/hoeen-fand" --restore
check "--restore after a crash hands the fan back" "[ \$(cat $H/hwmon0/pwm2_enable) = 5 ] && [ \"\$(tr -d ' \\n' < $T/run/takeover.json)\" = '{}' ]"

# nothing to drive: it ends by itself
echo '{}' > "$T/state/config.json"
start=$(date +%s)
env -u DISPLAY -u WAYLAND_DISPLAY HOEEN_NO_NVML=1 HOEEN_FAND_IDLE=2 timeout 20 dbus-run-session -- "$HERE/hoeen-fand" --session --no-polkit > /dev/null 2>&1 && ended=yes || ended=no
check "with no fan to drive it ends by itself (after $(( $(date +%s) - start )) s)" "[ \$ended = yes ]"
exit $fail
