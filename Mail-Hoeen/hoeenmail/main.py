"""Mail Hoeen: e-mail like macOS's Mail, in the MacTahoe look.

The mailboxes at the side (All Inboxes, then each account's folders with their unread counts), the messages of the
one chosen (unread dot, flag, paper clip, a line of preview), the message itself: HTML in WebKit without JavaScript
and without loading anything from the internet until asked (pictures from the web tell senders that the mail was
read), plain text without WebKit. Reply, Reply All, Forward, Archive, Delete (to the Trash), flag, move; new mail
with attachments. Mail is fetched every few minutes while it is open; new mail in an inbox is announced.

Keys: Ctrl+N new message, Ctrl+R reply, Shift+Ctrl+R reply all, Shift+Ctrl+F forward, Delete, Shift+Ctrl+U unread,
Shift+Ctrl+L flag, Ctrl+F search, F5 fetch.
"""

import os
import re
import threading
import time

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

from . import accounts as account_store  # noqa: E402
from . import engine, message as messages  # noqa: E402
from .store import Store  # noqa: E402

APP_ID = 'io.github.rettungsreifen.Mail'
HERE = os.path.dirname(os.path.abspath(__file__))
FETCH_EVERY = 3 * 60
READ_AFTER_MS = 1200
ROLE_ICONS = {'inbox': 'mail-inbox-symbolic', 'sent': 'mail-send-symbolic', 'drafts': 'document-edit-symbolic',
              'trash': 'user-trash-symbolic', 'archive': 'folder-symbolic', 'junk': 'mail-mark-junk-symbolic',
              'all': 'mail-inbox-symbolic', '': 'folder-symbolic'}
ROLE_NAMES = {'inbox': 'Inbox', 'sent': 'Sent', 'drafts': 'Drafts', 'trash': 'Trash', 'archive': 'Archive',
              'junk': 'Junk', 'all': 'All Mail'}
ROLE_ORDER = ('inbox', 'drafts', 'sent', 'archive', 'all', 'junk', 'trash', '')
# WebKit's content filter (its regular expressions know no alternatives: one rule per kind of address)
BLOCK_REMOTE = '[' + ', '.join('{"trigger": {"url-filter": "%s"}, "action": {"type": "block"}}' % pattern
                               for pattern in ('^https?://', '^ftp://', '^wss?://', '^//')) + ']'
# and before WebKit sees it: what would load from the internet points nowhere (the filter's backstop)
REMOTE_ATTRIBUTE = re.compile(r'(?i)\b(src|srcset|background|poster|data|href)(\s*=\s*["\']?\s*)((https?:|ftp:)?//)')
REMOTE_CSS = re.compile(r'(?i)url\(\s*(["\']?)\s*(https?:|ftp:)?//')
REMOTE_IMPORT = re.compile(r'(?i)@import')


def without_remote(markup):
    """links stay (they open in the browser when clicked); pictures, styles and frames from the web don't load"""
    def attribute(match):
        name = match.group(1).lower()
        return match.group(0) if name == 'href' else f'data-hoeen-blocked-{name}{match.group(2)}{match.group(3)}'
    markup = re.sub(r'(?is)<link\b[^>]*>', '', markup)
    markup = REMOTE_ATTRIBUTE.sub(attribute, markup)
    markup = REMOTE_CSS.sub(r'url(\1about:blank#', markup)
    return REMOTE_IMPORT.sub('@hoeen-blocked-import', markup)


def when(timestamp):
    """“14:05” today, “Yesterday”, the weekday this week, else the date"""
    moment = time.localtime(timestamp)
    now = time.localtime()
    days = (time.mktime(now[:3] + (0, 0, 0) + now[6:]) - time.mktime(moment[:3] + (0, 0, 0) + moment[6:])) // 86400
    if days <= 0:
        return time.strftime('%H:%M', moment)
    if days == 1:
        return 'Yesterday'
    if days < 7:
        return time.strftime('%A', moment)
    return time.strftime('%d.%m.%y', moment)


class Row(GObject.Object):
    __gtype_name__ = 'HoeenMailRow'

    seen = GObject.Property(type=bool, default=True)
    flagged = GObject.Property(type=bool, default=False)

    def __init__(self, data):
        super().__init__()
        self.data = data
        self.seen = bool(data['seen'])
        self.flagged = bool(data['flagged'])

    @property
    def key(self):
        return self.data['account'], self.data['folder'], self.data['uid']


class MessageTile(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, css_classes=['mail-row'])
        self.dot = Gtk.Box(css_classes=['mail-unread'], valign=Gtk.Align.START, margin_top=6)
        self.append(self.dot)
        lines = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        top = Gtk.Box(spacing=6)
        self.sender = Gtk.Label(xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END, css_classes=['mail-sender'])
        self.flag = Gtk.Image(icon_name='hoeen-mail-flag-symbolic', css_classes=['mail-flag'], visible=False)
        self.clip = Gtk.Image(icon_name='mail-attachment-symbolic', css_classes=['dim-label'], visible=False)
        self.date = Gtk.Label(css_classes=['dim-label', 'caption', 'numeric'])
        for widget in (self.sender, self.flag, self.clip, self.date):
            top.append(widget)
        lines.append(top)
        self.subject = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=['mail-subject'])
        lines.append(self.subject)
        self.preview = Gtk.Label(xalign=0, wrap=True, lines=2, ellipsize=Pango.EllipsizeMode.END,
                                 wrap_mode=Pango.WrapMode.WORD_CHAR, css_classes=['dim-label', 'mail-preview'])
        lines.append(self.preview)
        self.append(lines)
        self.row = None
        self.ids = []

    def bind(self, row):
        self.row = row
        data = row.data
        self.sender.set_label(data['sender'] or data['address'] or '(unknown)')
        self.subject.set_label(data['subject'] or '(no subject)')
        self.preview.set_label(data['preview'] or '')
        self.preview.set_visible(bool(data['preview']))
        self.date.set_label(when(data['date']))
        self.clip.set_visible(bool(data['attachments']))
        self.ids = [row.connect('notify::seen', lambda *_: self.update()),
                    row.connect('notify::flagged', lambda *_: self.update())]
        self.update()

    def update(self):
        self.dot.set_opacity(0 if self.row.seen else 1)
        self.flag.set_visible(self.row.flagged)
        if self.row.seen:
            self.sender.remove_css_class('mail-bold')
        else:
            self.sender.add_css_class('mail-bold')

    def unbind(self):
        for handler in self.ids:
            self.row.disconnect(handler)
        self.ids = []
        self.row = None


