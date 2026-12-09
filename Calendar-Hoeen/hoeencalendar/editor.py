"""An event's details (a popover at the event, like macOS's) and the editor for a new or changed event: title,
place, whole day, start and end, repeating, a reminder, the calendar, notes. For a repeating event the question
whether only this occurrence or all of them."""

from gi.repository import Adw, GLib, GObject, Gtk, Pango

from . import store as st
from .common import day_start, format_range, format_time


def ask_scope(parent, heading, verb, callback):
    """This occurrence or the whole series: callback('this' | 'all')."""
    dialog = Adw.AlertDialog(heading=heading,
                             body='This is a repeating event. Should only this one change, or every one of them?')
    dialog.add_response('cancel', 'Cancel')
    dialog.add_response('this', f'{verb} Only This Event')
    dialog.add_response('all', f'{verb} All Events')
    dialog.set_response_appearance('all', Adw.ResponseAppearance.SUGGESTED if verb != 'Delete'
                                   else Adw.ResponseAppearance.DESTRUCTIVE)
    dialog.set_close_response('cancel')
    dialog.connect('response', lambda d, response: callback(response) if response != 'cancel' else None)
    dialog.present(parent)


def show_error(parent, message):
    dialog = Adw.AlertDialog(heading='The Calendar Could Not Be Changed', body=message)
    dialog.add_response('ok', 'OK')
    dialog.present(parent)


def delete_event(parent, store, event):
    def run(scope):
        try:
            store.delete(event, scope)
        except GLib.Error as e:
            show_error(parent, e.message)

    if event.recurring:
        ask_scope(parent, 'Delete Event?', 'Delete', run)
    else:
        run('all')


def repeat_text(event):
    key = event.repeat()
    if key == 'none' and event.rid:
        return 'Repeats'
    if key == 'custom':
        return 'Repeats'
    return dict((k, label) for k, label, _ in st.REPEATS).get(key, '') if key != 'none' else ''


def alert_text(seconds):
    return dict(st.ALERTS).get(seconds, 'Reminder') if seconds is not None else ''


class EventPopover(Gtk.Popover):
    """What an event is, at the event: Edit and Delete where its calendar can be changed."""

    def __init__(self, window, event):
        super().__init__(has_arrow=True, position=Gtk.PositionType.RIGHT)
        self.add_css_class('event-popover')
        self.window = window
        self.event = event
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=12, margin_bottom=12,
                      margin_start=14, margin_end=14, width_request=280)

        title = Gtk.Label(label=event.title, xalign=0, wrap=True, max_width_chars=34)
        title.add_css_class('event-popover-title')
        box.append(title)

        calendar = Gtk.Box(spacing=8)
        dot = Gtk.DrawingArea(content_width=10, content_height=10, valign=Gtk.Align.CENTER)
        rgb = event.calendar.rgb
        dot.set_draw_func(lambda a, cr, w, h: (cr.arc(w / 2, h / 2, 5, 0, 6.3), cr.set_source_rgb(*rgb), cr.fill()))
        name = Gtk.Label(label=event.calendar.name, xalign=0)
        name.add_css_class('dim-label')
        calendar.append(dot)
        calendar.append(name)
        box.append(calendar)

        when = Gtk.Label(label=format_range(event), xalign=0, wrap=True)
        box.append(when)
        for icon, value in (('mark-location-symbolic', event.location), ('view-refresh-symbolic', repeat_text(event)),
                            ('alarm-symbolic', alert_text(event.alert()))):
            if value:
                row = Gtk.Box(spacing=8)
                row.append(Gtk.Image(icon_name=icon))
                label = Gtk.Label(label=value, xalign=0, wrap=True, max_width_chars=32)
                row.append(label)
                box.append(row)
        if event.description:
            notes = Gtk.Label(label=event.description, xalign=0, wrap=True, max_width_chars=36, lines=8,
                              ellipsize=Pango.EllipsizeMode.END, selectable=True)
            notes.add_css_class('event-popover-notes')
            box.append(notes)

        if event.calendar.writable:
            buttons = Gtk.Box(spacing=8, halign=Gtk.Align.END, margin_top=4)
            delete = Gtk.Button(label='Delete')
            delete.add_css_class('destructive-action')
            delete.connect('clicked', lambda *_: self._delete())
            edit = Gtk.Button(label='Edit')
            edit.add_css_class('suggested-action')
            edit.connect('clicked', lambda *_: self._edit())
            buttons.append(delete)
            buttons.append(edit)
            box.append(buttons)
        else:
            note = Gtk.Label(label='This calendar can’t be changed here.', xalign=0)
            note.add_css_class('dim-label')
            note.add_css_class('caption')
            box.append(note)
        self.set_child(box)

    def _edit(self):
        self.popdown()
        EventEditor(self.window, self.window.store, self.event).present(self.window)

    def _delete(self):
        self.popdown()
        delete_event(self.window, self.window.store, self.event)


