"""Files Hoeen: a file manager laid out as GNOME's Files (Nautilus) is, in the MacTahoe look.

The sidebar: Search Everywhere, the title and the main menu atop it; Home, Recent, Starred, Network and Trash, the
bookmarks (GTK's, shared with the file choosers), the drives and network places (with eject buttons), the operations'
progress at its foot. Atop the folder: back and forward, the path bar (pathbar.py: the folder's menu at its end, a
field to type a location, Ctrl+L), Search Current Folder, and the view button (icons or list; its menu: icon size,
sorting, hidden files). A folder shows as icons (with thumbnails) or as a list, with Nautilus' floating bar; tabs;
copy, cut and paste (also with other file managers), Move to… and Copy to…, drag and drop (a move on the same disk,
else a copy), the trash with Undo and Restore, stars, Properties, Quick Look (Space: Preview or Player), Open With,
Open in Terminal, servers from Network's address field. Archives extract with a double click (zip, 7z, rar, tar…:
beside the archive), Compress makes a .zip. Before a password vault (KeePass) goes, Passwords asks (guard_vaults).
The view, icon sizes, hidden files and sorting are Nautilus' settings, so both show folders the same way.

Files also answers org.freedesktop.FileManager1, so "Show in Folder" in other apps opens it."""

import os
import shutil
import subprocess
import sys
import threading
from urllib.parse import unquote

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk  # noqa: E402

from .folder import (APPDATA_URI, FolderView, GRID_SIZES, LIST_SIZES, WINDOWS_DRIVE, file_of, is_folder,  # noqa: E402
                     launcher_of, place_icon, protected, display_path, vault_folder)
from . import apps  # noqa: E402
from .ops import Operation, free_name, is_archive, trashed_items  # noqa: E402
from .pathbar import PathBar  # noqa: E402
from .starred import STARRED_URI, Starred  # noqa: E402
from .thumbs import Thumbnails, kind_of  # noqa: E402

APP_ID = 'io.github.rettungsreifen.Files'
HERE = os.path.dirname(os.path.abspath(__file__))
BOOKMARKS = os.path.join(GLib.get_user_config_dir(), 'gtk-3.0', 'bookmarks')
GNOME_COPIED = 'x-special/gnome-copied-files'
# the view menu's sorting, as Nautilus' (key, descending)
SORTS = [('_A-Z', 'name', False), ('_Z-A', 'name', True), ('Last _Modified', 'date', True),
         ('_First Modified', 'date', False), ('_Size', 'size', True), ('_Type', 'kind', False)]
# Nautilus' names for them in its settings
SORT_SETTINGS = {'name': 'name', 'size': 'size', 'type': 'kind', 'mtime': 'date'}


def settings(schema_id):
    """a schema's settings when it is installed (Nautilus' and GTK's: shared with them), else None"""
    source = Gio.SettingsSchemaSource.get_default()
    return Gio.Settings.new(schema_id) if source and source.lookup(schema_id, True) else None
FILE_MANAGER_XML = '''<node>
  <interface name="org.freedesktop.FileManager1">
    <method name="ShowFolders">
      <arg type="as" name="URIs" direction="in"/><arg type="s" name="StartupId" direction="in"/>
    </method>
    <method name="ShowItems">
      <arg type="as" name="URIs" direction="in"/><arg type="s" name="StartupId" direction="in"/>
    </method>
    <method name="ShowItemProperties">
      <arg type="as" name="URIs" direction="in"/><arg type="s" name="StartupId" direction="in"/>
    </method>
  </interface>
</node>'''


def read_bookmarks():
    found = []
    try:
        with open(BOOKMARKS, encoding='utf-8') as lines:
            for line in lines:
                uri, _space, label = line.strip().partition(' ')
                if uri:
                    found.append((uri, label))
    except OSError:
        pass
    return found


def write_bookmarks(bookmarks):
    os.makedirs(os.path.dirname(BOOKMARKS), exist_ok=True)
    with open(BOOKMARKS, 'w', encoding='utf-8') as out:
        for uri, label in bookmarks:
            out.write(f'{uri} {label}\n' if label else f'{uri}\n')


# the box a drag over the files draws to select them: as on the desktop (Widgets Hoeen's .hoeen-desktop-band), see-through
# with a light edge, in the text's colour so it shows in the light style too; the corners as round as the desktop's
RUBBERBAND_CSS = """
rubberband {
  border-radius: 6px;
  border: 1px solid color-mix(in srgb, currentColor 60%, transparent);
  background-color: color-mix(in srgb, currentColor 16%, transparent);
}
"""


class Place:
    """a sidebar row's target: a folder, or a volume to mount first"""

    def __init__(self, section, name, icon, file=None, volume=None, mount=None, bookmark=False, internal=False):
        self.section = section
        self.internal = internal  # a drive inside the computer: mounted at login, nothing to eject
        self.name = name
        self.icon = icon
        self.file = file
        self.volume = volume
        self.mount = mount
        self.bookmark = bookmark


class PlacesSidebar(Adw.Bin):
    """the sidebar's places, under the name of Nautilus' (the theme's rules for its rows)"""
    __gtype_name__ = 'HoeenPlacesSidebar'


PlacesSidebar.set_css_name('placessidebar')


