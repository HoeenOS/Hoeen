"""Importing from phones, cameras and memory cards: what GNOME mounts (gvfs: Android phones over MTP, iPhones and
cameras over PTP, a card as a drive) and has a DCIM folder. The pictures and videos are copied into
Pictures/Imports/<the day they were taken>; what was imported once is remembered (also when it was moved or deleted
afterwards), so "Import All New Items" brings only new ones."""

import os
import threading
import time

from gi.repository import Gio, GLib

from .library import is_media, is_video, pictures_folder

ATTRIBUTES = 'standard::name,standard::type,standard::size,time::modified,standard::is-hidden'


class Device:
    def __init__(self, mount, dcim):
        self.mount = mount
        self.dcim = dcim
        self.name = mount.get_name()
        self.icon = mount.get_symbolic_icon()
        self.id = mount.get_uuid() or mount.get_root().get_uri()


class Item:
    """a picture or video on the device"""

    def __init__(self, device, file, size, mtime):
        self.device = device
        self.file = file
        self.name = file.get_basename()
        self.size = size
        self.mtime = mtime
        self.video = is_video(self.name)
        # what the thumbnails read: the file through gvfs' FUSE folder, when there is one
        self.path = file.get_path()

    @property
    def key(self):
        return f'{self.device.id}:{self.device.dcim.get_relative_path(self.file)}:{self.size}'


def find_dcim(mount):
    """the DCIM folder at the mount's root or one level below (an Android phone: "Internal shared storage/DCIM")"""
    root = mount.get_root()
    candidates = [root]
    try:
        for info in root.enumerate_children(ATTRIBUTES, Gio.FileQueryInfoFlags.NONE, None):
            if info.get_file_type() == Gio.FileType.DIRECTORY and not info.get_is_hidden():
                candidates.append(root.get_child(info.get_name()))
    except GLib.Error:
        pass
    for folder in candidates:
        dcim = folder.get_child('DCIM')
        try:
            if dcim.query_file_type(Gio.FileQueryInfoFlags.NONE, None) == Gio.FileType.DIRECTORY:
                return dcim
        except GLib.Error:
            continue
    return None


class Devices:
    """the mounts with a DCIM folder; changed() when one comes or goes"""

    def __init__(self, changed):
        self.changed = changed
        self.devices = []
        self.monitor = Gio.VolumeMonitor.get()
        self.monitor.connect('mount-added', lambda *_: self.refresh())
        self.monitor.connect('mount-removed', lambda *_: self.refresh())
        self.refresh()

    def refresh(self):
        mounts = [mount for mount in self.monitor.get_mounts() if not mount.is_shadowed()]

        def look():
            found = []
            for mount in mounts:
                # the system's own drives aren't cameras
                if mount.get_root().get_path() in ('/', GLib.get_home_dir()):
                    continue
                dcim = find_dcim(mount)
                if dcim:
                    found.append(Device(mount, dcim))
            GLib.idle_add(self._found, found)
        threading.Thread(target=look, daemon=True).start()

    def _found(self, found):
        self.devices = found
        self.changed()
        return GLib.SOURCE_REMOVE


def list_items(device, done):
    """done(items) with the device's pictures and videos (in a thread: a phone answers slowly)"""
    def walk():
        items, folders = [], [device.dcim]
        while folders:
            folder = folders.pop()
            try:
                children = folder.enumerate_children(ATTRIBUTES, Gio.FileQueryInfoFlags.NONE, None)
            except GLib.Error:
                continue
            for info in children:
                name = info.get_name()
                if info.get_is_hidden() or name.startswith('.'):
                    continue
                child = folder.get_child(name)
                if info.get_file_type() == Gio.FileType.DIRECTORY:
                    folders.append(child)
                elif is_media(name):
                    modified = info.get_modification_date_time()
                    items.append(Item(device, child, info.get_size(), modified.to_unix() if modified else 0))
        items.sort(key=lambda item: (item.mtime, item.name))
        GLib.idle_add(lambda: done(items) and False)
    threading.Thread(target=walk, daemon=True).start()


def target_for(item):
    """Pictures/Imports/2026-11-19/IMG_1234.JPG; a name already there (another file) gets a number"""
    day = time.strftime('%Y-%m-%d', time.localtime(item.mtime or time.time()))
    folder = os.path.join(pictures_folder(), 'Imports', day)
    stem, extension = os.path.splitext(item.name)
    path, number = os.path.join(folder, item.name), 1
    while os.path.exists(path):
        if os.path.getsize(path) == item.size:
            return path, True          # the same file is there already
        number += 1
        path = os.path.join(folder, f'{stem} {number}{extension}')
    return path, False


class Importer:
    """copies items one after the other in a thread; progress(done, total) and finished(copied, problems)"""

    def __init__(self, items, store, progress, finished):
        self.items = items
        self.store = store
        self.progress = progress
        self.finished = finished
        self.cancellable = Gio.Cancellable()
        threading.Thread(target=self._run, daemon=True).start()

    def cancel(self):
        self.cancellable.cancel()

    def _run(self):
        copied, problems = [], []
        for index, item in enumerate(self.items):
            if self.cancellable.is_cancelled():
                break
            path, there = target_for(item)
            if not there:
                try:
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    partial = Gio.File.new_for_path(path + '.part')
                    item.file.copy(partial, Gio.FileCopyFlags.OVERWRITE, self.cancellable, None, None)
                    os.replace(path + '.part', path)
                    if item.mtime:
                        os.utime(path, (item.mtime, item.mtime))
                    copied.append(path)
                except (GLib.Error, OSError) as error:
                    if os.path.exists(path + '.part'):
                        os.unlink(path + '.part')
                    if self.cancellable.is_cancelled():
                        break
                    problems.append(f'{item.name}: {getattr(error, "message", None) or error}')
                    continue
            GLib.idle_add(self._imported, item.key)
            GLib.idle_add(self.progress, index + 1, len(self.items))
        GLib.idle_add(self.finished, copied, problems)

    def _imported(self, key):
        self.store.imported.add(key)
        return GLib.SOURCE_REMOVE
