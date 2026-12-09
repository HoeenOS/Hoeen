"""File operations for Files Hoeen: copy, move, move to the trash, put back, delete, empty the trash, expand an
archive, compress into a .zip. Each runs in a thread and reports its progress; the window shows it in a bar at the
bottom."""

import os
import shutil
import tempfile
import threading
import time
import zipfile

from gi.repository import Gio, GLib, GObject

try:
    import libarchive
except ImportError:  # archives then open with whatever app is set for them
    libarchive = None

COPY_FLAGS = Gio.FileCopyFlags.NOFOLLOW_SYMLINKS | Gio.FileCopyFlags.ALL_METADATA
QUERY = Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS
VERBS = {'copy': 'Copying', 'move': 'Moving', 'trash': 'Moving to the Trash', 'delete': 'Deleting',
         'restore': 'Putting back', 'empty': 'Emptying the Trash', 'extract': 'Expanding', 'compress': 'Compressing'}
# what Files expands itself (libarchive reads them all): archives of several files, and single compressed files
ARCHIVES = {'application/zip', 'application/x-zip-compressed', 'application/x-7z-compressed', 'application/vnd.rar',
            'application/x-rar', 'application/x-rar-compressed', 'application/x-tar', 'application/x-compressed-tar',
            'application/x-bzip-compressed-tar', 'application/x-bzip2-compressed-tar', 'application/x-xz-compressed-tar',
            'application/x-zstd-compressed-tar', 'application/x-lzma-compressed-tar', 'application/x-lzip-compressed-tar',
            'application/x-cpio', 'application/vnd.ms-cab-compressed', 'application/x-lha', 'application/x-lzh-compressed'}
COMPRESSED = {'application/gzip': '.gz', 'application/x-gzip': '.gz', 'application/x-xz': '.xz',
              'application/x-bzip2': '.bz2', 'application/x-bzip': '.bz2', 'application/zstd': '.zst',
              'application/x-zstd': '.zst', 'application/x-lzma': '.lzma', 'application/x-lzip': '.lz'}
ARCHIVE_ENDINGS = ('.tar.gz', '.tar.bz2', '.tar.xz', '.tar.zst', '.tar.lz', '.tar.lzma', '.tgz', '.tbz2', '.txz',
                   '.tar', '.zip', '.7z', '.rar', '.cab', '.cpio', '.lha', '.lzh')
CHUNK = 1024 * 1024


def is_archive(content_type):
    return libarchive is not None and (content_type in ARCHIVES or content_type in COMPRESSED)


def cancelled():
    return GLib.Error.new_literal(Gio.io_error_quark(), 'Cancelled', Gio.IOErrorEnum.CANCELLED)


def split_name(name, is_dir):
    if is_dir or name.startswith('.') or '.' not in name:
        return name, ''
    stem, dot, extension = name.rpartition('.')
    if stem.endswith('.tar'):  # archive.tar.gz stays one extension
        stem, extension = stem[:-4], 'tar.' + extension
    return stem, '.' + extension


def free_name(folder, name, is_dir, copy_word=False):
    """name, or Finder's "name 2", "name 3"... ("name copy", "name copy 2" for a copy next to its original)"""
    stem, extension = split_name(name, is_dir)
    candidates = ([f'{stem} copy{extension}'] + [f'{stem} copy {n}{extension}' for n in range(2, 1000)]
                  if copy_word else [f'{stem} {n}{extension}' for n in range(2, 1000)])
    for candidate in candidates:
        if not folder.get_child(candidate).query_exists(None):
            return candidate
    return f'{stem} {GLib.get_real_time()}{extension}'


def is_dir(file):
    return file.query_file_type(QUERY, None) == Gio.FileType.DIRECTORY


