"""The notes, in one file the Notes widget reads as well (~/.local/share/hoeen-notes/notes.json):

    {"folders": [{"id": "notes", "name": "Notes"}, …],
     "notes": [{"id": …, "folder": …, "text": …, "created": …, "modified": …, "pinned": false, "deleted": null}, …]}

A note's first line is its title. Deleted notes stay in Recently Deleted for 30 days. Written atomically, so the
widget never reads half a file."""

import json
import os
import time
import uuid

from gi.repository import Gio, GLib

DIR = os.path.join(GLib.get_user_data_dir(), 'hoeen-notes')
FILE = os.path.join(DIR, 'notes.json')
DEFAULT_FOLDER = 'notes'
# a checklist item begins with one of these (the circles macOS Notes draws), the text stays plain
UNCHECKED, CHECKED = '○ ', '● '
KEEP_DELETED = 30 * 24 * 3600


def title_of(text):
    for line in text.splitlines():
        if line.strip():
            return plain(line)
    return ''


def plain(line):
    """a line without its heading or checklist mark"""
    line = line.strip()
    for mark in ('# ', UNCHECKED, CHECKED):
        if line.startswith(mark):
            return line[len(mark):].strip()
    return line


def preview_of(text):
    """the words after the title, for the list"""
    lines = [plain(line) for line in text.splitlines() if line.strip()]
    return ' '.join(lines[1:])[:120]


class Store:
    def __init__(self):
        self.folders = [{'id': DEFAULT_FOLDER, 'name': 'Notes'}]
        self.notes = []
        self.load()

    def load(self):
        try:
            with open(FILE) as f:
                data = json.load(f)
            self.folders = data.get('folders') or self.folders
            self.notes = data.get('notes', [])
        except (OSError, ValueError):
            pass
        if not any(folder['id'] == DEFAULT_FOLDER for folder in self.folders):
            self.folders.insert(0, {'id': DEFAULT_FOLDER, 'name': 'Notes'})
        # what was deleted more than 30 days ago is gone for good
        now = time.time()
        self.notes = [n for n in self.notes if not n.get('deleted') or now - n['deleted'] < KEEP_DELETED]

    def save(self):
        os.makedirs(DIR, exist_ok=True)
        temporary = FILE + '.tmp'
        with open(temporary, 'w') as f:
            json.dump({'folders': self.folders, 'notes': self.notes}, f, ensure_ascii=False, indent=1)
        os.replace(temporary, FILE)

    # ---------- notes ----------

    def note(self, note_id):
        return next((n for n in self.notes if n['id'] == note_id), None)

    def in_folder(self, folder_id, search=''):
        """the folder's notes (None: all, 'deleted': Recently Deleted), newest first, the pinned ones first"""
        search = search.strip().lower()
        if folder_id == 'deleted':
            chosen = [n for n in self.notes if n.get('deleted')]
        else:
            chosen = [n for n in self.notes if not n.get('deleted') and (folder_id is None or n['folder'] == folder_id)]
        if search:
            chosen = [n for n in chosen if search in n['text'].lower()]
        return sorted(chosen, key=lambda n: (not n.get('pinned') or folder_id == 'deleted', -n['modified']))

    def count(self, folder_id):
        return len(self.in_folder(folder_id))

    def new(self, folder_id):
        now = time.time()
        note = {'id': uuid.uuid4().hex, 'folder': folder_id if self.folder(folder_id) else DEFAULT_FOLDER,
                'text': '', 'created': now, 'modified': now, 'pinned': False, 'deleted': None}
        self.notes.append(note)
        return note

    def edit(self, note, text):
        if note['text'] != text:
            note['text'] = text
            note['modified'] = time.time()

    def delete(self, note):
        """into Recently Deleted; from there (and when empty) for good"""
        if note.get('deleted') or not note['text'].strip():
            self.notes.remove(note)
        else:
            note['deleted'] = time.time()
            note['pinned'] = False

    def recover(self, note):
        note['deleted'] = None
        if not self.folder(note['folder']):
            note['folder'] = DEFAULT_FOLDER

    # ---------- folders ----------

    def folder(self, folder_id):
        return next((f for f in self.folders if f['id'] == folder_id), None)

    def new_folder(self, name):
        folder = {'id': uuid.uuid4().hex, 'name': name}
        self.folders.append(folder)
        return folder

    def remove_folder(self, folder_id):
        """its notes go to Recently Deleted"""
        if folder_id == DEFAULT_FOLDER:
            return
        for note in self.in_folder(folder_id):
            note['deleted'] = time.time()
        self.folders = [f for f in self.folders if f['id'] != folder_id]


def when(timestamp):
    """macOS's way: the time today, Yesterday, the weekday this week, else the date"""
    then = GLib.DateTime.new_from_unix_local(int(timestamp))
    now = GLib.DateTime.new_now_local()
    days = (now.get_day_of_year() - then.get_day_of_year()) + 365 * (now.get_year() - then.get_year())
    if days == 0:
        try:
            twelve = Gio.Settings.new('org.gnome.desktop.interface').get_string('clock-format') == '12h'
        except GLib.Error:
            twelve = False
        return then.format('%l:%M %p').strip() if twelve else then.format('%H:%M')
    if days == 1:
        return 'Yesterday'
    if days < 7:
        return then.format('%A')
    return then.format('%x')
