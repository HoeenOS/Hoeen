"""The weather from Open-Meteo (open-meteo.com: free, without an account, for non-commercial use; Widgets Hoeen's
Weather widget uses it too): now, the next 48 hours, ten days, the air quality, and the search for places. What was
read last is kept in ~/.cache/hoeen-weather, so a place shows at once (also offline) and is renewed in the
background."""

import json
import math
import os
from urllib.parse import urlencode

import gi

gi.require_version('Soup', '3.0')
from gi.repository import Gio, GLib, Soup  # noqa: E402

FORECAST_URL = 'https://api.open-meteo.com/v1/forecast'
AIR_URL = 'https://air-quality-api.open-meteo.com/v1/air-quality'
GEOCODING_URL = 'https://geocoding-api.open-meteo.com/v1/search'
MAX_AGE = 15 * 60
CACHE = os.path.join(GLib.get_user_cache_dir(), 'hoeen-weather')

# WMO weather codes, as Open-Meteo gives them: what it is, the symbol, its color, the sky behind it
WEATHER = [
    ([0], 'Clear', 'weather-clear', 'sun', 'clear'),
    ([1], 'Mostly Clear', 'weather-few-clouds', 'sun', 'clear'),
    ([2], 'Partly Cloudy', 'weather-few-clouds', 'cloud', 'cloudy'),
    ([3], 'Cloudy', 'weather-overcast', 'cloud', 'cloudy'),
    ([45, 48], 'Fog', 'weather-fog', 'cloud', 'fog'),
    ([51, 53, 55], 'Drizzle', 'weather-showers-scattered', 'rain', 'rain'),
    ([56, 57], 'Freezing Drizzle', 'weather-freezing-rain', 'rain', 'rain'),
    ([61, 63, 65], 'Rain', 'weather-showers', 'rain', 'rain'),
    ([66, 67], 'Freezing Rain', 'weather-freezing-rain', 'rain', 'rain'),
    ([71, 73, 75, 77], 'Snow', 'weather-snow', 'snow', 'snow'),
    ([80, 81, 82], 'Showers', 'weather-showers-scattered', 'rain', 'rain'),
    ([85, 86], 'Snow Showers', 'weather-snow', 'snow', 'snow'),
    ([95, 96, 99], 'Thunderstorm', 'weather-storm', 'storm', 'storm'),
]

HOURLY = ['temperature_2m', 'weather_code', 'is_day', 'precipitation_probability', 'precipitation', 'uv_index',
          'pressure_msl']
DAILY = ['weather_code', 'temperature_2m_max', 'temperature_2m_min', 'sunrise', 'sunset', 'uv_index_max',
         'precipitation_sum', 'precipitation_probability_max', 'wind_speed_10m_max']
CURRENT = ['temperature_2m', 'weather_code', 'is_day', 'apparent_temperature', 'relative_humidity_2m',
           'dew_point_2m', 'pressure_msl', 'wind_speed_10m', 'wind_direction_10m', 'wind_gusts_10m', 'visibility',
           'uv_index', 'precipitation']


def condition(code, day=True):
    """{text, icon, tone, sky} of a weather code (by night the moon instead of the sun)."""
    for codes, text, icon, tone, sky in WEATHER:
        if code in codes:
            break
    else:
        text, icon, tone, sky = 'Unknown', 'weather-severe-alert', 'cloud', 'cloudy'
    night = not day and icon in ('weather-clear', 'weather-few-clouds')
    return {
        'text': text,
        'icon': f'{icon}{"-night" if night else ""}-symbolic',
        'tone': 'moon' if night else tone,
        'sky': f'{sky}-{"day" if day else "night"}',
    }


def place_key(place):
    return f'{place["latitude"]:.3f},{place["longitude"]:.3f}'


def place_label(result):
    parts = [result.get('name'), result.get('admin1'), result.get('country')]
    seen = []
    for part in parts:
        if part and part not in seen:
            seen.append(part)
    return ', '.join(seen)


