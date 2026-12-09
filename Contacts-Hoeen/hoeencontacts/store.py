"""The address books and their contacts, from evolution-data-server: the same address books GNOME's apps use (Personal
on this computer, those of the accounts in Settings' Internet Accounts, which sync), so the Calendar shows their
birthdays (EDS's Birthdays & Anniversaries calendar) and a contact made here reaches the phone through a synced one.

A contact is a vCard; it is read and written through its attributes (EBookContacts' VCard API: PyGObject can't hand
EContact's typed getters and setters a value), so whatever another app put into it stays."""

import base64
import re

import gi

gi.require_version('EDataServer', '1.2')
gi.require_version('EBook', '1.2')
gi.require_version('EBookContacts', '1.2')
from gi.repository import EBook, EBookContacts, EDataServer, Gio, GLib, GObject  # noqa: E402

ADDRESS_BOOK = EDataServer.SOURCE_EXTENSION_ADDRESS_BOOK
CHANGED_DELAY_MSEC = 150
NONE = EBookContacts.BookOperationFlags.NONE

# the kinds of phone numbers, e-mail addresses and addresses offered, as vCard 3.0 TYPEs
PHONE_KINDS = [('CELL', 'Mobile'), ('HOME', 'Home'), ('WORK', 'Work'), ('MAIN', 'Main'), ('FAX', 'Fax'),
               ('OTHER', 'Other')]
MAIL_KINDS = [('HOME', 'Home'), ('WORK', 'Work'), ('OTHER', 'Other')]
ADDRESS_KINDS = [('HOME', 'Home'), ('WORK', 'Work'), ('OTHER', 'Other')]


def vcard_text(contact):
    """a contact as vCard 3.0 text (EDS 3.58 took the format argument away)"""
    try:
        return contact.to_string()
    except TypeError:
        return contact.to_string(EBookContacts.VCardFormat.V30)


def split_vcards(text):
    """the vCards in a .vcf file"""
    return re.findall(r'BEGIN:VCARD.*?END:VCARD', text.replace('\r\n', '\n'), re.S | re.I)


def _kind(attribute, kinds):
    """the first of an attribute's TYPEs we know (PREF and VOICE aside), else the last of the kinds"""
    types = [t.upper() for t in attribute.get_param('TYPE') or []]
    for value, _label in kinds:
        if value in types:
            return value
    return kinds[-1][0]


class Card:
    """a contact, as the app shows and edits it"""

    def __init__(self, book, contact):
        self.book = book
        self.contact = contact

    def _values(self, name):
        attribute = self.contact.get_attribute(name)
        return attribute.get_values() if attribute is not None else []

    def _value(self, name):
        values = self._values(name)
        return values[0] if values else ''

    @property
    def uid(self):
        return self._value('UID')

    @property
    def family(self):
        return (self._values('N') + [''])[0]

    @property
    def given(self):
        values = self._values('N')
        return values[1] if len(values) > 1 else ''

    @property
    def full_name(self):
        return self._value('FN')

    @property
    def organization(self):
        return self._value('ORG')

    @property
    def job_title(self):
        return self._value('TITLE')

    @property
    def is_company(self):
        return not (self.given or self.family) and bool(self.organization)

    @property
    def name(self):
        """what the list shows: the person's name, or the company's"""
        person = ' '.join(part for part in (self.given, self.family) if part)
        return person or self.full_name or self.organization or ''

    @property
    def sort_key(self):
        """by family name, as the Mac sorts them (then the given one); companies by their name"""
        first = self.family or self.given or self.full_name or self.organization or ''
        return (first.casefold(), self.given.casefold(), self.organization.casefold())

    @property
    def initials(self):
        if self.given or self.family:
            return ''.join(part[:1] for part in (self.given, self.family) if part).upper()
        return (self.name[:1] or '?').upper()

    def _list(self, name, kinds):
        found = []
        for attribute in self.contact.get_attributes():
            if attribute.get_name().upper() == name:
                values = attribute.get_values()
                if any(values):
                    found.append((_kind(attribute, kinds), values if name == 'ADR' else values[0]))
        return found

    @property
    def phones(self):
        return self._list('TEL', PHONE_KINDS)

    @property
    def emails(self):
        return self._list('EMAIL', MAIL_KINDS)

    @property
    def addresses(self):
        """[(kind, [post office box, extended, street, city, region, postal code, country])]"""
        return [(kind, (list(parts) + [''] * 7)[:7]) for kind, parts in self._list('ADR', ADDRESS_KINDS)]

    @property
    def urls(self):
        return [value for _kind, value in self._list('URL', [('OTHER', '')])]

    @property
    def birthday(self):
        """(year or None, month, day), or None"""
        text = self._value('BDAY').strip()
        match = re.match(r'(\d{4}|--)-?(\d{2})-?(\d{2})', text)
        if not match:
            return None
        year = int(match.group(1)) if match.group(1) != '--' else None
        return year, int(match.group(2)), int(match.group(3))

    @property
    def note(self):
        return self._value('NOTE')

    @property
    def photo(self):
        """the photo's bytes, or None"""
        attribute = self.contact.get_attribute('PHOTO')
        if attribute is None:
            return None
        value = (attribute.get_values() or [''])[0]
        if [v.lower() for v in attribute.get_param('VALUE') or []] == ['uri'] or value.startswith('file:'):
            try:
                return Gio.File.new_for_uri(value).load_contents(None)[1]
            except GLib.Error:
                return None
        try:
            return base64.b64decode(value) if value else None
        except ValueError:
            return None

    def matches(self, text):
        text = text.casefold()
        fields = [self.name, self.full_name, self.organization, self.job_title, self.note]
        fields += [value for _kind, value in self.phones + self.emails]
        fields += [' '.join(parts) for _kind, parts in self.addresses]
        return any(text in (field or '').casefold() for field in fields)