# ---------- reading ----------

class Reader(Gtk.Box):
    """one message: its header, its body (WebKit for HTML, text without it), its attachments"""

    def __init__(self, window):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = window
        self.parsed = None
        self.row = None
        self.web = None
        self.remote = False

        self.header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, css_classes=['mail-header'])
        self.from_label = Gtk.Label(xalign=0, selectable=True, wrap=True, css_classes=['title-3'])
        self.to_label = Gtk.Label(xalign=0, selectable=True, wrap=True, css_classes=['dim-label'])
        self.subject_label = Gtk.Label(xalign=0, selectable=True, wrap=True, css_classes=['heading'])
        self.date_label = Gtk.Label(xalign=0, css_classes=['dim-label', 'caption'])
        for widget in (self.from_label, self.to_label, self.subject_label, self.date_label):
            self.header.append(widget)
        self.append(self.header)

        self.remote_bar = Adw.Banner(title='Pictures from the internet are not loaded: they tell the sender you read '
                                           'this', button_label='Load', revealed=False)
        self.remote_bar.connect('button-clicked', lambda *_: self.load_remote())
        self.append(self.remote_bar)

        self.attachments = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=6,
                                       css_classes=['mail-attachments'], visible=False, row_spacing=6,
                                       column_spacing=6)
        self.append(self.attachments)

        self.text = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                 css_classes=['mail-text'], top_margin=16, bottom_margin=16, left_margin=20,
                                 right_margin=20)
        self.text_scroller = Gtk.ScrolledWindow(child=self.text, vexpand=True)
        self.body = Gtk.Stack(vexpand=True)
        self.body.add_named(self.text_scroller, 'text')
        self.append(self.body)

    def _webview(self):
        """made the first time an HTML message is shown (WebKit's processes only then)"""
        if self.web is None:
            gi.require_version('WebKit', '6.0')
            from gi.repository import WebKit
            self.WebKit = WebKit
            self.web = WebKit.WebView(vexpand=True, css_classes=['mail-web'])
            settings = self.web.get_settings()
            settings.set_enable_javascript(False)
            settings.set_enable_javascript_markup(False)
            settings.set_auto_load_images(True)
            settings.set_enable_developer_extras(False)
            settings.set_javascript_can_open_windows_automatically(False)
            self.web.connect('decide-policy', self._decide)
            self.content_manager = self.web.get_user_content_manager()
            folder = os.path.join(GLib.get_user_cache_dir(), 'hoeen-mail', 'filters')
            self.filters = WebKit.UserContentFilterStore.new(folder)
            self.block = None
            self.filters.save('block-remote', GLib.Bytes.new(BLOCK_REMOTE.encode()), None, self._filter_saved)
            self.body.add_named(self.web, 'html')
        return self.web

    def _filter_saved(self, filters, result):
        try:
            self.block = filters.save_finish(result)
            if not self.remote:
                self.content_manager.add_filter(self.block)
        except GLib.Error as error:
            print(f'Mail: the remote content filter failed: {error.message}')

    def _decide(self, _web, decision, kind):
        WebKit = self.WebKit
        if kind == WebKit.PolicyDecisionType.NAVIGATION_ACTION:
            action = decision.get_navigation_action()
            uri = action.get_request().get_uri()
            if action.get_navigation_type() == WebKit.NavigationType.LINK_CLICKED:
                decision.ignore()
                Gtk.UriLauncher.new(uri).launch(self.window, None, None)
                return True
            if not uri.startswith(('about:', 'data:')):
                decision.ignore()
                return True
        elif kind == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION:
            decision.ignore()
            return True
        return False

    def clear(self):
        self.parsed = self.row = None
        self.set_visible(False)

    def show(self, row, data):
        self.row = row
        self.parsed = parsed = messages.parse(data)
        name, address = messages.sender(parsed)
        self.from_label.set_label(f'{name} <{address}>' if name and name != address else address)
        to = ', '.join(n or a for n, a in messages.recipients(parsed))
        self.to_label.set_label(f'To: {to}' if to else '')
        self.subject_label.set_label(messages.text(parsed.get('Subject')) or '(no subject)')
        self.date_label.set_label(time.strftime('%-d %B %Y, %H:%M', time.localtime(messages.date_of(parsed))))
        self._show_attachments(parsed)
        kind, content = messages.body_of(parsed)
        self.remote = False
        if kind == 'html':
            for cid, (content_type, payload) in messages.cid_images(parsed).items():
                content = content.replace(f'cid:{cid}', f'data:{content_type};base64,' +
                                          GLib.base64_encode(payload))
            self.html = content
            web = self._webview()
            if self.block:
                self.content_manager.remove_all_filters()
                self.content_manager.add_filter(self.block)
            web.load_html(without_remote(content), None)
            self.remote_bar.set_revealed(bool(re.search(r'(?i)(src|background)\s*=\s*["\']?\s*(https?:)?//',
                                                        content)))
            self.body.set_visible_child_name('html')
        else:
            self.remote_bar.set_revealed(False)
            self.text.get_buffer().set_text(content)
            self.body.set_visible_child_name('text')
            self.text_scroller.get_vadjustment().set_value(0)
        self.set_visible(True)

    def load_remote(self):
        self.remote = True
        self.content_manager.remove_all_filters()
        self.web.load_html(self.html, None)
        self.remote_bar.set_revealed(False)

    def _show_attachments(self, parsed):
        while (child := self.attachments.get_first_child()) is not None:
            self.attachments.remove(child)
        found = messages.attachments_of(parsed)
        for name, content_type, size, part in found:
            box = Gtk.Box(spacing=6)
            box.append(Gtk.Image(gicon=Gio.content_type_get_icon(content_type)))
            box.append(Gtk.Label(label=f'{name}  ', ellipsize=Pango.EllipsizeMode.MIDDLE, max_width_chars=24))
            box.append(Gtk.Label(label=GLib.format_size(size), css_classes=['dim-label', 'caption']))
            button = Gtk.Button(child=box, css_classes=['mail-attachment'], tooltip_text='Open (it is saved to '
                                                                                         'Downloads)')
            button.connect('clicked', lambda _b, n=name, p=part: self.open_attachment(n, p))
            self.attachments.append(button)
        self.attachments.set_visible(bool(found))

    def open_attachment(self, name, part):
        folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or GLib.get_home_dir()
        stem, extension = os.path.splitext(name)
        path, number = os.path.join(folder, name), 1
        payload = part.get_payload(decode=True) or b''
        while os.path.exists(path):
            with open(path, 'rb') as existing:
                if existing.read() == payload:
                    break
            number += 1
            path = os.path.join(folder, f'{stem} {number}{extension}')
        else:
            with open(path, 'wb') as out:
                out.write(payload)
        Gtk.FileLauncher.new(Gio.File.new_for_path(path)).launch(self.window, None, None)


