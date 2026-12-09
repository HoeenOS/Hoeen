"""One place's weather, like Apple's Weather: over a sky in the weather's colors, the place, the temperature big,
what it is like, the day's high and low; the next 24 hours (with sunrise and sunset), ten days with their range, and
tiles: air quality, UV index, sunrise and sunset, wind, precipitation, feels like, humidity, visibility, pressure,
the moon."""

from gi.repository import Adw, GLib, GObject, Gtk, Pango

from . import draw
from . import forecast as fc

WIND_UNITS = {'kmh': 'km/h', 'ms': 'm/s', 'mph': 'mph', 'kn': 'kn'}
SKIES = ['clear-day', 'clear-night', 'cloudy-day', 'cloudy-night', 'rain-day', 'rain-night', 'snow-day', 'snow-night',
         'storm-day', 'storm-night', 'fog-day', 'fog-night']


def degrees(value):
    return f'{round(value)}°' if value is not None else '–'


def label(text, css=None, **kwargs):
    widget = Gtk.Label(label=text, **kwargs)
    for name in (css or '').split():
        widget.add_css_class(name)
    return widget


def icon(name, tone, size=None):
    image = Gtk.Image(icon_name=name)
    image.add_css_class(f'tone-{tone}')
    if size:
        image.set_pixel_size(size)
    return image


def set_sky(widget, sky):
    for name in SKIES:
        widget.remove_css_class(f'sky-{name}')
    widget.add_css_class(f'sky-{sky}')


class Card(Gtk.Box):
    """A glass card with a small title (an icon and capitals)."""

    def __init__(self, icon_name, title, tile=False):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.add_css_class('weather-card')
        if tile:
            self.add_css_class('weather-tile')
        header = Gtk.Box(spacing=6)
        header.add_css_class('card-header')
        header.append(Gtk.Image(icon_name=icon_name))
        header.append(label(title.upper(), xalign=0, ellipsize=Pango.EllipsizeMode.END))
        self.append(header)


