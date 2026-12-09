"""Activity Monitor's graphs at the bottom, like macOS's: the last minutes as filled curves on a dark card."""

import cairo
from gi.repository import Gtk

RED = (1.0, 0.27, 0.23)
BLUE = (0.04, 0.52, 1.0)
GREEN = (0.19, 0.82, 0.35)
ORANGE = (1.0, 0.62, 0.04)


class Graph(Gtk.DrawingArea):
    """series: [(history list, color)], scale: a fixed top (percent) or None to follow the largest value"""

    def __init__(self, series, scale=100.0, stacked=False, floor=0):
        super().__init__(content_width=220, content_height=86, hexpand=True)
        self.series, self.scale, self.stacked, self.floor = series, scale, stacked, floor
        self.add_css_class('activity-graph')
        self.set_draw_func(self._draw)

    def _draw(self, area, cr, width, height):
        cr.set_source_rgba(0, 0, 0, 0.35)
        cr.rectangle(0, 0, width, height)
        cr.fill()
        # the grid of quarters
        cr.set_source_rgba(1, 1, 1, 0.08)
        cr.set_line_width(1)
        for i in (1, 2, 3):
            y = round(height * i / 4) + 0.5
            cr.move_to(0, y)
            cr.line_to(width, y)
        cr.stroke()
        top = self.scale
        if top is None:
            top = max([max(history, default=0) for history, _color in self.series] + [1]) * 1.1
            top = max(top, self.floor)
        # stacked: each curve on the ones before it, the top one drawn first so the lower ones stay visible
        curves, base = [], None
        for history, color in self.series:
            values = list(history)
            if self.stacked and base:
                values = [v + b for v, b in zip(values, base[-len(values):])]
            curves.append((values, color))
            base = values
        for values, color in (reversed(curves) if self.stacked else curves):
            if not values:
                continue
            step = width / max(1, len(values) - 1)
            x0 = width - step * (len(values) - 1)
            cr.move_to(x0, height)
            for i, value in enumerate(values):
                cr.line_to(x0 + i * step, height - min(1, value / top) * height)
            cr.line_to(width, height)
            cr.close_path()
            gradient = cairo.LinearGradient(0, 0, 0, height)
            gradient.add_color_stop_rgba(0, *color, 0.75)
            gradient.add_color_stop_rgba(1, *color, 0.25)
            cr.set_source(gradient)
            cr.fill_preserve()
            cr.set_source_rgba(*color, 1)
            cr.set_line_width(1.2)
            cr.stroke()
