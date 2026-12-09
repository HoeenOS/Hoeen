#!/bin/bash
# Writes defaults/00-hoeen, the default settings of the Hoeen desktop (package hoeen-defaults, as the dconf database
# /etc/dconf/db/hoeen.d), from the settings of this desktop: the look, the window buttons, the wallpaper, the widgets'
# layout, Vitals, the terminal's color schemes. What is personal stays out (the weather's place, world clocks, alarms,
# the keyboard, the apps you pinned that a new system doesn't have); the dock gets Hoeen's apps.
# Run it after changing one of these on this desktop, then build the packages again.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$HERE/defaults/00-hoeen

# our extensions and forks (Tray Hoeen: apps' tray icons in the top bar, Windows apps' too), GSConnect (the phone link:
# KDE Connect's protocol), GNOME's User Themes (the shell's MacTahoe theme); the login screen's runs only in GDM
EXTENSIONS=(glass-panel-hoeen@rettungsreifen widgets-hoeen@rettungsreifen Vitals-Hoeen@rettungsreifen
            lock-screen-hoeen@rettungsreifen airshare-hoeen@rettungsreifen dock-hoeen@rettungsreifen
            blur-hoeen@rettungsreifen coverflow-hoeen@rettungsreifen wobbly-windows-hoeen@rettungsreifen
            magic-lamp-hoeen@rettungsreifen user-theme@gnome-shell-extensions.gcampax.github.com
            tray-hoeen@rettungsreifen clipboard-hoeen@rettungsreifen search-hoeen@rettungsreifen
            gsconnect@andyholmes.github.io)
# the dock, like macOS's: Files first, then the browser, ours, GNOME Settings
DOCK=(io.github.rettungsreifen.Files.desktop firefox.desktop io.github.rettungsreifen.Mail.desktop
      io.github.rettungsreifen.Terminal.desktop
      io.github.rettungsreifen.TextEditor.desktop io.github.rettungsreifen.Calendar.desktop
      io.github.rettungsreifen.Reminders.desktop io.github.rettungsreifen.Notes.desktop io.github.rettungsreifen.Weather.desktop
      io.github.rettungsreifen.Clock.desktop org.gnome.Settings.desktop)
# the app grid's first page, in this order (the dash's apps are in the grid too: Glass Panel Hoeen): four folders
# (folder id, its name: a desktop-directories file, so it is translated, and its apps), then four apps
GRID=(Productivity Media Utilities Games
      org.gnome.Settings.desktop org.gnome.Software.desktop io.github.rettungsreifen.Files.desktop firefox.desktop)
PRODUCTIVITY=(io.github.rettungsreifen.Mail.desktop io.github.rettungsreifen.Reminders.desktop
              io.github.rettungsreifen.Calendar.desktop
              io.github.rettungsreifen.Contacts.desktop io.github.rettungsreifen.Notes.desktop io.github.rettungsreifen.Weather.desktop
              io.github.rettungsreifen.TextEditor.desktop io.github.rettungsreifen.Clock.desktop
              io.github.rettungsreifen.Calculator.desktop)
MEDIA=(io.github.rettungsreifen.Photos.desktop io.github.rettungsreifen.Preview.desktop
       io.github.rettungsreifen.Player.desktop io.github.rettungsreifen.Camera.desktop)
UTILITIES=(io.github.rettungsreifen.Terminal.desktop io.github.rettungsreifen.DiskUtility.desktop
           io.github.rettungsreifen.Vitals.desktop io.github.rettungsreifen.WindowsApps.desktop
           io.github.rettungsreifen.Passwords.desktop io.github.rettungsreifen.Backup.desktop)
GAMES=(io.github.rettungsreifen.Chess.desktop io.github.rettungsreifen.Fusion.desktop io.github.rettungsreifen.EpicGames.desktop)
# key by key: schema path, keys
INTERFACE=(gtk-theme icon-theme cursor-theme color-scheme accent-color font-name)

list() { local IFS=,; local items=("${@/#/\'}"); items=("${items[@]/%/\'}"); echo "[${items[*]// /}]"; }
value() { gsettings get "$1" "$2"; }
# one dconf path as it is, without the keys named after it
section() {
    local path=$1
    shift
    local skip=" $* "
    echo "[${path#/}]" | sed 's|/\]$|]|'
    dconf dump "$path" | sed -n '/^\[\/\]$/,/^\[/p' | grep -v '^\[' | grep . | while IFS= read -r line; do
        [[ $skip == *" ${line%%=*} "* ]] || echo "$line"
    done
    echo
}

