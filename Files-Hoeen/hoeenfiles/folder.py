"""A folder in Files Hoeen, as Nautilus shows one: its items as icons (five sizes, Ctrl+plus and minus) or as a list
(name, size: a folder's number of items, modified, the star), sorted as the view menu says (folders first when GTK's
setting says so, as in Nautilus), a floating bar at the bottom right with what is selected or that it loads, a history
for back and forward, and search in it and below (the path bar is the window's, atop it: pathbar.py). Besides folders
it shows Starred (starred.py), Apps (apps.py: the apps, and an app's own folder) and the network's places
(network:///; a server's share is mounted when opened). A folder you may not open offers to open it as the
administrator (gvfs' admin://, which asks for the password).

.appdata, as Windows' AppData: the home folder's hidden files and folders (the apps' settings and data, the shell's
files) shown in one hidden folder of the home folder instead of each on its own, and kept from going by mistake: Files
doesn't trash, delete, rename or move them (protected()). They stay where they are, where the apps look for them."""

import os
import threading
from concurrent.futures import ThreadPoolExecutor

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango

from . import apps
from .starred import STARRED_URI
from .thumbs import kind_of

ATTRIBUTES = ','.join((
    'standard::name', 'standard::display-name', 'standard::edit-name', 'standard::icon', 'standard::symbolic-icon',
    'standard::type', 'standard::size', 'standard::content-type', 'standard::is-hidden', 'standard::is-backup',
    'standard::is-symlink', 'standard::target-uri', 'time::modified', 'thumbnail::path', 'thumbnail::failed',
    'thumbnail::is-valid', 'access::can-rename', 'access::can-delete', 'access::can-trash', 'access::can-write',
    'trash::orig-path', 'trash::deletion-date', 'id::filesystem', 'metadata::trusted', 'access::can-execute',
    'unix::mode',
))
SEARCH_LIMIT = 3000
SEARCH_DEPTH = 10
# Nautilus' zoom levels (the names of its settings) and their icon sizes
GRID_SIZES = {'small': 48, 'small-plus': 64, 'medium': 96, 'large': 128, 'extra-large': 256}
LIST_SIZES = {'small': 16, 'medium': 32, 'large': 48}
# folders' numbers of items for the list, counted beside the window
_counter = ThreadPoolExecutor(max_workers=2)


def file_of(info):
    return info.get_attribute_object('standard::file')


def is_folder(info):
    return info.get_file_type() in (Gio.FileType.DIRECTORY, Gio.FileType.MOUNTABLE) or \
        (info.get_file_type() == Gio.FileType.SHORTCUT and bool(info.get_attribute_string('standard::target-uri')))


_launchers = {}  # (path, modified) → the launcher's app, or None


def launcher_of(info):
    """the app of an app launcher (a .desktop file, as on the desktop), shown with the app's name and icon; else
    None"""
    if info.get_file_type() != Gio.FileType.REGULAR or not info.get_name().endswith('.desktop'):
        return None
    file = file_of(info)
    path = file.get_path() if file else None
    if not path:
        return None
    key = (path, info.get_attribute_uint64('time::modified'))
    if key not in _launchers:
        try:
            _launchers[key] = Gio.DesktopAppInfo.new_from_filename(path)
        except (TypeError, GLib.Error):
            _launchers[key] = None
    return _launchers[key]


def shown_name(info):
    launcher = launcher_of(info)
    return (launcher and launcher.get_name()) or info.get_display_name()


def kind(info):
    return 'App' if launcher_of(info) else kind_of(info)


def sort_key(info):
    key = info.get_attribute_string('hoeen::key')
    if key is None:
        key = GLib.utf8_collate_key_for_filename(shown_name(info), -1)  # "file 2" before "file 10"
        info.set_attribute_string('hoeen::key', key)
    return key


def compare(a, b):
    return (a > b) - (a < b)


def by_name(a, b, _data=None):
    return compare(sort_key(a), sort_key(b))


def by_date(a, b, _data=None):
    return compare(a.get_attribute_uint64('time::modified'), b.get_attribute_uint64('time::modified')) or \
        by_name(a, b)


def by_size(a, b, _data=None):
    size = (lambda i: -1 if is_folder(i) else i.get_size())
    return compare(size(a), size(b)) or by_name(a, b)


def by_kind(a, b, _data=None):
    return compare(kind(a).casefold(), kind(b).casefold()) or by_name(a, b)


def when(info):
    """as Nautilus' simple dates: Today and Yesterday with the time, the day this year, the day and year before"""
    seconds = info.get_attribute_uint64('time::modified')
    if not seconds:
        return '—'
    moment = GLib.DateTime.new_from_unix_local(seconds)
    today = GLib.DateTime.new_now_local()
    if moment.get_year() == today.get_year():
        days = today.get_day_of_year() - moment.get_day_of_year()
        if days == 0:
            return moment.format('Today, %H:%M')
        if days == 1:
            return moment.format('Yesterday, %H:%M')
        return moment.format('%-d %b')
    return moment.format('%-d %b %Y')


def items_text(count):
    return f'{count} item' + ('' if count == 1 else 's')


# the drive Windows Apps Hoeen gives Windows programs (its Wine prefix's drive C:)
WINDOWS_DRIVE = os.path.join(GLib.get_user_data_dir(), 'hoeen-windows', 'drive_c')


