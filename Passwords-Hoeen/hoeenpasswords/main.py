"""Passwords Hoeen: passwords like macOS's Passwords app, in the MacTahoe look, kept in vaults: each a KeePass file
(vault.py) with its own password, which KeePassXC and the KeePass apps on phones open too.

The first start makes a new vault (in Documents/.passwords: hidden, kept from going by mistake in Files) or adds one
there is (it can be moved there); more can be added, the sidebar switches between
them. The app starts locked, asking for the shown vault's password. Unlocked: the categories (all passwords, one-time codes, the security check, recently deleted) and
the folders, the entries of the chosen one, the chosen entry (copy its user name, password or code; open its website;
edit it, with a generated password; move it into another vault). It locks all vaults after five minutes without use
and when the screen locks; what it copies leaves the clipboard after 30 seconds.

A vault can need a key file and/or a YubiKey besides its password, as in KeePassXC (remembered for each vault, as
KeePassXC remembers them). The browser fills in from the unlocked vaults through KeePassXC-Browser (browser.py); what
it asks the user (letting a browser in, a passkey) comes as a notification with buttons, or in the window when that is
in front. Started with --background (by the browser's proxy) it serves the browser without a window."""

import errno
import json
import math
import os
import shutil
import sys
import threading
import time

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: E402

from . import browser, vault, yubikey  # noqa: E402
from .i18n import _  # noqa: E402

APP_ID = 'io.github.rettungsreifen.Passwords'
HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(GLib.get_user_config_dir(), 'hoeen-passwords', 'settings.json')
LOCK_AFTER = 5 * 60        # seconds without use
CLEAR_AFTER = 30           # seconds a copied secret stays in the clipboard
HIDDEN = '•' * 12
VAULT_FOLDER = '.passwords'
BOTH_WAYS = GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE


def load_settings():
    try:
        with open(SETTINGS) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_settings(settings):
    os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
    with open(SETTINGS + '.new', 'w') as f:
        json.dump(settings, f, indent=1)
    os.replace(SETTINGS + '.new', SETTINGS)


def vault_folder():
    """where new vaults go: .passwords in Documents (hidden, as an app's data; Files keeps it from going by mistake)"""
    documents = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOCUMENTS) or GLib.get_home_dir()
    return os.path.join(documents, VAULT_FOLDER)


def vault_folder_name():
    """the folder as the user sees it: Documents/.passwords (Dokumente/.passwords in German)"""
    folder = vault_folder()
    return os.path.join(os.path.basename(os.path.dirname(folder)), VAULT_FOLDER)


def default_path():
    return os.path.join(vault_folder(), _('Passwords') + '.kdbx')


def pill(label, suggested=False, callback=None):
    button = Gtk.Button(label=label, halign=Gtk.Align.CENTER,
                        css_classes=['pill'] + (['suggested-action'] if suggested else []))
    if callback:
        button.connect('clicked', lambda *_: callback())
    return button


def icon_button(icon, tooltip, callback, css=('flat',)):
    button = Gtk.Button(icon_name=icon, tooltip_text=tooltip, valign=Gtk.Align.CENTER, css_classes=list(css))
    button.connect('clicked', lambda *_: callback())
    return button


def spaced(code):
    return f'{code[:3]} {code[3:]}' if len(code) == 6 else code


def quality_text(bits):
    name = (_('Poor'), _('Weak'), _('Good'), _('Excellent'))[vault.quality(bits)]
    return _('{quality} · Entropy: {bits} bits').format(quality=name, bits=round(bits))


class QualityBar(Gtk.LevelBar):
    """a password's quality as KeePassXC shows it: a bar, full from 100 bits on, in the quality's colour"""

    QUALITIES = ('poor', 'weak', 'good', 'excellent')

    def __init__(self, **kwargs):
        super().__init__(min_value=0, max_value=100, valign=Gtk.Align.CENTER, **kwargs)
        for offset in ('low', 'high', 'full'):
            self.remove_offset_value(offset)
        self.add_css_class('passwords-quality')

    def set_bits(self, bits):
        self.set_value(min(bits, 100))
        for level, name in enumerate(self.QUALITIES):
            if level == vault.quality(bits):
                self.add_css_class(name)
            else:
                self.remove_css_class(name)


def quality_row(password=''):
    """a row with a password's quality and entropy, and the bar; hidden while there is no password"""
    row = Adw.ActionRow(title=_('Password Quality'), css_classes=['property'])
    bar = QualityBar(width_request=120)
    row.add_suffix(bar)

    def show(password):
        bits = vault.entropy(password)
        row.set_subtitle(quality_text(bits))
        bar.set_bits(bits)
        row.set_visible(bool(password))
    row.show_password = show
    show(password)
    return row


class Countdown(Gtk.DrawingArea):
    """the time a code has left, as a ring that empties (like the Mac's), in the accent colour"""

    def __init__(self):
        super().__init__(content_width=16, content_height=16, valign=Gtk.Align.CENTER, css_classes=['accent'])
        self.fraction = 1.0
        self.set_draw_func(self._draw)

    def set_fraction(self, fraction):
        self.fraction = fraction
        self.queue_draw()

    def _draw(self, _area, cr, width, height):
        colour = self.get_color()
        radius = min(width, height) / 2 - 1.5
        cr.set_line_width(2)
        cr.set_source_rgba(colour.red, colour.green, colour.blue, 0.25)
        cr.arc(width / 2, height / 2, radius, 0, 2 * math.pi)
        cr.stroke()
        cr.set_source_rgba(colour.red, colour.green, colour.blue, colour.alpha)
        cr.arc(width / 2, height / 2, radius, -math.pi / 2, -math.pi / 2 + 2 * math.pi * self.fraction)
        cr.stroke()


class KeyChoice:
    """a vault's keys besides its password, as KeePassXC has them: a key file and a YubiKey's slot; rows for a
    preferences group. new: a new key file can be made here"""

    def __init__(self, window, new=False):
        self.window = window
        self.keyfile = None
        self.keys = []                     # [(serial, slot, label)] in the combo row after "None"
        self.keyfile_row = Adw.ActionRow(title=_('Key File'), subtitle_lines=2)
        if new:
            self.keyfile_row.add_suffix(icon_button('document-new-symbolic', _('New Key File…'), self._new))
        self.keyfile_row.add_suffix(icon_button('document-open-symbolic', _('Choose a Key File…'), self._choose))
        self.clear = icon_button('edit-clear-symbolic', _('No Key File'), lambda: self.set_keyfile(None))
        self.keyfile_row.add_suffix(self.clear)
        self.yubikey_row = Adw.ComboRow(title=_('YubiKey'))
        self.yubikey_row.add_suffix(icon_button('view-refresh-symbolic', _('Look for YubiKeys'), self.refresh))
        self.yubikey_row.set_visible(yubikey.available())
        # the keys plugged in are looked for when the row shows (yubikit takes a moment)
        self.yubikey_row.connect('map', lambda *_: self.refresh())
        self.set_keyfile(None)
        self.refresh(scan=False)

    @property
    def rows(self):
        return [self.keyfile_row, self.yubikey_row]

    @property
    def used(self):
        return bool(self.keyfile or self.yubikey)

    def set_keyfile(self, path):
        self.keyfile = path or None
        self.keyfile_row.set_subtitle(GLib.filename_display_name(path) if path else _('None'))
        self.clear.set_visible(bool(path))

    def refresh(self, wanted=None, scan=True):
        """the YubiKeys plugged in (and the one wanted, also when it isn't)"""
        wanted = wanted if wanted is not None else self.yubikey
        found = []
        for key in yubikey.keys() if scan else []:
            for slot in key['slots'] or (1, 2):
                found.append((key['serial'], slot, yubikey.label(key['serial'], slot, key['name'])))
        if wanted and not any((serial, slot) == tuple(wanted) for serial, slot, _l in found):
            found.append((wanted[0], wanted[1], yubikey.label(wanted[0], wanted[1]) + ' ' + _('(not plugged in)')))
        self.keys = found
        self.yubikey_row.set_model(Gtk.StringList.new([_('None')] + [label for _s, _n, label in found]))
        index = next((i + 1 for i, (serial, slot, _l) in enumerate(found)
                      if wanted and (serial, slot) == tuple(wanted)), 0)
        self.yubikey_row.set_selected(index)

    @property
    def yubikey(self):
        index = self.yubikey_row.get_selected()
        if index in (0, Gtk.INVALID_LIST_POSITION) or index > len(self.keys):
            return None
        serial, slot, _label = self.keys[index - 1]
        return [serial, slot]

    def set(self, keyfile=None, wanted=None):
        self.set_keyfile(keyfile)
        self.refresh(wanted or [], scan=self.yubikey_row.get_mapped())

    def challenger(self, on_touch):
        chosen = self.yubikey
        return yubikey.challenger(chosen[0], chosen[1], on_touch) if chosen else None

    def _filters(self):
        keys = Gtk.FileFilter(name=_('Key Files'))
        for pattern in ('*.keyx', '*.key'):
            keys.add_pattern(pattern)
        every = Gtk.FileFilter(name=_('All Files'))
        every.add_pattern('*')
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(keys)
        filters.append(every)
        return filters

    def _choose(self):
        dialog = Gtk.FileDialog(title=_('Choose a Key File'), filters=self._filters())

        def done(dialog, result):
            try:
                self.set_keyfile(dialog.open_finish(result).get_path())
            except GLib.Error:
                pass
        dialog.open(self.window, None, done)

    def _new(self):
        """a new key file, as KeePassXC makes them: to be kept apart from the vault (a USB stick)"""
        dialog = Gtk.FileDialog(title=_('Save the New Key File'), initial_name=_('Passwords') + '.keyx')

        def done(dialog, result):
            try:
                path = dialog.save_finish(result).get_path()
            except GLib.Error:
                return
            try:
                if os.path.exists(path):
                    os.unlink(path)
                vault.make_keyfile(path)
            except OSError as error:
                self.window.toast(_('The key file couldn\'t be made: {error}').format(error=error.strerror))
                return
            self.set_keyfile(path)
            self.window.toast(_('Keep the key file safe and apart from the vault: without it the vault doesn\'t open'))
        dialog.save(self.window, None, done)


class PasswordsWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=_('Passwords'), default_width=1120, default_height=720)
        self.set_size_request(380, 460)
        self.settings = load_settings()
        self.vaults = {}            # the unlocked vaults by their file
        self.current = None         # the shown vault's file
        self.vault_labels = []      # the vault switchers' names
        self.category = 'all'       # all, codes, security, trash, folder
        self.folder = None
        self.entry = None
        self.editing = False
        self.revealed = False
        self.code_labels = []       # (label, ring, entry, in the detail): refreshed every second
        self._filling = False
        self._busy = False          # unlocking or making a vault (the key derivation, a YubiKey's touch)
        self._last_use = time.monotonic()
        self._copied = None

        self.toasts = Adw.ToastOverlay()
        self.pages = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.toasts.set_child(self.pages)
        self.set_content(self.toasts)
        self.pages.add_named(self._welcome_page(), 'welcome')
        self.pages.add_named(self._create_page(), 'create')
        self.pages.add_named(self._locked_page(), 'locked')
        self.pages.add_named(self._main_page(), 'main')
        self.pages.add_named(self._security_page(), 'security')

        # use: what keeps it unlocked
        for controller, signal in ((Gtk.EventControllerKey(), 'key-pressed'),
                                   (Gtk.EventControllerMotion(), 'motion'), (Gtk.GestureClick(), 'pressed')):
            controller.connect(signal, self._used)
            controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            self.add_controller(controller)
        GLib.timeout_add_seconds(1, self._tick)
        self._watch_screen_lock()
        self.connect('close-request', self._closing)

        paths = self._paths()
        shown = self.settings.get('database')
        if shown not in paths or not os.path.exists(shown):
            shown = next((path for path in paths if os.path.exists(path)), paths[0] if paths else None)
        if shown:
            self.show_locked(shown)
        else:
            self.pages.set_visible_child_name('welcome')

    def _closing(self, _window):
        """while a browser uses it the window only hides (its unlocked vaults stay, locking as always)"""
        self._clear_clipboard()
        if self.get_application().connected():
            self.set_visible(False)
            return True
        return False

    @property
    def vault(self):
        """the shown vault when it is unlocked"""
        return self.vaults.get(self.current)

    # ---------- first start: a new vault, or one there is ----------

    def _welcome_page(self):
        page = Adw.StatusPage(icon_name='dialog-password', title=_('Passwords'),
                              description=_('Your passwords in one safe place: a KeePass file, which KeePassXC and '
                                            'the KeePass apps on your phone open too.'))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, halign=Gtk.Align.CENTER)
        box.append(pill(_('New Vault'), True, self._new_vault))
        box.append(pill(_('Add a Vault…'), callback=self._add_vault))
        page.set_child(box)
        return self._bare(page)

    def _bare(self, child):
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar(show_title=False))
        view.set_content(child)
        return view

    def _create_page(self):
        self.new_folder = os.path.dirname(default_path())
        page = Adw.StatusPage(icon_name='dialog-password', title=_('New Vault'),
                              description=_('Choose its password: it opens the passwords in it. It can\'t be '
                                            'recovered if forgotten.'))
        group = Adw.PreferencesGroup()
        self.new_name = Adw.EntryRow(title=_('Name'))
        self.new_name.connect('changed', lambda *_: self._new_changed())
        group.add(self.new_name)
        self.new_password = Adw.PasswordEntryRow(title=_('Password'))
        self.new_repeat = Adw.PasswordEntryRow(title=_('Repeat Password'))
        self.new_strength = QualityBar(margin_top=8, margin_start=4, margin_end=4)
        self.new_hint = Gtk.Label(xalign=0, css_classes=['dim-label', 'caption'], margin_start=4)
        for row in (self.new_password, self.new_repeat):
            row.connect('changed', lambda *_: self._new_changed())
            group.add(row)
        self.new_repeat.connect('entry-activated', lambda *_: self._create())
        self.new_place = Adw.ActionRow(title=_('Saved as'), subtitle_lines=2)
        change = Gtk.Button(label=_('Change…'), valign=Gtk.Align.CENTER, css_classes=['flat'])
        change.connect('clicked', lambda *_: self._choose_new_path())
        self.new_place.add_suffix(change)
        place_group = Adw.PreferencesGroup(margin_top=12)
        place_group.add(self.new_place)
        # KeePassXC's further keys, for those who want them
        self.new_keys = KeyChoice(self, new=True)
        keys_group = Adw.PreferencesGroup(margin_top=12, title=_('More Keys'),
                                          description=_('Optional: the vault then opens only with these too.'))
        for row in self.new_keys.rows:
            keys_group.add(row)
        self.create_button = pill(_('Create'), True, self._create)
        self.create_button.set_sensitive(False)
        self.create_button.set_margin_top(18)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for widget in (group, self.new_strength, self.new_hint, place_group, keys_group, self.create_button):
            box.append(widget)
        page.set_child(Adw.Clamp(child=box, maximum_size=420))
        view = Adw.ToolbarView()
        header = Adw.HeaderBar(show_title=False)
        back = icon_button('go-previous-symbolic', _('Back'), self._back_from_create)
        header.pack_start(back)
        view.add_top_bar(header)
        view.set_content(Gtk.ScrolledWindow(child=page, vexpand=True))
        return view

    def _new_vault(self):
        """the page that makes a new vault: named "Passwords" when it is the first"""
        self.new_name.set_text('' if self._paths() else _('Passwords'))
        self.new_password.set_text('')
        self.new_repeat.set_text('')
        self.new_keys.set()
        self.pages.set_visible_child_name('create')
        (self.new_name if self._paths() else self.new_password).grab_focus()

    def _back_from_create(self):
        if self.current:
            self.show_vault(self.current)
        else:
            self.pages.set_visible_child_name('welcome')

    def _new_path(self):
        name = self.new_name.get_text().strip().replace('/', '-')
        return os.path.join(self.new_folder, name + '.kdbx') if name else ''

    def _new_changed(self):
        self.new_place.set_subtitle(self._new_path() or self.new_folder)
        password, repeat = self.new_password.get_text(), self.new_repeat.get_text()
        bits = vault.entropy(password)
        self.new_strength.set_bits(bits)
        if not password:
            self.new_hint.set_label('')
        elif repeat and repeat != password:
            self.new_hint.set_label(_('The passwords differ.'))
        else:
            self.new_hint.set_label(quality_text(bits))
        self.create_button.set_sensitive(bool(password) and password == repeat and bool(self._new_path()))

    def _choose_new_path(self):
        dialog = Gtk.FileDialog(title=_('Save the Vault As'),
                                initial_name=os.path.basename(self._new_path() or _('Passwords') + '.kdbx'))
        dialog.set_initial_folder(Gio.File.new_for_path(self.new_folder))

        def done(dialog, result):
            try:
                file = dialog.save_finish(result)
            except GLib.Error:
                return
            path = file.get_path()
            self.new_folder = os.path.dirname(path)
            self.new_name.set_text(os.path.basename(path)[:-5] if path.endswith('.kdbx') else os.path.basename(path))
        dialog.save(self, None, done)

    def _create(self):
        password, path = self.new_password.get_text(), self._new_path()
        if not password or password != self.new_repeat.get_text() or not path or self._busy:
            return
        if os.path.exists(path):
            self.toast(_('{name} is there already: unlock it').format(name=os.path.basename(path)))
            self.show_vault(path)
            return
        keyfile, wanted = self.new_keys.keyfile, self.new_keys.yubikey
        challenge = self.new_keys.challenger(self._touch)

        def done(created):
            if isinstance(created, yubikey.YubiKeyError):
                self.toast(_('The YubiKey didn\'t answer: {error}').format(error=created))
            elif isinstance(created, OSError):
                self.toast(_('The vault couldn\'t be made: {error}').format(error=created.strerror or created))
            elif isinstance(created, Exception):
                self.toast(_('The vault couldn\'t be made: {error}').format(error=created))
            else:
                self.new_password.set_text('')
                self.new_repeat.set_text('')
                self._remember_keys(path, keyfile, wanted)
                self._unlocked(created)
        self._in_background(lambda: vault.Vault.create(path, password, keyfile, challenge), done,
                            self.create_button)

    def _add_vault(self):
        """a vault there is (a KeePass file: KeePassXC's, a phone app's) added to the list"""
        dialog = Gtk.FileDialog(title=_('Add a Vault'))
        kdbx = Gtk.FileFilter(name=_('KeePass Databases'))
        kdbx.add_pattern('*.kdbx')
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(kdbx)
        dialog.set_filters(filters)
        if os.path.isdir(vault_folder()):
            dialog.set_initial_folder(Gio.File.new_for_path(vault_folder()))

        def done(dialog, result):
            try:
                file = dialog.open_finish(result)
            except GLib.Error:
                return
            self.show_vault(file.get_path())
        dialog.open(self, None, done)

    # ---------- the vaults ----------

    def _paths(self):
        """the vaults' files in the order they were added (settings from before there were several: the one)"""
        if 'databases' in self.settings:
            return list(self.settings['databases'])
        return [self.settings['database']] if self.settings.get('database') else []

    def _remember(self, path):
        """path in the list of vaults, and the one shown at the next start"""
        paths = self._paths()
        if path not in paths:
            paths.append(path)
        self.settings.update(databases=paths, database=path)
        save_settings(self.settings)

    @staticmethod
    def _vault_name(path):
        return os.path.splitext(os.path.basename(path))[0] if path else ''

    def show_vault(self, path):
        """the vault at path: its passwords when it is unlocked, else its lock screen"""
        path = os.path.abspath(path)
        if self.editing:
            self._cancel_edit()
        if path not in self.vaults:
            self.show_locked(path)
            return
        self.current = path
        self._remember(path)
        self.category, self.folder, self.entry, self.revealed = 'all', None, None, False
        self._show_vault_name()
        self.refresh()
        self.pages.set_visible_child_name('main')

    def _show_vault_name(self):
        for label in self.vault_labels:
            label.set_label(self._vault_name(self.current))

    def _remove_vault(self):
        """the shown vault off the list (its file stays where it is), the first other one shown"""
        path = self.current
        if path is None:
            return
        if self.editing:
            self._cancel_edit()
        self.vaults.pop(path, None)
        paths = [other for other in self._paths() if other != path]
        self.settings.update(databases=paths, database=paths[0] if paths else None)
        save_settings(self.settings)
        self.toast(_('“{name}” is off the list: its file stays').format(name=self._vault_name(path)))
        if paths:
            self.show_vault(paths[0])
        else:
            self.current = None
            self.pages.set_visible_child_name('welcome')

    def _movable(self, path):
        """a vault on the list whose file is somewhere other than .passwords"""
        return bool(path) and path in self._paths() and os.path.isfile(path) and \
            os.path.dirname(path) != vault_folder()

    def _move_into_folder(self):
        """the shown vault's file into Documents/.passwords, where new vaults go: the list, its key file and YubiKey,
        and the vault when unlocked follow it (a browser's connection is in the file: it stays)"""
        old = self.current
        if not self._movable(old):
            return
        if self.editing:
            self._cancel_edit()
        name = self._vault_name(old)
        new = os.path.join(vault_folder(), os.path.basename(old))
        if os.path.lexists(new):
            self.toast(_('There is a “{name}” in {folder} already').format(name=name, folder=vault_folder_name()))
            return
        try:
            os.makedirs(vault_folder(), mode=0o700, exist_ok=True)
            try:
                os.rename(old, new)
            except OSError as error:
                if error.errno != errno.EXDEV:
                    raise
                # another drive: a copy (with its times, so an open vault still knows it), then the old one goes
                try:
                    shutil.copy2(old, new)
                except OSError:
                    if os.path.exists(new):
                        os.unlink(new)
                    raise
                os.unlink(old)
        except OSError as error:
            self.toast(_('“{name}” couldn’t be moved: {error}').format(name=name, error=error.strerror or error))
            return
        self.settings.update(databases=[new if path == old else path for path in self._paths()], database=new)
        keys = self.settings.get('keys', {})
        if old in keys:
            keys[new] = keys.pop(old)
        save_settings(self.settings)
        opened = self.vaults.pop(old, None)
        if opened is not None:
            opened.path = new
            self.vaults[new] = opened
        self.current = new
        self.toast(_('“{name}” is in {folder} now').format(name=name, folder=vault_folder_name()))
        self.show_vault(new)

    def _vault_switcher(self, **kwargs):
        """a button with the shown vault's name: it lists the vaults (a lock on the locked ones) to switch to, makes a
        new one, adds one there is, takes the shown one off the list"""
        label = Gtk.Label(ellipsize=Pango.EllipsizeMode.END, xalign=0, hexpand=True, css_classes=['heading'])
        self.vault_labels.append(label)
        content = Gtk.Box(spacing=8)
        content.append(Gtk.Image(icon_name='passwords-vault-symbolic'))
        content.append(label)
        content.append(Gtk.Image(icon_name='pan-down-symbolic'))
        vaults = Gtk.ListBox(css_classes=['navigation-sidebar'], selection_mode=Gtk.SelectionMode.NONE)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, width_request=260)
        box.append(vaults)
        box.append(Gtk.Separator(margin_top=4, margin_bottom=4))
        popover = Gtk.Popover(child=box, css_classes=['passwords-vaults'])
        button = Gtk.MenuButton(child=content, popover=popover, tooltip_text=_('Vaults'), css_classes=['flat'],
                                **kwargs)

        def item(callback):
            text = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
            action = Gtk.Button(child=text, css_classes=['flat'])
            action.connect('clicked', lambda *_: (popover.popdown(), callback()))
            box.append(action)
            return text
        item(self._new_vault).set_label(_('New Vault…'))
        item(self._add_vault).set_label(_('Add a Vault…'))
        security = item(self._show_security)
        security.set_label(_('Change Password and Keys…'))
        move = item(self._move_into_folder)
        remove = item(self._remove_vault)

        def chosen(_list, row):
            popover.popdown()
            self.show_vault(row.path)
        vaults.connect('row-activated', chosen)

        def fill(*_args):
            vaults.remove_all()
            for path in self._paths():
                row = Gtk.ListBoxRow(tooltip_text=path)
                row.path = path
                line = Gtk.Box(spacing=10)
                line.append(Gtk.Image(icon_name='passwords-vault-symbolic' if path in self.vaults
                                      else 'system-lock-screen-symbolic'))
                line.append(Gtk.Label(label=self._vault_name(path), xalign=0, hexpand=True,
                                      ellipsize=Pango.EllipsizeMode.END))
                if path == self.current:
                    line.append(Gtk.Image(icon_name='object-select-symbolic'))
                row.set_child(line)
                vaults.append(row)
            vaults.set_visible(bool(self._paths()))
            remove.set_label(_('Remove “{name}” from the List').format(name=self._vault_name(self.current)))
            remove.get_parent().set_visible(self.current in self._paths())
            move.set_label(_('Move “{name}” to {folder}').format(name=self._vault_name(self.current),
                                                                 folder=vault_folder_name()))
            move.get_parent().set_visible(self._movable(self.current))
            security.get_parent().set_visible(self.vault is not None)
        popover.connect('show', fill)
        return button

    # ---------- locked ----------

    def _locked_page(self):
        self.locked_status = Adw.StatusPage(icon_name='dialog-password')
        group = Adw.PreferencesGroup()
        self.unlock_password = Adw.PasswordEntryRow(title=_('Password'))
        self.unlock_password.connect('entry-activated', lambda *_: self._unlock())
        group.add(self.unlock_password)
        # a key file, a YubiKey: open when this vault needs them, else folded away
        self.unlock_keys = KeyChoice(self)
        self.unlock_more = Adw.ExpanderRow(title=_('Key File and YubiKey'))
        for row in self.unlock_keys.rows:
            self.unlock_more.add_row(row)
        group.add(self.unlock_more)
        self.unlock_button = pill(_('Unlock'), True, self._unlock)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        box.append(group)
        box.append(self.unlock_button)
        self.locked_status.set_child(Adw.Clamp(child=box, maximum_size=380))
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar(title_widget=self._vault_switcher(width_request=200)))
        view.set_content(self.locked_status)
        return view

    def show_locked(self, path):
        self.current = os.path.abspath(path)
        self._show_vault_name()
        self.locked_status.set_title(_('“{name}” Is Locked').format(name=self._vault_name(path)))
        folder = GLib.filename_display_name(os.path.dirname(self.current))
        home = GLib.filename_display_name(GLib.get_home_dir())
        self.locked_status.set_description('~' + folder[len(home):] if folder.startswith(home) else folder)
        self.unlock_password.set_text('')
        self.unlock_password.remove_css_class('error')
        keys = self._keys_for(self.current)
        self.unlock_keys.set(keys.get('keyfile'), keys.get('yubikey'))
        self.unlock_more.set_expanded(self.unlock_keys.used)
        self.pages.set_visible_child_name('locked')
        self.unlock_password.grab_focus()

    def _unlock(self):
        if self._busy:
            return
        password, path = self.unlock_password.get_text(), self.current
        keyfile, wanted = self.unlock_keys.keyfile, self.unlock_keys.yubikey
        challenge = self.unlock_keys.challenger(self._touch)

        def done(opened):
            if isinstance(opened, vault.WrongPassword):
                self.unlock_password.add_css_class('error')
                self.toast(_('Wrong password, key file or YubiKey') if keyfile or wanted else _('Wrong password'))
            elif isinstance(opened, yubikey.YubiKeyError):
                self.toast(_('The YubiKey didn\'t answer: {error}').format(error=opened))
            elif isinstance(opened, Exception):  # a file that is no KeePass database, unreadable, …
                self.toast(_('The vault couldn\'t be opened: {error}').format(error=opened))
            else:
                self.unlock_password.set_text('')
                self.unlock_password.remove_css_class('error')
                self._remember_keys(path, keyfile, wanted)
                self._unlocked(opened)
        self._in_background(lambda: vault.Vault(path, password, keyfile, challenge), done, self.unlock_button)

    def _in_background(self, work, done, button):
        """work (the key derivation, a YubiKey waiting for its touch) beside the window, then done(its result or
        error) back in it"""
        self._busy = True
        button.set_sensitive(False)

        def run():
            try:
                result = work()
            except Exception as error:
                result = error
            GLib.idle_add(finish, result)

        def finish(result):
            self._busy = False
            button.set_sensitive(True)
            done(result)
            return GLib.SOURCE_REMOVE
        threading.Thread(target=run, daemon=True).start()

    def _touch(self):
        """the YubiKey waits for its touch (called beside the window)"""
        GLib.idle_add(lambda: self.toast(_('Touch your YubiKey')) and False)

    def _keys_for(self, path):
        return self.settings.get('keys', {}).get(path, {})

    def _remember_keys(self, path, keyfile, wanted):
        """the key file and YubiKey a vault opened with, for next time (as KeePassXC remembers them)"""
        keys = self.settings.setdefault('keys', {})
        if keyfile or wanted:
            keys[path] = {'keyfile': keyfile, 'yubikey': wanted}
        else:
            keys.pop(path, None)
        save_settings(self.settings)

    def _unlocked(self, opened):
        self.vaults[opened.path] = opened
        self.editing = False
        self._last_use = time.monotonic()
        self.show_vault(opened.path)
        self.get_application().vaults_changed(True)

    def lock(self):
        """all vaults locked (Ctrl+L, five minutes without use, the screen locked): the shown one's lock screen"""
        if not self.vaults:
            return
        self.vaults.clear()
        vault.forget()
        self.get_application().vaults_changed(False)
        self.entry = None
        self.editing = False
        self._clear_clipboard()
        self.entries_list.remove_all()
        self.sidebar.remove_all()
        self.detail_stack.set_visible_child_name('empty')
        self.show_locked(self.current)

    def _used(self, *_args):
        self._last_use = time.monotonic()
        return False

    def _watch_screen_lock(self):
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error:
            return
        def changed(_bus, _sender, _path, _interface, _signal, parameters):
            if parameters.unpack()[0]:
                self.lock()
        bus.signal_subscribe('org.gnome.ScreenSaver', 'org.gnome.ScreenSaver', 'ActiveChanged',
                             '/org/gnome/ScreenSaver', None, Gio.DBusSignalFlags.NONE, changed)

    def _password_to_delete(self, action, value):
        action.set_state(value)
        self.settings['password_to_delete'] = value.get_boolean()
        save_settings(self.settings)
        self.toast(_('A vault file goes only with its password now') if value.get_boolean() else
                   _('A vault file goes after two questions, without its password'))

    # ---------- the shown vault's password, key file and YubiKey ----------

    def _security_page(self):
        self.security_status = Adw.StatusPage(icon_name='dialog-password')
        group = Adw.PreferencesGroup()
        self.security_password = Adw.PasswordEntryRow(title=_('New Password'))
        self.security_repeat = Adw.PasswordEntryRow(title=_('Repeat Password'))
        self.security_strength = QualityBar(margin_top=8, margin_start=4, margin_end=4)
        self.security_hint = Gtk.Label(xalign=0, css_classes=['dim-label', 'caption'], margin_start=4)
        for row in (self.security_password, self.security_repeat):
            row.connect('changed', lambda *_: self._security_changed())
            group.add(row)
        self.security_keys = KeyChoice(self, new=True)
        keys_group = Adw.PreferencesGroup(margin_top=12, title=_('More Keys'),
                                          description=_('Optional: the vault then opens only with these too.'))
        for row in self.security_keys.rows:
            keys_group.add(row)
        self.security_button = pill(_('Save'), True, self._save_security)
        self.security_button.set_margin_top(18)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        for widget in (group, self.security_strength, self.security_hint, keys_group, self.security_button):
            box.append(widget)
        self.security_status.set_child(Adw.Clamp(child=box, maximum_size=420))
        view = Adw.ToolbarView()
        header = Adw.HeaderBar(show_title=False)
        header.pack_start(icon_button('go-previous-symbolic', _('Back'), lambda: self.show_vault(self.current)))
        view.add_top_bar(header)
        view.set_content(Gtk.ScrolledWindow(child=self.security_status, vexpand=True))
        return view

    def _show_security(self):
        """the shown vault's keys anew: an empty password keeps the one it has"""
        opened = self.vault
        if opened is None:
            return
        if self.editing:
            self._cancel_edit()
        self.security_status.set_title(_('“{name}”').format(name=self._vault_name(self.current)))
        self.security_status.set_description(_('A new password, a key file, a YubiKey. Leave the password empty to '
                                               'keep it.'))
        self.security_password.set_text('')
        self.security_repeat.set_text('')
        keys = self._keys_for(self.current)
        self.security_keys.set(opened.keyfile, keys.get('yubikey') if opened.uses_yubikey else None)
        self._security_changed()
        self.pages.set_visible_child_name('security')
        self.security_password.grab_focus()

    def _security_changed(self):
        password, repeat = self.security_password.get_text(), self.security_repeat.get_text()
        bits = vault.entropy(password)
        self.security_strength.set_bits(bits)
        self.security_strength.set_visible(bool(password))
        if not password:
            self.security_hint.set_label('')
        elif repeat and repeat != password:
            self.security_hint.set_label(_('The passwords differ.'))
        else:
            self.security_hint.set_label(quality_text(bits))
        self.security_button.set_sensitive(password == repeat)

    def _save_security(self):
        opened, path = self.vault, self.current
        password = self.security_password.get_text()
        if opened is None or password != self.security_repeat.get_text() or self._busy:
            return
        keyfile, wanted = self.security_keys.keyfile, self.security_keys.yubikey
        if not password and not opened.has_password and not keyfile and not wanted:
            self.toast(_('A vault needs a password, a key file or a YubiKey'))
            return
        challenge = self.security_keys.challenger(self._touch)

        def done(result):
            if isinstance(result, yubikey.YubiKeyError):
                self.toast(_('The YubiKey didn\'t answer: {error}').format(error=result))
            elif isinstance(result, vault.ChangedElsewhere):
                self.toast(_('Another program changed the vault: lock it and unlock it again first'))
            elif isinstance(result, Exception):
                self.toast(_('Not saved: {error}').format(error=getattr(result, 'strerror', None) or result))
            else:
                self._remember_keys(path, keyfile, wanted)
                self.toast(_('The vault opens with its new keys from now on'))
                self.show_vault(path)
        self._in_background(lambda: opened.set_key(password or None, keyfile, challenge), done, self.security_button)

    # ---------- unlocked: categories and folders, entries, the entry ----------

    def _main_page(self):
        # the categories and folders
        self.sidebar = Gtk.ListBox(css_classes=['navigation-sidebar'])
        self.sidebar.set_header_func(self._sidebar_header)
        self.sidebar.connect('row-selected', self._sidebar_chosen)
        sidebar_header = Adw.HeaderBar(show_title=False)
        sidebar_header.pack_start(icon_button('system-lock-screen-symbolic', _('Lock All (Ctrl+L)'), self.lock, ()))
        menu = Gio.Menu()
        menu.append(_('New Folder'), 'win.new-folder')
        menu.append(_('Rename Folder'), 'win.rename-folder')
        menu.append(_('Delete Folder'), 'win.delete-folder')
        browsers = Gio.Menu()
        browsers.append(_('Browsers…'), 'win.browsers')
        menu.append_section(None, browsers)
        # (here, where a vault is unlocked: only someone who opened one turns it off)
        guard = Gio.Menu()
        guard.append(_('Ask for the Password to Delete a Vault'), 'win.password-to-delete')
        menu.append_section(None, guard)
        sidebar_header.pack_end(Gtk.MenuButton(icon_name='view-more-symbolic', menu_model=menu))
        sidebar_view = Adw.ToolbarView()
        sidebar_view.add_top_bar(sidebar_header)
        sidebar_content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        sidebar_content.append(self._vault_switcher(margin_start=6, margin_end=6, margin_bottom=4))
        sidebar_content.append(Gtk.ScrolledWindow(child=self.sidebar, vexpand=True))
        sidebar_view.set_content(sidebar_content)

        # the entries
        self.entries_list = Gtk.ListBox(css_classes=['navigation-sidebar', 'passwords-list'])
        self.entries_list.connect('row-selected', self._entry_chosen)
        self.search = Gtk.SearchEntry(placeholder_text=_('Search'), hexpand=True)
        self.search.connect('search-changed', lambda *_: self._fill_entries())
        search_bar = Gtk.SearchBar(child=self.search, show_close_button=False)
        search_bar.connect_entry(self.search)
        list_header = Adw.HeaderBar()
        self.sidebar_toggle = Gtk.ToggleButton(icon_name='sidebar-show-symbolic', tooltip_text=_('Categories'),
                                               active=True)
        list_header.pack_start(self.sidebar_toggle)
        self.add_button = icon_button('list-add-symbolic', _('New Password (Ctrl+N)'), self.new_entry, ())
        self.search_button = Gtk.ToggleButton(icon_name='system-search-symbolic', tooltip_text=_('Search (Ctrl+F)'))
        self.search_button.bind_property('active', search_bar, 'search-mode-enabled', BOTH_WAYS)
        self.empty_trash_button = Gtk.Button(label=_('Empty'), css_classes=['destructive-action'], visible=False)
        self.empty_trash_button.connect('clicked', lambda *_: self._empty_trash())
        list_header.pack_end(self.add_button)
        list_header.pack_end(self.empty_trash_button)
        list_header.pack_end(self.search_button)
        self.list_title = Adw.WindowTitle()
        list_header.set_title_widget(self.list_title)
        self.list_empty = Adw.StatusPage(icon_name='passwords-key-symbolic', css_classes=['compact'])
        self.list_stack = Gtk.Stack()
        self.list_stack.add_named(Gtk.ScrolledWindow(child=self.entries_list, vexpand=True), 'list')
        self.list_stack.add_named(self.list_empty, 'empty')
        list_view = Adw.ToolbarView()
        list_view.add_top_bar(list_header)
        list_view.add_top_bar(search_bar)
        list_view.set_content(self.list_stack)
        self.list_page = Adw.NavigationPage(title=_('Passwords'), child=list_view)

        # the entry
        self.detail_header = Adw.HeaderBar(show_title=False)
        self.edit_button = Gtk.Button(label=_('Edit'), css_classes=['pill'], valign=Gtk.Align.CENTER)
        self.edit_button.connect('clicked', lambda *_: self.edit())
        self.done_button = Gtk.Button(label=_('Done'), css_classes=['pill', 'suggested-action'],
                                      valign=Gtk.Align.CENTER)
        self.done_button.connect('clicked', lambda *_: self._save_edit())
        self.cancel_button = Gtk.Button(label=_('Cancel'), css_classes=['pill'], valign=Gtk.Align.CENTER)
        self.cancel_button.connect('clicked', lambda *_: self._cancel_edit())
        self.delete_button = icon_button('user-trash-symbolic', _('Delete'), self._delete)
        self.detail_header.pack_start(self.cancel_button)
        self.detail_header.pack_end(self.done_button)
        self.detail_header.pack_end(self.edit_button)
        self.detail_header.pack_end(self.delete_button)
        self.detail_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=24,
                                  margin_bottom=36, margin_start=12, margin_end=12)
        detail_scroll = Gtk.ScrolledWindow(child=Adw.Clamp(child=self.detail_box, maximum_size=560), vexpand=True)
        self.detail_stack = Gtk.Stack()
        self.detail_stack.add_named(Adw.StatusPage(icon_name='dialog-password-symbolic', title=_('No Password'),
                                                   description=_('Choose one, or add a new one (Ctrl+N)')),
                                    'empty')
        self.detail_stack.add_named(detail_scroll, 'entry')
        detail_view = Adw.ToolbarView()
        detail_view.add_top_bar(self.detail_header)
        detail_view.set_content(self.detail_stack)
        self.detail_page = Adw.NavigationPage(title=_('Password'), child=detail_view)

        self.entries_split = Adw.NavigationSplitView(sidebar=self.list_page, content=self.detail_page,
                                                     min_sidebar_width=280, max_sidebar_width=360)
        self.sidebar_split = Adw.OverlaySplitView(sidebar=sidebar_view, content=self.entries_split,
                                                  min_sidebar_width=200, max_sidebar_width=250)
        self.sidebar_toggle.bind_property('active', self.sidebar_split, 'show-sidebar', BOTH_WAYS)

        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 900sp'))
        narrow.add_setter(self.sidebar_split, 'collapsed', True)
        self.add_breakpoint(narrow)
        phone = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 580sp'))
        phone.add_setter(self.sidebar_split, 'collapsed', True)
        phone.add_setter(self.entries_split, 'collapsed', True)
        self.add_breakpoint(phone)

        for name, callback in (('new-folder', self._new_folder), ('rename-folder', self._rename_folder),
                               ('delete-folder', self._delete_folder), ('browsers', self._show_browsers)):
            action = Gio.SimpleAction.new(name, None)
            action.connect('activate', lambda *_a, c=callback: c())
            self.add_action(action)
        # Files and the desktop ask twice before a vault file goes; with this also for its password (guard.py)
        guard = Gio.SimpleAction.new_stateful('password-to-delete', None,
                                              GLib.Variant('b', bool(self.settings.get('password_to_delete'))))
        guard.connect('change-state', self._password_to_delete)
        self.add_action(guard)
        keys = Gtk.ShortcutController(scope=Gtk.ShortcutScope.MANAGED)
        for trigger, callback in (('<Control>n', self.new_entry), ('<Control>l', self.lock),
                                  ('<Control>f', lambda: self.search_button.set_active(True))):
            keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string(trigger),
                                           action=Gtk.CallbackAction.new(
                                               lambda *_a, c=callback: (bool(self.vaults) and c()) or True)))
        self.add_controller(keys)
        self._detail_buttons()
        return self.sidebar_split

    def refresh(self):
        """everything shown anew from the vault (after a change, or after it was reloaded)"""
        if self.vault is None:
            return
        self._fill_sidebar()
        self._fill_entries()
        self._show_entry()

    # ---------- the categories and folders ----------

    def _fill_sidebar(self):
        self._filling = True
        self.sidebar.remove_all()
        live = self.vault.entries()
        issues = len({e.uuid for e in vault.weak(live) + vault.reused(live)})
        trashed = len(self.vault.entries(trashed=True))
        rows = [('all', None, _('All Passwords'), 'passwords-key-symbolic', len(live), 0),
                ('passkeys', None, _('Passkeys'), 'avatar-default-symbolic',
                 len([e for e in live if vault.passkey(e)]), 0),
                ('codes', None, _('Codes'), 'preferences-system-time-symbolic',
                 len([e for e in live if e.otp]), 0),
                ('security', None, _('Security'), 'security-medium-symbolic', issues, 0)]
        if trashed:
            rows.append(('trash', None, _('Recently Deleted'), 'user-trash-symbolic', trashed, 0))
        for group, depth in self.vault.folders():
            rows.append(('folder', group, group.name, 'folder-symbolic',
                         len(self.vault.entries(group)), depth))
        for category, group, name, icon, count, depth in rows:
            row = Gtk.ListBoxRow()
            row.category, row.group = category, group
            box = Gtk.Box(spacing=10, margin_start=depth * 14)
            box.append(Gtk.Image(icon_name=icon))
            box.append(Gtk.Label(label=name, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END))
            if count:
                box.append(Gtk.Label(label=str(count), css_classes=['dim-label', 'numeric']))
            row.set_child(box)
            self.sidebar.append(row)
            if category == self.category and (group is None or self.folder is not None
                                              and group.uuid == self.folder.uuid):
                self.sidebar.select_row(row)
        self._filling = False

    def _sidebar_header(self, row, before):
        if row.category == 'folder' and (before is None or before.category != 'folder'):
            row.set_header(Gtk.Label(label=_('Folders'), xalign=0, css_classes=['passwords-section']))
        else:
            row.set_header(None)

    def _sidebar_chosen(self, _list, row):
        if row is None or self._filling:
            return
        if self.editing:
            self._cancel_edit()
        self.category, self.folder = row.category, row.group
        self.entry = None
        self._fill_entries()
        self._show_entry()
        if self.sidebar_split.get_collapsed():
            self.sidebar_split.set_show_sidebar(False)

    # ---------- the entries ----------

    def _shown_entries(self):
        if self.category == 'trash':
            entries = self.vault.entries(trashed=True)
        elif self.category == 'folder' and self.folder is not None:
            entries = self.vault.entries(self.folder)
        else:
            entries = self.vault.entries()
            if self.category == 'codes':
                entries = [e for e in entries if e.otp]
            elif self.category == 'passkeys':
                entries = [e for e in entries if vault.passkey(e)]
            elif self.category == 'security':
                flagged = {e.uuid for e in vault.weak(entries) + vault.reused(entries)}
                entries = [e for e in entries if e.uuid in flagged]
        text = self.search.get_text().strip()
        return self.vault.find(text, entries) if text else entries

    def _category_name(self):
        return {'all': _('All Passwords'), 'passkeys': _('Passkeys'), 'codes': _('Codes'), 'security': _('Security'),
                'trash': _('Recently Deleted')}.get(self.category) or (self.folder.name if self.folder else '')

    def _fill_entries(self):
        self._filling = True
        self.entries_list.remove_all()
        self.code_labels = [item for item in self.code_labels if item[3]]  # the detail's stay
        entries = self._shown_entries()
        live = self.vault.entries()
        weak = {e.uuid for e in vault.weak(live)}
        for entry in entries:
            row = Gtk.ListBoxRow()
            row.entry = entry
            box = Gtk.Box(spacing=12, margin_top=6, margin_bottom=6)
            box.append(Adw.Avatar(size=36, text=entry.title or '?', show_initials=True))
            labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True)
            labels.append(Gtk.Label(label=entry.title or _('Untitled'), xalign=0,
                                    ellipsize=Pango.EllipsizeMode.END, css_classes=['heading']))
            if self.category == 'security':
                if entry.uuid in weak:
                    poor = vault.quality(vault.entropy(entry.password)) == vault.POOR
                    reason = _('Very weak password') if poor else _('Weak password')
                else:
                    reason = _('Reused password')
                detail = Gtk.Label(label=reason, xalign=0, css_classes=['caption', 'warning'])
            else:
                detail = Gtk.Label(label=entry.username or '', xalign=0, ellipsize=Pango.EllipsizeMode.END,
                                   css_classes=['caption', 'dim-label'])
            labels.append(detail)
            box.append(labels)
            if self.category == 'codes':
                code_label = Gtk.Label(css_classes=['passwords-code'])
                ring = Countdown()
                box.append(code_label)
                box.append(ring)
                self.code_labels.append((code_label, ring, entry, False))
            row.set_child(box)
            self.entries_list.append(row)
            if self.entry is not None and entry.uuid == self.entry.uuid:
                self.entries_list.select_row(row)
        self._tick_codes()
        name = self._category_name()
        self.list_title.set_title(name)
        self.list_title.set_subtitle(_('{count} items').format(count=len(entries)) if entries else '')
        self.list_page.set_title(name)
        self.add_button.set_visible(self.category != 'trash')
        self.empty_trash_button.set_visible(self.category == 'trash' and bool(entries))
        if entries:
            self.list_stack.set_visible_child_name('list')
        else:
            searching = bool(self.search.get_text().strip())
            self.list_empty.set_title(_('Nothing Found') if searching else {
                'codes': _('No Codes'), 'security': _('No Issues'), 'trash': _('Nothing Deleted'),
                'passkeys': _('No Passkeys')}.get(self.category, _('No Passwords')))
            self.list_empty.set_description('' if searching else {
                'codes': _('One-time codes for two-step sign-in show here: add a website\'s setup key to a '
                           'password.'),
                'passkeys': _('Passkeys you make on websites in your browser show here: you sign in with them '
                              'instead of a password.'),
                'security': _('None of your passwords is weak or used twice.'),
            }.get(self.category, ''))
            self.list_empty.set_icon_name({'security': 'security-high-symbolic', 'trash': 'user-trash-symbolic',
                                           'passkeys': 'avatar-default-symbolic'}.get(self.category,
                                                                               'passwords-key-symbolic'))
            self.list_stack.set_visible_child_name('empty')
        self._filling = False

    def _entry_chosen(self, _list, row):
        if row is None or self._filling:
            return
        if self.editing:
            self._cancel_edit()
        self.entry = row.entry
        self.revealed = False
        self._show_entry()
        self.entries_split.set_show_content(True)

    # ---------- the entry ----------

    def _detail_buttons(self):
        editing, chosen = self.editing, self.entry is not None
        trashed = chosen and self.vault is not None and self.vault.in_trash(self.entry)
        self.edit_button.set_visible(chosen and not editing and not trashed)
        self.delete_button.set_visible(chosen and not editing)
        self.done_button.set_visible(editing)
        self.cancel_button.set_visible(editing)

    def _clear_detail(self):
        while child := self.detail_box.get_first_child():
            self.detail_box.remove(child)
        self.code_labels = [item for item in self.code_labels if not item[3]]

    def _show_entry(self):
        self._clear_detail()
        self._detail_buttons()
        entry = self.entry
        if entry is None or self.vault is None:
            self.detail_stack.set_visible_child_name('empty')
            return
        self.detail_stack.set_visible_child_name('entry')
        self.detail_page.set_title(entry.title or _('Password'))

        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, halign=Gtk.Align.CENTER)
        head.append(Adw.Avatar(size=72, text=entry.title or '?', show_initials=True))
        head.append(Gtk.Label(label=entry.title or _('Untitled'), css_classes=['passwords-title'],
                              wrap=True, justify=Gtk.Justification.CENTER))
        if entry.url:
            head.append(Gtk.Label(label=self._site(entry.url), css_classes=['dim-label']))
        self.detail_box.append(head)

        group = Adw.PreferencesGroup()
        if entry.username:
            row = Adw.ActionRow(title=_('User Name'), subtitle=entry.username, subtitle_selectable=True,
                                css_classes=['property'])
            row.add_suffix(icon_button('edit-copy-symbolic', _('Copy'),
                                       lambda: self.copy(entry.username, _('User name copied'), False)))
            group.add(row)
        if entry.password:
            row = Adw.ActionRow(title=_('Password'), subtitle=entry.password if self.revealed else HIDDEN,
                                subtitle_selectable=self.revealed, css_classes=['property', 'passwords-secret'])
            show = Gtk.ToggleButton(icon_name='view-reveal-symbolic', tooltip_text=_('Show'), active=self.revealed,
                                    valign=Gtk.Align.CENTER, css_classes=['flat'])

            def reveal(button, row=row):
                self.revealed = button.get_active()
                row.set_subtitle(entry.password if self.revealed else HIDDEN)
                row.set_subtitle_selectable(self.revealed)
            show.connect('toggled', reveal)
            row.add_suffix(show)
            row.add_suffix(icon_button('edit-copy-symbolic', _('Copy'),
                                       lambda: self.copy(entry.password, _('Password copied'))))
            group.add(row)
            group.add(quality_row(entry.password))
        key = vault.passkey(entry)
        if key:
            row = Adw.ActionRow(title=_('Passkey'), subtitle=' · '.join(part for part in key if part),
                                css_classes=['property'])
            row.add_suffix(Gtk.Image(icon_name='avatar-default-symbolic', css_classes=['dim-label']))
            group.add(row)
        if entry.otp and vault.code(entry):
            row = Adw.ActionRow(title=_('Verification Code'), css_classes=['property'])
            code_label = Gtk.Label(css_classes=['passwords-code', 'title-3'], valign=Gtk.Align.CENTER)
            ring = Countdown()
            row.add_suffix(code_label)
            row.add_suffix(ring)
            row.add_suffix(icon_button('edit-copy-symbolic', _('Copy'),
                                       lambda: self.copy(vault.code(entry)[0], _('Code copied'))))
            self.code_labels.append((code_label, ring, entry, True))
            group.add(row)
        if entry.url:
            row = Adw.ActionRow(title=_('Website'), subtitle=entry.url, subtitle_selectable=True,
                                css_classes=['property'])
            row.add_suffix(icon_button('external-link-symbolic', _('Open Website'), lambda: self._open_site(entry)))
            group.add(row)
        self.detail_box.append(group)

        if entry.notes:
            notes = Adw.PreferencesGroup(title=_('Notes'))
            label = Gtk.Label(label=entry.notes, xalign=0, wrap=True, selectable=True, margin_top=12,
                              margin_bottom=12, margin_start=12, margin_end=12)
            card = Gtk.Box(css_classes=['card'])
            card.append(label)
            notes.add(card)
            self.detail_box.append(notes)

        trashed = self.vault.in_trash(entry)
        if not trashed and entry.password:
            live = self.vault.entries()
            others = [e.title for e in vault.reused(live) if e.password == entry.password and e.uuid != entry.uuid]
            warnings = []
            level = vault.quality(vault.entropy(entry.password))
            if level == vault.POOR:
                warnings.append(_('This password is very weak: it is easy to guess.'))
            elif level == vault.WEAK:
                warnings.append(_('This password is weak: it could be guessed.'))
            if others:
                warnings.append(_('Also used for {titles}.').format(titles=', '.join(others[:3])))
            if warnings:
                security = Adw.PreferencesGroup(title=_('Security'))
                row = Adw.ActionRow(title=_('Change this password'), subtitle=' '.join(warnings),
                                    subtitle_lines=3)
                row.add_prefix(Gtk.Image(icon_name='dialog-warning-symbolic', css_classes=['warning']))
                change = Gtk.Button(label=_('Change'), valign=Gtk.Align.CENTER, css_classes=['pill'])
                change.connect('clicked', lambda *_: self.edit(generate=True))
                row.add_suffix(change)
                security.add(row)
                self.detail_box.append(security)

        if trashed:
            buttons = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER)
            buttons.append(pill(_('Recover'), True, self._recover))
            buttons.append(pill(_('Delete for Good'), callback=self._delete))
            self.detail_box.append(buttons)

        modified = entry.mtime
        if modified:
            stamp = GLib.DateTime.new_from_unix_local(int(modified.timestamp())).format(_('%x, %H:%M'))
            self.detail_box.append(Gtk.Label(label=_('Changed {when}').format(when=stamp),
                                             css_classes=['dim-label', 'caption']))
        self._tick_codes()

    def _site(self, url):
        try:
            return GLib.Uri.parse(url if '://' in url else 'https://' + url, GLib.UriFlags.NONE).get_host() or url
        except GLib.Error:
            return url

    def _open_site(self, entry):
        url = entry.url if '://' in entry.url else 'https://' + entry.url
        Gtk.UriLauncher(uri=url).launch(self, None, None)

    # ---------- editing ----------

    def new_entry(self):
        if self.vault is None or self.category == 'trash':
            return
        if self.editing:
            self._cancel_edit()
        self.entry = None
        self.entries_list.unselect_all()
        self.edit(new=True)

    def edit(self, new=False, generate=False):
        entry = None if new else self.entry
        if not new and entry is None:
            return
        self.editing = True
        self.editing_new = new
        self._clear_detail()
        self._detail_buttons()
        self.delete_button.set_visible(False)
        self.detail_stack.set_visible_child_name('entry')
        self.detail_page.set_title(_('New Password') if new else (entry.title or _('Password')))

        group = Adw.PreferencesGroup()
        self.edit_title = Adw.EntryRow(title=_('Title'), text=(entry.title or '') if entry else '')
        self.edit_user = Adw.EntryRow(title=_('User Name'), text=(entry.username or '') if entry else '')
        self.edit_password = Adw.PasswordEntryRow(title=_('Password'), text=(entry.password or '') if entry else '')
        generator = Gtk.MenuButton(label=_('Suggest'), tooltip_text=_('Generate a Password'),
                                   valign=Gtk.Align.CENTER, css_classes=['flat'], popover=self._generator())
        self.edit_password.add_suffix(generator)
        quality = quality_row(self.edit_password.get_text())
        self.edit_password.connect('changed', lambda row: quality.show_password(row.get_text()))
        self.edit_url = Adw.EntryRow(title=_('Website'), text=(entry.url or '') if entry else '')
        for row in (self.edit_title, self.edit_user, self.edit_password, quality, self.edit_url):
            group.add(row)
        self.detail_box.append(group)

        more = Adw.PreferencesGroup()
        self.edit_otp = Adw.EntryRow(title=_('Setup Key for Verification Codes'),
                                     text=(entry.otp or '') if entry else '')
        more.add(self.edit_otp)
        folders = self.vault.folders()
        self.edit_folders = [None] + [group for group, _depth in folders]
        names = [_('No Folder')] + ['  ' * depth + group.name for group, depth in folders]
        self.edit_folder = Adw.ComboRow(title=_('Folder'), model=Gtk.StringList.new(names))
        current = (entry.group if entry else self.folder if self.category == 'folder' else None)
        for index, group in enumerate(self.edit_folders):
            if group is not None and current is not None and group.uuid == current.uuid:
                self.edit_folder.set_selected(index)
        more.add(self.edit_folder)
        # another unlocked vault: the entry moves there (into no folder of it)
        self.edit_vaults = [self.current] + [path for path in self._paths() if path in self.vaults
                                             and path != self.current]
        self.edit_vault = Adw.ComboRow(title=_('Vault'), model=Gtk.StringList.new(
            [self._vault_name(path) for path in self.edit_vaults]), visible=len(self.edit_vaults) > 1)
        self.edit_vault.connect('notify::selected', lambda row: self.edit_folder.set_sensitive(
            row.get_selected() == 0))
        more.add(self.edit_vault)
        self.detail_box.append(more)

        notes = Adw.PreferencesGroup(title=_('Notes'))
        self.edit_notes = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=10, bottom_margin=10,
                                       left_margin=10, right_margin=10, height_request=110,
                                       css_classes=['card', 'passwords-notes'])
        self.edit_notes.get_buffer().set_text((entry.notes or '') if entry else '')
        notes.add(self.edit_notes)
        self.detail_box.append(notes)
        if generate:
            self.edit_password.set_text(self._generated())
            self.edit_password.grab_focus()
        else:
            self.edit_title.grab_focus()
        self.entries_split.set_show_content(True)

    def _generator_options(self):
        return dict(vault.GENERATOR, **self.settings.get('generator', {}))

    def _generated(self):
        """a password or passphrase as the generator was last set"""
        options = self._generator_options()
        return (vault.generate_passphrase(**options) if options['kind'] == 'passphrase'
                else vault.generate(**options))

    def _generator(self):
        """KeePassXC's generator in a popover: a password of the chosen kinds of characters or a passphrase of words,
        its quality as KeePassXC shows it, used with one click; the choices kept for next time"""
        options = self._generator_options()
        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=12, margin_bottom=12,
                      margin_start=12, margin_end=12, width_request=360)
        kinds = Adw.ToggleGroup()
        kinds.add(Adw.Toggle(name='password', label=_('Password')))
        kinds.add(Adw.Toggle(name='passphrase', label=_('Passphrase')))
        kinds.set_active_name(options['kind'])
        suggestion = Gtk.Label(css_classes=['passwords-secret', 'title-4'], selectable=True, wrap=True,
                               wrap_mode=Pango.WrapMode.WORD_CHAR, justify=Gtk.Justification.CENTER,
                               max_width_chars=28)
        bar = QualityBar()
        info = Gtk.Label(xalign=0, css_classes=['caption', 'dim-label'])

        # a password's choices: its length, the kinds of characters (as KeePassXC's buttons), look-alikes
        length = Adw.SpinRow.new_with_range(1, 128, 1)
        length.set_title(_('Length'))
        length.set_value(options['length'])
        types = Gtk.Box(css_classes=['linked'], homogeneous=True, margin_top=8, margin_bottom=8, margin_start=8,
                        margin_end=8)
        toggles = {}
        for key, label, tooltip in (('upper', 'A–Z', _('Upper Case Letters')), ('lower', 'a–z', _('Lower Case Letters')),
                                    ('digits', '0–9', _('Numbers')), ('special', '/*+&…', _('Special Characters')),
                                    ('extended', 'ÄÖ¿…', _('Extended ASCII'))):
            toggles[key] = Gtk.ToggleButton(label=label, tooltip_text=tooltip, active=options[key])
            types.append(toggles[key])
        types_row = Gtk.ListBoxRow(activatable=False, child=types)
        alike = Adw.SwitchRow(title=_('Exclude look-alike characters'), active=options['exclude_alike'])
        every = Adw.SwitchRow(title=_('Pick characters from every group'), active=options['every_group'])
        password_choices = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=['boxed-list'])
        for row in (length, types_row, alike, every):
            password_choices.append(row)

        # a passphrase's: how many words, between them, their case
        words = Adw.SpinRow.new_with_range(1, 100, 1)
        words.set_title(_('Word Count'))
        words.set_value(options['words'])
        separator = Adw.EntryRow(title=_('Word Separator'), text=options['separator'])
        case = Adw.ComboRow(title=_('Word Case'), model=Gtk.StringList.new(
            [_('lower case'), _('UPPER CASE'), _('Title Case'), _('MIXED case')]))
        case.set_selected(vault.CASES.index(options['case']) if options['case'] in vault.CASES else 0)
        passphrase_choices = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=['boxed-list'])
        for row in (words, separator, case):
            passphrase_choices.append(row)

        choices = Gtk.Stack(vhomogeneous=False, interpolate_size=True,
                            transition_type=Gtk.StackTransitionType.CROSSFADE)
        choices.add_named(password_choices, 'password')
        choices.add_named(passphrase_choices, 'passphrase')

        buttons = Gtk.Box(spacing=8, homogeneous=True)
        again = Gtk.Button(label=_('New'), css_classes=['pill'])
        use = Gtk.Button(label=_('Use'), css_classes=['pill', 'suggested-action'])
        buttons.append(again)
        buttons.append(use)

        def new(*_args):
            options.update(kind=kinds.get_active_name() or 'password', length=int(length.get_value()),
                           exclude_alike=alike.get_active(), every_group=every.get_active(),
                           words=int(words.get_value()), separator=separator.get_text(),
                           case=vault.CASES[case.get_selected()],
                           **{key: toggle.get_active() for key, toggle in toggles.items()})
            self.settings['generator'] = dict(options)
            save_settings(self.settings)
            choices.set_visible_child_name(options['kind'])
            if options['kind'] == 'passphrase':
                text, bits = vault.generate_passphrase(**options), vault.passphrase_entropy(**options)
            else:
                text = vault.generate(**options)
                bits = vault.entropy(text)
            suggestion.set_label(text)
            bar.set_bits(bits)
            info.set_label(quality_text(bits) if text else _('Choose at least one kind of characters'))
            use.set_sensitive(bool(text))
        kinds.connect('notify::active-name', new)
        for spin in (length, words):
            spin.connect('notify::value', new)
        for toggle in toggles.values():
            toggle.connect('toggled', new)
        for switch in (alike, every):
            switch.connect('notify::active', new)
        separator.connect('changed', new)
        case.connect('notify::selected', new)
        again.connect('clicked', new)
        popover.connect('show', new)

        def take(*_args):
            self.edit_password.set_text(suggestion.get_label())
            popover.popdown()
        use.connect('clicked', take)

        quality = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        quality.append(bar)
        quality.append(info)
        for widget in (kinds, suggestion, quality, choices, buttons):
            box.append(widget)
        popover.set_child(box)
        return popover

    def _save_edit(self):
        title = self.edit_title.get_text().strip()
        otp_text = self.edit_otp.get_text().strip()
        otp = vault.otp_from_secret(otp_text, title, self.edit_user.get_text().strip()) if otp_text else ''
        if otp_text and not otp:
            self.toast(_('The setup key isn\'t one'))
            return
        buffer = self.edit_notes.get_buffer()
        fields = dict(title=title or _('Untitled'), username=self.edit_user.get_text().strip(),
                      password=self.edit_password.get_text(), url=self.edit_url.get_text().strip(),
                      notes=buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False), otp=otp)
        folder = self.edit_folders[self.edit_folder.get_selected()]
        target = self.edit_vaults[self.edit_vault.get_selected()] if self.edit_vault.get_selected() < len(
            self.edit_vaults) else self.current
        if target != self.current and target in self.vaults:
            self._save_into(self.vaults[target], fields)
            return

        def change():
            if self.editing_new:
                self.entry = self.vault.add(folder, **fields)
            else:
                same = (folder is None and self.entry.group.uuid == self.vault.db.root_group.uuid
                        or folder is not None and self.entry.group.uuid == folder.uuid)
                if not same:
                    self.vault.db.move_entry(self.entry, folder or self.vault.db.root_group)
                self.vault.update(self.entry, **{k: (v or None) if k in ('url', 'notes') else v
                                                 for k, v in fields.items()})
        self.editing = False
        if self._change(change):
            if self.category in ('codes', 'security', 'trash'):
                self.category, self.folder = 'all', None
            self.refresh()

    def _save_into(self, other, fields):
        """a new entry made in another vault, an entry changed and moved there"""
        new, entry = self.editing_new, self.entry
        name = self._vault_name(other.path)

        def change():
            if new:
                other.add(None, **fields)
            else:
                self.vault.update(entry, **{k: (v or None) if k in ('url', 'notes') else v
                                            for k, v in fields.items()})
                self.vault.move_to(entry, other)
        self.editing = False
        try:
            change()
        except vault.ChangedElsewhere:
            self.toast(_('Another program changed a vault: lock it and unlock it again first'))
            self._show_entry()
            return
        except OSError as error:
            self.toast(_('Not saved: {error}').format(error=error.strerror or error))
            self._show_entry()
            return
        self.entry = None
        self.toast(_('Saved in “{name}”').format(name=name) if new else _('Moved to “{name}”').format(name=name))
        self.refresh()

    def _cancel_edit(self):
        self.editing = False
        self._show_entry()

    def _delete(self):
        entry = self.entry
        if entry is None:
            return
        if self.vault.in_trash(entry):
            dialog = Adw.AlertDialog(heading=_('Delete “{title}” for Good?').format(title=entry.title),
                                     body=_('It can\'t be recovered afterwards.'))
            dialog.add_response('cancel', _('Cancel'))
            dialog.add_response('delete', _('Delete'))
            dialog.set_response_appearance('delete', Adw.ResponseAppearance.DESTRUCTIVE)
            dialog.connect('response', lambda _d, response: response == 'delete' and self._delete_now(entry))
            dialog.present(self)
        else:
            self._delete_now(entry)
            self.toast(_('Moved to Recently Deleted'))

    def _delete_now(self, entry):
        if self._change(lambda: self.vault.delete(entry)):
            self.entry = None
            self.refresh()

    def _recover(self):
        entry = self.entry
        if self._change(lambda: self.vault.restore(entry)):
            self.toast(_('“{title}” is back').format(title=entry.title))
            self.refresh()

    def _empty_trash(self):
        dialog = Adw.AlertDialog(heading=_('Delete All for Good?'),
                                 body=_('The passwords in Recently Deleted can\'t be recovered afterwards.'))
        dialog.add_response('cancel', _('Cancel'))
        dialog.add_response('empty', _('Delete All'))
        dialog.set_response_appearance('empty', Adw.ResponseAppearance.DESTRUCTIVE)

        def answered(_dialog, response):
            if response == 'empty' and self._change(self.vault.empty_trash):
                self.category, self.entry = 'all', None
                self.refresh()
        dialog.connect('response', answered)
        dialog.present(self)

    # ---------- folders ----------

    def _ask_name(self, heading, name, callback):
        dialog = Adw.AlertDialog(heading=heading)
        entry = Gtk.Entry(text=name, activates_default=True)
        dialog.set_extra_child(entry)
        dialog.add_response('cancel', _('Cancel'))
        dialog.add_response('ok', _('OK'))
        dialog.set_default_response('ok')
        dialog.set_response_appearance('ok', Adw.ResponseAppearance.SUGGESTED)
        dialog.connect('response', lambda _d, response: response == 'ok' and entry.get_text().strip()
                       and callback(entry.get_text().strip()))
        dialog.present(self)

    def _new_folder(self):
        if self.vault is None:
            return

        def make(name):
            if self._change(lambda: setattr(self, 'folder', self.vault.add_folder(name))):
                self.category = 'folder'
                self.refresh()
        self._ask_name(_('New Folder'), '', make)

    def _rename_folder(self):
        if self.vault is None or self.category != 'folder':
            self.toast(_('Choose a folder first'))
            return
        folder = self.folder
        self._ask_name(_('Rename Folder'), folder.name,
                       lambda name: self._change(lambda: self.vault.rename_folder(folder, name)) and self.refresh())

    def _delete_folder(self):
        if self.vault is None or self.category != 'folder':
            self.toast(_('Choose a folder first'))
            return
        folder = self.folder
        dialog = Adw.AlertDialog(heading=_('Delete the Folder “{name}”?').format(name=folder.name),
                                 body=_('Its passwords move to Recently Deleted.'))
        dialog.add_response('cancel', _('Cancel'))
        dialog.add_response('delete', _('Delete'))
        dialog.set_response_appearance('delete', Adw.ResponseAppearance.DESTRUCTIVE)

        def answered(_dialog, response):
            if response == 'delete' and self._change(lambda: self.vault.delete_folder(folder)):
                self.category, self.folder, self.entry = 'all', None, None
                self.refresh()
        dialog.connect('response', answered)
        dialog.present(self)

    # ---------- the browsers let into the shown vault ----------

    def _show_browsers(self):
        """the browsers KeePassXC-Browser let into this vault (KeePassXC's associations), each to be sent away; how
        a browser is let in"""
        opened = self.vault
        if opened is None:
            return
        dialog = Adw.Dialog(title=_('Browsers'), content_width=460, content_height=480)
        page = Adw.PreferencesPage()
        intro = Adw.PreferencesGroup(description=_(
            'Firefox fills in the passwords of your unlocked vaults with the KeePassXC-Browser extension (Hoeen '
            'installs it): click its icon in the toolbar and then Connect, and allow it here. Passkeys: switch them '
            'on in its settings.'))
        page.add(intro)
        group = Adw.PreferencesGroup(title=_('Allowed in “{name}”').format(name=self._vault_name(self.current)))
        page.add(group)

        def fill():
            for row in list(rows):
                group.remove(row)
            rows.clear()
            data = opened.custom_data()
            names = sorted(key[len(browser.KEY_PREFIX):] for key in data if key.startswith(browser.KEY_PREFIX))
            if not names:
                row = Adw.ActionRow(title=_('No browser yet'))
                group.add(row)
                rows.append(row)
            for name in names:
                row = Adw.ActionRow(title=name, subtitle=_('Allowed {when}').format(
                    when=data.get(browser.CREATED_PREFIX + name, '')) if data.get(browser.CREATED_PREFIX + name)
                    else '')
                row.add_prefix(Gtk.Image(icon_name='web-browser-symbolic'))
                row.add_suffix(icon_button('user-trash-symbolic', _('No Longer Allow'),
                                           lambda name=name: remove(name)))
                group.add(row)
                rows.append(row)
        rows = []

        def remove(name):
            opened.set_custom_data(browser.KEY_PREFIX + name, None)
            opened.set_custom_data(browser.CREATED_PREFIX + name, None)
            if self._change(opened.save):
                fill()
        fill()
        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar())
        view.set_content(page)
        dialog.set_child(view)
        dialog.present(self)

    # ---------- changes, the clipboard, the codes, locking ----------

    def _change(self, change):
        """a change saved; when another program changed the file meanwhile, it is reloaded instead and the change
        asked for again"""
        try:
            change()
            return True
        except vault.ChangedElsewhere:
            try:
                self.vault.reload()
            except vault.NeedsChallenge:
                path = self.current
                self.vaults.pop(path, None)
                self.entry, self.editing = None, False
                self.show_locked(path)
                self.toast(_('Another program changed the vault: unlock it again with your YubiKey'))
                return False
            except Exception as error:
                self.toast(_('The vault couldn\'t be read again: {error}').format(error=error))
                self.lock()
                return False
            self.entry = None
            self.editing = False
            self.refresh()
            self.toast(_('Another program changed the vault: it was loaded anew. Please do it again.'))
        except OSError as error:
            self.toast(_('Not saved: {error}').format(error=error.strerror or error))
        return False

    def copy(self, text, message, secret=True):
        clipboard = self.get_clipboard()
        if secret:
            # marked as a secret (as KeePassXC marks them): clipboard histories (Hoeen's Super+V) don't keep it
            clipboard.set_content(Gdk.ContentProvider.new_union([
                Gdk.ContentProvider.new_for_value(text),
                Gdk.ContentProvider.new_for_bytes('x-kde-passwordManagerHint', GLib.Bytes.new(b'secret'))]))
        else:
            clipboard.set(text)
        if secret:
            self._copied = text
            GLib.timeout_add_seconds(CLEAR_AFTER, lambda: self._clear_clipboard(text) and False)
            message = _('{what}: it leaves the clipboard in {seconds} seconds').format(what=message,
                                                                                    seconds=CLEAR_AFTER)
        self.toast(message)

    def _clear_clipboard(self, text=None):
        if self._copied is None or (text is not None and text != self._copied):
            return
        clipboard = self.get_clipboard()
        if clipboard.is_local():
            clipboard.set_content(None)
        self._copied = None

    def _tick_codes(self):
        for label, ring, entry, _detail in self.code_labels:
            current = vault.code(entry)
            if current is None:
                continue
            now, left, period = current
            label.set_label(spaced(now))
            ring.set_fraction(left / period)

    def _tick(self):
        if self.vault is not None:
            self._tick_codes()
        if self.vaults and time.monotonic() - self._last_use > LOCK_AFTER:
            self.lock()
        return GLib.SOURCE_CONTINUE

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=text, timeout=4))


