"""The library of Photos Hoeen: the pictures and videos in the Pictures folder, when each was taken, the favourites
and albums, the thumbnails.

Nothing is copied or indexed in the background: the Pictures folder is the library. When a picture was taken is
read from its EXIF (GExiv2) once and kept in a small cache (~/.cache/hoeen-photos/dates.json); the thumbnails are
GNOME's (~/.cache/thumbnails, shared with Files); favourites and albums are a JSON file of paths
(~/.local/share/hoeen-photos/library.json).
"""

import collections
import json
import os
import queue
import tempfile
import threading
import time

import gi

gi.require_version('Gdk', '4.0')
from gi.repository import Gdk, Gio, GLib, GObject  # noqa: E402

try:
    gi.require_version('GnomeDesktop', '4.0')
    from gi.repository import GnomeDesktop
except (ImportError, ValueError):
    GnomeDesktop = None
try:
    gi.require_version('GExiv2', '0.16')
    from gi.repository import GExiv2
except (ImportError, ValueError):
    GExiv2 = None

IMAGES = {'.jpg', '.jpeg', '.png', '.heic', '.heif', '.webp', '.avif', '.jxl', '.gif', '.tif', '.tiff', '.bmp'}
VIDEOS = {'.mp4', '.mov', '.m4v', '.webm', '.mkv', '.3gp', '.avi'}
CACHE = os.path.join(GLib.get_user_cache_dir(), 'hoeen-photos')
DATA = os.path.join(GLib.get_user_data_dir(), 'hoeen-photos')
KEEP = 240                          # thumbnails kept in memory (about 250 KB each)
LARGEST = 400 * 1024 * 1024         # bigger files get no thumbnail
DATE_TAGS = ('Exif.Photo.DateTimeOriginal', 'Exif.Photo.DateTimeDigitized', 'Exif.Image.DateTime',
             'Xmp.photoshop.DateCreated', 'Xmp.xmp.CreateDate')


def pictures_folder():
    return GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES) or \
        os.path.join(GLib.get_home_dir(), 'Pictures')


def screenshots_folder():
    return os.path.join(pictures_folder(), 'Screenshots')


def is_media(name):
    extension = os.path.splitext(name)[1].lower()
    return extension in IMAGES or extension in VIDEOS


def is_video(name):
    return os.path.splitext(name)[1].lower() in VIDEOS


def write_json(path, value):
    """atomically: a file beside it, renamed over it"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=os.path.dirname(path), prefix='.', suffix='.tmp')
    with os.fdopen(handle, 'w') as out:
        json.dump(value, out)
    os.replace(temporary, path)


def read_json(path, default):
    try:
        with open(path) as source:
            return json.load(source)
    except (OSError, ValueError):
        return default


class Photo(GObject.Object):
    __gtype_name__ = 'HoeenPhoto'

    favorite = GObject.Property(type=bool, default=False)

    def __init__(self, path, taken, size, video):
        super().__init__()
        self.path = path
        self.taken = taken          # seconds since 1970, local time as it was taken
        self.size = size
        self.video = video

    @property
    def file(self):
        return Gio.File.new_for_path(self.path)

    @property
    def uri(self):
        return GLib.filename_to_uri(self.path, None)


# ---------- when it was taken ----------

def exif_taken(path):
    """the time the picture was taken from its metadata, None when it has none"""
    if GExiv2 is None:
        return None
    try:
        metadata = GExiv2.Metadata.new()
        metadata.open_path(path)
    except GLib.Error:
        return None
    for tag in DATE_TAGS:
        try:
            text = metadata.try_get_tag_string(tag)
        except GLib.Error:
            continue
        if not text:
            continue
        text = text.strip().replace('T', ' ')
        for pattern, length in (('%Y:%m:%d %H:%M:%S', 19), ('%Y-%m-%d %H:%M:%S', 19), ('%Y-%m-%d %H:%M', 16),
                                ('%Y-%m-%d', 10)):
            try:
                taken = time.mktime(time.strptime(text[:length], pattern))
            except (ValueError, OverflowError):
                continue
            if taken > 0:
                return taken
    return None


class Dates:
    """path → when taken, kept while the file's time and size stay the same"""

    def __init__(self):
        self.path = os.path.join(CACHE, 'dates.json')
        self.known = read_json(self.path, {})
        self.changed = False

    def taken(self, path, mtime, size):
        known = self.known.get(path)
        if known and known[0] == mtime and known[1] == size:
            return known[2]
        taken = None if is_video(path) else exif_taken(path)
        taken = taken or mtime
        self.known[path] = [mtime, size, taken]
        self.changed = True
        return taken

    def save(self, kept_paths):
        if self.changed or set(self.known) - kept_paths:
            self.known = {path: value for path, value in self.known.items() if path in kept_paths}
            try:
                write_json(self.path, self.known)
            except OSError:
                pass
            self.changed = False


