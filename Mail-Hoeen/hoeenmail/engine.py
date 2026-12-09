"""Talking to the servers: IMAP (Python's imaplib) for reading, SMTP (smtplib) for sending. One worker thread per
account does what is asked of it in order (sync, open a message, flags, move, send) and answers through callbacks
in the main loop; a dropped connection is opened again for the next job."""

import base64
import imaplib
import queue
import re
import smtplib
import ssl
import threading
import time

from gi.repository import GLib

from . import message as messages
from .accounts import AccountError

KEEP = 1000                 # the newest messages of a folder kept in the list
FULL = 40                   # the newest of them fetched whole on sync (their previews, opening at once)
FULL_SIZE = 400 * 1024      # but not bigger ones
TIMEOUT = 40
ROLE_FLAGS = {'\\Sent': 'sent', '\\Trash': 'trash', '\\Archive': 'archive', '\\Drafts': 'drafts', '\\Junk': 'junk',
              '\\All': 'all'}
ROLE_NAMES = {'sent': ('sent', 'sent items', 'sent mail', 'gesendet', 'gesendete objekte', 'gesendete elemente'),
              'trash': ('trash', 'deleted', 'deleted items', 'deleted messages', 'papierkorb', 'gelöscht',
                        'gelöschte elemente', 'gelöschte objekte'),
              'archive': ('archive', 'archiv'), 'drafts': ('drafts', 'entwürfe'),
              'junk': ('junk', 'spam', 'junk e-mail', 'unerwünscht')}
ORDER = ('inbox', 'drafts', 'sent', 'archive', 'junk', 'trash')
LIST_RE = re.compile(r'\((?P<flags>[^)]*)\) (?P<delimiter>"[^"]*"|NIL) (?P<name>.+)$')


class MailError(Exception):
    pass


# ---------- names ----------

def decode_utf7(name):
    """IMAP's modified UTF-7 folder names (RFC 3501) as text"""
    def part(match):
        chunk = match.group(1)
        if not chunk:
            return '&'
        data = base64.b64decode(chunk.replace(',', '/') + '=' * (-len(chunk) % 4))
        return data.decode('utf-16-be', 'replace')
    return re.sub(r'&([^-]*)-', part, name)


def quote(name):
    return '"' + name.replace('\\', '\\\\').replace('"', '\\"') + '"'


def parse_list(line):
    if isinstance(line, tuple):
        line = line[0] + b' {' + line[1] + b'}'
    match = LIST_RE.match(line.decode('utf-8', 'replace'))
    if not match:
        return None
    name = match.group('name').strip()
    if name.startswith('"') and name.endswith('"'):
        name = name[1:-1].replace('\\"', '"').replace('\\\\', '\\')
    flags = match.group('flags').split()
    delimiter = match.group('delimiter').strip('"')
    return name, flags, delimiter if delimiter != 'NIL' else ''


def role_of(name, flags, delimiter):
    if name.upper() == 'INBOX':
        return 'inbox'
    for flag in flags:
        if flag in ROLE_FLAGS:
            return ROLE_FLAGS[flag]
    leaf = decode_utf7(name.split(delimiter)[-1] if delimiter else name).lower()
    for role, names in ROLE_NAMES.items():
        if leaf in names:
            return role
    return ''


FETCH_RE = {
    'uid': re.compile(rb'UID (\d+)'),
    'flags': re.compile(rb'FLAGS \(([^)]*)\)'),
    'date': re.compile(rb'INTERNALDATE "([^"]+)"'),
    'size': re.compile(rb'RFC822\.SIZE (\d+)'),
}


def fetched(data):
    """imaplib's FETCH answer as [(head bytes, literal bytes or None)]"""
    items = []
    for entry in data:
        if isinstance(entry, tuple):
            items.append((entry[0], entry[1]))
        elif isinstance(entry, bytes) and entry not in (b')',) and FETCH_RE['uid'].search(entry):
            items.append((entry, None))
    return items


def flag_tuple(flags):
    words = flags.split()
    return int(b'\\Seen' in words), int(b'\\Flagged' in words), int(b'\\Answered' in words)


# ---------- connections ----------

def xoauth2(user, token):
    return f'user={user}\x01auth=Bearer {token}\x01\x01'.encode()


