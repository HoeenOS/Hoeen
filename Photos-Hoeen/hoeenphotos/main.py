"""Photos Hoeen: the pictures and videos of the Pictures folder like macOS's Photos, in the MacTahoe look.

The library is the Pictures folder as it is (nothing copied, nothing indexed in the background), in the order the
pictures were taken: All Photos, Favorites, Videos, Screenshots and albums of your own in the sidebar, the grid of
thumbnails in three sizes, the month and year of what is shown at its top. A picture opens large: ← → step, the heart
makes it a favourite, i shows its details, it goes into an album, Mark Up and Preview open it there, Delete moves it to
the trash. Select (or Ctrl and Shift with a click) chooses several at once. Phones, cameras and memory cards appear in
the sidebar while connected: their pictures and videos are imported into Pictures/Imports.
"""

import os
import shutil
import subprocess
import threading
import time

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('Gly', '2')
gi.require_version('GlyGtk4', '2')
from gi.repository import Adw, Gdk, Gio, GLib, Gly, GlyGtk4, GObject, Gtk, Pango  # noqa: E402

from . import importer  # noqa: E402
from .library import Dates, Photo, Store, Thumbnails, pictures_folder, scan, screenshots_folder  # noqa: E402

APP_ID = 'io.github.rettungsreifen.Photos'
HERE = os.path.dirname(os.path.abspath(__file__))
SIZES = (110, 165, 240)         # the grid's tile sizes (Ctrl + / −)
SPACING = 3
RESCAN_AFTER = 30               # seconds away before the library is looked at again
VIEWS = (('all', 'All Photos', 'image-x-generic-symbolic'), ('favorites', 'Favorites', 'emblem-favorite-symbolic'),
         ('videos', 'Videos', 'video-x-generic-symbolic'), ('screenshots', 'Screenshots', 'screenshot-recorded-symbolic'))


def when(taken, with_time=True):
    moment = time.localtime(taken)
    return time.strftime('%-d %B %Y, %H:%M' if with_time else '%-d %B %Y', moment)