# ---------- writing ----------

class Composer(Adw.Window):
    def __init__(self, window, account=None, to='', cc='', subject='', body='', reply_to=None, parts=()):
        super().__init__(application=window.app, default_width=720, default_height=640, title='New Message')
        self.window = window
        self.reply_to = reply_to
        self.paths = []
        self.parts = list(parts)
        accounts = window.accounts
        self.account_list = Gtk.StringList.new([account.sender() for account in accounts])
        self.from_drop = Gtk.DropDown(model=self.account_list, hexpand=True)
        if account in accounts:
            self.from_drop.set_selected(accounts.index(account))

        header = Adw.HeaderBar(show_end_title_buttons=False, show_start_title_buttons=False)
        cancel = Gtk.Button(label='Cancel')
        cancel.connect('clicked', lambda *_: self.close())
        header.pack_start(cancel)
        self.send_button = Gtk.Button(label='Send', css_classes=['suggested-action'], tooltip_text='Send (Ctrl+Enter)')
        self.send_button.connect('clicked', lambda *_: self.send())
        header.pack_end(self.send_button)
        attach = Gtk.Button(icon_name='mail-attachment-symbolic', tooltip_text='Attach Files…')
        attach.connect('clicked', lambda *_: self.choose_files())
        header.pack_end(attach)
        self.title = Adw.WindowTitle(title=subject or 'New Message')
        header.set_title_widget(self.title)

        fields = Gtk.Grid(column_spacing=10, row_spacing=6, css_classes=['mail-fields'])
        self.to = Gtk.Entry(text=to, hexpand=True, placeholder_text='name@example.com, …')
        self.cc = Gtk.Entry(text=cc, hexpand=True)
        self.bcc = Gtk.Entry(hexpand=True)
        self.subject = Gtk.Entry(text=subject, hexpand=True)
        self.subject.connect('changed', lambda e: self.title.set_title(e.get_text() or 'New Message'))
        for index, (label, widget) in enumerate((('From', self.from_drop), ('To', self.to), ('Cc', self.cc),
                                                 ('Bcc', self.bcc), ('Subject', self.subject))):
            fields.attach(Gtk.Label(label=label, xalign=1, css_classes=['dim-label']), 0, index, 1, 1)
            fields.attach(widget, 1, index, 1, 1)
        self.chips = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=8, visible=False,
                                 margin_start=12, margin_end=12)
        self.text = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=12, bottom_margin=12, left_margin=16,
                                 right_margin=16, css_classes=['mail-compose'])
        self.text.get_buffer().set_text(body)
        self.text.get_buffer().place_cursor(self.text.get_buffer().get_start_iter())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(fields)
        box.append(self.chips)
        box.append(Gtk.Separator())
        box.append(Gtk.ScrolledWindow(child=self.text, vexpand=True))
        self.toasts = Adw.ToastOverlay(child=box)
        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.set_content(self.toasts)
        self.set_content(view)
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect('drop', lambda _t, files, _x, _y: self.attach([f.get_path() for f in files.get_files()
                                                                     if f.get_path()]) or True)
        self.add_controller(drop)
        keys = Gtk.ShortcutController(scope=Gtk.ShortcutScope.MANAGED)
        keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string('<Control>Return'),
                                       action=Gtk.CallbackAction.new(lambda *_: self.send() or True)))
        keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string('Escape'),
                                       action=Gtk.CallbackAction.new(lambda *_: self.close() or True)))
        self.add_controller(keys)
        self._show_chips()
        (self.text if to else self.to).grab_focus()

    def choose_files(self):
        dialog = Gtk.FileDialog(title='Attach Files')

        def chosen(dialog, result):
            try:
                files = dialog.open_multiple_finish(result)
            except GLib.Error:
                return
            self.attach([files.get_item(i).get_path() for i in range(files.get_n_items())])
        dialog.open_multiple(self, None, chosen)

    def attach(self, paths):
        self.paths += [path for path in paths if os.path.isfile(path) and path not in self.paths]
        self._show_chips()

    def _show_chips(self):
        while (child := self.chips.get_first_child()) is not None:
            self.chips.remove(child)
        items = [(os.path.basename(path), ('path', path)) for path in self.paths] + \
            [(name, ('part', name)) for name, _type, _data in self.parts]
        for name, what in items:
            box = Gtk.Box(spacing=4)
            box.append(Gtk.Image(icon_name='mail-attachment-symbolic'))
            box.append(Gtk.Label(label=name, ellipsize=Pango.EllipsizeMode.MIDDLE, max_width_chars=26))
            remove = Gtk.Button(icon_name='window-close-symbolic', css_classes=['flat', 'circular'])
            remove.connect('clicked', lambda _b, w=what: self._remove(w))
            box.append(remove)
            self.chips.append(box)
        self.chips.set_visible(bool(items))

    def _remove(self, what):
        kind, value = what
        if kind == 'path':
            self.paths.remove(value)
        else:
            self.parts = [part for part in self.parts if part[0] != value]
        self._show_chips()

    def send(self):
        if not self.window.accounts:
            return
        account = self.window.accounts[self.from_drop.get_selected()]
        to, cc, bcc = self.to.get_text().strip(), self.cc.get_text().strip(), self.bcc.get_text().strip()
        if not messages.addresses_in(to, cc, bcc):
            self.toasts.add_toast(Adw.Toast(title='Who is it for? Write an address into To.'))
            self.to.grab_focus()
            return
        buffer = self.text.get_buffer()
        body = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
        try:
            built = messages.build(account, to, cc, bcc, self.subject.get_text().strip(), body, self.paths,
                                   self.parts, self.reply_to)
        except (OSError, ValueError) as error:
            self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(f'Not sent: {error}')))
            return
        self.send_button.set_sensitive(False)
        self.send_button.set_label('Sending…')

        def sent(_result, error):
            if error:
                self.send_button.set_sensitive(True)
                self.send_button.set_label('Send')
                self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(error), timeout=8))
                return
            self.window.toasts.add_toast(Adw.Toast(title='Sent'))
            if self.reply_to is not None and self.window.reader.row is not None:
                self.window.after_reply(self.window.reader.row)
            self.destroy()
        self.window.worker(account).ask('send', built, done=sent)


