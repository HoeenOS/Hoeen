"""Clock Hoeen: world clocks, alarms, a stopwatch and a timer, like macOS's Clock, in the MacTahoe look. Its timer is
Widgets Hoeen's Timer widget's, and Widgets Hoeen's Clock, Alarms and World Clock widgets open it."""

import os
import sys

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk  # noqa: E402

from . import store  # noqa: E402
from .alarms import AlarmsPage  # noqa: E402
from .stopwatch import StopwatchPage  # noqa: E402
from .timer import TimerPage  # noqa: E402
from .world import WorldPage  # noqa: E402

APP_ID = 'io.github.rettungsreifen.Clock'
PAGES = [
    ('world', 'World Clock', 'globe-symbolic'),
    ('alarms', 'Alarms', 'alarm-symbolic'),
    ('stopwatch', 'Stopwatch', 'stopwatch-symbolic'),
    ('timer', 'Timer', 'timer-symbolic'),
]
HERE = os.path.dirname(os.path.abspath(__file__))


class ClockWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Clock')
        self.settings = app.settings
        self.set_default_size(self.settings.get_int('window-width'), self.settings.get_int('window-height'))
        self.set_size_request(360, 420)

        self.stack = Adw.ViewStack(vexpand=True)
        self.pages = {
            'world': WorldPage(self.settings),
            'alarms': AlarmsPage(self.settings),
            'stopwatch': StopwatchPage(self.settings),
            'timer': TimerPage(self.settings),
        }
        for name, title, icon in PAGES:
            self.stack.add_titled_with_icon(self.pages[name], name, title, icon)

        header = Adw.HeaderBar()
        switcher = Adw.ViewSwitcher(stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)
        self.add_button = Gtk.Button(icon_name='list-add-symbolic')
        self.add_button.connect('clicked', lambda *_: self.add())
        header.pack_start(self.add_button)

        self.banner = Adw.Banner(title='Alarms and the timer ring through Widgets Hoeen, which is off',
                                 button_label='Turn On')
        self.banner.connect('button-clicked', lambda *_: self._enable_widgets())

        bottom = Adw.ViewSwitcherBar(stack=self.stack)
        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.add_top_bar(self.banner)
        view.add_bottom_bar(bottom)
        view.set_content(self.stack)
        self.set_content(view)

        # narrow: the pages' switcher moves to the bottom, like on a phone
        breakpoint = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 560sp'))
        no_widget = GObject.Value(Gtk.Widget)
        no_widget.set_object(None)
        breakpoint.add_setter(header, 'title-widget', no_widget)
        breakpoint.add_setter(bottom, 'reveal', True)
        self.add_breakpoint(breakpoint)

        self.stack.connect('notify::visible-child-name', lambda *_: self._page_changed())
        self.show_page(self.settings.get_string('page'))
        self.connect('close-request', self._close)
        GLib.idle_add(self._check_widgets)

        shortcuts = Gtk.ShortcutController(scope=Gtk.ShortcutScope.MANAGED)
        for i, (name, _, _) in enumerate(PAGES, 1):
            shortcuts.add_shortcut(Gtk.Shortcut(
                trigger=Gtk.ShortcutTrigger.parse_string(f'<Alt>{i}'),
                action=Gtk.CallbackAction.new(lambda *_, n=name: self.show_page(n) or True)))
        self.add_controller(shortcuts)

    def show_page(self, name):
        if name in self.pages:
            self.stack.set_visible_child_name(name)

    def _page_changed(self):
        name = self.stack.get_visible_child_name()
        self.add_button.set_visible(name in ('world', 'alarms'))
        self.add_button.set_tooltip_text('Add City' if name == 'world' else 'Add Alarm')
        if name:
            self.settings.set_string('page', name)

    def add(self):
        name = self.stack.get_visible_child_name()
        if name == 'world':
            self.pages['world'].add(self)
        elif name == 'alarms':
            self.pages['alarms'].edit(None)

    def _check_widgets(self):
        self.banner.set_revealed(store.widgets_active() is False)
        return GLib.SOURCE_REMOVE

    def _enable_widgets(self):
        store.enable_widgets()
        GLib.timeout_add(800, self._check_widgets)

    def _close(self, window):
        if not self.is_maximized():
            width, height = self.get_default_size()
            self.settings.set_int('window-width', width)
            self.settings.set_int('window-height', height)
        return False


class ClockApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.settings = None
        self.add_main_option('page', 0, GLib.OptionFlags.NONE, GLib.OptionArg.STRING,
                             'The page to show: world, alarms, stopwatch or timer', 'PAGE')
        quit_action = Gio.SimpleAction.new('quit', None)
        quit_action.connect('activate', lambda *_: self.quit())
        self.add_action(quit_action)
        # a city or an alarm, on the page shown
        add_action = Gio.SimpleAction.new('add', None)
        add_action.connect('activate', lambda *_: self.get_active_window() and self.get_active_window().add())
        self.add_action(add_action)
        self.set_accels_for_action('app.add', ['<Control>n'])
        self.set_accels_for_action('app.quit', ['<Control>q'])
        self.set_accels_for_action('window.close', ['<Control>w'])

    def do_startup(self):
        Adw.Application.do_startup(self)
        self.settings = store.settings()
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, 'style.css'))
        # above the MacTahoe theme, which comes as the user's own gtk.css (that has the priority USER)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        # the pages' symbols where the icon theme has none (MacTahoe has them)
        Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(os.path.join(HERE, 'icons'))

    def do_activate(self):
        window = self.get_active_window() or ClockWindow(self)
        window.present()
        return window

    def do_command_line(self, command_line):
        options = command_line.get_options_dict().end().unpack()
        window = self.do_activate()
        if options.get('page'):
            window.show_page(options['page'])
        return 0


def main(argv):
    return ClockApp().run(argv)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
