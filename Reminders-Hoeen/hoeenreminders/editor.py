"""A reminder's details, in a popover at its ⓘ like on macOS: title, notes, a date and a time, repeating, priority,
the flag, the list; Delete. What was changed is kept when the popover closes."""

from gi.repository import GLib, Gtk

from . import store as st


def two_digits(spin):
    spin.set_text(f'{int(spin.get_value()):02d}')
    return True


def row(grid, n, title, widget):
    name = Gtk.Label(label=title, xalign=1)
    name.add_css_class('dim-label')
    grid.attach(name, 0, n, 1, 1)
    grid.attach(widget, 1, n, 1, 1)


class ReminderPopover(Gtk.Popover):
    def __init__(self, page, reminder):
        super().__init__(position=Gtk.PositionType.LEFT)
        self.add_css_class('reminder-popover')
        self.page = page
        self.store = page.store
        self.reminder = reminder
        self.deleted = False
        writable = reminder.list.writable

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=12, margin_bottom=12,
                      margin_start=14, margin_end=14, width_request=320)
        self.title = Gtk.Entry(text=reminder.summary, placeholder_text='Title', editable=writable)
        self.title.add_css_class('popover-title')
        box.append(self.title)
        self.notes = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=6, bottom_margin=6, left_margin=8,
                                  right_margin=8, height_request=60, editable=writable)
        self.notes.get_buffer().set_text(reminder.notes)
        frame = Gtk.Frame(child=self.notes)
        frame.add_css_class('notes-frame')
        box.append(frame)

        grid = Gtk.Grid(column_spacing=12, row_spacing=8)
        due = reminder.due or st.today()

        # the date: on or off, and which
        date_box = Gtk.Box(spacing=8)
        self.has_date = Gtk.Switch(active=reminder.due is not None, valign=Gtk.Align.CENTER)
        self.calendar = Gtk.Calendar()
        self.calendar.select_day(due)
        self.date_button = Gtk.MenuButton(popover=Gtk.Popover(child=self.calendar))
        self.calendar.connect('day-selected', lambda *_: self._sync())
        date_box.append(self.has_date)
        date_box.append(self.date_button)
        row(grid, 0, 'Date', date_box)

        time_box = Gtk.Box(spacing=8)
        self.has_time = Gtk.Switch(active=reminder.has_time, valign=Gtk.Align.CENTER)
        self.hours = Gtk.SpinButton.new_with_range(0, 23, 1)
        self.minutes = Gtk.SpinButton.new_with_range(0, 59, 5)
        hour = due.get_hour() if reminder.has_time else 9
        minute = due.get_minute() if reminder.has_time else 0
        for spin, value in ((self.hours, hour), (self.minutes, minute)):
            spin.set_wrap(True)
            spin.set_value(value)
            spin.connect('output', two_digits)
        time_box.append(self.has_time)
        time_box.append(self.hours)
        time_box.append(Gtk.Label(label=':'))
        time_box.append(self.minutes)
        row(grid, 1, 'Time', time_box)

        self.repeats = [key for key, _, _ in st.REPEATS] + (['custom'] if reminder.repeat() == 'custom' else [])
        self.repeat = Gtk.DropDown(model=Gtk.StringList.new([text for _, text, _ in st.REPEATS]
                                                            + (['Custom'] if 'custom' in self.repeats else [])))
        self.repeat.set_selected(self.repeats.index(reminder.repeat()))
        row(grid, 2, 'Repeat', self.repeat)

        self.priorities = [value for value, _, _ in st.PRIORITIES]
        self.priority = Gtk.DropDown(model=Gtk.StringList.new([text for _, text, _ in st.PRIORITIES]))
        level = st.priority_level(reminder.priority)
        self.priority.set_selected(level)
        row(grid, 3, 'Priority', self.priority)

        self.flag = Gtk.Switch(active=reminder.flagged, halign=Gtk.Align.START)
        row(grid, 4, 'Flag', self.flag)

        self.lists = [l for l in self.store.sorted_lists() if l.writable] or [reminder.list]
        if reminder.list not in self.lists:
            self.lists.insert(0, reminder.list)
        self.list = Gtk.DropDown(model=Gtk.StringList.new([l.name for l in self.lists]))
        self.list.set_selected(self.lists.index(reminder.list))
        row(grid, 5, 'List', self.list)
        box.append(grid)

        if writable:
            delete = Gtk.Button(label='Delete Reminder', halign=Gtk.Align.CENTER, margin_top=4)
            delete.add_css_class('destructive-action')
            delete.connect('clicked', lambda *_: self._delete())
            box.append(delete)
        else:
            box.set_sensitive(False)
        for switch in (self.has_date, self.has_time):
            switch.connect('notify::active', lambda *_: self._sync())
        self.set_child(box)
        self._sync()

    def _date(self):
        picked = self.calendar.get_date()
        return GLib.DateTime.new_local(picked.get_year(), picked.get_month(), picked.get_day_of_month(), 0, 0, 0)

    def _sync(self):
        has_date = self.has_date.get_active()
        if not has_date and self.has_time.get_active():
            self.has_time.set_active(False)
        self.date_button.set_sensitive(has_date)
        self.date_button.set_label(self._date().format('%a %-d %b %Y'))
        self.has_time.set_sensitive(has_date)
        for spin in (self.hours, self.minutes):
            spin.set_sensitive(self.has_time.get_active())
        self.repeat.set_sensitive(has_date)

    def save(self):
        """Called when the popover has closed."""
        if self.deleted or not self.reminder.list.writable:
            return
        due = None
        if self.has_date.get_active():
            due = self._date()
            if self.has_time.get_active():
                self.hours.update()
                self.minutes.update()
                due = due.add_hours(int(self.hours.get_value())).add_minutes(int(self.minutes.get_value()))
        buffer = self.notes.get_buffer()
        fields = {
            'summary': self.title.get_text(),
            'notes': buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False),
            'due': due,
            'has_time': self.has_time.get_active() and due is not None,
            'repeat': self.repeats[self.repeat.get_selected()] if due is not None else 'none',
            'priority': self.priorities[self.priority.get_selected()],
            'flagged': self.flag.get_active(),
        }
        r = self.reminder
        unchanged = (fields['summary'].strip() == r.summary and fields['notes'].strip() == r.notes
                     and fields['flagged'] == r.flagged and st.priority_level(fields['priority'])
                     == st.priority_level(r.priority) and fields['repeat'] == r.repeat()
                     and fields['has_time'] == r.has_time
                     and (due.to_unix() if due else None) == (r.due.to_unix() if r.due else None)
                     and self.lists[self.list.get_selected()] is r.list)
        if not unchanged:
            self.page.save(r, fields, self.lists[self.list.get_selected()])

    def _delete(self):
        self.deleted = True
        self.popdown()
        try:
            self.store.delete(self.reminder)
        except GLib.Error as e:
            self.page.window.toast(f'Could not delete the reminder: {e.message}')
