Calendar Hoeen
==============

Calendar for the Hoeen desktop, like macOS's Calendar, in the MacTahoe look (GTK 4, libadwaita). It shows the
calendars of evolution-data-server: the same ones GNOME Shell's top bar shows (On This Computer, Birthdays &
Anniversaries from the contacts, and those of online accounts when there are some).

- **Day, Week, Month, Year** at the top, back / **Today** / on at the right, the month and year big above.
  - Month: the day's number at the top right (today in a red circle), whole-day events as colored bars joined across
    the days, the others with a dot in their calendar's color and their time; "3 more" opens that day.
  - Week and Day: the days with their dates (today in red), whole-day events as bars across them, below the hours
    with the events as blocks (side by side where they overlap) and a red line for now.
  - Year: twelve months, today in red, a dot under days with events; a click on a month's name opens it.
- A click on an event shows what it is (calendar, when, place, repeating, reminder, notes) with **Edit** and
  **Delete**; a double-click opens the editor. A double-click on an empty day (or hour) makes a new event there; **+**
  or Ctrl+N too.
- The editor: title, location, all-day, start and end (moving the start moves the end along), Repeat (every day,
  week, 2 weeks, month, year; other rules made elsewhere are kept), an alert (at the time, 5 minutes … 2 days before;
  GNOME's reminders show it), the calendar, notes. For a repeating event it asks whether only this one changes or all
  of them (also for deleting).
- The sidebar: the calendars by account, each with a checkbox in its color to show or hide it; right-click for Show
  Only This Calendar, Rename, Color, Use for New Events, Delete. **New Calendar** makes one on this computer. The small
  month below goes to a day. F9 or the button at the top left shows or hides the sidebar.
- `.ics` files open in it and their events go into a chosen calendar. It is the app for calendar files (and for the
  top bar's calendar); GNOME Calendar stays installed, its launcher hidden.

Widgets Hoeen's **Calendar** widget belongs to it: medium and large show what comes next, large a dot under days with
events; a click on a day opens that day here. The events come from `hoeen-calendar-events`, a small service D-Bus
starts when the widget asks (GNOME Shell keeps calendars out of its own process); calendars hidden here are left out
there too.

Install (as your normal user; asks for your password):

    ./install.sh

then log out and back in once. Run from this checkout without installing: `./hoeen-calendar` (with the schema compiled
into a folder named in `GSETTINGS_SCHEMA_DIR`). `hoeen-calendar --date 2026-10-21 --view day` opens a day,
`--new-event` a new event.

Keys: Ctrl+N new event, Ctrl+T today, Ctrl+← / Ctrl+→ or Page Up / Page Down back and on, Ctrl+1 … Ctrl+4 the views,
F9 the sidebar.

It is written in Python: GJS crashes on quitting once it has used evolution-data-server (a crash report every time
the app closes).

| File | What it does |
|---|---|
| `hoeen-calendar` | starts the app (from here or from `/usr/share/hoeen-calendar`) |
| `hoeen-calendar-events` | the events service for the Calendar widget (`io.github.rettungsreifen.CalendarEvents`) |
| `hoeencalendar/store.py` | calendars and events from evolution-data-server: occurrences, new, changed (one or all), deleted, importing |
| `hoeencalendar/main.py` | the application and its window |
| `hoeencalendar/month.py`, `week.py`, `year.py` | the views (drawn), the small month |
| `hoeencalendar/editor.py` | an event's details and the editor |
| `hoeencalendar/sidebar.py` | the calendars and the small month |
| `hoeencalendar/common.py` | drawing, colors for dark and light, times, the locale's first weekday |