def open_imap(account):
    context = ssl.create_default_context()
    try:
        if account.imap_security == 'ssl':
            connection = imaplib.IMAP4_SSL(account.imap_host, account.imap_port, ssl_context=context, timeout=TIMEOUT)
        else:
            connection = imaplib.IMAP4(account.imap_host, account.imap_port, timeout=TIMEOUT)
            if account.imap_security == 'starttls':
                connection.starttls(ssl_context=context)
        kind, secret = account.secret()
        if kind == 'oauth2':
            connection.authenticate('XOAUTH2', lambda _challenge: xoauth2(account.user, secret))
        else:
            connection.login(account.user, secret)
    except imaplib.IMAP4.error as error:
        raise MailError(f'Signing in failed: {error_text(error)}') from error
    except (OSError, ssl.SSLError) as error:
        raise MailError(f'{account.imap_host} can’t be reached: {error_text(error)}') from error
    return connection


def send(account, message):
    """SMTP: the message to every recipient (Bcc too, not written into it)"""
    recipients = messages.addresses_in(message.get('To'), message.get('Cc'), message.get('Bcc'))
    del message['Bcc']
    context = ssl.create_default_context()
    try:
        if account.smtp_security == 'ssl':
            server = smtplib.SMTP_SSL(account.smtp_host, account.smtp_port, context=context, timeout=TIMEOUT)
        else:
            server = smtplib.SMTP(account.smtp_host, account.smtp_port, timeout=TIMEOUT)
            if account.smtp_security == 'starttls':
                server.starttls(context=context)
        with server:
            server.ehlo_or_helo_if_needed()
            kind, secret = account.secret()
            if kind == 'oauth2':
                server.auth('XOAUTH2', lambda challenge=None: xoauth2(account.user, secret).decode(),
                            initial_response_ok=True)
            elif server.has_extn('auth'):
                server.login(account.user, secret)
            server.send_message(message, from_addr=account.address, to_addrs=recipients)
    except smtplib.SMTPAuthenticationError as error:
        raise MailError(f'Signing in to send failed: {error_text(error)}') from error
    except (smtplib.SMTPException, OSError, ssl.SSLError) as error:
        raise MailError(f'Not sent: {error_text(error)}') from error


def error_text(error):
    if isinstance(error, smtplib.SMTPResponseException):
        return error.smtp_error.decode('utf-8', 'replace') if isinstance(error.smtp_error, bytes) else str(error)
    text = str(error.args[0] if getattr(error, 'args', None) else error)
    if text.startswith("b'") or text.startswith('b"'):
        text = text[2:-1]
    return getattr(error, 'strerror', None) or text


# ---------- the worker ----------

