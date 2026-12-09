"""Vitals: Vitals Hoeen's system monitor, in place of GNOME's. The sensor groups of Vitals' menu with its icons and
colors (those of the Vitals widgets) on the left, each with its value now; the chosen one on the right: its graph of the
last minutes, its numbers, and its processes (processor, memory, storage, network; an app's together, as one row to
open: quit them, inspect them) or its sensors (temperatures, fans by the names of GNOME Settings' Fans page, voltages,
the graphics card, the batteries). Groups without anything to show (a computer without fans, a VM) are left out, as in
Vitals' menu."""

import os
import platform
import sys
import time

import gi
import psutil

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from . import procs, sensors  # noqa: E402
from .graph import Graph  # noqa: E402

APP_ID = 'io.github.rettungsreifen.Vitals'
HERE = os.path.dirname(os.path.abspath(__file__))
REFRESH = 2  # seconds
# Vitals' icons: next to the app when packaged, else the extension's in the checkout
ICONS = next(path for path in (os.path.join(HERE, 'icons'), os.path.join(HERE, '..', '..', 'icons', 'gnome'))
             if os.path.isdir(path))

# Vitals' groups in the order of its menu, with its icons and the Vitals widgets' colors (macOS's system colors)
GROUPS = [
    ('processor', 'Processor', 'cpu', (0.04, 0.52, 1.0)),
    ('memory', 'Memory', 'memory', (0.19, 0.82, 0.35)),
    ('gpu', 'Graphics', 'gpu', (0.75, 0.35, 0.95)),
    ('temperature', 'Temperature', 'temperature', (1.0, 0.62, 0.04)),
    ('fan', 'Fans', 'fan', (0.39, 0.82, 1.0)),
    ('voltage', 'Voltage', 'voltage', (1.0, 0.84, 0.04)),
    ('system', 'System', 'system', (1.0, 0.22, 0.37)),
    ('network', 'Network', 'network', (0.35, 0.78, 0.98)),
    ('storage', 'Storage', 'storage', (1.0, 0.84, 0.04)),
    ('battery', 'Battery', 'battery', (0.19, 0.82, 0.35)),
]
COLORS = {group: color for group, _name, _icon, color in GROUPS}
# the groups with processes, their table's columns and first sort
PROCESS_COLUMNS = {
    'processor': (['cpu', 'cpu_time', 'threads'], 'cpu'),
    'memory': (['memory', 'threads'], 'memory'),
    'storage': (['written', 'read'], 'written'),
    'network': (['connections'], 'connections'),
}
COLUMN_INFO = {
    'cpu': ('% CPU', lambda v: f'{v:.1f}'),
    'cpu_time': ('CPU Time', lambda v: duration(v)),
    'threads': ('Threads', str),
    'memory': ('Memory', lambda v: size(v)),
    'written': ('Bytes Written', lambda v: size(v)),
    'read': ('Bytes Read', lambda v: size(v)),
    'connections': ('Connections', str),
}


def size(value):
    return GLib.format_size(int(value)) if value else '—'


def rate(value):
    return f'{GLib.format_size(int(value))}/s'


def duration(seconds):
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return f'{hours}:{minutes:02}:{seconds:02}'


def css_color(color):
    return '#%02x%02x%02x' % tuple(int(c * 255) for c in color)


def group_icon(icon, pixel_size=16):
    image = Gtk.Image.new_from_gicon(Gio.FileIcon.new(Gio.File.new_for_path(
        os.path.join(ICONS, f'{icon}-symbolic.svg'))))
    image.set_pixel_size(pixel_size)
    return image


def keep(history, value, length=90):
    history.append(value)
    del history[:-length]


# ---------- the process tables ----------

