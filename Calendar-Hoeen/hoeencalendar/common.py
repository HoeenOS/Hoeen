"""What the views share: the theme's colors for drawing (dark and light), text with Pango, times in the system's
format, the locale's first day of the week, and the clickable spots of a drawn view."""

import math
import subprocess
from functools import lru_cache

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('PangoCairo', '1.0')
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango, PangoCairo  # noqa: E402

RED = (1.0, 0.271, 0.227)

_interface = None


def uses_24h():
    global _interface
    if _interface is None:
        _interface = Gio.Settings.new('org.gnome.desktop.interface')
    return _interface.get_string('clock-format') != '12h'


def format_time(dt):
    return dt.format('%H:%M') if uses_24h() else dt.format('%-I:%M %p')


def format_hour(hour):
    """The hours down the side of the day and week: 09:00 or 9 AM."""
    if uses_24h():
        return f'{hour:02d}:00'
    if hour == 0:
        return '12 AM'
    if hour == 12:
        return 'Noon'
    return f'{hour % 12} {"AM" if hour < 12 else "PM"}'


def format_range(event):
    if event.all_day:
        if event.last_day.to_unix() > event.start.to_unix():
            return f'{event.start.format("%a %-d %b")} – {event.last_day.format("%a %-d %b %Y")}'
        return f'{event.start.format("%A, %-d %B %Y")}, all day'
    if event.start.get_day_of_year() == event.end.get_day_of_year() and event.start.get_year() == event.end.get_year():
        return f'{event.start.format("%A, %-d %B %Y")}\n{format_time(event.start)} – {format_time(event.end)}'
    return f'{event.start.format("%a %-d %b")} {format_time(event.start)} – ' \
           f'{event.end.format("%a %-d %b")} {format_time(event.end)}'


@lru_cache(maxsize=1)
def week_start():
    """The locale's first day of the week as an ISO weekday (1 Monday … 7 Sunday)."""
    try:
        out = subprocess.run(['locale', 'week-1stday', 'first_weekday'], capture_output=True, text=True,
                             timeout=2).stdout.split()
        origin, first = int(out[0]), int(out[1])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return 1
    origin_day = 7 if origin == 19971130 else 1
    return (origin_day - 1 + first - 1) % 7 + 1


def week_of(day):
    """The first day of the week a day is in (local midnight)."""
    back = (day.get_day_of_week() - week_start()) % 7
    return day_start(day).add_days(-back)


def day_start(dt):
    return GLib.DateTime.new_local(dt.get_year(), dt.get_month(), dt.get_day_of_month(), 0, 0, 0)


def month_start(dt):
    return GLib.DateTime.new_local(dt.get_year(), dt.get_month(), 1, 0, 0, 0)


def today():
    return day_start(GLib.DateTime.new_now_local())


def same_day(a, b):
    return a.get_year() == b.get_year() and a.get_day_of_year() == b.get_day_of_year()


def weekday_name(iso_day, fmt='%a'):
    # 1 January 2024 was a Monday
    return GLib.DateTime.new_local(2024, 1, iso_day, 0, 0, 0).format(fmt)


class Palette:
    """The colors to draw with, from the theme being dark or light."""

    def __init__(self):
        dark = Adw.StyleManager.get_default().get_dark()
        self.dark = dark
        ink = (1, 1, 1) if dark else (0, 0, 0)
        self.ink = ink
        self.text = (*ink, 0.9)
        self.dim = (*ink, 0.45)
        self.faint = (*ink, 0.25)
        self.line = (*ink, 0.09)
        self.weekend = (*ink, 0.025)
        self.hover = (*ink, 0.05)
        self.selected = (*ink, 0.08)
        self.red = RED

    def event_fill(self, rgb):
        return (*rgb, 0.32 if self.dark else 0.22)

    def event_text(self, rgb):
        """An event's title on its color: brighter on dark, darker on light."""
        if self.dark:
            return tuple(min(1, c * 0.45 + 0.6) for c in rgb) + (1,)
        return tuple(c * 0.55 for c in rgb) + (1,)


def rounded_rect(cr, x, y, width, height, radius):
    radius = max(0, min(radius, width / 2, height / 2))
    cr.new_sub_path()
    cr.arc(x + width - radius, y + radius, radius, -math.pi / 2, 0)
    cr.arc(x + width - radius, y + height - radius, radius, 0, math.pi / 2)
    cr.arc(x + radius, y + height - radius, radius, math.pi / 2, math.pi)
    cr.arc(x + radius, y + radius, radius, math.pi, 1.5 * math.pi)
    cr.close_path()


