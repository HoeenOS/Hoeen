#!/bin/bash
# Installs Search Hoeen for this user: a link to this checkout, the compiled settings schema, the extension in the
# list of enabled extensions, and Super+Space for it (the keyboard layouts move to Ctrl+Super+Space). GNOME Shell finds a new
# extension only when it starts, so it works after logging out and back in. (hoeen-shell brings it on new systems.)
set -euo pipefail

UUID=search-hoeen@rettungsreifen
SRC=$(cd "$(dirname "$0")" && pwd)
EXTENSIONS=~/.local/share/gnome-shell/extensions
DEST=$EXTENSIONS/$UUID

glib-compile-schemas --strict "$SRC/schemas"

mkdir -p "$EXTENSIONS"
if [ -L "$DEST" ]; then
    ln -sfn "$SRC" "$DEST"
elif [ -e "$DEST" ]; then
    echo "$DEST exists and is not a link; remove it first." >&2
    exit 1
else
    ln -s "$SRC" "$DEST"
fi

enabled=$(gsettings get org.gnome.shell enabled-extensions)
if [[ $enabled != *"'$UUID'"* ]]; then
    if [[ $enabled == "@as []" || $enabled == "[]" ]]; then
        enabled="['$UUID']"
    else
        enabled="${enabled%]}, '$UUID']"
    fi
    gsettings set org.gnome.shell enabled-extensions "$enabled"
fi

# Super+Space away from the keyboard layouts (GNOME has them there)
layouts=$(gsettings get org.gnome.desktop.wm.keybindings switch-input-source)
if [[ $layouts == *"'<Super>space'"* ]]; then
    gsettings set org.gnome.desktop.wm.keybindings switch-input-source "['<Control><Super>space', 'XF86Keyboard']"
    gsettings set org.gnome.desktop.wm.keybindings switch-input-source-backward \
        "['<Shift><Control><Super>space', '<Shift>XF86Keyboard']"
fi

echo "Installed. Log out and back in; then Super+Space opens the search."
