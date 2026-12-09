#!/bin/bash
# hoeen-rgbd (C) against the Python one (daemons/hoeen-rgbd): each against a fake OpenRGB server with made-up devices
# (rgbd-compare.py), the same steps as GNOME Settings' RGB page takes, a device connecting, the server restarting,
# login with settings kept, the server starting late, --dump; and the C one leaving where nothing glows.
# On a private session bus with no D-Bus services to start, a fake systemctl first in PATH, its own config and runtime
# folders: your RGB server, your LEDs and your settings stay untouched.
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d)
trap '[ -n "${KEEP:-}" ] || rm -rf "${T:?}"' EXIT; [ -n "${KEEP:-}" ] && echo "kept: $T"
mkdir -p "$T/bin" "$T/run" "$T/share" "$T/share-home"
chmod 700 "$T/run"
printf '#!/bin/sh\nsleep 0.3\necho "$*" >> "%s/systemctl.log"\n' "$T" > "$T/bin/systemctl"
chmod +x "$T/bin/systemctl"
env -u DISPLAY -u WAYLAND_DISPLAY PATH="$T/bin:$PATH" XDG_RUNTIME_DIR="$T/run" XDG_DATA_DIRS="$T/share" \
    XDG_DATA_HOME="$T/share-home" HOEEN_TEST_SYSTEMCTL_LOG="$T/systemctl.log" \
    dbus-run-session -- python3 "$HERE/tests/rgbd-compare.py" "$HERE/../daemons/hoeen-rgbd" "$HERE/hoeen-rgbd" "$T"
