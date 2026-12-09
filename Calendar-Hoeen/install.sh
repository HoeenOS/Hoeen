#!/bin/bash
# Installs or updates Calendar Hoeen (the hoeen-calendar package), makes it the app for calendar files (.ics, and
# what the top bar's calendar opens) and hides GNOME Calendar's launcher, so there is one Calendar in the apps (GNOME
# Calendar stays installed: remove ~/.local/share/applications/org.gnome.Calendar.desktop to show it again). Run as
# your normal user from this folder; it asks for your password to install. Log out and back in afterwards once, so
# Widgets Hoeen's Calendar widget finds it.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/hoeen-calendar
APPS=${XDG_DATA_HOME:-$HOME/.local/share}/applications
APP_ID=io.github.rettungsreifen.Calendar

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user; it uses sudo itself." >&2
    exit 1
fi

(cd "$HERE" && BUILDDIR="$CACHE/build" PKGDEST="$CACHE/pkg" \
    makepkg --force --cleanbuild --syncdeps --install --noconfirm)

# a running events service keeps its old code until it starts again
pkill -u "$(id -u)" -f '^/usr/bin/python3 /usr/lib/hoeen-calendar/hoeen-calendar-events$' 2>/dev/null || true

xdg-mime default "$APP_ID.desktop" text/calendar

if [ -f /usr/share/applications/org.gnome.Calendar.desktop ]; then
    mkdir -p "$APPS"
    if [ ! -e "$APPS/org.gnome.Calendar.desktop" ]; then
        # NoDisplay in its main group (after it come the groups of its actions)
        sed '/^\[Desktop Entry\]$/a NoDisplay=true' /usr/share/applications/org.gnome.Calendar.desktop \
            > "$APPS/org.gnome.Calendar.desktop"
        echo "GNOME Calendar's launcher is hidden (it stays installed)."
    fi
fi

echo "Done. Calendar is in the apps. Log out and back in once, so the Calendar widget shows your events."