# ---------- accounts ----------

class AccountDialog(Adw.Dialog):
    """a new account: name, address, password (or a Google account of Settings); its servers found and tried"""

    def __init__(self, window):
        super().__init__(title='Add Account', content_width=460)
        self.window = window
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(description='Your mail stays on your provider’s servers; Mail fetches it.')
        self.name = Adw.EntryRow(title='Name (what others see)')
        self.address = Adw.EntryRow(title='E-mail address')
        self.password = Adw.PasswordEntryRow(title='Password')
        for row in (self.name, self.address, self.password):
            group.add(row)
        page.add(group)
        self.address.connect('changed', lambda *_: self._address_changed())

        self.google = Adw.PreferencesGroup(title='Or a Google account of Settings → Internet Accounts')
        self.google_accounts = account_store.internet_accounts()
        self.google_rows = []
        for uid, address in self.google_accounts:
            row = Adw.ActionRow(title=address, activatable=True)
            row.add_prefix(Gtk.Image(icon_name='goa-account-google-symbolic'))
            row.add_suffix(Gtk.Image(icon_name='go-next-symbolic'))
            row.connect('activated', lambda _r, u=uid, a=address: self.add_google(u, a))
            self.google.add(row)
        self.google.set_visible(bool(self.google_accounts))
        page.add(self.google)

        self.servers = Adw.PreferencesGroup(title='Servers', visible=False)
        self.imap_host = Adw.EntryRow(title='Incoming (IMAP) server')
        self.imap_port = Adw.SpinRow.new_with_range(1, 65535, 1)
        self.imap_port.set_title('Port')
        self.smtp_host = Adw.EntryRow(title='Outgoing (SMTP) server')
        self.smtp_port = Adw.SpinRow.new_with_range(1, 65535, 1)
        self.smtp_port.set_title('Port')
        self.user = Adw.EntryRow(title='User name')
        securities = Gtk.StringList.new(['SSL/TLS', 'STARTTLS', 'None (unsafe)'])
        self.imap_security = Adw.ComboRow(title='Incoming security', model=securities)
        self.smtp_security = Adw.ComboRow(title='Outgoing security', model=securities)
        for row in (self.imap_host, self.imap_port, self.imap_security, self.smtp_host, self.smtp_port,
                    self.smtp_security, self.user):
            self.servers.add(row)
        page.add(self.servers)

        self.note = Gtk.Label(wrap=True, xalign=0, css_classes=['dim-label'], margin_start=12, margin_end=12,
                              visible=False)
        self.add_button = Gtk.Button(label='Add', css_classes=['suggested-action', 'pill'], halign=Gtk.Align.CENTER,
                                     margin_top=6, margin_bottom=18)
        self.add_button.connect('clicked', lambda *_: self.add())
        self.spinner = Adw.Spinner(visible=False, halign=Gtk.Align.CENTER)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.append(page)
        box.append(self.note)
        box.append(self.spinner)
        box.append(self.add_button)
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        view.set_content(Gtk.ScrolledWindow(child=box, propagate_natural_height=True, max_content_height=640))
        self.set_child(view)

    SECURITIES = ('ssl', 'starttls', 'none')

    def _address_changed(self):
        address = self.address.get_text().strip()
        domain = account_store.domain_of(address)
        self.note.set_visible(False)
        if domain in account_store.MICROSOFT:
            self.say('Microsoft lets mail programs in only with its own sign-in, which Mail doesn’t have yet. '
                     'Outlook.com mail can be read in the browser meanwhile.')
        elif domain in account_store.APP_PASSWORD:
            self.say(f'{domain} needs an app password here, not your usual one: make one at '
                     f'{account_store.APP_PASSWORD[domain]}.')

    def say(self, text):
        self.note.set_label(text)
        self.note.set_visible(True)

    def _fill_servers(self, imap, smtp, user):
        self.imap_host.set_text(imap[0])
        self.imap_port.set_value(imap[1])
        self.imap_security.set_selected(self.SECURITIES.index(imap[2]))
        self.smtp_host.set_text(smtp[0])
        self.smtp_port.set_value(smtp[1])
        self.smtp_security.set_selected(self.SECURITIES.index(smtp[2]))
        self.user.set_text(user)

    def _busy(self, on):
        self.spinner.set_visible(on)
        self.add_button.set_sensitive(not on)

    def add(self):
        address = self.address.get_text().strip()
        if '@' not in address or not self.password.get_text():
            self.say('Write your address and password.')
            return
        if account_store.domain_of(address) in account_store.MICROSOFT:
            return
        self._busy(True)
        servers_shown = self.servers.get_visible()
        values = None
        if servers_shown:
            values = ((self.imap_host.get_text().strip(), int(self.imap_port.get_value()),
                       self.SECURITIES[self.imap_security.get_selected()]),
                      (self.smtp_host.get_text().strip(), int(self.smtp_port.get_value()),
                       self.SECURITIES[self.smtp_security.get_selected()]), self.user.get_text().strip() or address)
        password = self.password.get_text()
        name = self.name.get_text().strip()

        def work():
            found = values or account_store.known_provider(address) or account_store.ask_ispdb(address) or \
                account_store.guess(address)
            (imap_host, imap_port, imap_security), (smtp_host, smtp_port, smtp_security), user = found
            account = account_store.Account(name=name, address=address, user=user, imap_host=imap_host,
                                            imap_port=imap_port, imap_security=imap_security, smtp_host=smtp_host,
                                            smtp_port=smtp_port, smtp_security=smtp_security)
            account.secret = lambda: ('password', password)
            problem = engine.check_account(account)
            del account.secret
            GLib.idle_add(lambda: self._checked(account, password, found, problem) and False)
        threading.Thread(target=work, daemon=True).start()

    def _checked(self, account, password, found, problem):
        self._busy(False)
        if problem:
            self.say(f'{problem}\nCheck the password, or the servers below.')
            if not self.servers.get_visible():
                self._fill_servers(*found)
                self.servers.set_visible(True)
            return
        try:
            account.set_password(password)
        except GLib.Error as error:
            self.say(f'The password couldn’t be kept in the keyring: {error.message}')
            return
        self.window.add_account(account)
        self.close()

    def add_google(self, uid, address):
        account = account_store.Account(name=self.name.get_text().strip(), address=address, user=address,
                                        imap_host='imap.gmail.com', imap_port=993, imap_security='ssl',
                                        smtp_host='smtp.gmail.com', smtp_port=465, smtp_security='ssl',
                                        auth='eds-oauth2', eds_uid=uid)
        self._busy(True)

        def work():
            problem = engine.check_account(account)
            GLib.idle_add(lambda: self._google_checked(account, problem) and False)
        threading.Thread(target=work, daemon=True).start()

    def _google_checked(self, account, problem):
        self._busy(False)
        if problem:
            self.say(problem)
            return
        self.window.add_account(account)
        self.close()


