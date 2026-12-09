"""World Clock: the time in other cities as analog clocks (white by day, black by night), the computer's own first.
The cities are searched in libgweather's list of the world's cities with their time zones."""

import unicodedata

import gi

gi.require_version('GWeather', '4.0')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, GWeather, Pango  # noqa: E402

from . import face, store  # noqa: E402

FACE_SIZE = 132
MAX_RESULTS = 60


def fold(text):
    """For searching: lower case, without accents (Sao Paulo finds São Paulo)."""
    text = unicodedata.normalize('NFKD', text.casefold())
    return ''.join(c for c in text if not unicodedata.combining(c))


_cities = None


def cities():
    """Every city libgweather knows: [{name, region, country, tz, key}] (read once, ~4000 cities)."""
    global _cities
    if _cities is not None:
        return _cities
    _cities = []
    seen = set()
    stack = [(GWeather.Location.get_world(), '')]
    while stack:
        parent, region = stack.pop()
        child = parent.next_child(None)
        while child:
            level = child.get_level()
            child_region = child.get_name() if level == GWeather.LocationLevel.ADM1 else region
            if level == GWeather.LocationLevel.CITY:
                tz = child.get_timezone()
                ident = tz.get_identifier() if tz else None
                name = child.get_name()
                country = child.get_country_name() or ''
                if ident and (name, region, country) not in seen:
                    seen.add((name, region, country))
                    _cities.append({'name': name, 'region': region, 'country': country, 'tz': ident,
                                    'key': fold(f'{name} {region} {country}'), 'name_key': fold(name)})
            else:
                stack.append((child, child_region))
            child = parent.next_child(child)
    return _cities


def search(query):
    words = fold(query).split()
    if not words:
        return []
    results = []
    for city in cities():
        key_words = city['key'].split()
        if not all(any(word.startswith(w) for word in key_words) for w in words):
            continue
        # the city's own name first, then shorter names
        rank = 0 if city['name_key'].startswith(fold(query)) else 1
        results.append((rank, len(city['name']), city['name'], city))
    results.sort(key=lambda r: r[:3])
    return [r[3] for r in results[:MAX_RESULTS]]


def place_text(city):
    return ', '.join(part for part in (city.get('region'), city.get('country')) if part)


class CityCard(Gtk.Box):
    """One clock: the face, the city, its day and hours against here, the time."""

    def __init__(self, page, city):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4, halign=Gtk.Align.CENTER)
        self.add_css_class('city-card')
        self.city = city
        self.page = page
        self.tz = GLib.TimeZone.new_identifier(city['tz']) if city else GLib.TimeZone.new_local()

        overlay = Gtk.Overlay()
        self.face = Gtk.DrawingArea(content_width=FACE_SIZE, content_height=FACE_SIZE)
        self.face.set_draw_func(self._draw)
        overlay.set_child(self.face)
        if city:
            self.remove_button = Gtk.Button(icon_name='window-close-symbolic', halign=Gtk.Align.START,
                                            valign=Gtk.Align.START, visible=False, tooltip_text='Remove')
            self.remove_button.add_css_class('circular')
            self.remove_button.add_css_class('city-remove')
            self.remove_button.connect('clicked', lambda *_: page.remove_city(city))
            overlay.add_overlay(self.remove_button)
            motion = Gtk.EventControllerMotion()
            motion.connect('enter', lambda *_: self.remove_button.set_visible(True))
            motion.connect('leave', lambda *_: self.remove_button.set_visible(False))
            self.add_controller(motion)
            # right-click: remove, move
            click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
            click.connect('pressed', self._menu)
            self.add_controller(click)
        self.append(overlay)

        self.name = Gtk.Label(label=city['name'] if city else store.local_tz_name(),
                              ellipsize=Pango.EllipsizeMode.END, max_width_chars=16)
        self.name.add_css_class('city-name')
        self.name.set_tooltip_text(place_text(city) if city else 'This computer’s time zone')
        self.offset = Gtk.Label()
        self.offset.add_css_class('city-offset')
        self.time = Gtk.Label()
        self.time.add_css_class('city-time')
        for widget in (self.name, self.offset, self.time):
            self.append(widget)
        self.update()

    def update(self):
        now = GLib.DateTime.new_now_local()
        there = now.to_timezone(self.tz)
        self.offset.set_label(store.offset_text(self.tz, now) if self.city else 'Local time')
        self.time.set_label(store.format_clock(there))
        self.face.queue_draw()

    def _draw(self, area, cr, width, height):
        there = GLib.DateTime.new_now(self.tz)
        face.draw_face(cr, width, height, there, store.is_night(there))

    def _menu(self, gesture, n, x, y):
        context_menu(self, x, y, [
            ('Move Left', lambda: self.page.move_city(self.city, -1)),
            ('Move Right', lambda: self.page.move_city(self.city, 1)),
            ('Remove', lambda: self.page.remove_city(self.city)),
        ])


def context_menu(widget, x, y, items):
    """A menu at the pointer: [(label, callback)]."""
    menu = Gio.Menu()
    group = Gio.SimpleActionGroup()
    for i, (label, callback) in enumerate(items):
        action = Gio.SimpleAction.new(f'item{i}', None)
        action.connect('activate', lambda a, p, cb=callback: cb())
        group.add_action(action)
        menu.append(label, f'context.item{i}')
    widget.insert_action_group('context', group)
    popover = Gtk.PopoverMenu(menu_model=menu, has_arrow=False)
    popover.set_parent(widget)
    rect = Gdk.Rectangle()
    rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
    popover.set_pointing_to(rect)
    popover.connect('closed', lambda p: GLib.idle_add(p.unparent))
    popover.popup()