class ProcessTable(Gtk.ScrolledWindow):
    """the processes with a group's columns, an app's together (a row to open, procs.Group); filtered by the window's
    search, sorted by the clicked column (the processes of an app among themselves)"""

    def __init__(self, store, columns, first, shown):
        super().__init__(vexpand=True)
        self.filter = Gtk.CustomFilter.new(shown)
        filtered = Gtk.FilterListModel(model=store, filter=self.filter)
        self.tree = Gtk.TreeListModel.new(filtered, False, False,
                                          lambda row: row.children if isinstance(row, procs.Group) else None)
        self.view = Gtk.ColumnView(css_classes=['vitals-table'], hexpand=True, vexpand=True)
        self.sorted = Gtk.SortListModel(model=self.tree, sorter=Gtk.TreeListRowSorter.new(self.view.get_sorter()))
        self.selection = Gtk.SingleSelection(model=self.sorted, autoselect=False, can_unselect=True)
        self.view.set_model(self.selection)
        self.columns = {}
        for key in ['name'] + columns + ['pid', 'user']:
            title, show = {'name': ('Process Name', None), 'pid': ('PID', str), 'user': ('User', None)}.get(
                key, COLUMN_INFO.get(key, (key, str)))
            column = Gtk.ColumnViewColumn(title=title, factory=self._factory(key, show), resizable=True,
                                          expand=key == 'name')
            column.set_sorter(self._sorter(key))
            self.view.append_column(column)
            self.columns[key] = column
        self.set_child(self.view)
        self.view.sort_by_column(self.columns[first], Gtk.SortType.DESCENDING)

    @staticmethod
    def _factory(prop, show):
        """a column's cells; the name's with the arrow that opens an app's processes, and their number"""
        factory = Gtk.SignalListItemFactory()
        with_icon = prop == 'name'

        def setup(_f, item):
            box = Gtk.Box(spacing=8)
            if with_icon:
                box.append(Gtk.Image(pixel_size=16))
            label = Gtk.Label(xalign=0 if with_icon or prop == 'user' else 1, hexpand=True,
                              ellipsize=Pango.EllipsizeMode.END if with_icon else Pango.EllipsizeMode.NONE,
                              css_classes=['numeric'])
            box.append(label)
            box.label = label
            if with_icon:
                box.count = Gtk.Label(css_classes=['dim-label', 'numeric', 'vitals-count'])
                box.append(box.count)
                item.set_child(Gtk.TreeExpander(child=box))
            else:
                item.set_child(box)

        def update(proc, _pspec, item):
            cell = item.get_child()
            if cell is None:
                return
            box = cell.get_child() if with_icon else cell
            value = proc.get_property(prop)
            box.label.set_label(show(value) if show else str(value or ''))
            if with_icon:
                image = box.get_first_child()
                image.set_from_gicon(proc.icon) if proc.icon else image.clear()
                group = isinstance(proc, procs.Group)
                many = group and proc.count > 1
                box.count.set_visible(many)
                box.count.set_label(str(proc.count) if many else '')
                # an app with one process: nothing to open
                cell.set_hide_expander(not many)

        def bind(_f, item):
            row = item.get_item()
            proc = row.get_item()
            if with_icon:
                item.get_child().set_list_row(row)
            update(proc, None, item)
            item.handlers = [proc.connect(f'notify::{prop.replace("_", "-")}', update, item)]
            if with_icon and isinstance(proc, procs.Group):
                item.handlers.append(proc.connect('notify::count', update, item))
            item.proc = proc

        def unbind(_f, item):
            for handler in getattr(item, 'handlers', []):
                item.proc.disconnect(handler)
            item.handlers = []
            item.proc = None
            if with_icon:
                item.get_child().set_list_row(None)

        for signal, callback in (('setup', setup), ('bind', bind), ('unbind', unbind)):
            factory.connect(signal, callback)
        return factory

    @staticmethod
    def _sorter(prop):
        def compare(a, b, _data):
            x, y = a.get_property(prop), b.get_property(prop)
            if isinstance(x, str):
                x, y = x.lower(), y.lower()
            return (x > y) - (x < y)
        return Gtk.CustomSorter.new(compare, None)

    def resort(self):
        """after new values; whoever looks at the top stays there (the list keeps the row it is anchored on in view)"""
        at_top = self.get_vadjustment().get_value() < 1
        column = self.view.get_sorter().get_primary_sort_column()
        if column:
            column.get_sorter().changed(Gtk.SorterChange.DIFFERENT)
        if at_top and self.sorted.get_n_items():
            self.view.scroll_to(0, None, Gtk.ListScrollFlags.NONE, None)

    def chosen(self):
        row = self.selection.get_selected_item()
        return row.get_item() if row else None

    def activated(self, position):
        """a double click opens or closes an app's processes; True when it did"""
        row = self.sorted.get_item(position)
        if row is None or not isinstance(row.get_item(), procs.Group) or row.get_item().count < 2:
            return False
        row.set_expanded(not row.get_expanded())
        return True