def launch(argv):
    try:
        subprocess.Popen(argv, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


# ---------- the grid's tiles ----------

class Tile(Gtk.Overlay):
    def __init__(self, window):
        super().__init__(css_classes=['photo-tile'], overflow=Gtk.Overflow.HIDDEN)
        self.window = window
        self.photo = None
        self.picture = Gtk.Picture(content_fit=Gtk.ContentFit.COVER, can_shrink=True)
        self.set_child(self.picture)
        self.heart = Gtk.Image(icon_name='emblem-favorite-symbolic', css_classes=['photo-heart'],
                               halign=Gtk.Align.START, valign=Gtk.Align.END, visible=False)
        self.add_overlay(self.heart)
        self.video = Gtk.Image(icon_name='media-playback-start-symbolic', css_classes=['photo-video'],
                               halign=Gtk.Align.END, valign=Gtk.Align.END, visible=False)
        self.add_overlay(self.video)
        self.resize(window.tile)

    def resize(self, size):
        self.set_size_request(size, size)

    def bind(self, photo):
        self.photo = photo
        self.heart.set_visible(photo.favorite)
        self._favorite_id = photo.connect('notify::favorite', lambda p, _s: self.heart.set_visible(p.favorite))
        self.video.set_visible(photo.video)
        texture = self.window.thumbnails.get(photo, lambda t, p=photo: self._arrived(p, t))
        self.picture.set_paintable(texture)
        self.picture.set_tooltip_text(os.path.basename(photo.path))

    def unbind(self):
        if self.photo is not None:
            self.photo.disconnect(self._favorite_id)
        self.photo = None
        self.picture.set_paintable(None)

    def _arrived(self, photo, texture):
        if self.photo is photo:
            self.picture.set_paintable(texture)


class ImportTile(Tile):
    """an item on a device: its thumbnail, and a tick when it was imported already"""

    def bind(self, entry):
        self.photo = entry
        self.video.set_visible(entry.item.video)
        self.heart.set_from_icon_name('object-select-symbolic')
        self.heart.set_visible(entry.imported)
        self._favorite_id = entry.connect('notify::imported', lambda e, _s: self.heart.set_visible(e.imported))
        texture = None
        if entry.item.path:
            texture = self.window.thumbnails.get(entry, lambda t, e=entry: self._arrived(e, t))
        self.picture.set_paintable(texture)
        self.picture.set_tooltip_text(entry.item.name)


class ImportEntry(GObject.Object):
    __gtype_name__ = 'HoeenImportEntry'

    imported = GObject.Property(type=bool, default=False)

    def __init__(self, item, imported):
        super().__init__()
        self.item = item
        self.imported = imported
        self.path = item.path

    @property
    def uri(self):
        return GLib.filename_to_uri(self.path, None)


# ---------- the window ----------

class PhotosWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Photos', default_width=1180, default_height=780)
        self.app = app
        self.store = Store()
        self.thumbnails = Thumbnails()
        self.tile = SIZES[1]
        self.tiles = set()
        self.view = 'all'
        self.photos = Gio.ListStore(item_type=Photo)
        self.scanning = False
        self.left_at = None
        self._album_paths = set()
        self._paths_for_album = list

        # the sidebar: the library's views, the albums, the devices
        self.sidebar = Gtk.ListBox(css_classes=['navigation-sidebar'], selection_mode=Gtk.SelectionMode.SINGLE)
        self.sidebar.set_header_func(self._sidebar_header)
        self.sidebar.connect('row-selected', self._row_selected)
        sidebar_page = Adw.ToolbarView()
        sidebar_header = Adw.HeaderBar()
        new_album = Gtk.Button(icon_name='list-add-symbolic', tooltip_text='New Album')
        new_album.connect('clicked', lambda *_: self.ask_album_name())
        sidebar_header.pack_end(new_album)
        sidebar_page.add_top_bar(sidebar_header)
        sidebar_page.set_content(Gtk.ScrolledWindow(child=self.sidebar, hscrollbar_policy=Gtk.PolicyType.NEVER))

        # the grid
        self.filter = Gtk.CustomFilter.new(self._shown)
        self.filtered = Gtk.FilterListModel(model=self.photos, filter=self.filter)
        self.selection = Gtk.MultiSelection(model=self.filtered)
        factory = Gtk.SignalListItemFactory()
        factory.connect('setup', self._setup_tile)
        factory.connect('bind', lambda _f, item: item.get_child().bind(item.get_item()))
        factory.connect('unbind', lambda _f, item: item.get_child().unbind())
        factory.connect('teardown', lambda _f, item: self.tiles.discard(item.get_child()))
        self.grid = Gtk.GridView(model=self.selection, factory=factory, max_columns=40, min_columns=1,
                                 single_click_activate=True, css_classes=['photo-grid'])
        self.grid.connect('activate', lambda _g, position: self._activated(position))
        self.scroller = Gtk.ScrolledWindow(child=self.grid, vexpand=True)
        self.scroller.get_vadjustment().connect('value-changed', lambda *_: self._show_date())
        self.date_label = Gtk.Label(css_classes=['photo-date'], halign=Gtk.Align.START, valign=Gtk.Align.START,
                                    can_target=False, visible=False)
        grid_overlay = Gtk.Overlay(child=self.scroller)
        grid_overlay.add_overlay(self.date_label)
        self.empty = Adw.StatusPage(icon_name='image-x-generic-symbolic', title='No Photos',
                                    description='Pictures and videos in your Pictures folder show up here; a phone '
                                                'or camera connected can be imported from the sidebar.')
        self.grid_stack = Gtk.Stack()
        self.grid_stack.add_named(grid_overlay, 'grid')
        self.grid_stack.add_named(self.empty, 'empty')

        grid_header = Adw.HeaderBar()
        self.grid_title = Adw.WindowTitle(title='All Photos')
        grid_header.set_title_widget(self.grid_title)
        zoom = Gtk.Box(css_classes=['linked'])
        for icon, step, tip in (('zoom-out-symbolic', -1, 'Smaller (Ctrl+−)'), ('zoom-in-symbolic', 1, 'Larger (Ctrl++)')):
            button = Gtk.Button(icon_name=icon, tooltip_text=tip)
            button.connect('clicked', lambda _b, s=step: self.zoom(s))
            zoom.append(button)
        self.select_button = Gtk.ToggleButton(icon_name='selection-mode-symbolic', tooltip_text='Select')
        self.select_button.connect('toggled', lambda *_: self._selecting())
        grid_header.pack_end(self.select_button)
        grid_header.pack_end(zoom)

        # choosing several: what to do with them
        self.chosen_label = Gtk.Label(label='', css_classes=['dim-label'])
        self.selection_bar = Gtk.ActionBar(revealed=False)
        self.selection_bar.set_center_widget(self.chosen_label)
        self.album_menu_button = Gtk.MenuButton(label='Add to Album', direction=Gtk.ArrowType.UP)
        self.selection_bar.pack_start(self.album_menu_button)
        share_chosen = Gtk.Button(icon_name='hoeen-airshare-symbolic', tooltip_text='Share with Air Share',
                                  visible=bool(shutil.which('hoeen-airshare-send')))
        share_chosen.connect('clicked', lambda *_: self.share(self.chosen()))
        self.selection_bar.pack_end(share_chosen)
        favorite_chosen = Gtk.Button(label='Favorite')
        favorite_chosen.connect('clicked', lambda *_: self.set_favorite(self.chosen(), True))
        self.selection_bar.pack_start(favorite_chosen)
        self.remove_chosen = Gtk.Button(label='Remove from Album', visible=False)
        self.remove_chosen.connect('clicked', lambda *_: self.remove_from_album(self.chosen()))
        self.selection_bar.pack_end(self.remove_chosen)
        trash_chosen = Gtk.Button(icon_name='user-trash-symbolic', tooltip_text='Move to Trash')
        trash_chosen.connect('clicked', lambda *_: self.trash(self.chosen()))
        self.selection_bar.pack_end(trash_chosen)
        self.selection.connect('selection-changed', lambda *_: self._update_selection_bar())

        grid_page_view = Adw.ToolbarView()
        grid_page_view.add_top_bar(grid_header)
        grid_page_view.set_content(self.grid_stack)
        grid_page_view.add_bottom_bar(self.selection_bar)
        self.grid_page = Adw.NavigationPage(child=grid_page_view, title='Photos', tag='grid')

        # importing from a device
        self.import_page = self._import_page()

        self.content = Adw.NavigationView()
        self.content.add(self.grid_page)
        self.toasts = Adw.ToastOverlay(child=self.content)

        split = Adw.NavigationSplitView(sidebar=Adw.NavigationPage(child=sidebar_page, title='Photos'),
                                        content=Adw.NavigationPage(child=self.toasts, title='Library'),
                                        min_sidebar_width=200, max_sidebar_width=260)
        self.set_content(split)

        keys = Gtk.ShortcutController(scope=Gtk.ShortcutScope.MANAGED)
        for trigger, callback in (('<Control>plus', lambda: self.zoom(1)), ('<Control>equal', lambda: self.zoom(1)),
                                  ('<Control>minus', lambda: self.zoom(-1)),
                                  ('<Control>a', self._select_all), ('Escape', self._escape)):
            keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string(trigger),
                                           action=Gtk.CallbackAction.new(lambda *_a, c=callback: c() or True)))
        self.add_controller(keys)

        self.devices = importer.Devices(self._fill_sidebar)
        self._fill_sidebar()
        self.connect('notify::is-active', lambda *_: self._active_changed())
        self.rescan()

    # ---------- the library ----------

    def rescan(self):
        if self.scanning:
            return
        self.scanning = True
        root = pictures_folder()

        def work():
            found = scan(root, Dates())
            GLib.idle_add(self._scanned, found)
        threading.Thread(target=work, daemon=True).start()

    def _scanned(self, found):
        self.scanning = False
        known = {photo.path: photo for photo in self.photos}
        photos = []
        for path, taken, size, video in found:
            photo = known.get(path)
            if photo is None or photo.taken != taken or photo.size != size:
                photo = Photo(path, taken, size, video)
            photo.favorite = path in self.store.favorites
            photos.append(photo)
        unchanged = len(photos) == len(known) and all(photo.path in known and known[photo.path] is photo
                                                      for photo in photos)
        if not unchanged:
            first = self.photos.get_n_items() == 0
            self.photos.splice(0, self.photos.get_n_items(), photos)
            if first:
                GLib.idle_add(self._scroll_to_newest)
        self._update_empty()
        return GLib.SOURCE_REMOVE

    def _active_changed(self):
        if self.is_active():
            if self.left_at and time.monotonic() - self.left_at > RESCAN_AFTER:
                self.rescan()
        else:
            self.left_at = time.monotonic()

    def _shown(self, photo):
        view = self.view
        if view == 'all':
            return True
        if view == 'favorites':
            return photo.favorite
        if view == 'videos':
            return photo.video
        if view == 'screenshots':
            return os.path.dirname(photo.path) == screenshots_folder()
        if view.startswith('album:'):
            album = self.store.album(view[6:])
            return bool(album) and photo.path in self._album_paths
        return False

    def show_view(self, view):
        self.view = view
        if view.startswith('album:'):
            album = self.store.album(view[6:])
            self._album_paths = set(album['items']) if album else set()
            title = view[6:]
        else:
            title = dict((key, name) for key, name, _icon in VIEWS).get(view, 'Photos')
        self.grid_title.set_title(title)
        self.remove_chosen.set_visible(view.startswith('album:'))
        self.selection.unselect_all()
        self.filter.changed(Gtk.FilterChange.DIFFERENT)
        self._update_empty()
        if self.content.get_visible_page() is not self.grid_page:
            self.content.pop_to_tag('grid')
        GLib.idle_add(self._scroll_to_newest)

    def _update_empty(self):
        count = self.filtered.get_n_items()
        self.grid_stack.set_visible_child_name('grid' if count else 'empty')
        if self.view == 'all':
            self.empty.set_title('No Photos')
        elif self.view == 'favorites':
            self.empty.set_title('No Favorites')
            self.empty.set_description('Click the heart of a picture to make it a favourite.')
        else:
            self.empty.set_title('Nothing Here Yet')
            self.empty.set_description('')
        subtitle = f'{count} item' + ('' if count == 1 else 's')
        self.grid_title.set_subtitle(subtitle if count else '')

    # the newest are at the bottom, as in macOS's Photos: shown first
    def _scroll_to_newest(self):
        count = self.filtered.get_n_items()
        if count:
            self.grid.scroll_to(count - 1, Gtk.ListScrollFlags.NONE, None)
        return GLib.SOURCE_REMOVE

    def _setup_tile(self, _factory, item):
        tile = Tile(self)
        self.tiles.add(tile)
        item.set_child(tile)

    def zoom(self, step):
        index = max(0, min(len(SIZES) - 1, SIZES.index(self.tile) + step))
        self.tile = SIZES[index]
        for tile in self.tiles:
            tile.resize(self.tile)

    def _show_date(self):
        """the month and year of the first row shown, at the top of the grid while scrolling"""
        count = self.filtered.get_n_items()
        if not count:
            return
        width = max(1, self.grid.get_width())
        columns = max(1, width // (self.tile + SPACING * 2))
        row = int(self.scroller.get_vadjustment().get_value() // (self.tile + SPACING * 2))
        photo = self.filtered.get_item(min(count - 1, row * columns))
        if photo:
            self.date_label.set_label(time.strftime('%B %Y', time.localtime(photo.taken)))
            self.date_label.set_visible(True)
            if getattr(self, '_date_timeout', 0):
                GLib.source_remove(self._date_timeout)
            self._date_timeout = GLib.timeout_add(1500, self._hide_date)

    def _hide_date(self):
        self._date_timeout = 0
        self.date_label.set_visible(False)
        return GLib.SOURCE_REMOVE

    # ---------- the sidebar ----------

    def _fill_sidebar(self):
        selected = getattr(self.sidebar.get_selected_row(), 'view', None) or self.view
        while (row := self.sidebar.get_row_at_index(0)) is not None:
            if row.popover:
                row.popover.unparent()
            self.sidebar.remove(row)
        for key, name, icon in VIEWS:
            self._sidebar_row(key, name, icon, 'Library')
        for album in self.store.albums:
            self._sidebar_row(f'album:{album["name"]}', album['name'], 'folder-pictures-symbolic', 'Albums')
        for device in self.devices.devices:
            row = self._sidebar_row(f'device:{device.id}', device.name, None, 'Import', gicon=device.icon)
            row.device = device
        for index in range(1000):
            row = self.sidebar.get_row_at_index(index)
            if row is None:
                break
            if row.view == selected:
                self.sidebar.select_row(row)
                break
        else:
            self.sidebar.select_row(self.sidebar.get_row_at_index(0))

    def _sidebar_row(self, view, name, icon, section, gicon=None):
        box = Gtk.Box(spacing=10)
        image = Gtk.Image(gicon=gicon) if gicon else Gtk.Image(icon_name=icon)
        box.append(image)
        box.append(Gtk.Label(label=name, xalign=0, ellipsize=Pango.EllipsizeMode.END, hexpand=True))
        row = Gtk.ListBoxRow(child=box)
        row.view, row.section, row.device, row.popover = view, section, None, None
        if view.startswith('album:'):
            menu = Gio.Menu()
            menu.append('Rename…', f'win.rename-album::{view[6:]}')
            menu.append('Delete Album', f'win.delete-album::{view[6:]}')
            popover = Gtk.PopoverMenu(menu_model=menu, has_arrow=False)
            popover.set_parent(row)
            row.popover = popover
            click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
            click.connect('pressed', lambda *_a, p=popover: p.popup())
            row.add_controller(click)
        self.sidebar.append(row)
        return row

    def _sidebar_header(self, row, before):
        if before is None or before.section != row.section:
            if row.section == 'Library':
                row.set_header(None)
                return
            row.set_header(Gtk.Label(label=row.section, xalign=0, css_classes=['heading', 'sidebar-heading']))
        else:
            row.set_header(None)

    def _row_selected(self, _box, row):
        if row is None:
            return
        if row.device:
            self.open_device(row.device)
        elif row.view != self.view or self.content.get_visible_page() is not self.grid_page:
            self.show_view(row.view)

    # ---------- albums ----------

    def ask_album_name(self, then=None, rename=None):
        dialog = Adw.AlertDialog(heading='Rename Album' if rename else 'New Album')
        entry = Gtk.Entry(text=rename or '', placeholder_text='Album Name', activates_default=True)
        dialog.set_extra_child(entry)
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('ok', 'Rename' if rename else 'Create')
        dialog.set_response_appearance('ok', Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response('ok')
        dialog.set_close_response('cancel')

        def answered(dialog, result):
            if dialog.choose_finish(result) != 'ok':
                return
            if rename:
                self.store.rename_album(rename, entry.get_text())
                if self.view == f'album:{rename}':
                    self.view = f'album:{entry.get_text().strip()}'
                self._fill_sidebar()
                return
            name = self.store.new_album(entry.get_text())
            self._fill_sidebar()
            if then:
                then(name)
        dialog.choose(self, None, answered)

    def album_menu(self, paths_getter):
        """a menu: the albums to add to, and a new one"""
        menu = Gio.Menu()
        section = Gio.Menu()
        for album in self.store.albums:
            section.append(album['name'], f'win.add-to-album::{album["name"]}')
        menu.append_section(None, section)
        menu.append('New Album…', 'win.add-to-new-album')
        self._paths_for_album = paths_getter
        return menu

    def add_to_album(self, name, paths):
        if not paths:
            return
        self.store.add_to_album(name, paths)
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(
            f'{len(paths)} added to “{name}”' if len(paths) > 1 else f'Added to “{name}”')))
        if self.view == f'album:{name}':
            self.show_view(self.view)

    def remove_from_album(self, photos):
        if self.view.startswith('album:') and photos:
            self.store.remove_from_album(self.view[6:], [photo.path for photo in photos])
            self.show_view(self.view)

    # ---------- favourites, the trash, choosing several ----------

    def set_favorite(self, photos, on):
        for photo in photos:
            photo.favorite = on
            if on:
                self.store.favorites.add(photo.path)
            else:
                self.store.favorites.discard(photo.path)
        self.store.save()
        if self.view == 'favorites':
            self.filter.changed(Gtk.FilterChange.DIFFERENT)
            self._update_empty()

    def trash(self, photos):
        gone = []
        for photo in photos:
            try:
                photo.file.trash(None)
                gone.append(photo.path)
            except GLib.Error as error:
                self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(error.message)))
        if not gone:
            return
        self.store.forget(gone)
        gone_set = set(gone)
        for index in reversed(range(self.photos.get_n_items())):
            if self.photos.get_item(index).path in gone_set:
                self.photos.remove(index)
        self._update_empty()
        self.toasts.add_toast(Adw.Toast(title=f'{len(gone)} moved to the trash' if len(gone) > 1
                                        else 'Moved to the trash'))

    def share(self, photos):
        paths = [photo.path for photo in photos]
        if paths and not launch(['hoeen-airshare-send', *paths]):
            self.toasts.add_toast(Adw.Toast(title='Air Share is not installed'))

    def chosen(self):
        bitset = self.selection.get_selection()
        return [self.filtered.get_item(bitset.get_nth(index)) for index in range(bitset.get_size())]

    def _selecting(self):
        on = self.select_button.get_active()
        self.grid.set_single_click_activate(not on)
        self.grid.set_enable_rubberband(on)
        if not on:
            self.selection.unselect_all()
        self._update_selection_bar()

    def _update_selection_bar(self):
        count = self.selection.get_selection().get_size()
        self.selection_bar.set_revealed(self.select_button.get_active() or count > 1)
        self.chosen_label.set_label(f'{count} chosen' if count else 'Choose pictures')
        self.album_menu_button.set_menu_model(self.album_menu(lambda: [photo.path for photo in self.chosen()]))

    def _select_all(self):
        if self.content.get_visible_page() is self.grid_page:
            self.select_button.set_active(True)
            self.selection.select_all()

    def _escape(self):
        if self.content.get_visible_page() is not self.grid_page:
            self.content.pop()
        elif self.select_button.get_active():
            self.select_button.set_active(False)

    def _activated(self, position):
        if self.select_button.get_active():
            return
        self.open_viewer(position)

    # ---------- one picture ----------

    def open_viewer(self, position):
        page = ViewerPage(self, position)
        self.content.push(page)

    # ---------- importing ----------

    def _import_page(self):
        self.import_entries = Gio.ListStore(item_type=ImportEntry)
        self.import_selection = Gtk.MultiSelection(model=self.import_entries)
        factory = Gtk.SignalListItemFactory()
        factory.connect('setup', lambda _f, item: item.set_child(ImportTile(self)))
        factory.connect('bind', lambda _f, item: item.get_child().bind(item.get_item()))
        factory.connect('unbind', lambda _f, item: item.get_child().unbind())
        grid = Gtk.GridView(model=self.import_selection, factory=factory, max_columns=40, enable_rubberband=True,
                            css_classes=['photo-grid'])
        self.import_title = Adw.WindowTitle(title='Import')
        header = Adw.HeaderBar(show_back_button=False)
        header.set_title_widget(self.import_title)
        self.import_selected = Gtk.Button(label='Import Selected')
        self.import_selected.connect('clicked', lambda *_: self.start_import(selected=True))
        self.import_all = Gtk.Button(label='Import All New Items', css_classes=['suggested-action'])
        self.import_all.connect('clicked', lambda *_: self.start_import(selected=False))
        header.pack_end(self.import_all)
        header.pack_end(self.import_selected)
        self.import_progress = Gtk.ProgressBar(show_text=True, visible=False, css_classes=['osd'])
        self.import_stack = Gtk.Stack()
        self.import_stack.add_named(Gtk.ScrolledWindow(child=grid, vexpand=True), 'grid')
        self.import_stack.add_named(Adw.Spinner(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER), 'loading')
        self.import_stack.add_named(Adw.StatusPage(icon_name='camera-photo-symbolic', title='No Pictures',
                                                   description='There are no pictures or videos on it.'), 'empty')
        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.set_content(self.import_stack)
        bottom = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_start=12, margin_end=12, margin_bottom=8)
        bottom.append(self.import_progress)
        view.add_bottom_bar(bottom)
        self.importing = None
        return Adw.NavigationPage(child=view, title='Import', tag='import')

    def open_device(self, device):
        self.import_device = device
        self.import_title.set_title(device.name)
        self.import_title.set_subtitle('Looking for pictures…')
        self.import_entries.remove_all()
        self.import_stack.set_visible_child_name('loading')
        if self.content.get_visible_page() is not self.import_page:
            self.content.pop_to_tag('grid')
            self.content.push(self.import_page)

        def listed(items):
            if self.import_device is not device:
                return
            entries = [ImportEntry(item, item.key in self.store.imported) for item in items]
            self.import_entries.splice(0, 0, entries)
            new = sum(1 for entry in entries if not entry.imported)
            self.import_title.set_subtitle(f'{len(entries)} items, {new} new')
            self.import_all.set_sensitive(new > 0)
            self.import_stack.set_visible_child_name('grid' if entries else 'empty')
        importer.list_items(device, listed)

    def start_import(self, selected):
        if self.importing:
            self.importing.cancel()
            return
        if selected:
            bitset = self.import_selection.get_selection()
            entries = [self.import_entries.get_item(bitset.get_nth(i)) for i in range(bitset.get_size())]
        else:
            entries = [entry for entry in self.import_entries if not entry.imported]
        if not entries:
            self.toasts.add_toast(Adw.Toast(title='Nothing to import'))
            return
        by_key = {entry.item.key: entry for entry in entries}
        self.import_progress.set_visible(True)
        self.import_progress.set_fraction(0)
        self.import_all.set_label('Stop')

        def progress(done, total):
            self.import_progress.set_fraction(done / total)
            self.import_progress.set_text(f'{done} of {total}')
            entry = by_key.get(entries[done - 1].item.key)
            if entry:
                entry.imported = True
            return GLib.SOURCE_REMOVE

        def finished(copied, problems):
            self.importing = None
            self.store.save()
            self.import_progress.set_visible(False)
            self.import_all.set_label('Import All New Items')
            new = sum(1 for entry in self.import_entries if not entry.imported)
            self.import_all.set_sensitive(new > 0)
            self.import_title.set_subtitle(f'{self.import_entries.get_n_items()} items, {new} new')
            text = f'{len(copied)} imported into Pictures › Imports'
            if problems:
                text += f', {len(problems)} could not be copied'
            self.toasts.add_toast(Adw.Toast(title=text))
            self.rescan()
            return GLib.SOURCE_REMOVE
        self.importing = importer.Importer([entry.item for entry in entries], self.store, progress, finished)