class Forecast:
    """One place's weather, read at `fetched` (unix time)."""

    def __init__(self, place, data, air, fetched):
        self.place = place
        self.data = data
        self.air = air or {}
        self.fetched = fetched
        try:
            self.tz = GLib.TimeZone.new_identifier(data.get('timezone') or 'UTC') or GLib.TimeZone.new_utc()
        except TypeError:
            self.tz = GLib.TimeZone.new_utc()
        self.current = data['current']
        hourly = data['hourly']
        self.hours = [{key: hourly[key][i] for key in ['time'] + HOURLY} for i in range(len(hourly['time']))]
        daily = data['daily']
        self.days = [{key: daily[key][i] for key in ['time'] + DAILY} for i in range(len(daily['time']))]

    @property
    def stale(self):
        return GLib.get_real_time() // 1_000_000 - self.fetched > MAX_AGE

    def local(self, unix):
        """A unix time as the place's local time."""
        return GLib.DateTime.new_from_unix_utc(int(unix)).to_timezone(self.tz)

    def now(self):
        return GLib.DateTime.new_now(self.tz)

    def hour_index(self):
        """The current hour in the hourly list."""
        now = GLib.get_real_time() // 1_000_000
        for i, hour in enumerate(self.hours):
            if hour['time'] <= now < hour['time'] + 3600:
                return i
        return 0

    def next_hours(self, count):
        first = self.hour_index()
        return self.hours[first:first + count]

    def today(self):
        """Today's entry in the daily list (the list starts yesterday: the rain of the last 24 hours)."""
        now = GLib.get_real_time() // 1_000_000
        for i, day in enumerate(self.days):
            end = self.days[i + 1]['time'] if i + 1 < len(self.days) else day['time'] + 86400
            if day['time'] <= now < end:
                return day
        return self.days[min(1, len(self.days) - 1)]

    def coming_days(self, count=10):
        today = self.today()
        index = self.days.index(today)
        return self.days[index:index + count]

    def condition(self):
        return condition(self.current['weather_code'], bool(self.current['is_day']))

    def rain_last_24h(self):
        now = GLib.get_real_time() // 1_000_000
        return sum(h['precipitation'] or 0 for h in self.hours if now - 86400 <= h['time'] < now)

    def rain_next_24h(self):
        now = GLib.get_real_time() // 1_000_000
        return sum(h['precipitation'] or 0 for h in self.hours if now <= h['time'] < now + 86400)

    def pressure_trend(self):
        """hPa per 3 hours, from the hourly forecast around now."""
        i = self.hour_index()
        before = self.hours[max(0, i - 3)]['pressure_msl']
        after = self.hours[min(len(self.hours) - 1, i)]['pressure_msl']
        return (after or 0) - (before or 0)

    def summary(self):
        """A sentence on what the next hours bring, like Apple's Weather."""
        hours = self.next_hours(12)
        now_code = self.current['weather_code']
        for hour in hours[1:]:
            if (hour['precipitation_probability'] or 0) >= 50 and condition(hour['weather_code'])['tone'] in (
                    'rain', 'snow', 'storm'):
                what = condition(hour['weather_code'])['text'].lower()
                when = self.local(hour['time']).format('%H:00')
                if condition(now_code)['tone'] in ('rain', 'snow', 'storm'):
                    return f'{condition(now_code)["text"]} now, {what} expected around {when}.'
                return f'{condition(hour["weather_code"])["text"]} expected around {when}.'
        if condition(now_code)['tone'] in ('rain', 'snow', 'storm'):
            for hour in hours[1:]:
                if condition(hour['weather_code'])['tone'] not in ('rain', 'snow', 'storm'):
                    return f'{condition(now_code)["text"]} ending around {self.local(hour["time"]).format("%H:00")}.'
        text = condition(now_code, bool(self.current['is_day']))['text'].lower()
        return f'{text.capitalize()} conditions will continue for the next hours.'

    def as_json(self):
        return {'place': self.place, 'data': self.data, 'air': self.air, 'fetched': self.fetched}


