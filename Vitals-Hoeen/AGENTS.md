# Vitals — agent notes

GNOME Shell extension (`Vitals-Hoeen@rettungsreifen`, a fork of `Vitals@CoreCoding.com`) that polls hardware sensors asynchronously and shows them in the top bar. Runtime is GJS ES modules (Shell 45–50). Official getting-started and practices: [Creating an extension](https://gjs.guide/extensions/development/creating.html), [Anatomy](https://gjs.guide/extensions/overview/anatomy.html), [Imports](https://gjs.guide/extensions/overview/imports-and-modules.html), [Debugging](https://gjs.guide/extensions/development/debugging.html), [Best practices](https://gjs.guide/extensions/review-guidelines/best-practices.html).

## Layout

The install directory **must match** `metadata.json` `uuid`. User install: `~/.local/share/gnome-shell/extensions/Vitals-Hoeen@rettungsreifen/`.

Required: `metadata.json`, `extension.js`. This repo also uses `prefs.js`, `stylesheet.css`, `schemas/`, `locale/`, helpers, and icons.

Required metadata: `uuid`, `name`, `description`, `shell-version`, `url`. This project also sets `settings-schema`, `gettext-domain`, `version`, and `donations`. Do not invent a `version` bump for EGO; that site owns submission versioning.

## Dropdown (fork specific)

The panel button's menu is the shell's `QuickSettingsMenu` (2 columns), not a plain `PopupMenu`. `tiles.js` builds its parts with the shell's quick settings style classes so the theme (MacTahoe) styles them like its own quick settings:

- `ActionRow`: `quick-settings-system-item` row with round `icon-button`s.
- `SensorMeter`: `quick-slider` with a read-only `BarLevel`; fed the raw processor/memory group fraction.
- `SensorTile`: `QuickSettingsItem` laid out like `QuickMenuToggle`; subtitle = group value, `checked` = group has a pinned sensor. Sensor rows go into `tile.section` (a `PopupMenuSection` inside a scroll view whose max-height is fitted to the work area on open).

`stylesheet.css` only adds what the theme has no counterpart for (`vitals-*` classes).

## Gaming overlay (fork specific)

`overlay.js` (`GameOverlay`, created by `VitalsMenuButton`): top chrome card shown while the focused window is a game
(env of `/proc/<pid>/environ`: SteamAppId/SteamGameId/LUTRIS_GAME_UUID, or `steam_app_*` WM class; settings
`game-overlay`, `game-overlay-fullscreen`). FPS = `Meta.WindowActor::damaged` per second. While shown it watches its
sensors through `watchSensors()`, calls `setFastPolling(true)` (1 s timer and `nvidia-smi -l 1`) and disables
unredirect. GNOME 51's `addTopChrome()` has no `affectsInputRegion` parameter (throws); the card is simply not
reactive.

## Quitting games (fork specific)

`games.js` (`GameReaper`, created next to the overlay): while `game-quit-on-close` is on it tracks normal windows whose
process has a game variable (`SteamGameId`, `SteamAppId`, `LUTRIS_GAME_UUID`, value not 0). When the last window of a
game is unmanaged and none comes back within 20 s, every `/proc` process with that exact `NAME=value` (except comm
`steam`/`steamwebhelper`) gets SIGTERM, survivors SIGKILL 5 s later (via `kill`). Tested with a fake game in the
headless test shell (child killed, a process named steam with the same variable kept).

## Device batteries (fork specific)

`Sensors._queryDeviceBatteries()` (from `_queryBattery`, only while the menu is open or a `_battery_*` key is wanted):
UPower devices over the system bus (not line power, not the computer's own battery = `PowerSupply`), one `battery`
row per device labelled by its model, plus `<model> Time Left` from Hardware Hoeen's
`io.github.rettungsreifen.Batteries1.GetEstimates` (seconds, -1 = still estimating). Rows of devices that went away
are sent as `disabled` (grayed); only rows that were shown before, else a new row would format "disabled". The
group value is the lowest level when the sysfs battery read failed (`_systemBattery === false`).

## ES modules (GNOME 45+)

- `extension.js` default-exports a subclass of `Extension` with `enable()` / `disable()`.
- `prefs.js` default-exports a subclass of `ExtensionPreferences`.
- Platform libs: `import St from 'gi://St'` (prefs: pin GTK 4, e.g. `gi://Gtk?version=4.0`).
- Shell modules: `resource:///org/gnome/shell/...` in the shell process; prefs use `resource:///org/gnome/Shell/Extensions/js/...`.
- Local files: relative paths (`./sensors.js`). No `imports.` / `this.imports`.

Shared helpers must not import `St`/`Clutter` **and** `Gtk`/`Adw`/`Gdk`. Shell and prefs are different processes.

## Lifecycle

Constructor runs once on load. Do not create GObjects, connect signals, add timeouts, or change the Shell there.

- `enable()`: build UI, connect, add sources, `Main.panel.addToStatusArea(...)`.
- `disable()`: undo **everything** from `enable()`. Destroy widgets, disconnect, remove sources even if they would later return `SOURCE_REMOVE`, then null references. Screen lock also calls `disable()`. This is the usual EGO rejection reason.

Keep `enable()` / `disable()` next to each other and small. Timeout create/remove stay adjacent; do not wrap `destroy()` / `GLib.Source.remove()` in try/catch.

## Process split

| File | Process | Toolkit |
|---|---|---|
| `extension.js` and shell modules | `gnome-shell` | Clutter / St |
| `prefs.js` | separate GTK app | GTK 4 / Adwaita |

A crash in the shell process can take down the desktop. Prefer async I/O (this project’s design). Do not block the main loop.

`stylesheet.css` applies only to Shell UI, not prefs.

Settings: schema id lives in metadata; entry points use `this.getSettings()` with no argument.

## Testing

GJS caches loaded modules. **Code changes require a new gnome-shell process**, not just disable/enable.

- Wayland: `dbus-run-session gnome-shell --devkit --wayland` (GNOME 49+; needs `mutter-devkit`). GNOME 48 and earlier: `--nested --wayland`. Then `gnome-extensions enable Vitals-Hoeen@rettungsreifen` inside that session.
- X11: Alt+F2 → `restart`, then enable. Wayland sessions cannot restart in-place; log out.
- Logs: `journalctl -f -o cat /usr/bin/gnome-shell`. Use `console.debug` / `warn` / `error`; keep volume low (journal is system-wide). `SHELL_DEBUG=backtrace-warnings` adds JS stacks. Looking Glass: Alt+F2 → `lg`.

Local clone: compile schemas after schema edits (`glib-compile-schemas --strict schemas/`). See README for develop-branch install.

## Code in this repo

- Do not poll or format on the main thread; keep `Gio.File.load_contents_async` / subprocess patterns.
- Gettext: `_()` from the Extension/prefs import, domain `vitals`.
- GObject subclasses: `GObject.registerClass` + unique `GTypeName`.
- Icons: `St.Icon` / `Gtk.Image`, not emoji.
- Line length: stay under ~200 characters (EGO review UI).
