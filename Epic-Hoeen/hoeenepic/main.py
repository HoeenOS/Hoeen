"""Epic Games Hoeen: Epic's own launcher for Linux, installed and started like one of Hoeen's apps.

Epic offers its launcher for Fedora as an AppImage (launcher.epicgames.com); it updates itself, so it lives in the
user's data folder (~/.local/share/hoeen-epic), not in the system image, and Hoeen fetches it from Epic the first time
the app is opened. After that the app starts it at once (its window is the launcher's: StartupWMClass), and it takes
the launcher's links (com.epicgames.launcher://, how the sign-in in the browser comes back), which an AppImage alone
can't register: Epic's support page has users run it once with sudo for that, which on an atomic system goes nowhere.
The launcher's icon, read out of the AppImage, then stands in for Hoeen's in the user's icons.

Windows games run with Proton, which the launcher fetches itself before the first one (GE-Proton, about 500 MB, in
~/.local/share/com.epicgames.eglv2). Games with Easy Anti-Cheat (Fortnite) need more of the computer: the page
"Fortnite and Anti-Cheat" (also the app's menu entry) shows what is there and sets Epic's kernel arguments with a
button (anticheat.py)."""

import base64
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.request
from urllib.parse import urlparse

import gi

# the window drawn by GTK's cairo renderer (a few pages need no graphics card); the launcher gets the environment as
# it was
LAUNCHER_ENV = dict(os.environ)
os.environ.setdefault('GSK_RENDERER', 'cairo')

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import anticheat  # noqa: E402

APP_ID = 'io.github.rettungsreifen.EpicGames'
DOWNLOAD = ('https://launcher-public-service-prod06.ol.epicgames.com/launcher/api/installer/download/'
            'EpicGamesLauncher-x86_64.AppImage')
FOLDER = os.path.join(GLib.get_user_data_dir(), 'hoeen-epic')
APPIMAGE = os.path.join(FOLDER, 'EpicGamesLauncher-x86_64.AppImage')
USER_ICON = os.path.join(GLib.get_user_data_dir(), 'icons', 'hicolor', 'scalable', 'apps', APP_ID + '.svg')
SCHEME = 'com.epicgames.launcher'

