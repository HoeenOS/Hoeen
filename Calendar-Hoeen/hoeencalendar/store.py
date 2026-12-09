"""The calendars and their events, from evolution-data-server: the same calendars GNOME Shell's top bar shows and
GNOME's other apps use (On This Computer, Birthdays, online accounts). Without GTK, so the events service for Widgets
Hoeen's Calendar widget uses it too."""

import json

import gi

gi.require_version('EDataServer', '1.2')
gi.require_version('ECal', '2.0')
# libical 4 (Arch), else 3 (Fedora, whose evolution-data-server is built on it): the same API, but for a few names
try:
    gi.require_version('ICalGLib', '4.0')
except ValueError:
    gi.require_version('ICalGLib', '3.0')
from gi.repository import ECal, EDataServer, Gio, GLib, GObject, ICalGLib  # noqa: E402

SCHEMA = 'io.github.rettungsreifen.Calendar'
CALENDAR = EDataServer.SOURCE_EXTENSION_CALENDAR
CHANGED_DELAY_MSEC = 200
DEFAULT_COLOR = '#62a0ea'

# libical 4's names, libical 3's
duration_of = getattr(ICalGLib.Duration, 'new_from_seconds', None) or ICalGLib.Duration.new_from_int


def seconds_of(duration):
    return duration.as_seconds() if hasattr(duration, 'as_seconds') else duration.as_int()

# what the editor offers for repeating, as iCalendar rules
REPEATS = [
    ('none', 'Never', None),
    ('daily', 'Every Day', 'FREQ=DAILY'),
    ('weekly', 'Every Week', 'FREQ=WEEKLY'),
    ('biweekly', 'Every 2 Weeks', 'FREQ=WEEKLY;INTERVAL=2'),
    ('monthly', 'Every Month', 'FREQ=MONTHLY'),
    ('yearly', 'Every Year', 'FREQ=YEARLY'),
]
# reminders: seconds before the start (None: none)
ALERTS = [
    (None, 'None'),
    (0, 'At Time of Event'),
    (5 * 60, '5 Minutes Before'),
    (15 * 60, '15 Minutes Before'),
    (30 * 60, '30 Minutes Before'),
    (3600, '1 Hour Before'),
    (2 * 3600, '2 Hours Before'),
    (86400, '1 Day Before'),
    (2 * 86400, '2 Days Before'),
]


def settings():
    schema = Gio.SettingsSchemaSource.get_default().lookup(SCHEMA, True)
    return Gio.Settings.new_full(schema, None, None) if schema else None


def local_zone():
    return ECal.util_get_system_timezone() or ICalGLib.Timezone.get_utc_timezone()


def to_datetime(t):
    """An iCalendar time as a local GLib.DateTime, and whether it is a whole day."""
    if t.is_date():
        return GLib.DateTime.new_local(t.get_year(), t.get_month(), t.get_day(), 0, 0, 0), True
    zone = t.get_timezone()
    if zone is None:
        # floating: the same hour wherever one is
        return GLib.DateTime.new_local(t.get_year(), t.get_month(), t.get_day(), t.get_hour(), t.get_minute(),
                                       t.get_second()), False
    return GLib.DateTime.new_from_unix_local(t.as_timet_with_zone(zone)), False


def to_ical(dt, all_day):
    if all_day:
        t = ICalGLib.Time.new_null_date()
        t.set_date(dt.get_year(), dt.get_month(), dt.get_day_of_month())
        return t
    return ICalGLib.Time.new_from_timet_with_zone(dt.to_unix(), False, local_zone())


def day_start(dt):
    return GLib.DateTime.new_local(dt.get_year(), dt.get_month(), dt.get_day_of_month(), 0, 0, 0)


def same_day(a, b):
    return a.get_year() == b.get_year() and a.get_day_of_year() == b.get_day_of_year()


class Calendar:
    """One calendar (an EDS source)."""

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
        color = self.source.get_extension(CALENDAR).get_color()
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

    @property
    def visible(self):
        return self.store.is_visible(self.uid)


