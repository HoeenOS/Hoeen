"""Reminders Hoeen: to-dos like macOS's Reminders, in the MacTahoe look, in the task lists of evolution-data-server.
Widgets Hoeen's Reminders widget belongs to it."""

import os
import sys

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

from . import store as st  # noqa: E402
from .listview import ListPage  # noqa: E402

APP_ID = 'io.github.rettungsreifen.Reminders'
HERE = os.path.dirname(os.path.abspath(__file__))
COLORS = ['#ff453a', '#ff9f0a', '#ffd60a', '#30d158', '#64d2ff', '#0a84ff', '#bf5af2', '#ac8e68']


class Tile(Gtk.Button):
    """A smart list: its symbol in a colored circle, the count, the name; filled with its color when chosen."""

    def __init__(self, which):
        super().__init__(hexpand=True)
        self.which = which
        name, color, icon = st.SMART[which]
        self.add_css_class('tile')
        self.add_css_class(f'tile-{which}')
        grid = Gtk.Grid(row_spacing=6)
        circle = Gtk.Image(icon_name=icon, halign=Gtk.Align.START)
        circle.add_css_class('tile-icon')
        self.count = Gtk.Label(xalign=1, hexpand=True)
        self.count.add_css_class('tile-count')
        title = Gtk.Label(label=name, xalign=0)
        title.add_css_class('tile-name')
        grid.attach(circle, 0, 0, 1, 1)
        grid.attach(self.count, 1, 0, 1, 1)
        grid.attach(title, 0, 1, 2, 1)
        self.set_child(grid)

    def set_count(self, n):
        self.count.set_label(str(n) if self.which != 'completed' else '')

    def set_chosen(self, chosen):
        if chosen:
            self.add_css_class('chosen')
        else:
            self.remove_css_class('chosen')


