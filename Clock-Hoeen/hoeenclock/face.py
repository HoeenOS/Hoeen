"""Drawn parts: the analog clock face (world clocks: white by day, black by night, like an iPhone's) and the timer's
ring."""

import math

import cairo

ORANGE = (1.0, 0.584, 0.0)
FONT = 'SF Pro Display'


def draw_face(cr, width, height, dt, night, seconds=True):
    radius = min(width, height) / 2 - 1
    # the proportions of a 132 px clock, at any size
    k = radius / 66
    face = (0.11, 0.11, 0.118) if night else (0.98, 0.98, 0.98)
    ink = (1, 1, 1) if night else (0.08, 0.08, 0.09)

    second = dt.get_second() + dt.get_microsecond() / 1e6 if seconds else 0
    minute = dt.get_minute() + second / 60
    hour = dt.get_hour() % 12 + minute / 60

    cr.save()
    cr.translate(width / 2, height / 2)

    cr.arc(0, 0, radius, 0, 2 * math.pi)
    cr.set_source_rgb(*face)
    cr.fill_preserve()
    cr.set_line_width(max(1, k))
    cr.set_source_rgba(*ink, 0.12)
    cr.stroke()

    # minute marks, the hours longer
    for m in range(60):
        angle = m * math.pi / 30
        outer = radius * 0.94
        inner = radius * (0.86 if m % 5 == 0 else 0.9)
        cr.set_line_width((1.6 if m % 5 == 0 else 0.8) * k)
        cr.set_source_rgba(*ink, 0.9 if m % 5 == 0 else 0.35)
        cr.move_to(math.sin(angle) * inner, -math.cos(angle) * inner)
        cr.line_to(math.sin(angle) * outer, -math.cos(angle) * outer)
        cr.stroke()

    cr.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    cr.set_font_size(radius * 0.2)
    cr.set_source_rgb(*ink)
    for n in range(1, 13):
        angle = n * math.pi / 6
        text = str(n)
        ext = cr.text_extents(text)
        cr.move_to(math.sin(angle) * radius * 0.7 - ext.width / 2 - ext.x_bearing,
                   -math.cos(angle) * radius * 0.7 - ext.height / 2 - ext.y_bearing)
        cr.show_text(text)

    def hand(angle, length, line_width, rgb):
        cr.set_source_rgb(*rgb)
        cr.set_line_width(line_width * k)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.move_to(-math.sin(angle) * radius * 0.1, math.cos(angle) * radius * 0.1)
        cr.line_to(math.sin(angle) * radius * length, -math.cos(angle) * radius * length)
        cr.stroke()

    hand(hour * math.pi / 6, 0.5, 4.5, ink)
    hand(minute * math.pi / 30, 0.78, 3.2, ink)
    if seconds:
        hand(second * math.pi / 30, 0.88, 1.3, ORANGE)
    cr.arc(0, 0, 3.4 * k, 0, 2 * math.pi)
    cr.set_source_rgb(*(ORANGE if seconds else ink))
    cr.fill()
    cr.arc(0, 0, 1.3 * k, 0, 2 * math.pi)
    cr.set_source_rgb(*face)
    cr.fill()
    cr.restore()


def draw_ring(cr, width, height, progress, rgb=ORANGE, line_width=None):
    """The time left as a ring that empties clockwise from the top."""
    line_width = line_width or max(6, min(width, height) / 28)
    radius = min(width, height) / 2 - line_width / 2 - 1
    cr.save()
    cr.translate(width / 2, height / 2)
    cr.set_line_width(line_width)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.arc(0, 0, radius, 0, 2 * math.pi)
    cr.set_source_rgba(*rgb, 0.2)
    cr.stroke()
    if progress > 0:
        cr.arc(0, 0, radius, -math.pi / 2, -math.pi / 2 + min(1, progress) * 2 * math.pi)
        cr.set_source_rgb(*rgb)
        cr.stroke()
    cr.restore()
