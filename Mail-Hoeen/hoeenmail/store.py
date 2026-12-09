"""What the mail app keeps of the servers' mail: the folders and the messages' headers in a small database
(~/.local/share/hoeen-mail/cache.db), whole messages as they are opened (~/.cache/hoeen-mail/messages, at most
MAX_CACHE; the oldest go first). The servers keep the mail: all of this can be thrown away and comes again."""

import hashlib
import os
import sqlite3
import threading

from gi.repository import GLib

DB = os.path.join(GLib.get_user_data_dir(), 'hoeen-mail', 'cache.db')
BODIES = os.path.join(GLib.get_user_cache_dir(), 'hoeen-mail', 'messages')
MAX_CACHE = 300 * 1024 * 1024

SCHEMA = """
CREATE TABLE IF NOT EXISTS folders (
    account TEXT, name TEXT, role TEXT, display TEXT, uidvalidity INTEGER, unread INTEGER DEFAULT 0,
    PRIMARY KEY (account, name));
CREATE TABLE IF NOT EXISTS messages (
    account TEXT, folder TEXT, uid INTEGER, message_id TEXT, sender TEXT, address TEXT, recipients TEXT,
    subject TEXT, date INTEGER, seen INTEGER, flagged INTEGER, answered INTEGER, attachments INTEGER,
    preview TEXT, size INTEGER, PRIMARY KEY (account, folder, uid));
CREATE INDEX IF NOT EXISTS by_date ON messages (account, folder, date);
"""
COLUMNS = ('account', 'folder', 'uid', 'message_id', 'sender', 'address', 'recipients', 'subject', 'date', 'seen',
           'flagged', 'answered', 'attachments', 'preview', 'size')


class Store:
    def __init__(self, path=DB):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript(SCHEMA)

    def _write(self, sql, rows=None, many=False):
        with self.lock, self.db:
            if many:
                self.db.executemany(sql, rows)
            else:
                self.db.execute(sql, rows or ())

    def _read(self, sql, args=()):
        with self.lock:
            return [dict(row) for row in self.db.execute(sql, args)]

    # ---------- folders ----------

    def set_folders(self, account, folders):
        """folders: [(name, role, display)]; the ones gone go with their messages"""
        names = {name for name, _role, _display in folders}
        for gone in {row['name'] for row in self.folders(account)} - names:
            self._write('DELETE FROM messages WHERE account = ? AND folder = ?', (account, gone))
            self._write('DELETE FROM folders WHERE account = ? AND name = ?', (account, gone))
        self._write('INSERT INTO folders (account, name, role, display) VALUES (?, ?, ?, ?) '
                    'ON CONFLICT (account, name) DO UPDATE SET role = excluded.role, display = excluded.display',
                    [(account, name, role, display) for name, role, display in folders], many=True)

    def folders(self, account):
        return self._read('SELECT * FROM folders WHERE account = ?', (account,))

    def folder(self, account, name):
        rows = self._read('SELECT * FROM folders WHERE account = ? AND name = ?', (account, name))
        return rows[0] if rows else None

    def set_uidvalidity(self, account, folder, value):
        known = self.folder(account, folder)
        if known and known['uidvalidity'] not in (None, value):
            # the server numbered the folder anew: what is known of it is worth nothing
            self._write('DELETE FROM messages WHERE account = ? AND folder = ?', (account, folder))
        self._write('UPDATE folders SET uidvalidity = ? WHERE account = ? AND name = ?', (value, account, folder))

    def count_unread(self, account, folder):
        rows = self._read('SELECT COUNT(*) AS n FROM messages WHERE account = ? AND folder = ? AND seen = 0',
                          (account, folder))
        self._write('UPDATE folders SET unread = ? WHERE account = ? AND name = ?', (rows[0]['n'], account, folder))
        return rows[0]['n']

    def forget_account(self, account):
        self._write('DELETE FROM messages WHERE account = ?', (account,))
        self._write('DELETE FROM folders WHERE account = ?', (account,))

    # ---------- messages ----------

    def uids(self, account, folder):
        return {row['uid'] for row in self._read('SELECT uid FROM messages WHERE account = ? AND folder = ?',
                                                 (account, folder))}

    def add(self, rows):
        self._write(f'INSERT OR REPLACE INTO messages ({", ".join(COLUMNS)}) VALUES ({", ".join("?" * len(COLUMNS))})',
                    [tuple(row[column] for column in COLUMNS) for row in rows], many=True)

    def set_flags(self, account, folder, flags):
        """flags: {uid: (seen, flagged, answered)}"""
        self._write('UPDATE messages SET seen = ?, flagged = ?, answered = ? WHERE account = ? AND folder = ? '
                    'AND uid = ?', [(s, f, a, account, folder, uid) for uid, (s, f, a) in flags.items()], many=True)

    def set_preview(self, account, folder, uid, preview, attachments):
        self._write('UPDATE messages SET preview = ?, attachments = ? WHERE account = ? AND folder = ? AND uid = ?',
                    (preview, attachments, account, folder, uid))

    def remove(self, account, folder, uids):
        self._write('DELETE FROM messages WHERE account = ? AND folder = ? AND uid = ?',
                    [(account, folder, uid) for uid in uids], many=True)
        for uid in uids:
            path = self.body_path(account, folder, uid)
            if os.path.exists(path):
                os.unlink(path)

    def messages(self, places, query='', limit=2000):
        """places: [(account, folder)]; newest first; query: words found in sender, subject or preview"""
        if not places:
            return []
        where = ' OR '.join('(account = ? AND folder = ?)' for _ in places)
        args = [value for place in places for value in place]
        sql = f'SELECT * FROM messages WHERE ({where})'
        for word in query.split():
            sql += ' AND (sender LIKE ? OR address LIKE ? OR subject LIKE ? OR preview LIKE ? OR recipients LIKE ?)'
            args += [f'%{word}%'] * 5
        return self._read(sql + ' ORDER BY date DESC LIMIT ?', args + [limit])

    # ---------- whole messages ----------

    @staticmethod
    def body_path(account, folder, uid):
        return os.path.join(BODIES, account, hashlib.sha1(folder.encode()).hexdigest()[:16], f'{uid}.eml')

    def body(self, account, folder, uid):
        try:
            with open(self.body_path(account, folder, uid), 'rb') as source:
                return source.read()
        except OSError:
            return None

    def keep_body(self, account, folder, uid, data):
        path = self.body_path(account, folder, uid)
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(path + '.part', 'wb') as out:
            out.write(data)
        os.replace(path + '.part', path)

    def trim_bodies(self):
        files = []
        for folder, _dirs, names in os.walk(BODIES):
            for name in names:
                path = os.path.join(folder, name)
                try:
                    stat = os.stat(path)
                except OSError:
                    continue
                files.append((stat.st_atime, stat.st_size, path))
        total = sum(size for _time, size, _path in files)
        for _time, size, path in sorted(files):
            if total <= MAX_CACHE:
                break
            os.unlink(path)
            total -= size