class WeatherPage(Gtk.ScrolledWindow):
    # ten days beside the tiles when there is room (set by the window's breakpoint)
    wide = GObject.Property(type=bool, default=True)

    def __init__(self):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, hexpand=True)
        self.connect('notify::wide', lambda *_: self.set_wide(self.wide))
        self.add_css_class('weather-page')
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=56, margin_bottom=28,
                           margin_start=20, margin_end=20)
        clamp = Adw.Clamp(maximum_size=820, tightening_threshold=600)
        clamp.set_child(self.box)
        self.set_child(clamp)
        set_sky(self, 'clear-day')

    def _clear(self):
        while child := self.box.get_first_child():
            self.box.remove(child)

    def show_message(self, place, title, text, sky='cloudy-day', spinner=False):
        self._shown = None
        self.get_vadjustment().set_value(0)
        self._clear()
        set_sky(self, sky)
        if place:
            self.box.append(label(place['name'], 'place-name'))
        if spinner:
            self.box.append(Adw.Spinner(width_request=32, height_request=32, margin_top=40))
        self.box.append(label(title, 'message-title', margin_top=24, wrap=True, justify=Gtk.Justification.CENTER))
        if text:
            self.box.append(label(text, 'message-text', wrap=True, justify=Gtk.Justification.CENTER))

    def show(self, forecast, units):
        # another place starts at the top; the same one (renewed) stays where it is
        key = fc.place_key(forecast.place)
        if key != getattr(self, '_shown', None):
            self.get_vadjustment().set_value(0)
        self._shown = key
        self._clear()
        self.units = units
        self.celsius = units.get('temperature', 'celsius') == 'celsius'
        f = forecast
        cond = f.condition()
        set_sky(self, cond['sky'])
        today = f.today()

        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, halign=Gtk.Align.CENTER)
        header.add_css_class('weather-header')
        header.append(label(f.place['name'], 'place-name', ellipsize=Pango.EllipsizeMode.END, max_width_chars=30))
        header.append(label(degrees(f.current['temperature_2m']), 'big-temperature'))
        header.append(label(cond['text'], 'condition'))
        header.append(label(f'H:{degrees(today["temperature_2m_max"])}  L:{degrees(today["temperature_2m_min"])}',
                            'high-low'))
        self.box.append(header)

        self.box.append(self._hourly(f))

        lower = Gtk.Box(spacing=14)
        self.lower = lower
        lower.append(self._days(f))
        tiles = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, min_children_per_line=2,
                            max_children_per_line=3, column_spacing=14, row_spacing=14, valign=Gtk.Align.START,
                            hexpand=True)
        for tile in self._tiles(f):
            tiles.append(tile)
            tile.get_parent().set_focusable(False)
        lower.append(tiles)
        self.box.append(lower)
        self.set_wide(self.wide)

        when = f.local(f.fetched)
        source = Gtk.LinkButton(uri='https://open-meteo.com/', label='Weather data by Open-Meteo.com')
        source.add_css_class('source')
        self.box.append(label(f'Updated {when.format("%H:%M")} (time there)', 'updated', margin_top=6))
        self.box.append(source)

    def set_wide(self, wide):
        """Ten days beside the tiles when there is room, above them otherwise."""
        if hasattr(self, 'lower'):
            self.lower.set_orientation(Gtk.Orientation.HORIZONTAL if wide else Gtk.Orientation.VERTICAL)

    # ---------- the next hours ----------

    def _hourly(self, f):
        card = Card('weather-hourly-symbolic', f.summary())
        card.get_first_child().add_css_class('summary')
        card.get_first_child().get_last_child().set_wrap(True)
        card.get_first_child().get_last_child().set_label(f.summary())
        card.append(Gtk.Separator())
        row = Gtk.Box(spacing=4)
        hours = f.next_hours(25)
        events = []
        if hours:
            first, last = hours[0]['time'], hours[-1]['time']
            for day in f.days:
                for key, name, icon_name in (('sunrise', 'Sunrise', 'daytime-sunrise-symbolic'),
                                             ('sunset', 'Sunset', 'daytime-sunset-symbolic')):
                    if day[key] and first < day[key] < last:
                        events.append((day[key], name, icon_name))
        columns = [(h['time'], h) for h in hours] + [(t, (name, icon_name)) for t, name, icon_name in events]
        columns.sort(key=lambda c: c[0])
        for i, (time, what) in enumerate(columns):
            column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, width_request=54)
            column.add_css_class('hour')
            local = f.local(time)
            if isinstance(what, dict):
                cond = fc.condition(what['weather_code'], bool(what['is_day']))
                column.append(label('Now' if i == 0 else local.format('%H'), 'hour-time'))
                column.append(icon(cond['icon'], cond['tone'], 24))
                chance = what['precipitation_probability'] or 0
                column.append(label(f'{chance}%' if chance >= 20 else ' ', 'chance'))
                column.append(label(degrees(what['temperature_2m']), 'hour-temperature'))
            else:
                name, icon_name = what
                column.append(label(local.format('%H:%M'), 'hour-time'))
                column.append(icon(icon_name, 'sun', 24))
                column.append(label(' ', 'chance'))
                column.append(label(name, 'hour-temperature'))
            row.append(column)
        scroller = Gtk.ScrolledWindow(vscrollbar_policy=Gtk.PolicyType.NEVER, hscrollbar_policy=Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(row)
        card.append(scroller)
        return card

    # ---------- ten days ----------

    def _days(self, f):
        card = Card('x-office-calendar-symbolic', '10-Day Forecast')
        card.set_size_request(330, -1)
        card.set_valign(Gtk.Align.START)
        days = f.coming_days(10)
        overall_low = min(d['temperature_2m_min'] for d in days)
        overall_high = max(d['temperature_2m_max'] for d in days)
        grid = Gtk.Grid(column_spacing=10, row_spacing=0)
        for i, day in enumerate(days):
            if i:
                separator = Gtk.Separator(margin_top=2, margin_bottom=2)
                grid.attach(separator, 0, i * 2 - 1, 5, 1)
            local = f.local(day['time'] + 43200)
            name = 'Today' if i == 0 else local.format('%a')
            grid.attach(label(name, 'day-name', xalign=0, width_chars=6), 0, i * 2, 1, 1)
            cond = fc.condition(day['weather_code'])
            symbol = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, width_request=34)
            symbol.append(icon(cond['icon'], cond['tone'], 22))
            chance = day['precipitation_probability_max'] or 0
            if chance >= 30:
                symbol.append(label(f'{chance}%', 'chance small'))
            grid.attach(symbol, 1, i * 2, 1, 1)
            grid.attach(label(degrees(day['temperature_2m_min']), 'day-low', xalign=1, width_chars=4), 2, i * 2, 1, 1)
            now = f.current['temperature_2m'] if i == 0 else None
            grid.attach(draw.temperature_bar(day['temperature_2m_min'], day['temperature_2m_max'], overall_low,
                                             overall_high, self.celsius, now), 3, i * 2, 1, 1)
            grid.attach(label(degrees(day['temperature_2m_max']), 'day-high', xalign=1, width_chars=4), 4, i * 2, 1, 1)
        for child in [grid.get_child_at(0, r) for r in range(0, 20, 2)]:
            if child:
                child.set_margin_top(9)
                child.set_margin_bottom(9)
        card.append(grid)
        return card

    # ---------- tiles ----------

    def _tile(self, icon_name, title, value, text, extra=None, value_css='tile-value'):
        card = Card(icon_name, title, tile=True)
        if value is not None:
            card.append(label(value, value_css, xalign=0))
        if extra is not None:
            card.append(extra)
        spacer = Gtk.Box(vexpand=True)
        card.append(spacer)
        if text:
            card.append(label(text, 'tile-text', xalign=0, wrap=True, lines=3, ellipsize=Pango.EllipsizeMode.END))
        return card

    def _tiles(self, f):
        c = f.current
        tiles = []
        now = GLib.get_real_time() // 1_000_000

        # air quality (European index)
        aqi = f.air.get('european_aqi')
        if aqi is not None:
            levels = [(20, 'Good'), (40, 'Fair'), (60, 'Moderate'), (80, 'Poor'), (100, 'Very Poor')]
            level = next((name for top, name in levels if aqi <= top), 'Extremely Poor')
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            box.append(label(level, 'tile-sub', xalign=0))
            box.append(draw.scale_bar(draw.AQI_STOPS, min(aqi, 120), 120))
            pm = f.air.get('pm2_5')
            tiles.append(self._tile('weather-fog-symbolic', 'Air Quality', str(round(aqi)),
                                    f'PM2.5 {pm:.0f} µg/m³ (European index)' if pm is not None else None, box))

        # UV index
        uv = c.get('uv_index') or 0
        levels = [(2, 'Low'), (5, 'Moderate'), (7, 'High'), (10, 'Very High')]
        level = next((name for top, name in levels if uv < top + 1), 'Extreme')
        protect = [h for h in f.hours if now <= h['time'] < f.today()['time'] + 86400 and (h['uv_index'] or 0) >= 3]
        if protect:
            text = f'Use sun protection until {f.local(protect[-1]["time"] + 3600).format("%H:%M")}.'
        else:
            text = 'Low for the rest of the day.'
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.append(label(level, 'tile-sub', xalign=0))
        box.append(draw.scale_bar(draw.UV_STOPS, min(uv, 11), 11))
        tiles.append(self._tile('weather-clear-symbolic', 'UV Index', str(round(uv)), text, box))

        # sunrise and sunset: whichever comes next
        today = f.today()
        coming = sorted((t, k) for d in f.days for k, t in (('sunrise', d['sunrise']), ('sunset', d['sunset']))
                        if t and t > now)
        if coming:
            next_time, kind = coming[0]
            progress = (now - today['sunrise']) / max(1, today['sunset'] - today['sunrise']) \
                if today['sunrise'] and today['sunset'] else 0.5
            if now < today['sunrise']:
                progress = -0.2
            elif now > today['sunset']:
                progress = 1.2
            other = next((t for t, k in coming if k != kind), None)
            other_text = f'{"Sunset" if kind == "sunrise" else "Sunrise"}: {f.local(other).format("%H:%M")}' \
                if other else None
            tiles.append(self._tile('daytime-sunset-symbolic' if kind == 'sunset' else 'daytime-sunrise-symbolic',
                                    'Sunset' if kind == 'sunset' else 'Sunrise', f.local(next_time).format('%H:%M'),
                                    other_text, draw.sun_path(progress)))

        # wind
        unit = WIND_UNITS.get(self.units.get('wind', 'kmh'), 'km/h')
        speed = c.get('wind_speed_10m') or 0
        gusts = c.get('wind_gusts_10m')
        card = Card('weather-windy-symbolic', 'Wind', tile=True)
        card.append(draw.compass(c.get('wind_direction_10m') or 0, str(round(speed)), unit))
        if gusts is not None:
            card.append(label(f'Gusts {round(gusts)} {unit}', 'tile-text', xalign=0))
        tiles.append(card)

        # precipitation
        rain_unit = 'mm' if self.units.get('precipitation', 'mm') == 'mm' else 'in'
        last = f.rain_last_24h()
        coming_rain = f.rain_next_24h()
        amount = f'{last:.1f} {rain_unit}' if rain_unit == 'in' else f'{last:.0f} {rain_unit}' if last >= 10 else \
            f'{last:.1f} {rain_unit}'
        text = (f'{coming_rain:.1f} {rain_unit} expected in the next 24 hours.' if coming_rain >= 0.1
                else 'None expected in the next 24 hours.')
        tiles.append(self._tile('weather-showers-symbolic', 'Precipitation', amount, text,
                                label('in the last 24 hours', 'tile-sub', xalign=0)))

        # feels like
        feels = c.get('apparent_temperature')
        actual = c.get('temperature_2m')
        if feels is not None and actual is not None:
            diff = feels - actual
            if abs(diff) < 2:
                text = 'Similar to the actual temperature.'
            elif diff < 0:
                text = 'Wind is making it feel colder.' if (c.get('wind_speed_10m') or 0) > 10 else \
                    'It feels colder than it is.'
            else:
                text = 'Humidity is making it feel warmer.' if (c.get('relative_humidity_2m') or 0) > 60 else \
                    'It feels warmer than it is.'
            tiles.append(self._tile('weather-clear-symbolic', 'Feels Like', degrees(feels), text))

        # humidity
        humidity = c.get('relative_humidity_2m')
        if humidity is not None:
            tiles.append(self._tile('weather-showers-scattered-symbolic', 'Humidity', f'{round(humidity)}%',
                                    f'The dew point is {degrees(c.get("dew_point_2m"))} right now.'))

        # visibility
        visibility = c.get('visibility')
        if visibility is not None:
            km = visibility / 1000
            if self.celsius:
                value = f'{km:.0f} km' if km >= 10 else f'{km:.1f} km'
            else:
                value = f'{km * 0.621371:.0f} mi'
            text = ('Perfectly clear view.' if km >= 30 else 'Clear view.' if km >= 10 else
                    'Haze is affecting visibility.' if km >= 4 else 'Fog is affecting visibility.')
            tiles.append(self._tile('weather-fog-symbolic', 'Visibility', value, text))

        # pressure
        pressure = c.get('pressure_msl')
        if pressure is not None:
            trend = f.pressure_trend()
            card = Card('weather-severe-alert-symbolic', 'Pressure', tile=True)
            overlay = Gtk.Overlay(halign=Gtk.Align.CENTER)
            overlay.set_child(draw.pressure_gauge(pressure, trend))
            value = f'{round(pressure)}' if self.celsius else f'{pressure * 0.02953:.2f}'
            center = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
                             margin_top=18)
            center.append(label(value, 'gauge-value'))
            center.append(label('hPa' if self.celsius else 'inHg', 'tile-sub'))
            overlay.add_overlay(center)
            card.append(overlay)
            card.append(label('Rising' if trend >= 0.5 else 'Falling' if trend <= -0.5 else 'Steady', 'tile-text',
                              xalign=0))
            tiles.append(card)

        # the moon
        phase, lit, name, to_full = fc.moon(now)
        card = Card('weather-clear-night-symbolic', 'Moon', tile=True)
        card.append(label(name, 'tile-sub', xalign=0))
        card.append(draw.moon_disc(phase))
        card.append(label(f'{round(lit * 100)}% lit · full moon '
                          + ('today' if to_full in (0, 30) else f'in {to_full} day{"s" if to_full != 1 else ""}'),
                          'tile-text', xalign=0, wrap=True))
        tiles.append(card)
        return tiles
