#!/bin/bash
# Installs Vitals Hoeen for this user: a link to this checkout, its compiled settings schema, and the extension in the
# list of enabled extensions (GNOME Shell finds a new extension only when it starts: log out and back in). Replaces
# Vitals MacTahoe (the earlier name); the settings are Vitals' own and stay as they are.
set -euo pipefail

UUID=Vitals-Hoeen@rettungsreifen
OLD_UUID=Vitals-MacTahoe@rettungsreifen
SRC=$(cd "$(dirname "$0")" && pwd)
EXTENSIONS=~/.local/share/gnome-shell/extensions
DEST=$EXTENSIONS/$UUID

glib-compile-schemas --strict "$SRC/schemas"

mkdir -p "$EXTENSIONS"
[ -L "$EXTENSIONS/$OLD_UUID" ] && rm "$EXTENSIONS/$OLD_UUID"
if [ -L "$DEST" ]; then
    ln -sfn "$SRC" "$DEST"
elif [ -e "$DEST" ]; then
    echo "$DEST exists and is not a link; remove it first." >&2
    exit 1
else
    ln -s "$SRC" "$DEST"
fi

# in the list of enabled extensions: in the old one's place, or added
enabled=$(gsettings get org.gnome.shell enabled-extensions)
if [[ $enabled == *"'$OLD_UUID'"* ]]; then
    enabled=${enabled//"'$OLD_UUID'"/"'$UUID'"}
elif [[ $enabled != *"'$UUID'"* ]]; then
    if [[ $enabled == "@as []" || $enabled == "[]" ]]; then
        enabled="['$UUID']"
    else
        enabled="${enabled%]}, '$UUID']"
    fi
fi
gsettings set org.gnome.shell enabled-extensions "$enabled"

echo "Installed. Log out and back in once."
