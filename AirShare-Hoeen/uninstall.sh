#!/bin/bash
# Removes Air Share Hoeen: the extension, the package and the AirDrop radio. Keeps the AirDrop identity in ~/.omdrop
# (a certificate Apple devices may remember this computer by) and the received files.
set -euo pipefail

UUID=airshare-hoeen@rettungsreifen
DEST=~/.local/share/gnome-shell/extensions/$UUID

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user; it uses sudo itself." >&2
    exit 1
fi

gnome-extensions disable "$UUID" 2>/dev/null || true
[ -L "$DEST" ] && rm "$DEST"
# stopping the service gives Wi-Fi back when AirDrop is visible
systemctl --user stop hoeen-airshared.service hoeen-airshare-receiver.service 2>/dev/null || true
sudo pacman -R airshare-hoeen omdrop-owl
rm -rf "${XDG_CACHE_HOME:-$HOME/.cache}/airshare-hoeen/build" "${XDG_CACHE_HOME:-$HOME/.cache}/airshare-hoeen/pkg"
echo "Removed. ~/.omdrop (the AirDrop identity) and ~/.config/hoeen-airshare are kept; delete them by hand if you like."
