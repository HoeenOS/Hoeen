"""The drawn parts of the weather, white on the sky like Apple's: the temperature bars of the ten days, the scales of
the UV index and the air quality, the sun's path, the wind's compass, the air pressure's gauge, the moon."""

import math

import cairo
from gi.repository import Gtk

WHITE = (1, 1, 1)
# the temperature's color (in °C): cold blue to hot red
TEMPERATURE_STOPS = [(-10, (0.35, 0.55, 1.0)), (0, (0.35, 0.78, 0.98)), (10, (0.39, 0.84, 0.63)),
                     (20, (1.0, 0.84, 0.04)), (30, (1.0, 0.58, 0.0)), (38, (1.0, 0.27, 0.23))]
UV_STOPS = [(0, (0.19, 0.82, 0.35)), (3, (1.0, 0.84, 0.04)), (6, (1.0, 0.58, 0.0)), (8, (1.0, 0.27, 0.23)),
            (11, (0.75, 0.35, 0.95))]
AQI_STOPS = [(0, (0.19, 0.82, 0.35)), (20, (0.6, 0.85, 0.2)), (40, (1.0, 0.84, 0.04)), (60, (1.0, 0.58, 0.0)),
             (80, (1.0, 0.27, 0.23)), (100, (0.75, 0.35, 0.95))]


def interpolate(stops, value):
    if value <= stops[0][0]:
        return stops[0][1]
    for (a, ca), (b, cb) in zip(stops, stops[1:]):
        if value <= b:
            k = (value - a) / (b - a)
            return tuple(x + (y - x) * k for x, y in zip(ca, cb))
    return stops[-1][1]


def rounded(cr, x, y, w, h, r):
    r = max(0, min(r, w / 2, h / 2))
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.close_path()


def area(width, height, draw, **kwargs):
    """A drawing area that calls draw(cr, width, height)."""
    widget = Gtk.DrawingArea(content_width=width, content_height=height, **kwargs)
    widget.set_draw_func(lambda a, cr, w, h: draw(cr, w, h))
    return widget


def temperature_bar(low, high, overall_low, overall_high, celsius, now=None):
    """A day's range within the ten days', colored by temperature; a dot for now (today)."""
    def to_c(t):
        return t if celsius else (t - 32) * 5 / 9

    def draw(cr, w, h):
        span = max(1e-6, overall_high - overall_low)
        y, bh = (h - 5) / 2, 5
        rounded(cr, 0, y, w, bh, bh / 2)
        cr.set_source_rgba(0, 0, 0, 0.18)
        cr.fill()
        x0 = (low - overall_low) / span * w
        x1 = max(x0 + bh, (high - overall_low) / span * w)
        gradient = cairo.LinearGradient(x0, 0, x1, 0)
        gradient.add_color_stop_rgb(0, *interpolate(TEMPERATURE_STOPS, to_c(low)))
        gradient.add_color_stop_rgb(1, *interpolate(TEMPERATURE_STOPS, to_c(high)))
        rounded(cr, x0, y, x1 - x0, bh, bh / 2)
        cr.set_source(gradient)
        cr.fill()
        if now is not None:
            x = min(max((now - overall_low) / span * w, x0 + 3), x1 - 3)
            cr.arc(x, h / 2, 4.5, 0, 2 * math.pi)
            cr.set_source_rgba(0, 0, 0, 0.35)
            cr.fill()
            cr.arc(x, h / 2, 3, 0, 2 * math.pi)
            cr.set_source_rgb(*WHITE)
            cr.fill()

    return area(100, 14, draw, hexpand=True, valign=Gtk.Align.CENTER)


