#!/bin/bash
# test only (sudo, in the VM, the user logged in): Firefox measured (ffmeasure.py) with and without Hoeen's start
# script (hoeen.cfg, package hoeen-look) and its theme. Variants:
#   cfg      as Hoeen ships it
#   nocfg    the start script emptied for the run (a bind mount, gone at the end and at a reboot)
#   notheme  the start script, but a profile without MacTahoe's Firefox theme
#   sleep    the start script, tabs put to sleep after 1 minute (a snapshot 150 s after the pages' rest)
# curl -s http://10.0.2.2:8765/ffcfg.sh | sudo bash -s [VARIANT …]   (cfg nocfg notheme sleep when none is named)
set -u
CFG=/usr/lib64/firefox/hoeen.cfg
user=$(id -un 1000)
home=$(getent passwd "$user" | cut -d: -f6)
[ -e "$CFG" ] || { echo "ffcfg: no $CFG in this image"; exit 1; }
# a file of root's own: Fedora's protected_regular keeps root from writing a user's file in /tmp
ffm=$(mktemp /tmp/ffm-XXXXXX.py)
empty=$(mktemp /tmp/ffm-empty-XXXXXX.cfg)
chmod 644 "$ffm" "$empty"
echo "// nothing (ffcfg.sh nocfg)" > "$empty"
curl -sf -o "$ffm" http://10.0.2.2:8765/ffmeasure.py || { echo "ffcfg: no ffmeasure.py"; exit 1; }
asuser() {
    runuser -u "$user" -- env HOME="$home" XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0 \
        DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus FFM_WARMUP=120 "$@"
}
# the one setting the start script writes into the profile (not a default): out of it for a run without the script
forget_topstories() {
    find "$home/.mozilla/firefox" "$home/.config/mozilla/firefox" -name prefs.js 2>/dev/null | while read -r prefs; do
        runuser -u "$user" -- sed -i '/activity-stream.feeds.system.topstories/d' "$prefs"
    done
}
[ $# -gt 0 ] || set -- cfg nocfg notheme sleep
for variant in "$@"; do
    case "$variant" in
        cfg) asuser python3 "$ffm" "cfg-$variant" ;;
        nocfg)
            mount --bind "$empty" "$CFG"
            forget_topstories
            asuser python3 "$ffm" "cfg-$variant"
            umount "$CFG"
            ;;
        notheme) asuser FFM_NOTHEME=1 python3 "$ffm" "cfg-$variant" ;;
        sleep) asuser FFM_SLEEP=1 FFM_LATE=150 python3 "$ffm" "cfg-$variant" ;;
        *) echo "ffcfg: unknown variant $variant" ;;
    esac
done
rm -f "$ffm" "$empty"
echo "ffcfg: done"
