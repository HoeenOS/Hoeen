#!/bin/bash
# Test only (for a test VM, not part of the image): puts one launcher per kind of desktop notification on the desktop;
# a double click sends that kind (notification-test.py, which says what each does). Run as the user, in their session
# (the launchers are marked trusted with gio, as the desktop's own "Add App Icon" does).
#   ./install.sh           installs (again)
#   ./install.sh --remove  takes the launchers, the program and its hidden app entry away again
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ID=io.github.rettungsreifen.NotificationTest
DATA=${XDG_DATA_HOME:-$HOME/.local/share}
PROGRAM_DIR=$DATA/hoeen-notification-test
PROGRAM=$PROGRAM_DIR/notification-test.py
APP_ENTRY=$DATA/applications/$ID.desktop
DESKTOP=$(python3 -c 'from gi.repository import GLib; print(GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP) or "")')
DESKTOP=${DESKTOP:-$HOME/Desktop}

# kind | name on the desktop | icon | what it shows
KINDS=(
    "normal|Normal|dialog-information|Banner für etwa 4 Sekunden, dann in der Liste"
    "low|Niedrig|view-list|Kein Banner, nur in der Liste"
    "critical|Kritisch|dialog-error|Bleibt stehen, auch bei Nicht stören"
    "buttons|Mit Knöpfen|mail-unread|Knöpfe und Klick auf die Benachrichtigung"
    "resident|Bleibt stehen|emblem-important|Bleibt nach einem Knopfdruck (resident)"
    "transient|Vorübergehend|appointment-soon|Nicht in der Liste, wenn das Banner weg ist"
    "image|Mit Bild|image-x-generic|Ein Bild statt des App-Symbols"
    "sound|Mit Ton|audio-volume-high|Spielt einen Ton beim Erscheinen"
    "progress|Fortschritt|emblem-synchronizing|Ersetzt sich selbst von 0 bis 100 %"
    "many|Viele auf einmal|edit-copy|Fünf auf einmal: Schlange und Stapel"
    "long|Langer Text|document-edit|Gekürzt im Banner, ganz aufgeklappt"
    "app|App-Benachrichtigung|preferences-system-notifications|Wie GTK-Apps sie schicken (GNotification)"
    "dnd|Nicht stören|notification-disabled|20 Sekunden Nicht stören: normal und kritisch"
)

launcher() { echo "$DESKTOP/Benachrichtigung-$1.desktop"; }

if [ "${1:-}" = --remove ]; then
    for entry in "${KINDS[@]}"; do
        rm -f "$(launcher "${entry%%|*}")"
    done
    rm -f "$APP_ENTRY"
    rm -rf "${PROGRAM_DIR:?}"
    echo "The notification test is gone again."
    exit 0
fi

mkdir -p "$PROGRAM_DIR" "$DATA/applications" "$DESKTOP"
install -m 755 "$HERE/notification-test.py" "$PROGRAM"
# the app the "app" kind's notifications come from (GNotification needs one): hidden from the app grid; GNOME Shell
# takes its name and icon from it
cat > "$APP_ENTRY" <<EOF
[Desktop Entry]
Type=Application
Name=Benachrichtigungstest
Comment=Test only: kinds of desktop notifications
Icon=preferences-system-notifications
Exec=/usr/bin/python3 $PROGRAM normal
NoDisplay=true
EOF

for entry in "${KINDS[@]}"; do
    IFS='|' read -r kind name icon comment <<< "$entry"
    file=$(launcher "$kind")
    cat > "$file" <<EOF
[Desktop Entry]
Type=Application
Name=$name
Comment=$comment
Icon=$icon
Exec=/usr/bin/python3 $PROGRAM $kind
Terminal=false
EOF
    chmod 755 "$file"
    gio set -t string "$file" metadata::trusted true 2>/dev/null || true
    sleep 0.2       # one after the other: the desktop places them in this order
done
echo "${#KINDS[@]} notification tests are on the desktop ($DESKTOP). Remove them: $0 --remove"