class FilesWindow(Adw.ApplicationWindow):
    def __init__(self, app, location=None):
        super().__init__(application=app, title='Files', default_width=890, default_height=550, width_request=360,
                         height_request=294)
        self.app = app
        self.thumbnails = app.thumbnails
        self.show_hidden = app.preferences.get_boolean('show-hidden-files') if app.preferences else False
        self.view_mode = 'list' if app.preferences and \
            app.preferences.get_string('default-folder-viewer') == 'list-view' else 'grid'
        zoom = app.icon_view.get_string('default-zoom-level') if app.icon_view else 'small'
        self.grid_zoom = zoom if zoom in GRID_SIZES else 'small'
        zoom = app.list_view.get_string('default-zoom-level') if app.list_view else 'small'
        self.list_zoom = zoom if zoom in LIST_SIZES else 'small'
        self.operations = []
        self.selecting_place = False
        self.everywhere = False
        self._syncing_search = False
        self._place_target = None

        # the sidebar, as Nautilus': Search Everywhere, the title and the main menu atop the places, the operations
        # at its foot
        self.places = Gtk.ListBox(css_classes=['navigation-sidebar', 'files-sidebar'])
        self.places.set_header_func(self._place_header)
        self.places.connect('row-activated', self._place_activated)
        self.everywhere_button = Gtk.ToggleButton(icon_name='edit-find-symbolic', tooltip_text='Search Everywhere')
        self.everywhere_button.connect('toggled', lambda b: self._search_button_toggled(b, everywhere=True))
        main_menu = Gio.Menu()
        windows = Gio.Menu()
        windows.append('New _Window', 'win.new-window')
        windows.append('New _Tab', 'win.new-tab')
        windows.append('Show All Ta_bs', 'win.tab-overview')
        main_menu.append_section(None, windows)
        about = Gio.Menu()
        about.append('_About Files', 'app.about')
        main_menu.append_section(None, about)
        sidebar_header = Adw.HeaderBar(title_widget=Adw.WindowTitle(title='Files'))
        sidebar_header.pack_start(self.everywhere_button)
        sidebar_header.pack_end(Gtk.MenuButton(icon_name='open-menu-symbolic', menu_model=main_menu,
                                               tooltip_text='Main Menu'))

        # the operations
        self.op_progress = Gtk.ProgressBar(hexpand=True, valign=Gtk.Align.CENTER)
        self.op_label = Gtk.Label(xalign=0, css_classes=['caption'], ellipsize=3)
        self.op_detail = Gtk.Label(xalign=0, css_classes=['caption', 'dim-label', 'numeric'], ellipsize=3)
        cancel = Gtk.Button(icon_name='process-stop-symbolic', css_classes=['flat', 'circular'],
                            tooltip_text='Stop', valign=Gtk.Align.CENTER)
        cancel.connect('clicked', lambda *_: [op.cancel() for op in self.operations])
        op_box = Gtk.Box(spacing=10, css_classes=['files-operations'])
        texts = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True)
        texts.append(self.op_label)
        texts.append(self.op_progress)
        texts.append(self.op_detail)
        op_box.append(texts)
        op_box.append(cancel)
        self.op_bar = Gtk.Revealer(child=op_box, transition_type=Gtk.RevealerTransitionType.SLIDE_UP)

        sidebar_view = Adw.ToolbarView(content=PlacesSidebar(child=Gtk.ScrolledWindow(
            child=self.places, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)))
        sidebar_view.add_top_bar(sidebar_header)
        sidebar_view.add_bottom_bar(self.op_bar)

        # atop the folder, as Nautilus' toolbar: back and forward, the path bar (the search field in its place while
        # searching), Search Current Folder, the view button
        self.sidebar_button = Gtk.ToggleButton(icon_name='sidebar-show-symbolic', tooltip_text='Show Sidebar',
                                               visible=False)
        self.back_button = Gtk.Button(icon_name='go-previous-symbolic', tooltip_text='Back', action_name='win.back',
                                      valign=Gtk.Align.CENTER)
        self.forward_button = Gtk.Button(icon_name='go-next-symbolic', tooltip_text='Forward',
                                         action_name='win.forward', valign=Gtk.Align.CENTER)
        history = Gtk.Box(spacing=6)
        history.append(self.back_button)
        history.append(self.forward_button)
        # (in a stack in a bin as Nautilus' history controls: the theme draws them as one pill there)
        history_stack = Gtk.Stack(hhomogeneous=True)
        history_stack.add_child(Adw.Bin(child=history))
        self.search_entry = Gtk.SearchEntry(placeholder_text='Search current folder', hexpand=True)
        self.search_entry.connect('search-changed', lambda *_: self._search_changed())
        self.search_entry.connect('stop-search', lambda *_: self.stop_searching())
        self.pathbar = PathBar(self, self.search_entry)
        self.search_button = Gtk.ToggleButton(
            child=Gtk.Image(gicon=Gio.ThemedIcon.new_from_names(['nautilus-folder-search-symbolic',
                                                                  'folder-saved-search-symbolic',
                                                                  'system-search-symbolic'])),
            tooltip_text='Search Current Folder', valign=Gtk.Align.CENTER)
        self.search_button.connect('toggled', lambda b: self._search_button_toggled(b, everywhere=False))
        title = Gtk.Box(spacing=6, hexpand=True)
        title.append(self.pathbar)
        title.append(self.search_button)
        header = Adw.HeaderBar(title_widget=title)
        header.pack_start(self.sidebar_button)
        header.pack_start(history_stack)
        header.pack_end(self._view_button())

        # the tabs
        self.tabs = Adw.TabView()
        self.tabs.connect('notify::selected-page', lambda *_: self._tab_changed())
        self.tabs.connect('close-page', self._tab_closing)
        tab_bar = Adw.TabBar(view=self.tabs, autohide=True)

        # Network's address field, at the bottom as in Nautilus
        self.address_entry = Gtk.Entry(hexpand=True, placeholder_text='Enter server address…',
                                       input_purpose=Gtk.InputPurpose.URL,
                                       tooltip_text='For example smb://server/share, sftp://user@host or dav://host')
        self.address_entry.connect('activate', lambda *_: self._connect_address())
        connect_button = Gtk.Button(label='_Connect', use_underline=True, css_classes=['suggested-action'])
        connect_button.connect('clicked', lambda *_: self._connect_address())
        address_box = Gtk.Box(spacing=6, css_classes=['toolbar'])
        address_box.append(self.address_entry)
        address_box.append(connect_button)
        self.address_bar = Gtk.Revealer(child=address_box, transition_type=Gtk.RevealerTransitionType.SLIDE_UP)

        content_view = Adw.ToolbarView(content=self.tabs)
        content_view.add_top_bar(header)
        content_view.add_top_bar(tab_bar)
        content_view.add_bottom_bar(self.address_bar)
        self.split = Adw.OverlaySplitView(sidebar=sidebar_view, content=content_view, sidebar_width_fraction=0.2,
                                          enable_show_gesture=False, enable_hide_gesture=False)
        self.split.bind_property('show-sidebar', self.sidebar_button, 'active',
                                 GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE)
        self.tab_overview = Adw.TabOverview(view=self.tabs, child=self.split, enable_new_tab=True)
        self.tab_overview.connect('create-tab', lambda *_: self.tabs.get_page(self.new_tab(
            self.folder.location if self.folder else Gio.File.new_for_path(GLib.get_home_dir()))))
        self.toasts = Adw.ToastOverlay(child=self.tab_overview)
        self.set_content(self.toasts)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 682sp'))
        for widget, prop, value in ((self.split, 'collapsed', True), (self.split, 'enable-show-gesture', True),
                                    (self.split, 'enable-hide-gesture', True), (self.sidebar_button, 'visible', True),
                                    (tab_bar, 'visible', False)):
            narrow.add_setter(widget, prop, value)
        self.add_breakpoint(narrow)
        # Nautilus' names: the MacTahoe theme styles this window as it styles Nautilus'
        self.add_css_class('nautilus-window')
        self.add_css_class('view')

        self._actions()
        self.monitor = Gio.VolumeMonitor.get()
        for signal in ('mount-added', 'mount-removed', 'mount-changed', 'volume-added', 'volume-removed',
                       'volume-changed'):
            self.monitor.connect(signal, lambda *_: self.fill_places())
        self.bookmarks_monitor = Gio.File.new_for_path(BOOKMARKS).monitor_file(Gio.FileMonitorFlags.NONE, None)
        self.bookmarks_monitor.connect('changed', lambda *_: self.fill_places())
        self.fill_places()
        self.new_tab(location or Gio.File.new_for_path(GLib.get_home_dir()))
        self._update_view_button()
        # the sidebar would take the first focus and with it select its first row
        self.connect('map', lambda *_: GLib.idle_add(self._first_focus))

    def _view_button(self):
        """Nautilus' view button: a click switches between icons and list, its menu has the icon size, the sorting
        and hidden files"""
        menu = Gio.Menu()
        sizes = Gio.Menu()
        for custom in ('zoom-out', 'zoom-in'):
            item = Gio.MenuItem.new(None, None)
            item.set_attribute_value('custom', GLib.Variant('s', custom))
            sizes.append_item(item)
        section = Gio.MenuItem.new_section('Icon Size', sizes)
        section.set_attribute_value('display-hint', GLib.Variant('s', 'inline-buttons'))
        menu.append_item(section)
        sorting = Gio.Menu()
        for label, key, descending in SORTS:
            item = Gio.MenuItem.new(label, None)
            item.set_action_and_target_value('win.sort', GLib.Variant('(sb)', (key, descending)))
            sorting.append_item(item)
        menu.append_section('Sort', sorting)
        hidden = Gio.Menu()
        hidden.append('Show _Hidden Files', 'win.hidden')
        menu.append_section(None, hidden)
        popover = Gtk.PopoverMenu(menu_model=menu)
        for custom, icon, action, tip in (('zoom-out', 'zoom-out-symbolic', 'win.zoom-out', 'Zoom Out'),
                                          ('zoom-in', 'zoom-in-symbolic', 'win.zoom-in', 'Zoom In')):
            popover.add_child(Gtk.Button(icon_name=icon, action_name=action, tooltip_text=tip, css_classes=['flat']),
                              custom)
        self.view_button = Adw.SplitButton(action_name='win.view-toggle', popover=popover, valign=Gtk.Align.CENTER,
                                           dropdown_tooltip='View Options')
        return self.view_button

    def _update_view_button(self):
        """it shows the view a click switches to, as Nautilus'"""
        grid = self.view_mode == 'grid'
        self.view_button.set_icon_name('view-list-symbolic' if grid else 'view-grid-symbolic')
        self.view_button.set_tooltip_text('List View' if grid else 'Grid View')

    def _first_focus(self):
        if self.folder:
            self.folder.focus_view()
        self._highlight_place()
        return GLib.SOURCE_REMOVE

    # ---------- tabs ----------

    @property
    def folder(self):
        page = self.tabs.get_selected_page()
        return page.get_child() if page else None

    def new_tab(self, location, select=True):
        folder = FolderView(self, location)
        # Nautilus' sorting for folders
        prefs = self.app.preferences
        if prefs:
            folder.sort_by(SORT_SETTINGS.get(prefs.get_string('default-sort-order'), 'name'),
                           prefs.get_boolean('default-sort-in-reverse-order'))
        page = self.tabs.append(folder)
        page.set_title(folder.title)
        page.set_icon(Gio.ThemedIcon.new(place_icon(location)))
        folder.connect('location-changed', self._location_changed, page)
        folder.connect('selection-changed', lambda *_: self._update_actions())
        if select:
            self.tabs.set_selected_page(page)
        return folder

    def folders(self):
        return [self.tabs.get_nth_page(index).get_child() for index in range(self.tabs.get_n_pages())]

    def _tab_closing(self, view, page):
        view.close_page_finish(page, view.get_n_pages() > 1)
        if view.get_n_pages() == 1 and page is view.get_nth_page(0):
            self.close()
        return True

    def _tab_changed(self):
        if self.folder:
            self._location_changed(self.folder, self.tabs.get_selected_page())
            self.folder.set_view(self.view_mode)
            self.folder.set_zoom(self.grid_zoom, self.list_zoom)
            self.folder.refilter()
            # its search, if it has one
            self._show_search(bool(self.folder.query), everywhere=bool(self.folder.search_root),
                              text=self.folder.query)

    def _location_changed(self, folder, page):
        page.set_title(folder.title)
        page.set_icon(Gio.ThemedIcon.new(place_icon(folder.location)))
        if folder is not self.folder:
            return
        self.pathbar.set_location(folder.location)
        self.set_title(folder.title)
        self._highlight_place()
        self._update_actions()
        self.lookup_action('sort').set_state(GLib.Variant('(sb)', folder.sort_state()))
        network = folder.location.get_uri().startswith('network:') and not folder.query
        self.address_bar.set_reveal_child(network)

    # ---------- the sidebar ----------

    def fill_places(self):
        """as Nautilus' sidebar: Home, Recent, Starred, Network and Trash; the bookmarks; the drives and network
        places"""
        places = [Place('places', 'Home', 'user-home-symbolic', Gio.File.new_for_path(GLib.get_home_dir())),
                  # the apps, as the Finder's Applications (apps.py)
                  Place('places', 'Apps', 'view-app-grid-symbolic', Gio.File.new_for_uri(apps.APPS_URI)),
                  Place('places', 'Recent', 'document-open-recent-symbolic', Gio.File.new_for_uri('recent:///')),
                  Place('places', 'Starred', 'starred-symbolic', Gio.File.new_for_uri(STARRED_URI)),
                  Place('places', 'Network', 'network-computer-symbolic', Gio.File.new_for_uri('network:///')),
                  Place('places', 'Trash', 'user-trash-symbolic', Gio.File.new_for_uri('trash:///'))]
        for uri, label in read_bookmarks():
            file = Gio.File.new_for_uri(uri)
            name = label or unquote(file.get_basename() or uri)
            places.append(Place('bookmarks', name, 'folder-symbolic' if file.is_native() else 'folder-remote-symbolic',
                                file, bookmark=True))
        # the Windows apps' drive, as Windows calls it, once Windows Apps made it
        if os.path.isdir(WINDOWS_DRIVE):
            places.append(Place('drives', 'Windows (C:)', 'drive-harddisk-symbolic',
                                Gio.File.new_for_path(WINDOWS_DRIVE)))
        shown_mounts = set()
        for volume in self.monitor.get_volumes():
            mount = volume.get_mount()
            drive = volume.get_drive()
            external = drive is None or drive.is_removable() or drive.is_media_removable()
            if not external and mount is None:
                continue  # internal partitions that are not mounted (another system's, EFI...) stay out
            if mount and mount.is_shadowed():
                continue
            icon = volume.get_symbolic_icon()
            places.append(Place('drives', volume.get_name(), icon, mount.get_root() if mount else None,
                                volume=volume, mount=mount, internal=not external))
            if mount:
                shown_mounts.add(mount.get_root().get_uri())
        for mount in self.monitor.get_mounts():
            root = mount.get_root()
            if mount.is_shadowed() or root.get_uri() in shown_mounts or mount.get_volume() is not None:
                continue
            places.append(Place('drives', mount.get_name(), mount.get_symbolic_icon(), root, mount=mount))

        self.selecting_place = True
        self.places.remove_all()
        for place in places:
            self.places.append(self._place_row(place))
        self.selecting_place = False
        self._highlight_place()

    def _place_row(self, place):
        box = Gtk.Box()
        icon = Gtk.Image(gicon=place.icon) if isinstance(place.icon, Gio.Icon) else Gtk.Image(icon_name=place.icon)
        icon.set_margin_end(8)
        box.append(icon)
        box.append(Gtk.Label(label=place.name, xalign=0, hexpand=True, ellipsize=3, margin_end=2))
        if place.mount and not place.internal and (place.mount.can_eject() or place.mount.can_unmount()):
            eject = Gtk.Button(icon_name='media-eject-symbolic', css_classes=['sidebar-button', 'files-eject'],
                               tooltip_text='Eject', valign=Gtk.Align.CENTER, margin_start=4)
            eject.connect('clicked', lambda *_: self.eject(place.mount))
            box.append(eject)
        row = Gtk.ListBoxRow(child=box, focus_on_click=False)
        row.place = place
        if place.file and not place.file.get_uri().startswith(('recent:', 'starred:', 'network:', 'apps:')):
            drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY | Gdk.DragAction.MOVE)
            drop.connect('enter', lambda t, _x, _y: self.drop_action(t.get_current_drop()))
            drop.connect('motion', lambda t, _x, _y: self.drop_action(t.get_current_drop()))
            drop.connect('drop', lambda t, value, _x, _y: self.dropped(value.get_files(), place.file,
                                                                       t.get_current_drop()))
            row.add_controller(drop)
        right = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        right.connect('pressed', lambda _g, _n, x, y: self._place_menu(row, x, y))
        row.add_controller(right)
        return row

    def _place_header(self, row, before):
        # a gap between Nautilus' groups, no titles
        if before is not None and before.place.section != row.place.section:
            row.set_header(Gtk.Box(css_classes=['files-section-gap']))
        else:
            row.set_header(None)

    def _place_activated(self, _list, row):
        if self.selecting_place:
            return
        place = row.place
        if place.file:
            self.go(place.file)
        elif place.volume:
            operation = Gtk.MountOperation(parent=self)

            def mounted(volume, result):
                try:
                    volume.mount_finish(result)
                except GLib.Error as error:
                    self.toast(error.message)
                    return
                mount = volume.get_mount()
                if mount:
                    self.go(mount.get_root())
            place.volume.mount(Gio.MountMountFlags.NONE, operation, None, mounted)
        if self.split.get_collapsed():
            self.split.set_show_sidebar(False)

    def _highlight_place(self):
        if not self.folder or not self.folder.location:
            return
        location = self.folder.location
        index = 0
        self.selecting_place = True
        self.places.unselect_all()
        while row := self.places.get_row_at_index(index):
            if row.place.file and row.place.file.equal(location) and not self.folder.query:
                self.places.select_row(row)
                break
            index += 1
        self.selecting_place = False

    def _place_menu(self, row, x, y):
        """as Nautilus' sidebar menu: open in a new tab or window, remove a bookmark, empty the Trash, eject, the
        properties"""
        menu = Gio.Menu()
        place = row.place
        target = GLib.Variant('s', place.file.get_uri() if place.file else '')

        def add(section, label, action, with_target=True):
            item = Gio.MenuItem.new(label, None)
            if with_target:
                item.set_action_and_target_value(action, target)
            else:
                item.set_detailed_action(action)
            section.append_item(item)
        if place.file:
            opening = Gio.Menu()
            add(opening, 'Open in New _Tab', 'win.open-uri-tab')
            add(opening, 'Open in New _Window', 'win.open-uri-window')
            menu.append_section(None, opening)
        if place.bookmark:
            bookmark = Gio.Menu()
            add(bookmark, '_Remove from Bookmarks', 'win.remove-bookmark')
            menu.append_section(None, bookmark)
        if place.file and place.file.get_uri() == 'trash:///':
            trash = Gio.Menu()
            add(trash, 'Empty _Trash…', 'win.empty-trash', with_target=False)
            menu.append_section(None, trash)
        if place.mount and not place.internal:
            self._place_target = place.mount
            drive = Gio.Menu()
            add(drive, '_Eject' if place.mount.can_eject() else '_Unmount', 'win.eject-place', with_target=False)
            menu.append_section(None, drive)
        if place.file and place.file.get_uri().startswith(('file:', 'trash:')):
            properties = Gio.Menu()
            add(properties, 'P_roperties', 'win.properties-uri')
            menu.append_section(None, properties)
        if menu.get_n_items():
            self.popup_menu(menu, row, x, y)

    def eject(self, mount):
        operation = Gtk.MountOperation(parent=self)

        def done(source, result):
            try:
                (source.eject_with_operation_finish if source.can_eject() else
                 source.unmount_with_operation_finish)(result)
                self.toast(f'“{source.get_name()}” can be removed now')
            except GLib.Error as error:
                if not error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.FAILED_HANDLED):
                    self.toast(error.message)
        root = mount.get_root()
        for page_index in range(self.tabs.get_n_pages()):
            folder = self.tabs.get_nth_page(page_index).get_child()
            if folder.location and (folder.location.has_prefix(root) or folder.location.equal(root)):
                folder.go(Gio.File.new_for_path(GLib.get_home_dir()))
        if mount.can_eject():
            mount.eject_with_operation(Gio.MountUnmountFlags.NONE, operation, None, done)
        else:
            mount.unmount_with_operation(Gio.MountUnmountFlags.NONE, operation, None, done)

    # ---------- going places ----------

    def go(self, location):
        if self.folder:
            if self.folder.query:
                self.stop_searching()
            self.folder.go(location)
            self.folder.focus_view()

    # ---------- search ----------

    def _search_button_toggled(self, button, everywhere):
        if self._syncing_search:
            return
        if button.get_active():
            self.start_searching(everywhere)
        elif self.everywhere == everywhere:
            self.stop_searching()

    def start_searching(self, everywhere=False, text=None):
        """Search Current Folder (and below), or Search Everywhere (below the home folder): the search field in the
        path bar's place"""
        self.everywhere = everywhere
        self._show_search(True, everywhere)
        self.search_entry.set_placeholder_text('Search everywhere' if everywhere else 'Search current folder')
        if text is not None:
            self.search_entry.set_text(text)
        self.search_entry.grab_focus()
        self.search_entry.set_position(-1)
        if self.search_entry.get_text().strip():
            self._search_changed()

    def stop_searching(self):
        self._show_search(False)
        self._syncing_search = True
        self.search_entry.set_text('')
        self._syncing_search = False
        if self.folder:
            self.folder.stop_search()
            self.folder.focus_view()

    def _show_search(self, on, everywhere=False, text=None):
        """the search field and the two search buttons as the search is"""
        self._syncing_search = True
        self.pathbar.search(on)
        self.search_button.set_active(on and not everywhere)
        self.everywhere_button.set_active(on and everywhere)
        if text is not None:
            self.search_entry.set_text(text)
        self._syncing_search = False

    def _search_changed(self):
        if not self._syncing_search and self.folder:
            self.folder.search(self.search_entry.get_text(), self.everywhere)

    def _typed(self, _controller, keyval, _code, state):
        """typing into the folder searches it, as in Nautilus"""
        if state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK):
            return False
        if isinstance(self.get_focus(), (Gtk.Text, Gtk.Editable)):
            return False
        code = Gdk.keyval_to_unicode(keyval)
        if not code or not chr(code).isprintable() or chr(code).isspace():
            return False
        self.start_searching(self.everywhere and bool(self.folder and self.folder.query),
                             text=self.search_entry.get_text() + chr(code))
        return True

    def open_item(self, info):
        if info is None:
            return
        if info.get_attribute_string('hoeen::app'):
            self.open_app(info.get_attribute_string('hoeen::app'))
            return
        file = file_of(info)
        target = info.get_attribute_string('standard::target-uri')
        if target:
            file = Gio.File.new_for_uri(target)
        if is_folder(info):
            self.go(file)
        elif self.folder and self.folder.is_trash():
            self.toast('Put the item back to open it')
        elif file.get_path() and is_archive(info.get_content_type() or ''):
            self.expand([file])
        elif (launcher := launcher_of(info)) is not None:
            self.launch(file, info, launcher)
        else:
            Gtk.FileLauncher.new(file).launch(self, None, self._launched)

    def launch(self, file, info, launcher):
        """an app launcher: the installed app it is named like, else its own command once it is trusted (as GNOME's
        desktops mark them: metadata::trusted and executable; the desktop's Add to Desktop makes them so); an
        untrusted one shows what it runs and asks first"""
        try:
            installed = Gio.DesktopAppInfo.new(info.get_name())
        except TypeError:
            installed = None
        trusted = info.get_attribute_string('metadata::trusted') == 'true' and \
            info.get_attribute_boolean('access::can-execute')
        if installed is not None and installed.get_filename() != file.get_path():
            self._run(installed)
        elif trusted:
            self._run(launcher)
        else:
            dialog = Adw.AlertDialog(
                heading='Untrusted App Launcher',
                body=f'“{launcher.get_name()}” is an app launcher that is not trusted yet. Only open it if you trust '
                     f'where it came from. It runs:\n\n{launcher.get_commandline() or ""}')
            dialog.add_response('cancel', 'Cancel')
            dialog.add_response('allow', 'Allow and Open')
            dialog.set_close_response('cancel')
            dialog.connect('response', lambda _d, r: r == 'allow' and self._allow(file, info, launcher))
            dialog.present(self)

    def _allow(self, file, info, launcher):
        trust = Gio.FileInfo()
        trust.set_attribute_string('metadata::trusted', 'true')
        trust.set_attribute_uint32('unix::mode', (info.get_attribute_uint32('unix::mode') & 0o7777) | 0o100)
        try:
            file.set_attributes_from_info(trust, Gio.FileQueryInfoFlags.NONE, None)
        except GLib.Error as error:
            self.toast(error.message)
            return
        self._run(launcher)

    def _run(self, app):
        try:
            app.launch([], self.get_display().get_app_launch_context())
        except GLib.Error as error:
            self.toast(error.message)

    def _launched(self, launcher, result):
        try:
            launcher.launch_finish(result)
        except GLib.Error as error:
            if not error.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                self.toast(error.message)

    def open_selected(self):
        for info in self.folder.selected_infos()[:20]:
            self.open_item(info)

    def quick_look(self):
        infos = self.folder.selected_infos()
        if not infos:
            return
        info = infos[0]
        if is_folder(info):
            self.open_item(info)
            return
        file = file_of(info)
        kind = info.get_content_type() or ''
        viewer = None
        if kind.startswith('image/') or kind == 'application/pdf':
            viewer = shutil.which('hoeen-preview')
        elif kind.startswith(('audio/', 'video/')):
            viewer = shutil.which('hoeen-player')
        if viewer and file.get_path():
            Gio.Subprocess.new([viewer, file.get_path()], Gio.SubprocessFlags.NONE)
        else:
            self.open_item(info)

    def go_typed(self, text):
        """a location typed in the path bar: a path (~ for the home folder; without a / at its start, from the folder
        shown), or an address (smb://, sftp://…: mounted first)"""
        text = text.strip()
        if not text:
            return
        if text.startswith(('apps:', 'starred:', 'appdata:')):  # Files' own places
            self.go(Gio.File.new_for_uri(text))
            return
        if '://' not in text and not text.startswith(('/', '~')) and self.folder and self.folder.location:
            file = self.folder.location.resolve_relative_path(text)
        else:
            file = Gio.File.parse_name(os.path.expanduser(text))
        try:
            kind = file.query_info('standard::type', Gio.FileQueryInfoFlags.NONE, None).get_file_type()
        except GLib.Error as error:
            if error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.NOT_MOUNTED):
                self.mount_and_go(file)
            else:
                self.toast(f'“{text}” does not exist')
            return
        if kind == Gio.FileType.DIRECTORY:
            self.go(file)
        elif file.get_parent():
            self.go(file.get_parent())
            self.folder.select_files([file])

    def mount_and_go(self, file):
        def mounted(source, result):
            try:
                source.mount_enclosing_volume_finish(result)
            except GLib.Error as error:
                if not error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.ALREADY_MOUNTED):
                    if not error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.FAILED_HANDLED):
                        self.toast(error.message)
                    return
            self.go(file)
        file.mount_enclosing_volume(Gio.MountMountFlags.NONE, Gtk.MountOperation(parent=self), None, mounted)

    def connect_to_server(self):
        """Network, with its address field to type a server's address into (Ctrl+K)"""
        self.go(Gio.File.new_for_uri('network:///'))
        self.address_entry.grab_focus()

    def _connect_address(self):
        address = self.address_entry.get_text().strip()
        if address:
            self.mount_and_go(Gio.File.new_for_uri(address) if '://' in address else Gio.File.parse_name(address))

    # ---------- the actions ----------

    def _actions(self):
        home = Gio.File.new_for_path(GLib.get_home_dir())
        simple = {
            'back': lambda: self.folder.back(), 'forward': lambda: self.folder.forward(),
            'up': lambda: self.folder.up(), 'home': lambda: self.go(home),
            'new-tab': lambda: self.new_tab(self.folder.location if self.folder else home),
            'close-tab': self._close_tab, 'tab-overview': lambda: self.tab_overview.set_open(True),
            'new-window': lambda: self.app.new_window(self.folder.location if self.folder else None),
            'search': lambda: self.stop_searching() if self.search_button.get_active() else self.start_searching(),
            'go-to': lambda: self.pathbar.edit(), 'connect': self.connect_to_server, 'reload': self._reload,
            'open': self.open_selected, 'open-tab': self._open_in_tabs, 'open-window': self._open_in_windows,
            'open-with': self._open_with, 'open-folder-with': self._open_folder_with, 'quick-look': self.quick_look,
            'info': self.show_info, 'folder-info': lambda: self.show_info([self.folder.location]),
            'rename': self.rename, 'copy': lambda: self.to_clipboard(cut=False),
            'cut': lambda: self.to_clipboard(cut=True), 'move-to': lambda: self.move_or_copy_to(move=True),
            'copy-to': lambda: self.move_or_copy_to(move=False), 'paste': self.paste, 'trash': self.trash,
            'delete': self.delete, 'put-back': self.put_back, 'empty-trash': self.empty_trash,
            'new-folder': self.new_folder, 'copy-path': self.copy_path,
            'copy-folder-location': lambda: self.copy_location(self.folder.location.get_uri()),
            'bookmark-folder': lambda: self.bookmark(self.folder.location, True),
            'unbookmark-folder': lambda: self.bookmark(self.folder.location, False),
            'star': lambda: self.app.starred.set(self.folder.selected_files(), True),
            'unstar': lambda: self.app.starred.set(self.folder.selected_files(), False),
            'star-folder': lambda: self.app.starred.set([self.folder.location], True),
            'unstar-folder': lambda: self.app.starred.set([self.folder.location], False),
            'reveal': self.reveal, 'terminal': self.terminal, 'terminal-here': lambda: self.terminal(here=True),
            'show-contents': self.show_contents, 'uninstall-app': self.uninstall_app,
            'select-all': lambda: self.folder.selection.select_all(),
            'eject-place': lambda: self.eject(self._place_target),
            'expand': self.expand, 'compress': self.compress, 'share': self.share,
            'zoom-in': lambda: self.zoom(1), 'zoom-out': lambda: self.zoom(-1), 'zoom-standard': lambda: self.zoom(0),
            'view-toggle': lambda: self.lookup_action('view').change_state(
                GLib.Variant('s', 'list' if self.view_mode == 'grid' else 'grid')),
        }
        for name, callback in simple.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect('activate', lambda *_a, c=callback: c())
            self.add_action(action)
        for name, callback in (('open-uri-tab', lambda uri: self.new_tab(Gio.File.new_for_uri(uri))),
                               ('open-uri-window', lambda uri: self.app.new_window(Gio.File.new_for_uri(uri))),
                               ('properties-uri', lambda uri: self.show_info([Gio.File.new_for_uri(uri)])),
                               ('remove-bookmark', self.remove_bookmark), ('copy-location', self.copy_location),
                               ('new-document', self.new_document)):
            action = Gio.SimpleAction.new(name, GLib.VariantType('s'))
            action.connect('activate', lambda _a, value, c=callback: c(value.get_string()))
            self.add_action(action)
        hidden = Gio.SimpleAction.new_stateful('hidden', None, GLib.Variant('b', self.show_hidden))
        hidden.connect('change-state', self._hidden_changed)
        self.add_action(hidden)
        view = Gio.SimpleAction.new_stateful('view', GLib.VariantType('s'), GLib.Variant('s', self.view_mode))
        view.connect('change-state', self._view_changed)
        self.add_action(view)
        sort = Gio.SimpleAction.new_stateful('sort', GLib.VariantType('(sb)'), GLib.Variant('(sb)', ('name', False)))
        sort.connect('change-state', self._sort_changed)
        self.add_action(sort)
        # Space opens Quick Look before the list takes it (it would select), but not while typing
        keys = Gtk.ShortcutController(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string('space'),
                                       action=Gtk.CallbackAction.new(self._space)))
        self.add_controller(keys)
        # "/" or "~" typed in the folder begins a location in the path bar, as in Nautilus; other letters search
        typing = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        typing.connect('key-pressed', self._location_typed)
        self.add_controller(typing)
        searching = Gtk.EventControllerKey()
        searching.connect('key-pressed', self._typed)
        self.add_controller(searching)

    def _location_typed(self, _controller, keyval, _code, state):
        if keyval not in (Gdk.KEY_slash, Gdk.KEY_KP_Divide, Gdk.KEY_asciitilde) or \
                state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
            return False
        if isinstance(self.get_focus(), (Gtk.Text, Gtk.Editable)) or self.search_entry.has_focus():
            return False
        self.pathbar.edit('~' if keyval == Gdk.KEY_asciitilde else '/')
        return True

    def _space(self, *_args):
        focus = self.get_focus()
        if isinstance(focus, (Gtk.Text, Gtk.Editable)) or self.search_entry.has_focus():
            return False
        if self.folder and self.folder.selected_infos():
            self.quick_look()
            return True
        return False

    def _close_tab(self):
        page = self.tabs.get_selected_page()
        if page:
            self.tabs.close_page(page)

    def _reload(self):
        if self.folder:
            self.folder.reload()

    def _hidden_changed(self, action, value):
        action.set_state(value)
        self.show_hidden = value.get_boolean()
        if self.app.preferences:
            self.app.preferences.set_boolean('show-hidden-files', self.show_hidden)
        for folder in self.folders():
            folder.refilter()

    def _view_changed(self, action, value):
        action.set_state(value)
        self.view_mode = value.get_string()
        if self.app.preferences:
            self.app.preferences.set_string('default-folder-viewer',
                                            'list-view' if self.view_mode == 'list' else 'icon-view')
        for folder in self.folders():
            folder.set_view(self.view_mode)
        self._update_view_button()
        self._update_actions()

    def _sort_changed(self, action, value):
        action.set_state(value)
        if self.folder:
            self.folder.sort_by(*value.unpack())

    def zoom(self, step):
        """the icons a size bigger or smaller (0: Nautilus' standard), in the view shown"""
        grid = self.view_mode == 'grid'
        levels = list(GRID_SIZES if grid else LIST_SIZES)
        now = levels.index(self.grid_zoom if grid else self.list_zoom)
        level = levels[max(0, min(len(levels) - 1, now + step))] if step else 'small'
        if grid:
            self.grid_zoom = level
        else:
            self.list_zoom = level
        nautilus = self.app.icon_view if grid else self.app.list_view
        if nautilus:
            nautilus.set_string('default-zoom-level', level)
        for folder in self.folders():
            folder.set_zoom(self.grid_zoom, self.list_zoom)
        self._update_actions()

    def _update_actions(self):
        folder = self.folder
        if folder is None:
            return
        infos = folder.selected_infos()
        trash = folder.is_trash()
        some = bool(infos)
        one = len(infos) == 1
        location = folder.location
        writable = bool(location) and not trash and not folder.is_virtual()
        local = bool(location and location.get_path())
        starred = [self.app.starred.has(file_of(i)) for i in infos]
        bookmarked = bool(location) and any(uri == location.get_uri() for uri, _label in read_bookmarks())
        grid = self.view_mode == 'grid'
        levels = list(GRID_SIZES if grid else LIST_SIZES)
        level = levels.index(self.grid_zoom if grid else self.list_zoom)
        enabled = {
            'back': bool(folder.back_stack), 'forward': bool(folder.forward_stack),
            'up': bool(location and (folder.is_appdata() or (not folder.is_virtual() and location.get_parent()))),
            'open': some, 'open-tab': some and all(is_folder(i) for i in infos),
            'open-window': some and all(is_folder(i) for i in infos), 'open-with': one and not trash,
            'open-folder-with': local, 'quick-look': some,
            'rename': one and not trash and infos[0].get_attribute_boolean('access::can-rename'),
            'copy': some, 'cut': some and writable, 'move-to': some and not trash, 'copy-to': some and not trash,
            'paste': writable, 'trash': some and not trash, 'delete': some, 'put-back': some and trash,
            'new-folder': writable, 'copy-path': some, 'reveal': some and (bool(folder.query) or folder.is_virtual()),
            'terminal': one and is_folder(infos[0]) and not trash, 'terminal-here': local,
            'empty-trash': True, 'info': True, 'folder-info': bool(location) and not folder.is_virtual(),
            'expand': some and not trash and all(is_archive(i.get_content_type() or '') and file_of(i).get_path()
                                                 for i in infos),
            'compress': some and writable and local and not folder.query,
            'share': some and not trash and all(not is_folder(i) and file_of(i).get_path() for i in infos),
            'star': some and not trash and not all(starred), 'unstar': some and any(starred),
            'star-folder': bool(location) and not folder.is_virtual() and not trash
            and not self.app.starred.has(location),
            'unstar-folder': bool(location) and self.app.starred.has(location),
            'bookmark-folder': bool(location) and not folder.is_virtual() and not trash and not bookmarked,
            'unbookmark-folder': bookmarked, 'copy-folder-location': bool(location) and not folder.is_starred(),
            'reload': not folder.query, 'zoom-in': level < len(levels) - 1, 'zoom-out': level > 0,
        }
        # Apps: apps aren't files (no copying, trash, stars…), but have their contents and Uninstall
        app_items = folder.is_apps_root() and some
        if app_items:
            for name in ('copy', 'cut', 'move-to', 'copy-to', 'trash', 'delete', 'copy-path', 'star', 'unstar', 'info',
                         'open-with', 'quick-look', 'reveal'):
                enabled[name] = False
        enabled['show-contents'] = app_items and one
        enabled['uninstall-app'] = app_items and one
        for name, on in enabled.items():
            self.lookup_action(name).set_enabled(bool(on))

    # ---------- menus ----------

    def show_menu(self, widget, x, y, on_items):
        """as Nautilus' menus: for the selection, or for the folder (on its background)"""
        folder = self.folder
        infos = folder.selected_infos()
        self._update_actions()
        if not (on_items and infos):
            self.popup_menu(self.folder_menu(background=True), widget, x, y)
            return
        if folder.is_apps_root():
            self.popup_menu(self._app_menu(), widget, x, y)
            return
        menu = Gio.Menu()
        trash = folder.is_trash()
        folders = all(is_folder(i) for i in infos)
        opening = Gio.Menu()
        if folders:
            opening.append('_Open', 'win.open')
            opening.append('Open in New _Tab', 'win.open-tab')
            opening.append('Open in New _Window', 'win.open-window')
        elif not trash:
            app = Gio.AppInfo.get_default_for_type(infos[0].get_content_type() or '', False) if len(infos) == 1 \
                else None
            opening.append(f'_Open With {app.get_display_name()}' if app and not launcher_of(infos[0])
                           and not is_archive(infos[0].get_content_type() or '') else '_Open', 'win.open')
            if all(is_archive(i.get_content_type() or '') for i in infos):
                opening.append('_Extract', 'win.expand')
            opening.append('Open _With…', 'win.open-with')
        if folder.query or folder.is_virtual():
            opening.append('_Open Item Location', 'win.reveal')
        if len(infos) == 1 and folders and not trash:
            opening.append('Open in _Terminal', 'win.terminal')
        if opening.get_n_items():
            menu.append_section(None, opening)
        if not trash:
            moving = Gio.Menu()
            moving.append('Cu_t', 'win.cut')
            moving.append('_Copy', 'win.copy')
            moving.append('Move to…', 'win.move-to')
            moving.append('Copy to…', 'win.copy-to')
            menu.append_section(None, moving)
        acting = Gio.Menu()
        if trash:
            acting.append('_Restore From Trash', 'win.put-back')
            acting.append('_Delete From Trash…', 'win.delete')
        else:
            if len(infos) == 1:
                acting.append('Rena_me…', 'win.rename')
            if shutil.which('hoeen-airshare-send') and not folders:
                acting.append('_Share…', 'win.share')
            acting.append('C_ompress…', 'win.compress')
            acting.append('Mo_ve to Trash', 'win.trash')
            if any(self.app.starred.has(file_of(i)) for i in infos):
                acting.append('Unstar', 'win.unstar')
            else:
                acting.append('Star', 'win.star')
        menu.append_section(None, acting)
        properties = Gio.Menu()
        properties.append('P_roperties', 'win.info')
        menu.append_section(None, properties)
        self.popup_menu(menu, widget, x, y)

    def folder_menu(self, background=False):
        """the folder's menu, as Nautilus' (the path bar's ⋯, and the background's without the folder's own items)"""
        folder = self.folder
        self._update_actions()
        menu = Gio.Menu()
        making = Gio.Menu()
        if folder and not folder.is_trash() and not folder.is_virtual():
            making.append('New _Folder…', 'win.new-folder')
            templates = self._templates()
            if templates:
                making.append_submenu('New _Document', templates)
            making.append('Open _With…', 'win.open-folder-with')
            making.append('Open in _Terminal', 'win.terminal-here')
        if making.get_n_items():
            menu.append_section(None, making)
        if not background:
            folder_items = Gio.Menu()
            folder_items.append('R_eload', 'win.reload')
            bookmarked = folder and any(uri == folder.location.get_uri() for uri, _label in read_bookmarks())
            if bookmarked:
                folder_items.append('Remove from _Bookmarks', 'win.unbookmark-folder')
            elif folder and not folder.is_virtual() and not folder.is_trash():
                folder_items.append('Add to _Bookmarks', 'win.bookmark-folder')
            if folder and self.app.starred.has(folder.location):
                folder_items.append('_Unstar Folder', 'win.unstar-folder')
            elif folder and not folder.is_virtual() and not folder.is_trash():
                folder_items.append('_Star Folder', 'win.star-folder')
            if folder and not folder.is_starred():
                folder_items.append('_Copy Location', 'win.copy-folder-location')
            menu.append_section(None, folder_items)
        editing = Gio.Menu()
        if folder and not folder.is_trash() and not folder.is_virtual():
            editing.append('_Paste', 'win.paste')
        editing.append('Select _All', 'win.select-all')
        menu.append_section(None, editing)
        if folder and folder.is_trash():
            trash = Gio.Menu()
            trash.append('Empty _Trash…', 'win.empty-trash')
            menu.append_section(None, trash)
        if folder and not folder.is_virtual():
            properties = Gio.Menu()
            properties.append('P_roperties', 'win.folder-info')
            menu.append_section(None, properties)
        return menu

    def _templates(self):
        """New Document: the files in the Templates folder, as Nautilus offers them (none: no submenu)"""
        path = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_TEMPLATES)
        if not path or os.path.realpath(path) == os.path.realpath(GLib.get_home_dir()) or not os.path.isdir(path):
            return None
        try:
            names = sorted(name for name in os.listdir(path)
                           if not name.startswith('.') and os.path.isfile(os.path.join(path, name)))
        except OSError:
            return None
        if not names:
            return None
        templates = Gio.Menu()
        for name in names:
            item = Gio.MenuItem.new(os.path.splitext(name)[0] or name, None)
            item.set_action_and_target_value('win.new-document', GLib.Variant('s', os.path.join(path, name)))
            templates.append_item(item)
        return templates

    def popup_menu(self, menu, widget, x, y):
        popover = Gtk.PopoverMenu(menu_model=menu, has_arrow=False, halign=Gtk.Align.START)
        popover.set_parent(widget)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        popover.set_pointing_to(rect)
        popover.connect('closed', lambda p: GLib.idle_add(p.unparent))
        popover.popup()

    # ---------- clipboard ----------

    def to_clipboard(self, cut):
        files = self.folder.selected_files()
        if not files or (cut and self.refuse_protected(files)):
            return
        uris = '\n'.join(f.get_uri() for f in files)
        special = GLib.Bytes.new(f'{"cut" if cut else "copy"}\n{uris}'.encode())
        provider = Gdk.ContentProvider.new_union([
            Gdk.ContentProvider.new_for_bytes(GNOME_COPIED, special),
            Gdk.ContentProvider.new_for_value(Gdk.FileList.new_from_list(files)),
            Gdk.ContentProvider.new_for_bytes('text/plain;charset=utf-8', GLib.Bytes.new(
                '\n'.join(f.get_parse_name() for f in files).encode())),
        ])
        self.get_clipboard().set_content(provider)
        what = f'“{files[0].get_basename()}”' if len(files) == 1 else f'{len(files)} items'
        self.toast(f'{"Cut" if cut else "Copied"} {what}', 2)

    def paste(self):
        folder = self.folder
        if not folder or not folder.location:
            return
        target = folder.location
        clipboard = self.get_clipboard()
        formats = clipboard.get_formats()
        if formats.contain_mime_type(GNOME_COPIED):
            def read(clip, result):
                try:
                    stream, _mime = clip.read_finish(result)
                except GLib.Error:
                    return
                # read without blocking: from Files itself the data arrives through the main loop
                sink = Gio.MemoryOutputStream.new_resizable()
                sink.splice_async(stream, Gio.OutputStreamSpliceFlags.CLOSE_SOURCE
                                  | Gio.OutputStreamSpliceFlags.CLOSE_TARGET, GLib.PRIORITY_DEFAULT, None,
                                  lambda out, res: spliced(out, res, sink))

            def spliced(out, res, sink):
                try:
                    out.splice_finish(res)
                except GLib.Error:
                    return
                lines = (sink.steal_as_bytes().get_data() or b'').decode(errors='replace').splitlines()
                if not lines:
                    return
                action, uris = lines[0].strip(), [line for line in lines[1:] if line.strip()]
                files = [Gio.File.new_for_uri(uri) for uri in uris]
                self.transfer(files, target, move=action == 'cut')
                if action == 'cut':
                    clipboard.set_content(None)
            clipboard.read_async([GNOME_COPIED], GLib.PRIORITY_DEFAULT, None, read)
        elif formats.contain_gtype(Gdk.FileList):
            def read_files(clip, result):
                try:
                    value = clip.read_value_finish(result)
                except GLib.Error:
                    return
                self.transfer(value.get_files(), target, move=False)
            clipboard.read_value_async(Gdk.FileList, GLib.PRIORITY_DEFAULT, None, read_files)

    def copy_path(self):
        files = self.folder.selected_files()
        self.get_clipboard().set('\n'.join(f.get_parse_name() for f in files))
        self.toast('Path copied', 2)

    def copy_location(self, uri):
        self.get_clipboard().set(Gio.File.new_for_uri(uri).get_parse_name())
        self.toast('Location copied', 2)

    # ---------- drag and drop ----------

    def drop_action(self, drop):
        """Finder's rule: a move when the files come from Files (on the same disk, checked on the drop), else a
        copy; Ctrl makes a copy"""
        if drop is None:
            return Gdk.DragAction.COPY
        actions = drop.get_actions()
        if actions == Gdk.DragAction.COPY or not actions & Gdk.DragAction.MOVE:
            return Gdk.DragAction.COPY
        return Gdk.DragAction.MOVE if drop.get_drag() is not None else Gdk.DragAction.COPY

    def dropped(self, files, target, drop):
        if not files or target is None:
            return False
        if target.get_uri().startswith('trash:'):
            self.trash(files)
            return True
        move = self.drop_action(drop) == Gdk.DragAction.MOVE
        if move:
            move = all(self._same_filesystem(f, target) for f in files)
        files = [f for f in files if not (f.get_parent() and f.get_parent().equal(target)) or not move]
        files = [f for f in files if not f.equal(target)]
        if files:
            self.transfer(files, target, move=move)
        return True

    def _same_filesystem(self, a, b):
        try:
            first = a.query_info('id::filesystem', Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, None)
            second = b.query_info('id::filesystem', Gio.FileQueryInfoFlags.NONE, None)
        except GLib.Error:
            return False
        return first.get_attribute_string('id::filesystem') == second.get_attribute_string('id::filesystem')

    # ---------- operations ----------

    def transfer(self, files, target, move):
        """copy or move files into target; asks first when items of those names are there already"""
        files = [f for f in files if f is not None]
        if not files or (move and self.refuse_protected(files)):
            return
        clashes = [f for f in files if not (f.get_parent() and f.get_parent().equal(target))
                   and target.get_child(f.get_basename()).query_exists(None)]
        kind = 'move' if move else 'copy'
        if not clashes:
            self.run(Operation(kind, files, target))
            return
        name = clashes[0].get_basename()
        dialog = Adw.AlertDialog(
            heading=(f'An item named “{name}” already exists in this location' if len(clashes) == 1
                     else f'{len(clashes)} items already exist in this location'),
            body='Replace them with the ones you are ' + ('moving' if move else 'copying')
                 + ', or keep both (the new ones get a number)?')
        dialog.add_response('stop', 'Stop')
        dialog.add_response('keep', 'Keep Both')
        dialog.add_response('replace', 'Replace')
        dialog.set_response_appearance('replace', Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response('keep')
        dialog.set_close_response('stop')
        dialog.connect('response', lambda _d, r: r != 'stop' and self.run(Operation(kind, files, target, r)))
        dialog.present(self)

    def run(self, operation):
        # (what asked before already, here too for every way an operation comes)
        if operation.kind in ('trash', 'delete', 'move') and self.refuse_protected(operation.sources):
            return
        self.operations.append(operation)
        operation.connect('progress', self._op_progress)
        operation.connect('finished', self._op_finished)
        self.op_label.set_label(operation.title)
        self.op_progress.set_fraction(0)
        self.op_detail.set_label('')
        # quick ones finish before the bar would be worth showing
        GLib.timeout_add(400, lambda: (operation in self.operations and self.op_bar.set_reveal_child(True))
                         and GLib.SOURCE_REMOVE)
        operation.start()

    def _op_progress(self, operation, fraction, text):
        if self.operations and operation is self.operations[-1]:
            self.op_label.set_label(operation.title + (f' (and {len(self.operations) - 1} more)'
                                                       if len(self.operations) > 1 else ''))
            self.op_progress.set_fraction(fraction)
            self.op_detail.set_label(text)

    def _op_finished(self, operation, errors):
        if operation in self.operations:
            self.operations.remove(operation)
        if not self.operations:
            self.op_bar.set_reveal_child(False)
        elif operation is not self.operations[-1]:
            self._op_progress(self.operations[-1], 0, '')
        for result in operation.results:
            self.thumbnails.forget(result)
        if errors:
            dialog = Adw.AlertDialog(heading='Not everything worked', body=errors)
            dialog.add_response('ok', 'OK')
            dialog.present(self)
        if operation.kind == 'trash' and not operation.cancellable.is_cancelled():
            untrashable = operation.untrashable
            trashed = [f for f in operation.sources if all(f is not u for u in untrashable)]
            if trashed:
                paths = [f.get_path() for f in trashed if f.get_path()]
                toast = Adw.Toast(title=f'Moved “{trashed[0].get_basename()}” to the Trash' if len(trashed) == 1
                                  else f'Moved {len(trashed)} items to the Trash', button_label='Undo', timeout=6)
                toast.connect('button-clicked', lambda *_: self.run(Operation('restore', trashed_items(paths))))
                self.toasts.add_toast(toast)
            if untrashable:
                self._offer_delete(untrashable)
        elif operation.kind == 'extract' and operation.needs_passphrase is not None \
                and not operation.cancellable.is_cancelled():
            self._ask_passphrase(operation.needs_passphrase, wrong=operation.passphrase is not None)
        if operation.kind in ('copy', 'move', 'restore', 'extract', 'compress') and operation.results and self.folder:
            here = [r for r in operation.results if r.get_parent() and self.folder.location
                    and r.get_parent().equal(self.folder.location)]
            if here:
                self.folder.select_files(here)

    def expand(self, files=None, passphrase=None):
        """archives expanded beside them"""
        if files is None:
            files = [file_of(i) for i in self.folder.selected_infos() if is_archive(i.get_content_type() or '')]
        files = [f for f in files if f.get_path()]
        if files:
            self.run(Operation('extract', files, passphrase=passphrase))

    def share(self):
        """Air Share: the files to nearby phones, tablets and Macs"""
        paths = [f.get_path() for f in self.folder.selected_files() if f.get_path()]
        if paths:
            try:
                subprocess.Popen(['hoeen-airshare-send', *paths], start_new_session=True)
            except OSError as error:
                self.toast(error.strerror or str(error))

    def compress(self):
        files = [f for f in self.folder.selected_files() if f.get_path()]
        if files and self.folder.location and self.folder.location.get_path():
            self.run(Operation('compress', files, self.folder.location))

    def _ask_passphrase(self, archive, wrong=False):
        dialog = Adw.AlertDialog(heading=f'“{archive.get_basename()}” is protected by a password',
                                 body='That password is not right. Try again.' if wrong
                                 else 'Enter its password to expand it.')
        entry = Adw.PasswordEntryRow(title='Password', activates_default=True)
        group = Adw.PreferencesGroup()
        group.add(entry)
        dialog.set_extra_child(group)
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('expand', 'Expand')
        dialog.set_response_appearance('expand', Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response('expand')
        dialog.set_close_response('cancel')
        dialog.connect('response', lambda _d, r: r == 'expand' and self.expand([archive], entry.get_text()))
        dialog.present(self)
        entry.grab_focus()

    def _offer_delete(self, files):
        """some disks (/tmp, some network places) have no trash"""
        dialog = Adw.AlertDialog(
            heading=(f'“{files[0].get_basename()}” cannot be moved to the Trash' if len(files) == 1
                     else f'{len(files)} items cannot be moved to the Trash'),
            body='This place has no Trash. Delete immediately instead? This cannot be undone.')
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('delete', 'Delete')
        dialog.set_response_appearance('delete', Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response('cancel')
        dialog.connect('response', lambda _d, r: r == 'delete' and self.guard_vaults(
            files, 'delete', lambda: self.run(Operation('delete', files))))
        dialog.present(self)

    def trash(self, files=None):
        files = files if files is not None else self.folder.selected_files()
        if files and not self.refuse_protected(files):
            self.guard_vaults(files, 'trash', lambda: self.run(Operation('trash', files)))

    def delete(self):
        files = self.folder.selected_files()
        if not files or self.refuse_protected(files):
            return
        dialog = Adw.AlertDialog(heading=f'Delete “{files[0].get_basename()}” immediately?' if len(files) == 1
                                 else f'Delete {len(files)} items immediately?',
                                 body='This cannot be undone.')
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('delete', 'Delete')
        dialog.set_response_appearance('delete', Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response('cancel')
        dialog.connect('response', lambda _d, r: r == 'delete' and self.guard_vaults(
            files, 'delete', lambda: self.run(Operation('delete', files))))
        dialog.present(self)

    def put_back(self):
        files = self.folder.selected_files()
        if files:
            self.run(Operation('restore', files))

    def empty_trash(self):
        dialog = Adw.AlertDialog(heading='Empty the Trash?',
                                 body='All items in the Trash are deleted for good. This cannot be undone.')
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('empty', 'Empty Trash')
        dialog.set_response_appearance('empty', Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response('cancel')
        dialog.connect('response', lambda _d, r: r == 'empty' and self._empty_trash_now())
        dialog.present(self)

    def _empty_trash_now(self):
        trash = Gio.File.new_for_uri('trash:///')
        try:
            items = [trash.get_child(info.get_name())
                     for info in trash.enumerate_children('standard::name', Gio.FileQueryInfoFlags.NONE, None)]
        except GLib.Error:
            items = []
        self.guard_vaults(items, 'delete', lambda: self.run(Operation('empty', [])))

    # ---------- password vaults ----------

    @staticmethod
    def _real_path(file):
        """where a file is on the disk; for one in the trash, its file in the trash folder"""
        path = file.get_path()
        if path or not file.get_uri().startswith('trash:'):
            return path
        try:
            target = file.query_info('standard::target-uri', Gio.FileQueryInfoFlags.NONE,
                                     None).get_attribute_string('standard::target-uri')
        except GLib.Error:
            return None
        return Gio.File.new_for_uri(target).get_path() if target else None

    def guard_vaults(self, files, kind, then):
        """Passwords keeps password vaults (KeePass files) from going by mistake: when one is among the files or in
        their folders, it asks twice, and for the vault's password when its setting says so (hoeen-passwords
        --confirm-delete); then() only when all is answered yes. kind: trash or delete (for good). Its exit status:
        0 yes, 10 no, 11 it couldn't ask; another one is a Passwords older than that, which doesn't ask"""
        guard = shutil.which('hoeen-passwords')
        paths = [path for path in map(self._real_path, files) if path]
        if guard is None or not paths:
            then()
            return
        launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.STDERR_PIPE)
        try:
            # its window comes to the front
            token = self.get_display().get_app_launch_context().get_startup_notify_id(None, [])
            if token:
                launcher.setenv('XDG_ACTIVATION_TOKEN', token, True)
        except (GLib.Error, TypeError):
            pass
        try:
            process = launcher.spawnv([guard, '--confirm-delete', f'--{kind}', '--', *paths])
        except GLib.Error as error:
            self.toast(f'Passwords could not check for password vaults: {error.message}')
            return

        def done(process, result):
            try:
                _ok, _out, errors = process.communicate_utf8_finish(result)
            except GLib.Error as error:
                errors = error.message
            status = process.get_exit_status() if process.get_if_exited() else 11
            if status == 11:
                last = (errors or '').strip().splitlines()[-1:] or ['it stopped']
                self.toast(f'Not deleted: Passwords could not ask about the password vault ({last[0]})')
            elif status != 10:  # 10: the answer was no
                then()
        process.communicate_utf8_async(None, None, done)

    def new_document(self, template):
        """New Document: a copy of a file of the Templates folder in this folder, selected"""
        location = self.folder.location
        source = Gio.File.new_for_path(template)
        name = source.get_basename()
        target = location.get_child(name)
        if target.query_exists(None):
            target = location.get_child(free_name(location, name, False))
        try:
            source.copy(target, Gio.FileCopyFlags.NONE, None, None, None)
        except GLib.Error as error:
            self.toast(error.message)
            return
        self.folder.select_files([target])

    def move_or_copy_to(self, move):
        """Move to… and Copy to…: the selection into a folder chosen in a dialog"""
        files = self.folder.selected_files()
        if not files:
            return
        dialog = Gtk.FileDialog(title='Select Move Destination' if move else 'Select Copy Destination',
                                accept_label='Move Here' if move else 'Copy Here')
        if self.folder.location and self.folder.location.get_path():
            dialog.set_initial_folder(self.folder.location)

        def chosen(dialog, result):
            try:
                target = dialog.select_folder_finish(result)
            except GLib.Error:
                return
            if target:
                self.transfer(files, target, move=move)
        dialog.select_folder(self, None, chosen)

    def _name_dialog(self, heading, text, button, done, select_stem=True):
        dialog = Adw.AlertDialog(heading=heading)
        entry = Adw.EntryRow(title='Name', text=text, activates_default=True)
        group = Adw.PreferencesGroup()
        group.add(entry)
        dialog.set_extra_child(group)
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('ok', button)
        dialog.set_response_appearance('ok', Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response('ok')
        dialog.set_close_response('cancel')

        def select():
            entry.grab_focus()
            stem = text.rsplit('.', 1)[0] if select_stem and '.' in text[1:] else text
            entry.select_region(0, len(stem))
            return GLib.SOURCE_REMOVE
        dialog.connect('response', lambda _d, r: r == 'ok' and done(entry.get_text().strip()))
        dialog.present(self)
        GLib.timeout_add(150, select)

    def rename(self):
        infos = self.folder.selected_infos()
        if len(infos) != 1 or self.refuse_protected([file_of(infos[0])]):
            return
        info = infos[0]
        file = file_of(info)

        def done(name):
            if not name or name == info.get_display_name():
                return
            if '/' in name:
                self.toast('A name cannot contain “/”')
                return
            try:
                renamed = file.set_display_name(name, None)
            except GLib.Error as error:
                self.toast(error.message)
                return
            self.app.starred.moved(file, renamed)
            self.folder.select_files([renamed])
        self._name_dialog('Rename', info.get_display_name(), 'Rename', done, select_stem=not is_folder(info))

    def new_folder(self):
        location = self.folder.location

        def done(name):
            name = name or 'untitled folder'
            if '/' in name:
                self.toast('A name cannot contain “/”')
                return
            if location.get_child(name).query_exists(None):
                name = free_name(location, name, True)
            try:
                location.get_child(name).make_directory(None)
            except GLib.Error as error:
                self.toast(error.message)
                return
            self.folder.select_files([location.get_child(name)])
        self._name_dialog('New Folder', 'untitled folder', 'Create', done, select_stem=False)

    def _open_in_tabs(self):
        for file in self.folder.selected_files():
            self.new_tab(file, select=False)

    def _open_in_windows(self):
        for file in self.folder.selected_files()[:10]:
            self.app.new_window(file)

    def _open_with(self):
        files = self.folder.selected_files()
        if files:
            Gtk.FileLauncher(file=files[0], always_ask=True).launch(self, None, self._launched)

    def _open_folder_with(self):
        if self.folder and self.folder.location:
            Gtk.FileLauncher(file=self.folder.location, always_ask=True).launch(self, None, self._launched)

    def reveal(self):
        """Open Item Location: a found, starred or recent item in its folder"""
        files = self.folder.selected_files()
        if not files:
            return
        file = files[0]
        infos = self.folder.selected_infos()
        target = infos[0].get_attribute_string('standard::target-uri') if infos else None
        if target:  # Recent's items stand for files elsewhere
            file = Gio.File.new_for_uri(target)
        if file.get_parent():
            self.go(file.get_parent())
            self.folder.select_files([file])

    def bookmark(self, file, on):
        """Add to Bookmarks / Remove from Bookmarks (GTK's bookmarks: the sidebar's, the file choosers')"""
        if file is None:
            return
        bookmarks = read_bookmarks()
        uri = file.get_uri()
        if on and all(b[0] != uri for b in bookmarks):
            bookmarks.append((uri, ''))
        elif not on:
            bookmarks = [b for b in bookmarks if b[0] != uri]
        write_bookmarks(bookmarks)
        self.fill_places()
        self._update_actions()

    def remove_bookmark(self, uri):
        write_bookmarks([b for b in read_bookmarks() if b[0] != uri])
        self.fill_places()

    def terminal(self, here=False):
        if here:
            location = self.folder.location
        else:
            files = self.folder.selected_files()
            location = files[0] if files else self.folder.location
        path = location.get_path() if location else None
        if not path:
            self.toast('Only local folders open in the Terminal')
            return
        for program, flag in (('hoeen-terminal', '-w'), ('kgx', '--working-directory'),
                              ('gnome-terminal', '--working-directory')):
            if shutil.which(program):
                Gio.Subprocess.new([program, flag, path], Gio.SubprocessFlags.NONE)
                return
        self.toast('No terminal is installed')

    def show_info(self, files=None):
        if files is None:
            files = self.folder.selected_files() or [self.folder.location]
        for file in files[:5]:
            InfoDialog(file, self.thumbnails).present(self)

    # ---------- .appdata ----------

    def refuse_protected(self, files):
        """True (and why, in a dialog) when some of the files are part of .appdata: the apps' settings and data in the
        home folder don't go, get renamed or move by mistake"""
        kept = [f for f in files if protected(f)]
        if not kept:
            return False
        name = '.appdata' if kept[0].get_uri() == APPDATA_URI else kept[0].get_basename()
        if len(kept) == 1 and kept[0].get_path() == vault_folder():
            body = ('Passwords keeps your password vaults in it. So that it doesn’t go by mistake, Files doesn’t move, '
                    'rename or delete it. A vault inside goes only after Passwords asked.')
        else:
            body = ('It is part of .appdata: the settings and data your apps keep in your home folder, as AppData '
                    'on Windows. So that nothing of it goes by mistake, Files doesn’t move, rename or delete it. What '
                    'is inside can be changed as always.')
        dialog = Adw.AlertDialog(
            heading=f'“{name}” Is Protected' if len(kept) == 1 else f'{len(kept)} Items Are Protected', body=body)
        dialog.add_response('ok', 'OK')
        dialog.present(self)
        return True

    # ---------- Apps ----------

    def _app_menu(self):
        menu = Gio.Menu()
        opening = Gio.Menu()
        opening.append('_Open', 'win.open')
        opening.append('Show _Contents', 'win.show-contents')
        menu.append_section(None, opening)
        removing = Gio.Menu()
        removing.append('_Uninstall…', 'win.uninstall-app')
        menu.append_section(None, removing)
        return menu

    def _selected_app(self):
        infos = self.folder.selected_infos() if self.folder else []
        return infos[0].get_attribute_string('hoeen::app') if len(infos) == 1 else None

    def open_app(self, app_id):
        app = apps.find(app_id)
        if app is not None:
            self._run(app)

    def show_contents(self):
        """an app's own folder: where its program, settings, data and cache are"""
        app_id = self._selected_app()
        if app_id:
            self.go(apps.app_file(app_id))

    def uninstall_app(self):
        """as GNOME Settings' Apps page does it (both through Hardware Hoeen's apps helper): Windows Apps and Steam
        ask first themselves"""
        app_id = self._selected_app()
        if not app_id:
            return
        name = apps.name_of(app_id)

        def known(_places, removable, asks, kind):
            if not removable:
                self.toast(f'“{name}” cannot be uninstalled: it is part of the system or a launcher of your own')
            elif asks:
                apps.uninstall_async(app_id, done)
            else:
                dialog = Adw.AlertDialog(heading=f'Uninstall “{name}”?',
                                         body='It goes to the trash with its launcher.' if kind == 'appimage'
                                         else 'Its settings and data in your home folder stay.')
                dialog.add_response('cancel', 'Cancel')
                dialog.add_response('uninstall', 'Uninstall')
                dialog.set_response_appearance('uninstall', Adw.ResponseAppearance.DESTRUCTIVE)
                dialog.set_close_response('cancel')
                dialog.connect('response', lambda _d, r: r == 'uninstall' and apps.uninstall_async(app_id, done))
                dialog.present(self)

        def done(ok, why):
            if not ok:
                self.toast(f'“{name}” was not uninstalled' + (f': {why.splitlines()[-1]}' if why else ''))
        apps.places_async(app_id, known)

    def toast(self, text, timeout=4):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=timeout))


class InfoDialog(Adw.Dialog):
    """Properties: the item's icon or thumbnail, name, kind, size (folders: counted in a thread), where, dates, and the
    app it opens with"""

    def __init__(self, file, thumbnails):
        super().__init__(content_width=380)
        try:
            info = file.query_info('*', Gio.FileQueryInfoFlags.NONE, None)
        except GLib.Error as error:
            info = None
            self.set_title('Properties')
            self.set_child(Adw.StatusPage(title='No Information', description=error.message))
            return
        self.set_title(f'{info.get_display_name()} Info')
        image = Gtk.Image(pixel_size=96, margin_top=6)
        texture = thumbnails.get(file, info, lambda t: t and image.set_from_paintable(t))
        if texture:
            image.set_from_paintable(texture)
        else:
            image.set_from_gicon(info.get_icon() or Gio.ThemedIcon.new('text-x-generic'))
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_start=18, margin_end=18,
                       margin_bottom=18)
        page.append(image)
        page.append(Gtk.Label(label=info.get_display_name(), css_classes=['title-3'], wrap=True,
                              justify=Gtk.Justification.CENTER, selectable=True))
        page.append(Gtk.Label(label=kind_of(info), css_classes=['dim-label']))
        group = Adw.PreferencesGroup(margin_top=10)
        self.size_row = Adw.ActionRow(title='Size', subtitle_selectable=True)
        folder = info.get_file_type() == Gio.FileType.DIRECTORY
        self.size_row.set_subtitle('Counting…' if folder else
                                   f'{GLib.format_size(info.get_size())} ({info.get_size():,} bytes)')
        group.add(self.size_row)
        parent = file.get_parent()
        rows = [('Where', display_path(parent) if parent else '—')]
        for attribute, label in (('time::created', 'Created'), ('time::modified', 'Modified'),
                                 ('time::access', 'Opened')):
            if info.has_attribute(attribute):
                stamp = GLib.DateTime.new_from_unix_local(info.get_attribute_uint64(attribute))
                rows.append((label, stamp.format('%-d %B %Y at %H:%M')))
        content = info.get_content_type()
        if content and not folder:
            app = Gio.AppInfo.get_default_for_type(content, False)
            rows.append(('Opens With', app.get_display_name() if app else 'No app'))
        mode = info.get_attribute_uint32('unix::mode') if info.has_attribute('unix::mode') else None
        if mode is not None:
            rights = info.get_attribute_boolean('access::can-write')
            rows.append(('You Can', 'Read and Write' if rights else 'Only Read'))
        for title, value in rows:
            group.add(Adw.ActionRow(title=title, subtitle=value, subtitle_selectable=True))
        page.append(group)
        view = Adw.ToolbarView(content=Gtk.ScrolledWindow(child=page, propagate_natural_height=True,
                                                          hscrollbar_policy=Gtk.PolicyType.NEVER))
        view.add_top_bar(Adw.HeaderBar())
        self.set_child(view)
        if folder:
            threading.Thread(target=self._count, args=(file,), daemon=True).start()

    def _count(self, file):
        total, items, stack = 0, 0, [file]
        while stack:
            folder = stack.pop()
            try:
                children = folder.enumerate_children('standard::name,standard::type,standard::size',
                                                     Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, None)
            except GLib.Error:
                continue
            for child in children:
                items += 1
                if child.get_file_type() == Gio.FileType.DIRECTORY:
                    stack.append(folder.get_child(child.get_name()))
                else:
                    total += child.get_size()
        GLib.idle_add(self.size_row.set_subtitle, f'{GLib.format_size(total)} in {items:,} items')


class FilesApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.thumbnails = None
        self.expand_first = None
        self.empty_first = False
        self.fm_owner = 0
        self.fm_object = 0

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, 'style.css'))
        # as an app's stylesheet, as Nautilus': the theme's rules for the same widgets win, as they do in Nautilus
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        # except the selection box: the desktop's (above the theme's blue one)
        band = Gtk.CssProvider()
        band.load_from_string(RUBBERBAND_CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), band,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        self.thumbnails = Thumbnails()
        self.starred = Starred()
        self.starred.connect('changed', lambda *_: self._starred_changed())
        # Nautilus' settings (its view, icon sizes, hidden files, sorting) and GTK's folders first: shared with them
        self.preferences = settings('org.gnome.nautilus.preferences')
        self.icon_view = settings('org.gnome.nautilus.icon-view')
        self.list_view = settings('org.gnome.nautilus.list-view')
        self.chooser = settings('org.gtk.gtk4.Settings.FileChooser')
        self._folders_first = self.chooser.get_boolean('sort-directories-first') if self.chooser else False
        if self.chooser:
            self.chooser.connect('changed::sort-directories-first', lambda *_: self._folders_first_changed())
        about = Gio.SimpleAction.new('about', None)
        about.connect('activate', lambda *_: Adw.AboutDialog(
            application_name='Files', application_icon='org.gnome.Nautilus', version='1.0',
            comments='A file manager laid out as GNOME’s Files, for the Hoeen desktop',
            license_type=Gtk.License.GPL_3_0, developer_name='Hoeen').present(self.get_active_window()))
        self.add_action(about)
        empty = Gio.SimpleAction.new('empty-trash', None)
        empty.connect('activate', lambda *_: self.empty_trash())
        self.add_action(empty)
        expand = Gio.SimpleAction.new('expand', GLib.VariantType('as'))
        expand.connect('activate', lambda _a, uris: self.expand([Gio.File.new_for_uri(u) for u in uris.unpack()]))
        self.add_action(expand)
        # Nautilus' keys
        for action, accels in (
                ('win.back', ['<Alt>Left', 'BackSpace']), ('win.forward', ['<Alt>Right']), ('win.up', ['<Alt>Up']),
                ('win.home', ['<Alt>Home']), ('win.new-tab', ['<Control>t']), ('win.close-tab', ['<Control>w']),
                ('win.tab-overview', ['<Shift><Control>o']),
                ('win.new-window', ['<Control>n']), ('win.search', ['<Control>f']),
                ('win.go-to', ['<Control>l', '<Shift><Control>g']), ('win.connect', ['<Control>k']),
                ('win.info', ['<Control>i', '<Alt>Return']), ('win.rename', ['F2']),
                ('win.copy', ['<Control>c']), ('win.cut', ['<Control>x']), ('win.paste', ['<Control>v']),
                ('win.trash', ['Delete']), ('win.delete', ['<Shift>Delete']), ('win.select-all', ['<Control>a']),
                ('win.new-folder', ['<Shift><Control>n']), ('win.hidden', ['<Control>h']),
                ('win.view::list', ['<Control>1']), ('win.view::grid', ['<Control>2']),
                ('win.zoom-in', ['<Control>plus', '<Control>equal', '<Control>KP_Add']),
                ('win.zoom-out', ['<Control>minus', '<Control>KP_Subtract']),
                ('win.zoom-standard', ['<Control>0', '<Control>KP_0']), ('win.reload', ['F5', '<Control>r']),
                ('win.bookmark-folder', ['<Control>d']),
                ('win.copy-path', ['<Control><Alt>c']), ('win.open-with', ['<Control>o'])):
            self.set_accels_for_action(action, accels)

    def folders_first(self):
        """GTK's Sort Folders Before Files, which Nautilus follows"""
        return self._folders_first

    def _folders_first_changed(self):
        self._folders_first = self.chooser.get_boolean('sort-directories-first')
        for window in self.get_windows():
            if isinstance(window, FilesWindow):
                for folder in window.folders():
                    folder.resort()

    def _starred_changed(self):
        """a star set or taken: Starred and the list's stars anew, in every window"""
        for window in self.get_windows():
            if isinstance(window, FilesWindow):
                for folder in window.folders():
                    folder.starred_changed()
                window._update_actions()

    def do_dbus_register(self, connection, object_path):
        """org.freedesktop.FileManager1, so "Show in Folder" in other apps comes here"""
        Adw.Application.do_dbus_register(self, connection, object_path)
        node = Gio.DBusNodeInfo.new_for_xml(FILE_MANAGER_XML)
        try:
            self.fm_object = connection.register_object('/org/freedesktop/FileManager1', node.interfaces[0],
                                                        self._file_manager_call, None, None)
        except GLib.Error:
            return True
        self.fm_owner = Gio.bus_own_name_on_connection(connection, 'org.freedesktop.FileManager1',
                                                       Gio.BusNameOwnerFlags.REPLACE, None, None)
        return True

    def do_dbus_unregister(self, connection, object_path):
        if self.fm_owner:
            Gio.bus_unown_name(self.fm_owner)
            self.fm_owner = 0
        if self.fm_object:
            connection.unregister_object(self.fm_object)
            self.fm_object = 0
        Adw.Application.do_dbus_unregister(self, connection, object_path)

    def _file_manager_call(self, _bus, _sender, _path, _interface, method, args, invocation):
        uris, _startup = args.unpack()
        files = [Gio.File.new_for_uri(uri) for uri in uris]
        if method == 'ShowFolders':
            for file in files:
                self.new_window(file)
        elif method in ('ShowItems', 'ShowItemProperties'):
            by_parent = {}
            for file in files:
                parent = file.get_parent() or file
                by_parent.setdefault(parent.get_uri(), (parent, []))[1].append(file)
            for parent, children in by_parent.values():
                window = self.new_window(parent)
                window.folder.select_files(children)
                if method == 'ShowItemProperties':
                    window.show_info(children)
        invocation.return_value(None)

    def new_window(self, location=None):
        window = FilesWindow(self, location)
        window.present()
        return window

    def empty_trash(self):
        """Empty Trash from elsewhere (the dock's Trash): asked in a window of the Trash"""
        window = self.new_window(Gio.File.new_for_uri('trash:///'))
        window.empty_trash()

    def do_activate(self):
        if self.empty_first:
            self.empty_first = False
            self.empty_trash()
            return
        if self.expand_first:  # started to expand archives: their window, not one more of the home folder
            files, self.expand_first = self.expand_first, None
            self.expand(files)
            return
        self.new_window()

    def expand(self, files):
        """archives opened from elsewhere (the desktop, other apps): expanded in a window of their folder"""
        if files:
            window = self.new_window(files[0].get_parent())
            window.expand(files)

    def do_open(self, files, _n, _hint):
        window = None
        for file in files:
            kind = file.query_file_type(Gio.FileQueryInfoFlags.NONE, None)
            target = file if kind == Gio.FileType.DIRECTORY else file.get_parent()
            if window is None:
                window = self.new_window(target)
            else:
                window.new_tab(target)
            if kind != Gio.FileType.DIRECTORY:
                window.folder.select_files([file])


def main(argv=None):
    argv = argv or sys.argv
    app = FilesApp()
    if len(argv) > 1 and argv[1] == '--expand':  # Archive Utility (data/…Files.Archives.desktop)
        uris = GLib.Variant('as', [Gio.File.new_for_commandline_arg(arg).get_uri() for arg in argv[2:]])
        app.register(None)
        if app.get_is_remote():
            app.activate_action('expand', uris)
            app.get_dbus_connection().flush_sync(None)
            return 0
        app.expand_first = [Gio.File.new_for_uri(uri) for uri in uris.unpack()]
        return app.run([argv[0]])
    if len(argv) > 1 and argv[1] == '--empty-trash':  # the dock's Trash
        app.register(None)
        if app.get_is_remote():
            app.activate_action('empty-trash', None)
            app.get_dbus_connection().flush_sync(None)
            return 0
        app.empty_first = True
        return app.run([argv[0]])
    return app.run(argv)

