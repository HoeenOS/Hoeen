"""Windows Apps Hoeen: Windows programs on Hoeen as on Windows. A double-click on an .exe or .msi asks to install it
(its name, maker and icon from the file); its installer runs on Hoeen's Windows drive, and what it puts in the Start
menu becomes apps among the others. Without a file: the Windows apps installed, to open or uninstall (by their own
uninstallers). Launchers run their program through "hoeen-windows-apps --run <launcher>"."""

import os
import re
import subprocess
import sys

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

try:
    gi.require_version('GioUnix', '2.0')
    from gi.repository import GioUnix  # noqa: E402
    DesktopAppInfo = GioUnix.DesktopAppInfo
except (ImportError, ValueError):  # GLib before 2.86
    DesktopAppInfo = Gio.DesktopAppInfo

from . import compat, drive  # noqa: E402
from .exe import Program  # noqa: E402
from .i18n import _  # noqa: E402

APP_ID = 'io.github.rettungsreifen.WindowsApps'
FALLBACK_ICON = 'application-x-ms-dos-executable'


def picture(png=None, path=None, size=96):
    """an icon from PNG bytes or a file, or the generic one"""
    texture = None
    try:
        if png:
            texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(png))
        elif path and os.path.exists(path):
            texture = Gdk.Texture.new_from_filename(path)
    except GLib.Error:
        texture = None
    image = Gtk.Image(pixel_size=size)
    if texture:
        image.set_from_paintable(texture)
    else:
        image.set_from_icon_name(FALLBACK_ICON)
    return image


def launcher_info(desktop_id):
    """a launcher's app info, or None (GIO refuses one whose program it can't find)"""
    try:
        return DesktopAppInfo.new_from_filename(drive.launcher_file(desktop_id))
    except TypeError:
        return None


def open_launcher(desktop_id):
    info = launcher_info(desktop_id)
    if info:
        info.launch([], Gdk.Display.get_default().get_app_launch_context())


def verdict_texts(verdict):
    """(heading, text) of what compat.check found"""
    name = verdict.name
    if verdict.kind == compat.KERNEL:
        return (_('This Program Needs Windows Itself'),
                _('It brings a driver for the heart of Windows, which no app on Hoeen can use. It won\'t work here.'))
    if verdict.kind == compat.ANTICHEAT:
        return (_('{name} Won\'t Run on Hoeen').format(name=name) if name else _('This Game Won\'t Run on Hoeen'),
                _('Its anti-cheat system only lets Windows in: even Steam\'s Proton is shut out.'))
    if verdict.kind == compat.HARDWARE:
        return (_('Hoeen Looks After Your Hardware Itself'),
                _('Drivers and control centers for Windows don\'t work here: Hoeen brings the drivers, and the '
                  'lighting of keyboards and mice is in Settings → RGB Lighting.'))
    if verdict.kind == compat.SYSTEM:
        return (_('Not Needed on Hoeen'),
                _('Virus scanners, cleaners, virtual machines and tools for Windows itself only work on Windows. '
                  'Hoeen keeps itself safe and up to date.'))
    if verdict.kind == compat.PLATFORM and name == 'ARM':
        return (_('Made for Another Kind of Computer'),
                _('This program is for Windows on ARM computers, not for this one.'))
    if verdict.kind == compat.PLATFORM:
        return (_('A Very Old Program'), _('Programs from the time of Windows 3.1 don\'t run on Hoeen.'))
    if verdict.kind == compat.STEAM:
        return (_('Steam for Hoeen Plays Windows Games'),
                _('Steam for Linux runs your Windows games with Proton, Valve\'s Windows support for games: better '
                  'than Steam for Windows here. Software has it.'))
    return (_('{name} Is There for Hoeen').format(name=name),
            _('The version for Hoeen runs better than the one for Windows. Software has it.'))


def open_software(verdict):
    """GNOME Software at the version for Hoeen (Steam: Flathub's)"""
    argv = ['gnome-software', '--details=com.valvesoftware.Steam'] if verdict.kind == compat.STEAM else \
        ['gnome-software', f'--search={verdict.name}']
    try:
        Gio.Subprocess.new(argv, Gio.SubprocessFlags.NONE)
    except GLib.Error:
        pass


