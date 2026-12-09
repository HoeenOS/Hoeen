Wobbly Windows Hoeen
====================

The wobbly windows of the Hoeen desktop: a window wobbles like jelly while it is moved, and settles when let go
(resizing and maximizing too).

A fork of hermes83's [Compiz windows effect](https://github.com/hermes83/compiz-windows-effect) (GPL-3.0, see
`LICENSE`). The code is the Compiz windows effect's; what is ours:

- its own name and settings (`wobbly-windows-hoeen@rettungsreifen`,
  `org.gnome.shell.extensions.wobbly-windows-hoeen`), so it can take the original's place,
- its defaults are the settings of the desktop it was made on (the preset "R", 5 × 5 tiles).

Install from this checkout:

    ./install.sh

It links this checkout, turns the Compiz windows effect off (it stays installed) and this on, and takes over its
settings if you changed some. Log out and back in.

A newer Compiz windows effect: install it, then `../update-forks.sh wobbly` makes the fork anew from it (the same
renames, your current settings as defaults; this README and `install.sh` stay).
