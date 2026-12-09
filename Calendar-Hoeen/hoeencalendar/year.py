"""The year as twelve small months (and the small month of the sidebar): today in a red circle, the shown day marked,
a dot under the days with events."""

from gi.repository import GObject, Gtk, Pango

from .common import (Canvas, day_start, month_start, rounded_rect, same_day, text, text_size, today, week_of,
                     week_start, weekday_name)


def event_days(store, start, end):
    """The days (local midnight, unix) with at least one event."""
    days = set()
    for event in store.events(start, end):
        day = day_start(event.start)
        while day.to_unix() <= event.last_day.to_unix():
            days.add(day.to_unix())
            day = day.add_days(1)
    return days


def draw_month(canvas, cr, x, y, width, height, month, selected, marked, title=True, kind='day'):
    """A month in a box: its name (optional), weekday letters, six rows of days."""
    p = canvas.palette
    now = today()
    top = y
    if title:
        is_now = month.get_month() == now.get_month() and month.get_year() == now.get_year()
        tw, th = text(cr, canvas, month.format('%B'), x + 4, y, p.red if is_now else p.text, size=17,
                      weight=Pango.Weight.BOLD)
        canvas.add_spot(x, y, tw + 8, th, 'month', month)
        top += th + 6
    col_w = width / 7
    row_h = (height - (top - y)) / 7
    size = max(9, min(13, row_h * 0.48))
    for col in range(7):
        iso = (week_start() - 1 + col) % 7 + 1
        text(cr, canvas, weekday_name(iso)[:1], x + col * col_w, top, p.dim, size=size * 0.85,
             weight=Pango.Weight.SEMIBOLD, width=col_w, align='center')
    first = week_of(month)
    for i in range(42):
        day = first.add_days(i)
        if day.get_month() != month.get_month():
            continue
        row, col = divmod(i, 7)
        cx = x + col * col_w
        cy = top + (row + 1) * row_h
        number = str(day.get_day_of_month())
        w, h = text_size(canvas, number, size, Pango.Weight.MEDIUM)
        diameter = min(col_w, row_h) - 2
        circle_x = cx + (col_w - diameter) / 2
        circle_y = cy + (row_h - diameter) / 2
        ink = p.text if day.get_day_of_week() < 6 else p.dim
        if same_day(day, now):
            rounded_rect(cr, circle_x, circle_y, diameter, diameter, diameter / 2)
            cr.set_source_rgb(*p.red)
            cr.fill()
            ink = (1, 1, 1, 1)
        elif selected and same_day(day, selected):
            rounded_rect(cr, circle_x, circle_y, diameter, diameter, diameter / 2)
            cr.set_source_rgba(*p.ink, 0.16)
            cr.fill()
        elif canvas.is_hovered(kind, day):
            rounded_rect(cr, circle_x, circle_y, diameter, diameter, diameter / 2)
            cr.set_source_rgba(*p.hover)
            cr.fill()
        text(cr, canvas, number, cx, cy + (row_h - h) / 2 - (1 if day.to_unix() in marked else 0), ink, size=size,
             weight=Pango.Weight.MEDIUM, width=col_w, align='center', features='tnum')
        if day.to_unix() in marked:
            cr.arc(cx + col_w / 2, cy + row_h / 2 + h / 2 + 1, 1.6, 0, 6.3)
            cr.set_source_rgba(*(ink[:3] if same_day(day, now) else p.ink), 0.6)
            cr.fill()
        canvas.add_spot(cx, cy, col_w, row_h, kind, day)


class YearView(Canvas):
    __gsignals__ = {
        'open-day': (GObject.SignalFlags.RUN_LAST, None, (object,)),
        'open-month': (GObject.SignalFlags.RUN_LAST, None, (object,)),
        'new-event': (GObject.SignalFlags.RUN_LAST, None, (object, object, bool)),
        'event-clicked': (GObject.SignalFlags.RUN_LAST, None, (object, object, int)),
        'day-selected': (GObject.SignalFlags.RUN_LAST, None, (object,)),
    }

    def __init__(self, store):
        super().__init__(hexpand=True, vexpand=True, focusable=True)
        self.store = store
        self.date = today()
        self.selected = self.date
        self.connect('spot-clicked', self._clicked)

    def set_date(self, date):
        self.date = day_start(date)
        self.selected = self.date
        self.queue_draw()

    def refresh(self):
        self.queue_draw()

    def step(self, n):
        return month_start(self.date).add_years(n)

    def title(self):
        return self.date.format('%Y'), ''

    def range(self):
        start = month_start(self.date).add_months(1 - self.date.get_month())
        return start, start.add_years(1)

    def draw(self, cr, width, height):
        start, end = self.range()
        marked = event_days(self.store, start, end)
        cols = 4 if width >= height * 0.9 else 3
        rows = 12 // cols
        pad_x, pad_y = 28, 18
        cell_w = (width - pad_x) / cols
        cell_h = (height - pad_y) / rows
        for i in range(12):
            month = start.add_months(i)
            row, col = divmod(i, cols)
            draw_month(self, cr, pad_x / 2 + col * cell_w + 10, pad_y / 2 + row * cell_h + 6, cell_w - 20,
                       cell_h - 16, month, self.selected, marked)

    def _clicked(self, view, kind, value, n_press, button, spot):
        if kind == 'month':
            self.emit('open-month', value)
        elif kind == 'day':
            self.selected = value
            self.queue_draw()
            self.emit('day-selected', value)
            if n_press == 2:
                self.emit('open-day', value)


class MiniMonth(Gtk.Box):
    """The sidebar's month: arrows to go a month back or on; a click on a day shows it."""

    __gsignals__ = {
        'day-selected': (GObject.SignalFlags.RUN_LAST, None, (object,)),
    }

    def __init__(self, store):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.add_css_class('mini-month')
        self.store = store
        self.month = month_start(today())
        self.selected = today()

        header = Gtk.Box(spacing=2)
        self.label = Gtk.Label(xalign=0, hexpand=True)
        self.label.add_css_class('mini-month-title')
        back = Gtk.Button(icon_name='go-previous-symbolic', tooltip_text='Previous Month')
        on = Gtk.Button(icon_name='go-next-symbolic', tooltip_text='Next Month')
        for button in (back, on):
            button.add_css_class('flat')
            button.add_css_class('circular')
        back.connect('clicked', lambda *_: self.show_month(self.month.add_months(-1)))
        on.connect('clicked', lambda *_: self.show_month(self.month.add_months(1)))
        header.append(self.label)
        header.append(back)
        header.append(on)
        self.append(header)

        self.canvas = Canvas(content_height=190, hexpand=True)
        self.canvas.draw = self._draw
        self.canvas.connect('spot-clicked', self._clicked)
        self.append(self.canvas)
        self.show_month(self.month)

    def show_month(self, month):
        self.month = month_start(month)
        self.label.set_label(self.month.format('%B %Y'))
        self.canvas.queue_draw()

    def select(self, day):
        self.selected = day_start(day)
        if self.selected.get_month() != self.month.get_month() or self.selected.get_year() != self.month.get_year():
            self.show_month(self.selected)
        self.canvas.queue_draw()

    def refresh(self):
        self.canvas.queue_draw()

    def _draw(self, cr, width, height):
        first = week_of(self.month)
        marked = event_days(self.store, first, first.add_days(42))
        draw_month(self.canvas, cr, 0, 0, width, height, self.month, self.selected, marked, title=False)

    def _clicked(self, canvas, kind, value, n_press, button, spot):
        if kind == 'day':
            self.selected = value
            self.canvas.queue_draw()
            self.emit('day-selected', value)
