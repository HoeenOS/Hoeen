"""Notes Hoeen: notes like macOS's Notes, in the MacTahoe look. Folders, the notes of the chosen one (the pinned ones
first, newest next), the note: its first line is its title, "# " makes a heading, the checklist button (Ctrl+L) a
checklist item (a click on its circle ticks it off). Everything is saved as you type; the Notes widget shows a note on
the desktop."""

import os
import sys

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

BOTH_WAYS = GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE

from . import store as notes  # noqa: E402

APP_ID = 'io.github.rettungsreifen.Notes'
HERE = os.path.dirname(os.path.abspath(__file__))
from .store import CHECKED, UNCHECKED  # noqa: E402


class NotesWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Notes', default_width=1040, default_height=700)
        self.set_size_request(380, 420)
        self.store = notes.Store()
        self.folder = notes.DEFAULT_FOLDER
        self.note = None
        self.rows = {}
        self._quiet = False
        self._save_id = 0

        # ---------- the editor ----------
        self.buffer = Gtk.TextBuffer()
        self.tags = {
            'title': self.buffer.create_tag('title', weight=Pango.Weight.BOLD, scale=1.65, pixels_below_lines=6),
            'heading': self.buffer.create_tag('heading', weight=Pango.Weight.BOLD, scale=1.3, pixels_above_lines=6),
            'box': self.buffer.create_tag('box', foreground='#f5c400', scale=1.15),
            'done': self.buffer.create_tag('done', strikethrough=True, foreground_rgba=self._dim()),
        }
        self.buffer.connect('changed', lambda *_: self._edited())
        self.text = Gtk.TextView(buffer=self.buffer, wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=24,
                                 bottom_margin=40, left_margin=40, right_margin=40, pixels_below_lines=3,
                                 css_classes=['notes-text'])
        click = Gtk.GestureClick()
        click.connect('released', self._clicked)
        self.text.add_controller(click)
        editor_scroll = Gtk.ScrolledWindow(child=self.text, vexpand=True)
        self.empty = Adw.StatusPage(icon_name='accessories-text-editor-symbolic', title='No Note',
                                    description='Choose a note, or write a new one (Ctrl+N)')
        self.editor_stack = Gtk.Stack()
        self.editor_stack.add_named(self.empty, 'empty')
        self.editor_stack.add_named(editor_scroll, 'note')
        self.recover_banner = Adw.Banner(title='This note is in Recently Deleted', button_label='Recover')
        self.recover_banner.connect('button-clicked', lambda *_: self._recover())

        editor_header = Adw.HeaderBar(show_title=False)
        self.delete_button = Gtk.Button(icon_name='user-trash-symbolic', tooltip_text='Delete')
        self.delete_button.connect('clicked', lambda *_: self._delete())
        self.pin_button = Gtk.ToggleButton(icon_name='view-pin-symbolic', tooltip_text='Pin Note')
        self.pin_button.connect('toggled', lambda b: self._pin(b.get_active()))
        self.check_button = Gtk.Button(icon_name='checkbox-checked-symbolic', tooltip_text='Checklist')
        self.check_button.connect('clicked', lambda *_: self._checklist())
        self.heading_button = Gtk.Button(icon_name='format-text-bold-symbolic', tooltip_text='Heading')
        self.heading_button.connect('clicked', lambda *_: self._heading())
        self.move_button = Gtk.MenuButton(icon_name='folder-symbolic', tooltip_text='Move to Folder')
        for widget in (self.heading_button, self.check_button):
            editor_header.pack_start(widget)
        for widget in (self.delete_button, self.pin_button, self.move_button):
            editor_header.pack_end(widget)
        editor_view = Adw.ToolbarView()
        editor_view.add_top_bar(editor_header)
        editor_view.add_top_bar(self.recover_banner)
        editor_view.set_content(self.editor_stack)
        self.editor_page = Adw.NavigationPage(title='Note', child=editor_view)

        # ---------- the notes of the folder ----------
        self.list = Gtk.ListBox(css_classes=['navigation-sidebar', 'notes-list'])
        self.list.set_header_func(self._header)
        self.list.connect('row-selected', lambda _l, row: self._chosen(row))
        self.search = Gtk.SearchEntry(placeholder_text='Search', hexpand=True)
        self.search.connect('search-changed', lambda *_: self._fill_list())
        search_bar = Gtk.SearchBar(child=self.search, show_close_button=False)
        search_bar.connect_entry(self.search)
        list_header = Adw.HeaderBar()
        self.folders_toggle = Gtk.ToggleButton(icon_name='sidebar-show-symbolic', tooltip_text='Folders', active=True)
        list_header.pack_start(self.folders_toggle)
        new_button = Gtk.Button(icon_name='document-edit-symbolic', tooltip_text='New Note (Ctrl+N)')
        new_button.connect('clicked', lambda *_: self.new_note())
        search_button = Gtk.ToggleButton(icon_name='system-search-symbolic', tooltip_text='Search (Ctrl+F)')
        search_button.bind_property('active', search_bar, 'search-mode-enabled', BOTH_WAYS)
        list_header.pack_end(new_button)
        list_header.pack_end(search_button)
        self.list_title = Adw.WindowTitle()
        list_header.set_title_widget(self.list_title)
        list_view = Adw.ToolbarView()
        list_view.add_top_bar(list_header)
        list_view.add_top_bar(search_bar)
        self.list_empty = Adw.StatusPage(icon_name='accessories-text-editor-symbolic', title='No Notes',
                                         css_classes=['compact'])
        self.list_stack = Gtk.Stack()
        self.list_stack.add_named(Gtk.ScrolledWindow(child=self.list, vexpand=True), 'list')
        self.list_stack.add_named(self.list_empty, 'empty')
        list_view.set_content(self.list_stack)
        self.list_page = Adw.NavigationPage(title='Notes', child=list_view)

        self.notes_split = Adw.NavigationSplitView(sidebar=self.list_page, content=self.editor_page,
                                                   min_sidebar_width=260, max_sidebar_width=340)

        # ---------- the folders ----------
        self.folders = Gtk.ListBox(css_classes=['navigation-sidebar'])
        self._filling_folders = False
        self.folders.connect('row-selected', self._folder_chosen)
        folders_header = Adw.HeaderBar(show_title=False)
        folder_menu = Gio.Menu()
        folder_menu.append('New Folder', 'win.new-folder')
        folder_menu.append('Rename Folder', 'win.rename-folder')
        folder_menu.append('Delete Folder', 'win.delete-folder')
        folders_header.pack_end(Gtk.MenuButton(icon_name='view-more-symbolic', menu_model=folder_menu))
        folders_view = Adw.ToolbarView()
        folders_view.add_top_bar(folders_header)
        folders_view.set_content(Gtk.ScrolledWindow(child=self.folders, vexpand=True))
        self.folders_split = Adw.OverlaySplitView(sidebar=folders_view, content=self.notes_split,
                                                  min_sidebar_width=180, max_sidebar_width=240)
        self.folders_toggle.bind_property('active', self.folders_split, 'show-sidebar', BOTH_WAYS)
        self.set_content(self.folders_split)

        # narrow: the folders over the list, the note on its own
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 860sp'))
        narrow.add_setter(self.folders_split, 'collapsed', True)
        self.add_breakpoint(narrow)
        phone = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 560sp'))
        phone.add_setter(self.folders_split, 'collapsed', True)
        phone.add_setter(self.notes_split, 'collapsed', True)
        self.add_breakpoint(phone)

        # actions and keys
        for name, callback in (('new-folder', self._new_folder), ('rename-folder', self._rename_folder),
                               ('delete-folder', self._delete_folder)):
            action = Gio.SimpleAction.new(name, None)
            action.connect('activate', lambda *_a, c=callback: c())
            self.add_action(action)
        move = Gio.SimpleAction.new('move-to', GLib.VariantType.new('s'))
        move.connect('activate', lambda _a, value: self._move(value.get_string()))
        self.add_action(move)
        keys = Gtk.ShortcutController(scope=Gtk.ShortcutScope.MANAGED)
        for trigger, callback in (('<Control>n', self.new_note), ('<Control>f', lambda: search_button.set_active(True)),
                                  ('<Control>l', self._checklist), ('<Control><Shift>h', self._heading)):
            keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string(trigger),
                                           action=Gtk.CallbackAction.new(lambda *_a, c=callback: c() or True)))
        self.add_controller(keys)
        self.connect('close-request', lambda *_: self._leave() or False)

        self._fill_folders()
        self._open_folder(notes.DEFAULT_FOLDER)

    def _dim(self):
        rgba = Gdk.RGBA()
        rgba.parse('rgba(128,128,128,0.9)')
        return rgba

    # ---------- folders ----------

    def _folder_chosen(self, _list, row):
        if row and not self._filling_folders and row.folder_id != self.folder:
            self._open_folder(row.folder_id)

    def _fill_folders(self):
        self._filling_folders = True
        self.folders.remove_all()

        def add(folder_id, name, icon):
            row = Gtk.ListBoxRow()
            row.folder_id = folder_id
            box = Gtk.Box(spacing=10)
            box.append(Gtk.Image(icon_name=icon))
            box.append(Gtk.Label(label=name, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END))
            box.append(Gtk.Label(label=str(self.store.count(folder_id)), css_classes=['dim-label']))
            row.set_child(box)
            self.folders.append(row)
            if folder_id == self.folder:
                self.folders.select_row(row)

        for folder in self.store.folders:
            add(folder['id'], folder['name'], 'folder-symbolic')
        if self.store.count('deleted'):
            add('deleted', 'Recently Deleted', 'user-trash-symbolic')
        self._filling_folders = False

    def _open_folder(self, folder_id):
        self._leave(refill=False)
        self.folder = folder_id
        self.note = None
        self._fill_list()
        if self.folders_split.get_collapsed():
            self.folders_split.set_show_sidebar(False)

    def _folder_name(self, folder_id):
        if folder_id == 'deleted':
            return 'Recently Deleted'
        folder = self.store.folder(folder_id)
        return folder['name'] if folder else 'Notes'

    def _ask_name(self, heading, name, done):
        dialog = Adw.AlertDialog(heading=heading)
        entry = Gtk.Entry(text=name, activates_default=True)
        dialog.set_extra_child(entry)
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('ok', 'OK')
        dialog.set_default_response('ok')
        dialog.set_response_appearance('ok', Adw.ResponseAppearance.SUGGESTED)
        dialog.connect('response', lambda _d, r: r == 'ok' and entry.get_text().strip() and
                       done(entry.get_text().strip()))
        dialog.present(self)

    def _new_folder(self):
        def made(name):
            folder = self.store.new_folder(name)
            self.store.save()
            self.folder = None
            self._fill_folders()
            self._open_folder(folder['id'])
            self._fill_folders()
        self._ask_name('New Folder', '', made)

    def _rename_folder(self):
        folder = self.store.folder(self.folder)
        if not folder:
            return

        def renamed(name):
            folder['name'] = name
            self.store.save()
            self._fill_folders()
            self.list_title.set_title(name)
        self._ask_name('Rename Folder', folder['name'], renamed)

    def _delete_folder(self):
        folder = self.store.folder(self.folder)
        if not folder or folder['id'] == notes.DEFAULT_FOLDER:
            return
        dialog = Adw.AlertDialog(heading=f'Delete “{folder["name"]}”?',
                                 body='Its notes go to Recently Deleted.')
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('delete', 'Delete')
        dialog.set_response_appearance('delete', Adw.ResponseAppearance.DESTRUCTIVE)

        def answered(_d, response):
            if response == 'delete':
                self._leave()
                self.store.remove_folder(folder['id'])
                self.store.save()
                self.folder = None
                self._open_folder(notes.DEFAULT_FOLDER)
                self._fill_folders()
        dialog.connect('response', answered)
        dialog.present(self)

    # ---------- the list ----------

    def _fill_list(self, keep=None):
        self._quiet = True
        self.list.remove_all()
        self.rows = {}
        shown = self.store.in_folder(self.folder, self.search.get_text())
        for note in shown:
            row = Gtk.ListBoxRow()
            row.note_id = note['id']
            row.pinned = bool(note.get('pinned')) and self.folder != 'deleted'
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=6, margin_bottom=6)
            row.title_label = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=['heading'])
            row.detail_label = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=['dim-label'])
            box.append(row.title_label)
            box.append(row.detail_label)
            row.set_child(box)
            self._label_row(row, note)
            self.list.append(row)
            self.rows[note['id']] = row
        title = self._folder_name(self.folder)
        self.list_title.set_title(title)
        self.list_title.set_subtitle(f'{len(shown)} note' + ('' if len(shown) == 1 else 's'))
        self.list_page.set_title(title)
        self.list_stack.set_visible_child_name('list' if shown else 'empty')
        chosen = keep or (self.note['id'] if self.note else None)
        if chosen in self.rows:
            self.list.select_row(self.rows[chosen])
        self._quiet = False
        if not (chosen in self.rows):
            self._show(None)

    def _label_row(self, row, note):
        row.title_label.set_label(notes.title_of(note['text']) or 'New Note')
        preview = notes.preview_of(note['text']) or 'No additional text'
        row.detail_label.set_label(f'{notes.when(note["modified"])}  {preview}')

    def _header(self, row, before):
        # "Pinned" over the pinned notes, "Notes" where the others begin
        if before is None and row.pinned:
            row.set_header(Gtk.Label(label='Pinned', xalign=0, css_classes=['notes-section']))
        elif (before is None or before.pinned) and not row.pinned and (before is not None):
            row.set_header(Gtk.Label(label='Notes', xalign=0, css_classes=['notes-section']))
        else:
            row.set_header(None)

    def _chosen(self, row):
        if self._quiet:
            return
        self._leave(refill=False)
        note = self.store.note(row.note_id) if row else None
        self._show(note)
        if note:
            self.notes_split.set_show_content(True)

    # ---------- the note ----------

    def _show(self, note):
        self.note = note
        deleted = bool(note and note.get('deleted'))
        self._quiet = True
        self.buffer.set_text(note['text'] if note else '')
        self._quiet = False
        self._style()
        self.editor_stack.set_visible_child_name('note' if note else 'empty')
        self.text.set_editable(not deleted)
        self.recover_banner.set_revealed(deleted)
        for widget in (self.delete_button, self.pin_button, self.check_button, self.heading_button, self.move_button):
            widget.set_sensitive(note is not None)
        for widget in (self.pin_button, self.check_button, self.heading_button, self.move_button):
            widget.set_visible(not deleted)
        self._quiet = True
        self.pin_button.set_active(bool(note and note.get('pinned')))
        self._quiet = False
        menu = Gio.Menu()
        for folder in self.store.folders:
            menu.append(folder['name'], f"win.move-to::{folder['id']}")
        self.move_button.set_menu_model(menu)
        if note and not deleted:
            self.text.grab_focus()

    def _edited(self):
        self._style()
        if self._quiet or not self.note:
            return
        self.store.edit(self.note, self.buffer.get_text(*self.buffer.get_bounds(), False))
        row = self.rows.get(self.note['id'])
        if row:
            self._label_row(row, self.note)
        if self._save_id:
            GLib.source_remove(self._save_id)
        self._save_id = GLib.timeout_add(400, self._save)

    def _save(self):
        self._save_id = 0
        self.store.save()
        return GLib.SOURCE_REMOVE

    def _leave(self, refill=True):
        """leaving a note: an empty one is not kept; what was written is saved, the list in the new order"""
        if self._save_id:
            GLib.source_remove(self._save_id)
            self._save_id = 0
        note, self.note = self.note, None
        if note and not note['text'].strip() and not note.get('deleted'):
            self.store.delete(note)
            self.store.save()
            if refill:
                self._fill_list()
            self._fill_folders()
            return
        self.store.save()
        if note and refill:
            self._fill_list(keep=None)

    def _style(self):
        """the title, the headings, the checklist's boxes and ticked items"""
        b = self.buffer
        start, end = b.get_bounds()
        for tag in self.tags.values():
            b.remove_tag(tag, start, end)
        title_done = False
        for number in range(b.get_line_count()):
            ok, line_start = b.get_iter_at_line(number)
            line_end = line_start.copy()
            if not line_end.ends_line():
                line_end.forward_to_line_end()
            text = b.get_text(line_start, line_end, False)
            if not title_done and text.strip():
                b.apply_tag(self.tags['title'], line_start, line_end)
                title_done = True
            elif text.startswith('# '):
                b.apply_tag(self.tags['heading'], line_start, line_end)
            elif text.startswith((UNCHECKED, CHECKED)):
                box_end = line_start.copy()
                box_end.forward_chars(len(UNCHECKED))
                b.apply_tag(self.tags['box'], line_start, box_end)
                if text.startswith(CHECKED):
                    b.apply_tag(self.tags['done'], box_end, line_end)

    def _line(self):
        insert = self.buffer.get_iter_at_mark(self.buffer.get_insert())
        ok, start = self.buffer.get_iter_at_line(insert.get_line())
        end = start.copy()
        if not end.ends_line():
            end.forward_to_line_end()
        return start, end, self.buffer.get_text(start, end, False)

    def _replace_start(self, start, old, new):
        end = start.copy()
        end.forward_chars(len(old))
        self.buffer.delete(start, end)
        ok, start = self.buffer.get_iter_at_line(start.get_line())
        self.buffer.insert(start, new)

    def _checklist(self):
        if not self.note or self.note.get('deleted'):
            return
        start, _end, text = self._line()
        if text.startswith((UNCHECKED, CHECKED)):
            self._replace_start(start, UNCHECKED, '')
        else:
            self._replace_start(start, '', UNCHECKED)

    def _heading(self):
        if not self.note or self.note.get('deleted'):
            return
        start, _end, text = self._line()
        self._replace_start(start, '# ', '') if text.startswith('# ') else self._replace_start(start, '', '# ')

    def _clicked(self, gesture, _n, x, y):
        # a click on a checklist item's box ticks it off (or on again)
        if not self.note or self.note.get('deleted'):
            return
        bx, by = self.text.window_to_buffer_coords(Gtk.TextWindowType.WIDGET, int(x), int(y))
        found, where = self.text.get_iter_at_location(bx, by)
        if not found:
            return
        ok, start = self.buffer.get_iter_at_line(where.get_line())
        end = start.copy()
        end.forward_chars(len(UNCHECKED))
        text = self.buffer.get_text(start, end, False)
        if text in (UNCHECKED, CHECKED) and where.get_line_offset() < len(UNCHECKED):
            self._replace_start(start, text, CHECKED if text == UNCHECKED else UNCHECKED)

    def new_note(self):
        if self.folder == 'deleted':
            self.folder = notes.DEFAULT_FOLDER
        self._leave(refill=False)
        self.search.set_text('')
        note = self.store.new(self.folder)
        self.note = note
        self._fill_folders()
        self._fill_list(keep=note['id'])
        self._show(note)
        self.notes_split.set_show_content(True)

    def _delete(self):
        note = self.note
        if not note:
            return
        self.note = None
        self.store.delete(note)
        self.store.save()
        self._fill_folders()
        self._fill_list()

    def _recover(self):
        if self.note:
            self.store.recover(self.note)
            self.store.save()
            self._fill_folders()
            self._fill_list()

    def _pin(self, pinned):
        if self._quiet or not self.note:
            return
        self.note['pinned'] = pinned
        self.store.save()
        self._fill_list(keep=self.note['id'])

    def _move(self, folder_id):
        if self.note and self.store.folder(folder_id):
            self.note['folder'] = folder_id
            self.store.save()
            moved = self.note['id']
            self._fill_folders()
            # the note left this folder's list: the editor shows nothing until another is chosen
            if self.folder != folder_id:
                self.note = None
                self._fill_list()
            else:
                self._fill_list(keep=moved)

    def open_note(self, note_id):
        note = self.store.note(note_id)
        if not note:
            return
        self._leave(refill=False)
        self.folder = 'deleted' if note.get('deleted') else note['folder']
        self.search.set_text('')
        self._fill_folders()
        self._fill_list(keep=note_id)
        self._show(note)
        self.notes_split.set_show_content(True)


class NotesApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, 'style.css'))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

    def do_command_line(self, command_line):
        # hoeen-notes [--note ID | --new]: the Notes widget opens its note
        args = command_line.get_arguments()[1:]
        window = self.get_active_window() or NotesWindow(self)
        window.present()
        if '--note' in args and args.index('--note') + 1 < len(args):
            window.open_note(args[args.index('--note') + 1])
        elif '--new' in args:
            window.new_note()
        return 0


def main(argv=None):
    return NotesApp().run(argv or sys.argv)