class Operation(GObject.Object):
    """kind: copy, move (sources into target), trash, delete, restore (trash items back where they were), empty.
    conflict: what to do when an item of that name is already in the target: 'keep' (both: the new one is renamed)
    or 'replace'."""

    __gsignals__ = {
        'progress': (GObject.SignalFlags.RUN_FIRST, None, (float, str)),
        'finished': (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, kind, sources, target=None, conflict='keep', passphrase=None):
        super().__init__()
        self.kind = kind
        self.passphrase = passphrase  # an encrypted archive's
        self.needs_passphrase = None  # the encrypted archive that could not be expanded without (another) one
        self.sources = list(sources)
        self.target = target
        self.conflict = conflict
        self.cancellable = Gio.Cancellable()
        self.results = []  # the new files (copy, move)
        self.errors = []
        self.untrashable = []  # on a disk without a trash (/tmp...): the window offers to delete them
        self.total = 0
        self.done = 0
        self.items_done = 0
        self.last_report = 0

    @property
    def title(self):
        count = len(self.sources)
        what = (f'“{self.sources[0].get_basename()}”' if count == 1 else f'{count} items') if self.sources \
            else 'the Trash'
        if self.kind in ('copy', 'move') and self.target:
            return f'{VERBS[self.kind]} {what} to “{self.target.get_basename() or self.target.get_uri()}”'
        return f'{VERBS[self.kind]} {what}'

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def cancel(self):
        self.cancellable.cancel()

    # ---------- in the thread ----------

    def _report(self, force=False):
        now = GLib.get_monotonic_time()
        if force or now - self.last_report > 100_000:
            self.last_report = now
            fraction = self.done / self.total if self.total else 0.0
            if self.kind in ('copy', 'move', 'extract', 'compress') and self.total:
                text = f'{GLib.format_size(self.done)} of {GLib.format_size(self.total)}'
            else:
                text = f'{self.items_done} of {len(self.sources)}'
            GLib.idle_add(self.emit, 'progress', min(1.0, fraction), text)

    def _size(self, file):
        """bytes below file, for the progress of a copy"""
        try:
            info = file.query_info('standard::type,standard::size', QUERY, self.cancellable)
        except GLib.Error:
            return 0
        if info.get_file_type() != Gio.FileType.DIRECTORY:
            return info.get_size()
        total = 0
        try:
            for child in file.enumerate_children('standard::name,standard::type,standard::size', QUERY,
                                                 self.cancellable):
                if child.get_file_type() == Gio.FileType.DIRECTORY:
                    total += self._size(file.get_child(child.get_name()))
                else:
                    total += child.get_size()
        except GLib.Error:
            pass
        return total

    def _run(self):
        try:
            if self.kind == 'copy':
                self.total = sum(self._size(source) for source in self.sources)
                for source in self.sources:
                    self._transfer(source, move=False)
            elif self.kind == 'move':
                for source in self.sources:
                    self._transfer(source, move=True)
            elif self.kind == 'trash':
                self.total = len(self.sources)
                for source in self.sources:
                    self._one(self._trash, source)
            elif self.kind == 'delete':
                self.total = len(self.sources)
                for source in self.sources:
                    self._one(self._delete_tree, source)
            elif self.kind == 'restore':
                self.total = len(self.sources)
                for source in self.sources:
                    self._one(self._restore, source)
            elif self.kind == 'empty':
                trash = Gio.File.new_for_uri('trash:///')
                children = list(trash.enumerate_children('standard::name', QUERY, self.cancellable))
                self.sources = [trash.get_child(info.get_name()) for info in children]
                self.total = len(self.sources)
                for source in self.sources:
                    self._one(lambda f: f.delete(self.cancellable), source)
            elif self.kind == 'extract':
                self.total = sum(self._size(source) for source in self.sources)
                for source in self.sources:
                    self._extract(source)
            elif self.kind == 'compress':
                self.total = sum(self._size(source) for source in self.sources)
                self._compress()
        except GLib.Error as error:
            if not error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                self.errors.append(error.message)
        self._report(force=True)
        GLib.idle_add(self.emit, 'finished', '\n'.join(self.errors[:5]))

    def _one(self, work, file):
        if self.cancellable.is_cancelled():
            return
        try:
            work(file)
        except GLib.Error as error:
            if error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                raise
            self.errors.append(f'{file.get_basename()}: {error.message}')
        self.items_done += 1
        self.done += 1
        self._report()

    def _trash(self, file):
        try:
            file.trash(self.cancellable)
        except GLib.Error as error:
            if not error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.NOT_SUPPORTED):
                raise
            self.untrashable.append(file)

    def _destination(self, source):
        name = source.get_basename()
        target = self.target.get_child(name)
        same_place = source.get_parent() is not None and source.get_parent().equal(self.target)
        if same_place and self.kind == 'copy':
            return self.target.get_child(free_name(self.target, name, is_dir(source), copy_word=True))
        if same_place:
            return None  # moving onto itself: nothing to do
        if target.query_exists(None):
            if self.conflict == 'replace':
                self._delete_tree(target)
            else:
                return self.target.get_child(free_name(self.target, name, is_dir(source)))
        return target

    def _transfer(self, source, move):
        if self.cancellable.is_cancelled():
            return
        if self.target.has_prefix(source) or self.target.equal(source):
            self.errors.append(f'“{source.get_basename()}” cannot go into itself')
            return
        try:
            target = self._destination(source)
            if target is None:
                return
            if move:
                try:  # on the same filesystem a rename, at once, also for folders
                    source.move(target, Gio.FileCopyFlags.NOFOLLOW_SYMLINKS | Gio.FileCopyFlags.NO_FALLBACK_FOR_MOVE,
                                self.cancellable, None, None)
                    self.results.append(target)
                    self.items_done += 1
                    self._report()
                    return
                except GLib.Error as error:
                    if not (error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.NOT_SUPPORTED)
                            or error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.WOULD_RECURSE)):
                        raise
                self.total += self._size(source)
            self._copy_tree(source, target)
            if move and not self.cancellable.is_cancelled():
                self._delete_tree(source)
            self.results.append(target)
            self.items_done += 1
        except GLib.Error as error:
            if error.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                raise
            self.errors.append(f'{source.get_basename()}: {error.message}')

    def _copy_tree(self, source, target):
        if is_dir(source):
            target.make_directory(self.cancellable)
            for info in source.enumerate_children('standard::name', QUERY, self.cancellable):
                self._copy_tree(source.get_child(info.get_name()), target.get_child(info.get_name()))
            return
        base = self.done

        def progress(current, _total, *_data):
            self.done = base + current
            self._report()
        source.copy(target, COPY_FLAGS, self.cancellable, progress, None)
        self.done = base + max(0, self._size_of(target))
        self._report()

    def _size_of(self, file):
        try:
            return file.query_info('standard::size', QUERY, None).get_size()
        except GLib.Error:
            return 0

    def _delete_tree(self, file):
        if is_dir(file):
            for info in file.enumerate_children('standard::name', QUERY, self.cancellable):
                self._delete_tree(file.get_child(info.get_name()))
        file.delete(self.cancellable)

    def _restore(self, file):
        info = file.query_info('trash::orig-path', QUERY, self.cancellable)
        original = info.get_attribute_byte_string('trash::orig-path')
        if not original:
            raise GLib.Error('It is not known where this item was')
        target = Gio.File.new_for_path(original)
        parent = target.get_parent()
        if parent and not parent.query_exists(None):
            parent.make_directory_with_parents(self.cancellable)
        if target.query_exists(None):
            target = parent.get_child(free_name(parent, target.get_basename(), is_dir(file)))
        file.move(target, Gio.FileCopyFlags.NOFOLLOW_SYMLINKS, self.cancellable, None, None)
        self.results.append(target)


    # ---------- archives ----------

    def _extract(self, archive):
        """an archive expanded as the Finder expands it: into a hidden folder beside it first, then its one item, or a
        folder of the archive's name with its items, put beside it (a number added when the name is taken)"""
        if self.cancellable.is_cancelled():
            return
        path = archive.get_path()
        folder = os.path.dirname(path)
        content_type = archive.query_info('standard::content-type', QUERY, None).get_content_type()
        single = COMPRESSED.get(content_type)
        base = self.done
        work = tempfile.mkdtemp(prefix='.' + os.path.basename(path) + '.', suffix='.expanding', dir=folder)
        try:
            raw_name = None
            if single:  # one compressed file: named as the archive without its ending
                raw_name = os.path.basename(path)
                raw_name = raw_name[:-len(single)] if raw_name.endswith(single) and len(raw_name) > len(single) \
                    else raw_name + '.out'
            with open(path, 'rb') as stream:
                self._unpack(stream, work, base, raw_name)
            items = os.listdir(work)
            if not items:
                self.errors.append(f'{archive.get_basename()}: there is nothing in it')
                return
            parent = Gio.File.new_for_path(folder)
            if len(items) == 1:
                item = os.path.join(work, items[0])
                name, item_is_dir = items[0], os.path.isdir(item) and not os.path.islink(item)
            else:
                stem = os.path.basename(path)
                for ending in ARCHIVE_ENDINGS:
                    if stem.lower().endswith(ending) and len(stem) > len(ending):
                        stem = stem[:-len(ending)]
                        break
                name, item_is_dir, item = stem, True, work
            target = os.path.join(folder, name)
            if os.path.lexists(target):
                target = os.path.join(folder, free_name(parent, name, item_is_dir))
            os.rename(item, target)
            self.results.append(Gio.File.new_for_path(target))
            self.items_done += 1
        except libarchive.ArchiveError as error:
            if 'assphrase' in str(error):
                self.needs_passphrase = archive
            else:
                self.errors.append(f'{archive.get_basename()}: {getattr(error, "msg", None) or error}')
        except OSError as error:
            self.errors.append(f'{archive.get_basename()}: {error.strerror or error}')
        finally:
            shutil.rmtree(work, ignore_errors=True)
            self.done = base + self._size(archive)
            self._report()

    def _unpack(self, stream, root, base, raw_name=None):
        """the archive's entries written below root; never outside it (no absolute paths, no "..", nothing written
        through a link the archive made), without set-id bits, owned by the user"""
        root_real = os.path.realpath(root)
        fd = stream.fileno()

        def inside(path):
            real = os.path.realpath(path)
            return real == root_real or real.startswith(root_real + os.sep)

        def parts_of(name):
            parts = [p for p in name.replace('\\', '/').split('/') if p not in ('', '.')]
            return None if not parts or '..' in parts else parts

        with libarchive.fd_reader(fd, format_name='raw' if raw_name else 'all',
                                  filter_name='all', passphrase=self.passphrase) as entries:
            for entry in entries:
                if self.cancellable.is_cancelled():
                    raise cancelled()
                parts = [raw_name] if raw_name else parts_of(entry.pathname or '')
                if parts is None:
                    continue
                path = os.path.join(root, *parts)
                parent = os.path.dirname(path)
                if not inside(parent):
                    continue
                os.makedirs(parent, exist_ok=True)
                if not inside(parent):
                    continue
                if entry.isdir:
                    if not os.path.lexists(path):
                        os.mkdir(path, 0o755)
                elif entry.issym:
                    if os.path.lexists(path) and not os.path.isdir(path):
                        os.unlink(path)
                    os.symlink(entry.linkpath, path)
                elif entry.islnk:
                    link = parts_of(entry.linkpath or '')
                    original = os.path.join(root, *link) if link else None
                    if original and inside(original) and os.path.isfile(original) and not os.path.islink(original):
                        if os.path.lexists(path):
                            os.unlink(path)
                        os.link(original, path)
                elif entry.isreg:
                    if os.path.lexists(path) and not os.path.isdir(path):
                        os.unlink(path)
                    out = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                    with os.fdopen(out, 'wb') as target:
                        for block in entry.get_blocks():
                            if self.cancellable.is_cancelled():
                                raise cancelled()
                            target.write(block)
                            self.done = base + os.lseek(fd, 0, os.SEEK_CUR)
                            self._report()
                    os.chmod(path, ((entry.perm or 0o644) & 0o777) | 0o600)
                    if entry.mtime:
                        os.utime(path, (entry.mtime, entry.mtime))
                self.done = base + os.lseek(fd, 0, os.SEEK_CUR)
                self._report()

    def _compress(self):
        """the items into a .zip beside them, as the Finder compresses: one item gives "name.zip", more give
        "Archive.zip" (a number added when the name is taken); written under a hidden name until it is complete"""
        folder = self.target
        name = (self.sources[0].get_basename() + '.zip') if len(self.sources) == 1 else 'Archive.zip'
        if folder.get_child(name).query_exists(None):
            name = free_name(folder, name, False)
        target = os.path.join(folder.get_path(), name)
        part = os.path.join(folder.get_path(), '.' + name + '.part')
        try:
            with zipfile.ZipFile(part, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
                for source in self.sources:
                    path = source.get_path()
                    start = os.path.dirname(path)
                    if os.path.isdir(path) and not os.path.islink(path):
                        for here, folders, files in os.walk(path):
                            folders.sort()
                            relative = os.path.relpath(here, start)
                            entry = zipfile.ZipInfo(relative + '/', self._stamp(here))
                            entry.external_attr = (0o40755 << 16) | 0x10  # a folder (Unix and DOS)
                            archive.writestr(entry, b'')
                            for file in sorted(files):
                                self._zip_file(archive, os.path.join(here, file), os.path.join(relative, file))
                    else:
                        self._zip_file(archive, path, os.path.basename(path))
                    self.items_done += 1
            os.replace(part, target)
            self.results.append(Gio.File.new_for_path(target))
        except OSError as error:
            self.errors.append(f'{name}: {error.strerror or error}')
        finally:
            if os.path.exists(part):
                os.unlink(part)

    @staticmethod
    def _stamp(path):
        try:
            return time.localtime(max(os.stat(path).st_mtime, 315532800))[:6]  # zip knows no time before 1980
        except OSError:
            return (1980, 1, 1, 0, 0, 0)

    def _zip_file(self, archive, path, name):
        if self.cancellable.is_cancelled():
            raise cancelled()
        info = zipfile.ZipInfo(name, self._stamp(path))
        info.compress_type = zipfile.ZIP_DEFLATED
        try:
            info.external_attr = (os.stat(path).st_mode & 0o777) << 16
            with open(path, 'rb') as source, archive.open(info, 'w', force_zip64=True) as target:
                while chunk := source.read(CHUNK):
                    if self.cancellable.is_cancelled():
                        raise cancelled()
                    target.write(chunk)
                    self.done += len(chunk)
                    self._report()
        except OSError as error:  # a broken link, a file without access: left out, said so
            self.errors.append(f'{name}: {error.strerror or error}')


def trashed_items(paths):
    """the trash's items that were at these paths (newest first), to put them back after an Undo"""
    wanted = set(paths)
    trash = Gio.File.new_for_uri('trash:///')
    found = {}
    try:
        for info in trash.enumerate_children('standard::name,trash::orig-path,trash::deletion-date', QUERY, None):
            original = info.get_attribute_byte_string('trash::orig-path')
            if original in wanted:
                date = info.get_attribute_string('trash::deletion-date') or ''
                if original not in found or date > found[original][0]:
                    found[original] = (date, trash.get_child(info.get_name()))
    except GLib.Error:
        pass
    return [item for _date, item in found.values()]


def home_relative(file):
    path = file.get_path()
    home = os.path.expanduser('~')
    if path and (path == home or path.startswith(home + '/')):
        return '~' + path[len(home):]
    return path or file.get_uri()
