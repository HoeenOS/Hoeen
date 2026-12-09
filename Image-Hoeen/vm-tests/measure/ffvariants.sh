#!/bin/bash
# test only (sudo, in the VM, the user logged in): Firefox measured (ffmeasure.py) with three variants of Hoeen's
# Firefox policy: with uBlock Origin, with uBlock Origin Lite, with no ad blocker (the lean settings alone). The policy
# file is put back as it was at the end. curl -s http://10.0.2.2:8765/ffvariants.sh | sudo bash -s [VARIANT …]
# (ubo, ubolite, ubolitebasic, none; ubo, ubolite and none when none is named)
set -u
P=/etc/firefox/policies/policies.json
user=$(id -un 1000)
home=$(getent passwd "$user" | cut -d: -f6)
cp -a "$P" /tmp/policies.orig.json
# a file of root's own: Fedora's protected_regular keeps root from writing a user's file in /tmp
ffm=$(mktemp /tmp/ffm-XXXXXX.py)
chmod 644 "$ffm"
curl -sf -o "$ffm" http://10.0.2.2:8765/ffmeasure.py || { echo "ffvariants: no ffmeasure.py"; exit 1; }
asuser() {
    runuser -u "$user" -- env HOME="$home" XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0 \
        DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus FFM_WARMUP=180 FFM_LATE=60 "$@"
}
# blockers: uBO = uBlock Origin, Lite = uBlock Origin Lite; each "on", or "blocked" (uninstalled from the profile)
policy() {
    python3 - "$P" "$1" "$2" "${3:-}" <<'EOF'
import json, sys
path, ubo, lite, mode = sys.argv[1:]
data = json.load(open('/tmp/policies.orig.json'))
ext = data['policies']['ExtensionSettings']
if ubo == 'blocked':
    ext['uBlock0@raymondhill.net'] = {'installation_mode': 'blocked'}
ext['uBOLiteRedux@raymondhill.net'] = {
    'installation_mode': 'normal_installed',
    'install_url': 'https://addons.mozilla.org/firefox/downloads/latest/ublock-origin-lite/latest.xpi',
} if lite == 'on' else {'installation_mode': 'blocked'}
if mode:
    # uBlock Origin Lite's own setting, handed over by Firefox: its filtering mode (none/basic/optimal/complete)
    data['policies']['3rdparty'] = {'Extensions': {'uBOLiteRedux@raymondhill.net': {
        'defaultFiltering': mode, 'disableFirstRunPage': True}}}
json.dump(data, open(path, 'w'), indent=4)
EOF
}
[ $# -gt 0 ] || set -- ubo ubolite none
for variant in "$@"; do
    case "$variant" in
        ubo) policy on blocked ;;
        ubolite) policy blocked on ;;
        ubolitebasic) policy blocked on basic ;;
        none) policy blocked blocked ;;
    esac
    asuser python3 "$ffm" "lean-$variant"
done
cp -a /tmp/policies.orig.json "$P"
echo "ffvariants: done, policy restored"
