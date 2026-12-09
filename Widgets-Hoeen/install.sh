#!/bin/bash
# Installs Widgets Hoeen for this user: a link to this checkout, the compiled settings schema, and the extension in
# the list of enabled extensions. GNOME Shell finds a new extension only when it starts, so it shows up after logging
# out and back in. Replaces MacTahoe Widgets (the earlier name): its link goes, its settings (the widgets, their places,
# the weather's place, the timer) carry over.
set -euo pipefail

UUID=widgets-hoeen@rettungsreifen
OLD_UUID=mactahoe-widgets@rettungsreifen
SCHEMA_PATH=/org/gnome/shell/extensions/widgets-hoeen/
OLD_SCHEMA_PATH=/org/gnome/shell/extensions/mactahoe-widgets/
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

# the settings of MacTahoe Widgets, once
if [ -z "$(dconf dump "$SCHEMA_PATH")" ] && [ -n "$(dconf dump "$OLD_SCHEMA_PATH")" ]; then
    dconf dump "$OLD_SCHEMA_PATH" | dconf load "$SCHEMA_PATH"
fi

# in the list of enabled extensions: in the old one's place, or added
enabled=$(gsettings get org.gnome.shell enabled-extensions)
if [[ $enabled == *"'$OLD_UUID'"* ]]; then
    enabled=${enabled//"'$OLD_UUID'"/"'$UUID'"}
    enabled=${enabled//", '$UUID', '$UUID'"/", '$UUID'"}
elif [[ $enabled != *"'$UUID'"* ]]; then
    if [[ $enabled == "@as []" || $enabled == "[]" ]]; then
        enabled="['$UUID']"
    else
        enabled="${enabled%]}, '$UUID']"
    fi
fi
gsettings set org.gnome.shell enabled-extensions "$enabled"

echo "Installed. Log out and back in; then right-click a widget → Edit Widgets… to choose the weather's place."
