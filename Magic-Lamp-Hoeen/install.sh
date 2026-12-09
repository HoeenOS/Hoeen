#!/bin/bash
# Installs Magic Lamp Hoeen for this user: a link to this checkout, its compiled settings schema, and the extension in
# the list of enabled extensions (GNOME Shell finds a new extension only when it starts: log out and back in). Takes the
# place of Compiz alike magic lamp effect, the extension it is a fork of: that one is turned off (it stays installed),
# and its settings are carried over when Magic Lamp Hoeen has none of its own yet.
set -euo pipefail

UUID=magic-lamp-hoeen@rettungsreifen
OLD_UUID=compiz-alike-magic-lamp-effect@hermes83.github.com
OLD_SETTINGS=/org/gnome/shell/extensions/ncom/github/hermes83/compiz-alike-magic-lamp-effect/
SETTINGS=/org/gnome/shell/extensions/magic-lamp-hoeen/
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

# your settings of the original (the defaults are those of the desktop it was made on)
if [ -z "$(dconf dump "$SETTINGS")" ] && [ -n "$(dconf dump "$OLD_SETTINGS")" ]; then
    dconf dump "$OLD_SETTINGS" | dconf load "$SETTINGS"
fi

# in the list of enabled extensions: in the original's place (both at once would do everything twice), or added
enabled=$(gsettings get org.gnome.shell enabled-extensions)
if [[ $enabled == *"'$OLD_UUID'"* && $enabled != *"'$UUID'"* ]]; then
    enabled=${enabled//"'$OLD_UUID'"/"'$UUID'"}
else
    enabled=${enabled//", '$OLD_UUID'"/}
    enabled=${enabled//"'$OLD_UUID', "/}
    enabled=${enabled//"'$OLD_UUID'"/}
    if [[ $enabled != *"'$UUID'"* ]]; then
        if [[ $enabled == "@as []" || $enabled == "[]" ]]; then
            enabled="['$UUID']"
        else
            enabled="${enabled%]}, '$UUID']"
        fi
    fi
fi
gsettings set org.gnome.shell enabled-extensions "$enabled"

echo "Installed. Log out and back in once."
