"""The Clock's data: its settings, which Widgets Hoeen reads too (its Clock, Timer, Alarms and World Clock widgets).
The alarms and the timer ring from Widgets Hoeen in GNOME Shell, so they also ring while the app is closed."""

import json
import subprocess
import uuid
from functools import lru_cache

from gi.repository import Gio, GLib

SCHEMA = 'io.github.rettungsreifen.Clock'
WIDGETS_UUID = 'widgets-hoeen@rettungsreifen'
USEC = 1_000_000


def settings():
    return Gio.Settings.new(SCHEMA)


def load(settings, key):
    """A JSON list kept in a string setting; an empty list when it is broken."""
    try:
        value = json.loads(settings.get_string(key))
    except ValueError:
        return []
    return value if isinstance(value, list) else []


def save(settings, key, value):
    settings.set_string(key, json.dumps(value, separators=(',', ':'), ensure_ascii=False))


def new_id():
    return uuid.uuid4().hex[:12]


def now_usec():
    return GLib.get_real_time()


# ---------- time formats ----------

_interface = None


def uses_24h():
    global _interface
    if _interface is None:
        _interface = Gio.Settings.new('org.gnome.desktop.interface')
    return _interface.get_string('clock-format') != '12h'


def format_clock(dt, seconds=False):
    """07:30 or 7:30 AM, as the top bar shows the time."""
    if uses_24h():
        return dt.format('%H:%M:%S' if seconds else '%H:%M')
    return dt.format('%-I:%M:%S %p' if seconds else '%-I:%M %p')


def format_hm(hour, minute):
    return format_clock(GLib.DateTime.new_local(2024, 1, 1, hour, minute, 0))


def format_duration(seconds, hours=False):
    """5:00, 1:02:03 (a timer's time left)."""
    seconds = max(0, int(round(seconds)))
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    if h or hours:
        return f'{h}:{m:02d}:{s:02d}'
    return f'{m}:{s:02d}'


