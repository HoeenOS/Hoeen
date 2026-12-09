#!/bin/bash
# Builds Vitals, Vitals Hoeen's system monitor, as the package hoeen-vitals and installs it (in place of the Activity
# Monitor it was before). Vitals' "System Monitor" button and the Vitals widgets open it. Run as your normal user;
# makepkg asks for your password to install.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/hoeen-vitals

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user; makepkg uses sudo itself." >&2
    exit 1
fi
mkdir -p "$CACHE"
(cd "$HERE" && BUILDDIR="$CACHE/build" PKGDEST="$CACHE/pkg" \
    makepkg --force --cleanbuild --syncdeps --install --noconfirm)
echo "Installed: Vitals (Vitals' System Monitor button and the Vitals widgets open it)."
