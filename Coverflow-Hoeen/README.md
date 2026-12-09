Coverflow Hoeen
===============

Alt+Tab of the Hoeen desktop: the windows in a cover flow (or a timeline), with the app's icon and title below and
Blur Hoeen's blur behind them.

A fork of [Coverflow Alt-Tab](https://github.com/dsheeler/CoverflowAltTab) by Palatis, dmo60, dsheeler and others
(GPL-3.0: its files say so in their headers, `LICENSE` is the GPL's text). The code is Coverflow Alt-Tab's; what is
ours:

- its own name and settings (`coverflow-hoeen@rettungsreifen`, `org.gnome.shell.extensions.coverflow-hoeen`), so it
  can take Coverflow Alt-Tab's place,
- its defaults are the settings of the desktop it was made on (the background color in the accent blue),
- its background keeps the name Blur Hoeen looks for (`coverflow-alt-tab-background-group`), so the blur works with it.

Install from this checkout:

    ./install.sh

It links this checkout, turns Coverflow Alt-Tab off (it stays installed) and this on, and takes over Coverflow
Alt-Tab's settings if you changed some. Log out and back in.

A newer Coverflow Alt-Tab: install it, then `../update-forks.sh coverflow` makes the fork anew from it (the same
renames, your current settings as defaults; this README and `install.sh` stay).
