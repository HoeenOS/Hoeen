Dock Hoeen
==========

The dock of the Hoeen desktop, like macOS's, in the MacTahoe glass: pinned and running apps, icons that grow under the
pointer, Launchpad, Downloads and the Trash, and it makes way for windows (it hides while a window reaches into it and
comes back when the pointer pushes against the bottom edge).

A fork of icedman's [Dash2Dock Animated](https://github.com/icedman/dash2dock-lite) (GPL-3.0, see `LICENSE`; its own
README is `README.original.md`). The code is Dash2Dock's; what is ours:

- its own name and settings (`dock-hoeen@rettungsreifen`, `org.gnome.shell.extensions.dock-hoeen`), so it can take
  Dash2Dock's place,
- its defaults are the settings of the desktop it was made on: the glass background, the size, the gap to the bottom
  edge, intellihide, the animations (a new install looks like that desktop),
- it works together with our other forks under their new names: Blur Hoeen (the dock's blur) and Magic Lamp Hoeen
  (with "Lamp animation" on, windows minimize into their dock icon),
- Glass Panel Hoeen's top bar and Widgets Hoeen's desktop widgets know it: the bar slides in step with it, the widgets
  keep clear of it (with Dash2Dock itself they still do).
- the Trash, Downloads and Documents open in Files (Dash2Dock opens Nautilus, which Hoeen keeps only for GNOME's file
  chooser), and the Trash's Empty Trash asks first, in Files (`hoeen-files --empty-trash`, which also guards password
  vaults); Dash2Dock deletes the trash folder in a terminal without asking. This change is `hoeen.patch`, applied
  again by `update-forks.sh` after every update.

Install from this checkout:

    ./install.sh

It links this checkout, turns Dash2Dock off (it stays installed) and this on, and takes over Dash2Dock's settings
if you changed some. Log out and back in.

A newer Dash2Dock: install it, then `../update-forks.sh dock` makes the fork anew from it (the same renames, your
current settings as defaults; this README and `install.sh` stay, `hoeen.patch` is applied again: if it no longer fits,
the update stops there to make it anew).
