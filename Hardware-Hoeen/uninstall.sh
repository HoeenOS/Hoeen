#!/bin/bash
# Removes everything install.sh set up and brings back Arch's own GNOME Settings.
set -euo pipefail

AUTOSTART=${XDG_CONFIG_HOME:-$HOME/.config}/autostart

systemctl --user disable --now hoeen-rgbd.service hoeen-batteryd.service hoeen-rgb-server.service 2>/dev/null || true
# stopping the service hands every fan back to the BIOS / graphics driver
sudo systemctl disable --now hoeen-fand.service 2>/dev/null || true
sudo pacman -R hardware-hoeen
sudo rm -f /etc/modules-load.d/hoeen-fans.conf /etc/modprobe.d/hoeen-fans.conf
sudo pacman -S gnome-control-center gnome-keybindings

for entry in "$AUTOSTART"/*.desktop.disabled; do
    [ -e "$entry" ] || continue
    if grep -q '^Exec=.*openrgb' "$entry"; then
        mv "$entry" "${entry%.disabled}"
        echo "re-enabled $(basename "${entry%.disabled}")"
    fi
done

echo "Removed. Your fan curves stay in /var/lib/hoeen-fand and the RGB settings in ~/.config/hoeen-rgb, the battery levels in ~/.local/state/hoeen-batteries."
