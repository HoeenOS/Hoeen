"""The month, as on macOS: the weeks as rows, the day's number at the top right (today in a red circle), whole-day
events as colored bars, others with a colored dot and their time; "3 more" when a day is full."""

from gi.repository import GObject, Pango

from .common import (Canvas, day_start, format_time, month_start, rounded_rect, same_day, text, text_size, today,
                     week_of, week_start, weekday_name)

HEADER = 30
LINE = 19
TOP = 30


class MonthView(Canvas):
    __gsignals__ = {
        'open-day': (GObject.SignalFlags.RUN_LAST, None, (object,)),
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

    # ---------- what it shows ----------

    def set_date(self, date):
        self.date = day_start(date)
        self.selected = self.date
        self.queue_draw()

    def refresh(self):
        self.queue_draw()

    def step(self, n):
        return month_start(self.date).add_months(n)

    def title(self):
        return self.date.format('%B'), self.date.format('%Y')

    def _weeks(self):
        first = week_of(month_start(self.date))
        last = month_start(self.date).add_months(1).add_days(-1)
        weeks = ((last.to_unix() - first.to_unix()) // 86400 + 7) // 7
        # a whole week more than needed looks emptier than a month with 6 rows: as needed, 5 or 6
        return first, max(5, weeks)

    def range(self):
        first, weeks = self._weeks()
        return first, first.add_days(weeks * 7)

    # ---------- drawing ----------

    def draw(self, cr, width, height):
        p = self.palette
        first, weeks = self._weeks()
        cell_w = width / 7
        cell_h = (height - HEADER) / weeks
        now = today()
        month = self.date.get_month()
        events = self.store.events(first, first.add_days(weeks * 7))

        # the weekdays, right-aligned like the day numbers
        for col in range(7):
            iso = (week_start() - 1 + col) % 7 + 1
            text(cr, self, weekday_name(iso), col * cell_w, 8, p.dim, size=12, weight=Pango.Weight.SEMIBOLD,
                 width=cell_w - 10, align='right')

        capacity = max(1, int((cell_h - TOP - 4) // LINE))
        for row in range(weeks):
            for col in range(7):
                day = first.add_days(row * 7 + col)
                x, y = col * cell_w, HEADER + row * cell_h
                self.add_spot(x, y, cell_w, cell_h, 'cell', day)
                iso = day.get_day_of_week()
                if iso in (6, 7):
                    cr.rectangle(x, y, cell_w, cell_h)
                    cr.set_source_rgba(*p.weekend)
                    cr.fill()
                if same_day(day, self.selected) and not same_day(day, now):
                    cr.rectangle(x, y, cell_w, cell_h)
                    cr.set_source_rgba(*p.selected)
                    cr.fill()
                self._day_number(cr, day, x, y, cell_w, day.get_month() == month, same_day(day, now))
                self._day_events(cr, day, [e for e in events if e.on_day(day)], x, y, cell_w, capacity)

        # the grid's lines
        cr.set_line_width(1)
        cr.set_source_rgba(*p.line)
        for row in range(weeks):
            y = round(HEADER + row * cell_h) + 0.5
            cr.move_to(0, y)
            cr.line_to(width, y)
        for col in range(1, 7):
            x = round(col * cell_w) + 0.5
            cr.move_to(x, HEADER)
            cr.line_to(x, height)
        cr.stroke()

    def _day_number(self, cr, day, x, y, cell_w, in_month, is_today):
        p = self.palette
        number = str(day.get_day_of_month())
        # the first of a month says which
        label = day.format('%-d %b') if day.get_day_of_month() == 1 else number
        size = 14
        if is_today:
            w, h = text_size(self, label, size, Pango.Weight.BOLD)
            pill_w = max(w + 12, 24)
            rounded_rect(cr, x + cell_w - pill_w - 5, y + 4, pill_w, 24, 12)
            cr.set_source_rgb(*p.red)
            cr.fill()
            text(cr, self, label, x + cell_w - pill_w - 5, y + 4 + (24 - h) / 2, (1, 1, 1, 1), size=size,
                 weight=Pango.Weight.BOLD, width=pill_w, align='center', features='tnum')
        else:
            text(cr, self, label, x, y + 7, p.text if in_month else p.faint, size=size,
                 weight=Pango.Weight.MEDIUM, width=cell_w - 10, align='right', features='tnum')

    def _day_events(self, cr, day, events, x, y, cell_w, capacity):
        p = self.palette
        shown = events if len(events) <= capacity else events[:capacity - 1]
        for i, event in enumerate(shown):
            ex, ey, ew, eh = x + 4, y + TOP + i * LINE, cell_w - 8, LINE - 2
            rgb = event.calendar.rgb
            hovered = self.is_hovered('event', event)
            if event.multi_day:
                # a bar, joined to the days before and after
                starts = same_day(event.start, day)
                ends = same_day(event.last_day, day)
                bx = ex - (0 if starts else 4)
                bw = ew + (0 if starts else 4) + (0 if ends else 4)
                rounded_rect(cr, bx, ey, bw, eh, 4 if starts and ends else 0 if not (starts or ends) else 4)
                fill = p.event_fill(rgb)
                cr.set_source_rgba(*fill[:3], min(1, fill[3] + (0.15 if hovered else 0)))
                cr.fill()
                if starts or day.get_day_of_week() == week_start():
                    text(cr, self, event.title, ex + 6, ey + 1, p.event_text(rgb), size=12,
                         weight=Pango.Weight.SEMIBOLD, width=bw - 10)
            else:
                if hovered:
                    rounded_rect(cr, ex, ey, ew, eh, 4)
                    cr.set_source_rgba(*p.hover)
                    cr.fill()
                cr.arc(ex + 7, ey + eh / 2, 3.5, 0, 6.3)
                cr.set_source_rgb(*rgb)
                cr.fill()
                time = format_time(event.start)
                tw, _ = text_size(self, time, 11)
                room = ew - 16
                if room > tw + 50:
                    text(cr, self, time, ex + 14, ey + 2, p.dim, size=11, width=room - 2, align='right',
                         features='tnum')
                    room -= tw + 6
                text(cr, self, event.title, ex + 14, ey + 1, p.text, size=12, width=room)
            self.add_spot(ex, ey, ew, eh, 'event', event)
        if len(events) > len(shown):
            more = len(events) - len(shown)
            ey = y + TOP + len(shown) * LINE
            text(cr, self, f'{more} more', x + 18, ey + 1, p.dim, size=12, weight=Pango.Weight.SEMIBOLD,
                 width=cell_w - 22)
            self.add_spot(x + 4, ey, cell_w - 8, LINE - 2, 'more', day)

    # ---------- clicks ----------

    def _clicked(self, view, kind, value, n_press, button, spot):
        if kind == 'event':
            self.emit('event-clicked', value, spot, n_press)
        elif kind == 'more':
            self.emit('open-day', value)
        elif kind == 'cell':
            self.selected = value
            self.queue_draw()
            self.emit('day-selected', value)
            if n_press == 2:
                self.emit('new-event', value, value.add_days(1), True)

    def new_event_day(self):
        return self.selected
