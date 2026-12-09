"""Install Hoeen: the installer of Hoeen's live system, like macOS's, in the MacTahoe look. It asks for the language,
keyboard and time zone, the disk and the user, then runs hoeen-install (as root, through pkexec) and shows its
progress."""

import json
import os
import re
import sys

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from .i18n import _, german  # noqa: E402

APP_ID = 'io.github.rettungsreifen.Installer'
HERE = os.path.dirname(os.path.abspath(__file__))
# the packaged one (pkexec's rule names it), else the checkout's
BACKEND = '/usr/lib/hoeen-installer/hoeen-install'
if not HERE.startswith('/usr/') and os.path.exists(os.path.join(os.path.dirname(HERE), 'hoeen-install')):
    BACKEND = os.path.join(os.path.dirname(HERE), 'hoeen-install')

# language: its name, the keyboard and console keymap that usually go with it, its time zone
LANGUAGES = [
    ('de_DE.UTF-8', 'Deutsch (Deutschland)', 'de', 'de-latin1', 'Europe/Berlin'),
    ('de_AT.UTF-8', 'Deutsch (Österreich)', 'at', 'de-latin1', 'Europe/Vienna'),
    ('de_CH.UTF-8', 'Deutsch (Schweiz)', 'ch', 'de_CH-latin1', 'Europe/Zurich'),
    ('en_US.UTF-8', 'English (United States)', 'us', 'us', 'America/New_York'),
    ('en_GB.UTF-8', 'English (United Kingdom)', 'gb', 'uk', 'Europe/London'),
    ('es_ES.UTF-8', 'Español', 'es', 'es', 'Europe/Madrid'),
    ('fr_FR.UTF-8', 'Français', 'fr', 'fr-latin1', 'Europe/Paris'),
    ('it_IT.UTF-8', 'Italiano', 'it', 'it', 'Europe/Rome'),
    ('nl_NL.UTF-8', 'Nederlands', 'nl', 'nl', 'Europe/Amsterdam'),
    ('pl_PL.UTF-8', 'Polski', 'pl', 'pl2', 'Europe/Warsaw'),
    ('pt_BR.UTF-8', 'Português (Brasil)', 'br', 'br-abnt2', 'America/Sao_Paulo'),
    ('tr_TR.UTF-8', 'Türkçe', 'tr', 'trq', 'Europe/Istanbul'),
]
CONSOLE = {layout: keymap for _l, _n, layout, keymap, _t in LANGUAGES}
USER_NAME = re.compile(r'[a-z_][a-z0-9_-]{0,31}')
HOST_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]{0,62}')


def keyboard_layouts():
    """[(code, description)] from XKB's list"""
    layouts, inside = [], False
    try:
        with open('/usr/share/X11/xkb/rules/base.lst') as f:
            for line in f:
                if line.startswith('!'):
                    inside = line.strip() == '! layout'
                    continue
                if inside and line.strip():
                    code, description = line.split(None, 1)
                    layouts.append((code, description.strip()))
    except OSError:
        layouts = [('us', 'English (US)'), ('de', 'German')]
    return sorted(layouts, key=lambda layout: layout[1].lower())


def time_zones():
    zones = set()
    for name in ('/usr/share/zoneinfo/zone1970.tab', '/usr/share/zoneinfo/zone.tab'):
        try:
            with open(name) as f:
                zones |= {line.split('\t')[2].strip() for line in f if line.strip() and not line.startswith('#')}
        except OSError:
            pass
    return sorted(zones) or ['UTC']


def live_keyboard():
    """the live session's keyboard layout (GNOME's first, else the system's), or None"""
    try:
        for kind, value in Gio.Settings.new('org.gnome.desktop.input-sources').get_value('sources').unpack():
            if kind == 'xkb':
                return value.split('+')[0]
    except GLib.Error:
        pass
    try:
        with open('/etc/X11/xorg.conf.d/00-keyboard.conf') as f:
            found = re.search(r'"XkbLayout"\s+"([^",]+)', f.read())
            return found.group(1) if found else None
    except OSError:
        return None


