#!/bin/bash
# Builds Backup Hoeen as the package hoeen-backup and installs it. Run as your normal user; makepkg asks for
# your password to install.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/hoeen-backup

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user; makepkg uses sudo itself." >&2
    exit 1
fi
mkdir -p "$CACHE"
(cd "$HERE" && BUILDDIR="$CACHE/build" PKGDEST="$CACHE/pkg" \
    makepkg --force --cleanbuild --syncdeps --install --noconfirm)
echo "Installed: Backup (every hour once a backup disk is chosen)."
systemctl --user enable --now hoeen-backup.timer 2> /dev/null || true
