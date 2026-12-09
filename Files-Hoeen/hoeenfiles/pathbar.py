"""The path bar atop a Files window, as Nautilus has it: on a rounded field the folder shown and the folders it is in
(from Home, a drive, or the system disk), "/" between them, and at its end the folder's menu (⋯). A click beside the
folders, Ctrl+L, or typing "/" or "~" makes it a field with the location to type or copy (a path, ~/…, or an address
such as smb://server/share), with a button to cancel: Tab completes a folder's name, Enter goes there, Escape goes back.
A folder's right-click menu opens it in a new window or tab or shows its properties. While searching, the search field
takes its place."""

import os

from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from .folder import APPDATA_URI, display_path, place_icon, place_name, protected


class PathBar(Gtk.Stack):
    def __init__(self, window, search_entry):
        super().__init__(hexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=100,
                         hhomogeneous=False, valign=Gtk.Align.CENTER)
        self.window = window
        self.location = None

        # the folders, and the folder's menu at the end; a click beside them makes the field
        self.crumbs = Gtk.Box()
        scroller = Gtk.ScrolledWindow(child=self.crumbs, vscrollbar_policy=Gtk.PolicyType.NEVER,
                                      hscrollbar_policy=Gtk.PolicyType.EXTERNAL, hexpand=True)
        # a long path shows its end: the folder itself
        ends = scroller.get_hadjustment()
        ends.connect('changed', lambda a: a.set_value(a.get_upper() - a.get_page_size()))
        self.menu_button = Gtk.MenuButton(icon_name='view-more-symbolic', tooltip_text='Current Folder Menu',
                                          css_classes=['flat'], valign=Gtk.Align.CENTER)
        self.menu_button.set_create_popup_func(lambda button: button.set_menu_model(self.window.folder_menu()))
        # (Nautilus' names: the theme draws it as Nautilus' path bar)
        frame = Gtk.Box(name='NautilusPathBar', css_classes=['nautilus-pathbar'])
        frame.append(scroller)
        frame.append(self.menu_button)
        beside = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
        beside.connect('released', lambda gesture, _n, x, y: self._clicked_beside(gesture, x, y))
        scroller.add_controller(beside)
        self.add_named(frame, 'crumbs')

        self.entry = Gtk.Entry(hexpand=True, input_purpose=Gtk.InputPurpose.URL,
                               placeholder_text='Type a location, e.g. ~/Documents or smb://server/share')
        self.entry.connect('activate', lambda *_: self._go())
        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._key)
        self.entry.add_controller(keys)
        focus = Gtk.EventControllerFocus()
        focus.connect('leave', lambda *_: GLib.idle_add(self._left))
        self.entry.add_controller(focus)
        cancel = Gtk.Button(icon_name='window-close-symbolic', tooltip_text='Cancel')
        cancel.connect('clicked', lambda *_: self.done())
        typing = Gtk.Box(css_classes=['linked'])
        typing.append(self.entry)
        typing.append(cancel)
        self.add_named(typing, 'entry')

        self.add_named(search_entry, 'search')

    # ---------- the folders ----------

    def set_location(self, location):
        self.location = location
        if self.get_visible_child_name() == 'entry' and not self.entry.has_focus():
            self.set_visible_child_name('crumbs')
        while child := self.crumbs.get_first_child():
            self.crumbs.remove(child)
        chain = []
        file = location
        appdata = Gio.File.new_for_uri(APPDATA_URI)
        if location.get_uri() == APPDATA_URI:
            file = Gio.File.new_for_path(GLib.get_home_dir())
            chain = [(appdata, None)]
        while file is not None:
            top = self._top(file)
            chain.insert(0, (file, top))
            if top:
                break
            file = file.get_parent()
        # the home folder's hidden items are in .appdata
        if len(chain) > 1 and chain[0][0].get_path() == GLib.get_home_dir() and protected(chain[1][0]) and \
                not chain[1][0].equal(appdata):
            chain.insert(1, (appdata, None))
        for index, (file, top) in enumerate(chain):
            if index:
                self.crumbs.append(Gtk.Label(label='/', css_classes=['dim-label', 'files-path-separator']))
            last = index == len(chain) - 1
            button = Gtk.Button(child=self._crumb(file, top, index == 0), name='NautilusPathButton',
                                css_classes=['flat', 'nautilus-path-button'] + (['current-dir'] if last else []))
            button.connect('clicked', lambda *_a, f=file: self.window.go(f))
            menu = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
            menu.connect('pressed', lambda _g, _n, x, y, f=file, b=button: self._menu(b, f, x, y))
            button.add_controller(menu)
            self.crumbs.append(button)

    @staticmethod
    def _top(file):
        """where the folders begin: Home, a drive's or a server's top (its mount: name and icon), the system disk,
        the Trash, Recent… (None for a folder in between)"""
        if file.get_uri().startswith('apps:'):  # Apps is the top, an app's folder in it
            return (place_name(file), place_icon(file)) if file.get_uri() == 'apps:///' else None
        if not file.is_native() and file.get_uri().startswith(('trash:', 'recent:', 'starred:', 'network:')):
            return place_name(file), place_icon(file)
        if file.get_path() == GLib.get_home_dir() or file.get_parent() is None:
            return place_name(file), place_icon(file)
        try:
            mount = file.find_enclosing_mount(None)
        except GLib.Error:
            return None
        if mount.get_root().equal(file):
            return mount.get_name(), mount.get_symbolic_icon()
        return None

    @staticmethod
    def _crumb(file, top, first):
        box = Gtk.Box(spacing=6)
        if first and top:
            name, icon = top
            box.append(Gtk.Image(gicon=icon) if isinstance(icon, Gio.Icon) else Gtk.Image(icon_name=icon))
        else:
            name = top[0] if top else place_name(file)
        box.append(Gtk.Label(label=name, ellipsize=Pango.EllipsizeMode.MIDDLE, max_width_chars=20))
        return box

    def _menu(self, button, file, x, y):
        menu = Gio.Menu()
        target = GLib.Variant('s', file.get_uri())
        for label, action in (('Open in New _Window', 'win.open-uri-window'), ('Open in New _Tab', 'win.open-uri-tab'),
                              ('_Properties', 'win.properties-uri')):
            item = Gio.MenuItem.new(label, None)
            item.set_action_and_target_value(action, target)
            menu.append_item(item)
        self.window.popup_menu(menu, button, x, y)

    def _clicked_beside(self, gesture, x, y):
        picked = gesture.get_widget().pick(x, y, Gtk.PickFlags.DEFAULT)
        while picked is not None and not isinstance(picked, (Gtk.Button, Gtk.ScrolledWindow)):
            picked = picked.get_parent()
        if not isinstance(picked, Gtk.Button):
            self.edit()

    # ---------- the field ----------

    def edit(self, text=None):
        """the location as text to change or copy (all of it selected), or text typed into the folder"""
        self.entry.set_text(text if text is not None else (display_path(self.location) if self.location
                                                           and self.location.get_uri() != 'starred:///' else ''))
        self.set_visible_child_name('entry')
        self.entry.grab_focus()
        if text is None:
            self.entry.select_region(0, -1)
        else:
            self.entry.set_position(-1)

    def search(self, on):
        """the search field in the path bar's place, or the folders back"""
        self.set_visible_child_name('search' if on else 'crumbs')

    def done(self):
        self.set_visible_child_name('crumbs')
        if self.window.folder:
            self.window.folder.focus_view()

    def _left(self):
        # leaving the field (a click elsewhere) puts the folders back; a menu of its own doesn't count
        if not self.entry.has_focus() and self.get_visible_child_name() == 'entry':
            self.set_visible_child_name('crumbs')
        return GLib.SOURCE_REMOVE

    def _go(self):
        text = self.entry.get_text()
        self.done()
        self.window.go_typed(text)

    def _key(self, _controller, keyval, _code, state):
        if keyval == Gdk.KEY_Escape:
            self.done()
            return True
        if keyval in (Gdk.KEY_Tab, Gdk.KEY_KP_Tab) and not state & (Gdk.ModifierType.CONTROL_MASK |
                                                                     Gdk.ModifierType.SHIFT_MASK):
            self._complete()
            return True
        return False

    def _complete(self):
        """the folder name begun at the end completed (as far as the folders that fit agree), like a terminal's Tab"""
        text = self.entry.get_text()
        if '://' in text:
            return
        if text == '~':
            self.entry.set_text('~/')
            self.entry.set_position(-1)
            return
        folder, begun = os.path.split(os.path.expanduser(text))
        if not folder or not text.endswith(begun):
            return
        try:
            names = sorted(name for name in os.listdir(folder)
                           if name.startswith(begun) and (begun.startswith('.') or not name.startswith('.'))
                           and os.path.isdir(os.path.join(folder, name)))
        except OSError:
            names = []
        if not names:
            self.entry.error_bell()
            return
        common = os.path.commonprefix(names)
        completed = text[:len(text) - len(begun)] + common + ('/' if len(names) == 1 else '')
        if completed == text:
            self.entry.error_bell()
        self.entry.set_text(completed)
        self.entry.set_position(-1)