def scale_bar(stops, value, top):
    """A scale from green to purple with a dot at the value (UV index, air quality)."""
    def draw(cr, w, h):
        bh = 5
        y = (h - bh) / 2
        gradient = cairo.LinearGradient(0, 0, w, 0)
        for at, rgb in stops:
            gradient.add_color_stop_rgb(min(1, at / top), *rgb)
        rounded(cr, 0, y, w, bh, bh / 2)
        cr.set_source(gradient)
        cr.fill()
        x = min(max(value / top * w, 3), w - 3)
        cr.arc(x, h / 2, 4.5, 0, 2 * math.pi)
        cr.set_source_rgba(0, 0, 0, 0.35)
        cr.fill()
        cr.arc(x, h / 2, 3, 0, 2 * math.pi)
        cr.set_source_rgb(*WHITE)
        cr.fill()

    return area(120, 12, draw, hexpand=True)


def sun_path(progress):
    """The sun's curve over the day, the horizon, the sun where it is (progress 0 sunrise … 1 sunset; outside:
    night)."""
    def draw(cr, w, h):
        horizon = h * 0.62
        amp = h * 0.48

        def y_at(t):
            # a day's sine: sunrise at 0.25, sunset at 0.75 of the curve
            return horizon - math.sin((t - 0.25) * 2 * math.pi) * amp

        cr.set_line_width(2)
        steps = 80
        for part in ('below', 'above'):
            cr.save()
            cr.rectangle(0, 0 if part == 'above' else horizon, w, horizon if part == 'above' else h - horizon)
            cr.clip()
            for i in range(steps + 1):
                t = i / steps
                (cr.line_to if i else cr.move_to)(t * w, y_at(t))
            cr.set_source_rgba(1, 1, 1, 0.75 if part == 'above' else 0.25)
            cr.stroke()
            cr.restore()
        cr.move_to(0, horizon)
        cr.line_to(w, horizon)
        cr.set_source_rgba(1, 1, 1, 0.35)
        cr.set_line_width(1)
        cr.stroke()
        t = 0.25 + max(-0.25, min(1.25, progress)) * 0.5
        cr.arc(t * w, y_at(t), 5, 0, 2 * math.pi)
        cr.set_source_rgb(*WHITE)
        cr.fill()

    return area(140, 54, draw, hexpand=True)


