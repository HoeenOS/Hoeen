Clock Hoeen
===========

Clock for the Hoeen desktop, like macOS's Clock, in the MacTahoe look (GTK 4, libadwaita):

- **World Clock**: the time in other cities as analog clocks, white by day and black by night like an iPhone's, with
  the day and the hours against here ("Tomorrow, +9 h") and the time. The computer's own time zone comes first. **+**
  searches the world's cities (libgweather's list, in the system's language, accents don't matter: "Sao Paulo" finds
  São Paulo); a city's × or its
  right-click menu removes it, the menu also moves it.
- **Alarms**: a list like an iPhone's (the time big, the label and the days below, a switch). An alarm rings once or
  on chosen weekdays (Weekdays, Weekends, Every Day …); Snooze waits 9 minutes (adjustable). A one-time alarm turns
  itself off when it has rung. The next alarm and how long until it are on top.
- **Stopwatch**: the time big, round Lap/Reset and Start/Stop buttons, the laps below (the fastest green, the slowest
  red). It keeps running while the app is closed.
- **Timer**: hours, minutes and seconds to set, the usual and the last lengths one click away; while it runs, a ring
  with the time left and when it ends.

The alarms and the timer ring from **Widgets Hoeen** in GNOME Shell, so they ring while the app is closed too: a
notification that stays (also through Do Not Disturb) with Snooze and Stop, and the alarm sound again and again, at most
ten minutes. An alarm missed while the computer slept still rings when it wakes up, up to 15 minutes late. When Widgets
Hoeen is off, the app says so and offers to turn it on.

Widgets Hoeen's **Clock**, **Timer**, **Alarms** and **World Clock** widgets belong to it: the timer is the same in the
widget and in the app, the Alarms widget switches alarms on and off, the World Clock widget shows the app's cities, and
a click on one of them opens the app on its page.

Install (as your normal user; asks for your password):

    ./install.sh

then log out and back in once (GNOME Shell finds the Clock's settings when it starts). A timer running in the Timer
widget from before goes on in the Clock.

Run from this checkout without installing: `./hoeen-clock` (with the schema compiled into a folder named in
`GSETTINGS_SCHEMA_DIR`). `hoeen-clock --page world|alarms|stopwatch|timer` opens a page; the launcher's right-click
menu has them too.

Keys: Ctrl+N a city or an alarm (on their pages), Alt+1 … Alt+4 the pages, Ctrl+W close, Ctrl+Q quit.

| File | What it does |
|---|---|
| `hoeen-clock` | starts the app (from here or from `/usr/share/hoeen-clock`) |
| `hoeenclock/main.py` | the application and its window, the pages' switcher (at the bottom when narrow) |
| `hoeenclock/store.py` | the settings (shared with Widgets Hoeen), times in the system's format, alarms' next ring, the locale's first weekday |
| `hoeenclock/world.py` | world clocks, the city search |
| `hoeenclock/alarms.py` | alarms and their editor |
| `hoeenclock/stopwatch.py`, `hoeenclock/timer.py` | the stopwatch and the timer |
| `hoeenclock/face.py` | the drawn clock face and the timer's ring |
| `data/io.github.rettungsreifen.Clock.gschema.xml` | the settings: world clocks, alarms (JSON), timer, stopwatch |