# .appdata (as Windows' AppData): a folder of Files' own in the home folder with its hidden files and folders
APPDATA_URI = 'appdata:///'
APPDATA_NAME = '.appdata'
# what the usual ones are for (their tooltips)
APPDATA_ABOUT = {
    '.config': 'Settings of your apps', '.local': 'Data of your apps (the trash, Steam’s library, the Windows drive…)',
    '.cache': 'Files your apps keep to be quicker; they make them again', '.var': 'Data of your apps from the app store',
    '.mozilla': 'Firefox’s profile: bookmarks, passwords, history', '.ssh': 'Your SSH keys',
    '.gnupg': 'Your encryption keys', '.pki': 'Certificates your apps trust', '.steam': 'Links Steam uses',
    '.bashrc': 'The terminal’s settings', '.bashrc.d': 'More of the terminal’s settings',
    '.bash_profile': 'Read by the terminal’s shell when you log in', '.bash_logout': 'Read when a terminal login ends',
    '.bash_history': 'What you typed in the terminal',
}


def vault_folder():
    """where Passwords keeps the password vaults: .passwords in Documents"""
    documents = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOCUMENTS)
    return os.path.join(documents, '.passwords') if documents else None


def protected(file):
    """kept from going by mistake: part of .appdata (the home folder's hidden files and folders, and .local's own
    folders: deleting .local/share would be deleting .local), and Passwords' folder of vaults"""
    if file is not None and file.get_uri() == APPDATA_URI:
        return True
    path = file.get_path() if file else None
    if not path:
        return False
    home = GLib.get_home_dir()
    path = path.rstrip(os.sep)
    parent, name = os.path.split(path)
    if parent == home:
        return name.startswith('.')
    if path == vault_folder():
        return True
    return parent == os.path.join(home, '.local') and name in ('share', 'state', 'bin', 'lib')


def appdata_info():
    """.appdata as an item of the home folder (hidden, as its contents are)"""
    info = Gio.FileInfo()
    info.set_name(APPDATA_NAME)
    info.set_display_name(APPDATA_NAME)
    info.set_file_type(Gio.FileType.DIRECTORY)
    info.set_content_type('inode/directory')
    info.set_is_hidden(True)
    info.set_attribute_boolean('standard::is-backup', False)
    info.set_is_symlink(False)
    info.set_icon(Gio.ThemedIcon.new_from_names(['folder-system', 'folder']))
    info.set_attribute_string('hoeen::about', 'Settings and data of your apps (as AppData on Windows): protected')
    info.set_attribute_boolean('access::can-rename', False)
    info.set_attribute_boolean('access::can-trash', False)
    try:
        home = Gio.File.new_for_path(GLib.get_home_dir()).query_info('time::modified', 0, None)
        info.set_attribute_uint64('time::modified', home.get_attribute_uint64('time::modified'))
    except GLib.Error:
        pass
    info.set_attribute_object('standard::file', Gio.File.new_for_uri(APPDATA_URI))
    return info


def system_name():
    """the system disk's name in the path bar, as Nautilus calls it: the system's ("Hoeen OS")"""
    return GLib.get_os_info('NAME') or 'Computer'


def place_name(file):
    """how a folder is called in the title and the path bar"""
    uri = file.get_uri()
    if apps.app_of(file):
        return apps.name_of(apps.app_of(file))
    if uri == APPDATA_URI:
        return APPDATA_NAME
    if uri == 'admin:///':  # the system disk, opened as the administrator
        return f'{system_name()} (Administrator)'
    for prefix, name in (('trash:', 'Trash'), ('recent:', 'Recent'), ('starred:', 'Starred'), ('network:', 'Network'),
                         ('apps:', 'Apps')):
        if uri.startswith(prefix):
            return name
    path = file.get_path()
    if path == GLib.get_home_dir():
        return 'Home'
    if path == '/':
        return system_name()
    if path == WINDOWS_DRIVE:
        return 'Windows (C:)'
    try:
        return file.query_info('standard::display-name', 0, None).get_display_name()
    except GLib.Error:
        return file.get_basename() or uri


def place_icon(file):
    uri = file.get_uri()
    for prefix, icon in (('trash:', 'user-trash-symbolic'), ('recent:', 'document-open-recent-symbolic'),
                         ('starred:', 'starred-symbolic'), ('network:', 'network-computer-symbolic'),
                         ('apps:', 'view-app-grid-symbolic')):
        if uri.startswith(prefix):
            return icon
    path = file.get_path()
    if path == GLib.get_home_dir():
        return 'user-home-symbolic'
    if uri == APPDATA_URI:
        return 'folder-symbolic'
    if path in ('/', WINDOWS_DRIVE) or uri == 'admin:///':
        return 'drive-harddisk-symbolic'
    return 'folder-symbolic'


class ViewCell(Gtk.Box):
    """an item's cell (a tile, or a cell of the list) under the name of Nautilus' (the theme's rules for them)"""
    __gtype_name__ = 'HoeenViewCell'

    def __init__(self, **properties):
        super().__init__(name='NautilusViewCell', css_classes=['nautilus-view-cell'], **properties)
        self.info = None

    def set_label(self, text):
        self.label.set_label(text)


ViewCell.set_css_name('widget')


