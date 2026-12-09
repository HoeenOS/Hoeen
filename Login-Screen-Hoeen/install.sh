#!/bin/bash
# Installs Login Screen Hoeen for GDM's greeter. Run it as yourself (not with sudo) from this folder;
# it reads your wallpaper, clock format and font, then asks for your password for the system steps.
# Run it again after changing the wallpaper.
set -euo pipefail

UUID=login-screen-hoeen@rettungsreifen
SRC=$(cd "$(dirname "$0")" && pwd)
EXT=/usr/share/gnome-shell/extensions/$UUID
PROFILE=/etc/dconf/profile/gdm
KEYFILE=/etc/dconf/db/gdm.d/90-hoeen-login-screen
FONTS=/usr/local/share/fonts/hoeen-login-screen
MARK='# added by Login Screen Hoeen'

# the wallpaper is blurred and dimmed like on the lock screen (Blur my Shell); 0 and 1 keep it sharp.
# It is done here and not by GNOME's blur effect, which leaves monitors left of the main one empty.
BLUR=20
BRIGHTNESS=0.8

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user; it uses sudo itself." >&2
    exit 1
fi

# MacTahoe Login Screen, the earlier name: its files go (its profile line is taken over)
OLD_UUID=mactahoe-login-screen@rettungsreifen
OLD_MARK='# added by MacTahoe Login Screen'
if [ -e "/usr/share/gnome-shell/extensions/$OLD_UUID" ] || [ -e /etc/dconf/db/gdm.d/90-mactahoe-login-screen ]; then
    echo "Replacing MacTahoe Login Screen"
    sudo rm -rf "/usr/share/gnome-shell/extensions/$OLD_UUID" /usr/local/share/fonts/mactahoe-login-screen
    sudo rm -f /etc/dconf/db/gdm.d/90-mactahoe-login-screen
    if [ -e "$PROFILE" ] && grep -qx "$OLD_MARK" "$PROFILE"; then
        sudo sed -i "s/^$OLD_MARK\$/$MARK/" "$PROFILE"
    fi
fi

# your wallpaper (the dark one when the dark style is on), clock format and interface font
if [ "$(gsettings get org.gnome.desktop.interface color-scheme)" = "'prefer-dark'" ]; then
    uri=$(gsettings get org.gnome.desktop.background picture-uri-dark)
else
    uri=$(gsettings get org.gnome.desktop.background picture-uri)
fi
path=$(python3 -c 'import sys, urllib.parse as u; print(u.unquote(u.urlparse(sys.argv[1].strip("\x27")).path))' "$uri")
clock=$(gsettings get org.gnome.desktop.interface clock-format)
font=$(gsettings get org.gnome.desktop.interface font-name | tr -d "'")
family=${font% *}

if [ ! -r "$path" ]; then
    echo "Cannot read the wallpaper $path" >&2
    exit 1
fi

case "$path" in
    *.xml)
        echo "Slideshow wallpapers are not supported; pick a single picture." >&2
        exit 1 ;;
esac
if ! command -v magick > /dev/null; then
    echo "ImageMagick is needed: sudo pacman -S imagemagick" >&2
    exit 1
fi

# zoomed to a 1920x1080 screen like GNOME does, then blurred and dimmed; the greeter runs as the gdm user,
# which cannot read your home folder, so the result goes next to the extension
wallpaper=$(mktemp --suffix=.jpg)
trap 'rm -f "$wallpaper"' EXIT
magick "$path" -auto-orient -resize 1920x1080^ -gravity center -extent 1920x1080 \
    -blur "0x$BLUR" -evaluate multiply "$BRIGHTNESS" -quality 92 "$wallpaper"

# your font, when it is installed only for you, so the clock looks the same as on the lock screen
fontfiles=()
while IFS= read -r file; do
    case "$file" in "$HOME"/*) fontfiles+=("$file") ;; esac
done < <(fc-list --format '%{file}\n' "$family" | sort -u)

echo "Wallpaper: $path"
echo "Clock:     $clock"
echo "Font:      $font${fontfiles:+ (copying ${#fontfiles[@]} file(s) to $FONTS)}"

sudo install -d "$EXT"
sudo install -m 644 "$SRC/metadata.json" "$SRC/extension.js" "$SRC/stylesheet.css" "$EXT/"
sudo find "$EXT" -maxdepth 1 -name 'wallpaper.*' -delete
sudo install -m 644 "$wallpaper" "$EXT/wallpaper.jpg"

if [ ${#fontfiles[@]} -gt 0 ]; then
    sudo install -d "$FONTS"
    sudo install -m 644 "${fontfiles[@]}" "$FONTS/"
    sudo fc-cache -f "$FONTS"
fi

# GDM's own profile has no system database; this one adds it (everything else as in GDM's)
if [ ! -e "$PROFILE" ]; then
    printf '%s\nuser-db:user\nsystem-db:gdm\nfile-db:/usr/share/gdm/greeter-dconf-defaults\n' "$MARK" | sudo tee "$PROFILE" > /dev/null
elif ! grep -q '^system-db:gdm$' "$PROFILE"; then
    echo "$PROFILE exists without system-db:gdm; add that line yourself, then run this again." >&2
    exit 1
fi

sudo install -d /etc/dconf/db/gdm.d
{
    echo "$MARK"
    echo "[org/gnome/shell]"
    echo "enabled-extensions=['$UUID']"
    echo
    echo "[org/gnome/desktop/background]"
    echo "picture-uri='file://$EXT/wallpaper.jpg'"
    echo "picture-uri-dark='file://$EXT/wallpaper.jpg'"
    echo "picture-options='zoom'"
    echo
    echo "[org/gnome/desktop/interface]"
    echo "clock-format=$clock"
    if [ ${#fontfiles[@]} -gt 0 ]; then echo "font-name='$font'"; fi
} | sudo tee "$KEYFILE" > /dev/null
sudo dconf update

echo
echo "Installed. It shows the next time GDM starts (log out, or reboot)."
echo "If the login screen ever misbehaves: Ctrl+Alt+F3, log in, then run"
echo "  $SRC/uninstall.sh"
