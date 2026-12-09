"""The reminders: the task lists of evolution-data-server (the same lists GNOME's other apps and online accounts use),
their reminders (iCalendar VTODOs) with a due date, priority, a flag and repeating; the smart lists Today, Scheduled,
All, Flagged and Completed. Without GTK, so the reminders service (Widgets Hoeen's widget, the notifications) uses it
too."""

import gi

gi.require_version('EDataServer', '1.2')
gi.require_version('ECal', '2.0')
# libical 4 (Arch), else 3 (Fedora, whose evolution-data-server is built on it): the same API, but for a few names
try:
    gi.require_version('ICalGLib', '4.0')
except ValueError:
    gi.require_version('ICalGLib', '3.0')
from gi.repository import ECal, EDataServer, Gio, GLib, GObject, ICalGLib  # noqa: E402

SCHEMA = 'io.github.rettungsreifen.Reminders'
TASK_LIST = EDataServer.SOURCE_EXTENSION_TASK_LIST
FLAG = 'X-HOEEN-FLAGGED'
CHANGED_DELAY_MSEC = 150
DEFAULT_COLOR = '#0a84ff'

SMART = {
    'today': ('Today', '#0a84ff', 'x-office-calendar-symbolic'),
    'scheduled': ('Scheduled', '#ff453a', 'alarm-symbolic'),
    'all': ('All', '#98989d', 'hoeen-inbox-symbolic'),
    'flagged': ('Flagged', '#ff9f0a', 'hoeen-flag-symbolic'),
    'completed': ('Completed', '#8e8e93', 'object-select-symbolic'),
}
# iCalendar's 1 (high) … 9 (low); 0 none
PRIORITIES = [(0, 'None', ''), (9, 'Low', '!'), (5, 'Medium', '!!'), (1, 'High', '!!!')]
REPEATS = [
    ('none', 'Never', None),
    ('daily', 'Every Day', 'FREQ=DAILY'),
    ('weekdays', 'Weekdays', 'FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR'),
    ('weekly', 'Every Week', 'FREQ=WEEKLY'),
    ('biweekly', 'Every 2 Weeks', 'FREQ=WEEKLY;INTERVAL=2'),
    ('monthly', 'Every Month', 'FREQ=MONTHLY'),
    ('yearly', 'Every Year', 'FREQ=YEARLY'),
]


def settings():
    schema = Gio.SettingsSchemaSource.get_default().lookup(SCHEMA, True)
    return Gio.Settings.new_full(schema, None, None) if schema else None


def local_zone():
    return ECal.util_get_system_timezone() or ICalGLib.Timezone.get_utc_timezone()


def day_start(dt):
    return GLib.DateTime.new_local(dt.get_year(), dt.get_month(), dt.get_day_of_month(), 0, 0, 0)


def today():
    return day_start(GLib.DateTime.new_now_local())