def hex_rgb(color):
    color = color.lstrip('#')
    if len(color) == 3:
        color = ''.join(c * 2 for c in color)
    try:
        return tuple(int(color[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return hex_rgb(DEFAULT_COLOR)


class Event:
    """One occurrence of an event, in local time."""

    def __init__(self, calendar, comp, start, end, all_day):
        self.calendar = calendar
        self.comp = comp
        self.uid = comp.get_uid()
        rid = comp.get_recurrenceid()
        self.rid = rid.as_ical_string() if rid and not rid.is_null_time() else ''
        self.summary = comp.get_summary() or ''
        self.location = comp.get_location() or ''
        self.description = comp.get_description() or ''
        self.start = start
        self.end = end
        self.all_day = all_day
        self.recurring = bool(self.rid) or comp.get_first_property(ICalGLib.PropertyKind.RRULE_PROPERTY) is not None

    @property
    def key(self):
        return (self.calendar.uid, self.uid, self.rid or str(self.start.to_unix()))

    @property
    def title(self):
        return self.summary or 'New Event'

    @property
    def last_day(self):
        """The day it ends on (an all-day event's end is the morning after)."""
        end = self.end.add_seconds(-1) if self.end.to_unix() > self.start.to_unix() else self.end
        return day_start(end)

    def on_day(self, day):
        """Whether it happens on that day (local midnight)."""
        next_day = day.add_days(1)
        if self.end.to_unix() <= self.start.to_unix():
            return day.to_unix() <= self.start.to_unix() < next_day.to_unix()
        return self.start.to_unix() < next_day.to_unix() and self.end.to_unix() > day.to_unix()

    @property
    def multi_day(self):
        return self.all_day or not same_day(self.start, self.last_day)

    def repeat(self):
        """The repeat as one of REPEATS' keys, 'custom' for other rules; an occurrence changed on its own has its
        series' rule."""
        prop = self.comp.get_first_property(ICalGLib.PropertyKind.RRULE_PROPERTY)
        if prop is None and self.rid:
            master = self.calendar.store.find(self.calendar.uid, self.uid)
            prop = master.get_first_property(ICalGLib.PropertyKind.RRULE_PROPERTY) if master else None
        if prop is None:
            return 'none'
        rule = prop.get_rrule().to_string()
        for key, _, text in REPEATS:
            if text == rule:
                return key
        return 'custom'

    def alerts(self):
        """Its reminders: seconds before the start (those relative to the start)."""
        ecomp = ECal.Component.new_from_icalcomponent(self.comp.clone())
        found = []
        for uid in ecomp.get_alarm_uids() or []:
            trigger = ecomp.get_alarm(uid).get_trigger()
            if trigger and trigger.get_kind() == ECal.ComponentAlarmTriggerKind.RELATIVE_START:
                found.append(-seconds_of(trigger.get_duration()))
        return found

    def alert(self):
        """Seconds before the start of its first reminder, None without one."""
        alerts = self.alerts()
        return alerts[0] if alerts else None

    def as_json(self):
        return {
            'uid': self.uid,
            'summary': self.title,
            'location': self.location,
            'start': self.start.to_unix(),
            'end': self.end.to_unix(),
            'allDay': self.all_day,
            'color': self.calendar.color,
            'calendar': self.calendar.name,
        }


class Store(GObject.Object):
    """The calendars: 'calendars-changed' when one comes, goes or changes, 'changed' when events do."""

    __gsignals__ = {
        'calendars-changed': (GObject.SignalFlags.RUN_LAST, None, ()),
        'changed': (GObject.SignalFlags.RUN_LAST, None, ()),
    }

    def __init__(self, settings=None):
        super().__init__()
        self.settings = settings
        self.calendars = {}
        self._cache = {}
        self._changed_id = 0
        self._cancellable = Gio.Cancellable()
        self.registry = EDataServer.SourceRegistry.new_sync(None)
        for signal in ('source-added', 'source-removed', 'source-changed', 'source-enabled', 'source-disabled'):
            self.registry.connect(signal, lambda *_: self._reload())
        if settings:
            settings.connect('changed::hidden-calendars', lambda *_: self._invalidate())
        self._reload()

    # ---------- calendars ----------

    def _group(self, source):
        parent = self.registry.ref_source(source.get_parent()) if source.get_parent() else None
        return parent.get_display_name() if parent else 'Other'

    def _reload(self):
        sources = {s.get_uid(): s for s in self.registry.list_sources(CALENDAR) if s.get_enabled()}
        for uid in list(self.calendars):
            if uid not in sources:
                calendar = self.calendars.pop(uid)
                if calendar.view:
                    calendar.view.stop()
        for uid, source in sources.items():
            if uid not in self.calendars:
                calendar = Calendar(self, source, self._group(source))
                self.calendars[uid] = calendar
                ECal.Client.connect(source, ECal.ClientSourceType.EVENTS, 30, self._cancellable,
                                    self._connected, calendar)
            else:
                self.calendars[uid].group = self._group(source)
        self._invalidate()
        self.emit('calendars-changed')

    def _connected(self, source, result, calendar):
        try:
            client = ECal.Client.connect_finish(result)
        except GLib.Error as e:
            print(f'calendar {calendar.name}: {e.message}')
            return
        if self.calendars.get(calendar.uid) is not calendar:
            return
        calendar.client = client
        calendar.read_only = client.is_readonly()
        # (ECal.Client.connect is its own: connecting to a calendar)
        GObject.Object.connect(client, 'notify::readonly', lambda c, _: self._readonly_changed(calendar))
        # any change in the calendar: the views ask again
        client.get_view('#t', self._cancellable, self._got_view, calendar)
        self._invalidate()
        self.emit('calendars-changed')

    def _readonly_changed(self, calendar):
        calendar.read_only = calendar.client.is_readonly()
        self.emit('calendars-changed')

    def _got_view(self, client, result, calendar):
        try:
            ok, view = client.get_view_finish(result)
        except GLib.Error:
            return
        calendar.view = view
        for signal in ('objects-added', 'objects-modified', 'objects-removed'):
            view.connect(signal, lambda *_: self._invalidate())
        view.start()

    def sorted_calendars(self):
        return sorted(self.calendars.values(), key=lambda c: (c.group != 'On This Computer', c.group, c.name.lower()))

    def writable_calendars(self):
        return [c for c in self.sorted_calendars() if c.writable]

    def is_visible(self, uid):
        return not self.settings or uid not in self.settings.get_strv('hidden-calendars')

    def set_visible(self, uid, visible):
        if not self.settings:
            return
        hidden = [h for h in self.settings.get_strv('hidden-calendars') if h != uid]
        if not visible:
            hidden.append(uid)
        self.settings.set_strv('hidden-calendars', hidden)

    def default_calendar(self):
        writable = self.writable_calendars()
        if self.settings:
            wanted = self.calendars.get(self.settings.get_string('default-calendar'))
            if wanted in writable:
                return wanted
        default = self.registry.ref_default_calendar()
        for calendar in writable:
            if default and calendar.uid == default.get_uid():
                return calendar
        return writable[0] if writable else None

    def new_calendar(self, name, color):
        source = EDataServer.Source.new(None, None)
        source.set_display_name(name)
        source.set_parent('local-stub')
        extension = source.get_extension(CALENDAR)
        extension.set_backend_name('local')
        extension.set_color(color)
        self.registry.commit_source_sync(source, None)
        return source.get_uid()

    def change_calendar(self, calendar, name=None, color=None):
        if name:
            calendar.source.set_display_name(name)
        if color:
            calendar.source.get_extension(CALENDAR).set_color(color)
        calendar.source.write_sync(None)

    def delete_calendar(self, calendar):
        calendar.source.remove_sync(None)

    # ---------- events ----------

    def _invalidate(self):
        """Forget what was read; 'changed' once a burst of changes is over."""
        self._cache.clear()
        if not self._changed_id:
            self._changed_id = GLib.timeout_add(CHANGED_DELAY_MSEC, self._emit_changed)

    def _emit_changed(self):
        self._changed_id = 0
        self.emit('changed')
        return GLib.SOURCE_REMOVE

    def events(self, start, end, visible_only=True):
        """Every occurrence between two local times, of the visible calendars, by start."""
        key = (start.to_unix(), end.to_unix(), visible_only)
        if key in self._cache:
            return self._cache[key]
        events = []
        for calendar in self.calendars.values():
            if calendar.client is None or (visible_only and not calendar.visible):
                continue
            events.extend(self._instances(calendar, start, end))
        events.sort(key=lambda e: (not e.all_day, e.start.to_unix(), -e.end.to_unix(), e.title.lower()))
        self._cache[key] = events
        return events

    def _instances(self, calendar, start, end):
        found = []

        def add(comp, instance_start, instance_end, *args):
            begin, all_day = to_datetime(instance_start)
            finish, _ = to_datetime(instance_end) if instance_end and not instance_end.is_null_time() else (begin, False)
            if all_day and finish.to_unix() <= begin.to_unix():
                finish = begin.add_days(1)
            found.append(Event(calendar, comp, begin, finish, all_day))
            return True

        # each event on its own: only so does EDS put in occurrences changed on their own (whole-range expansion
        # leaves them out)
        sexp = '(occur-in-time-range? (make-time "%s") (make-time "%s"))' % (
            ECal.isodate_from_time_t(start.to_unix()), ECal.isodate_from_time_t(end.to_unix()))
        try:
            ok, comps = calendar.client.get_object_list_as_comps_sync(sexp, None)
            for comp in comps or []:
                if comp.is_instance():
                    continue
                calendar.client.generate_instances_for_object_sync(comp.get_icalcomponent(), start.to_unix(),
                                                                   end.to_unix(), None, add)
        except GLib.Error as e:
            print(f'calendar {calendar.name}: {e.message}')
        return found

    def find(self, calendar_uid, uid):
        calendar = self.calendars.get(calendar_uid)
        if not calendar or not calendar.client:
            return None
        try:
            ok, comp = calendar.client.get_object_sync(uid, None, None)
        except GLib.Error:
            return None
        # with occurrences changed on their own, all of them come in a VCALENDAR: the series is the one without a
        # RECURRENCE-ID
        if comp is not None and comp.isa() == ICalGLib.ComponentKind.VCALENDAR_COMPONENT:
            sub = comp.get_first_component(ICalGLib.ComponentKind.VEVENT_COMPONENT)
            while sub:
                if sub.get_first_property(ICalGLib.PropertyKind.RECURRENCEID_PROPERTY) is None:
                    return sub.clone()
                sub = comp.get_next_component(ICalGLib.ComponentKind.VEVENT_COMPONENT)
            return None
        return comp

    def save(self, event, fields, calendar, scope='all'):
        """A new event (event None) or a change: fields {summary, location, description, start, end, all_day, repeat,
        alert}. scope: 'all' occurrences of a repeating event, or 'this' one."""
        moved = False
        if event is None:
            comp = ICalGLib.Component.new_vevent()
            comp.set_uid(EDataServer.util_generate_uid())
            created = ICalGLib.Time.new_current_with_zone(ICalGLib.Timezone.get_utc_timezone())
            comp.add_property(ICalGLib.Property.new_dtstamp(created))
        elif scope == 'all' and event.rid:
            # the series itself, not this occurrence
            comp = self.find(event.calendar.uid, event.uid) or event.comp.clone()
            moved = (fields['start'].to_unix() != event.start.to_unix()
                     or fields['end'].to_unix() != event.end.to_unix()
                     or fields.get('all_day', False) != event.all_day)
            fields = self._shift_series(comp, event, fields)
        else:
            comp = event.comp.clone()
        self._apply(comp, fields, single=(scope == 'this' and bool(event and event.rid)))

        client = calendar.client
        if not fields.get('all_day'):
            try:
                client.add_timezone_sync(local_zone(), None)
            except GLib.Error:
                pass
        if event is None:
            client.create_object_sync(comp, ECal.OperationFlags.NONE, None)
        elif event.calendar is not calendar:
            # to another calendar: there anew, here gone
            rid = comp.get_first_property(ICalGLib.PropertyKind.RECURRENCEID_PROPERTY)
            if rid:
                comp.remove_property(rid)
            client.create_object_sync(comp, ECal.OperationFlags.NONE, None)
            event.calendar.client.remove_object_sync(event.uid, None, ECal.ObjModType.ALL, ECal.OperationFlags.NONE,
                                                     None)
        elif scope == 'all' and event.rid and moved:
            # a series at another time: occurrences changed on their own would stay behind at the old times, so the
            # series is written anew (without them; the deleted ones stay deleted)
            client.remove_object_sync(event.uid, None, ECal.ObjModType.ALL, ECal.OperationFlags.NONE, None)
            client.create_object_sync(comp, ECal.OperationFlags.NONE, None)
        else:
            mod = ECal.ObjModType.THIS if scope == 'this' and event.rid else ECal.ObjModType.ALL
            client.modify_object_sync(comp, mod, ECal.OperationFlags.NONE, None)
        self._invalidate()

    def _shift_series(self, comp, event, fields):
        """Changing a whole series from one occurrence: its start moves by as much as this occurrence's did."""
        master_start, _ = to_datetime(comp.get_dtstart())
        delta = fields['start'].to_unix() - event.start.to_unix()
        length = fields['end'].to_unix() - fields['start'].to_unix()
        start = master_start.add_seconds(delta)
        # the deleted occurrences move along, else they would come back
        if delta:
            prop = comp.get_first_property(ICalGLib.PropertyKind.EXDATE_PROPERTY)
            while prop:
                t = prop.get_exdate()
                if t.is_date():
                    t.adjust(round(delta / 86400), 0, 0, 0)
                else:
                    t.adjust(0, 0, 0, delta)
                prop.set_exdate(t)
                prop = comp.get_next_property(ICalGLib.PropertyKind.EXDATE_PROPERTY)
        return {**fields, 'start': start, 'end': start.add_seconds(length)}

    def _apply(self, comp, fields, single=False):
        comp.set_summary(fields.get('summary', '').strip())
        for kind, value in ((ICalGLib.PropertyKind.LOCATION_PROPERTY, fields.get('location', '').strip()),
                            (ICalGLib.PropertyKind.DESCRIPTION_PROPERTY, fields.get('description', '').strip())):
            prop = comp.get_first_property(kind)
            if prop:
                comp.remove_property(prop)
            if value:
                comp.add_property(ICalGLib.Property.new_location(value) if kind == ICalGLib.PropertyKind.LOCATION_PROPERTY
                                  else ICalGLib.Property.new_description(value))

        all_day = fields.get('all_day', False)
        start, end = fields['start'], fields['end']
        if all_day:
            start = day_start(start)
            end = day_start(end).add_days(1)
        comp.set_dtstart(to_ical(start, all_day))
        comp.set_dtend(to_ical(end, all_day))
        # a whole day is free time, a meeting busy
        transp = comp.get_first_property(ICalGLib.PropertyKind.TRANSP_PROPERTY)
        if transp:
            comp.remove_property(transp)
        comp.add_property(ICalGLib.Property.new_transp(
            ICalGLib.PropertyTransp.TRANSPARENT if all_day else ICalGLib.PropertyTransp.OPAQUE))

        repeat = fields.get('repeat', 'none')
        if single:
            # one occurrence of a series on its own: without the series' rules (else it counts as a series itself)
            for kind in (ICalGLib.PropertyKind.RRULE_PROPERTY, ICalGLib.PropertyKind.RDATE_PROPERTY,
                         ICalGLib.PropertyKind.EXDATE_PROPERTY, ICalGLib.PropertyKind.EXRULE_PROPERTY):
                prop = comp.get_first_property(kind)
                while prop:
                    comp.remove_property(prop)
                    prop = comp.get_first_property(kind)
        elif repeat != 'custom':
            prop = comp.get_first_property(ICalGLib.PropertyKind.RRULE_PROPERTY)
            while prop:
                comp.remove_property(prop)
                prop = comp.get_first_property(ICalGLib.PropertyKind.RRULE_PROPERTY)
            rule = dict((key, text) for key, _, text in REPEATS).get(repeat)
            if rule:
                comp.add_property(ICalGLib.Property.new_rrule(ICalGLib.Recurrence.new_from_string(rule)))

        if 'alert' in fields:
            alarm = comp.get_first_component(ICalGLib.ComponentKind.VALARM_COMPONENT)
            while alarm:
                comp.remove_component(alarm)
                alarm = comp.get_first_component(ICalGLib.ComponentKind.VALARM_COMPONENT)
            seconds = fields['alert']
            if seconds is not None:
                ecomp = ECal.Component.new_from_icalcomponent(comp.clone())
                alarm = ECal.ComponentAlarm.new()
                alarm.set_action(ECal.ComponentAlarmAction.DISPLAY)
                alarm.set_description(ECal.ComponentText.new(fields.get('summary') or 'Event', None))
                alarm.set_trigger(ECal.ComponentAlarmTrigger.new_relative(
                    ECal.ComponentAlarmTriggerKind.RELATIVE_START, duration_of(-seconds)))
                ecomp.add_alarm(alarm)
                new_alarm = ecomp.get_icalcomponent().get_first_component(ICalGLib.ComponentKind.VALARM_COMPONENT)
                comp.add_component(new_alarm.clone())

        sequence = comp.get_sequence()
        comp.set_sequence(sequence + 1 if sequence >= 0 else 1)
        modified = ICalGLib.Time.new_current_with_zone(ICalGLib.Timezone.get_utc_timezone())
        prop = comp.get_first_property(ICalGLib.PropertyKind.LASTMODIFIED_PROPERTY)
        if prop:
            comp.remove_property(prop)
        comp.add_property(ICalGLib.Property.new_lastmodified(modified))

    def delete(self, event, scope='all'):
        if scope == 'this' and event.rid:
            event.calendar.client.remove_object_sync(event.uid, event.rid, ECal.ObjModType.THIS,
                                                     ECal.OperationFlags.NONE, None)
        else:
            event.calendar.client.remove_object_sync(event.uid, None, ECal.ObjModType.ALL, ECal.OperationFlags.NONE,
                                                     None)
        self._invalidate()

    def import_ics(self, text, calendar):
        """The events of an .ics file into a calendar; how many."""
        top = ICalGLib.Component.new_from_string(text)
        if top is None:
            raise ValueError('not an iCalendar file')
        events = []
        if top.isa() == ICalGLib.ComponentKind.VEVENT_COMPONENT:
            events = [top]
        else:
            sub = top.get_first_component(ICalGLib.ComponentKind.VTIMEZONE_COMPONENT)
            while sub:
                zone = ICalGLib.Timezone.new()
                zone.set_component(sub.clone())
                try:
                    calendar.client.add_timezone_sync(zone, None)
                except GLib.Error:
                    pass
                sub = top.get_next_component(ICalGLib.ComponentKind.VTIMEZONE_COMPONENT)
            sub = top.get_first_component(ICalGLib.ComponentKind.VEVENT_COMPONENT)
            while sub:
                events.append(sub.clone())
                sub = top.get_next_component(ICalGLib.ComponentKind.VEVENT_COMPONENT)
        for comp in events:
            if not comp.get_uid():
                comp.set_uid(EDataServer.util_generate_uid())
            try:
                calendar.client.create_object_sync(comp, ECal.OperationFlags.NONE, None)
            except GLib.Error:
                # already there: as it is now
                calendar.client.modify_object_sync(comp, ECal.ObjModType.ALL, ECal.OperationFlags.NONE, None)
        self._invalidate()
        return len(events)


def events_json(events):
    return json.dumps([e.as_json() for e in events], ensure_ascii=False)