# ---------- one picture, large ----------

class ViewerPage(Adw.NavigationPage):
    def __init__(self, window, position):
        super().__init__(title='Photo', tag='viewer')
        self.window = window
        self.model = window.filtered
        self.position = position
        self.loader_serial = 0

        self.picture = Gtk.Picture(content_fit=Gtk.ContentFit.CONTAIN, can_shrink=True, hexpand=True, vexpand=True,
                                   css_classes=['photo-viewer'])
        self.play = Gtk.Button(icon_name='media-playback-start-symbolic', css_classes=['osd', 'circular', 'photo-play'],
                               halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, visible=False,
                               tooltip_text='Play in Player')
        self.play.connect('clicked', lambda *_: self.open_with('hoeen-player'))
        overlay = Gtk.Overlay(child=self.picture)
        overlay.add_overlay(self.play)
        for icon, step, align in (('go-previous-symbolic', -1, Gtk.Align.START), ('go-next-symbolic', 1, Gtk.Align.END)):
            button = Gtk.Button(icon_name=icon, css_classes=['osd', 'circular', 'photo-step'], halign=align,
                                valign=Gtk.Align.CENTER, margin_start=12, margin_end=12)
            button.connect('clicked', lambda _b, s=step: self.step(s))
            overlay.add_overlay(button)

        # the details at the side
        self.details = Adw.PreferencesPage(width_request=280)
        self.details_group = Adw.PreferencesGroup(title='Details')
        self.details.add(self.details_group)
        self.detail_rows = []
        self.split = Adw.OverlaySplitView(content=overlay, sidebar=self.details, sidebar_position=Gtk.PackType.END,
                                          show_sidebar=False, collapsed=True)

        header = Adw.HeaderBar()
        self.title = Adw.WindowTitle()
        header.set_title_widget(self.title)
        self.heart = Gtk.ToggleButton(icon_name='emblem-favorite-symbolic', tooltip_text='Favorite (F)')
        self.heart.connect('toggled', lambda b: self.photo and b.get_active() != self.photo.favorite and
                           self.window.set_favorite([self.photo], b.get_active()))
        info = Gtk.ToggleButton(icon_name='help-about-symbolic', tooltip_text='Details (I)')
        info.bind_property('active', self.split, 'show-sidebar', GObject.BindingFlags.BIDIRECTIONAL)
        self.info_button = info
        self.album_button = Gtk.MenuButton(icon_name='folder-pictures-symbolic', tooltip_text='Add to Album')
        self.markup_button = Gtk.Button(icon_name='document-edit-symbolic', tooltip_text='Mark Up in Preview')
        self.markup_button.connect('clicked', lambda *_: self.open_with('hoeen-preview', '--markup'))
        preview = Gtk.Button(icon_name='document-open-symbolic', tooltip_text='Open in Preview')
        preview.connect('clicked', lambda *_: self.open_with('hoeen-preview') if not self.photo.video
                        else self.open_with('hoeen-player'))
        trash = Gtk.Button(icon_name='user-trash-symbolic', tooltip_text='Move to Trash (Delete)')
        trash.connect('clicked', lambda *_: self.trash())
        share = Gtk.Button(icon_name='hoeen-airshare-symbolic', tooltip_text='Share with Air Share',
                           visible=bool(shutil.which('hoeen-airshare-send')))
        share.connect('clicked', lambda *_: self.photo and self.window.share([self.photo]))
        for widget in (trash, info, self.heart, self.album_button, share, preview, self.markup_button):
            header.pack_end(widget)
        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.set_content(self.split)
        self.set_child(view)

        keys = Gtk.ShortcutController(scope=Gtk.ShortcutScope.MANAGED)
        for trigger, callback in (('Left', lambda: self.step(-1)), ('Right', lambda: self.step(1)),
                                  ('f', lambda: self.heart.set_active(not self.heart.get_active())),
                                  ('i', lambda: info.set_active(not info.get_active())),
                                  ('Delete', self.trash)):
            keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string(trigger),
                                           action=Gtk.CallbackAction.new(lambda *_a, c=callback: c() or True)))
        self.add_controller(keys)
        self.show()

    @property
    def photo(self):
        return self.model.get_item(self.position) if 0 <= self.position < self.model.get_n_items() else None

    def step(self, delta):
        count = self.model.get_n_items()
        if count:
            self.position = max(0, min(count - 1, self.position + delta))
            self.show()

    def show(self):
        photo = self.photo
        if photo is None:
            self.window.content.pop()
            return
        self.title.set_title(when(photo.taken))
        self.title.set_subtitle(os.path.basename(photo.path))
        self.heart.set_active(photo.favorite)
        self.markup_button.set_visible(not photo.video)
        self.play.set_visible(photo.video)
        self.album_button.set_menu_model(self.window.album_menu(lambda p=photo: [p.path]))
        # the thumbnail at once, the picture itself when loaded
        self.picture.set_paintable(self.window.thumbnails.cache.get(photo.uri))
        self.loader_serial += 1
        serial = self.loader_serial
        if not photo.video:
            loader = Gly.Loader.new(photo.file)

            def loaded(loader, result):
                try:
                    frame = loader.load_finish(result).next_frame()
                    texture = GlyGtk4.frame_get_texture(frame)
                except GLib.Error:
                    return
                if serial == self.loader_serial:
                    self.picture.set_paintable(texture)
                    self._fill_details(photo, texture)
            loader.load_async(None, loaded)
        else:
            self._fill_details(photo, None)

    def _fill_details(self, photo, texture):
        rows = [('Taken', when(photo.taken)), ('Name', os.path.basename(photo.path))]
        if texture:
            rows.append(('Dimensions', f'{texture.get_width()} × {texture.get_height()} pixels'))
        rows.append(('Size', GLib.format_size(photo.size)))
        camera = camera_of(photo.path)
        if camera:
            rows.append(('Camera', camera))
        rows.append(('Folder', os.path.dirname(photo.path)))
        for row in self.detail_rows:
            self.details_group.remove(row)
        self.detail_rows = []
        for title, value in rows:
            row = Adw.ActionRow(title=title, subtitle=GLib.markup_escape_text(value), subtitle_selectable=True)
            row.add_css_class('property')
            self.details_group.add(row)
            self.detail_rows.append(row)

    def open_with(self, program, *options):
        if self.photo and not launch([program, *options, self.photo.path]):
            Gio.AppInfo.launch_default_for_uri(self.photo.uri, None)

    def trash(self):
        photo = self.photo
        if photo:
            self.window.trash([photo])
            if self.model.get_n_items() == 0:
                self.window.content.pop()
            else:
                self.position = min(self.position, self.model.get_n_items() - 1)
                self.show()