def hex_rgb(color):
    color = (color or DEFAULT_COLOR).lstrip('#')
    try:
        return tuple(int(color[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return hex_rgb(DEFAULT_COLOR)


def priority_level(value):
    """0 none, 1 low, 2 medium, 3 high."""
    if not value:
        return 0
    if value <= 4:
        return 3
    if value == 5:
        return 2
    return 1


class TaskList:
    def __init__(self, store, source, group):
        self.store = store
        self.source = source
        self.uid = source.get_uid()
        self.group = group
        self.client = None
        self.view = None
        self.read_only = True

    @property
    def name(self):
        return self.source.get_display_name()

    @property
    def color(self):
        color = self.source.get_extension(TASK_LIST).get_color()
        return color if color and color.startswith('#') else DEFAULT_COLOR

    @property
    def rgb(self):
        return hex_rgb(self.color)

    @property
    def writable(self):
        return self.client is not None and not self.read_only

    @property
    def removable(self):
        return self.source.get_removable()


class Reminder:
    def __init__(self, task_list, comp):
        self.list = task_list
        self.comp = comp
        self.uid = comp.get_uid()
        self.summary = comp.get_summary() or ''
        self.notes = comp.get_description() or ''
        due = comp.get_due()
        self.due = None
        self.has_time = False
        if due and not due.is_null_time():
            if due.is_date():
                self.due = GLib.DateTime.new_local(due.get_year(), due.get_month(), due.get_day(), 0, 0, 0)
            else:
                zone = due.get_timezone() or local_zone()
                self.due = GLib.DateTime.new_from_unix_local(due.as_timet_with_zone(zone))
                self.has_time = True
        status = comp.get_status()
        completed = comp.get_first_property(ICalGLib.PropertyKind.COMPLETED_PROPERTY)
        self.completed = status == ICalGLib.PropertyStatus.COMPLETED or completed is not None
        self.completed_at = None
        if completed:
            t = completed.get_completed()
            self.completed_at = t.as_timet_with_zone(t.get_timezone() or ICalGLib.Timezone.get_utc_timezone())
        prop = comp.get_first_property(ICalGLib.PropertyKind.PRIORITY_PROPERTY)
        self.priority = prop.get_priority() if prop else 0
        self.flagged = self._x(FLAG) == 'TRUE'
        created = comp.get_first_property(ICalGLib.PropertyKind.CREATED_PROPERTY)
        self.created = created.get_created().as_timet() if created else 0

    def _x(self, name):
        prop = self.comp.get_first_property(ICalGLib.PropertyKind.X_PROPERTY)
        while prop:
            if prop.get_x_name() == name:
                return prop.get_x()
            prop = self.comp.get_next_property(ICalGLib.PropertyKind.X_PROPERTY)
        return None

    @property
    def key(self):
        return (self.list.uid, self.uid)

    @property
    def title(self):
        return self.summary or 'New Reminder'

    @property
    def overdue(self):
        if self.completed or self.due is None:
            return False
        if self.has_time:
            return self.due.to_unix() < GLib.DateTime.new_now_local().to_unix()
        return self.due.to_unix() < today().to_unix()

    @property
    def due_today(self):
        return self.due is not None and self.due.to_unix() < today().add_days(1).to_unix()

    def repeat(self):
        prop = self.comp.get_first_property(ICalGLib.PropertyKind.RRULE_PROPERTY)
        if prop is None:
            return 'none'
        rule = prop.get_rrule().to_string()
        for key, _, text in REPEATS:
            if text == rule:
                return key
        return 'custom'

    def due_text(self):
        """Today, 18:00 · Tomorrow · Mon 14 Oct · 12.10.2025 (a year off)."""
        if self.due is None:
            return ''
        day = day_start(self.due)
        days = round((day.to_unix() - today().to_unix()) / 86400)
        if days == 0:
            text = 'Today'
        elif days == 1:
            text = 'Tomorrow'
        elif days == -1:
            text = 'Yesterday'
        elif -7 < days < 7:
            text = self.due.format('%A')
        elif self.due.get_year() == today().get_year():
            text = self.due.format('%a %-d %b')
        else:
            text = self.due.format('%-d %b %Y')
        if self.has_time:
            twelve = Gio.Settings.new('org.gnome.desktop.interface').get_string('clock-format') == '12h'
            text += ', ' + self.due.format('%-I:%M %p' if twelve else '%H:%M')
        return text

    def as_json(self):
        return {
            'uid': self.uid, 'list': self.list.uid, 'summary': self.title, 'notes': self.notes,
            'due': self.due.to_unix() if self.due else None, 'hasTime': self.has_time, 'dueText': self.due_text(),
            'overdue': self.overdue, 'completed': self.completed, 'flagged': self.flagged,
            'priority': priority_level(self.priority), 'color': self.list.color,
        }


class Store(GObject.Object):
    __gsignals__ = {
        'lists-changed': (GObject.SignalFlags.RUN_LAST, None, ()),
        'changed': (GObject.SignalFlags.RUN_LAST, None, ()),
    }

    def __init__(self, settings=None):
        super().__init__()
        self.settings = settings
        self.lists = {}
        self._cache = None
        self._changed_id = 0
        self._cancellable = Gio.Cancellable()
        self.registry = EDataServer.SourceRegistry.new_sync(None)
        for signal in ('source-added', 'source-removed', 'source-changed', 'source-enabled', 'source-disabled'):
            self.registry.connect(signal, lambda *_: self._reload())
        self._reload()

    # ---------- lists ----------

    def _group(self, source):
        parent = self.registry.ref_source(source.get_parent()) if source.get_parent() else None
        return parent.get_display_name() if parent else 'Other'

    def _reload(self):
        sources = {s.get_uid(): s for s in self.registry.list_sources(TASK_LIST) if s.get_enabled()}
        for uid in list(self.lists):
            if uid not in sources:
                task_list = self.lists.pop(uid)
                if task_list.view:
                    task_list.view.stop()
        for uid, source in sources.items():
            if uid not in self.lists:
                task_list = TaskList(self, source, self._group(source))
                self.lists[uid] = task_list
                ECal.Client.connect(source, ECal.ClientSourceType.TASKS, 30, self._cancellable, self._connected,
                                    task_list)
        self._invalidate()
        self.emit('lists-changed')

    def _connected(self, source, result, task_list):
        try:
            client = ECal.Client.connect_finish(result)
        except GLib.Error as e:
            print(f'list {task_list.name}: {e.message}')
            return
        if self.lists.get(task_list.uid) is not task_list:
            return
        task_list.client = client
        task_list.read_only = client.is_readonly()
        # (ECal.Client.connect is its own: connecting to a list)
        GObject.Object.connect(client, 'notify::readonly', lambda c, _: self._readonly(task_list))
        client.get_view('#t', self._cancellable, self._got_view, task_list)
        self._invalidate()
        self.emit('lists-changed')

    def _readonly(self, task_list):
        task_list.read_only = task_list.client.is_readonly()
        self.emit('lists-changed')

    def _got_view(self, client, result, task_list):
        try:
            ok, view = client.get_view_finish(result)
        except GLib.Error:
            return
        task_list.view = view
        for signal in ('objects-added', 'objects-modified', 'objects-removed'):
            view.connect(signal, lambda *_: self._invalidate())
        view.start()

    def sorted_lists(self):
        return sorted(self.lists.values(), key=lambda l: (l.group != 'On This Computer', l.group, l.name.lower()))

    def default_list(self):
        writable = [l for l in self.sorted_lists() if l.writable]
        default = self.registry.ref_default_task_list()
        for task_list in writable:
            if default and task_list.uid == default.get_uid():
                return task_list
        return writable[0] if writable else None

    def new_list(self, name, color):
        source = EDataServer.Source.new(None, None)
        source.set_display_name(name)
        source.set_parent('local-stub')
        extension = source.get_extension(TASK_LIST)
        extension.set_backend_name('local')
        extension.set_color(color)
        self.registry.commit_source_sync(source, None)
        return source.get_uid()

    def change_list(self, task_list, name=None, color=None):
        if name:
            task_list.source.set_display_name(name)
        if color:
            task_list.source.get_extension(TASK_LIST).set_color(color)
        task_list.source.write_sync(None)

    def delete_list(self, task_list):
        task_list.source.remove_sync(None)

    # ---------- reminders ----------

    def _invalidate(self):
        self._cache = None
        if not self._changed_id:
            self._changed_id = GLib.timeout_add(CHANGED_DELAY_MSEC, self._emit_changed)

    def _emit_changed(self):
        self._changed_id = 0
        self.emit('changed')
        return GLib.SOURCE_REMOVE

    def reminders(self):
        """Every reminder of every list."""
        if self._cache is not None:
            return self._cache
        found = []
        for task_list in self.lists.values():
            if task_list.client is None:
                continue
            try:
                ok, comps = task_list.client.get_object_list_as_comps_sync('#t', None)
            except GLib.Error as e:
                print(f'list {task_list.name}: {e.message}')
                continue
            for comp in comps or []:
                found.append(Reminder(task_list, comp.get_icalcomponent()))
        self._cache = found
        return found

    @staticmethod
    def _order(reminder):
        # the undone first, those with a date by it, then in the order they came
        return (reminder.completed, reminder.due is None, reminder.due.to_unix() if reminder.due else 0,
                reminder.created, reminder.title.lower())

    def in_list(self, which, show_completed=False, search=''):
        """The reminders of a list (its uid) or a smart list ('today', 'scheduled', 'all', 'flagged',
        'completed')."""
        reminders = self.reminders()
        if search:
            needle = search.casefold()
            reminders = [r for r in reminders if needle in r.summary.casefold() or needle in r.notes.casefold()]
        if which == 'completed':
            return sorted([r for r in reminders if r.completed], key=lambda r: -(r.completed_at or 0))
        if which == 'today':
            chosen = [r for r in reminders if r.due_today and (not r.completed or show_completed)]
        elif which == 'scheduled':
            chosen = [r for r in reminders if r.due is not None and (not r.completed or show_completed)]
        elif which == 'all':
            chosen = [r for r in reminders if not r.completed or show_completed]
        elif which == 'flagged':
            chosen = [r for r in reminders if r.flagged and (not r.completed or show_completed)]
        else:
            chosen = [r for r in reminders if r.list.uid == which and (not r.completed or show_completed)]
        return sorted(chosen, key=self._order)

    def count(self, which):
        return len(self.in_list(which))

    def title(self, which):
        if which in SMART:
            return SMART[which][0], SMART[which][1]
        task_list = self.lists.get(which)
        return (task_list.name, task_list.color) if task_list else ('Reminders', DEFAULT_COLOR)

    # ---------- changing ----------

    def save(self, reminder, fields, task_list):
        """A new reminder (None) or a change: fields {summary, notes, due (GLib.DateTime or None), has_time,
        priority, flagged, repeat}."""
        if reminder is None:
            comp = ICalGLib.Component.new_vtodo()
            comp.set_uid(EDataServer.util_generate_uid())
            now = ICalGLib.Time.new_current_with_zone(ICalGLib.Timezone.get_utc_timezone())
            comp.add_property(ICalGLib.Property.new_dtstamp(now))
            comp.add_property(ICalGLib.Property.new_created(now))
            comp.set_status(ICalGLib.PropertyStatus.NEEDSACTION)
        else:
            comp = reminder.comp.clone()
        self._apply(comp, fields, task_list)
        client = task_list.client
        if reminder is None:
            client.create_object_sync(comp, ECal.OperationFlags.NONE, None)
        elif reminder.list is not task_list:
            client.create_object_sync(comp, ECal.OperationFlags.NONE, None)
            reminder.list.client.remove_object_sync(reminder.uid, None, ECal.ObjModType.ALL, ECal.OperationFlags.NONE,
                                                    None)
        else:
            client.modify_object_sync(comp, ECal.ObjModType.ALL, ECal.OperationFlags.NONE, None)
        self._invalidate()
        return comp.get_uid()

    def _remove_all(self, comp, kind):
        prop = comp.get_first_property(kind)
        while prop:
            comp.remove_property(prop)
            prop = comp.get_first_property(kind)

    def _apply(self, comp, fields, task_list):
        if 'summary' in fields:
            comp.set_summary(fields['summary'].strip())
        if 'notes' in fields:
            self._remove_all(comp, ICalGLib.PropertyKind.DESCRIPTION_PROPERTY)
            if fields['notes'].strip():
                comp.add_property(ICalGLib.Property.new_description(fields['notes'].strip()))
        if 'due' in fields:
            self._remove_all(comp, ICalGLib.PropertyKind.DUE_PROPERTY)
            self._remove_all(comp, ICalGLib.PropertyKind.DTSTART_PROPERTY)
            due = fields['due']
            if due is not None:
                if fields.get('has_time'):
                    try:
                        task_list.client.add_timezone_sync(local_zone(), None)
                    except GLib.Error:
                        pass
                    t = ICalGLib.Time.new_from_timet_with_zone(due.to_unix(), False, local_zone())
                else:
                    t = ICalGLib.Time.new_null_date()
                    t.set_date(due.get_year(), due.get_month(), due.get_day_of_month())
                comp.set_due(t)
                # repeating counts from the start: the same as the due date
                comp.set_dtstart(t.clone())
        if 'priority' in fields:
            self._remove_all(comp, ICalGLib.PropertyKind.PRIORITY_PROPERTY)
            if fields['priority']:
                comp.add_property(ICalGLib.Property.new_priority(fields['priority']))
        if 'flagged' in fields:
            prop = comp.get_first_property(ICalGLib.PropertyKind.X_PROPERTY)
            while prop:
                following = comp.get_next_property(ICalGLib.PropertyKind.X_PROPERTY)
                if prop.get_x_name() == FLAG:
                    comp.remove_property(prop)
                prop = following
            if fields['flagged']:
                flag = ICalGLib.Property.new_x('TRUE')
                flag.set_x_name(FLAG)
                comp.add_property(flag)
        if 'repeat' in fields and fields['repeat'] != 'custom':
            self._remove_all(comp, ICalGLib.PropertyKind.RRULE_PROPERTY)
            rule = dict((key, text) for key, _, text in REPEATS).get(fields['repeat'])
            if rule and comp.get_due() and not comp.get_due().is_null_time():
                comp.add_property(ICalGLib.Property.new_rrule(ICalGLib.Recurrence.new_from_string(rule)))
        sequence = comp.get_sequence()
        comp.set_sequence(sequence + 1 if sequence >= 0 else 1)
        self._remove_all(comp, ICalGLib.PropertyKind.LASTMODIFIED_PROPERTY)
        comp.add_property(ICalGLib.Property.new_lastmodified(
            ICalGLib.Time.new_current_with_zone(ICalGLib.Timezone.get_utc_timezone())))

    def set_completed(self, reminder, done):
        """Done: a repeating reminder moves on to its next date instead, like on macOS."""
        comp = reminder.comp.clone()
        repeat = reminder.repeat()
        if done and repeat not in ('none', 'custom') and reminder.due is not None:
            self._apply(comp, {'due': self._next_due(reminder, repeat), 'has_time': reminder.has_time},
                        reminder.list)
        else:
            self._remove_all(comp, ICalGLib.PropertyKind.COMPLETED_PROPERTY)
            self._remove_all(comp, ICalGLib.PropertyKind.PERCENTCOMPLETE_PROPERTY)
            if done:
                comp.set_status(ICalGLib.PropertyStatus.COMPLETED)
                comp.add_property(ICalGLib.Property.new_completed(
                    ICalGLib.Time.new_current_with_zone(ICalGLib.Timezone.get_utc_timezone())))
                comp.add_property(ICalGLib.Property.new_percentcomplete(100))
            else:
                comp.set_status(ICalGLib.PropertyStatus.NEEDSACTION)
            self._apply(comp, {}, reminder.list)
        reminder.list.client.modify_object_sync(comp, ECal.ObjModType.ALL, ECal.OperationFlags.NONE, None)
        self._invalidate()

    @staticmethod
    def _next_due(reminder, repeat):
        """The next date after the current due date (and after today: a missed one doesn't pile up)."""
        due = reminder.due
        now = GLib.DateTime.new_now_local()
        steps = {'daily': lambda d: d.add_days(1), 'weekly': lambda d: d.add_weeks(1),
                 'biweekly': lambda d: d.add_weeks(2), 'monthly': lambda d: d.add_months(1),
                 'yearly': lambda d: d.add_years(1)}
        while True:
            if repeat == 'weekdays':
                due = due.add_days(1)
                while due.get_day_of_week() > 5:
                    due = due.add_days(1)
            else:
                due = steps[repeat](due)
            if due.to_unix() > (now.to_unix() if reminder.has_time else today().to_unix()):
                return due

    def delete(self, reminder):
        reminder.list.client.remove_object_sync(reminder.uid, None, ECal.ObjModType.ALL, ECal.OperationFlags.NONE,
                                                None)
        self._invalidate()

    def find(self, list_uid, uid):
        for reminder in self.reminders():
            if reminder.list.uid == list_uid and reminder.uid == uid:
                return reminder
        return None