# ---------- the window ----------

class MailWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Mail', default_width=1240, default_height=800)
        self.app = app
        self.store = Store()
        self.accounts = account_store.load()
        self.workers = {}
        self.places = []
        self.place_title = 'All Inboxes'
        self.problems = {}
        self.first_sync = set()

        # mailboxes
        self.sidebar = Gtk.ListBox(css_classes=['navigation-sidebar'])
        self.sidebar.set_header_func(self._sidebar_header)
        self.sidebar.connect('row-selected', self._mailbox_chosen)
        sidebar_header = Adw.HeaderBar()
        add_account = Gtk.Button(icon_name='list-add-symbolic', tooltip_text='Add Account…')
        add_account.connect('clicked', lambda *_: AccountDialog(self).present(self))
        sidebar_header.pack_end(add_account)
        sidebar_view = Adw.ToolbarView()
        sidebar_view.add_top_bar(sidebar_header)
        sidebar_view.set_content(Gtk.ScrolledWindow(child=self.sidebar, hscrollbar_policy=Gtk.PolicyType.NEVER))

        # the list
        self.rows = Gio.ListStore(item_type=Row)
        self.selection = Gtk.SingleSelection(model=self.rows, autoselect=False, can_unselect=True)
        self.selection.connect('notify::selected-item', lambda *_: self._message_chosen())
        factory = Gtk.SignalListItemFactory()
        factory.connect('setup', lambda _f, item: item.set_child(MessageTile()))
        factory.connect('bind', lambda _f, item: item.get_child().bind(item.get_item()))
        factory.connect('unbind', lambda _f, item: item.get_child().unbind())
        self.list = Gtk.ListView(model=self.selection, factory=factory, css_classes=['navigation-sidebar',
                                                                                      'mail-list'])
        self.search = Gtk.SearchEntry(placeholder_text='Search', margin_start=8, margin_end=8, margin_top=6,
                                      margin_bottom=6)
        self.search.connect('search-changed', lambda *_: self.fill_list())
        list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        list_box.append(self.search)
        self.list_stack = Gtk.Stack(vexpand=True)
        self.list_stack.add_named(Gtk.ScrolledWindow(child=self.list), 'list')
        self.list_empty = Adw.StatusPage(icon_name='mail-inbox-symbolic', title='No Messages',
                                         css_classes=['compact'])
        self.list_stack.add_named(self.list_empty, 'empty')
        list_box.append(self.list_stack)

        # the message
        self.reader = Reader(self)
        self.reader.set_visible(False)
        self.nothing = Adw.StatusPage(icon_name='mail-unread-symbolic', title='No Message Chosen')
        reader_stack = Gtk.Stack(hexpand=True)
        reader_stack.add_named(self.nothing, 'nothing')
        reader_stack.add_named(self.reader, 'reader')
        self.reader_stack = reader_stack
        self.paned = Gtk.Paned(start_child=list_box, end_child=reader_stack, position=400, shrink_start_child=False,
                               resize_start_child=False)

        header = Adw.HeaderBar()
        self.title = Adw.WindowTitle(title='All Inboxes')
        header.set_title_widget(self.title)
        compose = Gtk.Button(icon_name='mail-message-new-symbolic', tooltip_text='New Message (Ctrl+N)')
        compose.connect('clicked', lambda *_: self.compose())
        refresh = Gtk.Button(icon_name='view-refresh-symbolic', tooltip_text='Get Mail (F5)')
        refresh.connect('clicked', lambda *_: self.fetch_all())
        header.pack_start(compose)
        header.pack_start(refresh)
        self.message_buttons = []
        for icon, tip, callback in (('user-trash-symbolic', 'Delete (Delete)', self.delete),
                                    ('hoeen-mail-archive-symbolic', 'Archive', self.archive),
                                    ('hoeen-mail-flag-symbolic', 'Flag (Shift+Ctrl+L)', self.toggle_flag),
                                    ('mail-forward-symbolic', 'Forward (Shift+Ctrl+F)', lambda: self.reply('forward')),
                                    ('mail-reply-all-symbolic', 'Reply All (Shift+Ctrl+R)', lambda: self.reply('all')),
                                    ('mail-reply-sender-symbolic', 'Reply (Ctrl+R)', lambda: self.reply('sender'))):
            button = Gtk.Button(icon_name=icon, tooltip_text=tip)
            button.connect('clicked', lambda _b, c=callback: c())
            header.pack_end(button)
            self.message_buttons.append(button)
        self.move_button = Gtk.MenuButton(icon_name='folder-symbolic', tooltip_text='Move to…')
        header.pack_end(self.move_button)
        self.message_buttons.append(self.move_button)
        self.status = Adw.Banner(revealed=False)
        content_view = Adw.ToolbarView()
        content_view.add_top_bar(header)
        content_view.add_top_bar(self.status)
        self.toasts = Adw.ToastOverlay(child=self.paned)
        content_view.set_content(self.toasts)

        self.welcome = Adw.StatusPage(icon_name='mail-send-symbolic', title='Welcome to Mail',
                                      description='Add your e-mail account to read and write your mail here.')
        welcome_button = Gtk.Button(label='Add Account…', css_classes=['pill', 'suggested-action'],
                                    halign=Gtk.Align.CENTER)
        welcome_button.connect('clicked', lambda *_: AccountDialog(self).present(self))
        self.welcome.set_child(welcome_button)
        self.main_stack = Gtk.Stack()
        self.main_stack.add_named(content_view, 'mail')
        self.main_stack.add_named(self.welcome, 'welcome')

        self.split = Adw.NavigationSplitView(sidebar=Adw.NavigationPage(child=sidebar_view, title='Mailboxes'),
                                             content=Adw.NavigationPage(child=self.main_stack, title='Mail'),
                                             min_sidebar_width=200, max_sidebar_width=280)
        self.set_content(self.split)

        keys = Gtk.ShortcutController(scope=Gtk.ShortcutScope.MANAGED)
        for trigger, callback in (('<Control>n', self.compose), ('<Control>r', lambda: self.reply('sender')),
                                  ('<Shift><Control>r', lambda: self.reply('all')),
                                  ('<Shift><Control>f', lambda: self.reply('forward')),
                                  ('Delete', self.delete), ('<Shift><Control>u', self.toggle_seen),
                                  ('<Shift><Control>l', self.toggle_flag), ('F5', self.fetch_all),
                                  ('<Control>f', lambda: self.search.grab_focus())):
            keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string(trigger),
                                           action=Gtk.CallbackAction.new(lambda *_a, c=callback: c() or True)))
        self.add_controller(keys)

        self.connect('close-request', lambda *_: self._closing() or False)
        self._update_message_buttons()
        self.fill_sidebar()
        self.main_stack.set_visible_child_name('mail' if self.accounts else 'welcome')
        for account in self.accounts:
            self.start_account(account)
        self.timer = GLib.timeout_add_seconds(FETCH_EVERY, lambda: self.fetch_all() or True)

    # ---------- accounts ----------

    def worker(self, account):
        if account.id not in self.workers:
            self.workers[account.id] = engine.Worker(account, self.store, self._changed, self._problem)
        return self.workers[account.id]

    def account(self, account_id):
        return next((account for account in self.accounts if account.id == account_id), None)

    def start_account(self, account):
        worker = self.worker(account)
        worker.ask('sync_folders', done=lambda folders, error: folders and self._folders_known(account))

    def _folders_known(self, account):
        account_store.save(self.accounts)
        self.fill_sidebar()
        self.worker(account).ask('sync', 'INBOX', done=lambda result, error: self._synced(account, 'INBOX', result))

    def add_account(self, account):
        self.accounts.append(account)
        account_store.save(self.accounts)
        self.main_stack.set_visible_child_name('mail')
        self.start_account(account)
        self.fill_sidebar()

    def remove_account(self, account):
        self.workers.pop(account.id).stop() if account.id in self.workers else None
        self.accounts.remove(account)
        account_store.save(self.accounts)
        if account.auth == 'password':
            try:
                account.forget_password()
            except GLib.Error:
                pass
        self.store.forget_account(account.id)
        self.fill_sidebar()
        if not self.accounts:
            self.main_stack.set_visible_child_name('welcome')

    def _changed(self, account_id, folder):
        if folder is None or (account_id, folder) in self.places:
            self.fill_list(keep=True)
        self._update_counts()
        return False

    def _problem(self, account_id, text):
        if text:
            self.problems[account_id] = text
        else:
            self.problems.pop(account_id, None)
        if self.problems:
            account = self.account(next(iter(self.problems)))
            self.status.set_title(f'{account.address if account else ""}: {next(iter(self.problems.values()))}')
        self.status.set_revealed(bool(self.problems))
        return False

    def fetch_all(self):
        for account in self.accounts:
            folders = {'INBOX'} | {folder for account_id, folder in self.places if account_id == account.id}
            for folder in folders:
                self.worker(account).ask('sync', folder,
                                         done=lambda r, e, a=account, f=folder: self._synced(a, f, r))

    def _synced(self, account, folder, result):
        if not result:
            return
        # new mail: announced after the first look (not what was there already)
        if folder == 'INBOX' and account.id in self.first_sync and result['new'] and not self.is_active():
            newest = result['new'][-1]
            note = Gio.Notification.new(newest['sender'] or newest['address'] or 'New Mail')
            more = f' (+{len(result["new"]) - 1})' if len(result['new']) > 1 else ''
            note.set_body(f'{newest["subject"]}{more}')
            note.set_icon(Gio.ThemedIcon.new('mail-unread-symbolic'))
            self.app.send_notification('new-mail', note)
        self.first_sync.add(account.id)

    # ---------- the sidebar ----------

    def fill_sidebar(self):
        chosen = getattr(self.sidebar.get_selected_row(), 'places', None)
        while (row := self.sidebar.get_row_at_index(0)) is not None:
            self.sidebar.remove(row)
        inboxes = [(account.id, 'INBOX') for account in self.accounts]
        if len(self.accounts) > 1:
            self._sidebar_row(inboxes, 'All Inboxes', 'mail-inbox-symbolic', 'Mailboxes')
        for account in self.accounts:
            folders = self.store.folders(account.id)
            folders.sort(key=lambda f: (ROLE_ORDER.index(f['role']) if f['role'] in ROLE_ORDER else 9,
                                        f['display'].lower()))
            for folder in folders:
                name = ROLE_NAMES.get(folder['role'], folder['display'])
                if folder['role'] == 'inbox' and len(self.accounts) > 1:
                    name = 'Inbox'
                self._sidebar_row([(account.id, folder['name'])], name, ROLE_ICONS.get(folder['role'],
                                                                                         'folder-symbolic'),
                                  account.address, account=account)
        selected = None
        for index in range(1000):
            row = self.sidebar.get_row_at_index(index)
            if row is None:
                break
            if row.places == chosen or (chosen is None and row.places in ([*inboxes] if len(inboxes) > 1 else
                                                                        inboxes)):
                selected = row
                break
        if selected is None:
            selected = self.sidebar.get_row_at_index(0)
        if selected:
            self.sidebar.select_row(selected)
        self._update_counts()

    def _sidebar_row(self, places, name, icon, section, account=None):
        box = Gtk.Box(spacing=10)
        box.append(Gtk.Image(icon_name=icon))
        box.append(Gtk.Label(label=name, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END))
        count = Gtk.Label(css_classes=['dim-label', 'numeric', 'caption'])
        box.append(count)
        row = Gtk.ListBoxRow(child=box)
        row.places, row.section, row.name, row.count = places, section, name, count
        if account is not None and places[0][1] == 'INBOX':
            # the account's menu on its inbox
            menu = Gio.Menu()
            menu.append('Remove Account…', f'win.remove-account::{account.id}')
            popover = Gtk.PopoverMenu(menu_model=menu, has_arrow=False)
            popover.set_parent(row)
            click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
            click.connect('pressed', lambda *_a, p=popover: p.popup())
            row.add_controller(click)
            row.connect('destroy', lambda *_a, p=popover: p.unparent())
        self.sidebar.append(row)

    def _sidebar_header(self, row, before):
        if before is None or before.section != row.section:
            row.set_header(Gtk.Label(label=row.section, xalign=0, ellipsize=Pango.EllipsizeMode.END,
                                     css_classes=['heading', 'mail-section']))
        else:
            row.set_header(None)

    def _update_counts(self):
        for index in range(1000):
            row = self.sidebar.get_row_at_index(index)
            if row is None:
                break
            unread = 0
            for account_id, folder in row.places:
                known = self.store.folder(account_id, folder)
                unread += (known or {}).get('unread') or 0
            row.count.set_label(str(unread) if unread else '')

    def _mailbox_chosen(self, _box, row):
        if row is None:
            return
        self.places = row.places
        self.place_title = row.name
        self.title.set_title(row.name)
        self.search.set_text('')
        self.fill_list()
        for account_id, folder in row.places:
            account = self.account(account_id)
            if account and folder != 'INBOX':
                self.worker(account).ask('sync', folder)

    # ---------- the list ----------

    def fill_list(self, keep=False):
        chosen = self.selection.get_selected_item()
        key = chosen.key if chosen else None
        found = self.store.messages(self.places, self.search.get_text().strip())
        rows = [Row(data) for data in found]
        self.rows.splice(0, self.rows.get_n_items(), rows)
        unread = sum(1 for row in rows if not row.seen)
        self.title.set_subtitle(f'{unread} unread' if unread else '')
        self.list_stack.set_visible_child_name('list' if rows else 'empty')
        self.list_empty.set_title('No Results' if self.search.get_text().strip() else 'No Messages')
        position = next((index for index, row in enumerate(rows) if row.key == key), None)
        if keep and position is not None:
            self.selection.set_selected(position)
        else:
            self.selection.set_selected(Gtk.INVALID_LIST_POSITION)
            self.reader_stack.set_visible_child_name('nothing')
        self._update_message_buttons()

    def chosen_row(self):
        return self.selection.get_selected_item()

    def _message_chosen(self):
        row = self.chosen_row()
        self._update_message_buttons()
        if row is None:
            self.reader_stack.set_visible_child_name('nothing')
            return
        account = self.account(row.data['account'])
        if account is None:
            return
        data = self.store.body(*row.key)
        if data is not None:
            self._show(row, data)
            return
        self.reader_stack.set_visible_child_name('nothing')
        self.nothing.set_title('Loading…')

        def fetched(data, error):
            self.nothing.set_title('No Message Chosen')
            if error:
                self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(error)))
            elif self.chosen_row() is row:
                self._show(row, data)
        self.worker(account).ask('fetch_body', row.data['folder'], row.data['uid'], done=fetched)

    def _show(self, row, data):
        self.reader.show(row, data)
        self.reader_stack.set_visible_child_name('reader')
        if not row.seen:
            GLib.timeout_add(READ_AFTER_MS, lambda: self.chosen_row() is row and self.set_seen(row, True) and False)

    def _update_message_buttons(self):
        row = self.chosen_row()
        for button in self.message_buttons:
            button.set_sensitive(row is not None)
        if row is not None:
            account = self.account(row.data['account'])
            menu = Gio.Menu()
            for folder in self.store.folders(row.data['account']):
                if folder['name'] != row.data['folder']:
                    menu.append(ROLE_NAMES.get(folder['role'], folder['display']), f'win.move-to::{folder["name"]}')
            self.move_button.set_menu_model(menu)
            self.message_buttons[1].set_sensitive(bool(account and account.folders.get('archive'))
                                                  and row.data['folder'] != account.folders.get('archive'))

    # ---------- doing things with a message ----------

    def set_seen(self, row, on):
        account = self.account(row.data['account'])
        row.seen = on
        row.data['seen'] = int(on)
        self.store.set_flags(row.data['account'], row.data['folder'],
                             {row.data['uid']: (int(on), row.data['flagged'], row.data['answered'])})
        self.store.count_unread(row.data['account'], row.data['folder'])
        self._update_counts()
        self.worker(account).ask('set_flag', row.data['folder'], [row.data['uid']], '\\Seen', on)

    def toggle_seen(self):
        row = self.chosen_row()
        if row:
            self.set_seen(row, not row.seen)

    def toggle_flag(self):
        row = self.chosen_row()
        if not row:
            return
        on = not row.flagged
        row.flagged = on
        row.data['flagged'] = int(on)
        self.store.set_flags(row.data['account'], row.data['folder'],
                             {row.data['uid']: (row.data['seen'], int(on), row.data['answered'])})
        self.worker(self.account(row.data['account'])).ask('set_flag', row.data['folder'], [row.data['uid']],
                                                           '\\Flagged', on)

    def after_reply(self, row):
        row.data['answered'] = 1
        self.worker(self.account(row.data['account'])).ask('set_flag', row.data['folder'], [row.data['uid']],
                                                           '\\Answered', True)

    def move(self, target):
        row = self.chosen_row()
        if not row:
            return
        account = self.account(row.data['account'])
        position = self.selection.get_selected()
        self.rows.remove(position)
        self.store.remove(row.data['account'], row.data['folder'], [row.data['uid']])
        self.selection.set_selected(min(position, self.rows.get_n_items() - 1)
                                    if self.rows.get_n_items() else Gtk.INVALID_LIST_POSITION)
        self.worker(account).ask('move', row.data['folder'], [row.data['uid']], target,
                                 done=lambda r, e: e and self.toasts.add_toast(Adw.Toast(title=e)))

    def archive(self):
        row = self.chosen_row()
        account = row and self.account(row.data['account'])
        if account and account.folders.get('archive'):
            self.move(account.folders['archive'])

    def delete(self):
        row = self.chosen_row()
        if not row:
            return
        account = self.account(row.data['account'])
        trash = account.folders.get('trash')
        if trash and row.data['folder'] != trash:
            self.move(trash)
            return
        dialog = Adw.AlertDialog(heading='Delete this message for good?',
                                 body='It is in the Trash already: it can’t be brought back.')
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('delete', 'Delete')
        dialog.set_response_appearance('delete', Adw.ResponseAppearance.DESTRUCTIVE)

        def answered(dialog, result):
            if dialog.choose_finish(result) == 'delete':
                position = self.selection.get_selected()
                self.rows.remove(position)
                self.worker(account).ask('delete_forever', row.data['folder'], [row.data['uid']])
        dialog.choose(self, None, answered)

    # ---------- writing ----------

    def compose(self, **values):
        if not self.accounts:
            AccountDialog(self).present(self)
            return
        account = values.pop('account', None)
        if account is None and self.places:
            account = self.account(self.places[0][0])
        Composer(self, account=account, **values).present()

    def reply(self, kind):
        row = self.chosen_row()
        parsed = self.reader.parsed if self.reader.row is row else None
        if row is None or parsed is None:
            return
        account = self.account(row.data['account'])
        subject = messages.text(parsed.get('Subject'))
        if kind == 'forward':
            parts = [(name, content_type, part.get_payload(decode=True) or b'')
                     for name, content_type, _size, part in messages.attachments_of(parsed)]
            self.compose(account=account, subject=messages.reply_subject(subject, 'Fwd'),
                         body=messages.forwarded(parsed), parts=parts)
            return
        reply_address = messages.text(parsed.get('Reply-To')) or messages.text(parsed.get('From'))
        cc = ''
        if kind == 'all':
            own = {a.address.lower() for a in self.accounts}
            others = [f'{n} <{a}>' if n and n != a else a for n, a in messages.recipients(parsed)
                      if a.lower() not in own]
            cc = ', '.join(others)
        self.compose(account=account, to=reply_address, cc=cc, subject=messages.reply_subject(subject, 'Re'),
                     body=messages.quoted(parsed), reply_to=parsed)

    def _closing(self):
        for worker in self.workers.values():
            worker.stop()
        GLib.source_remove(self.timer)
        threading.Thread(target=self.store.trim_bodies, daemon=True).start()


class MailApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, 'style.css'))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(os.path.join(HERE, 'icons'))

    def window(self):
        window = self.get_active_window()
        if window is None:
            window = MailWindow(self)
            self._actions(window)
        return window

    def do_command_line(self, command_line):
        window = self.window()
        window.present()
        # mailto: links (Firefox, other apps): a new message to that address
        for argument in command_line.get_arguments()[1:]:
            if argument.lower().startswith('mailto:'):
                address, _, query = argument[7:].partition('?')
                fields = dict(part.partition('=')[::2] for part in query.split('&') if '=' in part)
                unquote = GLib.Uri.unescape_string
                window.compose(to=unquote(address) or '', subject=unquote(fields.get('subject', '')) or '',
                               body=unquote(fields.get('body', '')) or '', cc=unquote(fields.get('cc', '')) or '')
        return 0

    def _actions(self, window):
        move = Gio.SimpleAction.new('move-to', GLib.VariantType.new('s'))
        move.connect('activate', lambda _a, value: window.move(value.get_string()))
        window.add_action(move)

        def remove(_action, value):
            account = window.account(value.get_string())
            if account is None:
                return
            dialog = Adw.AlertDialog(heading=f'Remove {account.address}?',
                                     body='Its mail stays on the server; Mail forgets it and its password.')
            dialog.add_response('cancel', 'Cancel')
            dialog.add_response('remove', 'Remove')
            dialog.set_response_appearance('remove', Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.choose(window, None, lambda d, r: d.choose_finish(r) == 'remove' and window.remove_account(account))
        remove_action = Gio.SimpleAction.new('remove-account', GLib.VariantType.new('s'))
        remove_action.connect('activate', remove)
        window.add_action(remove_action)


def main(argv):
    return MailApp().run(argv)