class DateButton(Gtk.MenuButton):
    """A date, chosen in a month that opens below it."""

    __gsignals__ = {'changed': (GObject.SignalFlags.RUN_LAST, None, ())}

    def __init__(self, date):
        super().__init__(valign=Gtk.Align.CENTER)
        self.date = day_start(date)
        self.calendar = Gtk.Calendar()
        self.calendar.connect('day-selected', self._picked)
        popover = Gtk.Popover()
        popover.set_child(self.calendar)
        self.set_popover(popover)
        self._sync()

    def set_date(self, date):
        self.date = day_start(date)
        self._sync()

    def _sync(self):
        self.set_label(self.date.format('%a %-d %b %Y'))
        self.calendar.select_day(self.date)

    def _picked(self, calendar):
        picked = calendar.get_date()
        date = GLib.DateTime.new_local(picked.get_year(), picked.get_month(), picked.get_day_of_month(), 0, 0, 0)
        if date.to_unix() != self.date.to_unix():
            self.date = date
            self.set_label(self.date.format('%a %-d %b %Y'))
            self.get_popover().popdown()
            self.emit('changed')


def two_digits(spin):
    spin.set_text(f'{int(spin.get_value()):02d}')
    return True


class TimeBox(Gtk.MenuButton):
    """A time: a button with it, hours and minutes to turn below."""

    __gsignals__ = {'changed': (GObject.SignalFlags.RUN_LAST, None, ())}

    def __init__(self, hour, minute):
        super().__init__(valign=Gtk.Align.CENTER)
        self.add_css_class('time-button')
        self.hours = Gtk.SpinButton.new_with_range(0, 23, 1)
        self.minutes = Gtk.SpinButton.new_with_range(0, 59, 5)
        box = Gtk.Box(spacing=6, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
        box.add_css_class('time-picker')
        for i, (spin, value) in enumerate(((self.hours, hour), (self.minutes, minute))):
            spin.set_orientation(Gtk.Orientation.VERTICAL)
            spin.set_wrap(True)
            spin.set_numeric(True)
            spin.set_value(value)
            spin.connect('output', two_digits)
            spin.connect('value-changed', lambda *_: self._changed())
            if i:
                box.append(Gtk.Label(label=':'))
            box.append(spin)
        popover = Gtk.Popover()
        popover.set_child(box)
        self.set_popover(popover)
        self._sync()

    def _changed(self):
        self._sync()
        self.emit('changed')

    def _sync(self):
        hour, minute = int(self.hours.get_value()), int(self.minutes.get_value())
        self.set_label(format_time(GLib.DateTime.new_local(2024, 1, 1, hour, minute, 0)))

    def get(self):
        self.hours.update()
        self.minutes.update()
        return int(self.hours.get_value()), int(self.minutes.get_value())

    def set(self, hour, minute):
        self.hours.set_value(hour)
        self.minutes.set_value(minute)
        self._sync()


class EventEditor(Adw.Dialog):
    def __init__(self, window, store, event=None, start=None, end=None, all_day=False):
        super().__init__(title='Edit Event' if event else 'New Event', content_width=480, content_height=700)
        self.window = window
        self.store = store
        self.event = event
        if event:
            start, end, all_day = event.start, event.end, event.all_day
            if all_day:
                end = event.last_day
        else:
            start = start or day_start(GLib.DateTime.new_now_local()).add_hours(9)
            end = end or start.add_hours(1)
            if all_day:
                end = day_start(end.add_seconds(-1)) if end.to_unix() > start.to_unix() else start
        self._timed_start = start if not all_day else day_start(start).add_hours(9)
        self._timed_end = end if not all_day else day_start(start).add_hours(10)

        view = Adw.ToolbarView()
        header = Adw.HeaderBar(show_start_title_buttons=False, show_end_title_buttons=False)
        cancel = Gtk.Button(label='Cancel')
        cancel.connect('clicked', lambda *_: self.close())
        self.save_button = Gtk.Button(label='Save' if event else 'Add')
        self.save_button.add_css_class('suggested-action')
        self.save_button.connect('clicked', lambda *_: self._save())
        header.pack_start(cancel)
        header.pack_end(self.save_button)
        view.add_top_bar(header)

        page = Adw.PreferencesPage()
        what = Adw.PreferencesGroup()
        self.title = Adw.EntryRow(title='Title', text=event.summary if event else '')
        self.title.connect('entry-activated', lambda *_: self._save())
        self.location = Adw.EntryRow(title='Location', text=event.location if event else '')
        what.add(self.title)
        what.add(self.location)
        page.add(what)

        when = Adw.PreferencesGroup()
        self.all_day = Adw.SwitchRow(title='All-Day', active=all_day)
        self.all_day.connect('notify::active', lambda *_: self._sync_all_day())
        when.add(self.all_day)
        self.start_date = DateButton(start)
        self.start_time = TimeBox(start.get_hour(), start.get_minute())
        self.end_date = DateButton(end)
        self.end_time = TimeBox(end.get_hour(), end.get_minute())
        for title, date, time in (('Starts', self.start_date, self.start_time), ('Ends', self.end_date, self.end_time)):
            row = Adw.ActionRow(title=title)
            row.add_suffix(date)
            row.add_suffix(time)
            when.add(row)
        self.start_date.connect('changed', lambda *_: self._start_changed())
        self.start_time.connect('changed', lambda *_: self._start_changed())
        self.end_date.connect('changed', lambda *_: self._check())
        self.end_time.connect('changed', lambda *_: self._check())
        self._length = end.to_unix() - start.to_unix()
        page.add(when)

        more = Adw.PreferencesGroup()
        repeat = event.repeat() if event else 'none'
        self.repeats = [key for key, _, _ in st.REPEATS] + (['custom'] if repeat == 'custom' else [])
        labels = [label for _, label, _ in st.REPEATS] + (['Custom (kept as it is)'] if repeat == 'custom' else [])
        self.repeat = Adw.ComboRow(title='Repeat', model=Gtk.StringList.new(labels))
        self.repeat.set_selected(self.repeats.index(repeat))
        more.add(self.repeat)

        alert = event.alert() if event else None
        self.alerts = [seconds for seconds, _ in st.ALERTS]
        if alert not in self.alerts:
            self.alerts.append(alert)
        alert_labels = [label for _, label in st.ALERTS] + ([f'{alert // 60} Minutes Before']
                                                              if alert not in dict(st.ALERTS) else [])
        self.alert = Adw.ComboRow(title='Alert', model=Gtk.StringList.new(alert_labels))
        self.alert.set_selected(self.alerts.index(alert))
        more.add(self.alert)

        self.calendars = store.writable_calendars()
        current = event.calendar if event else store.default_calendar()
        if current not in self.calendars and current:
            self.calendars.insert(0, current)
        self.calendar = Adw.ComboRow(title='Calendar',
                                     model=Gtk.StringList.new([c.name for c in self.calendars]))
        if current in self.calendars:
            self.calendar.set_selected(self.calendars.index(current))
        more.add(self.calendar)
        page.add(more)

        notes_group = Adw.PreferencesGroup(title='Notes')
        self.notes = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=10, bottom_margin=10,
                                  left_margin=12, right_margin=12, height_request=100)
        self.notes.add_css_class('notes')
        self.notes.get_buffer().set_text(event.description if event else '')
        frame = Gtk.Frame(child=self.notes)
        frame.add_css_class('notes-frame')
        notes_group.add(frame)
        page.add(notes_group)

        if event:
            delete_group = Adw.PreferencesGroup()
            delete = Gtk.Button(label='Delete Event', halign=Gtk.Align.CENTER)
            delete.add_css_class('destructive-action')
            delete.add_css_class('pill')
            delete.connect('clicked', lambda *_: self._delete())
            delete_group.add(delete)
            page.add(delete_group)

        view.set_content(page)
        self.set_child(view)
        self.set_focus(self.title)
        self._sync_all_day()
        self._check()

    # ---------- the times ----------

    def _datetime(self, date_button, time_box):
        if self.all_day.get_active():
            return date_button.date
        hour, minute = time_box.get()
        return date_button.date.add_hours(hour).add_minutes(minute)

    def _sync_all_day(self):
        all_day = self.all_day.get_active()
        self.start_time.set_visible(not all_day)
        self.end_time.set_visible(not all_day)
        self._check()

    def _start_changed(self):
        """A new start moves the end along, like macOS."""
        start = self._datetime(self.start_date, self.start_time)
        end = start.add_seconds(max(0, self._length)) if not self.all_day.get_active() \
            else start.add_days(max(0, self._length // 86400))
        self.end_date.set_date(end)
        self.end_time.set(end.get_hour(), end.get_minute())
        self._check()

    def _check(self):
        start = self._datetime(self.start_date, self.start_time)
        end = self._datetime(self.end_date, self.end_time)
        ok = end.to_unix() >= start.to_unix() if self.all_day.get_active() else end.to_unix() > start.to_unix()
        self.save_button.set_sensitive(ok and bool(self.calendars))
        if ok:
            self._length = end.to_unix() - start.to_unix()

    # ---------- saving ----------

    def _fields(self):
        buffer = self.notes.get_buffer()
        start = self._datetime(self.start_date, self.start_time)
        end = self._datetime(self.end_date, self.end_time)
        return {
            'summary': self.title.get_text(),
            'location': self.location.get_text(),
            'description': buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False),
            'all_day': self.all_day.get_active(),
            'start': start,
            'end': end,
            'repeat': self.repeats[self.repeat.get_selected()],
            'alert': self.alerts[self.alert.get_selected()],
        }

    def _save(self):
        if not self.save_button.get_sensitive():
            return
        fields = self._fields()
        calendar = self.calendars[self.calendar.get_selected()]

        def run(scope):
            try:
                self.store.save(self.event, fields, calendar, scope)
            except GLib.Error as e:
                show_error(self.window, e.message)
                return
            self.window.show_date(fields['start'], keep_view=True)
            self.close()

        if self.event and self.event.recurring and calendar is self.event.calendar:
            ask_scope(self, 'Save Changes?', 'Change', run)
        else:
            run('all')

    def _delete(self):
        self.close()
        delete_event(self.window, self.store, self.event)
