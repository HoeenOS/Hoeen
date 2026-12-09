Reminders Hoeen
===============

Reminders for the Hoeen desktop, like macOS's Reminders, in the MacTahoe look (GTK 4, libadwaita). The reminders are
in the task lists of evolution-data-server: the same lists GNOME's other apps use, and those of online accounts when
there are some.

- **Smart lists** as colored tiles with their counts: Today (due today or overdue), Scheduled (with a date, by day),
  All (by list), Flagged, Completed. Below them **My Lists**, each with its color and count; **Add List** makes one on
  this computer, right-click renames, recolors or deletes one.
- A list shows its name big in its color. Each reminder has a round checkbox in the list's color, the title to type
  into right there, notes, the date (red when overdue), a symbol when it repeats, the flag, `!`/`!!`/`!!!` for its
  priority. The last row, **New Reminder**, adds one with Enter (and the next one); in Today it is due today, in
  Flagged flagged.
- The **ⓘ** of a reminder (on hovering it): title, notes, date and time, repeat (every day, weekdays, every week,
  every 2 weeks, every month, every year), priority, flag, list; Delete. Changes are kept when the popover closes.
- Ticking off a **repeating** reminder moves it on to its next date, like on macOS.
- Search at the top (Ctrl+F) finds reminders in every list. The menu at the top right shows the completed ones in the
  lists or deletes those of a list.

**Notifications**: when a reminder with a time is due, a notification with **Completed** and **Open** (one missed while
the computer slept still comes, up to 15 minutes late). `hoeen-reminders-service` sends them; it starts with the
session and also gives Widgets Hoeen's **Reminders** widget its reminders: a list (Today unless another is chosen in the
widget's right-click menu), its count, the reminders with a checkbox to tick them off; a click elsewhere opens the list
here. There can be several of the widget, each with its list.

Install (as your normal user; asks for your password):

    ./install.sh

then log out and back in once. Run from this checkout: `./hoeen-reminders` (with the schema compiled into a folder
named in `GSETTINGS_SCHEMA_DIR`). `hoeen-reminders --list today|scheduled|all|flagged|completed` opens a list,
`--new` a new reminder.

Keys: Ctrl+N new reminder, Ctrl+F search, Ctrl+W close, Ctrl+Q quit.

The flag is kept as `X-HOEEN-FLAGGED:TRUE` in the reminder (iCalendar has no flag); other apps keep it but don't show
it.

| File | What it does |
|---|---|
| `hoeen-reminders` | starts the app (from here or from `/usr/share/hoeen-reminders`) |
| `hoeen-reminders-service` | notifications when reminders are due, the widget's data (`io.github.rettungsreifen.Reminders.Service`) |
| `hoeenreminders/store.py` | lists and reminders from evolution-data-server, the smart lists, saving, ticking off, repeating |
| `hoeenreminders/main.py` | the application, the window, the sidebar |
| `hoeenreminders/listview.py` | a list with its reminders, adding |
| `hoeenreminders/editor.py` | a reminder's details |
