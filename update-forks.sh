#!/bin/bash
# Makes our forks of other people's extensions anew from their originals, with the same renames and your settings as
# their defaults (for a newer version of an original: install that, then run this):
#
#     ./update-forks.sh [dock] [blur] [coverflow] [wobbly] [lamp] [tray]      (all of them without arguments)
#
# The originals are taken from where GNOME installs them (~/.local/share/gnome-shell/extensions/<uuid>), or from
# ORIGINALS=/a/folder/with/them. The defaults come from the fork's settings, or the original's while the fork has none.
# Each fork's README.md and install.sh stay; then run the fork's install.sh again. See fork-extension.py.
set -euo pipefail

cd "$(dirname "$0")"
ORIGINALS=${ORIGINALS:-~/.local/share/gnome-shell/extensions}
B=/org/gnome/shell/extensions
wanted=("$@")

# fork KEY FOLDER UUID ORIGINAL_UUID NAME DESCRIPTION OLD_SCHEMA=NEW_SCHEMA ORIGINAL_SETTINGS [--rename OTHER=OURS …]
fork() {
    local key=$1 folder=$2 uuid=$3 original=$4 name=$5 description=$6 schema=$7 old_settings=$8
    shift 8
    if [ ${#wanted[@]} -gt 0 ] && [[ " ${wanted[*]} " != *" $key "* ]]; then
        return
    fi
    if [ ! -d "$ORIGINALS/$original" ]; then
        echo "$original is not in $ORIGINALS: $folder stays as it is" >&2
        return
    fi
    local settings=$B/${schema#*=org.gnome.shell.extensions.}/ from
    from=$settings
    [ -n "$(dconf dump "$settings")" ] || from=$old_settings
    local update=()
    [ -d "$folder" ] && update=(--update)
    ./fork-extension.py "$ORIGINALS/$original" "$folder" "${update[@]}" --uuid "$uuid" --name "$name" \
        --description "$description" --schema "$schema" --defaults-from "$from" "$@"
}

fork dock Dock-Hoeen dock-hoeen@rettungsreifen dash2dock-lite@icedman.github.com "Dock Hoeen" \
    "The dock of the Hoeen desktop, like macOS's, in the MacTahoe glass: pinned and running apps, icons that grow under the pointer, Launchpad, Downloads and the Trash; it makes way for windows together with Glass Panel Hoeen's top bar. A fork of icedman's Dash2Dock Animated (GPL-3.0), set up like the desktop it was made on." \
    org.gnome.shell.extensions.dash2dock-lite=org.gnome.shell.extensions.dock-hoeen $B/dash2dock-lite/ \
    --rename blur-my-shell@aunetx=blur-hoeen@rettungsreifen \
    --rename compiz-alike-magic-lamp-effect@hermes83.github.com=magic-lamp-hoeen@rettungsreifen

fork blur Blur-Hoeen blur-hoeen@rettungsreifen blur-my-shell@aunetx "Blur Hoeen" \
    "The blur of the Hoeen desktop: the overview (what the Super key brings), the top bar, the dock, app folders, the lock screen, Alt+Tab, set up like the desktop it was made on. A fork of aunetx's Blur my Shell (GPL-3.0)." \
    org.gnome.shell.extensions.blur-my-shell=org.gnome.shell.extensions.blur-hoeen $B/blur-my-shell/

fork coverflow Coverflow-Hoeen coverflow-hoeen@rettungsreifen CoverflowAltTab@palatis.blogspot.com "Coverflow Hoeen" \
    "Alt+Tab of the Hoeen desktop: the windows in a cover flow (or a timeline), with Blur Hoeen's blur behind them, set up like the desktop it was made on. A fork of Coverflow Alt-Tab by palatis, dmo60, dsheeler and others (GPL-3.0)." \
    org.gnome.shell.extensions.coverflowalttab=org.gnome.shell.extensions.coverflow-hoeen $B/coverflowalttab/

fork wobbly Wobbly-Windows-Hoeen wobbly-windows-hoeen@rettungsreifen compiz-windows-effect@hermes83.github.com \
    "Wobbly Windows Hoeen" \
    "The wobbly windows of the Hoeen desktop: windows that wobble as they are moved and resized, set up like the desktop it was made on. A fork of hermes83's Compiz windows effect (GPL-3.0)." \
    org.gnome.shell.extensions.com.github.hermes83.compiz-windows-effect=org.gnome.shell.extensions.wobbly-windows-hoeen \
    $B/com/github/hermes83/compiz-windows-effect/

fork lamp Magic-Lamp-Hoeen magic-lamp-hoeen@rettungsreifen compiz-alike-magic-lamp-effect@hermes83.github.com \
    "Magic Lamp Hoeen" \
    "The minimize animation of the Hoeen desktop: windows go into the dock like a genie into its lamp, the way macOS does it. A fork of hermes83's Compiz alike magic lamp effect (GPL-3.0)." \
    org.gnome.shell.extensions.com.github.hermes83.compiz-alike-magic-lamp-effect=org.gnome.shell.extensions.magic-lamp-hoeen \
    $B/ncom/github/hermes83/compiz-alike-magic-lamp-effect/

# the tray: Fedora's package lags behind GNOME (64 knows GNOME 50), so it is forked from the release made for GNOME 51:
# its zip unpacked into ORIGINALS/appindicatorsupport@rgcjonas.gmail.com
# (https://github.com/ubuntu/gnome-shell-extension-appindicator/releases)
fork tray Tray-Hoeen tray-hoeen@rettungsreifen appindicatorsupport@rgcjonas.gmail.com "Tray Hoeen" \
    "The tray of the Hoeen desktop: the icons of apps that live in the background (Windows apps', Discord's, Steam's: AppIndicators, KDE's StatusNotifierItems and the old tray icons) in the top bar, with their menus. A fork of Ubuntu's AppIndicator and KStatusNotifierItem Support (GPL-2.0)." \
    org.gnome.shell.extensions.appindicator=org.gnome.shell.extensions.tray-hoeen $B/appindicator/
