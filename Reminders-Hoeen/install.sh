#!/bin/bash
# Installs or updates Reminders Hoeen (the hoeen-reminders package). Run as your normal user from this folder; it asks
# for your password to install. Log out and back in afterwards once: its service starts with the session (the
# notifications), and Widgets Hoeen's Reminders widget finds it.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/hoeen-reminders-build

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user; it uses sudo itself." >&2
    exit 1
fi

(cd "$HERE" && BUILDDIR="$CACHE/build" PKGDEST="$CACHE/pkg" \
    makepkg --force --cleanbuild --syncdeps --install --noconfirm)

# a running service keeps its old code until it starts again
pkill -u "$(id -u)" -f '^/usr/bin/python3 /usr/lib/hoeen-reminders/hoeen-reminders-service$' 2>/dev/null || true

echo "Done. Reminders is in the apps. Log out and back in once for its notifications and widget."
