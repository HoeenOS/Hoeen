"""What Activity Monitor shows: the processes (CPU, memory, disk, network of each) and the computer's totals, read
with psutil every refresh. Processes keep their objects between refreshes, so their CPU share is measured over the
time since the last one.

The table shows an app's processes together, as one row (their values added up) to open: an app is what GNOME started
it as (systemd's unit of the app, which everything the app starts stays in: Firefox's, VS Code's or a terminal's many
processes), or a program of an installed app started elsewhere (Firefox from a terminal). A service's processes are one
row too, the kernel's threads another; other processes are rows of their own."""

import os
import re
import time

import psutil
from gi.repository import Gdk, Gio, GLib, GObject, Gtk

ME = os.getuid()
# programs that run others (an app's launcher may name one): no app is known by them
RUNNERS = {'python', 'python3', 'sh', 'bash', 'env', 'gjs', 'java', 'node', 'electron', 'perl', 'ruby', 'flatpak',
           'bwrap', 'wine', 'wine64', 'mono', 'dbus-send', 'gapplication', 'xdg-open', 'gio'}
# those that run a script named on their command line (shown by the script's name)
SCRIPT_RUNNERS = {'python', 'python3', 'sh', 'bash', 'perl', 'ruby', 'gjs'}


class Row(GObject.Object):
    """A row of the table: a process, or a group of them (its properties change with every refresh)."""
    __gtype_name__ = 'HoeenProcRow'

    pid = GObject.Property(type=int)
    name = GObject.Property(type=str)
    user = GObject.Property(type=str)
    mine = GObject.Property(type=bool, default=False)
    cpu = GObject.Property(type=float)              # % of one core (like macOS: can pass 100)
    cpu_time = GObject.Property(type=float)         # seconds
    threads = GObject.Property(type=int)
    memory = GObject.Property(type=GObject.TYPE_UINT64)
    read = GObject.Property(type=GObject.TYPE_UINT64)
    written = GObject.Property(type=GObject.TYPE_UINT64)
    connections = GObject.Property(type=int)
    icon = GObject.Property(type=Gio.Icon)


class Proc(Row):
    """One process."""
    __gtype_name__ = 'HoeenProc'

    def __init__(self, process, name):
        super().__init__()
        self.process = process
        self.pid = process.pid
        self.name = name
        self.key = None  # what it is grouped by (Sampler._key)
        try:
            self.ppid = process.ppid()
        except psutil.Error:
            self.ppid = 0


class Group(Row):
    """The processes of one app (or of one service, or the kernel's threads) as one row: their values added up, the
    main process's ID and user. Its children (the processes) show when it is opened."""
    __gtype_name__ = 'HoeenProcGroup'
    SUMS = ('cpu', 'cpu_time', 'threads', 'memory', 'read', 'written', 'connections')

    count = GObject.Property(type=int)

    def __init__(self, key, name, icon):
        super().__init__()
        self.key = key
        self.name = name
        self.icon = icon
        self.children = Gio.ListStore(item_type=Proc)

    def add(self, proc):
        self.children.append(proc)
        self.count = self.children.get_n_items()

    def remove(self, proc):
        found, position = self.children.find(proc)
        if found:
            self.children.remove(position)
        self.count = self.children.get_n_items()

    def procs(self):
        return [self.children.get_item(i) for i in range(self.children.get_n_items())]

    def root(self):
        """the main process: the first one whose parent isn't of the group"""
        procs = self.procs()
        pids = {proc.pid for proc in procs}
        tops = [proc for proc in procs if proc.ppid not in pids] or procs
        return min(tops, key=lambda proc: proc.pid) if tops else None

    def update(self):
        procs = self.procs()
        for prop in self.SUMS:
            total = sum(proc.get_property(prop) for proc in procs)
            if self.get_property(prop) != total:
                self.set_property(prop, total)
        root = self.root()
        if root is not None:
            self.pid, self.user = root.pid, root.user
            if self.key[0] == 'unit':
                self.name = root.name
        mine = any(proc.mine for proc in procs)
        if self.mine != mine:
            self.mine = mine


