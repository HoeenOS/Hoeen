Widgets Hoeen
=============

GNOME Shell 51 extension with macOS-like desktop widgets and a Dynamic Island, in the glass look of Glass Panel Hoeen (and of the
MacTahoe theme). After login the desktop shows, not the overview GNOME starts in (the Super key opens it as always):

- **Widgets** on the desktop, above the wallpaper and below the windows, in macOS sizes (small 164 × 164, medium 344 × 164, large 344 × 344):
  - Weather (small, medium, large): place, temperature, condition, high and low; medium adds the next six hours, large also the next five days with
    their range. From [Open-Meteo](https://open-meteo.com) (free, no account; updated every 15 minutes). A click opens Weather Hoeen on the
    place; without a place of its own it shows Weather Hoeen's first.
  - Clock (small, large): an analog face with a second hand. A click opens Clock Hoeen.
  - Calendar (small, medium, large): the month with today marked; medium shows today and what comes next next to it,
    large the month with a dot under days with events and the next events below (from Calendar Hoeen; calendars hidden
    there are left out). A click on a day opens that day in Calendar Hoeen, elsewhere today.
  - Now Playing (small, medium, large): cover, title, artist, progress and controls of the music playing (any MPRIS player: Spotify, browsers …).
  - Timer (small, medium): a ring with the time left; −/+ a minute, start, pause, reset; scrolling on the ring changes the time too. Medium adds
    one-click lengths (1 to 30 minutes). With Clock Hoeen installed it is the Clock's timer (the same in both); a click opens its Timer.
  - Alarms (small, medium, large): Clock Hoeen's alarms: small the next one big with how long until it, medium and large a list; each with a
    switch to turn it on or off. A click opens the Clock's alarms.
  - World Clock (small, medium, large): Clock Hoeen's cities as analog faces, white by day and black by night: small the first, medium four in a
    row, large a list with their time. Without cities, the time here. A click opens the Clock's world clocks.
  - Reminders (small, medium, large, as many as wanted): a list of Reminders Hoeen (Today, or another chosen in its right-click menu) with its
    count and the reminders, each with a round checkbox to tick it off; overdue ones red. A click elsewhere opens the list in the app.
  - Notes (small, medium, large): Notes Hoeen's newest note (a pinned one first) under its folder's name in Notes'
    yellow, with its checklist's circles (ticked ones filled and struck through); large lists the notes. A click opens
    the note in Notes. It reads Notes' file and follows every save.
  - Vitals (small, medium, large, as many as wanted): any sensors of the Vitals Hoeen extension (processor, memory, graphics card,
    temperatures, fans, voltages, network, storage, system …) as rings, bars, a list, graphs of the last minutes or big numbers. Right-click
    one to choose its style and, by group, its sensors. Each group has its color; a value past one of Vitals' thresholds takes Vitals' color.
    Vitals reads the sensors (once, for its panel and the widgets alike); the widget shows a hint while Vitals is off.
  - Batteries (small, medium, large): everything connected that has a battery (mouse, keyboard, controller, headphones, a laptop's own
    battery …) as rings around the device's symbol with the level below, like macOS's: small 2 × 2 (one device: one big ring), medium four in a
    row with their names, large a list with the names and earbuds' left, right and case batteries. Green with a bolt while charging, red at
    20 % and below.
- Every monitor's desktop is a grid of cells about the size of a small widget, the same 32 px from all four sides: from the top bar's
  islands and from Dash2Dock's dock (where it rests, also while it is hidden) where they are, from the monitor's edges elsewhere (10 × 5 on
  1920 × 1080 with the bar and the dock; the cells stretch a little to fill the space). The grid follows when the dock changes its size.
  Drag a widget to move it, also to another monitor; the outline of where it will land glides after it from cell to cell, it snaps to the
  cells, and when they are taken it goes to the nearest free ones. Right-click a widget to change its size or remove it.
- **The desktop folder on the desktop**, as desktops always had it: what is in `~/Desktop` (XDG's desktop folder,
  Schreibtisch in German) shows on the desktop, and what is saved there (in Files, by a browser, in a terminal) or
  made there with **New ▸ Folder / Text Document** shows up at once. Apps go there as launchers (`.desktop` files,
  like Windows' shortcuts): **Add to Desktop** in an app's right-click menu (in the app grid of the overview and in
  the dock), **Add App Icon…** in the desktop's menu (a list of every app with a search field; the icon goes where the
  desktop was right-clicked), or an app dragged from the dock onto the desktop (it stays in the dock); Files shows
  them with the app's icon and name too. Pictures, PDFs and videos show thumbnails. The icons fill the desktop from
  the top right like macOS's, on the widgets' grid: each cell holds one (Large Icons), 2 × 2 (Medium) or 3 × 3
  (Small), with the same gap as between the widgets, so beside a widget and at the edges the icons keep the widgets'
  distances; the icon grows as large as its place allows (a widget moved onto them pushes them to the nearest free
  place; they come back when it goes). A click selects an icon, dragging moves it (onto a taken place: the nearest
  free one; onto a folder: into it), a double click opens it (as fast as the mouse's double-click setting); its right
  click offers Open, Open With, Show in Files, Rename…, Move to Trash, for apps New Window, Pin to Dash or Unpin from
  Dash, Remove from Desktop. Several are selected as on Windows' desktop: a drag over the empty desktop draws a box
  (see-through with a light edge and round corners, the same box Files draws) and selects the icons it touches (with Ctrl: besides those selected), Ctrl+click adds or takes away one; they move
  together (onto a folder: all into it), their menu has Open, Show in Files and Move to Trash for all, and while no
  window has the keyboard Delete moves them to the trash, Enter opens them, F2 renames one, Ctrl+A selects all,
  Escape none. A password vault (a KeePass file, also inside a folder) goes to the trash only after Passwords asked
  (twice, and for its password when its setting says so), as in Files. A long name is cut short like in the app grid; the selected icon shows it in full on the
  accent color, the one under the pointer too. Launchers made here are trusted (`metadata::trusted` and executable, as
  GNOME's desktops mark them); any other one (downloaded, made by another program) shows dimmed and asks first,
  showing the command it runs (**Allow and Open**, or **Allow Launching** in its menu). A launcher named like an
  installed app (`firefox.desktop`, Steam's `steam.desktop`) opens that app. The places are kept in the
  `desktop-icons` setting, by file name; a file renamed keeps its place. The first version's app icons
  (`desktop-apps`) become launchers in the folder, in their places.
- **The desktop's right-click menu** is like Windows': **View** (Large, Medium or Small Icons, Show Desktop Icons),
  **Sort By** (Name, Size, Item Type, Date Modified: the icons in that order from the top right), **Refresh**, **New
  ▸** (Folder, Text Document: named first, then made where the desktop was right-clicked), **Add App Icon…**, **Edit
  Widgets…**, **Display Settings**, **Personalize** (the wallpaper and the look), **Open in Files** and **Open in
  Terminal** (the desktop folder). GNOME's own items are only hidden while the extension runs.
- **Edit Widgets…** (right-click the desktop, next to Change Background…, or right-click a widget) brings the desktop in front of the windows like
  on macOS: the grid shows, every widget gets a remove button and a handle on its corner to drag it bigger or smaller, and the gallery at the
  bottom adds widgets. Done, Escape or a click on the empty desktop ends it.
- While a window is focused the widgets turn paler, like on macOS; a click on the empty desktop brings the colors back.
- **Dynamic Island**: while music plays or a timer runs, the top bar's clock island turns black and grows, with the cover or a timer symbol on the left and moving bars (drawn, with round ends) or the time left on the right. A click on it opens a card with the controls; it closes again shortly after the pointer leaves it. It also tells, for a few seconds, over what it shows otherwise:
  - **Air Share** (Air Share Hoeen): a phone that wants to send something (its name; the card opens by itself with what it sends, the PIN and Decline / Accept), how far a transfer got, and what arrived (a photo's preview).
  - **Charging**: a device that starts charging, with its level in green.
  - **Low battery**: a device that falls below 20 %, its name and level in red (once, until it was charged again).
  - **Headphones that connect**: their symbol and level, and a card like an iPhone's with the left, right and case batteries (charging green, low red), from Hardware Hoeen's battery service; for headphones it cannot read, the one level Bluetooth tells. A card that opened by itself shows only that; a click on the island shows everything (the headphones for a minute after they connected).
- **Battery bubble**: a glass bubble of its own beside the top bar's left island with the battery of every connected device (mouse,
  keyboard, controller, headphones …): its symbol and level, green with a bolt while charging, red at 20 % and below; earbuds show their
  lower bud. A click opens a card with each device's name and level, for earbuds also left, right and case. It is only there while
  something with a battery is connected (a laptop's own battery is in the bar already), slides away with the bar and hides for fullscreen
  windows. It can be turned off in the settings. Mice that UPower takes for keyboards (Logitech's Lightspeed mice, the PRO X Superlight
  calls itself "PRO X Wireless") are shown as mice.
- A running timer keeps going through the lock screen, logging out and restarts. When it ends there is a notification and the alarm sound.
- **Alarms** of Clock Hoeen ring from here, so also while the Clock is closed: a notification that stays (also through Do Not Disturb) with
  Snooze and Stop, and the alarm sound again and again until one is chosen, at most ten minutes. An alarm missed while the computer slept still
  rings when it wakes, up to 15 minutes late; a one-time alarm turns itself off when it has rung.
- A click on a widget (not on its buttons, not while editing) opens the app it belongs to, like on macOS.

The island lives in the top bar, so with Glass Panel Hoeen it slides away together with the bar when a window covers it.

Install from this checkout:

    ./install.sh

Then log out and back in. In the settings (the gear in the widget gallery, or `gnome-extensions prefs widgets-hoeen@rettungsreifen`) choose the
weather's place, which widgets to show and whether the Dynamic Island and the battery bubble are on; *Restore the Default Widgets* brings
back the first arrangement. With Hardware Hoeen's GNOME
Settings the settings are its Widgets page (`gnome-control-center widgets`), and both open that instead of the extension's own window.

Where the widgets are is kept per monitor connector (DP-1, HDMI-2 …), so they stay on their monitor when the monitors are rearranged. A widget
whose monitor is gone shows on the main monitor until it is back.

Files:

| File | What it does |
|---|---|
| `extension.js` | enable/disable, the timer notification |
| `models.js` | timer (end time kept in the settings, Clock Hoeen's when it is there), music (the shell's own MPRIS player list), weather (Open-Meteo; Weather Hoeen's first place as a fallback), Vitals' sensors, batteries (UPower, Hardware Hoeen's battery service for earbuds' parts), Clock Hoeen's alarms (when they are due), Calendar Hoeen's events (its events service), Reminders Hoeen's reminders (its service), Notes Hoeen's notes (its file, watched) |
| `layout.js` | the grid's sizes and the saved layout, shared by the shell and the settings window |
| `widgets.js` | the widget cards, each in its sizes |
| `desktop.js` | the layer on the desktop, the grid, moving and resizing, the menus, editing, paler colors while a window is focused |
| `gallery.js` | the widget gallery while editing |
| `island.js` | the Dynamic Island and its card |
| `ringing.js` | Clock Hoeen's alarms ringing: the notification with Snooze and Stop, the sound |
| `battery-island.js` | the battery bubble beside the top bar's left island and its card |
| `activities.js` | what the island tells of besides music and the timer: Air Share transfers, charging and low batteries (UPower), headphones (BlueZ, Hardware Hoeen's battery service) |
| `cover.js` | album covers from the web, cached in `~/.cache/hoeen-widgets/covers` (at most 40) |
| `prefs.js` | settings window |

Installing replaces MacTahoe Widgets, this extension's earlier name: its link goes and its settings (the widgets and
their places, the weather's place, the timer) carry over.