# ---------- a group's page ----------

class GroupPage(Gtk.Box):
    def __init__(self, group, name, icon, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.group, self.name, self.window = group, name, window
        color = COLORS[group]
        self.history = []
        self.history2 = []

        top = Gtk.Box(spacing=24, css_classes=['vitals-top'])
        heading = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
        title = Gtk.Box(spacing=8)
        title.append(group_icon(icon, 22))
        title.append(Gtk.Label(label=name, css_classes=['vitals-title'], xalign=0))
        title.add_css_class(f'vitals-{group}')
        heading.append(title)
        self.big = Gtk.Label(xalign=0, css_classes=['vitals-big', 'numeric', f'vitals-{group}'])
        heading.append(self.big)
        self.caption = Gtk.Label(xalign=0, css_classes=['dim-label'], ellipsize=Pango.EllipsizeMode.END)
        heading.append(self.caption)
        top.append(heading)
        series = [(self.history, color)]
        if group in ('network', 'storage'):
            series.append((self.history2, (1.0, 0.27, 0.23)))
        # percent and °C on a fixed scale; the others up to their largest value, but not less than this
        scale = 100 if group in ('processor', 'memory', 'gpu', 'temperature', 'battery') else None
        floor = {'fan': 2000, 'system': os.cpu_count() or 1, 'network': 1e6, 'storage': 1e6}.get(group, 0)
        self.graph = Graph(series, scale=scale, floor=floor)
        self.graph.set_content_height(110)
        top.append(self.graph)
        self.append(top)

        self.stats = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=4, min_children_per_line=2,
                                 column_spacing=24, row_spacing=4, css_classes=['vitals-stats'], homogeneous=True)
        self.stat_labels = {}
        self.append(self.stats)

        if group in PROCESS_COLUMNS:
            columns, first = PROCESS_COLUMNS[group]
            self.table = ProcessTable(window.store, columns, first, window.shown)
            self.table.selection.connect('notify::selected', lambda *_: window.selection_changed())
            self.table.view.connect('activate', lambda _v, position: self.table.activated(position) or window.inspect())
            self.append(self.table)
            self.list = None
        else:
            self.table = None
            self.list = Adw.PreferencesPage(vexpand=True)
            self.list_rows = {}
            self.append(self.list)

    def stat(self, name, value):
        """a number below the graph, made the first time"""
        if name not in self.stat_labels:
            box = Gtk.Box(spacing=8)
            box.append(Gtk.Label(label=name, css_classes=['dim-label'], xalign=0, hexpand=True))
            label = Gtk.Label(xalign=1, css_classes=['numeric'])
            box.append(label)
            self.stats.append(box)
            self.stat_labels[name] = label
        self.stat_labels[name].set_label(value)

    def rows(self, sections):
        """the sensor list: {heading: [(label, value text)]}; rebuilt when the sensors change, else updated (by
        place: two chips under one heading may have sensors of the same name)"""
        layout = [(heading, [label for label, _v in rows]) for heading, rows in sections.items()]
        if layout != getattr(self, '_layout', None):
            self._layout = layout
            for group in list(getattr(self, '_groups', [])):
                self.list.remove(group)
            self._groups = []
            self.list_rows = {}
            for heading, rows in sections.items():
                group = Adw.PreferencesGroup(title=GLib.markup_escape_text(heading))
                for index, (label, _value) in enumerate(rows):
                    row = Adw.ActionRow(title=GLib.markup_escape_text(label))
                    value = Gtk.Label(css_classes=['numeric'])
                    row.add_suffix(value)
                    group.add(row)
                    self.list_rows[(heading, index)] = value
                self.list.add(group)
                self._groups.append(group)
        for heading, rows in sections.items():
            for index, (_label, value) in enumerate(rows):
                self.list_rows[(heading, index)].set_label(value)


