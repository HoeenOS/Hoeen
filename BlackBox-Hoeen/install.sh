#!/bin/bash
# Builds this checkout as the package hoeen-terminal and installs it. Run it as your normal user; makepkg asks for
# your password to install the package and what it needs (the build tools meson and vala, the terminal widget vte4).
# Run it again after changing the code.
set -euo pipefail

# installed under exactly this name ("pacman -Q" also counts names a package provides, as the new ones do the old)
installed() { pacman -Qq 2>/dev/null | grep -xF "$1" >/dev/null; }

HERE=$(cd "$(dirname "$0")" && pwd)
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/hoeen-terminal

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user; makepkg uses sudo itself." >&2
    exit 1
fi

# the earlier name: the new package takes its place, your color schemes and keys move along, and the chosen schemes
# keep their colors under their new names (changed while the old package still has the settings schema)
for key in theme-dark theme-light; do
    value=$(gsettings get io.github.rettungsreifen.Terminal "$key" 2>/dev/null || true)
    case $value in
        "'MacTahoe Dark'") gsettings set io.github.rettungsreifen.Terminal "$key" 'Hoeen Dark' ;;
        "'MacTahoe Light'") gsettings set io.github.rettungsreifen.Terminal "$key" 'Hoeen Light' ;;
    esac
done
rm -rf "${XDG_CACHE_HOME:-$HOME/.cache}/mactahoe-terminal"
data=${XDG_DATA_HOME:-$HOME/.local/share}
if [ -d "$data/mactahoe-terminal" ] && [ ! -e "$data/hoeen-terminal" ]; then
    mv "$data/mactahoe-terminal" "$data/hoeen-terminal"
fi

# makepkg builds in the cache, so nothing it makes or cleans up lands in the checkout; built first, so a failed build
# leaves the installed terminal alone
mkdir -p "$CACHE"
rm -f "$CACHE"/pkg/hoeen-terminal-*.pkg.tar.*
cd "$HERE/build-aux/arch"
BUILDDIR="$CACHE/build" PKGDEST="$CACHE/pkg" makepkg --force --cleanbuild --syncdeps --noconfirm
# with its debug package, which owns the same debug symbols as the new one's
for old in mactahoe-terminal mactahoe-terminal-debug; do
    if installed "$old"; then
        sudo pacman -Rdd --noconfirm "$old"
    fi
done
sudo pacman -U --noconfirm "$CACHE"/pkg/hoeen-terminal-*.pkg.tar.*

echo
echo "Installed. Terminal is in the app grid; the settings are in its menu (⋯) under Preferences."
