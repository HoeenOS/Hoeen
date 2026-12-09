"""The Windows drive (C:) all of a user's Windows apps share, like on Windows: one Wine prefix in
~/.local/share/hoeen-windows. Wine runs there quietly (no debug output, no crash dialogs); what its menu builder
makes (launchers for the Start menu, icons, file types) goes into the drive's own folder instead of the user's
applications, and is taken over from there as plain apps (import_launchers): the programs themselves, not their
uninstallers, read-me files or web links.

Which launchers and which uninstall entries an installation brought is known by comparing before and after it; that is
what the app list (apps.json) keeps, so an app can be removed again by its own uninstaller."""

import fcntl
import glob
import hashlib
import json
import os
import re
import shutil
import time

from gi.repository import Gio, GLib

DATA = GLib.get_user_data_dir()
PREFIX = os.path.join(DATA, 'hoeen-windows')
DRIVE_C = os.path.join(PREFIX, 'drive_c')
OURS = os.path.join(PREFIX, 'hoeen')                 # Hoeen's own files beside the drive
MENUS = os.path.join(OURS, 'menus')                  # Wine's XDG_DATA_HOME: its launchers and icons land here
ICONS = os.path.join(OURS, 'icons')
APPS_FILE = os.path.join(OURS, 'apps.json')
LOG = os.path.join(OURS, 'logs', 'wine.log')       # what Wine said, the last runs
STAMP = os.path.join(OURS, 'wine-stamp')            # which Wine the drive was last brought up to
LOOK = os.path.join(OURS, 'look')                   # which look it was given last
GRAPHICS = os.path.join(OURS, 'graphics')           # which Direct3D it was given last (DXVK and VKD3D-Proton or Wine's)
WINE_INF = '/usr/share/wine/wine.inf'
# what Hoeen OS changes in Wine (../Image-Hoeen/wine: its patched DLLs, they change without Wine's version) and its
# look for Windows programs (hoeen-LIGHT-OR-DARK.msstyles and .reg)
WINE_BUILD = '/usr/share/hoeen-windows/wine-build'
THEMES = '/usr/share/hoeen-windows/themes'
# what Proton turns Direct3D into Vulkan with (the image's stage "games"): DXVK (x64/, x32/) and VKD3D-Proton (x64/,
# x86/)
DXVK = '/usr/share/hoeen-windows/dxvk'
VKD3D_PROTON = '/usr/share/hoeen-windows/vkd3d-proton'
# the apps' launchers: <name>.desktop in a folder of applications of its own, so their desktop ids are
# hoeen-windows-<name>.desktop
LAUNCHERS = os.path.join(DATA, 'applications', 'hoeen-windows')
ID_PREFIX = 'hoeen-windows-'
CATEGORY = 'X-Hoeen-Windows'

# Start menu entries that are no app of their own
NOT_AN_APP = re.compile(r'uninstal|deinstal|remove|entfern|read ?me|liesmich|help|hilfe|manual|handbuch|website|'
                        r'homepage|web site|online|license|lizenz|changelog|what.?s new|release notes', re.I)


def environment():
    """Wine's environment for the drive"""
    env = dict(os.environ)
    env.update({
        'WINEPREFIX': PREFIX,
        # Wine's errors only, into the drive's log (logs/wine.log), never on screen
        'WINEDEBUG': 'fixme-all,warn-all,err+all',
        # no "the program has a problem" debugger windows; .NET and web views come from the system's wine-mono
        # and wine-gecko, so Wine never asks to download them
        'WINEDLLOVERRIDES': 'winedbg.exe=d',
        'XDG_DATA_HOME': MENUS,
    })
    return env


def is_ready():
    return _waiting is None and not _elsewhere() and is_made()


