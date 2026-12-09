#!/bin/bash
# Brings an existing install up to date: the services package, the running services and the pages
# in GNOME Settings. Also moves an install of MacTahoe Hardware (the earlier name) over. Run as your normal user from
# this folder.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/hardware-hoeen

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

echo "==> 1/3 Fan, RGB and battery services"
replace_old_package
# the package's install or upgrade step starts or restarts the fan service
(cd "$HERE" && BUILDDIR="$CACHE/build" PKGDEST="$CACHE/pkg" makepkg --force --syncdeps --install --noconfirm)
sudo systemctl enable --now hoeen-fand.service

echo "==> 2/3 RGB and battery services (the RGB service applies your saved lighting again)"
systemctl --user daemon-reload
# the OpenRGB server of before (openrgb-server.service, gone with this package) is now hoeen-rgb-server.service
rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/graphical-session.target.wants/openrgb-server.service"
systemctl --user enable hoeen-rgb-server.service hoeen-rgbd.service hoeen-batteryd.service
systemctl --user restart hoeen-rgb-server.service hoeen-rgbd.service hoeen-batteryd.service

echo "==> 3/3 GNOME Settings pages (a few minutes when they changed)"
"$HERE/build-settings.sh" --if-changed
