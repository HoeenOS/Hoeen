"""Starred files and folders (the sidebar's Starred, Star in the menus, the star in the list): Files' own list of them,
~/.local/share/hoeen-files/starred, one address a line (Nautilus keeps its stars in LocalSearch's database)."""

import os

from gi.repository import Gio, GLib, GObject

PATH = os.path.join(GLib.get_user_data_dir(), 'hoeen-files', 'starred')
# the sidebar's Starred, shown as a folder of them
STARRED_URI = 'starred:///'


class Starred(GObject.Object):
    __gsignals__ = {'changed': (GObject.SignalFlags.RUN_FIRST, None, ())}

    def __init__(self):
        super().__init__()
        self.uris = []
        try:
            with open(PATH, encoding='utf-8') as lines:
                self.uris = [line.strip() for line in lines if line.strip()]
        except OSError:
            pass

    def has(self, file):
        return file is not None and file.get_uri() in self.uris

    def files(self):
        return [Gio.File.new_for_uri(uri) for uri in self.uris]

    def set(self, files, starred):
        changed = False
        for file in files:
            uri = file.get_uri()
            if starred and uri not in self.uris:
                self.uris.append(uri)
                changed = True
            elif not starred and uri in self.uris:
                self.uris.remove(uri)
                changed = True
        if changed:
            self._save()

    def moved(self, old, new):
        """a starred item renamed in Files keeps its star"""
        uri = old.get_uri()
        if uri in self.uris:
            self.uris[self.uris.index(uri)] = new.get_uri()
            self._save()

    def _save(self):
        os.makedirs(os.path.dirname(PATH), exist_ok=True)
        with open(PATH + '.new', 'w', encoding='utf-8') as out:
            out.writelines(f'{uri}\n' for uri in self.uris)
        os.replace(PATH + '.new', PATH)
        self.emit('changed')