def launcher(argv, cwd=None, headless=False, capture=False):
    """Wine started in the drive; headless: without a display (Wine shows no window then). capture: its output
    read through a pipe (Wine's console programs, uninstaller --list, write to stderr when it isn't a console: both
    are read); otherwise it goes into the drive's log, so that no program it starts (the app an installer opens at
    its end) holds a pipe of ours open"""
    if capture:
        proc_launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE)
    else:
        proc_launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.STDERR_MERGE)
        log = _open_log()
        if log is not None:
            proc_launcher.take_stdout_fd(log)
    env = environment()
    if headless:
        # no X display, and a Wayland one that isn't there: unset, Wine's Wayland driver would take the session's
        # usual one (wayland-0)
        env.pop('DISPLAY', None)
        env['WAYLAND_DISPLAY'] = 'hoeen-no-display'

    proc_launcher.set_environ([f'{k}={v}' for k, v in env.items()])
    if cwd and os.path.isdir(cwd):
        proc_launcher.set_cwd(cwd)
    return proc_launcher.spawnv(argv)


def run(argv, cwd=None, callback=None, headless=False, exited=None, wait_for_drive=True, capture=False):
    """runs a Wine command: exited(output) once it ended, callback(output) once everything in the drive ended too
    (an installer often hands over to another process and ends; or it starts the app it installed, which keeps the
    drive busy until it is closed). Without wait_for_drive, callback comes right when the command ended. The
    output is only read with capture (else it is in the log, and "")."""
    _log_line(f'==> {time.strftime("%Y-%m-%d %H:%M:%S")} {" ".join(argv)}')
    process = launcher(argv, cwd, headless, capture)

    def ended(out):
        _log_line(f'<== {" ".join(argv)} (exit {process.get_exit_status() if process.get_if_exited() else -1})'
                  + (f'\n{out}' if out else ''))
        if exited:
            exited(out)
        if not wait_for_drive:
            if callback:
                callback(out)
            return
        server = launcher(['wineserver', '--wait'])
        server.wait_async(None, lambda *_: callback and callback(out))

    if capture:
        def done(proc, result):
            try:
                _, out, _ = proc.communicate_utf8_finish(result)
            except GLib.Error:
                out = ''
            ended(out or '')
        process.communicate_utf8_async(None, None, done)
    else:
        process.wait_async(None, lambda *_: ended(''))
    return process