def _apps():
    """executable name → app id of the apps in the app grid, so a program of an app started elsewhere is the app (the
    app named like the program first)"""
    apps = {}
    for info in Gio.AppInfo.get_all():
        executable = os.path.basename(info.get_executable() or '').lower()
        if not executable or executable in RUNNERS or not info.should_show() or not info.get_id():
            continue
        if executable not in apps or info.get_id().lower().removesuffix('.desktop') == executable:
            apps[executable] = info.get_id()
    return apps


def program_name(process, name):
    """a process's name; for python3, bash… running a script, the script's; whole where the kernel cut it at 15
    characters (a script started by its #! line: "hoeen-calendar-")"""
    if name not in SCRIPT_RUNNERS and len(name) < 15:
        return name
    try:
        args = process.cmdline()
    except (psutil.Error, OSError):
        return name
    if name not in SCRIPT_RUNNERS:
        return next((base for base in map(os.path.basename, args[:2]) if base.startswith(name)), name)
    args = args[1:]
    for index, arg in enumerate(args):
        if arg == '-m' and index + 1 < len(args):
            return os.path.basename(args[index + 1])
        if arg == '-c':
            break
        if not arg.startswith('-'):
            return os.path.basename(arg) or name
    return name


def _has_icon(name):
    display = Gdk.Display.get_default()
    return display is not None and Gtk.IconTheme.get_for_display(display).has_icon(name)


def _unescape(text):
    return re.sub(r'\\x([0-9a-fA-F]{2})', lambda m: chr(int(m.group(1), 16)), text)


def unit_ids(unit):
    """the app ids a systemd unit's name may stand for, the likeliest first: GNOME and Flatpak name an app's unit
    app[-LAUNCHER]-ID[-RANDOM].scope ("-" in the id written \\x2d), an app D-Bus started is dbus-:1.2-ID@0.service,
    Chromium's apps make app-NAME-PID.scope themselves (unescaped: "code-oss")"""
    stem, dot, kind = unit.rpartition('.')
    if not dot or kind not in ('scope', 'service', 'slice'):
        return []
    started = re.match(r'dbus-:[\d.]+-(.+?)(@\d*)?$', stem)
    if started:
        return [_unescape(started.group(1))]
    if not stem.startswith('app-'):
        return []
    parts = stem[4:].split('-')
    if len(parts) > 1 and re.fullmatch(r'[0-9a-f]+', parts[-1]):
        parts = parts[:-1]
    return [_unescape('-'.join(parts[start:])) for start in range(len(parts))]


def cgroup(pid):
    """the cgroup a process is in, as its units from the top (a kernel thread's: none)"""
    try:
        with open(f'/proc/{pid}/cgroup') as lines:
            path = lines.readline().strip().split(':', 2)[-1]
    except OSError:
        return []
    return [part for part in path.split('/') if part]


