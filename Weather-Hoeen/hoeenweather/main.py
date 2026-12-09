"""Weather Hoeen: the weather of your places like Apple's Weather, in the MacTahoe look. Widgets Hoeen's Weather
widget opens it on its place."""

import json
import os
import sys

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

from . import forecast as fc  # noqa: E402
from .page import WeatherPage, degrees, set_sky  # noqa: E402

APP_ID = 'io.github.rettungsreifen.Weather'
SCHEMA = APP_ID
HERE = os.path.dirname(os.path.abspath(__file__))
REFRESH_SECONDS = 15 * 60
WIDGETS_SCHEMA = 'org.gnome.shell.extensions.widgets-hoeen'
WIDGETS_DIR = os.path.join(GLib.get_user_data_dir(), 'gnome-shell', 'extensions', 'widgets-hoeen@rettungsreifen',
                           'schemas')


def widget_place():
    """The Weather widget's place (Widgets Hoeen's settings), for a first start without places."""
    try:
        source = Gio.SettingsSchemaSource.new_from_directory(WIDGETS_DIR, Gio.SettingsSchemaSource.get_default(),
                                                            False)
        schema = source.lookup(WIDGETS_SCHEMA, False)
        if not schema:
            return None
        place = json.loads(Gio.Settings.new_full(schema, None, None).get_string('weather-location'))
        if isinstance(place.get('latitude'), (int, float)) and isinstance(place.get('longitude'), (int, float)):
            return {'name': place.get('name') or 'Here', 'label': place.get('label') or place.get('name') or '',
                    'latitude': place['latitude'], 'longitude': place['longitude']}
    except (GLib.Error, ValueError, AttributeError, TypeError):
        pass
    return None


def same_place(a, b):
    return abs(a['latitude'] - b['latitude']) < 0.05 and abs(a['longitude'] - b['longitude']) < 0.05


class PlaceRow(Gtk.ListBoxRow):
    """A place in the sidebar: a card in its sky's colors with its time, weather and temperatures."""

    def __init__(self, window, place, preview=False):
        super().__init__()
        self.place = place
        self.window = window
        self.card = Gtk.Box(spacing=8)
        self.card.add_css_class('place-card')
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        self.name = Gtk.Label(label=place['name'], xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.name.add_css_class('card-name')
        self.time = Gtk.Label(xalign=0)
        self.time.add_css_class('card-small')
        self.condition = Gtk.Label(xalign=0, valign=Gtk.Align.END, vexpand=True, ellipsize=Pango.EllipsizeMode.END)
        self.condition.add_css_class('card-small')
        left.append(self.name)
        left.append(self.time)
        left.append(self.condition)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, halign=Gtk.Align.END)
        self.temperature = Gtk.Label(xalign=1)
        self.temperature.add_css_class('card-temperature')
        self.high_low = Gtk.Label(xalign=1, valign=Gtk.Align.END, vexpand=True)
        self.high_low.add_css_class('card-small')
        right.append(self.temperature)
        right.append(self.high_low)
        self.card.append(left)
        self.card.append(right)
        self.set_child(self.card)
        if not preview:
            click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
            click.connect('pressed', self._menu)
            self.add_controller(click)
        self.update(None)

    def update(self, forecast):
        if forecast is None:
            set_sky(self.card, 'cloudy-day')
            self.time.set_label(self.place.get('label', ''))
            self.condition.set_label('')
            self.temperature.set_label('–')
            self.high_low.set_label('')
            return
        cond = forecast.condition()
        today = forecast.today()
        set_sky(self.card, cond['sky'])
        self.time.set_label(forecast.now().format('%H:%M'))
        self.condition.set_label(cond['text'])
        self.temperature.set_label(degrees(forecast.current['temperature_2m']))
        self.high_low.set_label(f'H:{degrees(today["temperature_2m_max"])} L:{degrees(today["temperature_2m_min"])}')

    def _menu(self, gesture, n, x, y):
        items = [('Move Up', lambda: self.window.move_place(self.place, -1)),
                 ('Move Down', lambda: self.window.move_place(self.place, 1)),
                 ('Remove', lambda: self.window.remove_place(self.place))]
        menu = Gio.Menu()
        group = Gio.SimpleActionGroup()
        for i, (text, callback) in enumerate(items):
            action = Gio.SimpleAction.new(f'a{i}', None)
            action.connect('activate', lambda a, p, cb=callback: cb())
            group.add_action(action)
            menu.append(text, f'row.a{i}')
        self.insert_action_group('row', group)
        popover = Gtk.PopoverMenu(menu_model=menu, has_arrow=False)
        popover.set_parent(self)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        popover.set_pointing_to(rect)
        popover.connect('closed', lambda p: GLib.idle_add(p.unparent))
        popover.popup()


class WeatherWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Weather')
        self.settings = app.settings
        self.client = fc.Client()
        self.forecasts = {}
        self.loading = {}
        self.preview = None
        self.current = None
        self.set_default_size(self.settings.get_int('window-width'), self.settings.get_int('window-height'))
        self.set_size_request(360, 480)

        # the sidebar: search and the places
        self.search = Gtk.SearchEntry(placeholder_text='Search for a city', margin_start=10, margin_end=10,
                                      margin_bottom=6)
        self.search.connect('search-changed', lambda *_: self._search())
        self.search.connect('stop-search', lambda *_: self.search.set_text(''))
        self.places_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.places_list.add_css_class('places')
        self.places_list.connect('row-selected', lambda box, row: row and self._selected(row))
        self.results = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.results.add_css_class('navigation-sidebar')
        self.results.connect('row-activated', lambda box, row: self._show_preview(row.place))
        self.results_status = Gtk.Label(wrap=True, margin_top=12, margin_start=12, margin_end=12)
        self.results_status.add_css_class('dim-label')
        results_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        results_box.append(self.results)
        results_box.append(self.results_status)
        self.side_stack = Gtk.Stack(vexpand=True)
        for name, child in (('places', self.places_list), ('results', results_box)):
            scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
            scrolled.set_child(child)
            self.side_stack.add_named(scrolled, name)
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        side.append(self.search)
        side.append(self.side_stack)
        sidebar = Adw.ToolbarView()
        sidebar.add_top_bar(Adw.HeaderBar(show_title=False))
        sidebar.set_content(side)

        # the weather: over its sky, the header bar on it
        self.page = WeatherPage()
        header = Adw.HeaderBar(show_title=False)
        header.add_css_class('sky-header')
        self.sidebar_button = Gtk.ToggleButton(icon_name='sidebar-show-symbolic', tooltip_text='Places')
        header.pack_start(self.sidebar_button)
        self.add_button = Gtk.Button(label='Add', visible=False)
        self.add_button.add_css_class('suggested-action')
        self.add_button.connect('clicked', lambda *_: self._add_preview())
        header.pack_end(self.add_button)
        units = Gio.Menu()
        for key, title, options in (
                ('temperature-unit', 'Temperature', [('celsius', 'Celsius (°C)'), ('fahrenheit', 'Fahrenheit (°F)')]),
                ('wind-unit', 'Wind', [('kmh', 'km/h'), ('ms', 'm/s'), ('mph', 'mph'), ('kn', 'Knots')]),
                ('precipitation-unit', 'Precipitation', [('mm', 'Millimeters'), ('inch', 'Inches')])):
            section = Gio.Menu()
            for value, text in options:
                section.append(text, f'app.{key}::{value}')
            units.append_section(title, section)
        refresh = Gio.Menu()
        refresh.append('Refresh', 'win.refresh')
        units.append_section(None, refresh)
        menu_button = Gtk.MenuButton(icon_name='open-menu-symbolic', menu_model=units, tooltip_text='Units')
        header.pack_end(menu_button)
        content = Adw.ToolbarView(extend_content_to_top_edge=True)
        content.add_css_class('weather-content')
        content.add_top_bar(header)
        content.set_content(self.page)

        self.split = Adw.OverlaySplitView(sidebar=sidebar, content=content, min_sidebar_width=260,
                                          max_sidebar_width=320, sidebar_width_fraction=0.28)
        self.split.bind_property('show-sidebar', self.sidebar_button, 'active',
                                 GObject.BindingFlags.SYNC_CREATE | GObject.BindingFlags.BIDIRECTIONAL)
        self.set_content(self.split)

        collapse = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 720sp'))
        collapse.add_setter(self.split, 'collapsed', True)
        self.add_breakpoint(collapse)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 1040sp'))
        narrow.add_setter(self.page, 'wide', False)
        self.add_breakpoint(narrow)

        action = Gio.SimpleAction.new('refresh', None)
        action.connect('activate', lambda *_: self.refresh_all(force=True))
        self.add_action(action)
        app.set_accels_for_action('win.refresh', ['<Control>r', 'F5'])
        find = Gtk.ShortcutController(scope=Gtk.ShortcutScope.MANAGED)
        find.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string('<Control>f'),
                                       action=Gtk.CallbackAction.new(lambda *_: self.search.grab_focus() or True)))
        self.add_controller(find)

        for key in ('temperature-unit', 'wind-unit', 'precipitation-unit'):
            self.settings.connect(f'changed::{key}', lambda *_: self._units_changed())
        self.settings.connect('changed::places', lambda *_: self._rebuild_places())
        self.connect('close-request', self._close)
        self._search_cancellable = None
        self._rebuild_places()
        self._refresh_id = GLib.timeout_add_seconds(REFRESH_SECONDS, lambda: self.refresh_all() or True)

    # ---------- places ----------

    @property
    def places(self):
        try:
            places = json.loads(self.settings.get_string('places'))
            return [p for p in places if isinstance(p, dict) and 'latitude' in p and 'longitude' in p]
        except ValueError:
            return []

    def _save_places(self, places):
        self.settings.set_string('places', json.dumps(places, ensure_ascii=False))

    def _rebuild_places(self):
        self.places_list.remove_all()
        places = self.places
        for place in places:
            row = PlaceRow(self, place)
            self.places_list.append(row)
            forecast = self.forecasts.get(fc.place_key(place)) or self.client.cached(place)
            if forecast:
                self.forecasts[fc.place_key(place)] = forecast
            row.update(forecast)
        if not places:
            self.page.show_message(None, 'No Places Yet', 'Search for a city at the top of the sidebar.')
            self.split.set_show_sidebar(True)
            return
        if self.preview is None:
            index = min(max(0, self.settings.get_int('selected')), len(places) - 1)
            self.places_list.select_row(self.places_list.get_row_at_index(index))
        self.refresh_all()

    def show_place(self, place):
        """A place from outside (the Weather widget): selected when it is one of them, else as a preview."""
        for i, known in enumerate(self.places):
            if same_place(known, place):
                self.places_list.select_row(self.places_list.get_row_at_index(i))
                return
        self._show_preview(place)

    def move_place(self, place, step):
        places = self.places
        if place not in places:
            return
        i = places.index(place)
        j = max(0, min(len(places) - 1, i + step))
        places.insert(j, places.pop(i))
        self._save_places(places)

    def remove_place(self, place):
        self._save_places([p for p in self.places if p != place])

    def _selected(self, row):
        self.preview = None
        self.add_button.set_visible(False)
        self.current = row.place
        index = self.places.index(row.place) if row.place in self.places else 0
        self.settings.set_int('selected', index)
        self._show(row.place)
        if self.split.get_collapsed():
            self.split.set_show_sidebar(False)

    # ---------- the weather ----------

    def _units(self):
        return {'temperature': self.settings.get_string('temperature-unit'),
                'wind': self.settings.get_string('wind-unit'),
                'precipitation': self.settings.get_string('precipitation-unit')}

    def _show(self, place):
        forecast = self.forecasts.get(fc.place_key(place))
        if forecast:
            self.page.show(forecast, self._units())
        else:
            self.page.show_message(place, 'Loading the Weather…', None, spinner=True)
        if not forecast or forecast.stale:
            self._fetch(place)

    def _fetch(self, place):
        key = fc.place_key(place)
        if self.loading.get(key):
            return
        self.loading[key] = True

        def done(forecast, error):
            self.loading.pop(key, None)
            if forecast:
                self.forecasts[key] = forecast
            shown = self.preview or self.current
            if shown and fc.place_key(shown) == key:
                if forecast:
                    self.page.show(forecast, self._units())
                elif key not in self.forecasts:
                    self.page.show_message(place, 'The Weather Is Unavailable',
                                           f'{error}. It is tried again in a while.')
            for row in self._rows():
                if fc.place_key(row.place) == key and forecast:
                    row.update(forecast)

        self.client.fetch(place, self._units(), done)

    def _rows(self):
        row = self.places_list.get_first_child()
        while row:
            if isinstance(row, PlaceRow):
                yield row
            row = row.get_next_sibling()

    def refresh_all(self, force=False):
        for place in self.places + ([self.preview] if self.preview else []):
            forecast = self.forecasts.get(fc.place_key(place))
            if force or not forecast or forecast.stale:
                self._fetch(place)

    def _units_changed(self):
        # the numbers come in the units asked for: everything anew
        self.forecasts.clear()
        shown = self.preview or self.current
        if shown:
            self.page.show_message(shown, 'Loading the Weather…', None, spinner=True)
        self.refresh_all(force=True)

    # ---------- search ----------

    def _search(self):
        query = self.search.get_text().strip()
        if self._search_cancellable:
            self._search_cancellable.cancel()
        if len(query) < 2:
            self.side_stack.set_visible_child_name('places')
            return
        self.side_stack.set_visible_child_name('results')
        self.results_status.set_label('Searching…')
        self.results.remove_all()
        cancellable = Gio.Cancellable()
        self._search_cancellable = cancellable

        def done(results, error):
            if cancellable.is_cancelled():
                return
            self.results.remove_all()
            for place in results:
                row = Adw.ActionRow(title=GLib.markup_escape_text(place['name']),
                                    subtitle=GLib.markup_escape_text(place['label']), activatable=True)
                row.place = place
                self.results.append(row)
            self.results_status.set_label('' if results else (f'Search failed: {error}' if error else
                                                              'No place found.'))

        self.client.search(query, done, cancellable)

    def _show_preview(self, place):
        self.preview = place
        self.places_list.unselect_all()
        self.add_button.set_visible(not any(same_place(p, place) for p in self.places))
        self._show(place)
        if self.split.get_collapsed():
            self.split.set_show_sidebar(False)

    def _add_preview(self):
        place = self.preview
        if not place:
            return
        self.preview = None
        self.add_button.set_visible(False)
        self.search.set_text('')
        places = self.places + [place]
        self.settings.set_int('selected', len(places) - 1)
        self._save_places(places)

    def _close(self, window):
        if not self.is_maximized():
            width, height = self.get_default_size()
            self.settings.set_int('window-width', width)
            self.settings.set_int('window-height', height)
        GLib.source_remove(self._refresh_id)
        return False


class WeatherApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.settings = None
        for name, kind, text in (('name', GLib.OptionArg.STRING, 'The place to show: its name'),
                                 ('latitude', GLib.OptionArg.DOUBLE, 'its latitude'),
                                 ('longitude', GLib.OptionArg.DOUBLE, 'its longitude')):
            self.add_main_option(name, 0, GLib.OptionFlags.NONE, kind, text, None)
        quit_action = Gio.SimpleAction.new('quit', None)
        quit_action.connect('activate', lambda *_: self.quit())
        self.add_action(quit_action)
        self.set_accels_for_action('app.quit', ['<Control>q'])
        self.set_accels_for_action('window.close', ['<Control>w'])

    def do_startup(self):
        Adw.Application.do_startup(self)
        self.settings = Gio.Settings.new(SCHEMA)
        for key in ('temperature-unit', 'wind-unit', 'precipitation-unit'):
            self.add_action(self.settings.create_action(key))
        # the first start: the Weather widget's place
        if self.settings.get_string('places') in ('', '[]'):
            place = widget_place()
            if place:
                self.settings.set_string('places', json.dumps([place], ensure_ascii=False))
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, 'style.css'))
        # above the MacTahoe theme, which comes as the user's own gtk.css (that has the priority USER)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

    def do_activate(self):
        window = self.get_active_window() or WeatherWindow(self)
        window.present()
        return window

    def do_command_line(self, command_line):
        options = command_line.get_options_dict().end().unpack()
        window = self.do_activate()
        if 'latitude' in options and 'longitude' in options:
            name = options.get('name') or 'Here'
            window.show_place({'name': name, 'label': name, 'latitude': options['latitude'],
                               'longitude': options['longitude']})
        return 0


def main(argv):
    return WeatherApp().run(argv)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