def live_time_zone():
    """the live system's time zone, unless it is UTC (which says nothing)"""
    zone = os.path.realpath('/etc/localtime').split('/zoneinfo/')[-1]
    return None if zone in ('UTC', 'Etc/UTC', '') else zone


def disks():
    try:
        out = Gio.Subprocess.new([BACKEND, '--disks'], Gio.SubprocessFlags.STDOUT_PIPE).communicate_utf8(None, None)[1]
        return json.loads(out or '[]')
    except (GLib.Error, ValueError):
        return []


def combo(title, items, selected):
    """A searchable row of choices: items are (value, label)"""
    model = Gtk.StringList.new([label for _value, label in items])
    row = Adw.ComboRow(title=title, model=model, enable_search=len(items) > 12)
    row.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, 'string'))
    row.values = [value for value, _label in items]
    row.set_selected(row.values.index(selected) if selected in row.values else 0)
    row.value = lambda: row.values[row.get_selected()]
    return row


def select(row, value):
    """chooses a value in a combo() row (when it has it)"""
    if value in row.values:
        row.set_selected(row.values.index(value))


def page(title, child, tag):
    header = Adw.HeaderBar(show_title=False)
    view = Adw.ToolbarView()
    view.add_top_bar(header)
    view.set_content(child)
    return Adw.NavigationPage(title=title, child=view, tag=tag)


