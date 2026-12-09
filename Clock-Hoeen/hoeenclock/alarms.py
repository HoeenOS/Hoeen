"""Alarms: a list like an iPhone's (the time big, the label and the days below, a switch), an editor for the time,
the days it repeats and the label. GNOME Shell rings them (Widgets Hoeen): with the app closed too."""

from gi.repository import Adw, GLib, Gtk, Pango

from . import store


def two_digits(spin):
    spin.set_text(f'{int(spin.get_value()):02d}')
    return True


class AlarmRow(Gtk.ListBoxRow):
    def __init__(self, page, alarm):
        super().__init__(activatable=True)
        self.alarm = alarm
        self.add_css_class('alarm-row')
        box = Gtk.Box(spacing=12, margin_top=10, margin_bottom=10, margin_start=16, margin_end=16)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        time = Gtk.Label(label=store.format_hm(alarm['hour'], alarm['minute']), xalign=0)
        time.add_css_class('alarm-time')
        what = ', '.join(part for part in (alarm.get('label') or 'Alarm', store.days_text(alarm.get('days', [])))
                         if part)
        label = Gtk.Label(label=what, xalign=0, ellipsize=Pango.EllipsizeMode.END)
        label.add_css_class('alarm-label')
        text.append(time)
        text.append(label)
        if alarm.get('enabled') and (alarm.get('snooze') or 0) > GLib.get_real_time() // store.USEC:
            snoozed = Gtk.Label(label=f'Snoozed until {store.format_clock(GLib.DateTime.new_from_unix_local(alarm["snooze"]))}',
                                xalign=0)
            snoozed.add_css_class('alarm-snoozed')
            text.append(snoozed)
        switch = Gtk.Switch(active=bool(alarm.get('enabled')), valign=Gtk.Align.CENTER)
        switch.connect('notify::active', lambda s, _: page.set_enabled(alarm['id'], s.get_active()))
        box.append(text)
        box.append(switch)
        self.set_child(box)
        if not alarm.get('enabled'):
            self.add_css_class('off')


class AlarmsPage(Gtk.Box):
    def __init__(self, settings):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.settings = settings
        self._minute_id = 0

        self.next = Gtk.Label(margin_top=18, margin_bottom=6)
        self.next.add_css_class('alarms-next')

        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, valign=Gtk.Align.START)
        self.list.add_css_class('boxed-list')
        self.list.connect('row-activated', lambda box, row: self.edit(row.alarm))
        clamp = Adw.Clamp(maximum_size=560, margin_start=18, margin_end=18, margin_bottom=24)
        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        column.append(self.next)
        column.append(self.list)
        clamp.set_child(column)
        scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scrolled.set_child(clamp)

        add = Gtk.Button(label='Add Alarm', halign=Gtk.Align.CENTER)
        add.add_css_class('pill')
        add.add_css_class('suggested-action')
        add.connect('clicked', lambda *_: self.edit(None))
        self.empty = Adw.StatusPage(icon_name='alarm-symbolic', title='No Alarms',
                                    description='They ring also while Clock is closed.', child=add, vexpand=True)

        self.stack = Gtk.Stack(vexpand=True)
        self.stack.add_named(scrolled, 'list')
        self.stack.add_named(self.empty, 'empty')
        self.append(self.stack)

        settings.connect('changed::alarms', lambda *_: self.rebuild())
        settings.connect('changed::snooze-minutes', lambda *_: self.rebuild())
        # "in 7 h 12 min" stays right
        self.connect('map', lambda *_: self._start())
        self.connect('unmap', lambda *_: self._stop())
        self.rebuild()

    @property
    def alarms(self):
        return store.load(self.settings, 'alarms')

    def _sorted(self):
        return sorted(self.alarms, key=lambda a: (a.get('hour', 0), a.get('minute', 0)))

    def rebuild(self):
        self.list.remove_all()
        alarms = self._sorted()
        for alarm in alarms:
            self.list.append(AlarmRow(self, alarm))
        self.stack.set_visible_child_name('list' if alarms else 'empty')
        self._update_next()

    def _update_next(self):
        now = GLib.DateTime.new_now_local()
        rings = [r for r in (store.next_ring(a, now) for a in self.alarms) if r]
        if rings:
            when = min(rings, key=lambda r: r.to_unix())
            day = 'today' if when.get_day_of_year() == now.get_day_of_year() else \
                'tomorrow' if when.get_day_of_year() == now.add_days(1).get_day_of_year() else when.format('%A')
            self.next.set_label(f'Next alarm {day} at {store.format_clock(when)}, {store.until_text(when, now)}')
        else:
            self.next.set_label('No alarm is on')

    def _start(self):
        self._update_next()
        if not self._minute_id:
            self._minute_id = GLib.timeout_add_seconds(30, self._tick)

    def _tick(self):
        self._update_next()
        return GLib.SOURCE_CONTINUE

    def _stop(self):
        if self._minute_id:
            GLib.source_remove(self._minute_id)
            self._minute_id = 0

    def _save(self, alarms):
        store.save(self.settings, 'alarms', alarms)

    def set_enabled(self, alarm_id, enabled):
        alarms = self.alarms
        for alarm in alarms:
            if alarm['id'] == alarm_id and bool(alarm.get('enabled')) != enabled:
                alarm['enabled'] = enabled
                alarm['snooze'] = 0
                # rebuilding the list under the switch would end its animation
                GLib.idle_add(lambda: self._save(alarms) or GLib.SOURCE_REMOVE)

    def put(self, alarm):
        alarms = [a for a in self.alarms if a['id'] != alarm['id']]
        self._save(alarms + [alarm])

    def delete(self, alarm_id):
        self._save([a for a in self.alarms if a['id'] != alarm_id])

    def edit(self, alarm):
        AlarmEditor(self, alarm).present(self.get_root())


