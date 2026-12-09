#!/bin/bash
# Builds this checkout as the package hoeen-rgb (OpenRGB's server without its app, behind GNOME Settings' RGB Lighting
# page), installs it in place of the earlier openrgb-hoeen (OpenRGB with its app) and starts it. Hardware Hoeen's
# services follow when they still need OpenRGB itself. Run it as your normal user; makepkg asks for your password to
# install the package (and qt6-tools, needed to build it). Run it again after changing the code.
#
#     ./install.sh               builds and installs
#     ./install.sh --use-built   installs a package of this version built before (to finish an interrupted install)
set -euo pipefail

# installed under exactly this name ("pacman -Q" also counts names a package provides)
installed() { pacman -Qq 2>/dev/null | grep -xF "$1" >/dev/null; }

HERE=$(cd "$(dirname "$0")" && pwd)
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/hoeen-rgb
USER_UNITS=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user; makepkg uses sudo itself." >&2
    exit 1
fi

# makepkg builds in the cache, so nothing it makes or cleans up lands in the checkout; built first, so a failed build
# leaves the installed one alone
mkdir -p "$CACHE"
cd "$HERE/arch"
version=$(. ./PKGBUILD && echo "$pkgver-$pkgrel")
if [ "${1:-}" != --use-built ] || ! ls "$CACHE"/pkg/hoeen-rgb-"$version"-*.pkg.tar.* >/dev/null 2>&1; then
    rm -f "$CACHE"/pkg/hoeen-rgb-*.pkg.tar.*
    BUILDDIR="$CACHE/build" PKGDEST="$CACHE/pkg" makepkg --force --cleanbuild --syncdeps --noconfirm
fi

# the earlier OpenRGB server (the app's program, started by Hardware Hoeen's openrgb-server.service) stops for good
systemctl --user disable --now openrgb-server.service 2>/dev/null || true
rm -f "$USER_UNITS"/graphical-session.target.wants/openrgb-server.service

# the earlier packages of this fork (OpenRGB with its app) and their debug symbols go; Arch's openrgb, the app, may
# stay beside it
for old in openrgb-hoeen openrgb-hoeen-debug openrgb-mactahoe openrgb-mactahoe-debug; do
    if installed "$old"; then
        sudo pacman -Rdd --noconfirm "$old"
    fi
done
rm -rf "${XDG_CACHE_HOME:-$HOME/.cache}/openrgb-mactahoe" "${XDG_CACHE_HOME:-$HOME/.cache}/openrgb-hoeen"
# (the devices keep the access the same udev rules gave them under OpenRGB's name)
sudo pacman -U --noconfirm "$CACHE"/pkg/hoeen-rgb-"$version"-*.pkg.tar.*

systemctl --user daemon-reload
systemctl --user enable hoeen-rgb-server.service
systemctl --user restart hoeen-rgb-server.service
# the RGB service applies the saved lighting again once the server is back
systemctl --user try-restart hoeen-rgbd.service

# Hardware Hoeen's services from before needed OpenRGB itself: they come anew (and wait for this server); not when
# Hardware Hoeen's own install.sh or update.sh called this one and goes on itself
if [ -z "${HOEEN_HARDWARE_FOLLOWS:-}" ] && installed hardware-hoeen &&
    pacman -Qi hardware-hoeen | grep -q '^Depends On.*\bopenrgb\b'; then
    echo
    echo "==> Hardware Hoeen's services, which now use this server"
    "$HERE/../Hardware-Hoeen/update.sh"
fi

echo
echo "Installed. RGB lighting is in GNOME Settings under RGB Lighting (Razer and Logitech devices over Bluetooth too)."