def camera_of(path):
    """"Apple iPhone 15" from the picture's EXIF"""
    try:
        gi.require_version('GExiv2', '0.16')
        from gi.repository import GExiv2
        metadata = GExiv2.Metadata.new()
        metadata.open_path(path)
        make = (metadata.try_get_tag_string('Exif.Image.Make') or '').strip()
        model = (metadata.try_get_tag_string('Exif.Image.Model') or '').strip()
    except (ImportError, ValueError, GLib.Error):
        return ''
    if model.lower().startswith(make.lower()):
        return model
    return f'{make} {model}'.strip()


# ---------- the app ----------

class PhotosApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, 'style.css'))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

    def do_activate(self):
        window = self.get_active_window()
        if window is None:
            window = PhotosWindow(self)
            self._actions(window)
        window.present()

    def _actions(self, window):
        def action(name, callback, parameter=None):
            simple = Gio.SimpleAction.new(name, GLib.VariantType.new(parameter) if parameter else None)
            simple.connect('activate', callback)
            window.add_action(simple)

        def add_to(_action, value):
            window.add_to_album(value.get_string(), window._paths_for_album())

        def add_to_new(_action, _value):
            paths = window._paths_for_album()
            window.ask_album_name(then=lambda name: window.add_to_album(name, paths))

        def rename(_action, value):
            window.ask_album_name(rename=value.get_string())

        def delete(_action, value):
            name = value.get_string()
            window.store.delete_album(name)
            if window.view == f'album:{name}':
                window.view = 'all'
                window.show_view('all')
            window._fill_sidebar()
        action('add-to-album', add_to, 's')
        action('add-to-new-album', add_to_new)
        action('rename-album', rename, 's')
        action('delete-album', delete, 's')


def main(argv):
    return PhotosApp().run(argv)