class BrowserUi:
    """what the browser service (browser.py) needs from the app: the unlocked vaults, and the user's answers, asked
    as a notification with buttons (the browser is in front), or in the window when that is in front"""

    UNLOCK_AGAIN = 20       # seconds before the browser's next "unlock" may notify again

    def __init__(self, app):
        self.app = app
        self.questions = {}  # id → (callback, choices, heading, body)
        self.serial = 0
        self.held = False
        self._unlock_asked = 0

    @property
    def window(self):
        return self.app.window()

    def vaults(self):
        return list(self.window.vaults.values())

    def vault(self):
        return self.window.vault

    def used(self):
        self.window._used()

    def generate(self):
        return self.window._generated()

    def lock(self):
        self.window.lock()

    def save(self, opened):
        try:
            opened.save()
            return True
        except (OSError, vault.ChangedElsewhere):
            return False

    def changed(self, opened):
        window = self.window
        if opened is window.vault and not window.editing and window.pages.get_visible_child_name() == 'main':
            window.refresh()

    def connected(self, count):
        """the browsers' proxies keep the app running, also without its window"""
        if count and not self.held:
            self.app.hold()
            self.held = True
        elif not count and self.held:
            self.held = False
            self.app.release()
            self.app.drop_hidden_window()

    def unlock(self):
        if self.window.get_visible():
            self.window.present()
            return
        if time.monotonic() - self._unlock_asked < self.UNLOCK_AGAIN:
            return
        self._unlock_asked = time.monotonic()
        notification = Gio.Notification.new(_('Unlock Passwords to Fill In'))
        notification.set_body(_('Your browser wants a password from a locked vault.'))
        notification.set_default_action('app.show')
        notification.add_button(_('Unlock'), 'app.show')
        self.app.send_notification('browser-unlock', notification)

    # ---------- asking ----------

    def ask(self, heading, body, choices, callback):
        """choices: [(label, value)]; callback(the chosen value, or None when declined)"""
        self.serial += 1
        key = str(self.serial)
        self.questions[key] = (callback, choices, heading, body)
        window = self.app.get_active_window()
        if window is not None and window.get_visible() and window.is_active():
            self._dialog(key)
            return
        notification = Gio.Notification.new(heading)
        notification.set_body(body)
        notification.set_priority(Gio.NotificationPriority.HIGH)
        # detailed action names (app.action::text) carry the question and the button
        notification.set_default_action(f'app.browser-answer::{key}:show')
        for index, (label, _value) in enumerate(choices[:3]):
            notification.add_button(label, f'app.browser-answer::{key}:{index}')
        self.app.send_notification('browser-' + key, notification)

    def answered(self, text):
        key, _sep, what = text.partition(':')
        if key not in self.questions:
            return
        if what == 'show':
            self._dialog(key)
            return
        self._answer(key, int(what) if what.isdigit() else None)

    def _answer(self, key, index):
        callback, choices, _heading, _body = self.questions.pop(key, (None, None, None, None))
        if callback is None:
            return
        self.app.withdraw_notification('browser-' + key)
        callback(choices[index][1] if index is not None and index < len(choices) else None)

    def _dialog(self, key):
        callback, choices, heading, body = self.questions[key]
        window = self.window
        window.present()
        dialog = Adw.AlertDialog(heading=heading, body=body)
        dialog.add_response('cancel', _('Cancel'))
        for index, (label, _value) in enumerate(choices):
            dialog.add_response(str(index), label)
        dialog.set_response_appearance('0', Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response('0')
        dialog.connect('response', lambda _d, response: self._answer(key, int(response) if response.isdigit()
                                                                       else None))
        dialog.present(window)

    def ask_association(self, opened, callback):
        taken = {key[len(browser.KEY_PREFIX):] for key in opened.custom_data() if key.startswith(browser.KEY_PREFIX)}
        name = next(f'{_("Browser")} {n}' if n > 1 else _('Browser') for n in range(1, 1000)
                    if (f'{_("Browser")} {n}' if n > 1 else _('Browser')) not in taken)
        self.ask(_('Let Your Browser Fill In Passwords?'),
                 _('KeePassXC-Browser asks for the passwords in “{vault}”. Allow it only if you just clicked Connect '
                   'in your browser.').format(vault=os.path.splitext(os.path.basename(opened.path))[0]),
                 [(_('Allow'), name)], callback)

    def ask_delete(self, entry, callback):
        self.ask(_('Delete “{title}”?').format(title=entry.title or _('Untitled')),
                 _('Your browser asks to delete it. It moves to Recently Deleted.'),
                 [(_('Delete'), True)], lambda value: callback(bool(value)))

    def ask_passkey_save(self, rp_id, username, callback):
        self.ask(_('Save a Passkey for {site}?').format(site=rp_id),
                 _('You sign in to {site} as “{user}” with it, without a password. It is kept in your vault.').format(
                     site=rp_id, user=username) if username else
                 _('You sign in to {site} with it, without a password. It is kept in your vault.').format(site=rp_id),
                 [(_('Save Passkey'), True)], lambda value: callback(bool(value)))

    def ask_passkey_use(self, rp_id, entries, callback):
        choices = [(vault.passkey(entry)[1] or entry.title or _('Untitled'), entry) for entry in entries]
        self.ask(_('Sign In to {site} with Your Passkey?').format(site=rp_id),
                 _('Choose the account.') if len(entries) > 1 else _('As “{user}”.').format(user=choices[0][0]),
                 choices if len(entries) > 1 else [(_('Sign In'), entries[0])], callback)


class PasswordsApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.HANDLES_OPEN | Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.add_main_option('background', 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             'Serve the browser without a window (its proxy starts it so)', None)
        self.ui = None
        self.browser = None

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, 'style.css'))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        # the key, which the icon themes have only as a keyhole
        Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(os.path.join(HERE, 'icons'))
        # the browser: KeePassXC-Browser through hoeen-passwords-proxy
        self.ui = BrowserUi(self)
        self.browser = browser.BrowserService(self.ui)
        try:
            self.browser.start()
        except GLib.Error as error:
            print(f'Passwords: no browser service: {error.message}', file=sys.stderr)
        answer = Gio.SimpleAction.new('browser-answer', GLib.VariantType.new('s'))
        answer.connect('activate', lambda _action, value: self.ui.answered(value.unpack()))
        self.add_action(answer)
        show = Gio.SimpleAction.new('show', None)
        show.connect('activate', lambda *_: self.window().present())
        self.add_action(show)

    def do_shutdown(self):
        if self.browser is not None:
            self.browser.stop()
        Adw.Application.do_shutdown(self)

    def window(self):
        """the window, made (not shown) when there is none: the unlocked vaults live in it"""
        return self.get_active_window() or PasswordsWindow(self)

    def connected(self):
        return self.ui is not None and self.ui.held

    def drop_hidden_window(self):
        """no browser any more: a window only kept for it goes (and with it the app)"""
        window = self.get_active_window()
        if window is not None and not window.get_visible() and not self.connected():
            window.lock()
            window.destroy()

    def vaults_changed(self, unlocked):
        if self.browser is not None:
            self.browser.broadcast('database-unlocked' if unlocked else 'database-locked')

    def do_command_line(self, command_line):
        options = command_line.get_options_dict().end().unpack()
        if options.get('background'):
            self.window()
            # the proxy connects within moments; else the app goes again
            GLib.timeout_add_seconds(30, lambda: self.drop_hidden_window() or GLib.SOURCE_REMOVE)
            return 0
        files = [command_line.create_file_for_arg(arg) for arg in command_line.get_arguments()[1:]]
        if files:
            self.open(files, '')
        else:
            self.activate()
        return 0

    def do_activate(self):
        self.window().present()

    def do_open(self, files, n_files, hint):
        window = self.window()
        window.present()
        path = files[0].get_path() if files else None
        if path:
            window.show_vault(path)


def main(argv=None):
    GLib.set_application_name(_('Passwords'))
    return PasswordsApp().run(argv or sys.argv)