# ---------- the window ----------

class VitalsWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Vitals', default_width=1080, default_height=740)
        self.set_size_request(380, 480)
        self.store = Gio.ListStore(item_type=procs.Row)
        self.sampler = procs.Sampler(self.store)
        self.hardware = sensors.Hardware()
        self.readings = {}
        self.tick_count = 0

        # the content: the chosen group
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.pages = {}
        self.search = Gtk.SearchEntry(placeholder_text='Search', width_chars=12)
        self.search.connect('search-changed', lambda *_: self._filter_changed())
        self.which = Gtk.DropDown.new_from_strings(['All Processes', 'My Processes'])
        self.which.connect('notify::selected', lambda *_: self._filter_changed())
        for group, name, icon, _color in GROUPS:
            page = GroupPage(group, name, icon, self)
            self.pages[group] = page
            self.stack.add_named(page, group)
        self.stop_button = Gtk.Button(icon_name='process-stop-symbolic', tooltip_text='Quit Process', sensitive=False)
        self.stop_button.connect('clicked', lambda *_: self.ask_stop())
        self.info_button = Gtk.Button(icon_name='help-about-symbolic', tooltip_text='Inspect', sensitive=False)
        self.info_button.connect('clicked', lambda *_: self.inspect())
        content_header = Adw.HeaderBar()
        self.content_title = Adw.WindowTitle()
        content_header.set_title_widget(self.content_title)
        content_header.pack_start(self.stop_button)
        content_header.pack_start(self.info_button)
        content_header.pack_end(self.search)
        content_header.pack_end(self.which)
        content_view = Adw.ToolbarView()
        content_view.add_top_bar(content_header)
        self.toast = Adw.ToastOverlay(child=self.stack)
        content_view.set_content(self.toast)
        self.content_page = Adw.NavigationPage(title='Vitals', child=content_view)

        # the sidebar: Vitals' groups with their values
        self.sidebar = Gtk.ListBox(css_classes=['navigation-sidebar'])
        self.side_rows = {}
        for group, name, icon, _color in GROUPS:
            row = Gtk.ListBoxRow()
            row.group = group
            box = Gtk.Box(spacing=10, margin_top=4, margin_bottom=4)
            image = group_icon(icon, 18)
            image.add_css_class(f'vitals-{group}')
            box.append(image)
            box.append(Gtk.Label(label=name, xalign=0, hexpand=True))
            value = Gtk.Label(css_classes=['dim-label', 'numeric'])
            box.append(value)
            row.set_child(box)
            row.value = value
            self.sidebar.append(row)
            self.side_rows[group] = row
        self.sidebar.connect('row-selected', lambda _l, row: row and self.show_group(row.group))
        sidebar_view = Adw.ToolbarView()
        sidebar_view.add_top_bar(Adw.HeaderBar())
        sidebar_view.set_content(Gtk.ScrolledWindow(child=self.sidebar, vexpand=True,
                                                     hscrollbar_policy=Gtk.PolicyType.NEVER))
        sidebar_page = Adw.NavigationPage(title='Vitals', child=sidebar_view)
        self.split = Adw.NavigationSplitView(sidebar=sidebar_page, content=self.content_page,
                                             min_sidebar_width=220, max_sidebar_width=280)
        self.set_content(self.split)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 640sp'))
        narrow.add_setter(self.split, 'collapsed', True)
        self.add_breakpoint(narrow)

        keys = Gtk.ShortcutController(scope=Gtk.ShortcutScope.MANAGED)
        keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string('<Control>f'),
                                       action=Gtk.CallbackAction.new(lambda *_: self.search.grab_focus() or True)))
        keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string('Delete'),
                                       action=Gtk.CallbackAction.new(lambda *_: self.ask_stop() or True)))
        self.add_controller(keys)

        self.sampler.refresh()
        self.hardware.read_batteries()
        self._read_hardware()
        self.group = None
        self.sidebar.select_row(self.side_rows['processor'])
        self.timer = GLib.timeout_add_seconds(REFRESH, self._tick)
        self.connect('close-request', self._closed)

    def _closed(self, *_args):
        GLib.source_remove(self.timer)
        return False

    # ---------- refreshing ----------

    def _tick(self):
        self.tick_count += 1
        self.sampler.refresh(with_connections=self.group == 'network')
        if self.tick_count % 5 == 0:
            self.hardware.read_batteries()
        self._read_hardware()
        page = self.pages.get(self.group)
        if page and page.table:
            page.table.resort()
        return GLib.SOURCE_CONTINUE

    def _read_hardware(self):
        self.hwmon = self.hardware.hwmon()
        self.hardware.read_gpu(self._update)

    def _update(self):
        """the sidebar's values, the histories, and the shown page"""
        t = self.sampler.totals
        hw, gpu = self.hwmon, self.hardware.gpu
        temps = [value for _h, _l, value in hw['temperature']]
        fans = [value for _h, _l, value in hw['fan']]
        disks = sensors.disks()
        root = disks[0] if disks else None
        load = os.getloadavg()
        values = {
            'processor': (f"{t['user'] + t['system']:.0f} %", t['user'] + t['system'], None),
            'memory': (f"{t['memory_percent']:.0f} %", t['memory_percent'], None),
            'gpu': (f"{gpu['usage']:.0f} %" if gpu and gpu.get('usage') is not None else None,
                    gpu.get('usage') if gpu else None, None),
            'temperature': (f'{max(temps):.0f} °C' if temps else None, max(temps) if temps else None, None),
            'fan': (f'{max(fans):,.0f} RPM'.replace(',', '.') if fans else None, max(fans) if fans else None, None),
            'voltage': (f"{len(hw['voltage'])}" if hw['voltage'] else None, None, None),
            'system': (f'{load[0]:.2f}', load[0], None),
            'network': (rate(t['received']), t['received'], t['sent']),
            'storage': (f'{root[2] / root[3] * 100:.0f} %' if root else None, t['read'], t['write']),
            'battery': (f'{min(b[1] for b in self.hardware.batteries):.0f} %' if self.hardware.batteries else None,
                        None, None),
        }
        for group, (text, value, value2) in values.items():
            row = self.side_rows[group]
            # a group without anything to show is left out (as in Vitals' menu)
            row.set_visible(text is not None)
            row.value.set_label(text or '')
            page = self.pages[group]
            if value is not None:
                keep(page.history, value)
            if value2 is not None:
                keep(page.history2, value2)
        # a group that stays without values (after the first refreshes: the graphics card is read in the background)
        if self.group and not self.side_rows[self.group].get_visible() and self.tick_count >= 2:
            self.sidebar.select_row(self.side_rows['processor'])
        elif self.group and self.sidebar.get_selected_row() is not self.side_rows[self.group] and \
                self.side_rows[self.group].get_visible():
            self.sidebar.select_row(self.side_rows[self.group])
        self._update_page(self.group, values)

    def _update_page(self, group, values):
        page = self.pages.get(group)
        if not page:
            return
        t, hw, gpu = self.sampler.totals, self.hwmon, self.hardware.gpu
        page.big.set_label(values[group][0] or '—')
        if group == 'processor':
            try:
                freq = psutil.cpu_freq()
            except (AttributeError, OSError):
                freq = None
            page.caption.set_label(f"{os.cpu_count()} cores · {cpu_model()}")
            page.stat('System', f"{t['system']:.1f} %")
            page.stat('User', f"{t['user']:.1f} %")
            page.stat('Idle', f"{t['idle']:.1f} %")
            page.stat('Temperature', f"{t['temperature']:.0f} °C" if t['temperature'] is not None else '—')
            page.stat('Frequency', f'{freq.current / 1000:.2f} GHz' if freq else '—')
            page.stat('Processes', f"{t['processes']:,}".replace(',', '.'))
            page.stat('Threads', f"{t['threads']:,}".replace(',', '.'))
        elif group == 'memory':
            page.caption.set_label(f"{size(t['memory_used'])} of {size(t['memory_total'])} used")
            page.stat('Used', size(t['memory_used']))
            page.stat('Cached Files', size(t['cached']))
            page.stat('Swap Used', f"{size(t['swap_used'])} of {size(t['swap_total'])}")
            page.stat('Physical Memory', size(t['memory_total']))
        elif group == 'storage':
            page.caption.set_label(f"read {rate(t['read'])} · written {rate(t['write'])}")
            page.stat('Reads/sec', f"{t['reads']:.0f}")
            page.stat('Writes/sec', f"{t['writes']:.0f}")
            page.stat('Data read', size(t['data_read']))
            page.stat('Data written', size(t['data_written']))
            for mount, device, used, total in sensors.disks():
                page.stat(mount, f'{size(used)} of {size(total)}')
        elif group == 'network':
            page.caption.set_label(f"↓ {rate(t['received'])} · ↑ {rate(t['sent'])}")
            page.stat('Packets in/sec', f"{t['packets_in']:.0f}")
            page.stat('Packets out/sec', f"{t['packets_out']:.0f}")
            page.stat('Data received', size(t['data_received']))
            page.stat('Data sent', size(t['data_sent']))
            for name, addresses in sensors.interfaces():
                page.stat(name, addresses[0] if addresses else 'connected')
        elif group == 'gpu':
            if gpu:
                page.caption.set_label(gpu['name'])
                page.rows({gpu['name']: [
                    ('Utilization', f"{gpu['usage']:.0f} %" if gpu.get('usage') is not None else '—'),
                    ('Temperature', f"{gpu['temperature']:.0f} °C" if gpu.get('temperature') is not None else '—'),
                    ('Memory', f"{size(gpu['memory_used'])} of {size(gpu['memory_total'])}"),
                    ('Power', f"{gpu['power']:.1f} W" if gpu.get('power') is not None else '—'),
                    ('Fan', f"{gpu['fan']:.0f} %" if gpu.get('fan') is not None else '—'),
                    ('Clock', f"{gpu['clock']:.0f} MHz" if gpu.get('clock') is not None else '—'),
                ]})
        elif group in ('temperature', 'fan', 'voltage'):
            unit = {'temperature': lambda v: f'{v:.1f} °C', 'fan': lambda v: f'{v:,.0f} RPM'.replace(',', '.'),
                    'voltage': lambda v: f'{v:.3f} V'}[group]
            sections = {}
            for heading, label, value in hw[group]:
                sections.setdefault(heading, []).append((label, unit(value)))
            page.caption.set_label({'temperature': 'the hottest sensor', 'fan': 'the fastest fan',
                                    'voltage': 'sensors'}[group])
            page.rows(sections)
        elif group == 'system':
            uptime = int(time.time() - psutil.boot_time())
            page.caption.set_label(f'{platform.system()} {platform.release()}')
            page.stat('Load 1 min', f'{os.getloadavg()[0]:.2f}')
            page.stat('Load 5 min', f'{os.getloadavg()[1]:.2f}')
            page.stat('Load 15 min', f'{os.getloadavg()[2]:.2f}')
            page.stat('Up', f'{uptime // 86400} d {uptime % 86400 // 3600} h {uptime % 3600 // 60} min')
            page.stat('Processes', f"{t['processes']:,}".replace(',', '.'))
            page.stat('Threads', f"{t['threads']:,}".replace(',', '.'))
        elif group == 'battery':
            page.caption.set_label('devices with a battery')
            page.rows({'Batteries': [(name, f"{percent:.0f} %{' · charging' if charging else ''}")
                                     for name, percent, charging, _kind in self.hardware.batteries]})
        page.graph.queue_draw()

    # ---------- groups, search, processes ----------

    def show_group(self, group):
        self.group = group
        self.stack.set_visible_child_name(group)
        name = dict((g, n) for g, n, _i, _c in GROUPS)[group]
        self.content_title.set_title(name)
        self.content_page.set_title(name)
        with_processes = group in PROCESS_COLUMNS
        for widget in (self.search, self.which, self.stop_button, self.info_button):
            widget.set_visible(with_processes)
        self.selection_changed()
        if hasattr(self, 'hwmon'):
            self._update()
        self.split.set_show_content(True)

    def shown(self, row):
        """a row at the top: a process, or an app's group (when one of its processes is searched for too)"""
        if self.which.get_selected() == 1 and not row.mine:
            return False
        text = self.search.get_text().strip().lower()
        return not text or any(text in proc.name.lower() or text == str(proc.pid)
                               for proc in [row] + (row.procs() if isinstance(row, procs.Group) else []))

    def _filter_changed(self):
        for page in self.pages.values():
            if page.table:
                page.table.filter.changed(Gtk.FilterChange.DIFFERENT)

    def _chosen(self):
        page = self.pages.get(self.group)
        return page.table.chosen() if page and page.table else None

    def selection_changed(self):
        chosen = self._chosen() is not None
        self.stop_button.set_sensitive(chosen)
        self.info_button.set_sensitive(chosen)

    def ask_stop(self):
        """quits the chosen process, or all of an app's"""
        proc = self._chosen()
        if proc is None:
            return
        group = isinstance(proc, procs.Group)
        pids = [child.pid for child in proc.procs()] if group else [proc.pid]
        dialog = Adw.AlertDialog(heading=f'Are you sure you want to quit “{proc.name}”?',
                                 body=(f'All its {len(pids)} processes end. ' if len(pids) > 1 else '')
                                 + 'Force Quit ends it at once, unsaved changes are lost.')
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('force', 'Force Quit')
        dialog.add_response('quit', 'Quit')
        dialog.set_response_appearance('force', Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response('quit')
        dialog.set_close_response('cancel')

        def answered(_dialog, response):
            if response in ('quit', 'force') and procs.stop(pids, force=response == 'force'):
                self.toast.add_toast(Adw.Toast(title=f'“{proc.name}” belongs to {proc.user}: not allowed'))
        dialog.connect('response', answered)
        dialog.present(self)

    def inspect(self):
        """the chosen process's details (an app's: its main process's)"""
        proc = self._chosen()
        info = procs.details(proc.pid) if proc else None
        if not info:
            return
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup()
        for title, key in (('Process ID', 'pid'), ('Parent Process', 'parent'), ('User', 'user'),
                           ('Started', 'started'), ('Status', 'status'), ('Command', 'command')):
            row = Adw.ActionRow(title=title, subtitle=GLib.markup_escape_text(str(info[key])),
                                subtitle_selectable=True)
            row.add_css_class('property')
            group.add(row)
        page.add(group)
        dialog = Adw.Dialog(title=proc.name, content_width=520, content_height=460)
        view = Adw.ToolbarView(content=page)
        view.add_top_bar(Adw.HeaderBar())
        dialog.set_child(view)
        dialog.present(self)


_cpu_model = None


def cpu_model():
    global _cpu_model
    if _cpu_model is None:
        _cpu_model = ''
        try:
            with open('/proc/cpuinfo') as f:
                for line in f:
                    if line.startswith('model name'):
                        _cpu_model = ' '.join(line.split(':', 1)[1].split())
                        break
        except OSError:
            pass
    return _cpu_model


class VitalsApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        with open(os.path.join(HERE, 'style.css')) as f:
            text = f.read()
        # the groups' colors, as the Vitals widgets have them
        text += ''.join(f'.vitals-{group} {{ color: {css_color(color)}; }}\n' for group, _n, _i, color in GROUPS)
        css.load_from_string(text)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

    def do_activate(self):
        window = self.get_active_window() or VitalsWindow(self)
        window.present()

    def do_command_line(self, command_line):
        # hoeen-vitals [GROUP]: opens on one of Vitals' groups (processor, memory, gpu, temperature, fan, …)
        args = command_line.get_arguments()[1:]
        self.activate()
        window = self.get_active_window()
        # (a group not read yet is chosen as well: it shows once it has values, else the processor's is taken)
        if args and args[0] in window.side_rows:
            window.show_group(args[0])
        return 0


def main(argv=None):
    return VitalsApp().run(argv or sys.argv)
