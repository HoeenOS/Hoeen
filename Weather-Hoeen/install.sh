#!/bin/bash
# Installs or updates Weather Hoeen (the hoeen-weather package). Run as your normal user from this folder; it asks for
# your password to install. Log out and back in afterwards once, so the Weather widget finds the app.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/hoeen-weather-build

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user; it uses sudo itself." >&2
    exit 1
fi

(cd "$HERE" && BUILDDIR="$CACHE/build" PKGDEST="$CACHE/pkg" \
    makepkg --force --cleanbuild --syncdeps --install --noconfirm)

echo "Done. Weather is in the apps; it starts with the Weather widget's place."
