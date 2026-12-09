"""Text Editor Hoeen: plain text and code like macOS's TextEdit, in the MacTahoe look. Tabs, the language of a file
recognized and colored (GtkSourceView), find and replace, line numbers, wrapping, zoom, a dot in the tab while there
are unsaved changes and a question before they are lost. Opens what Files or the command line hands it."""

import os
import sys

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('GtkSource', '5')
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, GtkSource  # noqa: E402

APP_ID = 'io.github.rettungsreifen.TextEditor'
HERE = os.path.dirname(os.path.abspath(__file__))
BOTH_WAYS = GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE


class Document(Gtk.Box):
    """one tab: a file (or none yet) in a source view"""

    def __init__(self, window, file=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = window
        self.file = file
        self.buffer = GtkSource.Buffer(highlight_matching_brackets=True)
        self.view = GtkSource.View(buffer=self.buffer, monospace=True, auto_indent=True, smart_backspace=True,
                                   tab_width=4, indent_width=4, insert_spaces_instead_of_tabs=True,
                                   highlight_current_line=True, top_margin=10, bottom_margin=40, left_margin=12,
                                   right_margin=12, wrap_mode=Gtk.WrapMode.WORD_CHAR, css_classes=['texteditor-view'])
        self.view.set_show_line_numbers(window.settings_line_numbers)
        scrolled = Gtk.ScrolledWindow(child=self.view, vexpand=True)
        self.append(scrolled)
        # where the cursor is and the language, small at the bottom right
        self.status = Gtk.Label(xalign=1, css_classes=['texteditor-status', 'dim-label', 'numeric'])
        self.append(self.status)
        self.search_settings = GtkSource.SearchSettings(wrap_around=True)
        self.search = GtkSource.SearchContext(buffer=self.buffer, settings=self.search_settings)
        self.buffer.connect('modified-changed', lambda *_: window.update_title(self))
        self.buffer.connect('notify::cursor-position', lambda *_: window.update_position(self))
        self.apply_style()
        if file:
            self.load(file)

    @property
    def name(self):
        return self.file.get_basename() if self.file else 'Untitled'

    def apply_style(self):
        dark = Adw.StyleManager.get_default().get_dark()
        scheme = GtkSource.StyleSchemeManager.get_default().get_scheme('Adwaita-dark' if dark else 'Adwaita')
        self.buffer.set_style_scheme(scheme)

    def load(self, file):
        self.file = file
        # (the loader keeps only a weak reference to its GtkSource.File: the document keeps it)
        self.source_file = GtkSource.File(location=file)
        loader = GtkSource.FileLoader.new(self.buffer, self.source_file)

        def loaded(loader, result):
            try:
                loader.load_finish(result)
            except GLib.Error as error:
                self.window.toast(f'Cannot open “{file.get_basename()}”: {error.message}')
                return
            info_type = Gio.content_type_guess(file.get_basename(), None)[0]
            language = GtkSource.LanguageManager.get_default().guess_language(file.get_basename(), info_type)
            self.buffer.set_language(language)
            self.buffer.set_modified(False)
            self.buffer.place_cursor(self.buffer.get_start_iter())
            self.window.update_title(self)
        loader.load_async(GLib.PRIORITY_DEFAULT, None, None, None, loaded)

    def save(self, file, done=None):
        self.file = file
        self.source_file = GtkSource.File(location=file)
        saver = GtkSource.FileSaver.new(self.buffer, self.source_file)

        def saved(saver, result):
            try:
                saver.save_finish(result)
            except GLib.Error as error:
                self.window.toast(f'Cannot save “{file.get_basename()}”: {error.message}')
                return
            self.buffer.set_modified(False)
            if not self.buffer.get_language():
                content_type = Gio.content_type_guess(file.get_basename(), None)[0]
                self.buffer.set_language(GtkSource.LanguageManager.get_default().guess_language(
                    file.get_basename(), content_type))
            self.window.update_title(self)
            if done:
                done()
        saver.save_async(GLib.PRIORITY_DEFAULT, None, None, None, saved)


class EditorWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Text Editor', default_width=920, default_height=680)
        self.settings_line_numbers = True
        self.zoom = 1.0
        self.closing = False

        self.tabs = Adw.TabView()
        self.tabs.connect('close-page', self._close_page)
        self.tabs.connect('notify::selected-page', lambda *_: self._page_changed())
        tab_bar = Adw.TabBar(view=self.tabs, autohide=True)

        header = Adw.HeaderBar()
        self.title = Adw.WindowTitle(title='Text Editor')
        header.set_title_widget(self.title)
        open_button = Gtk.Button(icon_name='document-open-symbolic', tooltip_text='Open (Ctrl+O)')
        open_button.connect('clicked', lambda *_: self.open_dialog())
        new_button = Gtk.Button(icon_name='tab-new-symbolic', tooltip_text='New (Ctrl+N)')
        new_button.connect('clicked', lambda *_: self.new_document())
        header.pack_start(open_button)
        header.pack_start(new_button)
        save_button = Gtk.Button(icon_name='document-save-symbolic', tooltip_text='Save (Ctrl+S)')
        save_button.connect('clicked', lambda *_: self.save())
        menu = Gio.Menu()
        menu.append('Save As…', 'win.save-as')
        menu.append('Find and Replace', 'win.find')
        menu.append('Go to Line', 'win.goto')
        view_section = Gio.Menu()
        view_section.append('Line Numbers', 'win.line-numbers')
        view_section.append('Wrap Lines', 'win.wrap')
        menu.append_section(None, view_section)
        header.pack_end(Gtk.MenuButton(icon_name='open-menu-symbolic', menu_model=menu))
        header.pack_end(save_button)

        # find and replace, under the header
        self.find = Gtk.SearchEntry(placeholder_text='Find', hexpand=True)
        self.find.connect('search-changed', lambda *_: self._search_changed())
        self.find.connect('activate', lambda *_: self._find_next(True))
        self.replace = Gtk.Entry(placeholder_text='Replace', hexpand=True)
        bar_box = Gtk.Box(spacing=6)
        bar_box.append(self.find)
        for icon, forward in (('go-up-symbolic', False), ('go-down-symbolic', True)):
            button = Gtk.Button(icon_name=icon)
            button.connect('clicked', lambda _b, f=forward: self._find_next(f))
            bar_box.append(button)
        bar_box.append(self.replace)
        replace_one = Gtk.Button(label='Replace')
        replace_one.connect('clicked', lambda *_: self._replace(False))
        replace_all = Gtk.Button(label='All')
        replace_all.connect('clicked', lambda *_: self._replace(True))
        bar_box.append(replace_one)
        bar_box.append(replace_all)
        self.search_bar = Gtk.SearchBar(child=Adw.Clamp(child=bar_box, maximum_size=900))
        self.search_bar.connect_entry(self.find)

        self.toasts = Adw.ToastOverlay(child=self.tabs)
        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.add_top_bar(tab_bar)
        view.add_top_bar(self.search_bar)
        view.set_content(self.toasts)
        self.set_content(view)

        actions = {
            'save-as': self.save_as, 'find': lambda: self.search_bar.set_search_mode(True),
            'goto': self.go_to_line,
        }
        for name, callback in actions.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect('activate', lambda *_a, c=callback: c())
            self.add_action(action)
        numbers = Gio.SimpleAction.new_stateful('line-numbers', None, GLib.Variant('b', True))
        numbers.connect('change-state', self._line_numbers)
        self.add_action(numbers)
        wrap = Gio.SimpleAction.new_stateful('wrap', None, GLib.Variant('b', True))
        wrap.connect('change-state', self._wrap)
        self.add_action(wrap)
        keys = Gtk.ShortcutController(scope=Gtk.ShortcutScope.MANAGED)
        for trigger, callback in (('<Control>o', self.open_dialog), ('<Control>n', self.new_document),
                                  ('<Control>t', self.new_document), ('<Control>s', self.save),
                                  ('<Control><Shift>s', self.save_as),
                                  ('<Control>f', lambda: self.search_bar.set_search_mode(True)),
                                  ('<Control>h', lambda: self.search_bar.set_search_mode(True)),
                                  ('<Control>l', self.go_to_line), ('<Control>w', self.close_tab),
                                  ('<Control>plus', lambda: self.set_zoom(self.zoom + 0.1)),
                                  ('<Control>equal', lambda: self.set_zoom(self.zoom + 0.1)),
                                  ('<Control>minus', lambda: self.set_zoom(self.zoom - 0.1)),
                                  ('<Control>0', lambda: self.set_zoom(1.0))):
            keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string(trigger),
                                           action=Gtk.CallbackAction.new(lambda *_a, c=callback: c() or True)))
        self.add_controller(keys)

        # a file dropped onto the window opens in a tab
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect('drop', lambda _t, files, _x, _y: [self.open_file(f) for f in files.get_files()] and True)
        self.add_controller(drop)
        Adw.StyleManager.get_default().connect('notify::dark', lambda *_: [d.apply_style() for d in self.documents()])
        self.connect('close-request', self._close_window)
        self.css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 2)

    # ---------- documents ----------

    def documents(self):
        return [self.tabs.get_nth_page(i).get_child() for i in range(self.tabs.get_n_pages())]

    def current(self):
        page = self.tabs.get_selected_page()
        return page.get_child() if page else None

    def new_document(self, file=None):
        document = Document(self, file)
        page = self.tabs.append(document)
        page.set_title(document.name)
        self.tabs.set_selected_page(page)
        document.view.grab_focus()
        return document

    def open_file(self, file):
        for page_index, document in enumerate(self.documents()):
            if document.file and document.file.equal(file):
                self.tabs.set_selected_page(self.tabs.get_nth_page(page_index))
                return
        # an empty untouched tab is used for it
        current = self.current()
        if current and not current.file and current.buffer.get_char_count() == 0 and not current.buffer.get_modified():
            current.load(file)
            self.update_title(current)
            return
        self.new_document(file)

    def open_dialog(self):
        dialog = Gtk.FileDialog(title='Open')

        def chosen(dialog, result):
            try:
                files = dialog.open_multiple_finish(result)
            except GLib.Error:
                return
            for i in range(files.get_n_items()):
                self.open_file(files.get_item(i))
        dialog.open_multiple(self, None, chosen)

    def save(self, document=None, done=None):
        document = document or self.current()
        if not document:
            return
        if document.file:
            document.save(document.file, done)
        else:
            self.save_as(document, done)

    def save_as(self, document=None, done=None):
        document = document or self.current()
        if not document:
            return
        dialog = Gtk.FileDialog(title='Save As', initial_name=document.name if document.file else 'Untitled.txt')

        def chosen(dialog, result):
            try:
                file = dialog.save_finish(result)
            except GLib.Error:
                return
            document.save(file, done)
        dialog.save(self, None, chosen)

    def update_title(self, document):
        page = self.tabs.get_page(document)
        modified = document.buffer.get_modified()
        page.set_title(document.name)
        page.set_indicator_icon(Gio.ThemedIcon.new('media-record-symbolic') if modified else None)
        if document is self.current():
            self.title.set_title(('• ' if modified else '') + document.name)
            self.title.set_subtitle(folder_of(document.file))
            self.set_title(f'{document.name} — Text Editor')

    def update_position(self, document):
        insert = document.buffer.get_iter_at_mark(document.buffer.get_insert())
        language = document.buffer.get_language()
        document.status.set_label(f'Line {insert.get_line() + 1}, Column {insert.get_line_offset() + 1}'
                                  + f' · {language.get_name() if language else "Plain Text"}')

    def _page_changed(self):
        document = self.current()
        if document:
            self.update_title(document)
            self._search_changed()

    # ---------- closing with unsaved changes ----------

    def _ask_save(self, document, then):
        dialog = Adw.AlertDialog(heading=f'Save changes to “{document.name}”?',
                                 body='Your changes are lost if you don’t save them.')
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('discard', 'Don’t Save')
        dialog.add_response('save', 'Save')
        dialog.set_response_appearance('discard', Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_response_appearance('save', Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response('save')
        dialog.set_close_response('cancel')

        def answered(_d, response):
            if response == 'save':
                self.save(document, lambda: then(True))
            else:
                then(response == 'discard')
        dialog.connect('response', answered)
        dialog.present(self)

    def close_tab(self):
        page = self.tabs.get_selected_page()
        if page:
            self.tabs.close_page(page)

    def _close_page(self, view, page):
        document = page.get_child()
        if not document.buffer.get_modified():
            view.close_page_finish(page, True)
            return Gdk.EVENT_STOP
        self._ask_save(document, lambda close: view.close_page_finish(page, close))
        return Gdk.EVENT_STOP

    def _close_window(self, *_args):
        unsaved = [d for d in self.documents() if d.buffer.get_modified()]
        if not unsaved or self.closing:
            return False

        def next_one(close):
            if not close:
                return
            unsaved.pop(0)
            if unsaved:
                self._ask_save(unsaved[0], next_one)
            else:
                self.closing = True
                self.close()
        self._ask_save(unsaved[0], next_one)
        return True

    # ---------- find, go to, view ----------

    def _search_changed(self):
        document = self.current()
        if document:
            document.search_settings.set_search_text(self.find.get_text() or None)
            for other in self.documents():
                other.search.set_highlight(other is document)

    def _find_next(self, forward):
        document = self.current()
        if not document or not self.find.get_text():
            return
        buffer = document.buffer
        start, end = buffer.get_selection_bounds() if buffer.get_has_selection() else (
            buffer.get_iter_at_mark(buffer.get_insert()),) * 2
        found, match_start, match_end, _wrapped = (document.search.forward(end) if forward
                                                   else document.search.backward(start))
        if found:
            buffer.select_range(match_start, match_end)
            document.view.scroll_to_iter(match_start, 0.2, False, 0, 0)

    def _replace(self, everything):
        document = self.current()
        if not document or not self.find.get_text():
            return
        if everything:
            count = document.search.replace_all(self.replace.get_text(), -1)
            self.toast(f'{count} replaced')
            return
        buffer = document.buffer
        if buffer.get_has_selection():
            start, end = buffer.get_selection_bounds()
            try:
                document.search.replace(start, end, self.replace.get_text(), -1)
            except GLib.Error:
                pass
        self._find_next(True)

    def go_to_line(self):
        document = self.current()
        if not document:
            return
        dialog = Adw.AlertDialog(heading='Go to Line')
        entry = Gtk.SpinButton.new_with_range(1, max(1, document.buffer.get_line_count()), 1)
        entry.set_activates_default(True)
        dialog.set_extra_child(entry)
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('go', 'Go')
        dialog.set_default_response('go')
        dialog.set_response_appearance('go', Adw.ResponseAppearance.SUGGESTED)

        def answered(_d, response):
            if response == 'go':
                ok, where = document.buffer.get_iter_at_line(int(entry.get_value()) - 1)
                document.buffer.place_cursor(where)
                document.view.scroll_to_iter(where, 0.2, True, 0, 0.3)
                document.view.grab_focus()
        dialog.connect('response', answered)
        dialog.present(self)

    def _line_numbers(self, action, value):
        action.set_state(value)
        self.settings_line_numbers = value.get_boolean()
        for document in self.documents():
            document.view.set_show_line_numbers(self.settings_line_numbers)

    def _wrap(self, action, value):
        action.set_state(value)
        for document in self.documents():
            document.view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR if value.get_boolean() else Gtk.WrapMode.NONE)

    def set_zoom(self, zoom):
        self.zoom = min(3.0, max(0.5, zoom))
        self.css.load_from_string(f'.texteditor-view {{ font-size: {14 * self.zoom:.0f}px; }}')

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text)))


def folder_of(file):
    """the folder a file is in, ~ for the home folder"""
    parent = file.get_parent() if file else None
    path = parent.get_path() if parent else None
    if not path:
        return ''
    home = GLib.get_home_dir()
    return '~' + path[len(home):] if path == home or path.startswith(home + '/') else path


class EditorApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, 'style.css'))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

    def _window(self):
        window = self.get_active_window()
        if not window:
            window = EditorWindow(self)
            window.set_zoom(1.0)
        return window

    def do_activate(self):
        window = self._window()
        if not window.documents():
            window.new_document()
        window.present()

    def do_open(self, files, _n, _hint):
        window = self._window()
        for file in files:
            window.open_file(file)
        window.present()


def main(argv=None):
    return EditorApp().run(argv or sys.argv)
