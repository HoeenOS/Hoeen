#!/bin/bash
# Moves an install of the MacTahoe parts over to their Hoeen names, once: the extensions (new ids, their settings come
# along), the services and GNOME Settings (Hardware Hoeen), OpenRGB, Air Share (the former AirDrop), the terminal and
# the login screen. The MacTahoe theme by vinceliuice keeps its name: it is not one of ours.
# Run as your normal user from this folder; it asks for your password where it needs root. Log out and back in at the
# end. Running it again is harmless: parts already moved over are skipped.
set -euo pipefail

# installed under exactly this name ("pacman -Q" also counts names a package provides, as the new ones do the old)
installed() { pacman -Qq 2>/dev/null | grep -xF "$1" >/dev/null; }

ROOT=$(cd "$(dirname "$0")" && pwd)

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user; the scripts use sudo themselves." >&2
    exit 1
fi
sudo -v

echo "==> 1/7 The RGB server, OpenRGB Hoeen (first: the services package needs it; takes several minutes)"
if installed hoeen-rgb; then
    echo "    already installed"
else
    # a package built by an interrupted run is used as it is; the services follow in step 2
    HOEEN_HARDWARE_FOLLOWS=1 "$ROOT/OpenRGB-Hoeen/install.sh" --use-built
fi

echo "==> 2/7 Fan, RGB and battery services, GNOME Settings (Hardware Hoeen; Settings takes a few minutes)"
"$ROOT/Hardware-Hoeen/update.sh"

echo "==> 3/7 Air Share"
"$ROOT/AirShare-Hoeen/install.sh"

echo "==> 4/7 Terminal"
if installed hoeen-terminal; then
    echo "    already installed"
else
    "$ROOT/BlackBox-Hoeen/install.sh"
fi

echo "==> 5/7 Login screen"
if [ -e /usr/share/gnome-shell/extensions/mactahoe-login-screen@rettungsreifen ] || \
   [ -e /usr/share/gnome-shell/extensions/login-screen-hoeen@rettungsreifen ]; then
    "$ROOT/Login-Screen-Hoeen/install.sh"
else
    echo "    not installed, nothing to do"
fi

echo "==> 6/7 Extensions: Glass Panel, Widgets, Vitals and Lock Screen Hoeen (last: the desktop keeps its look until here)"
"$ROOT/Glass-Panel-Hoeen/install.sh"
"$ROOT/Widgets-Hoeen/install.sh"
"$ROOT/Vitals-Hoeen/install.sh"
"$ROOT/Lock-Screen-Hoeen/install.sh"
# the login screen's extension is listed as disabled in the session (it runs in GDM's)
disabled=$(gsettings get org.gnome.shell disabled-extensions)
if [[ $disabled == *"'mactahoe-login-screen@rettungsreifen'"* ]]; then
    gsettings set org.gnome.shell disabled-extensions \
        "${disabled//"'mactahoe-login-screen@rettungsreifen'"/"'login-screen-hoeen@rettungsreifen'"}"
fi

echo "==> 7/7 The old folder names"
for old in BlackBox-MacTahoe MacTahoe-AirDrop MacTahoe-Glass-Panel MacTahoe-Hardware MacTahoe-Lock-Screen \
           MacTahoe-Login-Screen MacTahoe-Widgets OpenRGB-MacTahoe Vitals-MacTahoe; do
    [ -L "$ROOT/$old" ] && rm "$ROOT/$old"
done

echo
echo "Done. Log out and back in once: GNOME Shell loads the extensions under their new names then."
