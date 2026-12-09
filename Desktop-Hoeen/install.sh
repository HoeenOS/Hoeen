#!/bin/bash
# Builds the Hoeen desktop's packages from this checkout and installs hoeen-shell, hoeen-look and hoeen-defaults on
# this computer (hoeen-desktop, which pulls in all of Hoeen and the apps, is for new systems: the VM, the ISO). Run it
# as your normal user; it asks for your password to install.
#
# Your own settings stay as they are (the defaults are below them), and so do the extensions you linked into
# ~/.local/share/gnome-shell/extensions (yours are taken before the installed ones: work on the checkout as before).
# The login screen installed by Login-Screen-Hoeen/install.sh is taken over by the package (its font for GDM stays).
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/hoeen-desktop
LOGIN=/usr/share/gnome-shell/extensions/login-screen-hoeen@rettungsreifen
MARK='# added by Login Screen Hoeen'

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user; makepkg uses sudo itself." >&2
    exit 1
fi

mkdir -p "$CACHE"
cd "$HERE"
rm -f "$CACHE"/pkg/hoeen-{shell,look,defaults,desktop}-*.pkg.tar.*
SRCDEST="$CACHE/sources" BUILDDIR="$CACHE/build" PKGDEST="$CACHE/pkg" \
    makepkg --force --cleanbuild --syncdeps --noconfirm

# the login screen's files from its install.sh, which no package owns: the package brings its own
if [ -e "$LOGIN" ] && ! pacman -Qo "$LOGIN" > /dev/null 2>&1; then
    echo "==> Login Screen Hoeen: from now on from the package hoeen-shell"
    sudo rm -rf "$LOGIN"
    sudo rm -f /etc/dconf/db/gdm.d/90-hoeen-login-screen
    if [ -e /etc/dconf/profile/gdm ] && grep -qx "$MARK" /etc/dconf/profile/gdm; then
        sudo rm -f /etc/dconf/profile/gdm
    fi
fi

sudo pacman -U --needed --noconfirm "$CACHE"/pkg/hoeen-{shell,look,defaults}-[0-9]*.pkg.tar.*

echo
echo "Installed. New users of this computer get the Hoeen desktop as it is set up here; yours stays as it is."
