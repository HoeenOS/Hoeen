Glass Panel Hoeen
=================

Small GNOME Shell 51 extension that matches the top bar and the clock menu to the quick settings of the [MacTahoe](https://github.com/vinceliuice/MacTahoe-gtk-theme) shell theme:

- the top bar becomes transparent with three glass islands (left, clock, status area), styled like the quick settings tiles
- every glass surface (islands, quick settings incl. the Vitals menu, clock/notification menu, notification banners, dock) uses the same dark tint, so it stays readable on light windows and wallpapers too
- notification banners come below the bar (it reserves no room, so GNOME would put them over the clock)
- the clock / notification menu gets the same glass cards (notifications, date, calendar, events, world clocks, weather)
- the menus that slide out of a quick settings tile (Wi-Fi networks, Bluetooth devices, sound, power mode, Vitals' sensors) become glass cards like macOS's Control Center: round rows with a light overlay under the pointer, each row's icon in a glass circle, the header's icon like its tile's
- context menus (the desktop's, the widgets', the app icons') get the same glass, keeping the accent colored highlight of macOS's context menus
- a screenshot's notification gets **Mark Up** (with Preview Hoeen installed): the screenshot opens in Preview ready to draw on, as macOS's screenshot thumbnail opens Markup (`screenshots.js`; the file is the newest PNG in the screenshots folder, saved moments before)
- dialogs (power off, restart, log out, passwords, ...) become a glass card like macOS's alerts, with the buttons as pills side by side and the action in the accent color
- like an intellihiding dock (Dash to Dock): the bar no longer reserves space, windows go underneath it, and it slides up as soon as a window reaches into it (maximized, dragged to the top or fullscreen). Pushing the pointer up against the top edge (like the hot corner, about 70 px within a second) slides it down in front of the window; just moving to a window's title bar or close button does not, so those stay usable; as soon as the pointer leaves it slides back up, unless one of its menus is open. While a window lies under the bar only the islands take clicks: the transparent gaps between them let clicks through to the window (title bar, window buttons, dragging). Sliding in and out uses Dash2Dock's motion (its exponential ease-out at its autohide speed, read live from Dash2Dock)
- bar and dock move in step in every situation (opening, closing, minimizing windows, switching workspaces, the overview): Dash2Dock only re-checks for windows over the dock on a 750 ms timer, so the extension asks it right away with Dash2Dock's own check, and the bar's slide is lengthened so both arrive at the same time although the dock travels further. After a window closes both wait 100 ms, because Dash2Dock fast-forwards its animation when an app quits (Dash2Dock's files stay untouched)
- the overview (Super key) still starts below the bar, so its search entry is not hidden behind the clock island
- the dock (Dock Hoeen, our fork of Dash2Dock; Dash2Dock itself works too, Dock Hoeen is taken when both are there) gets the inner glow and dark tint of the islands; its colors and macOS-like proportions (height about 1.3x the icon size, corner radius about a third of the height) come from these settings, Dock Hoeen's defaults (for Dash2Dock itself, set them with `P=/org/gnome/shell/extensions/dash2dock-lite`):

      P=/org/gnome/shell/extensions/dock-hoeen
      dconf write $P/background-color '(0.11, 0.11, 0.118, 0.72)'
      dconf write $P/blur-background false
      dconf write $P/border-thickness 0
      dconf write $P/border-radius 5.0        # 28 px
      dconf write $P/dock-padding 0.5
      dconf write $P/separator-color '(1.0, 1.0, 1.0, 0.3)'
      dconf write $P/customize-topbar false   # the glass bar styles the top bar itself

- the app grid of the overview is the collection of every app, like macOS's Launchpad: GNOME leaves the apps pinned
  to the dash (the dock) out of the grid and its folders and unpins an app dragged from the dock into the grid; here
  they stay in the grid and in their folders, the dock shows them once more; a folder with more than four apps shows
  the first nine as 3 × 3 on its tile, like macOS's (`appgrid.js`)
- the app folders in the overview (the folder tiles in the app grid and the opened folder) and its search (the field,
  and the bubbles of results other than apps: Settings' pages, files, Software's apps…) are glass in the dock's look:
  its tint and corner radius, read from the running dock whenever the overview opens (so they follow when the dock's
  color or radius is changed), with the same inner glow; lighter under the pointer and when clicked. The rules are
  made at run time (`folders.js`) into `$XDG_RUNTIME_DIR/glass-panel-hoeen/folders.css`

Blur my Shell's panel blur draws a dark backdrop behind the whole bar, so it is off in Blur Hoeen (our fork of it); with Blur my Shell itself turn it off (`dconf write /org/gnome/shell/extensions/blur-my-shell/panel/blur false`).

Install from this checkout:

    ./install.sh

(it links this checkout and enables the extension, in place of MacTahoe Glass Panel, its earlier name). Log out and
back in.
