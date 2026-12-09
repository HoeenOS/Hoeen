#!/bin/bash
# Sets up the Fans, RGB Lighting and Vitals pages of GNOME Settings and the battery times on its Power page. Run as your
# normal user from this folder; it asks for your password where it needs root.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/hardware-hoeen
AUTOSTART=${XDG_CONFIG_HOME:-$HOME/.config}/autostart
RGB_STATE=${XDG_CONFIG_HOME:-$HOME/.config}/hoeen-rgb/state.json

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user; it uses sudo itself." >&2
    exit 1
fi
. "$HERE/lib-update.sh"

# the RGB server (OpenRGB without its app, ../OpenRGB-Hoeen) is needed by the package: built first when it is missing
if ! installed hoeen-rgb; then
    echo "==> The RGB server first (OpenRGB Hoeen; building it takes several minutes)"
    HOEEN_HARDWARE_FOLLOWS=1 "$HERE/../OpenRGB-Hoeen/install.sh" --use-built
fi

echo "==> 1/4 Fan, RGB and battery services (package hardware-hoeen)"
mkdir -p "$CACHE"
replace_old_package
# installing finds the fan chip's driver (hoeen-fand --detect) and starts the fan service
(cd "$HERE" && BUILDDIR="$CACHE/build" PKGDEST="$CACHE/pkg" makepkg --force --syncdeps --install --noconfirm)

echo "==> 2/4 Fan service"
# where the kernel's driver of the fan chip cannot set its fans, a better one (AUR, DKMS) is offered
"$HERE/setup-fan-driver.sh" --offer
sudo systemctl enable --now hoeen-fand.service

echo "==> 3/4 RGB service"
# an autostart that runs OpenRGB with a profile would start a second OpenRGB next to the server;
# its profile becomes the starting point of the RGB Lighting page instead
for entry in "$AUTOSTART"/*.desktop; do
    [ -e "$entry" ] || continue
    if grep -q '^Exec=.*openrgb' "$entry" && ! grep -q -- '--server' "$entry"; then
        profile=$(grep -o -- '--profile [^ '"'"'"]*' "$entry" | head -1 | cut -d' ' -f2)
        profile=${profile%.orp}
        if [ -n "$profile" ] && [ ! -e "$RGB_STATE" ]; then
            mkdir -p "$(dirname "$RGB_STATE")"
            printf '{"profile": "%s", "devices": {}}\n' "$profile" > "$RGB_STATE"
            echo "    starting with your OpenRGB profile \"$profile\""
        fi
        mv "$entry" "$entry.disabled"
        echo "    disabled $(basename "$entry") (renamed to .disabled)"
    fi
done
systemctl --user daemon-reload
systemctl --user enable --now hoeen-rgb-server.service hoeen-rgbd.service hoeen-batteryd.service

echo "==> 4/4 GNOME Settings with the new pages (takes a few minutes)"
"$HERE/build-settings.sh"
