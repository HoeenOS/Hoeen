"""The week and the day, as on macOS: the days with their dates on top (today in red), whole-day events as bars
across them, below the hours with the events as blocks (side by side where they overlap) and a red line for now."""

from gi.repository import GLib, GObject, Gtk, Pango

from .common import (Canvas, day_start, format_hour, format_time, rounded_rect, same_day, text, text_size, today,
                     week_of)

HOUR = 48
GUTTER = 64
DAY_HEAD = 50
BAR = 20
MAX_BAR_ROWS = 3


class WeekView(Gtk.Box):
    __gsignals__ = {
        'open-day': (GObject.SignalFlags.RUN_LAST, None, (object,)),
        'new-event': (GObject.SignalFlags.RUN_LAST, None, (object, object, bool)),
        'event-clicked': (GObject.SignalFlags.RUN_LAST, None, (object, object, int)),
        'day-selected': (GObject.SignalFlags.RUN_LAST, None, (object,)),
    }

    def __init__(self, store, days=7):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.store = store
        self.days = days
        self.date = today()
        self.selected = self.date
        self._minute_id = 0
        self._scrolled_for = None

        self.header = Header(self)
        self.timeline = Timeline(self)
        self.scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.scrolled.set_child(self.timeline)
        self.append(self.header)
        self.append(Gtk.Separator())
        self.append(self.scrolled)
        for canvas in (self.header, self.timeline):
            canvas.connect('spot-clicked', self._clicked)
        self.connect('map', lambda *_: self._mapped())
        self.connect('unmap', lambda *_: self._stop_clock())

    # ---------- what it shows ----------

    @property
    def first(self):
        return week_of(self.date) if self.days == 7 else day_start(self.date)

    def day_list(self):
        return [self.first.add_days(i) for i in range(self.days)]

    def set_date(self, date):
        self.date = day_start(date)
        self.selected = self.date
        self.refresh()
        self._scroll_to_morning()

    def step(self, n):
        return self.date.add_days(n * self.days)

    def title(self):
        if self.days == 1:
            return self.date.format('%-d %B'), self.date.format('%Y')
        first, last = self.first, self.first.add_days(6)
        if first.get_month() == last.get_month():
            return first.format('%B'), first.format('%Y')
        if first.get_year() == last.get_year():
            return f'{first.format("%b")} – {last.format("%b")}', first.format('%Y')
        return f'{first.format("%b %Y")} – {last.format("%b")}', last.format('%Y')

    def range(self):
        return self.first, self.first.add_days(self.days)

    def refresh(self):
        self.header.layout_bars()
        self.header.queue_draw()
        self.timeline.queue_draw()

    def events(self):
        start, end = self.range()
        return self.store.events(start, end)

    # ---------- scrolling, the clock ----------

    def _mapped(self):
        self.refresh()
        self._scroll_to_morning()
        if not self._minute_id:
            self._minute_id = GLib.timeout_add_seconds(30, self._tick)

    def _tick(self):
        self.timeline.queue_draw()
        return GLib.SOURCE_CONTINUE

    def _stop_clock(self):
        if self._minute_id:
            GLib.source_remove(self._minute_id)
            self._minute_id = 0

    def _scroll_to_morning(self):
        """To an hour before now when today is shown, else to the first event or 8:00."""
        key = (self.first.to_unix(), self.days)
        if self._scrolled_for == key:
            return
        self._scrolled_for = key
        now = GLib.DateTime.new_now_local()
        days = self.day_list()
        if any(same_day(d, now) for d in days):
            hour = max(0, now.get_hour() - 1)
        else:
            timed = [e for e in self.events() if not e.multi_day]
            hour = min([e.start.get_hour() for e in timed] + [8])
        GLib.idle_add(lambda: self.scrolled.get_vadjustment().set_value(hour * HOUR) or GLib.SOURCE_REMOVE)

    # ---------- clicks ----------

    def _clicked(self, canvas, kind, value, n_press, button, spot):
        if kind == 'event':
            self.emit('event-clicked', value, spot, n_press)
        elif kind == 'day-name':
            self.selected = value
            self.refresh()
            if self.days > 1:
                self.emit('open-day', value)
        elif kind == 'more':
            self.emit('open-day', value)
        elif kind == 'bars':
            self.selected = value
            self.refresh()
            self.emit('day-selected', value)
            if n_press == 2:
                self.emit('new-event', value, value.add_days(1), True)
        elif kind == 'none' and canvas is self.timeline:
            x, y = value
            if x < GUTTER:
                return
            width = self.timeline.get_width()
            col = min(self.days - 1, int((x - GUTTER) / ((width - GUTTER) / self.days)))
            day = self.day_list()[col]
            self.selected = day
            self.refresh()
            self.emit('day-selected', day)
            if n_press == 2:
                # the half hour clicked, for an hour
                minutes = int(y / (HOUR / 2)) * 30
                start = day.add_minutes(min(minutes, 23 * 60 + 30))
                self.emit('new-event', start, start.add_hours(1), False)


