"""Contacts Hoeen: contacts like macOS's Contacts app, in the MacTahoe look, in the address books of
evolution-data-server (store.py): Personal on this computer and those of the accounts in Settings, which sync.

Three columns as on the Mac: the address books (all of them first), the contacts of the chosen one (by family name,
under their letters, with a search), the chosen contact's card: its photo or initials, phone numbers, e-mail addresses
(one click writes a mail), addresses (one click shows the map), birthday, websites, note. Edit changes it (and can move
it into another address book), + makes one, .vcf files are imported (opened, or Import…) and contacts exported."""

import datetime
import os
import sys
import urllib.parse

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

from . import store as st  # noqa: E402
from .i18n import _  # noqa: E402

APP_ID = 'io.github.rettungsreifen.Contacts'
HERE = os.path.dirname(os.path.abspath(__file__))
PHOTO_SIZE = 512
BOTH_WAYS = GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE


def icon_button(icon, tooltip, callback, css=('flat',)):
    button = Gtk.Button(icon_name=icon, tooltip_text=tooltip, valign=Gtk.Align.CENTER, css_classes=list(css))
    button.connect('clicked', lambda *_: callback())
    return button


def avatar(card, size):
    """the contact's photo, else its initials on a colour of its own"""
    widget = Adw.Avatar(size=size, text=card.name or '?', show_initials=True)
    photo = card.photo
    if photo:
        try:
            widget.set_custom_image(Gdk.Texture.new_from_bytes(GLib.Bytes.new(photo)))
        except GLib.Error:
            pass
    return widget


def kind_label(kind, kinds):
    return _(dict(kinds).get(kind, 'Other'))


def address_text(parts):
    """an address as it is written in Germany and most of Europe: street, postal code and city, country"""
    _box, extended, street, city, region, code, country = parts
    lines = [line for line in (street, extended, ' '.join(p for p in (code, city) if p), region, country) if line]
    return '\n'.join(lines)


def birthday_text(birthday):
    year, month, day = birthday
    date = GLib.DateTime.new_local(year or 2000, month, day, 0, 0, 0)
    if date is None:
        return ''
    text = date.format(_('%-d %B %Y') if year else _('%-d %B'))
    if year:
        today = datetime.date.today()
        age = today.year - year - ((today.month, today.day) < (month, day))
        text += ' · ' + _('{age} years').format(age=age)
    return text


class KindRows:
    """a list of values with their kinds (phones, e-mail addresses, websites) in a preferences group, each with a
    remove button, and a row to add one"""

    def __init__(self, group, kinds, add_label, values, placeholder=''):
        self.group = group
        self.kinds = kinds
        self.rows = []
        self.placeholder = placeholder
        self.add_row = Adw.ButtonRow(title=add_label, start_icon_name='list-add-symbolic')
        self.add_row.connect('activated', lambda *_: self.add())
        group.add(self.add_row)
        for kind, value in values:
            self.add(kind, value)

    def add(self, kind=None, value=''):
        row = Adw.EntryRow(title=self.placeholder, text=value)
        if self.kinds:
            choice = Gtk.DropDown(model=Gtk.StringList.new([_(label) for _k, label in self.kinds]),
                                  valign=Gtk.Align.CENTER, css_classes=['flat'])
            choice.set_selected(next((i for i, (k, _l) in enumerate(self.kinds) if k == kind), 0))
            row.add_prefix(choice)
            row.choice = choice
        remove = icon_button('list-remove-symbolic', _('Remove'), lambda: self._remove(row))
        row.add_suffix(remove)
        self.group.remove(self.add_row)
        self.group.add(row)
        self.group.add(self.add_row)
        self.rows.append(row)
        if not value:
            row.grab_focus()

    def _remove(self, row):
        self.rows.remove(row)
        self.group.remove(row)

    def values(self):
        found = []
        for row in self.rows:
            kind = self.kinds[row.choice.get_selected()][0] if self.kinds else None
            found.append((kind, row.get_text()))
        return found


class ContactsWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=_('Contacts'), default_width=1080, default_height=700)
        self.set_size_request(380, 460)
        self.store = app.store
        self.book = None        # the chosen address book (None: all)
        self.card = None
        self.editing = False
        self.editing_new = False
        self._filling = False
        self._photo = None
        self._remember = None

        self.toasts = Adw.ToastOverlay()
        self.set_content(self.toasts)
        self.toasts.set_child(self._layout())
        self.store.connect('books-changed', lambda *_: self._fill_books())
        self.store.connect('changed', lambda *_: self.refresh())
        self._fill_books()
        self.refresh()

    # ---------- the columns ----------

    def _layout(self):
        # the address books
        self.books = Gtk.ListBox(css_classes=['navigation-sidebar'])
        self.books.set_header_func(self._book_header)
        self.books.connect('row-selected', self._book_chosen)
        books_header = Adw.HeaderBar(show_title=False)
        menu = Gio.Menu()
        menu.append(_('Import…'), 'win.import')
        menu.append(_('Export All…'), 'win.export-all')
        books_header.pack_end(Gtk.MenuButton(icon_name='view-more-symbolic', menu_model=menu,
                                             tooltip_text=_('Menu')))
        books_view = Adw.ToolbarView()
        books_view.add_top_bar(books_header)
        books_view.set_content(Gtk.ScrolledWindow(child=self.books, vexpand=True))

        # the contacts
        self.list = Gtk.ListBox(css_classes=['navigation-sidebar', 'contacts-list'])
        self.list.set_header_func(self._letter_header)
        self.list.connect('row-selected', self._card_chosen)
        self.search = Gtk.SearchEntry(placeholder_text=_('Search'), hexpand=True, margin_start=6, margin_end=6,
                                      margin_bottom=6)
        self.search.connect('search-changed', lambda *_: self._fill_list())
        list_header = Adw.HeaderBar()
        self.books_toggle = Gtk.ToggleButton(icon_name='sidebar-show-symbolic', tooltip_text=_('Address Books'),
                                             active=True)
        list_header.pack_start(self.books_toggle)
        list_header.pack_end(icon_button('list-add-symbolic', _('New Contact (Ctrl+N)'), self.new_contact, ()))
        self.list_title = Adw.WindowTitle(title=_('All Contacts'))
        list_header.set_title_widget(self.list_title)
        self.list_empty = Adw.StatusPage(icon_name='avatar-default-symbolic', css_classes=['compact'])
        self.list_stack = Gtk.Stack()
        self.list_stack.add_named(Gtk.ScrolledWindow(child=self.list, vexpand=True), 'list')
        self.list_stack.add_named(self.list_empty, 'empty')
        list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        list_box.append(self.search)
        list_box.append(self.list_stack)
        list_view = Adw.ToolbarView()
        list_view.add_top_bar(list_header)
        list_view.set_content(list_box)
        self.list_page = Adw.NavigationPage(title=_('Contacts'), child=list_view)

        # the card
        self.card_header = Adw.HeaderBar(show_title=False)
        self.edit_button = Gtk.Button(label=_('Edit'), css_classes=['pill'], valign=Gtk.Align.CENTER)
        self.edit_button.connect('clicked', lambda *_: self.edit())
        self.done_button = Gtk.Button(label=_('Done'), css_classes=['pill', 'suggested-action'],
                                      valign=Gtk.Align.CENTER)
        self.done_button.connect('clicked', lambda *_: self._save())
        self.cancel_button = Gtk.Button(label=_('Cancel'), css_classes=['pill'], valign=Gtk.Align.CENTER)
        self.cancel_button.connect('clicked', lambda *_: self._cancel())
        self.share_button = icon_button('document-send-symbolic', _('Export as vCard…'), self._export_one)
        self.delete_button = icon_button('user-trash-symbolic', _('Delete'), self._delete)
        self.card_header.pack_start(self.cancel_button)
        self.card_header.pack_end(self.done_button)
        self.card_header.pack_end(self.edit_button)
        self.card_header.pack_end(self.delete_button)
        self.card_header.pack_end(self.share_button)
        self.card_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=24, margin_bottom=36,
                                margin_start=12, margin_end=12)
        self.card_stack = Gtk.Stack()
        self.card_stack.add_named(Adw.StatusPage(icon_name='avatar-default-symbolic', title=_('No Contact'),
                                                 description=_('Choose one, or make a new one (Ctrl+N)')), 'empty')
        self.card_stack.add_named(Gtk.ScrolledWindow(child=Adw.Clamp(child=self.card_box, maximum_size=560),
                                                     vexpand=True), 'card')
        card_view = Adw.ToolbarView()
        card_view.add_top_bar(self.card_header)
        card_view.set_content(self.card_stack)
        self.card_page = Adw.NavigationPage(title=_('Contact'), child=card_view)

        self.cards_split = Adw.NavigationSplitView(sidebar=self.list_page, content=self.card_page,
                                                   min_sidebar_width=260, max_sidebar_width=340)
        self.books_split = Adw.OverlaySplitView(sidebar=books_view, content=self.cards_split,
                                                min_sidebar_width=190, max_sidebar_width=240)
        self.books_toggle.bind_property('active', self.books_split, 'show-sidebar', BOTH_WAYS)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 860sp'))
        narrow.add_setter(self.books_split, 'collapsed', True)
        self.add_breakpoint(narrow)
        phone = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 560sp'))
        phone.add_setter(self.books_split, 'collapsed', True)
        phone.add_setter(self.cards_split, 'collapsed', True)
        self.add_breakpoint(phone)

        for name, callback in (('import', self._import), ('export-all', self._export_all)):
            action = Gio.SimpleAction.new(name, None)
            action.connect('activate', lambda *_a, c=callback: c())
            self.add_action(action)
        keys = Gtk.ShortcutController(scope=Gtk.ShortcutScope.MANAGED)
        for trigger, callback in (('<Control>n', self.new_contact), ('<Control>f', self.search.grab_focus)):
            keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string(trigger),
                                           action=Gtk.CallbackAction.new(lambda *_a, c=callback: c() or True)))
        self.add_controller(keys)
        self._buttons()
        return self.books_split

    def refresh(self):
        if self.card is not None:
            self.card = self.store.find(self.card.book.uid, self.card.uid)
        self._fill_list()
        if not self.editing:
            self._show_card()

    # ---------- address books ----------

    def _fill_books(self):
        self._filling = True
        self.books.remove_all()
        rows = [(None, _('All Contacts'), 'avatar-default-symbolic')]
        for book in self.store.sorted_books():
            rows.append((book, book.name, 'x-office-address-book-symbolic'))
        for book, name, icon in rows:
            row = Gtk.ListBoxRow()
            row.book = book
            box = Gtk.Box(spacing=10)
            box.append(Gtk.Image(icon_name=icon))
            box.append(Gtk.Label(label=name, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END))
            row.set_child(box)
            self.books.append(row)
            if (book is None and self.book is None) or (book is not None and self.book is not None
                                                        and book.uid == self.book.uid):
                self.books.select_row(row)
        self._filling = False

    def _book_header(self, row, before):
        book = row.book
        if book is None:
            row.set_header(None)
            return
        group = _('On This Computer') if book.is_local else (book.group or _('Other'))
        previous = before.book if before is not None else None
        previous_group = None if previous is None else (_('On This Computer') if previous.is_local
                                                        else (previous.group or _('Other')))
        row.set_header(Gtk.Label(label=group, xalign=0, css_classes=['contacts-section'])
                       if group != previous_group else None)

    def _book_chosen(self, _list, row):
        if row is None or self._filling:
            return
        if self.editing:
            self._cancel()
        self.book = row.book
        self.card = None
        self.list_title.set_title(self.book.name if self.book else _('All Contacts'))
        self._fill_list()
        self._show_card()
        if self.books_split.get_collapsed():
            self.books_split.set_show_sidebar(False)

    # ---------- the contacts ----------

    def _shown_cards(self):
        cards = self.store.cards(self.book)
        text = self.search.get_text().strip()
        return [c for c in cards if c.matches(text)] if text else cards

    @staticmethod
    def _letter(card):
        first = (card.sort_key[0][:1] or '#').upper()
        return first if first.isalpha() else '#'

    def _fill_list(self):
        self._filling = True
        self.list.remove_all()
        cards = self._shown_cards()
        for card in cards:
            row = Gtk.ListBoxRow()
            row.card = card
            box = Gtk.Box(spacing=10, margin_top=4, margin_bottom=4)
            box.append(avatar(card, 32))
            name = Gtk.Label(xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END)
            # the family name bold, as the Mac shows it
            if card.family:
                name.set_markup(GLib.markup_escape_text(card.given + ' ' if card.given else '')
                                + '<b>' + GLib.markup_escape_text(card.family) + '</b>')
            else:
                name.set_markup('<b>' + GLib.markup_escape_text(card.name or _('No Name')) + '</b>')
            box.append(name)
            row.set_child(box)
            self.list.append(row)
            if self.card is not None and card.uid == self.card.uid and card.book is self.card.book:
                self.list.select_row(row)
        self.list_title.set_subtitle(_('{count} contacts').format(count=len(cards)) if cards else '')
        if cards:
            self.list_stack.set_visible_child_name('list')
        else:
            searching = bool(self.search.get_text().strip())
            self.list_empty.set_title(_('Nothing Found') if searching else _('No Contacts'))
            self.list_empty.set_description('' if searching else _('Make one with +, or import a vCard file (.vcf) '
                                                                   'from the menu.'))
            self.list_stack.set_visible_child_name('empty')
        self._filling = False

    def _letter_header(self, row, before):
        letter = self._letter(row.card)
        if before is None or self._letter(before.card) != letter:
            row.set_header(Gtk.Label(label=letter, xalign=0, css_classes=['contacts-letter']))
        else:
            row.set_header(None)

    def _card_chosen(self, _list, row):
        if row is None or self._filling:
            return
        if self.editing:
            self._cancel()
        self.card = row.card
        self._show_card()
        self.cards_split.set_show_content(True)

    # ---------- the card ----------

    def _buttons(self):
        chosen = self.card is not None
        writable = chosen and self.card.book.writable
        self.edit_button.set_visible(chosen and writable and not self.editing)
        self.delete_button.set_visible(chosen and writable and not self.editing)
        self.share_button.set_visible(chosen and not self.editing)
        self.done_button.set_visible(self.editing)
        self.cancel_button.set_visible(self.editing)

    def _clear(self):
        while child := self.card_box.get_first_child():
            self.card_box.remove(child)

    def _show_card(self):
        self._clear()
        self._buttons()
        card = self.card
        if card is None:
            self.card_stack.set_visible_child_name('empty')
            return
        self.card_stack.set_visible_child_name('card')
        self.card_page.set_title(card.name or _('Contact'))
        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, halign=Gtk.Align.CENTER)
        head.append(avatar(card, 96))
        head.append(Gtk.Label(label=card.name or _('No Name'), css_classes=['contacts-name'], wrap=True,
                              justify=Gtk.Justification.CENTER, selectable=True))
        line = ' · '.join(part for part in (card.job_title, card.organization if not card.is_company else '') if part)
        if line:
            head.append(Gtk.Label(label=line, css_classes=['dim-label'], wrap=True, justify=Gtk.Justification.CENTER))
        # one click: a mail, a call (an app that takes tel: links, the phone's through KDE Connect), the map
        actions = Gtk.Box(spacing=10, halign=Gtk.Align.CENTER, margin_top=10)
        if card.emails:
            actions.append(self._action('mail-send-symbolic', _('Mail'), 'mailto:' + card.emails[0][1]))
        if card.phones:
            actions.append(self._action('call-start-symbolic', _('Call'), 'tel:' + card.phones[0][1].replace(' ', '')))
        if card.addresses:
            actions.append(self._action('mark-location-symbolic', _('Map'), self._map_uri(card.addresses[0][1])))
        if actions.get_first_child() is not None:
            head.append(actions)
        self.card_box.append(head)

        group = Adw.PreferencesGroup()
        for kind, value in card.phones:
            row = Adw.ActionRow(title=kind_label(kind, st.PHONE_KINDS), subtitle=value, subtitle_selectable=True,
                                css_classes=['property'])
            row.add_suffix(icon_button('edit-copy-symbolic', _('Copy'), lambda v=value: self._copy(v)))
            group.add(row)
        for kind, value in card.emails:
            row = Adw.ActionRow(title=kind_label(kind, st.MAIL_KINDS), subtitle=value, subtitle_selectable=True,
                                css_classes=['property'])
            row.add_suffix(icon_button('mail-send-symbolic', _('Write a Mail'),
                                       lambda v=value: self._launch('mailto:' + v)))
            group.add(row)
        for kind, parts in card.addresses:
            row = Adw.ActionRow(title=kind_label(kind, st.ADDRESS_KINDS), subtitle=address_text(parts),
                                subtitle_selectable=True, subtitle_lines=0, css_classes=['property'])
            row.add_suffix(icon_button('mark-location-symbolic', _('Show on the Map'),
                                       lambda p=parts: self._launch(self._map_uri(p))))
            group.add(row)
        if card.birthday:
            group.add(Adw.ActionRow(title=_('Birthday'), subtitle=birthday_text(card.birthday),
                                    css_classes=['property']))
        for url in card.urls:
            row = Adw.ActionRow(title=_('Website'), subtitle=url, subtitle_selectable=True, css_classes=['property'])
            row.add_suffix(icon_button('external-link-symbolic', _('Open Website'),
                                       lambda u=url: self._launch(u if '://' in u else 'https://' + u)))
            group.add(row)
        if group.get_first_child() is not None:
            self.card_box.append(group)
        if card.note:
            notes = Adw.PreferencesGroup(title=_('Note'))
            box = Gtk.Box(css_classes=['card'])
            box.append(Gtk.Label(label=card.note, xalign=0, wrap=True, selectable=True, margin_top=12,
                                 margin_bottom=12, margin_start=12, margin_end=12))
            notes.add(box)
            self.card_box.append(notes)
        self.card_box.append(Gtk.Label(label=_('In “{book}”').format(book=card.book.name),
                                       css_classes=['dim-label', 'caption']))

    def _action(self, icon, label, uri):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        button = Gtk.Button(icon_name=icon, tooltip_text=label, css_classes=['circular', 'contacts-action'],
                            halign=Gtk.Align.CENTER)
        button.connect('clicked', lambda *_: self._launch(uri))
        box.append(button)
        box.append(Gtk.Label(label=label, css_classes=['caption']))
        return box

    @staticmethod
    def _map_uri(parts):
        """the address in the maps on the web (OpenStreetMap: no app needed, no account)"""
        query = ', '.join(part for part in (parts[2], ' '.join(p for p in (parts[5], parts[3]) if p), parts[6]) if part)
        return 'https://www.openstreetmap.org/search?query=' + urllib.parse.quote(query)

    def _launch(self, uri):
        Gtk.UriLauncher(uri=uri).launch(self, None, None)

    def _copy(self, text):
        self.get_clipboard().set(text)
        self.toast(_('Copied'))

    # ---------- editing ----------

    def new_contact(self):
        if self.editing:
            self._cancel()
        if not self.store.writable_books():
            self.toast(_('No address book to write to'))
            return
        self.card = None
        self.list.unselect_all()
        self.edit(new=True)

    def edit(self, new=False):
        card = None if new else self.card
        if not new and card is None:
            return
        self.editing, self.editing_new = True, new
        self._photo = None    # unchanged
        self._clear()
        self._buttons()
        self.delete_button.set_visible(False)
        self.card_stack.set_visible_child_name('card')
        self.card_page.set_title(_('New Contact') if new else (card.name or _('Contact')))

        # the photo: chosen, or taken away
        photo_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, halign=Gtk.Align.CENTER)
        self.edit_avatar = Adw.Avatar(size=96, text=card.name if card else '', show_initials=True)
        if card and card.photo:
            try:
                self.edit_avatar.set_custom_image(Gdk.Texture.new_from_bytes(GLib.Bytes.new(card.photo)))
            except GLib.Error:
                pass
        photo_box.append(self.edit_avatar)
        photo_buttons = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        photo_buttons.append(Gtk.Button(label=_('Choose Photo…'), css_classes=['pill', 'small']))
        photo_buttons.get_first_child().connect('clicked', lambda *_: self._choose_photo())
        remove_photo = Gtk.Button(label=_('Remove'), css_classes=['pill', 'small'])
        remove_photo.connect('clicked', lambda *_: self._set_photo(b''))
        photo_buttons.append(remove_photo)
        photo_box.append(photo_buttons)
        self.card_box.append(photo_box)

        names = Adw.PreferencesGroup()
        self.edit_given = Adw.EntryRow(title=_('First Name'), text=card.given if card else '')
        self.edit_family = Adw.EntryRow(title=_('Last Name'), text=card.family if card else '')
        self.edit_organization = Adw.EntryRow(title=_('Company'), text=card.organization if card else '')
        self.edit_title = Adw.EntryRow(title=_('Job Title'), text=card.job_title if card else '')
        for row in (self.edit_given, self.edit_family, self.edit_organization, self.edit_title):
            names.add(row)
        self.card_box.append(names)

        phones = Adw.PreferencesGroup(title=_('Phone'))
        self.edit_phones = KindRows(phones, st.PHONE_KINDS, _('Add Phone Number'), card.phones if card else [],
                                    _('Phone Number'))
        self.card_box.append(phones)
        mails = Adw.PreferencesGroup(title=_('E-Mail'))
        self.edit_mails = KindRows(mails, st.MAIL_KINDS, _('Add E-Mail Address'), card.emails if card else [],
                                   _('E-Mail Address'))
        self.card_box.append(mails)

        # addresses: street, postal code and city, country
        self.address_group = Adw.PreferencesGroup(title=_('Address'))
        self.edit_addresses = []
        self.add_address_row = Adw.ButtonRow(title=_('Add Address'), start_icon_name='list-add-symbolic')
        self.add_address_row.connect('activated', lambda *_: self._add_address())
        self.address_group.add(self.add_address_row)
        for kind, parts in (card.addresses if card else []):
            self._add_address(kind, parts)
        self.card_box.append(self.address_group)

        more = Adw.PreferencesGroup()
        self.edit_birthday = Adw.EntryRow(title=_('Birthday (DD.MM.YYYY)'))
        if card and card.birthday:
            year, month, day = card.birthday
            self.edit_birthday.set_text(f'{day:02d}.{month:02d}.' + (f'{year}' if year else ''))
        more.add(self.edit_birthday)
        self.edit_url = Adw.EntryRow(title=_('Website'), text=(card.urls or [''])[0] if card else '')
        more.add(self.edit_url)
        # the address book: where a new one goes; another one moves it there
        self.edit_books = self.store.writable_books()
        current = card.book if card else self.book if self.book in self.edit_books else self.store.default_book()
        self.edit_book = Adw.ComboRow(title=_('Address Book'), model=Gtk.StringList.new(
            [book.name for book in self.edit_books]), visible=len(self.edit_books) > 1)
        if current in self.edit_books:
            self.edit_book.set_selected(self.edit_books.index(current))
        more.add(self.edit_book)
        self.card_box.append(more)

        note = Adw.PreferencesGroup(title=_('Note'))
        self.edit_note = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=10, bottom_margin=10,
                                      left_margin=10, right_margin=10, height_request=90,
                                      css_classes=['card', 'contacts-note'])
        self.edit_note.get_buffer().set_text(card.note if card else '')
        note.add(self.edit_note)
        self.card_box.append(note)
        self.edit_given.grab_focus()
        self.cards_split.set_show_content(True)

    def _add_address(self, kind=None, parts=None):
        parts = parts or [''] * 7
        rows = {}
        choice = Gtk.DropDown(model=Gtk.StringList.new([_(label) for _k, label in st.ADDRESS_KINDS]),
                              valign=Gtk.Align.CENTER, css_classes=['flat'])
        choice.set_selected(next((i for i, (k, _l) in enumerate(st.ADDRESS_KINDS) if k == kind), 0))
        for key, title, index in (('street', _('Street'), 2), ('code', _('Postal Code'), 5), ('city', _('City'), 3),
                                  ('country', _('Country'), 6)):
            rows[key] = Adw.EntryRow(title=title, text=parts[index])
        rows['street'].add_prefix(choice)
        remove = icon_button('list-remove-symbolic', _('Remove'), lambda: self._remove_address(entry))
        rows['street'].add_suffix(remove)
        entry = {'rows': rows, 'choice': choice, 'parts': list(parts)}
        self.address_group.remove(self.add_address_row)
        for row in rows.values():
            self.address_group.add(row)
        self.address_group.add(self.add_address_row)
        self.edit_addresses.append(entry)

    def _remove_address(self, entry):
        self.edit_addresses.remove(entry)
        for row in entry['rows'].values():
            self.address_group.remove(row)

    def _choose_photo(self):
        images = Gtk.FileFilter(name=_('Pictures'))
        images.add_mime_type('image/*')
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(images)
        dialog = Gtk.FileDialog(title=_('Choose a Photo'), filters=filters)

        def chosen(dialog, result):
            try:
                path = dialog.open_finish(result).get_path()
            except GLib.Error:
                return
            try:
                photo = self._square_png(path)
            except GLib.Error:
                self.toast(_('That is no picture'))
                return
            self._set_photo(photo)
        dialog.open(self, None, chosen)

    @staticmethod
    def _square_png(path):
        """the middle square of a picture (turned as the camera held it), at most PHOTO_SIZE pixels, as PNG: vCards
        keep the photo in themselves"""
        pixbuf = GdkPixbuf.Pixbuf.new_from_file(path)
        pixbuf = pixbuf.apply_embedded_orientation() or pixbuf
        side = min(pixbuf.get_width(), pixbuf.get_height())
        square = pixbuf.new_subpixbuf((pixbuf.get_width() - side) // 2, (pixbuf.get_height() - side) // 2, side, side)
        size = min(side, PHOTO_SIZE)
        _ok, data = square.scale_simple(size, size, GdkPixbuf.InterpType.BILINEAR).save_to_bufferv('png', [], [])
        return bytes(data)

    def _set_photo(self, data):
        self._photo = data
        if data:
            self.edit_avatar.set_custom_image(Gdk.Texture.new_from_bytes(GLib.Bytes.new(data)))
        else:
            self.edit_avatar.set_custom_image(None)

    def _birthday(self):
        """(year or None, month, day) from DD.MM.YYYY, DD.MM., or YYYY-MM-DD; None when empty; False when wrong"""
        text = self.edit_birthday.get_text().strip()
        if not text:
            return None
        try:
            if '-' in text:
                year, month, day = (int(part) for part in text.split('-'))
            else:
                parts = [part for part in text.split('.')]
                day, month = int(parts[0]), int(parts[1])
                year = int(parts[2]) if len(parts) > 2 and parts[2].strip() else None
            datetime.date(year or 2000, month, day)
        except (ValueError, IndexError):
            return False
        return year, month, day

    def _save(self):
        birthday = self._birthday()
        if birthday is False:
            self.edit_birthday.add_css_class('error')
            self.toast(_('The birthday isn\'t a date'))
            return
        buffer = self.edit_note.get_buffer()
        addresses = []
        for entry in self.edit_addresses:
            parts = list(entry['parts'])
            for key, index in (('street', 2), ('code', 5), ('city', 3), ('country', 6)):
                parts[index] = entry['rows'][key].get_text()
            addresses.append((st.ADDRESS_KINDS[entry['choice'].get_selected()][0], parts))
        fields = dict(given=self.edit_given.get_text().strip(), family=self.edit_family.get_text().strip(),
                      organization=self.edit_organization.get_text().strip(),
                      job_title=self.edit_title.get_text().strip(), phones=self.edit_phones.values(),
                      emails=self.edit_mails.values(), addresses=addresses,
                      urls=[self.edit_url.get_text()] if self.edit_url.get_text().strip() else [],
                      birthday=birthday, note=buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False),
                      photo=self._photo)
        if not (fields['given'] or fields['family'] or fields['organization']):
            self.toast(_('A contact needs a name or a company'))
            return
        book = self.edit_books[self.edit_book.get_selected()] if self.edit_books else None
        try:
            if self.editing_new:
                if fields['photo'] is None:
                    fields['photo'] = b''
                uid = self.store.add(book, fields)
                self._remember = (book.uid, uid)
            elif book is not None and book is not self.card.book:
                uid = self.store.move(self.card, book, fields)
                self._remember = (book.uid, uid)
                self.toast(_('Moved to “{book}”').format(book=book.name))
            else:
                self.store.change(self.card, fields)
                self._remember = (self.card.book.uid, self.card.uid)
        except GLib.Error as error:
            self.toast(_('Not saved: {error}').format(error=error.message))
            return
        self.editing = False
        # the address book's view brings the change a moment later: then it is chosen
        GLib.timeout_add(400, self._select_remembered)
        self._show_card()

    def _select_remembered(self):
        book_uid, uid = self._remember
        card = self.store.find(book_uid, uid)
        if card is not None:
            self.card = card
            self.refresh()
        return GLib.SOURCE_REMOVE

    def _cancel(self):
        self.editing = False
        self._show_card()

    def _delete(self):
        card = self.card
        if card is None:
            return
        dialog = Adw.AlertDialog(heading=_('Delete “{name}”?').format(name=card.name or _('No Name')),
                                 body=_('It is deleted from “{book}”, and where that syncs to.').format(
                                     book=card.book.name))
        dialog.add_response('cancel', _('Cancel'))
        dialog.add_response('delete', _('Delete'))
        dialog.set_response_appearance('delete', Adw.ResponseAppearance.DESTRUCTIVE)

        def answered(_dialog, response):
            if response != 'delete':
                return
            try:
                self.store.remove(card)
            except GLib.Error as error:
                self.toast(_('Not deleted: {error}').format(error=error.message))
                return
            self.card = None
            self.refresh()
        dialog.connect('response', answered)
        dialog.present(self)

    # ---------- vCard files ----------

    def import_file(self, file):
        book = self.book if self.book is not None and self.book.writable else self.store.default_book()
        if book is None:
            self.toast(_('No address book to write to'))
            return
        try:
            _ok, data, _etag = file.load_contents(None)
            count = self.store.import_vcf(book, data.decode('utf-8', 'replace'))
        except GLib.Error as error:
            self.toast(_('Not imported: {error}').format(error=error.message))
            return
        self.toast(_('{count} contacts imported into “{book}”').format(count=count, book=book.name) if count
                   else _('No contacts in this file'))

    def _import(self):
        cards = Gtk.FileFilter(name=_('vCard Files'))
        for mime in ('text/vcard', 'text/x-vcard', 'text/directory'):
            cards.add_mime_type(mime)
        cards.add_pattern('*.vcf')
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(cards)
        dialog = Gtk.FileDialog(title=_('Import Contacts'), filters=filters)

        def chosen(dialog, result):
            try:
                self.import_file(dialog.open_finish(result))
            except GLib.Error:
                return
        dialog.open(self, None, chosen)

    def _export(self, cards, name):
        dialog = Gtk.FileDialog(title=_('Export as vCard'), initial_name=name + '.vcf')

        def chosen(dialog, result):
            try:
                file = dialog.save_finish(result)
            except GLib.Error:
                return
            try:
                file.replace_contents(self.store.export(cards).encode(), None, False,
                                      Gio.FileCreateFlags.REPLACE_DESTINATION, None)
            except GLib.Error as error:
                self.toast(_('Not saved: {error}').format(error=error.message))
                return
            self.toast(_('Saved as {name}').format(name=file.get_basename()))
        dialog.save(self, None, chosen)

    def _export_one(self):
        if self.card is not None:
            self._export([self.card], self.card.name or _('Contact'))

    def _export_all(self):
        cards = self._shown_cards()
        if cards:
            self._export(cards, self.book.name if self.book else _('Contacts'))

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=text, timeout=4))


class ContactsApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.store = None

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, 'style.css'))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        quit_action = Gio.SimpleAction.new('quit', None)
        quit_action.connect('activate', lambda *_: self.quit())
        self.add_action(quit_action)
        self.set_accels_for_action('app.quit', ['<Control>q'])
        self.set_accels_for_action('window.close', ['<Control>w'])
        self.store = st.Store()

    def _window(self):
        return self.get_active_window() or ContactsWindow(self)

    def do_activate(self):
        self._window().present()

    def do_open(self, files, n_files, hint):
        window = self._window()
        window.present()
        # the address books are connected a moment after the start
        GLib.timeout_add(800, lambda: [window.import_file(file) for file in files] and GLib.SOURCE_REMOVE)


def main(argv=None):
    GLib.set_application_name(_('Contacts'))
    return ContactsApp().run(argv or sys.argv)