def moon(unix):
    """The moon on a day: (phase 0–1, illuminated 0–1, name, days to the next full moon)."""
    synodic = 29.530588853
    new_moon = 947182440       # 6 January 2000, 18:14 UTC
    phase = ((unix - new_moon) / 86400 / synodic) % 1
    illuminated = (1 - math.cos(2 * math.pi * phase)) / 2
    names = ['New Moon', 'Waxing Crescent', 'First Quarter', 'Waxing Gibbous', 'Full Moon', 'Waning Gibbous',
             'Last Quarter', 'Waning Crescent']
    name = names[int((phase * 8 + 0.5) % 8)]
    to_full = ((0.5 - phase) % 1) * synodic
    return phase, illuminated, name, round(to_full)


class Client:
    """Reads the weather and searches places, asynchronously."""

    def __init__(self):
        self.session = Soup.Session(user_agent='Weather Hoeen (GNOME app)', timeout=20)
        os.makedirs(CACHE, exist_ok=True)

    def _get(self, url, params, cancellable, callback):
        message = Soup.Message.new('GET', f'{url}?{urlencode(params)}')

        def done(session, result):
            try:
                body = session.send_and_read_finish(result)
                if message.get_status() != Soup.Status.OK:
                    raise GLib.Error(f'HTTP {message.get_status()}')
                callback(json.loads(body.get_data().decode()), None)
            except (GLib.Error, ValueError) as e:
                if isinstance(e, GLib.Error) and e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                    return
                callback(None, getattr(e, 'message', str(e)))

        self.session.send_and_read_async(message, GLib.PRIORITY_DEFAULT, cancellable, done)

    def cached(self, place):
        try:
            with open(os.path.join(CACHE, place_key(place) + '.json')) as f:
                saved = json.load(f)
            return Forecast(place, saved['data'], saved.get('air'), saved['fetched'])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def fetch(self, place, units, callback, cancellable=None):
        """callback(Forecast | None, error | None): the forecast first, the air quality joins when it comes."""
        params = {
            'latitude': place['latitude'], 'longitude': place['longitude'],
            'current': ','.join(CURRENT), 'hourly': ','.join(HOURLY), 'daily': ','.join(DAILY),
            'timezone': 'auto', 'timeformat': 'unixtime', 'forecast_days': 10, 'past_days': 1,
            'temperature_unit': units.get('temperature', 'celsius'),
            'wind_speed_unit': units.get('wind', 'kmh'),
            'precipitation_unit': units.get('precipitation', 'mm'),
        }

        def got(data, error):
            if error:
                callback(None, error)
                return
            fetched = GLib.get_real_time() // 1_000_000
            forecast = Forecast(place, data, None, fetched)
            self._get(AIR_URL, {'latitude': place['latitude'], 'longitude': place['longitude'],
                                'current': 'european_aqi,us_aqi,pm2_5,pm10', 'timezone': 'auto'},
                      cancellable, lambda air, err: self._with_air(forecast, air, callback))

        self._get(FORECAST_URL, params, cancellable, got)

    def _with_air(self, forecast, air, callback):
        forecast.air = (air or {}).get('current', {})
        try:
            with open(os.path.join(CACHE, place_key(forecast.place) + '.json'), 'w') as f:
                json.dump(forecast.as_json(), f)
        except OSError:
            pass
        callback(forecast, None)

    def search(self, query, callback, cancellable=None):
        """callback([{name, label, latitude, longitude}], error)."""
        language = (GLib.get_language_names()[0] or 'en')[:2]

        def got(data, error):
            if error:
                callback([], error)
                return
            callback([{'name': r['name'], 'label': place_label(r), 'latitude': r['latitude'],
                       'longitude': r['longitude']} for r in (data or {}).get('results', [])], None)

        self._get(GEOCODING_URL, {'name': query, 'count': 12, 'language': language, 'format': 'json'},
                  cancellable, got)