GERMAN = {
    'Epic Games Launcher': 'Epic Games Launcher',
    'Epic\'s own launcher for Linux, from Epic. Hoeen downloads it (about 190 MB); it keeps itself up to date.':
        'Epics eigener Launcher für Linux, direkt von Epic. Hoeen lädt ihn herunter (etwa 190 MB); er hält sich '
        'selbst aktuell.',
    'Windows games run with Proton, which the launcher fetches before your first game (about 500 MB).':
        'Windows-Spiele laufen mit Proton, das der Launcher vor deinem ersten Spiel holt (etwa 500 MB).',
    'Install': 'Installieren',
    'Fortnite and Anti-Cheat': 'Fortnite und Anti-Cheat',
    'Downloading…': 'Wird geladen …',
    '{done} of {total} MB': '{done} von {total} MB',
    'Cancel': 'Abbrechen',
    'Download Failed': 'Laden fehlgeschlagen',
    'Try Again': 'Erneut versuchen',
    'This isn\'t Epic\'s launcher. Nothing was installed.':
        'Das ist nicht Epics Launcher. Es wurde nichts installiert.',
    'What Anti-Cheat Needs': 'Was Anti-Cheat braucht',
    'Fortnite and other games with Easy Anti-Cheat check the computer when they start.':
        'Fortnite und andere Spiele mit Easy Anti-Cheat prüfen den Computer, wenn sie starten.',
    'UEFI': 'UEFI',
    'The computer starts in the old BIOS mode. Anti-Cheat needs UEFI with Secure Boot.':
        'Der Computer startet im alten BIOS-Modus. Anti-Cheat braucht UEFI mit Secure Boot.',
    'Secure Boot': 'Secure Boot',
    'Switch it on in the computer\'s setup (BIOS/UEFI, often under “Boot” or “Security”), with the standard keys '
    'including Microsoft\'s for third parties. Hoeen starts as before: its kernel is signed by Fedora.':
        'Im Setup des Computers einschalten (BIOS/UEFI, oft unter „Boot“ oder „Sicherheit“), mit den '
        'Standardschlüsseln einschließlich Microsofts Schlüssel für Drittanbieter. Hoeen startet wie gewohnt: '
        'sein Kernel ist von Fedora signiert.',
    'TPM 2.0': 'TPM 2.0',
    'Switch it on in the computer\'s setup: often called “fTPM” (AMD) or “PTT” (Intel).':
        'Im Setup des Computers einschalten: heißt oft „fTPM“ (AMD) oder „PTT“ (Intel).',
    'Signed drivers': 'Signierte Treiber',
    'A driver without a signature is loaded (often NVIDIA\'s). With Secure Boot it wouldn\'t load.':
        'Ein Treiber ohne Signatur ist geladen (oft der von NVIDIA). Mit Secure Boot würde er nicht laden.',
    'IOMMU': 'IOMMU',
    'Set with the button below; it may also have to be on in the computer\'s setup (VT-d or AMD-Vi).':
        'Wird mit dem Knopf unten gesetzt; eventuell muss es auch im Setup des Computers an sein (VT-d bzw. '
        'AMD-Vi).',
    'Kernel lockdown': 'Kernel-Lockdown',
    'Set with the button below (with Secure Boot the kernel switches it on itself).':
        'Wird mit dem Knopf unten gesetzt (mit Secure Boot schaltet der Kernel ihn selbst ein).',
    'kexec off': 'kexec aus',
    'Set with the button below.': 'Wird mit dem Knopf unten gesetzt.',
    'BPF security module': 'BPF-Sicherheitsmodul',
    'Missing from the kernel\'s list of security modules.': 'Fehlt in der Liste der Sicherheitsmodule des Kernels.',
    'Ready': 'Bereit',
    'Couldn\'t be read': 'Nicht lesbar',
    'Set Up for Anti-Cheat': 'Für Anti-Cheat einrichten',
    'Undo': 'Zurücknehmen',
    'Sets Epic\'s kernel arguments for Fedora. The computer then has no hibernation, and programs that reach the '
    'hardware directly (some RGB and fan tools) may be held back. “Undo” takes them away again.':
        'Setzt Epics Kernel-Argumente für Fedora. Der Computer hat danach keinen Ruhezustand (Hibernation), und '
        'Programme, die direkt auf die Hardware zugreifen (manche RGB- und Lüfter-Werkzeuge), können eingeschränkt '
        'sein. „Zurücknehmen“ nimmt sie wieder weg.',
    'Takes effect after a restart.': 'Wirkt nach einem Neustart.',
    'The kernel argument is set: switch it on in the computer\'s setup (VT-d or AMD-Vi).':
        'Das Kernel-Argument ist gesetzt: im Setup des Computers einschalten (VT-d bzw. AMD-Vi).',
    'Restart Now': 'Jetzt neu starten',
    'Couldn\'t change the kernel arguments.': 'Die Kernel-Argumente ließen sich nicht ändern.',
    'Add these kernel arguments to your boot loader:': 'Füge diese Kernel-Argumente deinem Bootloader hinzu:',
    'When a protected game first starts, the launcher installs Epic\'s anti-cheat service and asks for your password.':
        'Beim ersten Start eines geschützten Spiels installiert der Launcher Epics Anti-Cheat-Dienst und fragt nach '
        'deinem Passwort.',
    'Remove the Epic Games Launcher?': 'Epic Games Launcher entfernen?',
    'Your games and the launcher\'s settings stay; after a new installation the launcher finds them again.':
        'Deine Spiele und die Einstellungen des Launchers bleiben; nach einer neuen Installation findet der Launcher '
        'sie wieder.',
    'Remove': 'Entfernen',
    'The Epic Games Launcher isn\'t installed.': 'Der Epic Games Launcher ist nicht installiert.',
}


def _(text):
    lang = os.environ.get('LC_ALL') or os.environ.get('LC_MESSAGES') or os.environ.get('LANG') or ''
    return GERMAN.get(text, text) if lang.startswith('de') else text


def installed():
    return os.path.isfile(APPIMAGE) and os.access(APPIMAGE, os.X_OK)


def is_appimage(path):
    """an ELF program with the AppImage type-2 mark (what Epic's download is)"""
    try:
        with open(path, 'rb') as f:
            head = f.read(11)
    except OSError:
        return False
    return head[:4] == b'\x7fELF' and head[8:11] == b'AI\x02'