class Header(Canvas):
    """The days' names and dates, and the bars of whole-day and multi-day events."""

    def __init__(self, week):
        super().__init__(hexpand=True)
        self.week = week
        self.bars = []
        self.overflow = {}
        self.rows = 0
        self.layout_bars()

    def layout_bars(self):
        """Rows for the bars: each event in the first row where it fits."""
        days = self.week.day_list()
        first = days[0]
        rows_end = []
        self.bars = []
        self.overflow = {}
        for event in [e for e in self.week.events() if e.multi_day]:
            start = max(0, (day_start(event.start).to_unix() - first.to_unix()) // 86400)
            end = min(len(days) - 1, (event.last_day.to_unix() - first.to_unix()) // 86400)
            if end < 0 or start > len(days) - 1:
                continue
            row = next((i for i, e in enumerate(rows_end) if e < start), len(rows_end))
            if row == len(rows_end):
                rows_end.append(end)
            else:
                rows_end[row] = end
            self.bars.append((event, row, start, end))
        # too many rows: the last row tells how many more
        if len(rows_end) > MAX_BAR_ROWS:
            for event, row, start, end in self.bars:
                if row >= MAX_BAR_ROWS - 1:
                    for col in range(start, end + 1):
                        self.overflow[col] = self.overflow.get(col, 0) + 1
            self.bars = [bar for bar in self.bars if bar[1] < MAX_BAR_ROWS - 1]
        self.rows = min(len(rows_end), MAX_BAR_ROWS)
        self.set_content_height(DAY_HEAD + max(1, self.rows) * BAR + 8)

    def draw(self, cr, width, height):
        p = self.palette
        days = self.week.day_list()
        col_w = (width - GUTTER) / len(days)
        now = today()

        text(cr, self, 'all-day', 4, DAY_HEAD + 3, p.dim, size=11, width=GUTTER - 12, align='right')
        for i, day in enumerate(days):
            x = GUTTER + i * col_w
            if day.get_day_of_week() in (6, 7):
                cr.rectangle(x, 0, col_w, height)
                cr.set_source_rgba(*p.weekend)
                cr.fill()
            self.add_spot(x, DAY_HEAD - 4, col_w, height - DAY_HEAD + 4, 'bars', day)
            self.add_spot(x, 0, col_w, DAY_HEAD - 4, 'day-name', day)
            # "Mon 14": the number in a red circle today
            name = day.format('%a')
            number = str(day.get_day_of_month())
            is_today = same_day(day, now)
            nw, nh = text_size(self, name, 13, Pango.Weight.MEDIUM)
            dw, dh = text_size(self, number, 20, Pango.Weight.MEDIUM)
            total = nw + 6 + max(dw, 28 if is_today else dw)
            left = x + (col_w - total) / 2 if self.week.days == 7 else x + 12
            text(cr, self, name, left, 15, p.red if is_today else p.dim, size=13, weight=Pango.Weight.MEDIUM)
            nx = left + nw + 6
            if is_today:
                cw = max(dw + 10, 30)
                rounded_rect(cr, nx - 2, 8, cw, 30, 15)
                cr.set_source_rgb(*p.red)
                cr.fill()
                text(cr, self, number, nx - 2, 8 + (30 - dh) / 2, (1, 1, 1, 1), size=20, weight=Pango.Weight.SEMIBOLD,
                     width=cw, align='center', features='tnum')
            else:
                text(cr, self, number, nx, 8 + (30 - dh) / 2, p.text, size=20, weight=Pango.Weight.MEDIUM,
                     features='tnum')
            if self.week.days == 7 and same_day(day, self.week.selected) and not is_today:
                cr.rectangle(x, 0, col_w, height)
                cr.set_source_rgba(*p.selected)
                cr.fill()

        for event, row, start, end in self.bars:
            x = GUTTER + start * col_w + 2
            w = (end - start + 1) * col_w - 4
            y = DAY_HEAD + row * BAR
            rgb = event.calendar.rgb
            rounded_rect(cr, x, y, w, BAR - 3, 4)
            fill = p.event_fill(rgb)
            cr.set_source_rgba(*fill[:3], min(1, fill[3] + (0.15 if self.is_hovered('event', event) else 0)))
            cr.fill()
            text(cr, self, event.title, x + 6, y + 1, p.event_text(rgb), size=12, weight=Pango.Weight.SEMIBOLD,
                 width=w - 10)
            self.add_spot(x, y, w, BAR - 3, 'event', event)
        for col, count in self.overflow.items():
            x = GUTTER + col * col_w + 6
            y = DAY_HEAD + (MAX_BAR_ROWS - 1) * BAR
            text(cr, self, f'{count} more', x, y + 1, p.dim, size=12, weight=Pango.Weight.SEMIBOLD, width=col_w - 10)
            self.add_spot(x - 4, y, col_w - 4, BAR - 3, 'more', days[col])

        cr.set_line_width(1)
        cr.set_source_rgba(*p.line)
        for i in range(len(days) + 1):
            x = round(GUTTER + i * col_w) + 0.5
            cr.move_to(x, DAY_HEAD - 6)
            cr.line_to(x, height)
        cr.stroke()


class Timeline(Canvas):
    """The hours of the days, with the events at their times."""

    def __init__(self, week):
        super().__init__(hexpand=True, content_height=24 * HOUR)
        self.week = week

    def draw(self, cr, width, height):
        p = self.palette
        days = self.week.day_list()
        col_w = (width - GUTTER) / len(days)
        now = GLib.DateTime.new_now_local()

        for i, day in enumerate(days):
            if day.get_day_of_week() in (6, 7):
                cr.rectangle(GUTTER + i * col_w, 0, col_w, height)
                cr.set_source_rgba(*p.weekend)
                cr.fill()

        # the hours, a faint line at every half
        now_y = (now.get_hour() + now.get_minute() / 60) * HOUR
        showing_today = any(same_day(d, now) for d in days)
        for hour in range(24):
            y = hour * HOUR
            if hour and not (showing_today and abs(y - now_y) < 10):
                text(cr, self, format_hour(hour), 0, y - 8, p.dim, size=11, width=GUTTER - 10, align='right',
                     features='tnum')
        cr.set_line_width(1)
        cr.set_source_rgba(*p.line)
        for hour in range(1, 24):
            y = round(hour * HOUR) + 0.5
            cr.move_to(GUTTER - 6, y)
            cr.line_to(width, y)
        cr.stroke()
        cr.set_source_rgba(*p.line[:3], p.line[3] * 0.45)
        for hour in range(24):
            y = round(hour * HOUR + HOUR / 2) + 0.5
            cr.move_to(GUTTER, y)
            cr.line_to(width, y)
        cr.stroke()
        cr.set_source_rgba(*p.line)
        for i in range(len(days) + 1):
            x = round(GUTTER + i * col_w) + 0.5
            cr.move_to(x, 0)
            cr.line_to(x, height)
        cr.stroke()

        events = [e for e in self.week.events() if not e.multi_day]
        for i, day in enumerate(days):
            self._day(cr, [e for e in events if e.on_day(day)], day, GUTTER + i * col_w, col_w)

        if showing_today:
            col = next(i for i, d in enumerate(days) if same_day(d, now))
            cr.set_source_rgba(*p.red, 0.35)
            cr.set_line_width(1)
            cr.move_to(GUTTER, now_y)
            cr.line_to(width, now_y)
            cr.stroke()
            cr.set_source_rgb(*p.red)
            cr.set_line_width(2)
            cr.move_to(GUTTER + col * col_w, now_y)
            cr.line_to(GUTTER + (col + 1) * col_w, now_y)
            cr.stroke()
            cr.arc(GUTTER + col * col_w, now_y, 4.5, 0, 6.3)
            cr.fill()
            label = format_time(now)
            lw, lh = text_size(self, label, 11, Pango.Weight.BOLD)
            text(cr, self, label, 0, now_y - lh / 2, (*p.red, 1), size=11, weight=Pango.Weight.BOLD,
                 width=GUTTER - 10, align='right', features='tnum')

    def _day(self, cr, events, day, x, col_w):
        """Overlapping events side by side, each group as wide as it needs."""
        p = self.palette
        placed = []
        group = []
        group_end = 0

        def flush():
            columns = max((c for _, c in group), default=-1) + 1
            for event, col in group:
                placed.append((event, col, columns))

        for event in sorted(events, key=lambda e: (e.start.to_unix(), -e.end.to_unix())):
            start = max(event.start.to_unix(), day.to_unix())
            if group and start >= group_end:
                flush()
                group = []
                group_end = 0
            used = {c for e, c in group if e.end.to_unix() > start}
            col = next(c for c in range(len(group) + 1) if c not in used)
            group.append((event, col))
            group_end = max(group_end, event.end.to_unix())
        if group:
            flush()

        for event, col, columns in placed:
            begin = max(event.start.to_unix(), day.to_unix())
            finish = min(max(event.end.to_unix(), begin + 15 * 60), day.add_days(1).to_unix())
            y = (begin - day.to_unix()) / 3600 * HOUR
            h = max(18, (finish - begin) / 3600 * HOUR - 2)
            w = (col_w - 6) / columns
            ex = x + 2 + col * w
            rgb = event.calendar.rgb
            hovered = self.is_hovered('event', event)
            rounded_rect(cr, ex, y + 1, w - 2, h, 5)
            fill = p.event_fill(rgb)
            cr.set_source_rgba(*fill[:3], min(1, fill[3] + (0.15 if hovered else 0)))
            cr.fill()
            rounded_rect(cr, ex, y + 1, 3, h, 1.5)
            cr.set_source_rgb(*rgb)
            cr.fill()
            ink = p.event_text(rgb)
            if h >= 34:
                tw, th = text(cr, self, event.title, ex + 8, y + 4, ink, size=12, weight=Pango.Weight.SEMIBOLD,
                              width=w - 14, wrap=True, height=max(14, h - 24))
                detail = format_time(event.start) + (f'  {event.location}' if event.location else '')
                text(cr, self, detail, ex + 8, y + 4 + th, (*ink[:3], 0.8), size=11, width=w - 14,
                     features='tnum')
            else:
                text(cr, self, f'{event.title}  {format_time(event.start)}', ex + 8, y + (h - 14) / 2, ink, size=11,
                     weight=Pango.Weight.SEMIBOLD, width=w - 14)
            self.add_spot(ex, y + 1, w - 2, h, 'event', event)