def scan(root, dates):
    """the pictures and videos below root (not hidden ones), oldest first"""
    found = []
    for folder, folders, names in os.walk(root):
        folders[:] = [name for name in folders if not name.startswith('.')]
        for name in names:
            if name.startswith('.') or not is_media(name):
                continue
            path = os.path.join(folder, name)
            try:
                stat = os.stat(path)
            except OSError:
                continue
            found.append((dates.taken(path, int(stat.st_mtime), stat.st_size), path, stat.st_size))
    dates.save({path for _taken, path, _size in found})
    found.sort()
    return [(path, taken, size, is_video(path)) for taken, path, size in found]


# ---------- favourites and albums ----------

class Store:
    def __init__(self):
        self.path = os.path.join(DATA, 'library.json')
        data = read_json(self.path, {})
        self.favorites = set(data.get('favorites', []))
        self.albums = [{'name': album['name'], 'items': list(album.get('items', []))}
                       for album in data.get('albums', []) if isinstance(album, dict) and album.get('name')]
        self.imported = set(data.get('imported', []))

    def save(self):
        write_json(self.path, {'favorites': sorted(self.favorites), 'albums': self.albums,
                               'imported': sorted(self.imported)})

    def album(self, name):
        return next((album for album in self.albums if album['name'] == name), None)

    def new_album(self, name):
        base, number = name.strip() or 'New Album', 1
        name = base
        while self.album(name):
            number += 1
            name = f'{base} {number}'
        self.albums.append({'name': name, 'items': []})
        self.save()
        return name

    def add_to_album(self, name, paths):
        album = self.album(name)
        if album:
            album['items'] += [path for path in paths if path not in album['items']]
            self.save()

    def remove_from_album(self, name, paths):
        album = self.album(name)
        if album:
            album['items'] = [path for path in album['items'] if path not in set(paths)]
            self.save()

    def rename_album(self, name, new_name):
        album = self.album(name)
        if album and new_name.strip() and not self.album(new_name.strip()):
            album['name'] = new_name.strip()
            self.save()

    def delete_album(self, name):
        self.albums = [album for album in self.albums if album['name'] != name]
        self.save()

    def forget(self, paths):
        """files gone (trashed): out of the favourites and albums"""
        paths = set(paths)
        self.favorites -= paths
        for album in self.albums:
            album['items'] = [path for path in album['items'] if path not in paths]
        self.save()


# ---------- thumbnails ----------

class Thumbnails:
    """those GNOME already made, else made by GNOME's thumbnailers in two threads (the newest asked first: those are
    on screen) and saved for everyone"""

    def __init__(self):
        self.factory = None
        if GnomeDesktop:
            self.factory = GnomeDesktop.DesktopThumbnailFactory.new(GnomeDesktop.DesktopThumbnailSize.LARGE)
        self.cache = collections.OrderedDict()
        self.waiting = {}
        self.jobs = queue.LifoQueue()
        for _ in range(2):
            threading.Thread(target=self._work, daemon=True).start()

    def _remember(self, uri, texture):
        self.cache[uri] = texture
        self.cache.move_to_end(uri)
        while len(self.cache) > KEEP:
            self.cache.popitem(last=False)

    def get(self, photo, callback):
        """the texture now when it is at hand; else None, and callback(texture) once it is"""
        uri = photo.uri
        if uri in self.cache:
            self.cache.move_to_end(uri)
            return self.cache[uri]
        if uri in self.waiting:
            self.waiting[uri].append(callback)
        else:
            self.waiting[uri] = [callback]
            self.jobs.put(photo.path)
        return None

    def _work(self):
        while True:
            path = self.jobs.get()
            file = Gio.File.new_for_path(path)
            uri = file.get_uri()
            texture = None
            try:
                info = file.query_info('thumbnail::path,thumbnail::is-valid,thumbnail::failed,'
                                       'standard::content-type,standard::size,time::modified',
                                       Gio.FileQueryInfoFlags.NONE, None)
                thumbnail = info.get_attribute_byte_string('thumbnail::path')
                valid = not info.has_attribute('thumbnail::is-valid') or \
                    info.get_attribute_boolean('thumbnail::is-valid')
                if thumbnail and valid:
                    texture = Gdk.Texture.new_from_filename(thumbnail)
                elif self.factory and not info.get_attribute_boolean('thumbnail::failed') and \
                        info.get_size() <= LARGEST:
                    mime, mtime = info.get_content_type(), info.get_modification_date_time().to_unix()
                    if self.factory.can_thumbnail(uri, mime, mtime):
                        try:
                            pixbuf = self.factory.generate_thumbnail(uri, mime, None)
                        except GLib.Error:
                            pixbuf = None
                        if pixbuf:
                            self.factory.save_thumbnail(pixbuf, uri, mtime, None)
                            texture = Gdk.Texture.new_for_pixbuf(pixbuf)
                        else:
                            self.factory.create_failed_thumbnail(uri, mtime, None)
            except GLib.Error:
                texture = None
            GLib.idle_add(self._deliver, uri, texture)

    def _deliver(self, uri, texture):
        self._remember(uri, texture)
        for callback in self.waiting.pop(uri, []):
            callback(texture)
        return GLib.SOURCE_REMOVE