def take_icon():
    """the launcher's own icon (from its AppImage) in place of Hoeen's: same name, in the user's icons, as SVG so it
    is found before the system's scalable one"""
    with tempfile.TemporaryDirectory() as tmp:
        try:
            subprocess.run([APPIMAGE, '--appimage-extract', 'epic-games-launcher.png'], cwd=tmp, timeout=60,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            with open(os.path.join(tmp, 'squashfs-root', 'epic-games-launcher.png'), 'rb') as f:
                png = f.read()
        except (OSError, subprocess.SubprocessError):
            return
    if not png.startswith(b'\x89PNG'):
        return
    os.makedirs(os.path.dirname(USER_ICON), exist_ok=True)
    with open(USER_ICON + '.new', 'w') as f:
        f.write('<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">'
                f'<image width="256" height="256" href="data:image/png;base64,{base64.b64encode(png).decode()}"/>'
                '</svg>\n')
    os.replace(USER_ICON + '.new', USER_ICON)


def start_launcher(args=()):
    os.execve(APPIMAGE, [APPIMAGE, *args], LAUNCHER_ENV)


class Window(Adw.ApplicationWindow):
    def __init__(self, app, page):
        super().__init__(application=app, title=_('Epic Games Launcher'), default_width=560, default_height=640)
        self.cancel = threading.Event()
        self.view = Adw.ToolbarView()
        self.header = Adw.HeaderBar()
        self.back = Gtk.Button(icon_name='go-previous-symbolic', visible=False)
        self.back.connect('clicked', lambda *_a: self.show_install())
        self.header.pack_start(self.back)
        self.view.add_top_bar(self.header)
        self.set_content(self.view)
        if page == 'anticheat':
            self.show_anticheat(from_install=False)
        elif page == 'remove':
            self.show_remove()
        else:
            self.show_install()

    # ---------- installing ----------

    def show_install(self):
        self.back.set_visible(False)
        page = Adw.StatusPage(icon_name=APP_ID, title=_('Epic Games Launcher'),
                              description=_('Epic\'s own launcher for Linux, from Epic. Hoeen downloads it (about '
                                            '190 MB); it keeps itself up to date.') + '\n\n' +
                              _('Windows games run with Proton, which the launcher fetches before your first game '
                                '(about 500 MB).'))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, halign=Gtk.Align.CENTER)
        install = Gtk.Button(label=_('Install'), css_classes=['suggested-action', 'pill'])
        install.connect('clicked', lambda *_a: self.download())
        box.append(install)
        more = Gtk.Button(label=_('Fortnite and Anti-Cheat'), css_classes=['flat'])
        more.connect('clicked', lambda *_a: self.show_anticheat(from_install=True))
        box.append(more)
        page.set_child(box)
        self.view.set_content(page)
        self.set_default_widget(install)

    def download(self):
        self.cancel.clear()
        page = Adw.StatusPage(icon_name=APP_ID, title=_('Downloading…'))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, halign=Gtk.Align.CENTER, width_request=320)
        self.progress = Gtk.ProgressBar(show_text=True)
        box.append(self.progress)
        cancel = Gtk.Button(label=_('Cancel'), css_classes=['pill'], halign=Gtk.Align.CENTER)
        cancel.connect('clicked', lambda *_a: self.cancel.set())
        box.append(cancel)
        page.set_child(box)
        self.view.set_content(page)
        threading.Thread(target=self._fetch, daemon=True).start()

    def _fetch(self):
        part = APPIMAGE + '.part'
        try:
            os.makedirs(FOLDER, exist_ok=True)
            request = urllib.request.Request(DOWNLOAD, headers={'User-Agent': 'Hoeen'})
            with urllib.request.urlopen(request, timeout=30) as response, open(part, 'wb') as out:
                host = urlparse(response.geturl()).hostname or ''
                if not (host == 'epicgames.com' or host.endswith('.epicgames.com')):
                    raise OSError(f'unexpected host {host}')
                total = int(response.headers.get('Content-Length') or 0)
                done = 0
                while chunk := response.read(1 << 18):
                    if self.cancel.is_set():
                        raise InterruptedError
                    out.write(chunk)
                    done += len(chunk)
                    GLib.idle_add(self._progress, done, total)
            if not is_appimage(part):
                raise ValueError(_('This isn\'t Epic\'s launcher. Nothing was installed.'))
            os.chmod(part, 0o755)
            os.replace(part, APPIMAGE)
            take_icon()
        except InterruptedError:
            self._remove(part)
            GLib.idle_add(self.show_install)
            return
        except (OSError, ValueError) as e:
            self._remove(part)
            GLib.idle_add(self.show_error, str(e))
            return
        GLib.idle_add(self._started)

    @staticmethod
    def _remove(path):
        try:
            os.remove(path)
        except OSError:
            pass

    def _progress(self, done, total):
        if total:
            self.progress.set_fraction(done / total)
            self.progress.set_text(_('{done} of {total} MB').format(done=done >> 20, total=total >> 20))
        else:
            self.progress.pulse()
        return False

    def _started(self):
        subprocess.Popen([APPIMAGE], start_new_session=True, env=LAUNCHER_ENV,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.close()
        return False

    def show_error(self, message):
        page = Adw.StatusPage(icon_name='dialog-warning-symbolic', title=_('Download Failed'), description=message)
        again = Gtk.Button(label=_('Try Again'), css_classes=['pill'], halign=Gtk.Align.CENTER)
        again.connect('clicked', lambda *_a: self.download())
        page.set_child(again)
        self.view.set_content(page)
        return False

    # ---------- Fortnite and anti-cheat ----------

    ROWS = {
        'uefi': ('UEFI', 'The computer starts in the old BIOS mode. Anti-Cheat needs UEFI with Secure Boot.'),
        'secure_boot': ('Secure Boot', 'Switch it on in the computer\'s setup (BIOS/UEFI, often under “Boot” or '
                        '“Security”), with the standard keys including Microsoft\'s for third parties. Hoeen starts '
                        'as before: its kernel is signed by Fedora.'),
        'tpm': ('TPM 2.0', 'Switch it on in the computer\'s setup: often called “fTPM” (AMD) or “PTT” (Intel).'),
        'signed': ('Signed drivers', 'A driver without a signature is loaded (often NVIDIA\'s). With Secure Boot it '
                   'wouldn\'t load.'),
        'iommu': ('IOMMU', 'Set with the button below; it may also have to be on in the computer\'s setup (VT-d or '
                  'AMD-Vi).'),
        'lockdown': ('Kernel lockdown', 'Set with the button below (with Secure Boot the kernel switches it on '
                     'itself).'),
        'kexec': ('kexec off', 'Set with the button below.'),
        'bpf': ('BPF security module', 'Missing from the kernel\'s list of security modules.'),
    }

    def show_anticheat(self, from_install):
        self.back.set_visible(from_install and not installed())
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(title=_('What Anti-Cheat Needs'),
                                     description=_('Fortnite and other games with Easy Anti-Cheat check the computer '
                                                   'when they start.'))
        for key, ok in anticheat.checks():
            if key == 'uefi' and ok:
                continue
            title, hint = self.ROWS[key]
            if key == 'iommu' and anticheat.kargs_active():
                hint = 'The kernel argument is set: switch it on in the computer\'s setup (VT-d or AMD-Vi).'
            row = Adw.ActionRow(title=_(title))
            if ok:
                row.set_subtitle(_('Ready'))
                icon = Gtk.Image(icon_name='object-select-symbolic', css_classes=['success'])
            elif ok is None:
                row.set_subtitle(_('Couldn\'t be read'))
                icon = Gtk.Image(icon_name='dialog-question-symbolic', css_classes=['dim-label'])
            else:
                row.set_subtitle(_(hint))
                row.set_subtitle_lines(0)
                icon = Gtk.Image(icon_name='dialog-warning-symbolic', css_classes=['warning'])
            row.add_suffix(icon)
            group.add(row)
        page.add(group)

        setup = Adw.PreferencesGroup()
        self.kargs_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        setup.add(self.kargs_box)
        page.add(setup)
        note = Adw.PreferencesGroup(description=_('When a protected game first starts, the launcher installs Epic\'s '
                                                  'anti-cheat service and asks for your password.'))
        page.add(note)
        self.view.set_content(page)
        self.fill_kargs()

    def fill_kargs(self, message=None, pending=None):
        box = self.kargs_box
        while child := box.get_first_child():
            box.remove(child)
        if not shutil.which('rpm-ostree'):
            box.append(Gtk.Label(label=_('Add these kernel arguments to your boot loader:'), xalign=0, wrap=True))
            box.append(Gtk.Label(label=' '.join(anticheat.KARGS), xalign=0, selectable=True, wrap=True,
                                 css_classes=['monospace']))
            return
        if pending is None:
            pending = self.next_boot_has_kargs()
        active = anticheat.kargs_active()
        label = Gtk.Label(wrap=True, xalign=0, css_classes=['dim-label'],
                          label=_('Sets Epic\'s kernel arguments for Fedora. The computer then has no hibernation, '
                                  'and programs that reach the hardware directly (some RGB and fan tools) may be '
                                  'held back. “Undo” takes them away again.'))
        box.append(label)
        buttons = Gtk.Box(spacing=12)
        if pending:
            undo = Gtk.Button(label=_('Undo'), css_classes=['pill'])
            undo.connect('clicked', lambda *_a: self.change_kargs(add=False))
            buttons.append(undo)
        else:
            set_up = Gtk.Button(label=_('Set Up for Anti-Cheat'), css_classes=['suggested-action', 'pill'])
            set_up.connect('clicked', lambda *_a: self.change_kargs(add=True))
            buttons.append(set_up)
        if pending != active:
            restart = Gtk.Button(label=_('Restart Now'), css_classes=['pill'])
            restart.connect('clicked', lambda *_a: subprocess.Popen(['gnome-session-quit', '--reboot']))
            buttons.append(restart)
            box.append(Gtk.Label(label=_('Takes effect after a restart.'), xalign=0, css_classes=['heading']))
        box.append(buttons)
        if message:
            box.append(Gtk.Label(label=message, xalign=0, wrap=True, css_classes=['error']))

    @staticmethod
    def next_boot_has_kargs():
        """whether the system started next has Epic's arguments (rpm-ostree kargs: the default deployment's)"""
        try:
            out = subprocess.run(['rpm-ostree', 'kargs'], capture_output=True, text=True, timeout=30).stdout.split()
        except (OSError, subprocess.SubprocessError):
            return anticheat.kargs_active()
        return all(arg in out for arg in anticheat.KARGS)

    def change_kargs(self, add):
        flag = '--append-if-missing=' if add else '--delete-if-present='
        command = ['rpm-ostree', 'kargs', *(flag + arg for arg in anticheat.KARGS)]
        for child in list(self._children(self.kargs_box)):
            if isinstance(child, Gtk.Box):
                for button in self._children(child):
                    button.set_sensitive(False)
        process = Gio.Subprocess.new(command, Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_PIPE)

        def done(proc, result):
            try:
                _ok, _out, err = proc.communicate_utf8_finish(result)
            except GLib.Error as e:
                err = e.message
            if proc.get_successful():
                self.fill_kargs(pending=add)
            else:
                self.fill_kargs(message=_('Couldn\'t change the kernel arguments.') +
                                (f'\n{err.strip()}' if err and err.strip() else ''))

        process.communicate_utf8_async(None, None, done)

    @staticmethod
    def _children(widget):
        child = widget.get_first_child()
        while child:
            yield child
            child = child.get_next_sibling()

    # ---------- removing ----------

    def show_remove(self):
        if not installed():
            self.view.set_content(Adw.StatusPage(icon_name=APP_ID,
                                                 title=_('The Epic Games Launcher isn\'t installed.')))
            return
        page = Adw.StatusPage(icon_name=APP_ID, title=_('Remove the Epic Games Launcher?'),
                              description=_('Your games and the launcher\'s settings stay; after a new installation '
                                            'the launcher finds them again.'))
        box = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
        cancel = Gtk.Button(label=_('Cancel'), css_classes=['pill'])
        cancel.connect('clicked', lambda *_a: self.close())
        remove = Gtk.Button(label=_('Remove'), css_classes=['destructive-action', 'pill'])
        remove.connect('clicked', lambda *_a: self.remove())
        box.append(cancel)
        box.append(remove)
        page.set_child(box)
        self.view.set_content(page)

    def remove(self):
        for path in (APPIMAGE, USER_ICON):
            self._remove(path)
        self.close()


class App(Adw.Application):
    def __init__(self, page):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.page = page

    def do_activate(self):
        # run from the checkout: its icons (the package puts them into /usr/share/icons)
        icons = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'icons')
        if os.path.isdir(icons):
            Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(icons)
        Window(self, self.page).present()


def main(argv):
    args = argv[1:]
    page = 'install'
    if '--anticheat' in args:
        page = 'anticheat'
    elif '--remove' in args:
        page = 'remove'
    elif installed():
        # the launcher itself, with what it was opened with (a com.epicgames.launcher:// link)
        start_launcher([arg for arg in args if arg.startswith(SCHEME + ':') or not arg.startswith('-')])
    elif any(arg.startswith(SCHEME + ':') for arg in args):
        return 0  # a link for a launcher that isn't there
    return App(page).run([argv[0]])