def compass(direction, speed_text, unit):
    """N, E, S, W round the edge, an arrow the way the wind blows, the speed in the middle."""
    def draw(cr, w, h):
        r = min(w, h) / 2 - 2
        cx, cy = w / 2, h / 2
        cr.set_line_width(1)
        for i in range(72):
            angle = i * math.pi / 36
            long = i % 18 == 0
            inner = r - (8 if long else 4)
            cr.move_to(cx + math.sin(angle) * inner, cy - math.cos(angle) * inner)
            cr.line_to(cx + math.sin(angle) * r, cy - math.cos(angle) * r)
            cr.set_source_rgba(1, 1, 1, 0.8 if long else 0.3)
            cr.stroke()
        cr.select_font_face('SF Pro Display', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(r * 0.17)
        for letter, angle in (('N', 0), ('E', 90), ('S', 180), ('W', 270)):
            a = math.radians(angle)
            ext = cr.text_extents(letter)
            cr.move_to(cx + math.sin(a) * (r - 17) - ext.width / 2 - ext.x_bearing,
                       cy - math.cos(a) * (r - 17) - ext.height / 2 - ext.y_bearing)
            cr.set_source_rgba(1, 1, 1, 0.85)
            cr.show_text(letter)
        # the wind comes from `direction`: the arrow points where it goes
        a = math.radians(direction + 180)
        tip = (cx + math.sin(a) * (r - 4), cy - math.cos(a) * (r - 4))
        tail = (cx - math.sin(a) * (r - 4), cy + math.cos(a) * (r - 4))
        cr.set_line_width(2.5)
        cr.set_source_rgb(*WHITE)
        cr.move_to(*tail)
        cr.line_to(*tip)
        cr.stroke()
        cr.arc(tail[0], tail[1], 4, 0, 2 * math.pi)
        cr.fill()
        for side in (-1, 1):
            b = a + math.pi + side * 0.45
            cr.move_to(*tip)
            cr.line_to(tip[0] + math.sin(b) * 10, tip[1] - math.cos(b) * 10)
        cr.stroke()
        # the speed on a disc over the arrow
        cr.arc(cx, cy, r * 0.38, 0, 2 * math.pi)
        cr.set_source_rgba(0.1, 0.15, 0.25, 0.85)
        cr.fill()
        cr.set_font_size(r * 0.3)
        ext = cr.text_extents(speed_text)
        cr.move_to(cx - ext.width / 2 - ext.x_bearing, cy - 1)
        cr.set_source_rgb(*WHITE)
        cr.show_text(speed_text)
        cr.select_font_face('SF Pro Display', cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(r * 0.15)
        ext = cr.text_extents(unit)
        cr.move_to(cx - ext.width / 2 - ext.x_bearing, cy + r * 0.2)
        cr.show_text(unit)

    return area(128, 128, draw, halign=Gtk.Align.CENTER)


def pressure_gauge(hpa, trend):
    """An open ring from 950 to 1050 hPa, a mark at the value, an arrow up or down with the trend."""
    def draw(cr, w, h):
        r = min(w, h) / 2 - 4
        cx, cy = w / 2, h / 2 + 4
        start, end = math.radians(135), math.radians(405)
        for i in range(61):
            a = start + (end - start) * i / 60
            cr.move_to(cx + math.cos(a) * (r - 7), cy + math.sin(a) * (r - 7))
            cr.line_to(cx + math.cos(a) * r, cy + math.sin(a) * r)
        cr.set_line_width(1.2)
        cr.set_source_rgba(1, 1, 1, 0.35)
        cr.stroke()
        k = max(0, min(1, (hpa - 950) / 100))
        a = start + (end - start) * k
        cr.set_line_width(4)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.move_to(cx + math.cos(a) * (r - 10), cy + math.sin(a) * (r - 10))
        cr.line_to(cx + math.cos(a) * (r + 1), cy + math.sin(a) * (r + 1))
        cr.set_source_rgb(*WHITE)
        cr.stroke()
        if abs(trend) >= 0.5:
            cr.set_line_width(2.2)
            ay = cy - r * 0.42
            d = -1 if trend > 0 else 1
            cr.move_to(cx, ay + 6 * d)
            cr.line_to(cx, ay - 6 * d)
            cr.move_to(cx - 4, ay - 2 * d)
            cr.line_to(cx, ay - 6 * d)
            cr.line_to(cx + 4, ay - 2 * d)
            cr.stroke()
        else:
            cr.set_line_width(2.2)
            ay = cy - r * 0.42
            cr.move_to(cx - 6, ay)
            cr.line_to(cx + 6, ay)
            cr.stroke()

    return area(128, 116, draw, halign=Gtk.Align.CENTER)


def moon_disc(phase):
    """The moon as it looks: the lit part white, the rest faint (phase 0 new, 0.5 full; waxing lit on the right)."""
    def draw(cr, w, h):
        r = min(w, h) / 2 - 2
        cr.translate(w / 2, h / 2)
        cr.arc(0, 0, r, 0, 2 * math.pi)
        cr.set_source_rgba(1, 1, 1, 0.15)
        cr.fill()
        k = math.cos(2 * math.pi * phase)      # 1 new, 0 a quarter, -1 full
        side = 1 if phase < 0.5 else -1        # the lit side: right while waxing
        # the edge on the lit side from top to bottom, back along the terminator: an ellipse as wide as |k|, on the
        # lit side for a crescent, on the dark side past a quarter
        bulge = side if k > 0 else -side
        steps = 64
        for i in range(steps + 1):
            t = math.pi * i / steps
            (cr.line_to if i else cr.move_to)(side * r * math.sin(t), -r * math.cos(t))
        for i in range(steps + 1):
            t = math.pi * i / steps
            cr.line_to(bulge * r * abs(k) * math.sin(t), r * math.cos(t))
        cr.close_path()
        cr.set_source_rgb(0.96, 0.96, 0.92)
        cr.fill()

    return area(96, 96, draw, halign=Gtk.Align.CENTER)