class AlarmEditor(Adw.Dialog):
    def __init__(self, page, alarm):
        super().__init__(title='Edit Alarm' if alarm else 'Add Alarm', content_width=420)
        self.page = page
        now = GLib.DateTime.new_now_local()
        self.alarm = dict(alarm) if alarm else {
            'id': store.new_id(), 'hour': now.add_hours(1).get_hour(), 'minute': 0, 'days': [], 'label': '',
            'enabled': True, 'snooze': 0,
        }
        self.h24 = store.uses_24h()

        view = Adw.ToolbarView()
        header = Adw.HeaderBar(show_start_title_buttons=False, show_end_title_buttons=False)
        cancel = Gtk.Button(label='Cancel')
        cancel.connect('clicked', lambda *_: self.close())
        save = Gtk.Button(label='Save' if alarm else 'Add')
        save.add_css_class('suggested-action')
        save.connect('clicked', lambda *_: self._save())
        header.pack_start(cancel)
        header.pack_end(save)
        view.add_top_bar(header)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=12, margin_bottom=24,
                          margin_start=24, margin_end=24)

        # the time: hours and minutes, big, wrapping around
        picker = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        picker.add_css_class('time-picker')
        hour = self.alarm['hour']
        self.pm = hour >= 12
        shown = hour if self.h24 else (hour % 12 or 12)
        self.hours = Gtk.SpinButton.new_with_range(0 if self.h24 else 1, 23 if self.h24 else 12, 1)
        self.minutes = Gtk.SpinButton.new_with_range(0, 59, 1)
        for spin, value in ((self.hours, shown), (self.minutes, self.alarm['minute'])):
            spin.set_orientation(Gtk.Orientation.VERTICAL)
            spin.set_wrap(True)
            spin.set_numeric(True)
            spin.set_value(value)
            spin.connect('output', two_digits)
            spin.connect('activate', lambda *_: self._save())
        colon = Gtk.Label(label=':')
        colon.add_css_class('time-picker-colon')
        picker.append(self.hours)
        picker.append(colon)
        picker.append(self.minutes)
        if not self.h24:
            ampm = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, spacing=4)
            ampm.add_css_class('linked')
            self.am_button = Gtk.ToggleButton(label='AM', active=not self.pm)
            self.pm_button = Gtk.ToggleButton(label='PM', active=self.pm, group=self.am_button)
            ampm.append(self.am_button)
            ampm.append(self.pm_button)
            picker.append(ampm)
        content.append(picker)

        # the days it repeats
        days_title = Gtk.Label(label='Repeat', xalign=0)
        days_title.add_css_class('heading')
        content.append(days_title)
        days = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER, homogeneous=True)
        self.day_buttons = {}
        for day in store.week_days():
            button = Gtk.ToggleButton(label=store.weekday_name(day)[:2], active=day in self.alarm.get('days', []),
                                      tooltip_text=store.weekday_name(day, '%A'))
            button.add_css_class('day-toggle')
            button.add_css_class('circular')
            button.connect('toggled', lambda *_: self._sync_repeat())
            self.day_buttons[day] = button
            days.append(button)
        content.append(days)
        self.repeat = Gtk.Label(xalign=0.5)
        self.repeat.add_css_class('dim-label')
        self.repeat.add_css_class('caption')
        content.append(self.repeat)
        self._sync_repeat()

        group = Adw.PreferencesGroup()
        self.label = Adw.EntryRow(title='Label', text=self.alarm.get('label', ''))
        self.label.connect('entry-activated', lambda *_: self._save())
        group.add(self.label)
        snooze = Adw.SpinRow.new_with_range(1, 60, 1)
        snooze.set_title('Snooze')
        snooze.set_subtitle('Minutes, for every alarm')
        page.settings.bind('snooze-minutes', snooze, 'value', 0)
        group.add(snooze)
        content.append(group)

        if alarm:
            delete = Gtk.Button(label='Delete Alarm', halign=Gtk.Align.CENTER)
            delete.add_css_class('destructive-action')
            delete.add_css_class('pill')
            delete.connect('clicked', lambda *_: self._delete())
            content.append(delete)

        view.set_content(content)
        self.set_child(view)
        self.set_default_widget(save)

    def _days(self):
        return sorted(day for day, button in self.day_buttons.items() if button.get_active())

    def _sync_repeat(self):
        days = self._days()
        self.repeat.set_label(store.days_text(days) or 'Once')

    def _hour(self):
        hour = int(self.hours.get_value())
        if self.h24:
            return hour
        return hour % 12 + (12 if self.pm_button.get_active() else 0)

    def _save(self):
        self.hours.update()
        self.minutes.update()
        self.alarm.update({
            'hour': self._hour(),
            'minute': int(self.minutes.get_value()),
            'days': self._days(),
            'label': self.label.get_text().strip(),
            'enabled': True,
            'snooze': 0,
        })
        self.page.put(self.alarm)
        self.close()

    def _delete(self):
        self.page.delete(self.alarm['id'])
        self.close()