def status(title, description, icon=None, spinner=False):
    page = Adw.StatusPage(title=title, description=description)
    if spinner:
        page.set_paintable(Adw.SpinnerPaintable(widget=page))
    elif icon:
        page.set_icon_name(icon)
    return page


# ---------- installing ----------

class InstallWindow(Adw.ApplicationWindow):
    """asks, then runs the installer and shows what came of it"""

    def __init__(self, app, path):
        super().__init__(application=app, title=_('Install a Windows App'), default_width=560, default_height=520)
        self.app = app
        self.path = path
        self.program = Program(path)
        self.before = {}
        self.letter = None

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(self._ask(), 'ask')
        header = Adw.HeaderBar(show_title=False)
        view = Adw.ToolbarView(content=self.stack)
        view.add_top_bar(header)
        self.set_content(view)
        self.set_focus(self.install_button)

    def _ask(self):
        p = self.program
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_start=36, margin_end=36,
                      margin_bottom=24, valign=Gtk.Align.CENTER, vexpand=True)
        box.append(picture(png=p.icon_png, size=96))
        box.append(Gtk.Label(label=p.name, css_classes=['title-1'], wrap=True, justify=Gtk.Justification.CENTER))
        details = ' · '.join(x for x in (p.publisher, p.version) if x)
        if details:
            box.append(Gtk.Label(label=details, css_classes=['dim-label'], wrap=True))
        verdict = compat.check(p)
        if verdict is None:
            box.append(Gtk.Label(label=_('This app is made for Windows. Hoeen installs it on its Windows drive and '
                                         'starts it like any other app.'),
                                 wrap=True, justify=Gtk.Justification.CENTER, margin_top=12))
            box.append(Gtk.Label(label=_('Only install apps from makers you trust: like on Windows, a Windows app '
                                         'can read and change your documents.'),
                                 wrap=True, justify=Gtk.Justification.CENTER, css_classes=['caption', 'dim-label']))
        else:
            # it won't work, or there is something better: said first, installing stays possible
            heading, text = verdict_texts(verdict)
            note = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=12,
                           css_classes=['card', 'windows-verdict'])
            title = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER, margin_top=12, margin_start=12, margin_end=12)
            title.append(Gtk.Image(icon_name='dialog-warning-symbolic' if verdict.blocks
                                   else 'software-update-available-symbolic',
                                   css_classes=['warning'] if verdict.blocks else ['accent']))
            title.append(Gtk.Label(label=heading, css_classes=['heading'], wrap=True))
            note.append(title)
            note.append(Gtk.Label(label=text, wrap=True, justify=Gtk.Justification.CENTER, margin_bottom=12,
                                  margin_start=12, margin_end=12))
            box.append(note)

        buttons = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER, margin_top=18)
        cancel = Gtk.Button(label=_('Cancel'), css_classes=['pill'])
        cancel.connect('clicked', lambda *_: self.close())
        buttons.append(cancel)
        if not p.is_msi and verdict is None:
            run = Gtk.Button(label=_('Open Without Installing'), css_classes=['pill'])
            run.connect('clicked', lambda *_: self._run_portable())
            buttons.append(run)
        install = Gtk.Button(label=_('Install') if verdict is None else
                             _('Install Anyway') if verdict.blocks else _('Install Windows Version'),
                             css_classes=['pill'] + (['suggested-action'] if verdict is None else []))
        install.connect('clicked', lambda *_: self._install())
        buttons.append(install)
        if verdict is not None and not verdict.blocks:
            better = Gtk.Button(label=_('Install Steam') if verdict.kind == compat.STEAM else _('Open Software'),
                                css_classes=['pill', 'suggested-action'])
            better.connect('clicked', lambda *_: (open_software(verdict), self.close()))
            buttons.append(better)
        box.append(buttons)
        # Enter does what is advised (the first button would otherwise have the focus)
        default = install if verdict is None else better if not verdict.blocks else cancel
        self.set_default_widget(default)
        self.install_button = default
        return box

    def _show(self, name, page):
        old = self.stack.get_child_by_name(name)
        if old:
            self.stack.remove(old)
        self.stack.add_named(page, name)
        self.stack.set_visible_child_name(name)

    def _command(self):
        self.letter = drive.map_folder(os.path.dirname(os.path.abspath(self.path)))
        windows_path = f'{self.letter}:\\{os.path.basename(self.path)}'
        if self.program.is_msi:
            return ['wine', 'msiexec', '/i', windows_path]
        return ['wine', windows_path]

    def _prepared(self, then):
        if drive.is_ready() and drive.needs_update():
            # Wine changed since the drive was made (an update of the system)
            self._show('preparing', status(_('Updating Windows Support'), _('This takes a moment.'), spinner=True))
        elif not drive.is_ready():
            # the first time, or being made ahead since the first login (hoeen-windows-prepare.service)
            self._show('preparing', status(_('Setting Up Windows Support'), _('The first time takes about a minute.'),
                                           spinner=True))
        # (and the drive in the desktop's look: quick)
        self.app.hold()
        drive.when_ready(lambda: (self.app.release(), then()))

    # ---------- install ----------

    def _install(self):
        self._prepared(self._start_install)

    def _start_install(self):
        self._show('installing', status(_('Installing “{name}”').format(name=self.program.name),
                                        _('Follow the steps of its installer.'), spinner=True))
        self.app.hold()
        drive.uninstall_entries(self._before_known)

    def _before_known(self, entries):
        self.before = entries
        self.launchers, self.desktop = [], []
        self.finished = False
        self.last_count = -1
        drive.run(self._command(), cwd=os.path.dirname(os.path.abspath(self.path)), exited=self._installer_exited,
                  callback=self._drive_quiet)

    # The installation is over when the installer ended and what it made stays the same for a look more: it may
    # have handed over to another process, or started the app it installed (which keeps Wine busy until the user
    # closes it, so waiting for Wine to be quiet would keep the app without its launchers, its icon in the dock).

    def _installer_exited(self, _out):
        GLib.timeout_add_seconds(2, self._look)

    def _collect(self):
        self.launchers += drive.import_launchers()
        self.desktop += drive.import_desktop()

    def _look(self):
        if not self.finished:
            self._collect()
            drive.uninstall_entries(self._looked)
        return GLib.SOURCE_REMOVE

    def _looked(self, entries):
        if self.finished:
            return
        count = len(set(entries) - set(self.before)) + len(self.launchers) + len(self.desktop)
        if count and count == self.last_count:
            self._after_known(entries)
            return
        self.last_count = count
        GLib.timeout_add_seconds(2, self._look)

    def _drive_quiet(self, _out):
        # the app keeps running (its aliases looked for) until Wine is quiet: the installer may have started the app
        if self.finished:
            self.app.release()
            return
        self._collect()
        drive.uninstall_entries(lambda entries: (self._after_known(entries), self.app.release()))

    def _after_known(self, entries):
        if self.finished:
            return
        self.finished = True
        drive.unmap_folder(self.letter)
        new = set(entries) - set(self.before)
        if not new and not self.launchers:
            self._show('nothing', status(_('Nothing Was Installed'),
                                         _('The installer ended without installing anything.'), icon=FALLBACK_ICON))
            return
        name = self.program.name
        # an installer that calls itself "Setup": the name it gave the app in "Apps & Features" (otherwise the
        # product's name, without the version and architecture that list adds, "7-Zip 26.04 (x64)")
        stem = os.path.splitext(os.path.basename(self.path))[0]
        if len(new) == 1 and (re.search(r'setup|install', name, re.I) or name == stem):
            self.program.name = name = entries[next(iter(new))]
        drive.record_install(self.program, new, self.launchers, self.program.icon_png, self.desktop)
        self._show('done', self._done(name))

    def _done(self, name):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_start=36, margin_end=36,
                      margin_bottom=24, valign=Gtk.Align.CENTER, vexpand=True)
        box.append(picture(png=self.program.icon_png, size=96))
        box.append(Gtk.Label(label=_('“{name}” Is Installed').format(name=name), css_classes=['title-1'], wrap=True,
                             justify=Gtk.Justification.CENTER))
        if self.launchers:
            box.append(Gtk.Label(label=_('You find it among your apps.'), css_classes=['dim-label']))
            group = Adw.PreferencesGroup(margin_top=12)
            for desktop_id in [d for d in self.launchers if not drive.is_alias(d)]:
                info = launcher_info(desktop_id)
                if not info:
                    continue
                row = Adw.ActionRow(title=info.get_name())
                icon = info.get_icon()
                row.add_prefix(Gtk.Image(gicon=icon, pixel_size=32) if icon else Gtk.Image(icon_name=FALLBACK_ICON))
                button = Gtk.Button(label=_('Open'), valign=Gtk.Align.CENTER, css_classes=['pill'])
                button.connect('clicked', lambda _b, d=desktop_id: (open_launcher(d), self.close()))
                row.add_suffix(button)
                group.add(row)
            box.append(group)
        else:
            box.append(Gtk.Label(label=_('Its installer made no app to start. It is on the Windows drive.'),
                                 wrap=True, justify=Gtk.Justification.CENTER, css_classes=['dim-label']))
        done = Gtk.Button(label=_('Done'), css_classes=['pill', 'suggested-action'], halign=Gtk.Align.CENTER,
                          margin_top=12)
        done.connect('clicked', lambda *_: self.close())
        box.append(done)
        return box

    # ---------- a program without installing ----------

    def _run_portable(self):
        self._prepared(self._start_portable)

    def _start_portable(self):
        app = self.app
        command = self._command()
        letter = self.letter

        def ended(_out):
            drive.unmap_folder(letter)
            drive.import_launchers()
            drive.import_desktop()
            app.release()

        app.hold()
        drive.run(command, cwd=os.path.dirname(os.path.abspath(self.path)), callback=ended)
        self.close()


