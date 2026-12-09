#!/bin/bash
# Installs or updates Clock Hoeen (the hoeen-clock package). Run as your normal user from this folder; it asks for
# your password to install. Log out and back in afterwards once: GNOME Shell (Widgets Hoeen, which rings the alarms
# and the timer and shows the Clock's widgets) finds the Clock's settings only when it starts.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/hoeen-clock

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user; it uses sudo itself." >&2
    exit 1
fi

(cd "$HERE" && BUILDDIR="$CACHE/build" PKGDEST="$CACHE/pkg" \
    makepkg --force --cleanbuild --syncdeps --install --noconfirm)

echo "Done. Clock is in the apps. Log out and back in once, so its alarms ring and its widgets find it."