def content(title, subtitle, *widgets, button=None):
    """A page's middle: a big title, a line below it, the rows, the button at the bottom"""
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=24, margin_bottom=24,
                  margin_start=24, margin_end=24)
    heading = Gtk.Label(label=title, css_classes=['installer-title'], wrap=True, justify=Gtk.Justification.CENTER)
    box.append(heading)
    if subtitle:
        box.append(Gtk.Label(label=subtitle, css_classes=['dim-label'], wrap=True, justify=Gtk.Justification.CENTER))
    for widget in widgets:
        box.append(widget)
    clamp = Adw.Clamp(maximum_size=560, child=box, vexpand=True)
    scrolled = Gtk.ScrolledWindow(child=clamp, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
    outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    outer.append(scrolled)
    if button:
        button.set_halign(Gtk.Align.CENTER)
        button.set_margin_bottom(24)
        button.add_css_class('pill')
        outer.append(button)
    return outer


class InstallerWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=_('Install Hoeen'), default_width=760, default_height=640)
        self.set_size_request(420, 520)
        self.nav = Adw.NavigationView()
        self.set_content(self.nav)
        self.process = None
        self.log = Gtk.TextBuffer()
        self.nav.add(self._welcome())

    # ---------- pages ----------

    def _welcome(self):
        status = Adw.StatusPage(icon_name='system-software-install-symbolic', title=_('Install Hoeen'),
                                description=_('Hoeen, the desktop you are trying, goes onto this computer: Arch Linux '
                                              'with GNOME Shell in the MacTahoe look, Hoeen\'s apps and widgets.'),
                                vexpand=True)
        # the theme's colored installer icon, where it has one
        theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
        if theme.has_icon('system-software-install'):
            status.set_paintable(theme.lookup_icon('system-software-install', None, 128, self.get_scale_factor(),
                                                   Gtk.TextDirection.NONE, 0))
        button = Gtk.Button(label=_('Get Started'), css_classes=['suggested-action', 'pill'], halign=Gtk.Align.CENTER)
        button.connect('clicked', lambda *_: self.nav.push(self._region()))
        status.set_child(button)
        return page(_('Install Hoeen'), status, 'welcome')

    def _region(self):
        live = os.environ.get('LANG', 'en_US.UTF-8')
        default = next((entry for entry in LANGUAGES if entry[0] == live), LANGUAGES[0 if german() else 3])
        self.language = combo(_('Language'), [(code, name) for code, name, *_ in LANGUAGES], default[0])
        # the keyboard and time zone the live system has (chosen when it was built), else the language's
        self.keyboard = combo(_('Keyboard'), keyboard_layouts(), live_keyboard() or default[2])
        self.timezone = combo(_('Time Zone'), [(zone, zone.replace('_', ' ')) for zone in time_zones()],
                              live_time_zone() or default[4])

        # another language brings its keyboard and time zone along
        def language_changed(*_args):
            entry = next(e for e in LANGUAGES if e[0] == self.language.value())
            select(self.keyboard, entry[2])
            select(self.timezone, entry[4])
        self.language.connect('notify::selected', language_changed)

        group = Adw.PreferencesGroup()
        for row in (self.language, self.keyboard, self.timezone):
            group.add(row)
        button = Gtk.Button(label=_('Continue'), css_classes=['suggested-action'])
        button.connect('clicked', lambda *_: self.nav.push(self._disk()))
        return page(_('Language & Region'), content(
            _('Language & Region'), _('The language of the system and its apps, and how dates and numbers look.'),
            group, button=button), 'region')

    def _disk(self):
        group = Adw.PreferencesGroup(description=_('Everything on it is erased.'))
        self.disk = None
        found = disks()
        first = None
        button = Gtk.Button(label=_('Continue'), css_classes=['suggested-action'], sensitive=False)
        for disk in found:
            name = disk.get('model') or disk['name']
            size = GLib.format_size(int(disk['size']))
            check = Gtk.CheckButton(valign=Gtk.Align.CENTER)
            if first:
                check.set_group(first)
            first = first or check
            row = Adw.ActionRow(title=f'{name.strip()}', subtitle=f'{size} · {disk["path"]}', activatable_widget=check)
            row.add_prefix(Gtk.Image(icon_name='drive-harddisk-symbolic', pixel_size=32))
            row.add_suffix(check)

            def chosen(check, disk=disk):
                if check.get_active():
                    self.disk = disk
                    button.set_sensitive(True)
            check.connect('toggled', chosen)
            group.add(row)
        if not found:
            group = Adw.StatusPage(icon_name='drive-harddisk-symbolic',
                                   description=_('No disk found that Hoeen can go onto (at least 20 GB, not the stick '
                                                 'Hoeen started from).'))
        button.connect('clicked', lambda *_: self.nav.push(self._user()))
        return page(_('Disk'), content(_('Choose the disk for Hoeen'), None, group, button=button), 'disk')

    def _user(self):
        self.fullname = Adw.EntryRow(title=_('Full Name'))
        self.username = Adw.EntryRow(title=_('User Name'))
        self.password = Adw.PasswordEntryRow(title=_('Password'))
        self.password2 = Adw.PasswordEntryRow(title=_('Repeat Password'))
        self.hostname = Adw.EntryRow(title=_('Computer Name'))
        self.problem = Gtk.Label(css_classes=['error'], wrap=True, visible=False)
        group = Adw.PreferencesGroup(description=_('You are the computer\'s administrator: your password also allows '
                                                   'changes to the system.'))
        for row in (self.fullname, self.username, self.password, self.password2, self.hostname):
            group.add(row)
        button = Gtk.Button(label=_('Continue'), css_classes=['suggested-action'], sensitive=False)
        typed = {'username': False, 'hostname': False}

        def name_changed(*_args):
            # the user and computer names follow the full name until typed in themselves
            first = re.sub(r'[^a-z0-9]', '', self.fullname.get_text().split(' ')[0].lower()) if self.fullname.get_text() else ''
            if not typed['username']:
                self._set_quietly(self.username, first)
            if not typed['hostname']:
                self._set_quietly(self.hostname, f'{first}-hoeen' if first else '')
            check()

        def typed_in(row, key):
            if not getattr(row, 'quiet', False):
                typed[key] = True
            check()

        def check(*_args):
            problem = None
            if self.username.get_text() and not USER_NAME.fullmatch(self.username.get_text()):
                problem = _('Small letters, digits, - and _ only, beginning with a letter')
            elif self.password2.get_text() and self.password.get_text() != self.password2.get_text():
                problem = _('The passwords are not the same')
            elif self.hostname.get_text() and not HOST_NAME.fullmatch(self.hostname.get_text()):
                problem = _('Letters, digits and - only')
            self.problem.set_label(problem or '')
            self.problem.set_visible(bool(problem))
            complete = all(row.get_text() for row in (self.fullname, self.username, self.password, self.password2,
                                                      self.hostname))
            button.set_sensitive(complete and not problem)

        self.fullname.connect('changed', name_changed)
        self.username.connect('changed', typed_in, 'username')
        self.hostname.connect('changed', typed_in, 'hostname')
        self.password.connect('changed', check)
        self.password2.connect('changed', check)
        button.connect('clicked', lambda *_: self.nav.push(self._summary()))
        return page(_('Your Account'), content(_('Your Account'), None, group, self.problem, button=button), 'user')

    @staticmethod
    def _set_quietly(row, text):
        row.quiet = True
        row.set_text(text)
        row.quiet = False

    def _summary(self):
        disk = self.disk
        disk_name = f'{(disk.get("model") or disk["name"]).strip()} ({GLib.format_size(int(disk["size"]))})'
        group = Adw.PreferencesGroup()
        for title, value in ((_('Language'), self.language.get_selected_item().get_string()),
                             (_('Keyboard'), self.keyboard.get_selected_item().get_string()),
                             (_('Time Zone'), self.timezone.get_selected_item().get_string()),
                             (_('Disk'), f'{disk_name} · {disk["path"]}'),
                             (_('Full Name'), self.fullname.get_text()),
                             (_('User Name'), self.username.get_text()),
                             (_('Computer Name'), self.hostname.get_text())):
            row = Adw.ActionRow(title=title, subtitle=value, subtitle_selectable=True)
            row.add_css_class('property')
            group.add(row)
        button = Gtk.Button(label=_('Install'), css_classes=['destructive-action'])
        button.connect('clicked', lambda *_: self._confirm(disk_name))
        return page(_('Ready to Install'), content(_('Ready to Install'), None, group, button=button), 'summary')

    def _confirm(self, disk_name):
        dialog = Adw.AlertDialog(heading=_('Erase {disk} and install Hoeen?', disk=disk_name),
                                 body=_('Everything on the disk is lost. This cannot be undone.'))
        dialog.add_response('cancel', _('Cancel'))
        dialog.add_response('install', _('Erase and Install'))
        dialog.set_response_appearance('install', Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response('cancel')
        dialog.connect('response', lambda _d, response: response == 'install' and self._install())
        dialog.present(self)

    # ---------- installing ----------

    def _install(self):
        self.progress = Gtk.ProgressBar(show_text=False)
        self.step = Gtk.Label(wrap=True, css_classes=['dim-label'])
        self.log.set_text('')
        view = Gtk.TextView(buffer=self.log, editable=False, monospace=True, cursor_visible=False,
                            wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=8, bottom_margin=8, left_margin=8,
                            right_margin=8)
        self.log_view = view
        scrolled = Gtk.ScrolledWindow(child=view, min_content_height=220, css_classes=['card'])
        expander = Gtk.Expander(label=_('Details'), child=scrolled)
        installing = page(_('Installing Hoeen'), content(_('Installing Hoeen'), None, self.progress, self.step,
                                                         expander), None)
        installing.set_can_pop(False)
        self.nav.push(installing)

        settings = {
            'disk': self.disk['path'],
            'fullname': self.fullname.get_text().strip(),
            'username': self.username.get_text(),
            'password': self.password.get_text(),
            'hostname': self.hostname.get_text(),
            'locale': self.language.value(),
            'keyboard': self.keyboard.value(),
            'keyboard_variant': '',
            'console_keymap': CONSOLE.get(self.keyboard.value(), 'us'),
            'timezone': self.timezone.value(),
        }
        self.result = None
        flags = (Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_PIPE |
                 Gio.SubprocessFlags.STDERR_MERGE)
        command = [BACKEND, '--config', '-'] if os.geteuid() == 0 else ['pkexec', BACKEND, '--config', '-']
        try:
            self.process = Gio.Subprocess.new(command, flags)
        except GLib.Error as error:
            self._finished(error.message)
            return
        # the settings with the password through the pipe, never in a file of the user's
        stdin = self.process.get_stdin_pipe()
        stdin.write_bytes(GLib.Bytes.new(json.dumps(settings).encode()), None)
        stdin.close(None)
        self.lines = Gio.DataInputStream.new(self.process.get_stdout_pipe())
        self.lines.read_line_async(GLib.PRIORITY_DEFAULT, None, self._line)
        self.process.wait_async(None, self._exited)

    def _line(self, stream, result):
        try:
            line, _length = stream.read_line_finish_utf8(result)
        except GLib.Error:
            line = None
        if line is None:
            return
        self._handle(line)
        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, self._line)

    def _handle(self, line):
        if line.startswith('STEP '):
            _word, number, total, text = line.split(' ', 3)
            self.current = (int(number), int(total))
            self.progress.set_fraction((int(number) - 1) / int(total))
            preparing = re.fullmatch(r'Preparing (.+)', text)
            self.step.set_label(_('Preparing {disk}', disk=preparing.group(1)) if preparing else _(text))
        elif line.startswith('ERROR '):
            self.result = line[6:]
        elif line == 'DONE':
            self.result = 'done'
        else:
            # pacman's "(123/669) installing …": the long step moves along
            counted = re.search(r'\(\s*(\d+)/(\d+)\) installing', line)
            if counted and getattr(self, 'current', None):
                number, total = self.current
                part = int(counted.group(1)) / int(counted.group(2))
                self.progress.set_fraction((number - 1 + part) / total)
        end = self.log.get_end_iter()
        self.log.insert(end, line + '\n')
        self.log_view.scroll_to_mark(self.log.get_insert(), 0, False, 0, 0)

    def _exited(self, process, result):
        process.wait_finish(result)
        status = process.get_exit_status()
        if self.result == 'done' and status == 0:
            self._finished(None)
        elif status in (126, 127) and not self.result:
            self._finished(_('Not allowed to install (the administrator\'s permission was not given).'))
        else:
            self._finished(self.result or f'hoeen-install: exit status {status}')

    def _finished(self, problem):
        if problem is None:
            status = Adw.StatusPage(icon_name='emblem-ok-symbolic', title=_('Hoeen is installed'),
                                    description=_('Restart the computer and take out the stick: Hoeen starts from '
                                                  'the disk.'), vexpand=True)
            button = Gtk.Button(label=_('Restart'), css_classes=['suggested-action', 'pill'], halign=Gtk.Align.CENTER)
            button.connect('clicked', lambda *_: Gio.Subprocess.new(['systemctl', 'reboot'], Gio.SubprocessFlags.NONE))
        else:
            if 'internet' in problem:
                problem = _('Connect to the internet in the top bar first: Arch Linux\'s packages are downloaded.')
            status = Adw.StatusPage(icon_name='dialog-warning-symbolic', title=_('The installation stopped'),
                                    description=GLib.markup_escape_text(problem), vexpand=True)
            button = Gtk.Button(label=_('Try Again'), css_classes=['pill'], halign=Gtk.Align.CENTER)
            button.connect('clicked', lambda *_: self.nav.pop_to_tag('summary'))
        status.set_child(button)
        done = page(status.get_title(), status, None)
        done.set_can_pop(False)
        self.nav.push(done)


class InstallerApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, 'style.css'))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

    def do_activate(self):
        window = self.get_active_window() or InstallerWindow(self)
        window.present()


def main(argv=None):
    return InstallerApp().run(argv or sys.argv)