class Sampler:
    """Reads the processes and totals; refresh() brings everything up to date."""
    HISTORY = 90

    def __init__(self, store):
        self.store = store                  # Gio.ListStore of Row: what the tables show at the top
        self.procs = {}                     # pid → Proc
        self.groups = {}                    # key → Group
        self.lone = {}                      # key → the one Proc of a service or so, shown without a group
        self.apps = _apps()
        self.app_infos = {}                 # app id → Gio.DesktopAppInfo or None
        self.history = {key: [] for key in ('user', 'system', 'memory', 'read', 'write', 'received', 'sent')}
        self.totals = {}
        self._last = None
        psutil.cpu_percent(percpu=False)

    def _app(self, app_id):
        """the installed app of an id (with or without .desktop), or None"""
        app_id = app_id.removesuffix('.desktop')
        if app_id not in self.app_infos:
            info = None
            for name in (app_id, app_id.lower()):
                try:
                    info = Gio.DesktopAppInfo.new(f'{name}.desktop')
                except TypeError:
                    info = None
                if info:
                    break
            self.app_infos[app_id] = info
        return self.app_infos[app_id]

    def _started_as(self, units):
        """the app id a process's unit was started as (by GNOME, Flatpak, D-Bus…), or None: an installed app's, else
        one whose id has the name as a part (app-gnome-spotify-…: com.spotify.Client), else the name itself"""
        for unit in reversed(units):
            ids = unit_ids(unit)
            if not ids:
                continue
            for app_id in ids:
                if info := self._app(app_id):
                    return info.get_id().removesuffix('.desktop')
            name = ids[-1].lower()
            if len(name) >= 4:
                part = re.compile(rf'(^|[.-]){re.escape(name)}($|[.-])')
                for found in Gio.DesktopAppInfo.search(name):
                    for desktop_id in found:
                        if part.search(desktop_id.lower().removesuffix('.desktop')) and self._app(desktop_id):
                            return desktop_id.removesuffix('.desktop')
            if unit.endswith('.scope'):
                return ids[-1]
        return None

    def _look(self, key):
        """an app group's name and icon"""
        info = self._app(key[1])
        if info:
            return info.get_display_name(), info.get_icon()
        # an app not installed as such: by its id's last part (org.chromium.Chromium: Chromium)
        name = key[1].rsplit('.', 1)[-1]
        return name[:1].upper() + name[1:], Gio.ThemedIcon.new(key[1]) if _has_icon(key[1]) else None

    def _key(self, proc):
        """what a process is grouped by: ('app', app id), ('unit', systemd unit) or ('kernel', '')"""
        if proc.key is not None:
            return proc.key
        units = cgroup(proc.pid)
        if proc.pid == 2 or proc.ppid == 2:
            proc.key = ('kernel', '')
            return proc.key
        # a program of an installed app (also started from a terminal), else the app it was started as, else what
        # its parent is
        own = None
        try:
            for name in (os.path.basename(proc.process.exe() or '').lower(), proc.name.lower()):
                if name in self.apps:
                    own = self.apps[name]
                    break
        except (psutil.Error, OSError):
            pass
        started = self._started_as(units)
        parent = self.procs.get(proc.ppid)
        if own:
            key = ('app', own.removesuffix('.desktop'))
        elif started:
            key = ('app', started)
        elif parent is not None and parent is not proc and self._key(parent)[0] == 'app':
            key = parent.key
        else:
            key = ('unit', units[-1] if units else str(proc.pid))
        proc.key = key
        return key

    def _place(self, proc, new_rows):
        """into its app's group (made with the first process), or as a row of its own until its service has two"""
        key = self._key(proc)
        group = self.groups.get(key)
        if group is None and (key[0] != 'unit' or key in self.lone):
            if key[0] == 'app':
                group = Group(key, *self._look(key))
            elif key[0] == 'kernel':
                group = Group(key, 'Kernel', None)
            else:
                group = Group(key, proc.name, None)
            self.groups[key] = group
            first = self.lone.pop(key, None)
            if first is not None:
                if first in new_rows:
                    new_rows.remove(first)
                else:
                    self._unshow(first)
                group.add(first)
            new_rows.append(group)
        if group is not None:
            group.add(proc)
        else:
            self.lone[key] = proc
            new_rows.append(proc)

    def _unplace(self, proc):
        group = self.groups.get(proc.key)
        if group is not None:
            group.remove(proc)
            if not group.count:
                del self.groups[proc.key]
                self._unshow(group)
        elif self.lone.get(proc.key) is proc:
            del self.lone[proc.key]
            self._unshow(proc)

    def _unshow(self, row):
        found, position = self.store.find(row)
        if found:
            self.store.remove(position)

    def refresh(self, with_connections=False):
        seen = set()
        added = []
        for process in psutil.process_iter():
            pid = process.pid
            seen.add(pid)
            proc = self.procs.get(pid)
            if proc is None:
                try:
                    name = program_name(process, process.name())
                except psutil.Error:
                    name = str(pid)
                proc = Proc(process, name)
                try:
                    proc.user = process.username()
                    proc.mine = process.uids().real == ME
                    process.cpu_percent(None)
                except psutil.Error:
                    pass
                self.procs[pid] = proc
                added.append(proc)
                continue
            try:
                with process.oneshot():
                    proc.cpu = process.cpu_percent(None)
                    times = process.cpu_times()
                    proc.cpu_time = times.user + times.system
                    proc.threads = process.num_threads()
                    proc.memory = process.memory_full_info().uss if proc.mine else process.memory_info().rss
                    if proc.mine:
                        io = process.io_counters()
                        proc.read, proc.written = io.read_bytes, io.write_bytes
            except (psutil.Error, OSError):
                pass
        gone = [pid for pid in self.procs if pid not in seen]
        for pid in gone:
            self._unplace(self.procs.pop(pid))
        new_rows = []
        for proc in added:
            self._place(proc, new_rows)
        if new_rows:
            self.store.splice(self.store.get_n_items(), 0, new_rows)

        if with_connections:
            counts = {}
            try:
                for connection in psutil.net_connections(kind='inet'):
                    if connection.pid:
                        counts[connection.pid] = counts.get(connection.pid, 0) + 1
            except (psutil.Error, OSError):
                pass
            for pid, proc in self.procs.items():
                proc.connections = counts.get(pid, 0)

        for group in self.groups.values():
            group.update()
        self._totals()

    def _totals(self):
        now = time.monotonic()
        cpu = psutil.cpu_times_percent(None)
        memory = psutil.virtual_memory()
        swap = psutil.swap_memory()
        disk = psutil.disk_io_counters()
        net = psutil.net_io_counters()
        last, self._last = self._last, (now, disk, net)
        rates = {'read': 0, 'write': 0, 'received': 0, 'sent': 0, 'reads': 0, 'writes': 0, 'packets_in': 0,
                 'packets_out': 0}
        if last:
            span = max(1e-3, now - last[0])
            if disk and last[1]:
                rates['read'] = (disk.read_bytes - last[1].read_bytes) / span
                rates['write'] = (disk.write_bytes - last[1].write_bytes) / span
                rates['reads'] = (disk.read_count - last[1].read_count) / span
                rates['writes'] = (disk.write_count - last[1].write_count) / span
            rates['received'] = (net.bytes_recv - last[2].bytes_recv) / span
            rates['sent'] = (net.bytes_sent - last[2].bytes_sent) / span
            rates['packets_in'] = (net.packets_recv - last[2].packets_recv) / span
            rates['packets_out'] = (net.packets_sent - last[2].packets_sent) / span
        threads = sum(proc.threads for proc in self.procs.values())
        self.totals = {
            'user': cpu.user + cpu.nice, 'system': cpu.system + cpu.irq + cpu.softirq,
            'idle': cpu.idle + cpu.iowait, 'processes': len(self.procs), 'threads': threads,
            'memory_total': memory.total, 'memory_used': memory.total - memory.available,
            'cached': memory.cached + memory.buffers, 'swap_used': swap.used, 'swap_total': swap.total,
            'memory_percent': memory.percent,
            'data_read': disk.read_bytes if disk else 0, 'data_written': disk.write_bytes if disk else 0,
            'data_received': net.bytes_recv, 'data_sent': net.bytes_sent,
            'temperature': cpu_temperature(),
            **rates,
        }
        for key, value in (('user', self.totals['user']), ('system', self.totals['system']),
                           ('memory', memory.percent), ('read', rates['read']), ('write', rates['write']),
                           ('received', rates['received']), ('sent', rates['sent'])):
            history = self.history[key]
            history.append(value)
            del history[:-self.HISTORY]


