"""Thumbnails for Files Hoeen: those GNOME already made (~/.cache/thumbnails), else made by GNOME's thumbnailers in
two worker threads and saved there for everyone."""

import collections
import queue
import threading

import gi

from gi.repository import Gdk, Gio, GLib

try:
    gi.require_version('GnomeDesktop', '4.0')
    from gi.repository import GnomeDesktop
except (ImportError, ValueError):
    GnomeDesktop = None

KEEP = 600  # textures kept in memory
LARGEST = 200 * 1024 * 1024  # bigger files are not thumbnailed (their thumbnailer could take long)


class Thumbnails:
    def __init__(self):
        self.factory = None
        if GnomeDesktop:
            self.factory = GnomeDesktop.DesktopThumbnailFactory.new(GnomeDesktop.DesktopThumbnailSize.LARGE)
        self.cache = collections.OrderedDict()  # uri → texture or None (no thumbnail)
        self.waiting = {}  # uri → [callbacks]
        self.jobs = queue.LifoQueue()  # the newest asked first: those are on screen
        for _ in range(2):
            threading.Thread(target=self._work, daemon=True).start()

    def _remember(self, uri, texture):
        self.cache[uri] = texture
        self.cache.move_to_end(uri)
        while len(self.cache) > KEEP:
            self.cache.popitem(last=False)

    def get(self, file, info, callback):
        """the texture now if there is one; else None, and callback(texture) later if one gets made"""
        uri = file.get_uri()
        if uri in self.cache:
            self.cache.move_to_end(uri)
            return self.cache[uri]
        path = info.get_attribute_byte_string('thumbnail::path')
        valid = not info.has_attribute('thumbnail::is-valid') or info.get_attribute_boolean('thumbnail::is-valid')
        if path and valid:
            try:
                texture = Gdk.Texture.new_from_filename(path)
            except GLib.Error:
                texture = None
            self._remember(uri, texture)
            return texture
        if info.get_attribute_boolean('thumbnail::failed') or not self.factory or not file.is_native():
            return None
        mime = info.get_content_type()
        mtime = info.get_modification_date_time()
        if not mime or mtime is None or info.get_size() > LARGEST:
            return None
        if uri in self.waiting:
            self.waiting[uri].append(callback)
            return None
        self.waiting[uri] = [callback]
        self.jobs.put((uri, mime, mtime.to_unix()))
        return None

    def _work(self):
        while True:
            uri, mime, mtime = self.jobs.get()
            texture = None
            try:
                if self.factory.can_thumbnail(uri, mime, mtime):
                    pixbuf = self.factory.generate_thumbnail(uri, mime, None)
                    if pixbuf:
                        self.factory.save_thumbnail(pixbuf, uri, mtime, None)
                        texture = Gdk.Texture.new_for_pixbuf(pixbuf)
            except GLib.Error:
                try:
                    self.factory.create_failed_thumbnail(uri, mtime, None)
                except GLib.Error:
                    pass
            GLib.idle_add(self._deliver, uri, texture)

    def _deliver(self, uri, texture):
        self._remember(uri, texture)
        for callback in self.waiting.pop(uri, []):
            callback(texture)
        return GLib.SOURCE_REMOVE

    def forget(self, file):
        self.cache.pop(file.get_uri(), None)


def kind_of(info):
    content = info.get_content_type()
    if info.get_file_type() == Gio.FileType.DIRECTORY:
        return 'Folder'
    return Gio.content_type_get_description(content) if content else 'Document'