class Worker(threading.Thread):
    """one account's connection; jobs run in order, callbacks come in the main loop"""

    def __init__(self, account, store, on_changed, on_problem):
        super().__init__(daemon=True)
        self.account = account
        self.store = store
        self.on_changed = on_changed          # on_changed(account id, folder or None)
        self.on_problem = on_problem          # on_problem(account id, text or None)
        self.jobs = queue.Queue()
        self.connection = None
        self.selected = None
        self.capabilities = set()
        self.folders = []
        self.start()

    def ask(self, job, *args, done=None):
        self.jobs.put((job, args, done))

    def stop(self):
        self.jobs.put(None)

    def run(self):
        while True:
            item = self.jobs.get()
            if item is None:
                break
            job, args, done = item
            for attempt in (1, 2):
                try:
                    result = getattr(self, job)(*args)
                    GLib.idle_add(self.on_problem, self.account.id, None)
                    if done:
                        GLib.idle_add(lambda r=result: done(r, None) and False)
                    break
                except (imaplib.IMAP4.abort, OSError, ssl.SSLError) as error:
                    # the connection went (a server closes idle ones): once more on a new one
                    self.close()
                    if attempt == 2:
                        self.report(done, MailError(f'Connection lost: {error_text(error)}'))
                except (MailError, AccountError, imaplib.IMAP4.error) as error:
                    self.close()
                    self.report(done, error)
                    break
        self.close()

    def report(self, done, error):
        text = str(error) if isinstance(error, (MailError, AccountError)) else error_text(error)
        GLib.idle_add(self.on_problem, self.account.id, text)
        if done:
            GLib.idle_add(lambda: done(None, text) and False)

    def imap(self):
        if self.connection is None:
            self.connection = open_imap(self.account)
            self.selected = None
            _typ, data = self.connection.capability()
            self.capabilities = set((data[0] or b'').decode().upper().split())
        return self.connection

    def close(self):
        if self.connection is not None:
            try:
                self.connection.logout()
            except (imaplib.IMAP4.error, OSError, ssl.SSLError):
                pass
        self.connection = None
        self.selected = None

    def select(self, folder, readonly=False):
        connection = self.imap()
        if self.selected != (folder, readonly):
            typ, data = connection.select(quote(folder), readonly=readonly)
            if typ != 'OK':
                raise MailError(f'The folder “{decode_utf7(folder)}” can’t be opened.')
            self.selected = (folder, readonly)
        return connection

    def check(self, typ, data, what):
        if typ != 'OK':
            raise MailError(f'{what}: {error_text(data[0] if data else typ)}')

    # ---------- jobs ----------

    def sync_folders(self):
        connection = self.imap()
        typ, data = connection.list()
        self.check(typ, data, 'The folders couldn’t be read')
        folders = []
        for line in data:
            parsed = parse_list(line) if line else None
            if not parsed:
                continue
            name, flags, delimiter = parsed
            if '\\Noselect' in flags or '\\NonExistent' in flags:
                continue
            role = role_of(name, flags, delimiter)
            folders.append((name, role, decode_utf7(name.split(delimiter)[-1] if delimiter and role == '' else name)))
        self.store.set_folders(self.account.id, folders)
        self.folders = folders
        roles = {role: name for name, role, _display in folders if role}
        if roles != {key: value for key, value in self.account.folders.items() if key in roles}:
            self.account.folders = {**self.account.folders, **roles}
        GLib.idle_add(self.on_changed, self.account.id, None)
        return folders

    def sync(self, folder):
        """the folder's newest KEEP messages: new ones' headers, everyone's flags, gone ones out"""
        account = self.account.id
        connection = self.select(folder, readonly=True)
        validity = connection.response('UIDVALIDITY')[1]
        uidvalidity = int(validity[0]) if validity and validity[0] else 0
        self.store.set_uidvalidity(account, folder, uidvalidity)
        typ, data = connection.uid('SEARCH', None, 'ALL')
        self.check(typ, data, 'The folder couldn’t be read')
        remote = [int(uid) for uid in (data[0] or b'').split()][-KEEP:]
        known = self.store.uids(account, folder)
        gone = known - set(remote)
        if gone:
            self.store.remove(account, folder, gone)
        kept = sorted(set(remote) & known)
        if kept:
            flags = {}
            for chunk in chunks(kept, 500):
                typ, data = connection.uid('FETCH', ','.join(map(str, chunk)), '(FLAGS)')
                for head, _literal in fetched(data):
                    uid = FETCH_RE['uid'].search(head)
                    found = FETCH_RE['flags'].search(head)
                    if uid and found:
                        flags[int(uid.group(1))] = flag_tuple(found.group(1))
            self.store.set_flags(account, folder, flags)
        new = sorted(set(remote) - known)
        whole = set(new[-FULL:])
        rows = []
        for chunk in chunks(new, 200):
            typ, data = connection.uid('FETCH', ','.join(map(str, chunk)),
                                       '(UID FLAGS INTERNALDATE RFC822.SIZE BODY.PEEK[HEADER])')
            self.check(typ, data, 'The messages couldn’t be read')
            for head, literal in fetched(data):
                row = self.row(folder, head, literal)
                if row:
                    rows.append(row)
        self.store.add(rows)
        # the newest whole: previews, attachments, and they open at once
        for row in rows:
            if row['uid'] in whole and row['size'] <= FULL_SIZE:
                self.fetch_body(folder, row['uid'])
        unread = self.store.count_unread(account, folder)
        GLib.idle_add(self.on_changed, account, folder)
        return {'new': [row for row in rows if not row['seen']], 'unread': unread}

    def row(self, folder, head, literal):
        uid = FETCH_RE['uid'].search(head)
        if not uid or literal is None:
            return None
        flags = FETCH_RE['flags'].search(head)
        size = FETCH_RE['size'].search(head)
        date = FETCH_RE['date'].search(head)
        internal = None
        if date:
            try:
                internal = time.mktime(imaplib.Internaldate2tuple(b'INTERNALDATE "' + date.group(1) + b'"'))
            except (TypeError, ValueError, OverflowError):
                internal = None
        header = messages.parse(literal)
        name, address = messages.sender(header)
        seen, flagged, answered = flag_tuple(flags.group(1) if flags else b'')
        content_type = (header.get_content_type() or '').lower()
        return {'account': self.account.id, 'folder': folder, 'uid': int(uid.group(1)),
                'message_id': messages.text(header.get('Message-ID')), 'sender': name, 'address': address,
                'recipients': ', '.join(n or a for n, a in messages.recipients(header)),
                'subject': messages.text(header.get('Subject')),
                'date': messages.date_of(header, internal), 'seen': seen, 'flagged': flagged, 'answered': answered,
                'attachments': int(content_type == 'multipart/mixed'), 'preview': '',
                'size': int(size.group(1)) if size else 0}

    def fetch_body(self, folder, uid):
        data = self.store.body(self.account.id, folder, uid)
        if data is None:
            connection = self.select(folder, readonly=True)
            typ, answer = connection.uid('FETCH', str(uid), '(BODY.PEEK[])')
            self.check(typ, answer, 'The message couldn’t be fetched')
            literals = [literal for _head, literal in fetched(answer) if literal is not None]
            if not literals:
                raise MailError('The message is no longer there.')
            data = literals[0]
            self.store.keep_body(self.account.id, folder, uid, data)
            parsed = messages.parse(data)
            self.store.set_preview(self.account.id, folder, uid, messages.preview_of(parsed),
                                   int(bool(messages.attachments_of(parsed))))
        return data

    def set_flag(self, folder, uids, flag, on):
        connection = self.select(folder)
        typ, data = connection.uid('STORE', ','.join(map(str, uids)), '+FLAGS.SILENT' if on else '-FLAGS.SILENT',
                                   f'({flag})')
        self.check(typ, data, 'The change couldn’t be saved')
        return uids

    def move(self, folder, uids, target):
        connection = self.select(folder)
        uid_set = ','.join(map(str, uids))
        if 'MOVE' in self.capabilities:
            typ, data = connection.uid('MOVE', uid_set, quote(target))
            self.check(typ, data, 'The messages couldn’t be moved')
        else:
            typ, data = connection.uid('COPY', uid_set, quote(target))
            self.check(typ, data, 'The messages couldn’t be moved')
            connection.uid('STORE', uid_set, '+FLAGS.SILENT', '(\\Deleted)')
            if 'UIDPLUS' in self.capabilities:
                connection.uid('EXPUNGE', uid_set)
            else:
                connection.expunge()
        self.store.remove(self.account.id, folder, uids)
        GLib.idle_add(self.on_changed, self.account.id, folder)
        return uids

    def delete_forever(self, folder, uids):
        connection = self.select(folder)
        uid_set = ','.join(map(str, uids))
        connection.uid('STORE', uid_set, '+FLAGS.SILENT', '(\\Deleted)')
        if 'UIDPLUS' in self.capabilities:
            connection.uid('EXPUNGE', uid_set)
        else:
            connection.expunge()
        self.store.remove(self.account.id, folder, uids)
        GLib.idle_add(self.on_changed, self.account.id, folder)
        return uids

    def send(self, message):
        """sent, then kept in Sent (Gmail keeps what it sends itself)"""
        data = bytes(message)
        send(self.account, message)
        sent = self.account.folders.get('sent')
        if sent and 'gmail.com' not in self.account.smtp_host:
            try:
                connection = self.imap()
                self.selected = None
                connection.append(quote(sent), '(\\Seen)', imaplib.Time2Internaldate(time.time()), data)
            except (imaplib.IMAP4.error, OSError):
                pass
        return True


def chunks(items, size):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def check_account(account):
    """signing in to both servers: None, or what went wrong"""
    try:
        connection = open_imap(account)
        connection.logout()
    except (MailError, AccountError) as error:
        return str(error)
    try:
        context = ssl.create_default_context()
        if account.smtp_security == 'ssl':
            server = smtplib.SMTP_SSL(account.smtp_host, account.smtp_port, context=context, timeout=TIMEOUT)
        else:
            server = smtplib.SMTP(account.smtp_host, account.smtp_port, timeout=TIMEOUT)
            if account.smtp_security == 'starttls':
                server.starttls(context=context)
        with server:
            kind, secret = account.secret()
            if kind == 'oauth2':
                server.auth('XOAUTH2', lambda challenge=None: xoauth2(account.user, secret).decode(),
                            initial_response_ok=True)
            elif server.has_extn('auth'):
                server.login(account.user, secret)
    except smtplib.SMTPAuthenticationError as error:
        return f'Signing in to send failed: {error_text(error)}'
    except (smtplib.SMTPException, OSError, ssl.SSLError) as error:
        return f'{account.smtp_host} (sending) can’t be reached: {error_text(error)}'
    except AccountError as error:
        return str(error)
    return None

