Blur Hoeen
==========

The blur of the Hoeen desktop: the overview (what the Super key brings: the blurred wallpaper behind the windows and
the app grid), app folders, the lock screen's background, the dock, Alt+Tab (Coverflow Hoeen), and windows of apps you
choose.

A fork of aunetx's [Blur my Shell](https://github.com/aunetx/blur-my-shell) (GPL-3.0, see `LICENSE`). The code is Blur
my Shell's; what is ours:

- its own name and settings (`blur-hoeen@rettungsreifen`, `org.gnome.shell.extensions.blur-hoeen` with the same
  sub-schemas: `.overview`, `.panel`, `.dash-to-dock`, `.coverflow-alt-tab` …), so it can take Blur my Shell's place,
- its defaults are the settings of the desktop it was made on (the top bar's blur is off there: Glass Panel Hoeen
  draws the bar's glass itself),
- Dock Hoeen finds it under its new name.

Install from this checkout:

    ./install.sh

It links this checkout, turns Blur my Shell off (it stays installed) and this on, and takes over Blur my Shell's
settings if you changed some. Log out and back in.

A newer Blur my Shell: install it, then `../update-forks.sh blur` makes the fork anew from it (the same renames, your
current settings as defaults; this README and `install.sh` stay).