# ---------- the installed apps ----------

class AppsWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=_('Windows Apps'), default_width=640, default_height=600)
        self.app = app
        header = Adw.HeaderBar()
        add = Gtk.Button(icon_name='list-add-symbolic', tooltip_text=_('Choose Installer…'))
        add.connect('clicked', lambda *_: self._choose())
        header.pack_start(add)
        self.view = Adw.ToolbarView()
        self.view.add_top_bar(header)
        self.set_content(self.view)
        self.refresh()

    def refresh(self):
        apps = drive.load_apps()
        if not apps:
            page = Adw.StatusPage(icon_name=FALLBACK_ICON, title=_('No Windows Apps Yet'),
                                  description=_('Double-click a Windows installer (.exe or .msi) to install it, or '
                                                'choose one here.'))
            button = Gtk.Button(label=_('Choose Installer…'), css_classes=['pill', 'suggested-action'],
                                halign=Gtk.Align.CENTER)
            button.connect('clicked', lambda *_: self._choose())
            page.set_child(button)
            self.view.set_content(page)
            return

        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(title=_('Installed'))
        for app in sorted(apps, key=lambda a: a['name'].lower()):
            row = Adw.ActionRow(title=GLib.markup_escape_text(app['name']),
                                subtitle=GLib.markup_escape_text(' · '.join(
                                    x for x in (app.get('publisher'), app.get('version')) if x)))
            row.add_prefix(picture(path=app.get('icon'), size=32))
            launchers = [d for d in app.get('launchers', [])
                         if not drive.is_alias(d) and os.path.exists(drive.launcher_file(d))]
            if launchers:
                open_button = Gtk.Button(label=_('Open'), valign=Gtk.Align.CENTER, css_classes=['pill'])
                open_button.connect('clicked', lambda _b, d=launchers[0]: open_launcher(d))
                row.add_suffix(open_button)
            remove = Gtk.Button(icon_name='user-trash-symbolic', valign=Gtk.Align.CENTER, tooltip_text=_('Uninstall'),
                                css_classes=['flat'])
            remove.connect('clicked', lambda _b, a=app: self._uninstall(a))
            row.add_suffix(remove)
            group.add(row)
        page.add(group)

        drive_group = Adw.PreferencesGroup()
        drive_row = Adw.ActionRow(title=_('Windows Drive (C:)'), subtitle=_('The files of your Windows apps'),
                                  activatable=True)
        drive_row.add_prefix(Gtk.Image(icon_name='drive-harddisk-symbolic'))
        drive_row.add_suffix(Gtk.Image(icon_name='go-next-symbolic'))
        drive_row.connect('activated', lambda *_: Gio.AppInfo.launch_default_for_uri(
            GLib.filename_to_uri(drive.DRIVE_C), None))
        drive_group.add(drive_row)
        page.add(drive_group)
        self.view.set_content(page)

    def _choose(self):
        installers = Gtk.FileFilter(name=_('Installers'))
        for pattern in ('*.exe', '*.EXE', '*.msi', '*.MSI'):
            installers.add_pattern(pattern)
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(installers)
        dialog = Gtk.FileDialog(title=_('Choose Installer…'), filters=filters,
                                initial_folder=Gio.File.new_for_path(
                                    GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
                                    or GLib.get_home_dir()))

        def chosen(dialog, result):
            try:
                file = dialog.open_finish(result)
            except GLib.Error:
                return
            window = InstallWindow(self.app, file.get_path())
            window.connect('close-request', lambda *_: self.refresh() or False)
            window.present()

        dialog.open(self, None, chosen)

    def _uninstall(self, app):
        guids = list(app.get('uninstall', []))
        body = _('Its own uninstaller removes it from the Windows drive.') if guids else \
            _('Its apps are removed. It had no uninstaller: its files stay on the Windows drive.')
        dialog = Adw.AlertDialog(heading=_('Uninstall “{name}”?').format(name=app['name']), body=body)
        dialog.add_response('cancel', _('Cancel'))
        dialog.add_response('uninstall', _('Uninstall'))
        dialog.set_response_appearance('uninstall', Adw.ResponseAppearance.DESTRUCTIVE)

        def answered(dialog, response):
            if response != 'uninstall':
                return
            if not guids:
                self._forget(app)
                return
            self.app.hold()
            self._next_uninstaller(app, guids)

        dialog.connect('response', answered)
        dialog.present(self)

    def _next_uninstaller(self, app, guids):
        if guids:
            state = {'done': False}

            def next_one(*_):
                if not state['done']:
                    state['done'] = True
                    self._next_uninstaller(app, guids[1:])

            # an uninstaller often copies itself away and runs from there: done when its entry is gone (or Wine
            # is quiet), not when the first process ended; another app may keep Wine busy meanwhile
            def look():
                if not state['done']:
                    drive.uninstall_entries(lambda entries: next_one() if guids[0] not in entries
                                            else GLib.timeout_add_seconds(2, look))
                return GLib.SOURCE_REMOVE

            drive.run(['wine', 'uninstaller', '--remove', guids[0]], exited=lambda _out: look(), callback=next_one)
            return
        drive.uninstall_entries(lambda entries: self._uninstalled(app, entries))

    def _uninstalled(self, app, entries):
        self.app.release()
        if any(guid in entries for guid in app.get('uninstall', [])):
            toast = Adw.AlertDialog(heading=_('“{name}” Was Not Removed').format(name=app['name']),
                                    body=_('Its uninstaller ended before removing it.'))
            toast.add_response('ok', _('Done'))
            toast.present(self)
            return
        self._forget(app)

    def _forget(self, app):
        drive.remove_launchers(app.get('launchers', []))
        drive.remove_desktop(app.get('desktop', []))
        drive.forget(app['id'])
        self.refresh()