def _open_log():
    """the drive's log to append to (a file descriptor), started anew once it passes a megabyte"""
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        if os.path.exists(LOG) and os.path.getsize(LOG) > 1024 * 1024:
            os.replace(LOG, LOG + '.old')
        return os.open(LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    except OSError:
        return None


def _log_line(text):
    fd = _open_log()
    if fd is not None:
        with os.fdopen(fd, 'a') as f:
            f.write(text + '\n')


# who waits for the drive while wineboot makes or updates it (None: it doesn't run); one at a time: the drive is
# made ahead while the first start's setup goes on (hoeen-windows-prepare@.service) or at the first login
# (hoeen-windows-prepare.service), and an installer opened meanwhile waits for it. Between processes: the drive's lock,
# held while wineboot runs
_waiting = None
LOCK = os.path.join(OURS, 'drive.lock')


def _elsewhere():
    """whether another process makes or updates the drive"""
    try:
        with open(LOCK, 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        pass
    return False


def _bring_up(argv, callback):
    global _waiting
    if _waiting is not None:
        _waiting.append(callback)
        return
    os.makedirs(OURS, exist_ok=True)
    lock = open(LOCK, 'a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        when_ready(callback)
        return
    _waiting = [callback]

    def done(_out):
        global _waiting
        _after_prepare()
        lock.close()
        callbacks, _waiting = _waiting, None
        for waiting in callbacks:
            waiting()
    # without a display, so Wine shows no "updating the configuration" window; waited for until the drive is quiet:
    # Wine's desktop process, started without a display, would leave the programs started after it without one
    run(argv, callback=done, headless=True)


def prepare(callback):
    """the drive made the first time (a minute or so), quietly"""
    _bring_up(['wineboot', '--init'], callback)


def _after_prepare():
    # only C: stays: Windows apps reach the user's Documents, Downloads, Desktop, Pictures, Music and Videos through
    # it (Wine links them into C:\users), not the whole file system (Z:) nor the rest of the home folder
    z = os.path.join(PREFIX, 'dosdevices', 'z:')
    if os.path.islink(z):
        os.unlink(z)
    _save_stamp()


# The drive runs the copies of Wine's DLLs it got when it was made (C:\windows\system32), and its registrations of
# Windows' classes come from them. Wine brings a drive up to a new version itself when its wine.inf has another date;
# on an atomic system all of /usr has the same date, and the DLLs Hoeen patches change without a new version. So the
# drive keeps what Wine it was brought up to (wine.inf and Hoeen's Wine build, as a digest), and is updated when that
# changed (wineboot --update), while no Windows program runs: they use those files.

def _digest(paths):
    digest = hashlib.sha256()
    for path in paths:
        try:
            with open(path, 'rb') as f:
                digest.update(f.read())
        except OSError:
            pass
    return digest.hexdigest()


def _wine_stamp():
    return _digest([WINE_INF, WINE_BUILD])


def _save_stamp():
    try:
        with open(STAMP, 'w') as f:
            f.write(_wine_stamp() + '\n')
    except OSError:
        pass


def _busy():
    """whether a Windows program runs in the drive (its Wine server's socket is there)"""
    try:
        st = os.stat(PREFIX)
    except OSError:
        return False
    return os.path.exists(f'/tmp/.wine-{os.getuid()}/server-{st.st_dev:x}-{st.st_ino:x}/socket')


def needs_update():
    """whether the drive lags behind this Wine and can be brought up to it now"""
    if not is_ready():
        return False
    try:
        with open(STAMP) as f:
            if f.read().strip() == _wine_stamp():
                return False
    except OSError:
        pass
    return not _busy()


def update(callback):
    """the drive brought up to this Wine, quietly"""
    _bring_up(['wineboot', '--update'], callback)


def is_made():
    return os.path.exists(os.path.join(PREFIX, 'system.reg'))


def when_ready(callback):
    """callback once the drive is there, up to this Wine and in the desktop's look: made, updated or given its look
    first when needed"""
    def then():
        apply_look(lambda: apply_graphics(callback))
    if _waiting is not None:
        _waiting.append(then)
    elif _elsewhere():
        # looked at again once the other process is done
        GLib.timeout_add_seconds(1, lambda: _elsewhere() or (when_ready(callback), False)[1])
    elif not is_made():
        prepare(then)
    elif needs_update():
        update(then)
    else:
        then()


# ---------- the look ----------

def _look():
    """(light or dark, Windows' DPI) as the desktop has them"""
    variant, scale = 'light', 1.0
    schema = Gio.SettingsSchemaSource.get_default().lookup('org.gnome.desktop.interface', True)
    if schema:
        settings = Gio.Settings.new_full(schema, None, None)
        variant = 'dark' if settings.get_string('color-scheme') == 'prefer-dark' else 'light'
        scale = settings.get_double('text-scaling-factor')
    # Windows' text has 8 or 9 points, the desktop's 11: at 125 % (Windows' own setting on many computers) it matches
    return variant, round(120 * scale)


def apply_look(callback):
    """Hoeen's look for the drive's programs (../Image-Hoeen/wine/hoeen-theme.py), light or dark like the desktop:
    its theme in the drive, its colours, fonts and the text size imported; when it changed, for the programs started
    after"""
    variant, dpi = _look()
    theme, settings = (os.path.join(THEMES, f'hoeen-{variant}.{kind}') for kind in ('msstyles', 'reg'))
    key = f'{variant} {dpi} {_digest([theme, settings])}'
    try:
        with open(LOOK) as f:
            current = f.read().strip() == key
    except OSError:
        current = False
    if current or not (os.path.exists(theme) and os.path.exists(settings)):
        callback()
        return
    folder = os.path.join(DRIVE_C, 'windows', 'resources', 'themes', 'hoeen')
    os.makedirs(folder, exist_ok=True)
    # beside it first: a program running keeps the one it has open
    target = os.path.join(folder, os.path.basename(theme))
    shutil.copyfile(theme, target + '.new')
    os.replace(target + '.new', target)
    with open(settings, newline='') as f:
        text = f.read()
    text += f'\r\n[HKEY_CURRENT_USER\\Control Panel\\Desktop]\r\n"LogPixels"=dword:{dpi:08x}\r\n'
    imported = os.path.join(DRIVE_C, 'windows', 'temp', 'hoeen-look.reg')
    os.makedirs(os.path.dirname(imported), exist_ok=True)
    with open(imported, 'w', newline='') as f:
        f.write(text)

    def done(_out):
        try:
            os.unlink(imported)
            with open(LOOK, 'w') as f:
                f.write(key + '\n')
        except OSError:
            pass
        callback()
    # with the display (only wineboot runs without, see _bring_up): Wine's desktop process, started with it, outlives
    # it a moment, and a program started then would have no display
    run(['wine', 'reg', 'import', 'C:\\windows\\temp\\hoeen-look.reg'], callback=done, wait_for_drive=False)


# ---------- games: Direct3D through Vulkan, as Proton runs them ----------
#
# Proton makes Windows games fast with DXVK (Direct3D 8 to 11) and VKD3D-Proton (Direct3D 12), which turn Direct3D
# into Vulkan instead of Wine's own OpenGL-based Direct3D. The drive gets them when the computer has a graphics card
# with Vulkan (AMD, Intel, NVIDIA; not a virtual machine's): their DLLs in C:\windows\system32 (64-bit) and
# syswow64 (32-bit), preferred to Wine's. Without such a card, or when it is gone, Wine's own again. Done again after
# Wine brought the drive up to a new version (that puts its own DLLs back).

GPU_VENDORS = {'0x1002', '0x8086', '0x10de'}   # AMD, Intel, NVIDIA


def vulkan_card():
    """whether a graphics card of a maker with Vulkan drivers is there"""
    for path in glob.glob('/sys/class/drm/renderD*/device/vendor'):
        try:
            with open(path) as f:
                if f.read().strip() in GPU_VENDORS:
                    return True
        except OSError:
            continue
    return False


def _graphics_dlls():
    """[(the DLL, the drive's folder for it)]: 64-bit into system32, 32-bit into syswow64"""
    found = []
    for folder, kinds in ((DXVK, (('x64', 'system32'), ('x32', 'syswow64'))),
                          (VKD3D_PROTON, (('x64', 'system32'), ('x86', 'syswow64')))):
        for kind, target in kinds:
            for path in sorted(glob.glob(os.path.join(folder, kind, '*.dll'))):
                found.append((path, target))
    return found


def apply_graphics(callback):
    """DXVK and VKD3D-Proton in the drive, or Wine's own Direct3D, as the computer's graphics card allows"""
    dlls = _graphics_dlls() if vulkan_card() else []
    names = sorted({os.path.splitext(os.path.basename(path))[0] for path, _target in dlls})
    key = f'{_wine_stamp()} ' + (f'vulkan {_digest([path for path, _t in dlls])}' if dlls else 'wine')
    try:
        with open(GRAPHICS) as f:
            stored = json.load(f)
    except (OSError, ValueError):
        stored = {}
    if stored.get('key') == key or (not dlls and not stored):
        callback()
        return
    for path, target in dlls:
        folder = os.path.join(DRIVE_C, 'windows', target)
        if not os.path.isdir(folder):
            continue
        destination = os.path.join(folder, os.path.basename(path))
        try:
            shutil.copyfile(path, destination + '.new')
            os.replace(destination + '.new', destination)
        except OSError:
            pass
    # the DLLs named before (they may have been more), back to Wine's when there are none now
    overrides = {name: 'native,builtin' for name in names}
    for name in stored.get('names', []):
        overrides.setdefault(name, 'builtin')
    if not overrides:
        overrides = {name: 'builtin' for name in ('d3d8', 'd3d9', 'd3d10core', 'd3d11', 'dxgi', 'd3d12',
                                                    'd3d12core')}
    text = 'Windows Registry Editor Version 5.00\r\n\r\n[HKEY_CURRENT_USER\\Software\\Wine\\DllOverrides]\r\n'
    text += ''.join(f'"{name}"="{order}"\r\n' for name, order in sorted(overrides.items()))
    imported = os.path.join(DRIVE_C, 'windows', 'temp', 'hoeen-graphics.reg')
    os.makedirs(os.path.dirname(imported), exist_ok=True)
    with open(imported, 'w', newline='') as f:
        f.write(text)

    def done(_out):
        try:
            os.unlink(imported)
            with open(GRAPHICS, 'w') as f:
                json.dump({'key': key, 'names': names}, f)
        except OSError:
            pass
        callback()
    run(['wine', 'reg', 'import', 'C:\\windows\\temp\\hoeen-graphics.reg'], callback=done, wait_for_drive=False)


def map_folder(folder):
    """a folder as a drive of its own while a program from it runs (an installer with its files beside it, a
    portable app): the drive's letter"""
    devices = os.path.join(PREFIX, 'dosdevices')
    for letter in 'ijklmnopqrstuvwxy':
        device = os.path.join(devices, letter + ':')
        if not os.path.lexists(device):
            os.symlink(folder, device)
            return letter.upper()
    raise OSError('no free drive letter')


def unmap_folder(letter):
    device = os.path.join(PREFIX, 'dosdevices', letter.lower() + ':')
    if os.path.islink(device):
        os.unlink(device)


def windows_to_unix(path):
    """C:\\Program Files\\App\\app.exe -> the file in the drive"""
    path = path.strip().strip('"')
    if re.match(r'^[A-Za-z]:\\', path):
        drive, rest = path[0].lower(), path[3:]
        root = DRIVE_C if drive == 'c' else os.path.join(PREFIX, 'dosdevices', f'{drive}:')
        return os.path.join(root, *rest.split('\\'))
    return path


# ---------- uninstall entries ----------

def uninstall_entries(callback):
    """callback({key: name}) of what Windows' "Apps & Features" would list (the key: a GUID or a name like
    "7-Zip")"""
    def parse(out):
        entries = {}
        for line in out.splitlines():
            key, found, name = line.partition('|||')
            if found and key.strip() and name.strip():
                entries[key.strip()] = name.strip()
        callback(entries)
    # not waiting for the drive: an app the user runs keeps it busy
    run(['wine', 'uninstaller', '--list'], callback=parse, wait_for_drive=False, capture=True)


# ---------- the apps ----------

def load_apps():
    try:
        with open(APPS_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def save_apps(apps):
    os.makedirs(OURS, exist_ok=True)
    tmp = APPS_FILE + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(apps, f, indent=1, ensure_ascii=False)
    os.replace(tmp, APPS_FILE)


def _slug(name):
    slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')
    return slug or 'app'


def _best_icon(name):
    """the largest PNG Wine's menu builder made of an icon, copied out of its folder"""
    best = None
    hicolor = os.path.join(MENUS, 'icons', 'hicolor')
    for size in os.listdir(hicolor) if os.path.isdir(hicolor) else []:
        candidate = os.path.join(hicolor, size, 'apps', name + '.png')
        width = int(size.split('x')[0]) if size.split('x')[0].isdigit() else 0
        if os.path.exists(candidate) and (best is None or width > best[0]):
            best = (width, candidate)
    if best is None:
        return None
    os.makedirs(ICONS, exist_ok=True)
    target = os.path.join(ICONS, name + '.png')
    shutil.copyfile(best[1], target)
    return target


def _target_of(link):
    """what a Start menu .lnk points to, as far as its text shows it (the .exe's path)"""
    try:
        with open(link, 'rb') as f:
            data = f.read()
    except OSError:
        return ''
    found = re.findall(rb'[A-Za-z]:\\[^\x00]{3,}?\.exe', data)
    if found:
        return found[0].decode('latin-1')
    found = re.findall(r'[A-Za-z]:\\[^\x00]{3,}?\.exe', data.decode('utf-16-le', 'ignore'))
    return found[0] if found else ''


def _app_folder(exe):
    """the folder an app was installed to, from one of its programs (Program Files/App/bin/app.exe: …/App)"""
    parts = os.path.relpath(exe, DRIVE_C).split(os.sep)
    if len(parts) > 2 and parts[0] in ('Program Files', 'Program Files (x86)'):
        return os.path.join(DRIVE_C, parts[0], parts[1])
    if len(parts) > 5 and parts[0] == 'users' and parts[2] == 'AppData':
        return os.path.join(DRIVE_C, *parts[:5])
    return os.path.dirname(exe)


def _wine_entry(path):
    """(the entry, its name, the .lnk or .exe it runs) of a launcher Wine's menu builder made, or None. Its Exec is
    env "WINEPREFIX=…" wine "<the .lnk, or for the user's own desktop the shortcut's program>" ["<its arguments>"]"""
    entry = GLib.KeyFile()
    try:
        entry.load_from_file(path, GLib.KeyFileFlags.NONE)
        name = entry.get_string('Desktop Entry', 'Name')
        argv = GLib.shell_parse_argv(entry.get_string('Desktop Entry', 'Exec'))[1]
    except GLib.Error:
        return None
    wine = next((i for i, arg in enumerate(argv[:-1]) if os.path.basename(arg) in ('wine', 'wine64')), None)
    runs = argv[wine + 1] if wine is not None else argv[-1] if argv else ''
    return entry, name, windows_to_unix(runs)


def _our_entry(entry, name, link, wm_class=None, hidden=False):
    """a launcher of ours for what a Wine launcher runs: started through hoeen-windows-apps --run, its icon out of
    Wine's folder"""
    group = 'Desktop Entry'
    out = GLib.KeyFile()
    out.set_string(group, 'Type', 'Application')
    out.set_string(group, 'Name', name)
    out.set_string(group, 'Exec', 'hoeen-windows-apps --run %k')
    try:
        icon = entry.get_string(group, 'Icon')
        # Wine's icon name, or already ours (a file)
        icon = icon if os.path.isabs(icon) and os.path.exists(icon) else _best_icon(icon)
    except GLib.Error:
        icon = None
    out.set_string(group, 'Icon', icon or 'application-x-ms-dos-executable')
    try:
        wm_class = wm_class or entry.get_string(group, 'StartupWMClass')
    except GLib.Error:
        pass
    if wm_class:
        out.set_string(group, 'StartupWMClass', wm_class)
    try:
        out.set_string(group, 'Path', entry.get_string(group, 'Path'))
    except GLib.Error:
        pass
    out.set_string(group, 'Categories', CATEGORY + ';')
    out.set_boolean(group, 'StartupNotify', True)
    if hidden:
        out.set_boolean(group, 'NoDisplay', True)
    out.set_string(group, 'X-Hoeen-Windows-Link', link)
    return out


def is_alias(desktop_id):
    """a hidden launcher that only gives an app's other programs its name and icon (their windows in the dock)"""
    return '--' in desktop_id


def _aliases(name, entry, link, target, main_class, only_new=None):
    """hidden launchers for the other programs in the app's folder: Wine names a window after its program
    (steamwebhelper.exe), and the dock finds the app by that name, so each gets the app's name and icon"""
    if not target:
        return []
    made = []
    found = 0
    for folder, _, files in os.walk(_app_folder(windows_to_unix(target))):
        for file in files:
            if not file.lower().endswith('.exe') or re.search(r'unins|deinst', file, re.I):
                continue
            wm_class = file.lower()
            if wm_class == (main_class or '').lower():
                continue
            found += 1
            if found > 80:
                return made
            desktop_id = f'{ID_PREFIX}{_slug(name)}--{_slug(file[:-4])}.desktop'
            if only_new is not None and desktop_id in only_new:
                continue
            _our_entry(entry, name, link, wm_class=wm_class, hidden=True).save_to_file(launcher_file(desktop_id))
            made.append(desktop_id)
    return made


def import_launchers():
    """Wine's new Start menu launchers taken over as apps: the desktop ids made (each app first, then its hidden
    aliases)"""
    made = []
    programs = os.path.join(MENUS, 'applications', 'wine', 'Programs')
    os.makedirs(LAUNCHERS, exist_ok=True)
    for folder, _, files in os.walk(programs):
        for file in files:
            if not file.endswith('.desktop'):
                continue
            source = os.path.join(folder, file)
            found = _wine_entry(source)
            if not found:
                continue
            entry, name, link = found
            target = _target_of(link) if link.lower().endswith('.lnk') else ''
            if not (NOT_AN_APP.search(name) or NOT_AN_APP.search(os.path.basename(target))):
                desktop_id = f'{ID_PREFIX}{_slug(name)}.desktop'
                ours = _our_entry(entry, name, link)
                ours.save_to_file(launcher_file(desktop_id))
                made.append(desktop_id)
                try:
                    main_class = ours.get_string('Desktop Entry', 'StartupWMClass')
                except GLib.Error:
                    main_class = None
                made += _aliases(name, entry, link, target, main_class)
            # taken over (or left out): the drive's own copy goes, so the next import sees only what is new
            os.unlink(source)
    return made


def refresh_aliases():
    """aliases for programs that came into an app's folder after its installation (Steam fetches the program its
    windows belong to, steamwebhelper.exe, when it first starts)"""
    apps = load_apps()
    changed = False
    for app in apps:
        for desktop_id in [d for d in app.get('launchers', []) if not is_alias(d)]:
            path = launcher_file(desktop_id)
            entry = GLib.KeyFile()
            try:
                entry.load_from_file(path, GLib.KeyFileFlags.NONE)
                name = entry.get_string('Desktop Entry', 'Name')
                link = entry.get_string('Desktop Entry', 'X-Hoeen-Windows-Link')
            except GLib.Error:
                continue
            try:
                main_class = entry.get_string('Desktop Entry', 'StartupWMClass')
            except GLib.Error:
                main_class = None
            target = _target_of(link) if link.lower().endswith('.lnk') else ''
            known = set(app['launchers'])
            for alias in _aliases(name, entry, link, target, main_class, only_new=known):
                app['launchers'].append(alias)
                changed = True
    if changed:
        save_apps(apps)


def _desktop_folder():
    desktop = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP)
    return desktop if desktop and os.path.isdir(desktop) else None


def _desktop_shortcut(path):
    """the Windows shortcut (.lnk) beside a launcher Wine put on the user's desktop, '' if there is none. For that
    desktop (C:\\users\\<name>\\Desktop is the desktop folder) Wine's launcher runs the shortcut's program itself, with
    its arguments as a word of their own: the shortcut runs it as on Windows, with its arguments and working folder.
    As a file in the drive, so that Wine knows it as C:\\…: outside of C: (without Z:) it has no Windows name.
    (For the desktop of all users, C:\\users\\Public\\Desktop, Wine's launcher runs the shortcut itself.)"""
    folder, file = os.path.split(path)
    shortcut = os.path.splitext(file)[0] + '.lnk'
    users = os.path.join(DRIVE_C, 'users')
    if not os.path.exists(os.path.join(folder, shortcut)) or not os.path.isdir(users):
        return ''
    for user in os.listdir(users):
        desktop = os.path.join(users, user, 'Desktop')
        try:
            if os.path.samefile(desktop, folder):
                return os.path.join(desktop, shortcut)
        except OSError:
            continue
    return ''


def _hidden(folder):
    """what a folder's .hidden leaves out of Files' and the desktop's view"""
    try:
        with open(os.path.join(folder, '.hidden')) as f:
            return f.read().splitlines()
    except OSError:
        return []


def _hide(folder, name, hidden=True):
    names = _hidden(folder)
    if (name in names) == hidden:
        return
    names = names + [name] if hidden else [other for other in names if other != name]
    try:
        with open(os.path.join(folder, '.hidden'), 'w') as f:
            f.write(''.join(other + '\n' for other in names))
    except OSError:
        pass


def _put_on_desktop(path, launcher):
    """a launcher of ours on the desktop, trusted (no "do you trust it" on the first double-click: the user chose
    to install the app)"""
    launcher.save_to_file(path)
    os.chmod(path, 0o755)
    try:
        Gio.File.new_for_path(path).set_attribute_string('metadata::trusted', 'true',
                                                         Gio.FileQueryInfoFlags.NONE, None)
    except GLib.Error:
        pass


def import_desktop():
    """the launchers an installer put on the desktop (Wine writes them there itself) in our form, trusted, the
    Windows shortcut beside one hidden (the app is shown once): their files"""
    desktop = _desktop_folder()
    made = []
    if not desktop:
        return made
    for file in os.listdir(desktop):
        path = os.path.join(desktop, file)
        if not file.endswith('.desktop') or not os.path.isfile(path):
            continue
        try:
            with open(path) as f:
                text = f.read()
        except OSError:
            continue
        # Wine's, for this drive (ours run through hoeen-windows-apps)
        if PREFIX not in text or 'hoeen-windows-apps' in text:
            continue
        found = _wine_entry(path)
        if not found:
            continue
        entry, name, link = found
        shortcut = _desktop_shortcut(path)
        if shortcut:
            _hide(desktop, os.path.basename(shortcut))
        _put_on_desktop(path, _our_entry(entry, name, shortcut or link))
        made.append(path)
    return made


def launcher_file(desktop_id):
    return os.path.join(LAUNCHERS, desktop_id.removeprefix(ID_PREFIX))


def launcher_entry(desktop_file):
    """(the .lnk or .exe a launcher runs, its working folder)"""
    entry = GLib.KeyFile()
    entry.load_from_file(desktop_file, GLib.KeyFileFlags.NONE)
    link = entry.get_string('Desktop Entry', 'X-Hoeen-Windows-Link')
    shortcut = _desktop_shortcut(desktop_file) if not link else ''
    if shortcut:
        # one on the desktop made before Wine's launchers there were read right (it ran nothing): repaired
        link = shortcut
        entry.set_string('Desktop Entry', 'X-Hoeen-Windows-Link', link)
        _hide(os.path.dirname(desktop_file), os.path.basename(shortcut))
        _put_on_desktop(desktop_file, entry)
    try:
        cwd = entry.get_string('Desktop Entry', 'Path')
    except GLib.Error:
        cwd = None
    return link, cwd


def remove_launchers(desktop_ids):
    for desktop_id in desktop_ids:
        try:
            os.unlink(launcher_file(desktop_id))
        except FileNotFoundError:
            pass


def remove_desktop(paths):
    """an app's launchers on the desktop gone, with the Windows shortcuts hidden behind them (its uninstaller may
    have left them)"""
    for path in paths:
        folder, file = os.path.split(path)
        shortcut = os.path.splitext(file)[0] + '.lnk'
        hidden = shortcut in _hidden(folder)
        for gone in (path, os.path.join(folder, shortcut)) if hidden else (path,):
            try:
                os.unlink(gone)
            except FileNotFoundError:
                pass
        if hidden:
            _hide(folder, shortcut, False)


def record_install(program, guids, launchers, icon_png, desktop=()):
    """an installation in the app list"""
    apps = load_apps()
    app_id = _slug(program.name) + '-' + str(int(time.time()))
    icon = None
    if icon_png:
        os.makedirs(ICONS, exist_ok=True)
        icon = os.path.join(ICONS, app_id + '.png')
        with open(icon, 'wb') as f:
            f.write(icon_png)
    apps.append({
        'id': app_id,
        'name': program.name,
        'publisher': program.publisher,
        'version': program.version,
        'icon': icon,
        'uninstall': sorted(guids),
        'launchers': launchers,
        'desktop': list(desktop),
        'installed': int(time.time()),
    })
    save_apps(apps)
    return apps[-1]


def forget(app_id):
    apps = [app for app in load_apps() if app['id'] != app_id]
    save_apps(apps)
