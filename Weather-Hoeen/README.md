Weather Hoeen
=============

Weather for the Hoeen desktop, like Apple's Weather, in the MacTahoe look (GTK 4, libadwaita). The data comes from
[Open-Meteo](https://open-meteo.com) (free, without an account, for non-commercial use), like the Weather widget's.

- Over a sky in the weather's colors (clear, cloudy, rain, snow, storm, fog; by day and by night): the place, the
  temperature big, what it is like, the day's high and low.
- **The next 24 hours** with a sentence on what comes ("Rain expected around 15:00."), each hour's symbol, chance of
  rain and temperature; sunrise and sunset in between.
- **Ten days**, each with its symbol, chance of rain, low and high, and a bar of its range within the ten days, colored
  from cold blue to hot red; today's with a dot for now.
- **Tiles**: air quality (European index, PM2.5), UV index (and until when to use sun protection), sunrise or sunset
  with the sun's path, wind (a compass, speed, gusts), precipitation (last and next 24 hours), feels like, humidity
  (dew point), visibility, air pressure (gauge, rising or falling), the moon (phase, how much is lit, the next full
  moon).
- **Places** in the sidebar as cards in their sky's colors, with their local time, weather and temperatures. The search
  at the top finds cities worldwide; a found place shows first, **Add** keeps it. Right-click a card to move or remove
  it.
- Units in the menu (°C/°F, km/h, m/s, mph, knots, mm/inches). Every place is renewed every 15 minutes while the app is
  open; what was read last shows at once on the next start, also offline (`~/.cache/hoeen-weather`).

The first start takes the Weather widget's place. The widget opens the app on its place; a widget without a place of
its own shows the app's first place.

Install (as your normal user; asks for your password):

    ./install.sh

Run from this checkout: `./hoeen-weather` (with the schema compiled into a folder named in `GSETTINGS_SCHEMA_DIR`).
`hoeen-weather --name Tokyo --latitude 35.69 --longitude 139.69` shows a place.

Keys: Ctrl+F search, Ctrl+R or F5 renew, Ctrl+W close, Ctrl+Q quit.

| File | What it does |
|---|---|
| `hoeen-weather` | starts the app (from here or from `/usr/share/hoeen-weather`) |
| `hoeenweather/forecast.py` | Open-Meteo: the forecast, air quality, place search, the cache; weather codes, the moon |
| `hoeenweather/page.py` | one place's weather: header, hours, ten days, tiles |
| `hoeenweather/draw.py` | the drawn parts: temperature bars, scales, sun path, compass, gauge, moon |
| `hoeenweather/main.py` | the application, the window, the places |
