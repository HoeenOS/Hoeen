#!/bin/bash
# Installs Clipboard Hoeen for this user: a link to this checkout, the compiled settings schema, the extension in the
# list of enabled extensions, and Super+V for it (GNOME's notifications keep Super+M). GNOME Shell finds a new
# extension only when it starts, so it works after logging out and back in. (hoeen-shell brings it on new systems.)
set -euo pipefail

UUID=clipboard-hoeen@rettungsreifen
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

# Super+V away from the notifications (GNOME has it there besides Super+M)
tray=$(gsettings get org.gnome.shell.keybindings toggle-message-tray)
if [[ $tray == *"'<Super>v'"* ]]; then
    gsettings set org.gnome.shell.keybindings toggle-message-tray "['<Super>m']"
fi

echo "Installed. Log out and back in; then Super+V shows what you copied."
