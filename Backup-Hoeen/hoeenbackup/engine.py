"""The backups, as Time Machine makes them: the home folder copied to a backup disk every hour, each backup a folder of
its own named by its time ("2026-10-22 14.05.00") that holds everything, while files unchanged since the backup before
are hard links to it, so a backup takes only the space of what changed (rsync --link-dest). Old backups are thinned
out: all of the last day, one a day for a month, one a week before that; when the disk gets full, the oldest go.

Where: <disk>/Hoeen Backups/<computer> <user>/. Left out: what can be had again (caches, the trash, the apps' own
files from the app store, games from Steam, containers) and the folders the user leaves out. A list of the apps from
the app store goes with every backup (.hoeen-backup/apps.txt), to install them again. The system itself needs no
backup: Hoeen OS is an image, installed anew in minutes.

The disk is a backup disk with a Linux file system (ext4, btrfs, xfs: hard links, owners and permissions kept); the
app offers to erase others for it. The settings in ~/.config/hoeen-backup/config.json, the last backup's result and
a running one's progress in ~/.local/state/hoeen-backup/state.json (the app watches it)."""

import datetime
import fcntl
import json
import os
import re
import shutil
import socket
import subprocess
import time

from gi.repository import GLib

CONFIG = os.path.join(GLib.get_user_config_dir(), 'hoeen-backup', 'config.json')
STATE_DIR = os.path.join(GLib.get_user_state_dir(), 'hoeen-backup')
STATE = os.path.join(STATE_DIR, 'state.json')
LOCK = os.path.join(STATE_DIR, 'lock')
FOLDER = 'Hoeen Backups'
STAMP = '%Y-%m-%d %H.%M.%S'
INTERVAL = 3600                  # automatic backups: every hour
SUITABLE = ('ext4', 'ext3', 'btrfs', 'xfs', 'f2fs')
# what can be had again, relative to the home folder (rsync patterns, anchored)
LEFT_OUT = ['/.cache/', '/.local/share/Trash/', '/.local/share/flatpak/', '/.var/app/*/cache/',
            '/.var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/', '/.local/share/Steam/steamapps/',
            '/.local/share/containers/', '/.local/share/gnome-boxes/images/', '/.thumbnails/',
            '/.local/share/hoeen-windows/drive_c/windows/', '*.part', '*.crdownload', '/.xsession-errors*']


# ---------- settings and state ----------