class ListRow(Gtk.ListBoxRow):
    def __init__(self, window, task_list):
        super().__init__()
        self.task_list = task_list
        self.window = window
        box = Gtk.Box(spacing=10, margin_top=3, margin_bottom=3)
        # the list's symbol, white in a circle of its color
        circle = Gtk.Overlay()
        disc = Gtk.DrawingArea(content_width=26, content_height=26)
        rgb = task_list.rgb
        disc.set_draw_func(lambda a, cr, w, h: (cr.arc(w / 2, h / 2, min(w, h) / 2, 0, 6.3), cr.set_source_rgb(*rgb),
                                                 cr.fill()))
        circle.set_child(disc)
        symbol = Gtk.Image(icon_name='view-list-bullet-symbolic', halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        symbol.add_css_class('list-icon')
        circle.add_overlay(symbol)
        self.name = Gtk.Label(label=task_list.name, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
        self.count = Gtk.Label()
        self.count.add_css_class('dim-label')
        box.append(circle)
        box.append(self.name)
        box.append(self.count)
        self.set_child(box)
        click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        click.connect('pressed', self._menu)
        self.add_controller(click)

    def _menu(self, gesture, n, x, y):
        items = []
        if self.task_list.source.get_writable():
            items += [('Rename…', lambda: self.window.rename_list(self.task_list)),
                      ('Color…', lambda: self.window.recolor_list(self.task_list))]
        if self.task_list.removable:
            items.append(('Delete…', lambda: self.window.delete_list(self.task_list)))
        if not items:
            return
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


class RemindersWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Reminders')
        self.settings = app.settings
        self.store = app.store
        self.set_default_size(self.settings.get_int('window-width'), self.settings.get_int('window-height'))
        self.set_size_request(360, 420)

        # the sidebar
        self.search = Gtk.SearchEntry(placeholder_text='Search', margin_start=10, margin_end=10, margin_bottom=8)
        self.search.connect('search-changed', lambda *_: self._searched())
        tiles = Gtk.Grid(column_spacing=8, row_spacing=8, column_homogeneous=True, margin_start=10, margin_end=10)
        self.tiles = {}
        for i, which in enumerate(['today', 'scheduled', 'all', 'flagged', 'completed']):
            tile = Tile(which)
            tile.connect('clicked', lambda t: self.choose(t.which))
            self.tiles[which] = tile
            tiles.attach(tile, i % 2, i // 2, 2 if which == 'completed' else 1, 1)
        title = Gtk.Label(label='My Lists', xalign=0, margin_start=16, margin_top=16, margin_bottom=4)
        title.add_css_class('sidebar-title')
        self.lists_box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, margin_start=4, margin_end=4)
        self.lists_box.add_css_class('navigation-sidebar')
        self.lists_box.connect('row-selected', lambda box, row: row and self.choose(row.task_list.uid))
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        side.append(self.search)
        side.append(tiles)
        side.append(title)
        side.append(self.lists_box)
        scrolled = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        scrolled.set_child(side)
        add_list = Gtk.Button(margin_start=10, margin_end=10, margin_bottom=8, halign=Gtk.Align.START)
        add_list.set_child(Adw.ButtonContent(icon_name='list-add-symbolic', label='Add List'))
        add_list.add_css_class('flat')
        add_list.connect('clicked', lambda *_: self.new_list())
        side_column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        side_column.append(scrolled)
        side_column.append(add_list)
        sidebar = Adw.ToolbarView()
        sidebar.add_top_bar(Adw.HeaderBar(show_title=False))
        sidebar.set_content(side_column)

        # the list
        self.page = ListPage(self, self.store)
        header = Adw.HeaderBar(show_title=False)
        self.sidebar_button = Gtk.ToggleButton(icon_name='sidebar-show-symbolic', tooltip_text='Lists')
        header.pack_start(self.sidebar_button)
        add = Gtk.Button(icon_name='list-add-symbolic', tooltip_text='New Reminder (Ctrl+N)')
        add.connect('clicked', lambda *_: self.page.focus_new())
        header.pack_end(add)
        menu = Gio.Menu()
        menu.append('Show Completed', 'win.show-completed')
        menu.append('Delete Completed in This List', 'win.clear-completed')
        header.pack_end(Gtk.MenuButton(icon_name='view-more-symbolic', menu_model=menu, tooltip_text='More'))
        self.toasts = Adw.ToastOverlay(child=self.page)
        content = Adw.ToolbarView()
        content.add_top_bar(header)
        content.set_content(self.toasts)

        self.split = Adw.OverlaySplitView(sidebar=sidebar, content=content, min_sidebar_width=270,
                                          max_sidebar_width=320, sidebar_width_fraction=0.3)
        self.split.bind_property('show-sidebar', self.sidebar_button, 'active',
                                 GObject.BindingFlags.SYNC_CREATE | GObject.BindingFlags.BIDIRECTIONAL)
        self.set_content(self.split)
        breakpoint = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 640sp'))
        breakpoint.add_setter(self.split, 'collapsed', True)
        self.add_breakpoint(breakpoint)

        show_completed = self.settings.create_action('show-completed')
        self.add_action(show_completed)
        clear = Gio.SimpleAction.new('clear-completed', None)
        clear.connect('activate', lambda *_: self.clear_completed())
        self.add_action(clear)
        self.settings.connect('changed::show-completed', lambda *_: self._refresh())
        app.set_accels_for_action('app.new', ['<Control>n'])
        find = Gtk.ShortcutController(scope=Gtk.ShortcutScope.MANAGED)
        find.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string('<Control>f'),
                                       action=Gtk.CallbackAction.new(lambda *_: self.search.grab_focus() or True)))
        self.add_controller(find)

        self.store.connect('changed', lambda *_: self._refresh())
        self.store.connect('lists-changed', lambda *_: self._rebuild_lists())
        self.connect('close-request', self._close)
        self._rebuild_lists()
        self.choose(self.settings.get_string('selected') or 'today')

    # ---------- choosing ----------

    def choose(self, which):
        if which not in st.SMART and which not in self.store.lists:
            which = 'today'
        self.which = which
        self.settings.set_string('selected', which)
        for key, tile in self.tiles.items():
            tile.set_chosen(key == which)
        if which in st.SMART:
            self.lists_box.unselect_all()
        else:
            row = self.lists_box.get_first_child()
            while row:
                if getattr(row, 'task_list', None) and row.task_list.uid == which and not row.is_selected():
                    self.lists_box.select_row(row)
                row = row.get_next_sibling()
        if self.search.get_text():
            self.search.set_text('')
        self.page.show_completed = self.settings.get_boolean('show-completed') or which == 'completed'
        self.page.show(which)
        if self.split.get_collapsed():
            self.split.set_show_sidebar(False)

    def _searched(self):
        text = self.search.get_text().strip()
        if text:
            self.page.show(self.which, search=text)
        else:
            self.page.show(self.which)

    def _rebuild_lists(self):
        self.lists_box.remove_all()
        for task_list in self.store.sorted_lists():
            row = ListRow(self, task_list)
            self.lists_box.append(row)
            if getattr(self, 'which', None) == task_list.uid:
                self.lists_box.select_row(row)
        self._counts()

    def _counts(self):
        for which, tile in self.tiles.items():
            tile.set_count(self.store.count(which))
        row = self.lists_box.get_first_child()
        while row:
            if getattr(row, 'task_list', None):
                count = self.store.count(row.task_list.uid)
                row.count.set_label(str(count) if count else '')
            row = row.get_next_sibling()

    def _refresh(self):
        self._counts()
        self.page.show_completed = self.settings.get_boolean('show-completed') or self.which == 'completed'
        self.page.refresh()

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=text, timeout=3))

    # ---------- lists ----------

    def _list_dialog(self, heading, name, button, callback, color=None):
        dialog = Adw.AlertDialog(heading=heading)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        entry = Gtk.Entry(text=name, activates_default=True, placeholder_text='Name')
        box.append(entry)
        choices = []
        if color is not None:
            colors = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
            first = None
            for value in COLORS:
                toggle = Gtk.ToggleButton(group=first, active=value == color)
                toggle.add_css_class('color-choice')
                toggle.add_css_class('circular')
                swatch = Gtk.DrawingArea(content_width=18, content_height=18)
                rgb = st.hex_rgb(value)
                swatch.set_draw_func(lambda a, cr, w, h, rgb=rgb: (cr.arc(w / 2, h / 2, 9, 0, 6.3),
                                                                    cr.set_source_rgb(*rgb), cr.fill()))
                toggle.set_child(swatch)
                first = first or toggle
                choices.append((toggle, value))
                colors.append(toggle)
            box.append(colors)
        dialog.set_extra_child(box)
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('ok', button)
        dialog.set_response_appearance('ok', Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response('ok')
        dialog.set_close_response('cancel')

        def response(d, answer):
            if answer == 'ok' and entry.get_text().strip():
                chosen = next((value for toggle, value in choices if toggle.get_active()), None)
                try:
                    callback(entry.get_text().strip(), chosen)
                except GLib.Error as e:
                    self.toast(e.message)

        dialog.connect('response', response)
        dialog.present(self)
        entry.grab_focus()

    def new_list(self):
        self._list_dialog('New List', '', 'Create', lambda name, color: self.store.new_list(name, color or COLORS[5]),
                          color=COLORS[5])

    def rename_list(self, task_list):
        self._list_dialog('Rename List', task_list.name, 'Rename',
                          lambda name, color: self.store.change_list(task_list, name=name))

    def recolor_list(self, task_list):
        self._list_dialog('List Color', task_list.name, 'Change',
                          lambda name, color: self.store.change_list(task_list, name=name, color=color),
                          color=task_list.color if task_list.color in COLORS else COLORS[5])

    def delete_list(self, task_list):
        dialog = Adw.AlertDialog(heading=f'Delete “{task_list.name}”?',
                                 body='The list and all its reminders are deleted. This can’t be undone.')
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('delete', 'Delete')
        dialog.set_response_appearance('delete', Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response('cancel')

        def response(d, answer):
            if answer == 'delete':
                try:
                    self.store.delete_list(task_list)
                except GLib.Error as e:
                    self.toast(e.message)

        dialog.connect('response', response)
        dialog.present(self)

    def clear_completed(self):
        which = self.which
        done = [r for r in self.store.in_list(which if which not in st.SMART else 'completed', show_completed=True)
                if r.completed and r.list.writable]
        if not done:
            self.toast('Nothing completed to delete')
            return
        for reminder in done:
            try:
                self.store.delete(reminder)
            except GLib.Error as e:
                self.toast(e.message)
                return
        self.toast(f'{len(done)} completed reminder{"s" if len(done) != 1 else ""} deleted')

    def _close(self, window):
        if not self.is_maximized():
            width, height = self.get_default_size()
            self.settings.set_int('window-width', width)
            self.settings.set_int('window-height', height)
        return False


class RemindersApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.settings = None
        self.store = None
        self.add_main_option('list', 0, GLib.OptionFlags.NONE, GLib.OptionArg.STRING,
                             'The list to show: today, scheduled, all, flagged, completed or a list’s id', 'LIST')
        self.add_main_option('new', 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE, 'A new reminder', None)
        quit_action = Gio.SimpleAction.new('quit', None)
        quit_action.connect('activate', lambda *_: self.quit())
        self.add_action(quit_action)
        new = Gio.SimpleAction.new('new', None)
        new.connect('activate', lambda *_: self.get_active_window() and self.get_active_window().page.focus_new())
        self.add_action(new)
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
        Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(os.path.join(HERE, 'icons'))

    def do_activate(self):
        window = self.get_active_window() or RemindersWindow(self)
        window.present()
        return window

    def do_command_line(self, command_line):
        options = command_line.get_options_dict().end().unpack()
        window = self.do_activate()
        if options.get('list'):
            window.choose(options['list'])
        if options.get('new'):
            GLib.idle_add(lambda: window.page.focus_new() or GLib.SOURCE_REMOVE)
        return 0


def main(argv):
    return RemindersApp().run(argv)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
