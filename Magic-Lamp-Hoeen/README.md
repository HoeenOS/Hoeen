Magic Lamp Hoeen
================

The minimize animation of the Hoeen desktop: a minimized window goes into its icon in the dock like a genie into its
lamp, and comes out of it again, the way macOS does it.

A fork of hermes83's [Compiz alike magic lamp effect](https://github.com/hermes83/compiz-alike-magic-lamp-effect)
(GPL-3.0, see `LICENSE`). The code is the original's; what is ours:

- its own name and settings (`magic-lamp-hoeen@rettungsreifen`, `org.gnome.shell.extensions.magic-lamp-hoeen`; the
  original's settings lie under `/org/gnome/shell/extensions/ncom/…`, a typo of theirs, ours under
  `/org/gnome/shell/extensions/magic-lamp-hoeen/`), so it can take the original's place,
- its defaults are the original's (the desktop it was made on changed none),
- Dock Hoeen finds it under its new name: with the dock's "Lamp animation" on (General page of its preferences) a
  window goes exactly into its icon in the dock; with it off, as on the desktop it was made on, the lamp aims at the
  app's place in GNOME's own dash at the bottom edge.

Install from this checkout:

    ./install.sh

It links this checkout, turns the original off (it stays installed) and this on, and takes over its settings if you
changed some. Log out and back in.

A newer Compiz alike magic lamp effect: install it, then `../update-forks.sh lamp` makes the fork anew from it (the
same renames, your current settings as defaults; this README and `install.sh` stay).