def cpu_temperature():
    """the processor's temperature in °C (Intel's package, AMD's Tctl), or None (as Vitals finds it)"""
    try:
        sensors = psutil.sensors_temperatures()
    except (AttributeError, OSError):
        return None
    for chip in ('coretemp', 'k10temp', 'zenpower', 'cpu_thermal', 'acpitz'):
        for entry in sensors.get(chip, []):
            if chip != 'coretemp' or entry.label.startswith('Package'):
                return entry.current
    return None


def stop(pids, force=False):
    """asks the processes to end (or ends them at once); an error text when one wasn't allowed"""
    denied = None
    for pid in pids:
        try:
            process = psutil.Process(pid)
            process.kill() if force else process.terminate()
        except psutil.NoSuchProcess:
            pass
        except psutil.AccessDenied:
            denied = 'denied'
    return denied


def details(pid):
    """what the info window shows of a process"""
    try:
        process = psutil.Process(pid)
        with process.oneshot():
            parent = process.parent()
            return {
                'name': process.name(),
                'pid': pid,
                'parent': f'{parent.name()} ({parent.pid})' if parent else '—',
                'user': process.username(),
                'started': GLib.DateTime.new_from_unix_local(int(process.create_time())).format('%x %X'),
                'status': process.status(),
                'command': ' '.join(process.cmdline()) or process.name(),
            }
    except psutil.Error:
        return None