class WorldPage(Gtk.Box):
    def __init__(self, settings):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.settings = settings
        self.cards = []
        self._tick_id = 0

        self.flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, valign=Gtk.Align.START,
                                min_children_per_line=1, max_children_per_line=8, column_spacing=28,
                                row_spacing=28)
        self.flow.add_css_class('world-grid')
        scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scrolled.set_child(self.flow)
        self.append(scrolled)

        self.empty = Gtk.Label(label='Add cities with +', margin_bottom=24)
        self.empty.add_css_class('dim-label')
        self.append(self.empty)

        settings.connect('changed::world-clocks', lambda *_: self.rebuild())
        self.connect('map', lambda *_: self._start())
        self.connect('unmap', lambda *_: self._stop())
        self.rebuild()

    @property
    def clocks(self):
        return store.load(self.settings, 'world-clocks')

    def rebuild(self):
        self.flow.remove_all()
        clocks = self.clocks
        self.cards = [CityCard(self, None)] + [CityCard(self, city) for city in clocks]
        for card in self.cards:
            self.flow.append(card)
            card.get_parent().set_focusable(False)
        self.empty.set_visible(not clocks)

    def add_city(self, city):
        clocks = self.clocks
        entry = {key: city[key] for key in ('name', 'region', 'country', 'tz') if city.get(key)}
        if not any(c.get('name') == entry['name'] and c.get('tz') == entry['tz'] for c in clocks):
            store.save(self.settings, 'world-clocks', clocks + [entry])

    def remove_city(self, city):
        store.save(self.settings, 'world-clocks', [c for c in self.clocks if c != city])

    def move_city(self, city, step):
        clocks = self.clocks
        if city not in clocks:
            return
        i = clocks.index(city)
        j = max(0, min(len(clocks) - 1, i + step))
        clocks.insert(j, clocks.pop(i))
        store.save(self.settings, 'world-clocks', clocks)

    def add(self, window):
        CityDialog(self).present(window)

    # one redraw a second, on the second, while the page shows
    def _start(self):
        if self._tick_id:
            return
        for card in self.cards:
            card.update()
        delay = 1000 - GLib.get_real_time() // 1000 % 1000
        self._tick_id = GLib.timeout_add(delay, self._tick)

    def _tick(self):
        for card in self.cards:
            card.update()
        delay = 1000 - GLib.get_real_time() // 1000 % 1000
        self._tick_id = GLib.timeout_add(delay, self._tick)
        return GLib.SOURCE_REMOVE

    def _stop(self):
        if self._tick_id:
            GLib.source_remove(self._tick_id)
            self._tick_id = 0


class CityDialog(Adw.Dialog):
    """Search a city and add its clock."""

    def __init__(self, page):
        super().__init__(title='Add City', content_width=440, content_height=520)
        self.page = page
        view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        view.add_top_bar(header)
        self.entry = Gtk.SearchEntry(placeholder_text='Search for a city', hexpand=True, margin_start=12,
                                     margin_end=12, margin_bottom=6)
        self.entry.connect('search-changed', lambda *_: self._search())
        self.entry.connect('activate', lambda *_: self._activate_first())
        entry_bar = Gtk.Box()
        entry_bar.append(self.entry)
        view.add_top_bar(entry_bar)

        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, margin_start=12, margin_end=12,
                                margin_bottom=12, valign=Gtk.Align.START)
        self.list.add_css_class('boxed-list')
        self.list.connect('row-activated', lambda box, row: self._add(row.city))
        self.status = Adw.StatusPage(icon_name='find-location-symbolic', title='Search for a City',
                                     description='The clock shows its time, day and night.')
        self.status.add_css_class('compact')
        self.stack = Gtk.Stack()
        scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scrolled.set_child(self.list)
        self.stack.add_named(scrolled, 'results')
        self.stack.add_named(self.status, 'status')
        self.stack.set_visible_child_name('status')
        view.set_content(self.stack)
        self.set_child(view)
        self.set_focus(self.entry)

    def _search(self):
        self.list.remove_all()
        query = self.entry.get_text().strip()
        results = search(query) if query else []
        now = GLib.DateTime.new_now_local()
        for city in results:
            tz = GLib.TimeZone.new_identifier(city['tz'])
            row = Adw.ActionRow(title=GLib.markup_escape_text(city['name']),
                                subtitle=GLib.markup_escape_text(place_text(city)), activatable=True)
            row.city = city
            time = Gtk.Label(label=store.format_clock(now.to_timezone(tz)))
            time.add_css_class('numeric')
            offset = Gtk.Label(label=store.offset_text(tz, now))
            offset.add_css_class('dim-label')
            offset.add_css_class('caption')
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
            time.set_halign(Gtk.Align.END)
            offset.set_halign(Gtk.Align.END)
            box.append(time)
            box.append(offset)
            row.add_suffix(box)
            self.list.append(row)
        if results:
            self.stack.set_visible_child_name('results')
        else:
            self.status.set_title('No City Found' if query else 'Search for a City')
            self.status.set_description('Try another name, or the country’s capital.' if query
                                        else 'The clock shows its time, day and night.')
            self.stack.set_visible_child_name('status')

    def _activate_first(self):
        row = self.list.get_row_at_index(0)
        if row:
            self._add(row.city)

    def _add(self, city):
        self.page.add_city(city)
        self.close()