def make_contact(fields, contact=None):
    """a contact with the fields the editor has (given, family, organization, job_title, phones, emails, addresses,
    urls, birthday, note, photo: bytes, None to keep it, b'' to take it away), into contact (to keep its UID and what
    the editor doesn't know) or a new one"""
    if contact is None:
        contact = EBookContacts.Contact.new_from_vcard('BEGIN:VCARD\nVERSION:3.0\nEND:VCARD')
    for name in ('N', 'FN', 'ORG', 'TITLE', 'TEL', 'EMAIL', 'ADR', 'URL', 'BDAY', 'NOTE', 'X-EVOLUTION-FILE-AS'):
        contact.remove_attributes(None, name)

    def add(name, values, kind=None):
        attribute = EBookContacts.VCardAttribute.new(None, name)
        if kind:
            attribute.add_param_with_value(EBookContacts.VCardAttributeParam.new('TYPE'), kind)
        for value in values:
            attribute.add_value(value)
        contact.append_attribute(attribute)

    given, family = fields.get('given', ''), fields.get('family', '')
    organization = fields.get('organization', '')
    full = ' '.join(part for part in (given, family) if part) or organization
    add('N', [family, given, '', '', ''])
    add('FN', [full])
    # how Evolution and GNOME Contacts sort it: "Family, Given"
    add('X-EVOLUTION-FILE-AS', [', '.join(part for part in (family, given) if part) or organization])
    if organization:
        add('ORG', [organization])
    if fields.get('job_title'):
        add('TITLE', [fields['job_title']])
    for kind, value in fields.get('phones', []):
        if value.strip():
            add('TEL', [value.strip()], kind)
    for kind, value in fields.get('emails', []):
        if value.strip():
            add('EMAIL', [value.strip()], kind)
    for kind, parts in fields.get('addresses', []):
        if any(part.strip() for part in parts):
            add('ADR', [part.strip() for part in parts], kind)
    for url in fields.get('urls', []):
        if url.strip():
            add('URL', [url.strip()])
    birthday = fields.get('birthday')
    if birthday:
        year, month, day = birthday
        add('BDAY', [f'{year:04d}-{month:02d}-{day:02d}' if year else f'--{month:02d}-{day:02d}'])
    if fields.get('note', '').strip():
        add('NOTE', [fields['note'].strip()])
    photo = fields.get('photo')
    if photo is not None:
        contact.remove_attributes(None, 'PHOTO')
        if photo:
            attribute = EBookContacts.VCardAttribute.new(None, 'PHOTO')
            attribute.add_param_with_value(EBookContacts.VCardAttributeParam.new('ENCODING'), 'b')
            attribute.add_param_with_value(EBookContacts.VCardAttributeParam.new('TYPE'),
                                           'PNG' if photo.startswith(b'\x89PNG') else 'JPEG')
            attribute.add_value(base64.b64encode(photo).decode())
            contact.append_attribute(attribute)
    return contact


class Book:
    """an address book (an EDS source)"""

    def __init__(self, store, source, group):
        self.store = store
        self.source = source
        self.uid = source.get_uid()
        self.group = group
        self.client = None
        self.view = None
        self.read_only = True
        self.cards = {}

    @property
    def name(self):
        return self.source.get_display_name()

    @property
    def writable(self):
        return self.client is not None and not self.read_only

    @property
    def is_local(self):
        return self.source.get_extension(ADDRESS_BOOK).get_backend_name() == 'local'


