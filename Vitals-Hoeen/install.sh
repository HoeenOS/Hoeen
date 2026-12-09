#!/bin/bash
# Installs Vitals Hoeen for this user: a link to this checkout, its compiled settings schema, and the extension in the
# list of enabled extensions (GNOME Shell finds a new extension only when it starts: log out and back in).
set -euo pipefail

UUID=Vitals-Hoeen@hoeenos
SRC=$(cd "$(dirname "$0")" && pwd)
EXTENSIONS=~/.local/share/gnome-shell/extensions
DEST=$EXTENSIONS/$UUID

glib-compile-schemas --strict "$SRC/schemas"

mkdir -p "$EXTENSIONS"
enabled=$(gsettings get org.gnome.shell enabled-extensions)
# a link to this folder under another name (an earlier UUID of the extension) goes; in the list of enabled extensions
# the new name takes its place
for link in "$EXTENSIONS"/*; do
    [ -L "$link" ] && [ "$link" != "$DEST" ] && [ "$(readlink -f "$link")" = "$(readlink -f "$SRC")" ] || continue
    old=$(basename "$link")
    rm "$link"
    if [[ $enabled == *"'$UUID'"* ]]; then
        enabled=${enabled//", '$old'"/}
        enabled=${enabled//"'$old', "/}
        enabled=${enabled//"'$old'"/}
    else
        enabled=${enabled//"'$old'"/"'$UUID'"}
    fi
done
if [ -L "$DEST" ]; then
    ln -sfn "$SRC" "$DEST"
elif [ -e "$DEST" ]; then
    echo "$DEST exists and is not a link; remove it first." >&2
    exit 1
else
    ln -s "$SRC" "$DEST"
fi
if [[ $enabled != *"'$UUID'"* ]]; then
    if [[ $enabled == "@as []" || $enabled == "[]" ]]; then
        enabled="['$UUID']"
    else
        enabled="${enabled%]}, '$UUID']"
    fi
fi
gsettings set org.gnome.shell enabled-extensions "$enabled"

echo "Installed. Log out and back in once."