def text(cr, widget, string, x, y, rgba, size=None, weight=None, width=None, align='left', ellipsize=True,
         features=None, height=None, wrap=False):
    """Draws text at x, y (its top), in the widget's font; returns its width and height."""
    layout = widget.create_pango_layout(None)
    font = layout.get_context().get_font_description().copy() if layout.get_context().get_font_description() \
        else Pango.FontDescription()
    if size:
        font.set_absolute_size(size * Pango.SCALE)
    if weight:
        font.set_weight(weight)
    layout.set_font_description(font)
    if features:
        attrs = Pango.AttrList()
        attrs.insert(Pango.attr_font_features_new(features))
        layout.set_attributes(attrs)
    layout.set_text(string, -1)
    if width is not None:
        layout.set_width(max(1, int(width * Pango.SCALE)))
        if wrap:
            layout.set_wrap(Pango.WrapMode.WORD_CHAR)
            if height is not None:
                layout.set_height(int(height * Pango.SCALE))
            layout.set_ellipsize(Pango.EllipsizeMode.END)
        elif ellipsize:
            layout.set_ellipsize(Pango.EllipsizeMode.END)
        layout.set_alignment({'left': Pango.Alignment.LEFT, 'center': Pango.Alignment.CENTER,
                              'right': Pango.Alignment.RIGHT}[align])
    w, h = layout.get_pixel_size()
    cr.move_to(x, y)
    cr.set_source_rgba(*rgba)
    PangoCairo.show_layout(cr, layout)
    return w, h


def text_size(widget, string, size=None, weight=None):
    layout = widget.create_pango_layout(string)
    font = layout.get_context().get_font_description().copy()
    if size:
        font.set_absolute_size(size * Pango.SCALE)
    if weight:
        font.set_weight(weight)
    layout.set_font_description(font)
    return layout.get_pixel_size()


class Spot:
    """A clickable part of a drawn view."""

    def __init__(self, x, y, width, height, kind, value):
        self.x, self.y, self.width, self.height = x, y, width, height
        self.kind = kind
        self.value = value

    def contains(self, x, y):
        return self.x <= x < self.x + self.width and self.y <= y < self.y + self.height

    def rect(self):
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(self.x), int(self.y), max(1, int(self.width)), max(1, int(self.height))
        return rect


class Canvas(Gtk.DrawingArea):
    """A drawn view with clickable spots: 'spot-clicked' (kind, value, n_press, button, spot) — a click on nothing
    has the kind 'none'. Redrawn when the theme turns dark or light."""

    __gsignals__ = {
        'spot-clicked': (GObject.SignalFlags.RUN_LAST, None, (str, object, int, int, object)),
    }

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.spots = []
        self.hovered = None
        self.palette = Palette()
        self.set_draw_func(self._draw)
        click = Gtk.GestureClick(button=0)
        click.connect('pressed', self._pressed)
        self.add_controller(click)
        motion = Gtk.EventControllerMotion()
        motion.connect('motion', self._motion)
        motion.connect('leave', lambda *_: self._hover(None))
        self.add_controller(motion)
        self.set_has_tooltip(True)
        self.connect('query-tooltip', self._tooltip)
        style = Adw.StyleManager.get_default()
        self._dark_id = style.connect('notify::dark', lambda *_: self._restyle())
        self.connect('destroy', lambda *_: style.disconnect(self._dark_id))

    def _restyle(self):
        self.palette = Palette()
        self.queue_draw()

    def _draw(self, area, cr, width, height):
        self.spots = []
        self.draw(cr, width, height)

    def draw(self, cr, width, height):
        pass

    def add_spot(self, x, y, width, height, kind, value):
        spot = Spot(x, y, width, height, kind, value)
        self.spots.append(spot)
        return spot

    def spot_at(self, x, y):
        # the last drawn is on top
        for spot in reversed(self.spots):
            if spot.contains(x, y):
                return spot
        return None

    def _pressed(self, gesture, n_press, x, y):
        spot = self.spot_at(x, y)
        button = gesture.get_current_button()
        self.grab_focus()
        if spot:
            self.emit('spot-clicked', spot.kind, spot.value, n_press, button, spot)
        else:
            self.emit('spot-clicked', 'none', (x, y), n_press, button, Spot(x, y, 1, 1, 'none', None))

    def _motion(self, controller, x, y):
        spot = self.spot_at(x, y)
        self._hover(spot)

    @staticmethod
    def _key(kind, value):
        if hasattr(value, 'key'):
            return (kind, value.key)
        if isinstance(value, GLib.DateTime):
            return (kind, value.to_unix())
        return (kind, repr(value))

    def _hover(self, spot):
        key = self._key(spot.kind, spot.value) if spot else None
        if key != self.hovered:
            self.hovered = key
            self.set_cursor(Gdk.Cursor.new_from_name('pointer' if spot and spot.kind != 'cell' else 'default', None))
            self.queue_draw()

    def is_hovered(self, kind, value):
        return self.hovered == self._key(kind, value)

    def _tooltip(self, widget, x, y, keyboard, tooltip):
        spot = self.spot_at(x, y)
        if spot and spot.kind == 'event':
            event = spot.value
            lines = [event.title, format_range(event).replace('\n', ', ')]
            if event.location:
                lines.append(event.location)
            tooltip.set_text('\n'.join(lines))
            tooltip.set_tip_area(spot.rect())
            return True
        return False