class FolderView(Gtk.Box):
    __gsignals__ = {
        'location-changed': (GObject.SignalFlags.RUN_FIRST, None, ()),
        'selection-changed': (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self, window, location):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = window
        self.location = None
        self.back_stack = []
        self.forward_stack = []
        self.query = ''
        self.search_root = None
        self.search_cancel = None
        self.select_when_seen = set()  # uris to select once they show up
        self.bound = {}  # uri → widgets showing it, for thumbnails that arrive later
        self.counts = {}  # a folder's uri → its number of items, or None while counted
        self.count_labels = {}  # a folder's uri → the list's labels waiting for it
        self.cells = set()  # the bound tiles and list names, sized anew on zoom
        self.stars = set()  # the list's bound stars
        self.mounting = None  # the location being mounted (a server's share opened from Network)
        self.mount_pending = False
        self.app_sizes = {}  # Apps: app id → bytes, from the helper
        self.app_loading = False  # an app's places are being looked up
        # apps installed or removed: Apps anew; only while shown (else the monitor would keep a closed tab's view)
        self.apps_watch = 0
        self.connect('realize', lambda *_: self._watch_apps(True))
        self.connect('unrealize', lambda *_: self._watch_apps(False))
        self.loading = False

        # watched for changes only once it is read: a change told while it is read (the trash tells its items as new
        # when it is first looked at) would add an item a second time
        self.directory = Gtk.DirectoryList(attributes=ATTRIBUTES, monitored=False, io_priority=GLib.PRIORITY_DEFAULT)
        self.directory.connect('notify::loading', lambda *_: self._loaded())
        self.directory.connect('notify::error', lambda *_: self._update_state())
        self.found = Gio.ListStore(item_type=Gio.FileInfo)  # search results, or Starred's items
        self.filter = Gtk.CustomFilter.new(self._shown)
        self.filtered = Gtk.FilterListModel(model=self.directory, filter=self.filter)
        # the home folder: its items and .appdata
        self.extra = Gio.ListStore(item_type=Gio.FileInfo)
        parts = Gio.ListStore(item_type=Gio.ListModel)
        parts.append(self.directory)
        parts.append(self.extra)
        self.home_model = Gtk.FlattenListModel(model=parts)

        # the list (its column sorter also sorts the icons)
        self.list = Gtk.ColumnView(enable_rubberband=True,
                                   tab_behavior=Gtk.ListTabBehavior.ITEM)
        self.columns = {}
        for key, title, sorter, expand, width in (('name', 'Name', by_name, True, 300),
                                                  ('size', 'Size', by_size, False, 90),
                                                  ('date', 'Modified', by_date, False, 125),
                                                  ('kind', 'Type', by_kind, False, 150),
                                                  ('star', '', None, False, 36)):
            factory = Gtk.SignalListItemFactory()
            factory.connect('setup', self._list_setup, key)
            factory.connect('bind', self._list_bind, key)
            factory.connect('unbind', self._unbind)
            column = Gtk.ColumnViewColumn(title=title, factory=factory, expand=expand, resizable=key != 'star',
                                          sorter=Gtk.CustomSorter.new(sorter) if sorter else None, fixed_width=width,
                                          visible=key != 'kind')
            self.columns[key] = column
            self.list.append_column(column)
        self.list.sort_by_column(self.columns['name'], Gtk.SortType.ASCENDING)
        self.sorter = Gtk.MultiSorter()
        self.folders_first = Gtk.CustomSorter.new(self._folders_first)
        self.sorter.append(self.folders_first)
        self.sorter.append(self.list.get_sorter())
        self.sorted = Gtk.SortListModel(model=self.filtered, sorter=self.sorter)
        self.selection = Gtk.MultiSelection(model=self.sorted)
        self.selection.connect('selection-changed', lambda *_: self._selection_changed())
        self.sorted.connect('items-changed', self._items_changed)
        self.list.set_model(self.selection)
        self.list.connect('activate', lambda _v, position: self.window.open_item(self.sorted.get_item(position)))

        # the icons
        factory = Gtk.SignalListItemFactory()
        factory.connect('setup', self._grid_setup)
        factory.connect('bind', self._grid_bind)
        factory.connect('unbind', self._unbind)
        self.grid = Gtk.GridView(model=self.selection, factory=factory, enable_rubberband=True, max_columns=40,
                                 tab_behavior=Gtk.ListTabBehavior.ITEM)
        self.grid.connect('activate', lambda _v, position: self.window.open_item(self.sorted.get_item(position)))

        self.views = Gtk.Stack(vexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE,
                               transition_duration=120)
        self.scrollers = {}
        for name, view in (('grid', self.grid), ('list', self.list)):
            # (Nautilus' names for its views: the theme's rules for them)
            scroller = Gtk.ScrolledWindow(child=view, hscrollbar_policy=Gtk.PolicyType.NEVER if name == 'grid'
                                          else Gtk.PolicyType.AUTOMATIC, css_classes=[f'nautilus-{name}-view'])
            self._background_events(scroller)
            self.views.add_named(scroller, name)
            self.scrollers[name] = scroller
        self.empty = Adw.StatusPage(css_classes=['compact', 'files-empty'], visible=False, can_target=False)
        # a folder only the administrator may open: open it as the administrator (gvfs asks for the password)
        self.admin_button = Gtk.Button(label='Open as Administrator', css_classes=['pill', 'suggested-action'],
                                       halign=Gtk.Align.CENTER, visible=False)
        self.admin_button.connect('clicked', lambda *_: self.window.go(
            Gio.File.new_for_uri('admin://' + GLib.uri_escape_string(self.location.get_path(), '/', False))))
        self.empty.set_child(self.admin_button)

        # Nautilus' floating bar: what is selected, or that the folder loads
        self.floating_label = Gtk.Label(ellipsize=Pango.EllipsizeMode.MIDDLE, max_width_chars=60)
        self.floating_spinner = Adw.Spinner(visible=False)
        self.floating = Gtk.Box(spacing=8, css_classes=['floating-bar'], halign=Gtk.Align.END,
                                valign=Gtk.Align.END, can_target=False, visible=False)
        self.floating.append(self.floating_spinner)
        self.floating.append(self.floating_label)

        overlay = Gtk.Overlay(child=self.views, vexpand=True)
        overlay.add_overlay(self.empty)
        overlay.add_overlay(self.floating)
        self.append(overlay)

        self.set_view(window.view_mode)
        self.set_zoom(window.grid_zoom, window.list_zoom)
        self.go(location)

    # ---------- where ----------

    def go(self, location, remember=True):
        if location is None:
            return
        if self.location is not None and location.equal(self.location) and not self.query:
            return
        if remember and self.location is not None:
            self.back_stack.append(self.location)
            self.forward_stack.clear()
        self.stop_search(update=False)
        self.location = location
        self.counts.clear()
        self.directory.set_monitored(False)
        if self.is_starred() or self.is_apps() or self.is_appdata():
            self.directory.set_file(None)
        else:
            self.directory.set_file(location)
        self._show_items()
        self.selection.unselect_all()
        self._update_state()
        self.emit('location-changed')

    def _show_items(self):
        """the location's items: Files' own places' (Starred, Apps, .appdata), else the folder's (the home folder's
        with .appdata)"""
        if self.is_starred() or self.is_apps() or self.is_appdata():
            self.filtered.set_model(self.found)
            self.show_starred() if self.is_starred() else self.show_apps() if self.is_apps() else self.show_appdata()
            return
        home = self.is_home()
        self.extra.splice(0, self.extra.get_n_items(), [appdata_info()] if home else [])
        self.filtered.set_model(self.home_model if home else self.directory)

    def reload(self):
        if self.is_starred() or self.is_apps() or self.is_appdata():
            self._show_items()
        elif self.location and not self.query:
            self.directory.set_file(None)
            self.directory.set_file(self.location)

    def back(self):
        if self.back_stack:
            self.forward_stack.append(self.location)
            self.go(self.back_stack.pop(), remember=False)

    def forward(self):
        if self.forward_stack:
            self.back_stack.append(self.location)
            self.go(self.forward_stack.pop(), remember=False)

    def up(self):
        parent = self.location.get_parent() if self.location and not self.is_virtual() else None
        # .appdata is between the home folder and its hidden items
        if self.is_appdata():
            parent = Gio.File.new_for_path(GLib.get_home_dir())
        elif parent is not None and parent.get_path() == GLib.get_home_dir() and protected(self.location):
            parent = Gio.File.new_for_uri(APPDATA_URI)
        if parent:
            child = self.location
            self.go(parent)
            self.select_files([child])

    @property
    def title(self):
        if self.query:
            return 'Search Everywhere' if self.search_root else f'Searching “{place_name(self.location)}”'
        return place_name(self.location) if self.location else 'Files'

    def is_trash(self):
        return bool(self.location and self.location.get_uri().startswith('trash:'))

    def is_starred(self):
        return bool(self.location and self.location.get_uri() == STARRED_URI)

    def is_home(self):
        return bool(self.location and self.location.get_path() == GLib.get_home_dir())

    def is_appdata(self):
        return bool(self.location and self.location.get_uri() == APPDATA_URI)

    # ---------- .appdata ----------

    def show_appdata(self):
        """the home folder's hidden files and folders"""
        home = Gio.File.new_for_path(GLib.get_home_dir())
        infos = []
        try:
            for info in home.enumerate_children(ATTRIBUTES, Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, None):
                if info.get_name().startswith('.'):
                    info.set_attribute_object('standard::file', home.get_child(info.get_name()))
                    about = APPDATA_ABOUT.get(info.get_name())
                    if about:
                        info.set_attribute_string('hoeen::about', about)
                    infos.append(info)
        except GLib.Error as error:
            self.window.toast(error.message)
        self.found.splice(0, self.found.get_n_items(), infos)

    def is_apps(self):
        """Apps, or an app's own folder"""
        return bool(self.location and self.location.get_uri().startswith(apps.APPS_URI))

    def is_apps_root(self):
        return bool(self.location and self.location.get_uri() == apps.APPS_URI)

    def is_virtual(self):
        """Recent, Starred, Network, Apps, .appdata: nothing can be made or pasted there"""
        return bool(self.location) and self.location.get_uri().startswith(('recent:', 'starred:', 'network:', 'apps:',
                                                                            'appdata:'))

    # ---------- Apps ----------

    def show_apps(self):
        """the apps (their sizes come a moment later), or an app's places"""
        location = self.location
        app_id = apps.app_of(location)
        if app_id is None:
            self.found.splice(0, self.found.get_n_items(), apps.app_infos(self.app_sizes))

            def sized(sizes):
                self.app_sizes = sizes
                if self.location is location and not self.query and sizes:
                    self.found.splice(0, self.found.get_n_items(), apps.app_infos(sizes))
            if not self.app_sizes:
                apps.sizes_async(sized)
            return
        self.found.remove_all()
        self.app_loading = True

        def placed(places, *_details):
            self.app_loading = False
            if self.location is location and not self.query:
                self.found.splice(0, self.found.get_n_items(), apps.place_infos(places, ATTRIBUTES))
            self._update_state()
        apps.places_async(app_id, placed)

    def _watch_apps(self, on):
        monitor = Gio.AppInfoMonitor.get()
        if on and not self.apps_watch:
            self.apps_watch = monitor.connect('changed', lambda *_: self._apps_changed())
        elif not on and self.apps_watch:
            monitor.disconnect(self.apps_watch)
            self.apps_watch = 0

    def _apps_changed(self):
        """an app installed or removed: Apps anew (with new sizes)"""
        self.app_sizes = {}
        if self.is_apps_root() and not self.query:
            self.show_apps()

    # ---------- Starred ----------

    def show_starred(self):
        """Starred's items, looked up beside the window (those gone since are left out)"""
        self.found.remove_all()
        files = self.window.app.starred.files()

        def look():
            infos = []
            for file in files:
                try:
                    info = file.query_info(ATTRIBUTES, Gio.FileQueryInfoFlags.NONE, None)
                except GLib.Error:
                    continue
                info.set_attribute_object('standard::file', file)
                infos.append(info)
            GLib.idle_add(shown, infos)

        def shown(infos):
            if self.is_starred() and not self.query:
                self.found.splice(0, self.found.get_n_items(), infos)
                self._update_state()
            return GLib.SOURCE_REMOVE
        threading.Thread(target=look, daemon=True).start()

    def starred_changed(self):
        if self.is_starred() and not self.query:
            self.show_starred()
        for star in list(self.stars):
            if star.info is not None:
                self._star_look(star)

    # ---------- what is shown ----------

    def _shown(self, info, _data=None):
        # the home folder's hidden items are in .appdata, and all of .appdata is shown there
        if self.is_appdata():
            return True
        if self.is_home() and not self.query and info.get_name().startswith('.') and \
                info.get_name() != APPDATA_NAME:
            return False
        if self.window.show_hidden:
            return True
        return not (info.get_is_hidden() or info.get_is_backup())

    def _folders_first(self, a, b, _data=None):
        return compare(not is_folder(a), not is_folder(b)) if self.window.app.folders_first() else 0

    def refilter(self):
        self.filter.changed(Gtk.FilterChange.DIFFERENT)

    def resort(self):
        self.folders_first.changed(Gtk.SorterChange.DIFFERENT)

    def set_view(self, mode):
        self.views.set_visible_child_name(mode)

    def set_zoom(self, grid, list_):
        """the icons' size (Nautilus' zoom levels) in both views"""
        self.icon_size = GRID_SIZES[grid]
        self.list_icon_size = LIST_SIZES[list_]
        # the smallest list is Nautilus' compact one
        (Gtk.Widget.add_css_class if list_ == 'small' else Gtk.Widget.remove_css_class)(self.scrollers['list'],
                                                                                        'compact')
        for cell in list(self.cells):
            if cell.info is not None:
                self._sized(cell)

    def _sized(self, cell):
        """a cell's icon (and a tile's name) at the zoom's size"""
        if cell.in_grid:
            size = self.icon_size
            cell.image.set_size_request(size, size)
            cell.label.set_size_request(max(size + 40, 88), -1)
        else:
            size = self.list_icon_size
        self._icon(cell.image, cell.info, size)

    def sort_by(self, key, descending=False):
        self.list.sort_by_column(self.columns[key], Gtk.SortType.DESCENDING if descending else Gtk.SortType.ASCENDING)

    def sort_state(self):
        sorter = self.list.get_sorter()
        column = sorter.get_primary_sort_column()
        key = next((k for k, c in self.columns.items() if c is column), 'name')
        return key, sorter.get_primary_sort_order() == Gtk.SortType.DESCENDING

    def _loaded(self):
        if not self.directory.is_loading() and self.directory.get_file() is not None:
            self.directory.set_monitored(True)
        self._update_state()

    def _update_state(self):
        reading = self.filtered.get_model() in (self.directory, self.home_model)
        error = self.directory.get_error() if reading else None
        # (a search going on counts as loading: no "No Results" before it ends)
        loading = (self.directory.is_loading() if reading else False) or bool(self.search_cancel)
        count = self.sorted.get_n_items()
        if error and error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.NOT_MOUNTED) and self.location \
                and (self.mounting is not self.location or self.mount_pending):
            if not (self.mount_pending and self.mounting is self.location):
                self._mount()
            error = None
            loading = True
        loading = loading or self.app_loading
        denied = bool(error) and error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.PERMISSION_DENIED) and \
            bool(self.location and self.location.get_path())
        self.admin_button.set_visible(denied)
        self.empty.set_can_target(denied)
        if error:
            self.empty.set_icon_name('dialog-warning-symbolic')
            self.empty.set_title('Unable to Access Location')
            self.empty.set_description(GLib.markup_escape_text(error.message) +
                                       ('\nOnly the administrator may open it.' if denied else ''))
            self.empty.set_visible(True)
        elif count == 0 and not loading:
            if self.query:
                icon, title, text = 'system-search-symbolic', 'No Results Found', 'Try a different search'
            elif self.is_trash():
                icon, title, text = 'user-trash-symbolic', 'Trash is Empty', ''
            elif self.is_starred():
                icon, title, text = 'starred-symbolic', 'No Starred Files', 'Starred files will appear here'
            elif self.location and self.location.get_uri().startswith('network:'):
                icon, title, text = 'network-computer-symbolic', 'No Network Locations', \
                    'Type a server’s address below to connect to it'
            elif self.location and self.location.get_uri().startswith('recent:'):
                icon, title, text = 'document-open-recent-symbolic', 'No Recent Files', ''
            elif self.is_apps_root():
                icon, title, text = 'view-app-grid-symbolic', 'No Apps', ''
            elif self.is_apps():
                icon, title, text = 'folder-symbolic', 'No Folders of Its Own', 'It keeps its things elsewhere'
            else:
                icon, title, text = 'folder-symbolic', 'Folder is Empty', ''
            self.empty.set_icon_name(icon)
            self.empty.set_title(title)
            self.empty.set_description(text)
            self.empty.set_visible(True)
        else:
            self.empty.set_visible(False)
        self.loading = loading
        self._update_floating()

    def _mount(self):
        """a server's share opened from Network (or a typed address, or a folder opened as the administrator) is
        mounted, then read; meanwhile it shows as loading (a password may be asked for)"""
        location = self.mounting = self.location
        self.mount_pending = True

        def mounted(source, result):
            self.mount_pending = False
            try:
                source.mount_enclosing_volume_finish(result)
            except GLib.Error as error:
                if not error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.ALREADY_MOUNTED):
                    if not error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.FAILED_HANDLED):
                        self.window.toast(error.message)
                    if location is self.location:
                        self.back()
                    return
            if location is self.location:
                self.directory.set_file(None)
                self.directory.set_file(location)
        location.mount_enclosing_volume(Gio.MountMountFlags.NONE, Gtk.MountOperation(parent=self.window), None,
                                        mounted)

    def _update_floating(self):
        """as Nautilus' floating bar: “name” selected (size), N items selected (size), or Loading"""
        infos = self.selected_infos()
        text = ''
        if infos:
            folders = [info for info in infos if is_folder(info)]
            others = [info for info in infos if not is_folder(info)]
            size = GLib.format_size(sum(info.get_size() for info in others)) if others else ''
            if len(infos) == 1:
                count = self.counts.get(file_of(infos[0]).get_uri()) if folders else None
                text = f'“{shown_name(infos[0])}” selected' + (f' ({size})' if others else
                                                               f' (containing {items_text(count)})' if count is not None
                                                               else '')
            elif not others:
                text = f'{len(folders)} folders selected'
            elif not folders:
                text = f'{len(others)} items selected ({size})'
            else:
                text = f'{len(folders)} folder{"s" if len(folders) > 1 else ""} selected, ' \
                       f'{len(others)} other item{"s" if len(others) > 1 else ""} selected ({size})'
        elif self.loading:
            text = 'Searching…' if self.query else 'Loading…'
        self.floating_label.set_label(text)
        self.floating_spinner.set_visible(self.loading and not infos)
        self.floating.set_visible(bool(text))

    def _items_changed(self, model, position, removed, added):
        self._update_state()
        if self.select_when_seen and added:
            self._select_pending()

    def _selection_changed(self):
        self._update_floating()
        self.emit('selection-changed')

    # ---------- selection ----------

    def selected_infos(self):
        bits = self.selection.get_selection()
        return [self.sorted.get_item(bits.get_nth(i)) for i in range(bits.get_size())]

    def selected_files(self):
        return [file_of(info) for info in self.selected_infos()]

    def select_files(self, files):
        self.select_when_seen = {f.get_uri() for f in files}
        self._select_pending()

    def _select_pending(self):
        first = None
        for position in range(self.sorted.get_n_items()):
            uri = file_of(self.sorted.get_item(position)).get_uri()
            if uri in self.select_when_seen:
                if first is None:
                    self.selection.unselect_all()
                    first = position
                self.selection.select_item(position, False)
                self.select_when_seen.discard(uri)
        if first is not None:
            view = self.grid if self.views.get_visible_child_name() == 'grid' else self.list
            if isinstance(view, Gtk.GridView):
                view.scroll_to(first, Gtk.ListScrollFlags.FOCUS, None)
            else:
                view.scroll_to(first, None, Gtk.ListScrollFlags.FOCUS, None)

    # ---------- the items' widgets ----------

    def _icon(self, image, info, size):
        file = file_of(info)
        launcher = launcher_of(info)
        image.set_pixel_size(size)
        if info.get_attribute_string('hoeen::app'):
            image.set_from_gicon(info.get_icon())
            image.remove_css_class('file-thumbnail')
            return
        if launcher:
            image.set_from_gicon(launcher.get_icon() or Gio.ThemedIcon.new('application-x-executable'))
            image.remove_css_class('file-thumbnail')
            return
        texture = self.window.thumbnails.get(file, info, lambda t, u=file.get_uri(): self._thumbnail_ready(u, t)) \
            if size > 32 else None
        if texture:
            image.set_from_paintable(texture)
            image.add_css_class('file-thumbnail')
        else:
            image.set_from_gicon(info.get_icon() or Gio.ThemedIcon.new('text-x-generic'))
            image.remove_css_class('file-thumbnail')

    def _thumbnail_ready(self, uri, texture):
        if texture is None:
            return
        for image in self.bound.get(uri, ()):
            image.set_from_paintable(texture)
            image.add_css_class('file-thumbnail')

    def _remember(self, widget, image, info):
        uri = file_of(info).get_uri()
        widget.uri = uri
        self.bound.setdefault(uri, set()).add(image)

    def _unbind(self, _factory, list_item):
        widget = list_item.get_child()
        uri = getattr(widget, 'uri', None)
        if uri and uri in self.bound and getattr(widget, 'image', None):
            self.bound[uri].discard(widget.image)
            if not self.bound[uri]:
                del self.bound[uri]
        if uri and uri in self.count_labels:
            self.count_labels[uri].discard(widget)
        self.cells.discard(widget)
        self.stars.discard(widget)
        widget.uri = None
        widget.info = None

    def _item_events(self, widget, list_item):
        """a right click shows the menu for the selection (and selects the item first if it wasn't); items are
        dragged; folders take drops"""
        right = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)

        def pressed(gesture, _n, x, y):
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            position = list_item.get_position()
            if not self.selection.is_selected(position):
                self.selection.select_item(position, True)
            self.window.show_menu(widget, x, y, on_items=True)
        right.connect('pressed', pressed)
        widget.add_controller(right)

        drag = Gtk.DragSource(actions=Gdk.DragAction.COPY | Gdk.DragAction.MOVE | Gdk.DragAction.LINK)

        def prepare(source, _x, _y):
            position = list_item.get_position()
            if not self.selection.is_selected(position):
                self.selection.select_item(position, True)
            files = self.selected_files()
            if not files or self.is_apps_root():
                return None
            source.set_icon(Gtk.WidgetPaintable.new(widget.image), 16, 16)
            return Gdk.ContentProvider.new_for_value(Gdk.FileList.new_from_list(files))
        drag.connect('prepare', prepare)
        widget.add_controller(drag)

        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY | Gdk.DragAction.MOVE)
        drop.connect('accept', lambda _t, _d: bool(widget.info and is_folder(widget.info)))
        drop.connect('enter', lambda t, _x, _y: self.window.drop_action(t.get_current_drop()))
        drop.connect('motion', lambda t, _x, _y: self.window.drop_action(t.get_current_drop()))
        drop.connect('drop', lambda t, value, _x, _y: self.window.dropped(
            value.get_files(), file_of(widget.info), t.get_current_drop()) if widget.info else False)
        widget.add_controller(drop)

    def _grid_setup(self, _factory, list_item):
        """a cell as Nautilus' grid cell: the icon, below it the name in up to three lines"""
        tile = ViewCell(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.START)
        tile.image = Gtk.Image(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, css_classes=['nautilus-image'])
        tile.label = Gtk.Label(wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, lines=3,
                               ellipsize=Pango.EllipsizeMode.MIDDLE, justify=Gtk.Justification.CENTER,
                               halign=Gtk.Align.CENTER, valign=Gtk.Align.START)
        tile.label.set_attributes(Pango.AttrList.from_string('0 -1 insert-hyphens false'))
        labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=['icon-ui-labels-box'])
        labels.append(tile.label)
        tile.append(tile.image)
        tile.append(labels)
        tile.info = None
        tile.in_grid = True
        list_item.set_child(tile)
        self._item_events(tile, list_item)

    def _grid_bind(self, _factory, list_item):
        tile = list_item.get_child()
        info = list_item.get_item()
        tile.info = info
        tile.label.set_label(shown_name(info))
        tile.set_tooltip_text(info.get_attribute_string('hoeen::about') or
                              (shown_name(info) if not self.query else file_of(info).get_parse_name()))
        tile.set_opacity(0.55 if info.get_is_hidden() else 1.0)
        self._sized(tile)
        self._remember(tile, tile.image, info)
        self.cells.add(tile)

    def _list_setup(self, _factory, list_item, key):
        cell = ViewCell(spacing=12)
        cell.image = None
        if key == 'name':
            cell.image = Gtk.Image(css_classes=['nautilus-image'])
            cell.label = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.MIDDLE, hexpand=True)
            cell.append(cell.image)
            cell.append(cell.label)
            cell.in_grid = False
            self._item_events(cell, list_item)
        elif key == 'star':
            # (an image of its own, not an icon button: the theme pads those, the rows would grow)
            cell.button = Gtk.Button(child=Gtk.Image(icon_name='non-starred-symbolic'), css_classes=['flat', 'star'],
                                     valign=Gtk.Align.CENTER, halign=Gtk.Align.CENTER, hexpand=True)
            cell.button.connect('clicked', lambda _b: cell.info and self.window.app.starred.set(
                [file_of(cell.info)], not self.window.app.starred.has(file_of(cell.info))))
            cell.append(cell.button)
        else:
            cell.label = Gtk.Label(xalign=1 if key == 'size' else 0, ellipsize=Pango.EllipsizeMode.END, hexpand=True,
                                   css_classes=['dim-label', 'numeric'] if key != 'kind' else ['dim-label'])
            cell.append(cell.label)
        cell.info = None
        list_item.set_child(cell)

    def _list_bind(self, _factory, list_item, key):
        cell = list_item.get_child()
        info = list_item.get_item()
        cell.info = info
        if key == 'name':
            cell.label.set_label(shown_name(info))
            cell.set_opacity(0.55 if info.get_is_hidden() else 1.0)
            self._sized(cell)
            self._remember(cell, cell.image, info)
            self.cells.add(cell)
        elif key == 'size':
            if is_folder(info):
                self._folder_count(cell, file_of(info))
            elif info.get_attribute_string('hoeen::app') and not info.get_attribute_boolean('hoeen::sized'):
                cell.set_label('—')
            else:
                cell.set_label(GLib.format_size(info.get_size()))
        elif key == 'date':
            cell.set_label(when(info))
        elif key == 'star':
            self._star_look(cell)
            self.stars.add(cell)
        else:
            cell.set_label(kind(info))

    def _star_look(self, cell):
        starred = self.window.app.starred.has(file_of(cell.info))
        star = cell.button
        star.get_child().set_from_icon_name('starred-symbolic' if starred else 'non-starred-symbolic')
        star.set_tooltip_text('Unstar' if starred else 'Star')
        star.set_visible(not self.is_trash())
        if starred:
            star.add_css_class('starred')
        else:
            star.remove_css_class('starred')

    def _folder_count(self, label, folder):
        """a folder's number of items in the list's Size (local folders, as Nautilus), counted beside the window"""
        uri = folder.get_uri()
        path = folder.get_path()
        label.uri = uri
        if not path:
            label.set_label('—')
            return
        count = self.counts.get(uri, False)
        if count is not False:
            label.set_label(items_text(count) if count is not None else '')
            if count is None:
                self.count_labels.setdefault(uri, set()).add(label)
            return
        self.counts[uri] = None
        label.set_label('')
        self.count_labels.setdefault(uri, set()).add(label)
        hidden = self.window.show_hidden

        def count_items():
            try:
                with os.scandir(path) as entries:
                    number = sum(1 for entry in entries if hidden or not entry.name.startswith('.'))
            except OSError:
                number = None
            GLib.idle_add(counted, number)

        def counted(number):
            if number is None:
                self.counts.pop(uri, None)
            else:
                self.counts[uri] = number
            for waiting in self.count_labels.pop(uri, ()):
                if getattr(waiting, 'uri', None) == uri:
                    waiting.set_label(items_text(number) if number is not None else '—')
            self._update_floating()
            return GLib.SOURCE_REMOVE
        _counter.submit(count_items)

    def _background_events(self, scroller):
        """a click into the empty space clears the selection; a right click there shows the folder's menu; files
        dropped there come into this folder"""
        click = Gtk.GestureClick(button=0)

        def pressed(gesture, _n, x, y):
            if gesture.get_current_button() == Gdk.BUTTON_SECONDARY:
                self.selection.unselect_all()
                self.window.show_menu(scroller, x, y, on_items=False)
            elif gesture.get_current_button() == Gdk.BUTTON_PRIMARY:
                self.selection.unselect_all()
        click.connect('pressed', pressed)
        scroller.add_controller(click)
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY | Gdk.DragAction.MOVE)
        drop.connect('accept', lambda _t, _d: bool(self.location) and not self.query and not self.is_trash()
                     and not self.is_virtual())
        drop.connect('enter', lambda t, _x, _y: self.window.drop_action(t.get_current_drop()))
        drop.connect('motion', lambda t, _x, _y: self.window.drop_action(t.get_current_drop()))
        drop.connect('drop', lambda t, value, _x, _y: self.window.dropped(value.get_files(), self.location,
                                                                          t.get_current_drop()))
        scroller.add_controller(drop)

    # ---------- search ----------

    def search(self, query, everywhere=False):
        """searches below the folder, or (Search Everywhere) below the home folder"""
        query = query.strip()
        if not query:
            self.stop_search()
            return
        self.stop_search(update=False)
        self.query = query
        self.search_root = Gio.File.new_for_path(GLib.get_home_dir()) if everywhere else None
        self.found.remove_all()
        self.filtered.set_model(self.found)
        cancel = threading.Event()
        self.search_cancel = cancel
        root = self.search_root or self.location
        if self.is_starred() and not everywhere:
            root = None
        threading.Thread(target=self._search, args=(root, query.casefold(), cancel), daemon=True).start()
        self._update_state()
        self.emit('location-changed')

    def stop_search(self, update=True):
        if self.search_cancel:
            self.search_cancel.set()
            self.search_cancel = None
        if self.query:
            self.query = ''
            self.search_root = None
            self._show_items()
            if update:
                self._update_state()
                self.emit('location-changed')

    def _search(self, root, needle, cancel):
        """walks below root (breadth first, not into hidden folders unless they are shown) and hands over matches in
        batches; in Starred, among the starred items"""
        if root is None:
            batch = []
            for file in self.window.app.starred.files():
                if needle in (file.get_basename() or '').casefold():
                    try:
                        info = file.query_info(ATTRIBUTES, Gio.FileQueryInfoFlags.NONE, None)
                    except GLib.Error:
                        continue
                    info.set_attribute_object('standard::file', file)
                    batch.append(info)
            GLib.idle_add(self._found, batch, cancel, True)
            return
        batch, count, level = [], 0, [root]
        hidden = self.window.show_hidden
        for _depth in range(SEARCH_DEPTH):
            following = []
            for folder in level:
                if cancel.is_set():
                    return
                try:
                    children = folder.enumerate_children(ATTRIBUTES, Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, None)
                except GLib.Error:
                    continue
                for info in children:
                    if cancel.is_set():
                        return
                    if not hidden and info.get_is_hidden():
                        continue
                    child = folder.get_child(info.get_name())
                    if info.get_file_type() == Gio.FileType.DIRECTORY:
                        following.append(child)
                    if needle in info.get_display_name().casefold():
                        info.set_attribute_object('standard::file', child)
                        batch.append(info)
                        count += 1
                        if len(batch) >= 40:
                            GLib.idle_add(self._found, batch, cancel, False)
                            batch = []
                        if count >= SEARCH_LIMIT:
                            GLib.idle_add(self._found, batch, cancel, True)
                            return
            level = following
            if not level:
                break
        GLib.idle_add(self._found, batch, cancel, True)

    def _found(self, batch, cancel, last):
        if not cancel.is_set():
            if batch:
                self.found.splice(self.found.get_n_items(), 0, batch)
            if last and self.search_cancel is cancel:
                self.search_cancel = None
                self._update_state()
        return GLib.SOURCE_REMOVE

    # ---------- for the window ----------

    def focus_view(self):
        view = self.grid if self.views.get_visible_child_name() == 'grid' else self.list
        view.grab_focus()

    def free_space(self):
        try:
            info = self.location.query_filesystem_info('filesystem::free', None)
            return info.get_attribute_uint64('filesystem::free')
        except GLib.Error:
            return None


def display_path(file):
    path = file.get_path()
    if not path:
        return file.get_uri()
    home = GLib.get_home_dir()
    return '~' + path[len(home):] if path == home or path.startswith(home + os.sep) else path