mkdir -p "$(dirname "$OUT")"
{
    echo "# Default settings of the Hoeen desktop (package hoeen-defaults: /etc/dconf/db/hoeen.d/00-hoeen)."
    echo "# Made by update-defaults.sh from the desktop Hoeen is made on; change that script, not this file."
    echo
    echo "[org/gnome/shell]"
    echo "enabled-extensions=$(list "${EXTENSIONS[@]}")"
    echo "favorite-apps=$(list "${DOCK[@]}")"
    python3 -c '
import sys
items = ", ".join("%r: <{%r: <%d>}>" % (app, "position", index) for index, app in enumerate(sys.argv[1:]))
print("app-picker-layout=[{" + items + "}]")' "${GRID[@]}"
    echo "welcome-dialog-last-shown-version='999'"
    echo
    echo "[org/gnome/desktop/interface]"
    for key in "${INTERFACE[@]}"; do
        echo "$key=$(value org.gnome.desktop.interface "$key")"
    done
    echo
    echo "[org/gnome/desktop/wm/preferences]"
    echo "button-layout=$(value org.gnome.desktop.wm.preferences button-layout)"
    echo
    # Super+V is the clipboard's history (Clipboard Hoeen, as Windows has it); the notifications keep Super+M
    echo "[org/gnome/shell/keybindings]"
    echo "toggle-message-tray=['<Super>m']"
    echo
    # Super+Space is the search window (Search Hoeen, as macOS has Spotlight on Cmd+Space); the keyboard layouts move
    # to Ctrl+Super+Space
    echo "[org/gnome/desktop/wm/keybindings]"
    echo "switch-input-source=['<Control><Super>space', 'XF86Keyboard']"
    echo "switch-input-source-backward=['<Shift><Control><Super>space', '<Shift>XF86Keyboard']"
    echo
    # the wallpaper (and the lock screen's): GNOME's Series of Tubes (gnome-backgrounds), whatever this desktop has;
    # Hoeen's own (package hoeen-look) is among Settings' wallpapers
    light="'file:///usr/share/backgrounds/gnome/tubes-l.jxl'"
    dark="'file:///usr/share/backgrounds/gnome/tubes-d.jxl'"
    locked=$light
    echo "[org/gnome/desktop/background]"
    echo "picture-uri=$light"
    echo "picture-uri-dark=$dark"
    echo
    echo "[org/gnome/desktop/screensaver]"
    echo "picture-uri=$locked"
    echo
    echo "[org/gnome/shell/extensions/user-theme]"
    echo "name=$(dconf read /org/gnome/shell/extensions/user-theme/name)"
    echo
    # no widgets on the desktop and no Vitals in the top bar until the user asks for them (the first start's setup
    # has a page for it, Settings → Widgets and Vitals later); this desktop's other widget settings stay out (the
    # weather's place, the timer's state)
    echo "[org/gnome/shell/extensions/widgets-hoeen]"
    echo "layout='[]'"
    echo
    section /org/gnome/shell/extensions/vitals/ monitor-cmd show-in-panel
    # Vitals' "System Monitor" button opens Vitals' own system monitor, the Vitals app
    echo "monitor-cmd='hoeen-vitals'"
    echo "show-in-panel=false"
    echo
    section /io/github/rettungsreifen/Terminal/
    echo
    # Files (and Nautilus, whose settings Files shares): small icons, as the Finder has them; Nautilus' own default is
    # medium (96 px icons, 32 px in the list)
    echo "[org/gnome/nautilus/icon-view]"
    echo "default-zoom-level='small'"
    echo
    echo "[org/gnome/nautilus/list-view]"
    echo "default-zoom-level='small'"
    echo
    # the app grid (Super) sorted like macOS's Launchpad; not this desktop's own folders
    echo "[org/gnome/desktop/app-folders]"
    echo "folder-children=['Productivity', 'Media', 'Utilities', 'Games']"
    folder() {
        local id=$1 name=$2
        shift 2
        echo
        echo "[org/gnome/desktop/app-folders/folders/$id]"
        echo "name='$name'"
        echo "translate=true"
        echo "apps=$(list "$@")"
    }
    folder Productivity Hoeen-Productivity.directory "${PRODUCTIVITY[@]}"
    folder Media Hoeen-Media.directory "${MEDIA[@]}"
    # GNOME's own name for it (Dienstprogramme in German)
    folder Utilities X-GNOME-Shell-Utilities.directory "${UTILITIES[@]}"
    folder Games Hoeen-Games.directory "${GAMES[@]}"
} > "$OUT"

echo "Written: $OUT"