def format_stopwatch(usec):
    """00:00.00, 1:02:03.45 past an hour."""
    centis = int(usec // 10_000)
    h, rest = divmod(centis, 360_000)
    m, rest = divmod(rest, 6_000)
    s, c = divmod(rest, 100)
    if h:
        return f'{h}:{m:02d}:{s:02d}.{c:02d}'
    return f'{m:02d}:{s:02d}.{c:02d}'


def format_length(seconds):
    """How long a timer is, in words: 5 min, 1 h 30 min, 45 s."""
    seconds = int(seconds)
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    parts = []
    if h:
        parts.append(f'{h} h')
    if m:
        parts.append(f'{m} min')
    if s or not parts:
        parts.append(f'{s} s')
    return ' '.join(parts)


# ---------- weekdays ----------

@lru_cache(maxsize=1)
def week_start():
    """The locale's first day of the week as an ISO weekday (1 Monday … 7 Sunday), like GNOME Shell's calendar."""
    try:
        out = subprocess.run(['locale', 'week-1stday', 'first_weekday'], capture_output=True, text=True,
                             timeout=2).stdout.split()
        origin, first = int(out[0]), int(out[1])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return 1
    # week-1stday is a date: 19971130 a Sunday, 19971201 a Monday; first_weekday counts from it, starting at 1
    origin_day = 7 if origin == 19971130 else 1
    return (origin_day - 1 + first - 1) % 7 + 1


def week_days():
    """ISO weekdays in the locale's order."""
    start = week_start()
    return [(start - 1 + i) % 7 + 1 for i in range(7)]


def weekday_name(iso_day, fmt='%a'):
    # 1 January 2024 was a Monday
    return GLib.DateTime.new_local(2024, 1, iso_day, 0, 0, 0).format(fmt)


def days_text(days):
    """When an alarm repeats, in a few words."""
    days = set(days)
    if not days:
        return ''
    if days == set(range(1, 8)):
        return 'Every Day'
    if days == {1, 2, 3, 4, 5}:
        return 'Weekdays'
    if days == {6, 7}:
        return 'Weekends'
    return ' '.join(weekday_name(day) for day in week_days() if day in days)


# ---------- alarms ----------

def next_ring(alarm, now=None):
    """When the alarm rings next (GLib.DateTime, local), None while it is off."""
    if not alarm.get('enabled'):
        return None
    now = now or GLib.DateTime.new_now_local()
    snooze = alarm.get('snooze') or 0
    if snooze > now.to_unix():
        return GLib.DateTime.new_from_unix_local(snooze)
    days = set(alarm.get('days') or [])
    today = GLib.DateTime.new_local(now.get_year(), now.get_month(), now.get_day_of_month(),
                                    alarm.get('hour', 0), alarm.get('minute', 0), 0)
    for offset in range(8):
        candidate = today.add_days(offset)
        if candidate.to_unix() > now.to_unix() and (not days or candidate.get_day_of_week() in days):
            return candidate
    return None


def until_text(when, now=None):
    """in 7 h 12 min"""
    now = now or GLib.DateTime.new_now_local()
    minutes = max(0, (when.to_unix() - now.to_unix() + 59) // 60)
    days, rest = divmod(minutes, 24 * 60)
    hours, minutes = divmod(rest, 60)
    parts = []
    if days:
        parts.append(f'{days} d')
    if hours:
        parts.append(f'{hours} h')
    if minutes or not parts:
        parts.append(f'{minutes} min')
    return 'in ' + ' '.join(parts)


# ---------- time zones ----------

def offset_text(tz, now=None):
    """Today, +1 h / Tomorrow, +9 h / Yesterday, −6 h 30 min: a city's day and hours against here."""
    now = now or GLib.DateTime.new_now_local()
    there = now.to_timezone(tz)
    diff = there.get_utc_offset() - now.get_utc_offset()
    minutes = int(diff // (60 * USEC))
    here_day = (now.get_year(), now.get_day_of_year())
    there_day = (there.get_year(), there.get_day_of_year())
    day = 'Today' if there_day == here_day else 'Tomorrow' if there_day > here_day else 'Yesterday'
    if minutes == 0:
        return day
    sign = '+' if minutes > 0 else '−'
    h, m = divmod(abs(minutes), 60)
    amount = f'{h} h' + (f' {m} min' if m else '') if h else f'{m} min'
    return f'{day}, {sign}{amount}'


def local_tz_name():
    """The city of the computer's own time zone ("Berlin" for Europe/Berlin)."""
    ident = GLib.TimeZone.new_local().get_identifier() or ''
    if '/' in ident:
        return ident.rsplit('/', 1)[1].replace('_', ' ')
    try:
        target = GLib.file_read_link('/etc/localtime')
        if '/zoneinfo/' in target:
            return target.split('/zoneinfo/', 1)[1].rsplit('/', 1)[-1].replace('_', ' ')
    except GLib.Error:
        pass
    return ident or 'Local'


def is_night(dt):
    """Night on a world clock's face: before 6:00 and from 18:00."""
    return dt.get_hour() < 6 or dt.get_hour() >= 18


# ---------- Widgets Hoeen ----------

def widgets_active():
    """Whether Widgets Hoeen runs in GNOME Shell (it rings the alarms and the timer); None when that can't be told."""
    try:
        result = Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
            'org.gnome.Shell', '/org/gnome/Shell', 'org.gnome.Shell.Extensions', 'GetExtensionInfo',
            GLib.Variant('(s)', (WIDGETS_UUID,)), GLib.VariantType('(a{sv})'), Gio.DBusCallFlags.NONE, 2000, None)
    except GLib.Error:
        return None
    info = result.unpack()[0]
    if not info:
        return False
    # 1 is ENABLED (ACTIVE)
    return info.get('state') == 1


def enable_widgets():
    try:
        Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
            'org.gnome.Shell', '/org/gnome/Shell', 'org.gnome.Shell.Extensions', 'EnableExtension',
            GLib.Variant('(s)', (WIDGETS_UUID,)), None, Gio.DBusCallFlags.NONE, 5000, None)
    except GLib.Error:
        pass
