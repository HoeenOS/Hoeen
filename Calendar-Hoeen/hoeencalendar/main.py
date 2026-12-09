"""Calendar Hoeen: the day, week, month and year like macOS's Calendar, in the MacTahoe look, with the calendars of
evolution-data-server (the ones GNOME Shell's top bar shows). Widgets Hoeen's Calendar widget belongs to it."""

import os
import sys

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk  # noqa: E402

from . import store as st  # noqa: E402
from .common import day_start, today  # noqa: E402
from .editor import EventEditor, EventPopover  # noqa: E402
from .month import MonthView  # noqa: E402
from .sidebar import Sidebar  # noqa: E402
from .week import WeekView  # noqa: E402
from .year import YearView  # noqa: E402

APP_ID = 'io.github.rettungsreifen.Calendar'
HERE = os.path.dirname(os.path.abspath(__file__))
VIEWS = [('day', 'Day'), ('week', 'Week'), ('month', 'Month'), ('year', 'Year')]


class CalendarWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Calendar')
        self.settings = app.settings
        self.store = app.store
        self.set_default_size(self.settings.get_int('window-width'), self.settings.get_int('window-height'))
        if self.settings.get_boolean('window-maximized'):
            self.maximize()
        self.set_size_request(420, 480)
        self.date = today()
        self._popover = None

        self.views = {
            'day': WeekView(self.store, days=1),
            'week': WeekView(self.store, days=7),
            'month': MonthView(self.store),
            'year': YearView(self.store),
        }
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=120,
                               vexpand=True)
        for name, view in self.views.items():
            self.stack.add_named(view, name)
            view.connect('event-clicked', self._event_clicked)
            view.connect('new-event', self._new_event)
            view.connect('open-day', lambda v, day: self.show_date(day, 'day'))
            view.connect('day-selected', lambda v, day: self._day_selected(day))
        self.views['year'].connect('open-month', lambda v, month: self.show_date(month, 'month'))

        # the header: the sidebar, a new event, the views, back / today / on
        header = Adw.HeaderBar()
        self.sidebar_button = Gtk.ToggleButton(icon_name='sidebar-show-symbolic', tooltip_text='Calendars')
        add = Gtk.Button(icon_name='list-add-symbolic', tooltip_text='New Event (Ctrl+N)')
        add.connect('clicked', lambda *_: self.new_event())
        header.pack_start(self.sidebar_button)
        header.pack_start(add)

        self.switcher = Adw.ToggleGroup()
        self.switcher.add_css_class('view-switcher')
        for name, label in VIEWS:
            self.switcher.add(Adw.Toggle(name=name, label=label))
        self.switcher.connect('notify::active-name', lambda *_: self.show_view(self.switcher.get_active_name()))
        header.set_title_widget(self.switcher)

        nav = Gtk.Box()
        nav.add_css_class('linked')
        back = Gtk.Button(icon_name='go-previous-symbolic', tooltip_text='Back')
        back.connect('clicked', lambda *_: self.step(-1))
        today_button = Gtk.Button(label='Today', tooltip_text='Today (Ctrl+T)')
        today_button.connect('clicked', lambda *_: self.show_date(today()))
        on = Gtk.Button(icon_name='go-next-symbolic', tooltip_text='On')
        on.connect('clicked', lambda *_: self.step(1))
        for button in (back, today_button, on):
            nav.append(button)
        header.pack_end(nav)

        # the big title: "October 2026"
        self.title_label = Gtk.Label(xalign=0, margin_start=20, margin_top=8, margin_bottom=8, use_markup=True)
        self.title_label.add_css_class('view-title')

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        content.append(self.title_label)
        content.append(self.stack)
        self.toasts = Adw.ToastOverlay(child=content)
        main = Adw.ToolbarView()
        main.add_top_bar(header)
        main.set_content(self.toasts)

        self.sidebar = Sidebar(self, self.store)
        self.sidebar.mini.connect('day-selected', lambda m, day: self.show_date(day, keep_view=True))
        sidebar_view = Adw.ToolbarView()
        sidebar_view.add_top_bar(Adw.HeaderBar(show_title=False))
        sidebar_view.set_content(self.sidebar)

        self.split = Adw.OverlaySplitView(sidebar=sidebar_view, content=main, sidebar_width_fraction=0.2,
                                          min_sidebar_width=230, max_sidebar_width=280)
        self.split.set_show_sidebar(self.settings.get_boolean('sidebar'))
        self.split.bind_property('show-sidebar', self.sidebar_button, 'active',
                                 GObject.BindingFlags.SYNC_CREATE | GObject.BindingFlags.BIDIRECTIONAL)
        self.split.connect('notify::show-sidebar', lambda *_: self._sidebar_toggled())
        self.set_content(self.split)

        breakpoint = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 760sp'))
        breakpoint.add_setter(self.split, 'collapsed', True)
        self.add_breakpoint(breakpoint)

        self.store.connect('changed', lambda *_: self._refresh())
        self.store.connect('calendars-changed', lambda *_: self._refresh())
        self.connect('close-request', self._close)
        self._shortcuts()
        self.show_view(self.settings.get_string('view'))
        # past midnight: today moves on
        self._midnight_id = 0
        self._schedule_midnight()

    # ---------- what is shown ----------

    @property
    def view(self):
        return self.views[self.stack.get_visible_child_name()]

    def show_view(self, name):
        if name not in self.views:
            return
        if self.switcher.get_active_name() != name:
            self.switcher.set_active_name(name)
            return
        self.stack.set_visible_child_name(name)
        self.settings.set_string('view', name)
        self.view.set_date(self.date)
        self._update_title()

    def show_date(self, date, view=None, keep_view=False):
        self.date = day_start(date)
        if view and not keep_view:
            self.show_view(view)
        self.view.set_date(self.date)
        self.sidebar.mini.select(self.date)
        self._update_title()

    def step(self, n):
        self.show_date(self.view.step(n), keep_view=True)

    def _day_selected(self, day):
        self.date = day
        self.sidebar.mini.select(day)

    def _update_title(self):
        bold, light = self.view.title()
        bold = GLib.markup_escape_text(bold)
        light = GLib.markup_escape_text(light)
        self.title_label.set_label(f'<b>{bold}</b> <span weight="light">{light}</span>' if light else f'<b>{bold}</b>')

    def _refresh(self):
        self.view.refresh()
        self.sidebar.mini.refresh()

    def _schedule_midnight(self):
        now = GLib.DateTime.new_now_local()
        seconds = today().add_days(1).to_unix() - now.to_unix() + 1
        self._midnight_id = GLib.timeout_add_seconds(max(1, seconds), self._midnight)

    def _midnight(self):
        self._refresh()
        self._schedule_midnight()
        return GLib.SOURCE_REMOVE

    def _sidebar_toggled(self):
        if not self.split.get_collapsed():
            self.settings.set_boolean('sidebar', self.split.get_show_sidebar())

    # ---------- events ----------

    def new_event(self, start=None, end=None, all_day=False):
        if not self.store.writable_calendars():
            self.toast('There is no calendar new events can go to')
            return
        if start is None:
            # at the next full hour of the day shown (today: from now on)
            now = GLib.DateTime.new_now_local()
            base = self.date if self.date.to_unix() > now.to_unix() or not st.same_day(self.date, now) else now
            hour = 9 if base is self.date else min(23, now.get_hour() + 1)
            start = day_start(base).add_hours(hour)
            end = start.add_hours(1)
        EventEditor(self, self.store, None, start, end, all_day).present(self)

    def _new_event(self, view, start, end, all_day):
        self.new_event(start, end, all_day)

    def _event_clicked(self, view, event, spot, n_press):
        canvas = self._canvas_of(view, spot)
        if n_press == 2 and event.calendar.writable:
            if self._popover:
                self._popover.popdown()
            EventEditor(self, self.store, event).present(self)
            return
        if self._popover:
            self._popover.popdown()
        popover = EventPopover(self, event)
        popover.set_parent(canvas)
        popover.set_pointing_to(spot.rect())
        popover.connect('closed', lambda p: GLib.idle_add(self._drop_popover, p))
        self._popover = popover
        popover.popup()

    def _drop_popover(self, popover):
        popover.unparent()
        if self._popover is popover:
            self._popover = None
        return GLib.SOURCE_REMOVE

    def _canvas_of(self, view, spot):
        """The drawn area the spot is in (a week has two)."""
        if isinstance(view, WeekView):
            return view.header if spot in view.header.spots else view.timeline
        return view

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=text, timeout=3))

    # ---------- an .ics file ----------

    def import_file(self, file):
        try:
            ok, data, _ = file.load_contents(None)
            text = data.decode('utf-8', errors='replace')
        except GLib.Error as e:
            self.toast(f'Could not read {file.get_basename()}: {e.message}')
            return
        calendars = self.store.writable_calendars()
        if not calendars:
            self.toast('There is no calendar to import into')
            return
        dialog = Adw.AlertDialog(heading=f'Import “{file.get_basename()}”?',
                                 body='Its events are added to a calendar.')
        combo = Gtk.DropDown(model=Gtk.StringList.new([c.name for c in calendars]))
        default = self.store.default_calendar()
        if default in calendars:
            combo.set_selected(calendars.index(default))
        dialog.set_extra_child(combo)
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('import', 'Import')
        dialog.set_response_appearance('import', Adw.ResponseAppearance.SUGGESTED)

        def response(d, answer):
            if answer != 'import':
                return
            try:
                count = self.store.import_ics(text, calendars[combo.get_selected()])
            except (GLib.Error, ValueError) as e:
                self.toast(f'Could not import: {getattr(e, "message", e)}')
                return
            self.toast(f'{count} event{"s" if count != 1 else ""} imported')

        dialog.connect('response', response)
        dialog.present(self)

    # ---------- keys, closing ----------

    def _shortcuts(self):
        controller = Gtk.ShortcutController(scope=Gtk.ShortcutScope.MANAGED)

        def add(trigger, callback):
            controller.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string(trigger),
                                                 action=Gtk.CallbackAction.new(lambda *_: callback() or True)))

        add('<Control>n', self.new_event)
        add('<Control>t', lambda: self.show_date(today()))
        add('<Control>Left', lambda: self.step(-1))
        add('<Control>Right', lambda: self.step(1))
        add('Page_Up', lambda: self.step(-1))
        add('Page_Down', lambda: self.step(1))
        for i, (name, _) in enumerate(VIEWS, 1):
            add(f'<Control>{i}', lambda n=name: self.show_view(n))
        add('F9', lambda: self.split.set_show_sidebar(not self.split.get_show_sidebar()))
        self.add_controller(controller)

    def _close(self, window):
        self.settings.set_boolean('window-maximized', self.is_maximized())
        if not self.is_maximized():
            width, height = self.get_default_size()
            self.settings.set_int('window-width', width)
            self.settings.set_int('window-height', height)
        if self._midnight_id:
            GLib.source_remove(self._midnight_id)
            self._midnight_id = 0
        return False


class CalendarApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE | Gio.ApplicationFlags.HANDLES_OPEN)
        self.settings = None
        self.store = None
        self.add_main_option('date', 0, GLib.OptionFlags.NONE, GLib.OptionArg.STRING,
                             'The day to show (YYYY-MM-DD)', 'DATE')
        self.add_main_option('view', 0, GLib.OptionFlags.NONE, GLib.OptionArg.STRING,
                             'The view: day, week, month or year', 'VIEW')
        self.add_main_option('new-event', 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE, 'A new event', None)
        quit_action = Gio.SimpleAction.new('quit', None)
        quit_action.connect('activate', lambda *_: self.quit())
        self.add_action(quit_action)
        self.set_accels_for_action('app.quit', ['<Control>q'])
        self.set_accels_for_action('window.close', ['<Control>w'])

    def do_startup(self):
        Adw.Application.do_startup(self)
        self.settings = st.settings()
        self.store = st.Store(self.settings)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, 'style.css'))
        # above the MacTahoe theme, which comes as the user's own gtk.css (that has the priority USER)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

    def do_activate(self):
        window = self.get_active_window() or CalendarWindow(self)
        window.present()
        return window

    def do_open(self, files, n_files, hint):
        window = self.do_activate()
        for file in files:
            window.import_file(file)

    def do_command_line(self, command_line):
        options = command_line.get_options_dict().end().unpack()
        window = self.do_activate()
        if options.get('view'):
            window.show_view(options['view'])
        if options.get('date'):
            try:
                year, month, day = (int(part) for part in options['date'].split('-'))
                window.show_date(GLib.DateTime.new_local(year, month, day, 0, 0, 0), keep_view=True)
            except ValueError:
                pass
        if options.get('new-event'):
            window.new_event()
        # .ics files (the options are in the arguments too)
        for arg in command_line.get_arguments()[1:]:
            if arg.lower().endswith(('.ics', '.ical', '.ifb', '.vcs')):
                window.import_file(command_line.create_file_for_arg(arg))
        return 0


def main(argv):
    return CalendarApp().run(argv)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
