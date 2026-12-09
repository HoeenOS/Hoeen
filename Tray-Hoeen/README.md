Tray Hoeen
==========

The tray of the Hoeen desktop: apps that live in the background show their icon in the top bar, in Glass Panel Hoeen's
glass beside Vitals and the quick settings, with their menus, as macOS's menu bar and Windows' tray show them:
Windows apps (Wine's tray icons: Steam, Discord, game launchers; GNOME Shell shows none of its own), Discord's,
Steam's and other Linux apps' (AppIndicators and KDE's StatusNotifierItems).

A fork of Ubuntu's [AppIndicator and KStatusNotifierItem Support](https://github.com/ubuntu/gnome-shell-extension-appindicator)
(GPL-2.0, `LICENSE`), made with `../fork-extension.py` (`../update-forks.sh tray`): its uuid
`tray-hoeen@rettungsreifen`, its settings `org.gnome.shell.extensions.tray-hoeen`. Forked from release v66, the first
for GNOME 51 (Fedora 45 has 64, which knows GNOME 50 at most). For a newer release: unpack its zip into a folder
`appindicatorsupport@rgcjonas.gmail.com` and run `ORIGINALS=<its parent> ../update-forks.sh tray`.

Tested in the headless test shell: an old-style (XEmbed) tray icon, as Wine makes them, shows in the top bar's glass.

Install for this user (`hoeen-shell` brings it on new systems):

    ./install.sh
