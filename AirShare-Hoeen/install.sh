#!/bin/bash
# Installs or updates Air Share Hoeen: the AirDrop radio (omdrop-owl), the package with the Air Share service and
# omdrop's AirDrop receiver, and the extension with the Air Share switch in the quick settings. GNOME Shell finds a new
# extension only when it starts, so the switch shows up after logging out and back in. Run as your normal user from
# this folder.
set -euo pipefail

# installed under exactly this name ("pacman -Q" also counts names a package provides, as the new ones do the old)
installed() { pacman -Qq 2>/dev/null | grep -xF "$1" >/dev/null; }

HERE=$(cd "$(dirname "$0")" && pwd)
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/airshare-hoeen
UUID=airshare-hoeen@hoeenos
EXTENSIONS=~/.local/share/gnome-shell/extensions
DEST=$EXTENSIONS/$UUID

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user; it uses sudo itself." >&2
    exit 1
fi

echo "==> 1/3 AirDrop radio (omdrop-owl)"
"$HERE/build-radio.sh" --if-changed

echo "==> 2/3 Air Share service and AirDrop receiver"
if installed mactahoe-airdrop; then
    # the earlier AirDrop package: stopping its service gives Wi-Fi back first
    systemctl --user stop mactahoe-airdropd.service mactahoe-airdrop-receiver.service 2>/dev/null || true
    sudo pacman -R --noconfirm mactahoe-airdrop
fi
(cd "$HERE" && SRCDEST="$CACHE/src" BUILDDIR="$CACHE/build" PKGDEST="$CACHE/pkg" \
    makepkg --force --cleanbuild --syncdeps --install --noconfirm)
systemctl --user daemon-reload
# a running service keeps its old code until it restarts; stopping gives Wi-Fi back first
systemctl --user try-restart hoeen-airshared.service

echo "==> 3/3 Air Share switch in the quick settings"
mkdir -p "$EXTENSIONS"
enabled=$(gsettings get org.gnome.shell enabled-extensions)
# a link to this folder under another name (an earlier UUID of the extension) goes; in the list of enabled extensions
# the new name takes its place
for link in "$EXTENSIONS"/*; do
    [ -L "$link" ] && [ "$link" != "$DEST" ] && [ "$(readlink -f "$link")" = "$(readlink -f "$HERE/extension")" ] || continue
    old=$(basename "$link")
    rm "$link"
    if [[ $enabled == *"'$UUID'"* ]]; then
        enabled=${enabled//", '$old'"/}
        enabled=${enabled//"'$old', "/}
        enabled=${enabled//"'$old'"/}
    else
        enabled=${enabled//"'$old'"/"'$UUID'"}
    fi
done
if [ -L "$DEST" ]; then
    ln -sfn "$HERE/extension" "$DEST"
elif [ -e "$DEST" ]; then
    echo "$DEST exists and is not a link; remove it first." >&2
    exit 1
else
    ln -s "$HERE/extension" "$DEST"
fi
if [[ $enabled != *"'$UUID'"* ]]; then
    if [[ $enabled == "@as []" || $enabled == "[]" ]]; then
        enabled="['$UUID']"
    else
        enabled="${enabled%]}, '$UUID']"
    fi
fi
gsettings set org.gnome.shell enabled-extensions "$enabled"

echo "Done. Log out and back in once: then Air Share is in the quick settings, next to Bluetooth."