class Store(GObject.Object):
    """the address books: 'books-changed' when one comes, goes or changes, 'changed' when contacts do"""

    __gsignals__ = {
        'books-changed': (GObject.SignalFlags.RUN_LAST, None, ()),
        'changed': (GObject.SignalFlags.RUN_LAST, None, ()),
    }

    def __init__(self):
        super().__init__()
        self.books = {}
        self._changed_id = 0
        self._cancellable = Gio.Cancellable()
        self.registry = EDataServer.SourceRegistry.new_sync(None)
        for signal in ('source-added', 'source-removed', 'source-changed', 'source-enabled', 'source-disabled'):
            self.registry.connect(signal, lambda *_: self._reload())
        self._reload()

    def _group(self, source):
        parent = self.registry.ref_source(source.get_parent()) if source.get_parent() else None
        return parent.get_display_name() if parent else ''

    def _reload(self):
        sources = {s.get_uid(): s for s in self.registry.list_sources(ADDRESS_BOOK) if s.get_enabled()}
        for uid in list(self.books):
            if uid not in sources:
                book = self.books.pop(uid)
                if book.view:
                    book.view.stop()
        for uid, source in sources.items():
            if uid not in self.books:
                book = Book(self, source, self._group(source))
                self.books[uid] = book
                EBook.BookClient.connect(source, 30, self._cancellable, self._connected, book)
            else:
                self.books[uid].group = self._group(source)
        self._changed()
        self.emit('books-changed')

    def _connected(self, source, result, book):
        try:
            client = EBook.BookClient.connect_finish(result)
        except GLib.Error as error:
            print(f'address book {book.name}: {error.message}')
            return
        if self.books.get(book.uid) is not book:
            return
        book.client = client
        book.read_only = client.is_readonly()
        GObject.Object.connect(client, 'notify::readonly', lambda *_: self._readonly_changed(book))
        query = EBookContacts.BookQuery.any_field_contains('').to_string()
        client.get_view(query, self._cancellable, self._got_view, book)
        self.emit('books-changed')

    def _readonly_changed(self, book):
        book.read_only = book.client.is_readonly()
        self.emit('books-changed')

    def _got_view(self, client, result, book):
        try:
            _ok, view = client.get_view_finish(result)
        except GLib.Error:
            return
        book.view = view

        def added(_view, contacts):
            for contact in contacts:
                card = Card(book, contact)
                book.cards[card.uid] = card
            self._changed()

        def removed(_view, uids):
            for uid in uids:
                book.cards.pop(uid, None)
            self._changed()
        view.connect('objects-added', added)
        view.connect('objects-modified', added)
        view.connect('objects-removed', removed)
        view.start()

    def _changed(self):
        if not self._changed_id:
            self._changed_id = GLib.timeout_add(CHANGED_DELAY_MSEC, self._emit_changed)

    def _emit_changed(self):
        self._changed_id = 0
        self.emit('changed')
        return GLib.SOURCE_REMOVE

    # ---------- what the app asks ----------

    def sorted_books(self):
        return sorted(self.books.values(), key=lambda b: (not b.is_local, b.group.casefold(), b.name.casefold()))

    def writable_books(self):
        return [b for b in self.sorted_books() if b.writable]

    def default_book(self):
        writable = self.writable_books()
        default = self.registry.ref_default_address_book()
        for book in writable:
            if default is not None and book.uid == default.get_uid():
                return book
        return writable[0] if writable else None

    def cards(self, book=None):
        books = [book] if book is not None else self.books.values()
        found = [card for b in books for card in b.cards.values()]
        return sorted(found, key=lambda c: c.sort_key)

    def find(self, book_uid, uid):
        book = self.books.get(book_uid)
        return book.cards.get(uid) if book else None

    # ---------- changes ----------

    def add(self, book, fields):
        contact = make_contact(fields)
        _ok, uid = book.client.add_contact_sync(contact, NONE, None)
        return uid

    def change(self, card, fields):
        contact = make_contact(fields, EBookContacts.Contact.new_from_vcard(vcard_text(card.contact)))
        card.book.client.modify_contact_sync(contact, NONE, None)

    def move(self, card, book, fields):
        """into another address book: made there with all it has, then out of the one it was in"""
        contact = make_contact(fields, EBookContacts.Contact.new_from_vcard(vcard_text(card.contact)))
        contact.remove_attributes(None, 'UID')
        _ok, uid = book.client.add_contact_sync(contact, NONE, None)
        card.book.client.remove_contact_by_uid_sync(card.uid, NONE, None)
        return uid

    def remove(self, card):
        card.book.client.remove_contact_by_uid_sync(card.uid, NONE, None)

    def import_vcf(self, book, text):
        """the contacts of a .vcf file into book: how many"""
        contacts = []
        for card in split_vcards(text):
            contact = EBookContacts.Contact.new_from_vcard(card)
            contact.remove_attributes(None, 'UID')  # a new one there: importing twice makes no clash
            contacts.append(contact)
        if contacts:
            book.client.add_contacts_sync(contacts, NONE, None)
        return len(contacts)

    @staticmethod
    def export(cards):
        return ''.join(vcard_text(card.contact).replace('\r\n', '\n').rstrip('\n') + '\n' for card in cards)