# ---------- the application ----------

class WindowsApps(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.HANDLES_OPEN | Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.add_main_option('run', 0, GLib.OptionFlags.NONE, GLib.OptionArg.STRING,
                             'Run the program of a Windows app launcher', 'LAUNCHER')
        self.add_main_option('prepare', 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             'Make the Windows drive ahead, or bring it up to this Wine, without a window', None)
        self.add_main_option('uninstall', 0, GLib.OptionFlags.NONE, GLib.OptionArg.STRING,
                             'Uninstall the Windows app of a launcher (the app grid\'s menu asks so)', 'DESKTOP-ID')

    def do_command_line(self, command_line):
        options = command_line.get_options_dict().end().unpack()
        args = command_line.get_arguments()[1:]
        if 'run' in options:
            self._run_launcher(options['run'])
            return 0
        if options.get('prepare'):
            self.hold()
            drive.when_ready(self.release)
            return 0
        if 'uninstall' in options:
            self.uninstall(options['uninstall'])
            return 0
        files = [command_line.create_file_for_arg(arg) for arg in args if not arg.startswith('-')]
        if files:
            self.open(files, '')
        else:
            self.activate()
        return 0

    def do_startup(self):
        Adw.Application.do_startup(self)
        # while this runs (a window open, or a Windows app it started), programs that came into the apps' folders
        # since get their aliases: their windows show the app's icon in the dock
        GLib.timeout_add_seconds(15, lambda: (drive.is_ready() and drive.refresh_aliases(), GLib.SOURCE_CONTINUE)[1])

    def do_activate(self):
        self._apps_window()

    def _apps_window(self):
        for window in self.get_windows():
            if isinstance(window, AppsWindow):
                window.refresh()
                window.present()
                return window
        window = AppsWindow(self)
        window.present()
        return window

    def uninstall(self, desktop_id):
        """"Uninstall" in the app grid's (and the dock's) menu of a Windows app: the app it belongs to, asked as in
        the list of apps"""
        window = self._apps_window()
        app = next((a for a in drive.load_apps() if desktop_id in a.get('launchers', [])), None)
        if app is not None:
            window._uninstall(app)

    def do_open(self, files, n_files, hint):
        for file in files:
            path = file.get_path()
            if path:
                InstallWindow(self, path).present()

    def _run_launcher(self, desktop_file):
        """a Windows app's launcher: its program runs; afterwards what it added to the Start menu is taken over"""
        try:
            link, cwd = drive.launcher_entry(desktop_file)
        except GLib.Error:
            return
        self.hold()
        drive.refresh_aliases()

        # what the program added meanwhile (a game's launcher a store app installed) is taken over when it ends
        def ended(_out):
            drive.import_launchers()
            drive.import_desktop()
            self.release()

        # when Wine changed since the drive was made (an update of the system), the drive first, quietly
        drive.when_ready(lambda: drive.run(['wine', 'start', '/wait', '/unix', link], cwd=cwd, callback=ended))


def _language():
    """the user's language: their account's (the first start's setup sets it), else the system's"""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        path = bus.call_sync('org.freedesktop.Accounts', '/org/freedesktop/Accounts', 'org.freedesktop.Accounts',
                             'FindUserById', GLib.Variant('(x)', (os.getuid(),)), GLib.VariantType('(o)'),
                             Gio.DBusCallFlags.NONE, 5000, None).unpack()[0]
        language = bus.call_sync('org.freedesktop.Accounts', path, 'org.freedesktop.DBus.Properties', 'Get',
                                 GLib.Variant('(ss)', ('org.freedesktop.Accounts.User', 'Language')),
                                 GLib.VariantType('(v)'), Gio.DBusCallFlags.NONE, 5000, None).unpack()[0]
        if language:
            return language
    except GLib.Error:
        pass
    try:
        with open('/etc/locale.conf') as f:
            return next((line.split('=', 1)[1].strip().strip('"') for line in f if line.startswith('LANG=')), None)
    except OSError:
        return None


def prepare_outside_session():
    """the drive made ahead outside a session (hoeen-windows-prepare@.service, while the first start's setup goes
    on): in the user's language, after their folders (Documents, Desktop, …: the drive links them), without a
    window"""
    language = _language()
    if language:
        os.environ['LANG'] = language
    try:
        subprocess.run(['xdg-user-dirs-update'], check=False)
    except OSError:
        pass
    loop = GLib.MainLoop()
    drive.when_ready(loop.quit)
    loop.run()
    return 0


def main(argv):
    if '--prepare' in argv[1:] and not (os.environ.get('WAYLAND_DISPLAY') or os.environ.get('DISPLAY')):
        return prepare_outside_session()
    GLib.set_application_name(_('Windows Apps'))
    return WindowsApps().run(argv)


if __name__ == '__main__':
    sys.exit(main(sys.argv))