def load(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.new', 'w') as f:
        json.dump(data, f, indent=1)
    os.replace(path + '.new', path)


def config():
    """{'disk': {'uuid', 'name'} or None, 'automatic': bool, 'excluded': [paths]}"""
    data = load(CONFIG, {})
    return {'disk': data.get('disk'), 'automatic': data.get('automatic', True), 'excluded': data.get('excluded', [])}


def save_config(data):
    save(CONFIG, data)


def state():
    return load(STATE, {})


def save_state(data):
    save(STATE, data)


# ---------- the disk ----------

def device_of(uuid):
    path = os.path.join('/dev/disk/by-uuid', uuid)
    return os.path.realpath(path) if os.path.exists(path) else None


def mount_point(device):
    """where the device is mounted (its first place), or None"""
    try:
        with open('/proc/self/mounts') as f:
            for line in f:
                fields = line.split()
                if os.path.realpath(fields[0]) == device:
                    return fields[1].replace('\\040', ' ')
    except OSError:
        pass
    return None


def file_system(path):
    """the file system type at path"""
    best, kind = '', None
    try:
        with open('/proc/self/mounts') as f:
            for line in f:
                fields = line.split()
                point = fields[1].replace('\\040', ' ')
                if (path == point or path.startswith(point.rstrip('/') + '/')) and len(point) >= len(best):
                    best, kind = point, fields[2]
    except OSError:
        pass
    return kind


def disk_path(disk, mount=True):
    """the backup disk's mount point (mounted when it is connected but not mounted, as GNOME would), or None"""
    if not disk or not disk.get('uuid'):
        return None
    device = device_of(disk['uuid'])
    if device is None:
        return None
    point = mount_point(device)
    if point is None and mount:
        subprocess.run(['udisksctl', 'mount', '--no-user-interaction', '-b', device], capture_output=True)
        point = mount_point(device)
    return point


def machine_folder(point):
    user = os.environ.get('USER') or os.path.basename(GLib.get_home_dir())
    return os.path.join(point, FOLDER, f'{socket.gethostname()} {user}')


# ---------- the backups on a disk ----------

def backups(folder):
    """the finished backups in folder, oldest first: [(time, path)]"""
    found = []
    try:
        names = os.listdir(folder)
    except OSError:
        return found
    for name in names:
        try:
            when = datetime.datetime.strptime(name, STAMP)
        except ValueError:
            continue
        found.append((when, os.path.join(folder, name)))
    return sorted(found)


def to_thin(found, now):
    """which backups go: of the last day all stay, of the last month the newest of each day, before that the newest
    of each week; the newest stays always"""
    keep = set()
    days, weeks = {}, {}
    for when, path in found:
        age = now - when
        if age < datetime.timedelta(days=1):
            keep.add(path)
        elif age < datetime.timedelta(days=30):
            days[when.date()] = path        # sorted oldest first: the last one of a day wins
        else:
            weeks[when.isocalendar()[:2]] = path
    keep |= set(days.values()) | set(weeks.values())
    if found:
        keep.add(found[-1][1])
    return [path for _when, path in found if path not in keep]


def free_fraction(path):
    disk = os.statvfs(path)
    return disk.f_bavail / max(1, disk.f_blocks)


def remove(path):
    """a backup deleted (its hard links: only what no other backup shares is freed); read-only folders made writable
    first"""
    def writable(function, name, _info):
        try:
            os.chmod(os.path.dirname(name), 0o700)
            os.chmod(name, 0o700)
            function(name)
        except OSError:
            pass
    shutil.rmtree(path, onerror=writable)


# ---------- making a backup ----------

class Busy(Exception):
    pass


def run(progress=None, automatic=False):
    """one backup now; progress(fraction, text) while rsync copies. Returns the new backup's path, or None when there
    was nothing to do (automatic, and turned off or not due or the disk not there)"""
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(LOCK, 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Busy('A backup is running already')
        return _run(progress, automatic)


def running():
    """whether a backup is running now (in this process or another)"""
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(LOCK, 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        return False


def _run(progress, automatic):
    settings = config()
    status = state()
    if automatic and (not settings['automatic'] or time.time() - status.get('last', 0) < INTERVAL - 300):
        return None
    point = disk_path(settings['disk'])
    if point is None:
        if automatic:
            return None
        raise RuntimeError('The backup disk is not connected')
    folder = machine_folder(point)
    os.makedirs(folder, exist_ok=True)
    found = backups(folder)
    now = datetime.datetime.now()
    name = now.strftime(STAMP)
    work = os.path.join(folder, '.' + name + '.inprogress')
    for leftover in os.listdir(folder):  # a backup broken off before (the computer went off): started anew
        if leftover.endswith('.inprogress'):
            remove(os.path.join(folder, leftover))
    status.update(running=True, progress=0.0, started=time.time(), error=None)
    save_state(status)
    home = GLib.get_home_dir()
    patterns = os.path.join(STATE_DIR, 'left-out.txt')
    with open(patterns, 'w') as f:
        for pattern in LEFT_OUT:
            f.write(pattern + '\n')
        for path in settings['excluded']:
            if path.startswith(home + '/'):
                f.write('/' + os.path.relpath(path, home).replace('[', '\\[') + '/\n')
    argv = ['rsync', '-aH', '--delete', '--delete-excluded', '--no-inc-recursive', '--info=progress2',
            f'--exclude-from={patterns}', home + '/', work + '/']
    if found:
        argv.insert(1, f'--link-dest={found[-1][1]}')
    try:
        code = _rsync(argv, progress, status)
        if code not in (0, 23, 24):  # 23, 24: some files could not be read or vanished: the rest is kept
            raise RuntimeError(f'Copying stopped (rsync {code})')
        _apps(work)
        final = os.path.join(folder, name)
        os.rename(work, final)
    except BaseException as error:
        if os.path.exists(work):
            remove(work)
        status.update(running=False, error=str(error) or type(error).__name__, failed=time.time())
        save_state(status)
        raise
    status.update(running=False, progress=1.0, last=time.time(), last_path=final, error=None,
                  incomplete=code != 0)
    save_state(status)
    _make_room(folder, now)
    return final


def _rsync(argv, progress, status):
    process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1,
                               errors='replace', start_new_session=True)
    last = 0.0
    buffer = ''
    try:
        while True:
            chunk = process.stdout.read(256)
            if not chunk:
                break
            buffer += chunk
            parts = re.split(r'[\r\n]', buffer)
            buffer = parts.pop()
            for line in parts:
                percent = re.search(r'\s(\d{1,3})%\s', ' ' + line + ' ')
                if percent and time.monotonic() - last > 1:
                    last = time.monotonic()
                    fraction = int(percent.group(1)) / 100
                    status['progress'] = fraction
                    save_state(status)
                    if progress:
                        progress(fraction, line.strip())
    except BaseException:
        process.terminate()
        process.wait()
        raise
    return process.wait()


def _apps(work):
    """the list of the apps from the app store, to install them again on a new computer"""
    folder = os.path.join(work, '.hoeen-backup')
    os.makedirs(folder, exist_ok=True)
    try:
        out = subprocess.run(['flatpak', 'list', '--app', '--columns=application,installation'],
                             capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        out = ''
    with open(os.path.join(folder, 'apps.txt'), 'w') as f:
        f.write(out)


def _make_room(folder, now):
    """old backups thinned out; while the disk is nearly full (below a tenth free), the oldest go too"""
    for path in to_thin(backups(folder), now):
        remove(path)
    found = backups(folder)
    while len(found) > 1 and free_fraction(folder) < 0.10:
        remove(found[0][1])
        found = backups(folder)


# ---------- restoring ----------

def restore(source, home=None):
    """an item of a backup put back where it was (its place in the home folder); one that is there now is kept and
    the restored one gets a number ("name 2"). Returns the restored path."""
    home = home or GLib.get_home_dir()
    match = re.search(r'/(\d{4}-\d{2}-\d{2} \d{2}\.\d{2}\.\d{2})(/.*)$', source)
    if not match:
        raise ValueError('Not in a backup')
    target = home + match.group(2)
    if os.path.lexists(target):
        stem, dot, ending = os.path.basename(target).partition('.')
        number = 2
        while True:
            candidate = os.path.join(os.path.dirname(target), f'{stem} {number}' + (dot + ending if dot else ''))
            if not os.path.lexists(candidate):
                target = candidate
                break
            number += 1
    os.makedirs(os.path.dirname(target), exist_ok=True)
    if os.path.isdir(source) and not os.path.islink(source):
        shutil.copytree(source, target, symlinks=True)
    else:
        shutil.copy2(source, target, follow_symlinks=False)
    return target
