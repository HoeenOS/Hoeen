"""guard.py's window: before a password vault goes (to the trash or for good), it asks twice whether it is to go, and
then, when Passwords' setting says so, for each vault's password (with its key file or YubiKey, as remembered for it);
only a vault that opens with what is typed may go."""

import os
import sys
import threading

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import vault, yubikey  # noqa: E402
from .guard import NO  # noqa: E402
from .i18n import _  # noqa: E402
from .main import APP_ID, HERE, KeyChoice, load_settings, pill  # noqa: E402


def where(path):
    """its folder, the home folder as ~ (one in the trash: the Trash)"""
    folder = GLib.filename_display_name(os.path.dirname(path))
    if folder.endswith('/Trash/files') or '/.Trash-' in folder:
        return _('in the Trash')
    home = GLib.filename_display_name(GLib.get_home_dir())
    return '~' + folder[len(home):] if folder == home or folder.startswith(home + '/') else folder


class GuardWindow(Adw.ApplicationWindow):
    def __init__(self, app, vaults, kind, password):
        super().__init__(application=app, title=_('Password Vault'), default_width=500, default_height=620)
        self.app = app
        self.vaults = vaults            # [(vault, the path given that holds it)]
        self.kind = kind                # trash or delete
        self.password = password        # each vault's password asked for
        self.index = 0                  # the vault whose password is asked for
        self.keys = load_settings().get('keys', {})
        self.busy = False
        count = len(vaults)
        name = os.path.basename(vaults[0][0])
        go = _('Move to Trash') if kind == 'trash' else _('Delete')

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT)
        view = Adw.ToolbarView(content=self.stack)
        view.add_top_bar(Adw.HeaderBar(show_title=False))
        self.toasts = Adw.ToastOverlay(child=view)
        self.set_content(self.toasts)

        # first: it is a vault, which takes its passwords with it
        if count == 1:
            title = _('“{name}” Is a Password Vault').format(name=name)
            text = (_('Moving it to the Trash takes the passwords in it with it.') if kind == 'trash' else
                    _('Deleting it deletes the passwords in it for good.'))
        else:
            title = _('{count} Password Vaults').format(count=count)
            text = (_('Moving them to the Trash takes the passwords in them with them.') if kind == 'trash' else
                    _('Deleting them deletes the passwords in them for good.'))
        listing = Adw.PreferencesGroup()
        for path, given in vaults:
            inside = given != path
            row = Adw.ActionRow(title=GLib.markup_escape_text(os.path.basename(path)),
                                subtitle=GLib.markup_escape_text(
                                    _('in “{folder}”, which goes too').format(folder=os.path.basename(given))
                                    if inside else where(path)))
            row.add_prefix(Gtk.Image(icon_name='passwords-vault-symbolic'))
            listing.add(row)
        self.first = self._page('dialog-warning-symbolic', title, text, listing, _('Continue'),
                                lambda: self._show('second', self.second.cancel_button))
        self.stack.add_named(self.first, 'first')

        # second: really?
        if count == 1:
            title = (_('Really Move “{name}” to the Trash?') if kind == 'trash' else
                     _('Really Delete “{name}”?')).format(name=name)
        else:
            title = (_('Really Move the {count} Vaults to the Trash?') if kind == 'trash' else
                     _('Really Delete the {count} Vaults?')).format(count=count)
        text = (_('Asked a second time, so that no vault goes by mistake. From the Trash it can still be put back.')
                if kind == 'trash' else
                _('Asked a second time, so that no vault goes by mistake. This cannot be undone.'))
        self.second = self._page('user-trash-symbolic' if kind == 'trash' else 'edit-delete-symbolic',
                                 title, text, None, go, self._confirmed)
        self.stack.add_named(self.second, 'second')

        # then the password, for one vault after the other
        group = Adw.PreferencesGroup()
        self.entry = Adw.PasswordEntryRow(title=_('Password'))
        self.entry.connect('entry-activated', lambda *_: self._check())
        self.entry.connect('changed', lambda *_: self.entry.remove_css_class('error'))
        group.add(self.entry)
        self.key_choice = KeyChoice(self)
        self.more = Adw.ExpanderRow(title=_('Key File and YubiKey'))
        for row in self.key_choice.rows:
            self.more.add_row(row)
        group.add(self.more)
        self.password_page = self._page('dialog-password', '', '', group, go, self._check)
        self.stack.add_named(self.password_page, 'password')

        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', lambda _c, keyval, _code, _state: keyval == Gdk.KEY_Escape and self.close())
        self.add_controller(keys)

    def _page(self, icon, title, text, extra, go, callback):
        page = Adw.StatusPage(icon_name=icon, title=title, description=text)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        if extra is not None:
            box.append(extra)
        buttons = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER, homogeneous=True)
        cancel = pill(_('Cancel'), callback=self.close)
        button = pill(go, callback=callback)
        button.add_css_class('destructive-action')
        buttons.append(cancel)
        buttons.append(button)
        box.append(buttons)
        page.set_child(Adw.Clamp(child=box, maximum_size=400))
        page.go_button = button
        page.cancel_button = cancel
        return page

    def _show(self, name, focus):
        """a page, and the keyboard on its Cancel (so Enter doesn't send a vault away by mistake) or its field: set
        when it has slid in, as the button just pressed on the page before would keep it"""
        self.set_focus(None)
        self.stack.set_visible_child_name(name)
        GLib.timeout_add(self.stack.get_transition_duration() + 50, lambda: focus.grab_focus() and False)

    def start(self):
        self.present()
        self._show('first', self.first.cancel_button)

    def _confirmed(self):
        if self.password:
            self._ask_password()
        else:
            self.answer(0)

    def _ask_password(self):
        path = self.vaults[self.index][0]
        self.password_page.set_title(_('The Password of “{name}”').format(name=os.path.basename(path)))
        count = len(self.vaults)
        text = _('Passwords asks for a vault\'s password before it goes (its setting).')
        if count > 1:
            text += '\n' + _('Vault {number} of {count}').format(number=self.index + 1, count=count)
        self.password_page.set_description(text)
        self.entry.set_text('')
        self.entry.remove_css_class('error')
        keys = self.keys.get(path, {})
        self.key_choice.set(keys.get('keyfile'), keys.get('yubikey'))
        self.more.set_expanded(self.key_choice.used)
        self._show('password', self.entry)

    def _check(self):
        if self.busy:
            return
        path = self.vaults[self.index][0]
        password, keyfile = self.entry.get_text(), self.key_choice.keyfile
        challenge = self.key_choice.challenger(self.touch)
        self.busy = True
        self.password_page.go_button.set_sensitive(False)

        def run():
            try:
                result = vault.Vault(path, password, keyfile, challenge)
            except Exception as error:
                result = error
            GLib.idle_add(done, result)

        def done(result):
            self.busy = False
            self.password_page.go_button.set_sensitive(True)
            if isinstance(result, vault.WrongPassword):
                self.entry.add_css_class('error')
                self.toast(_('Wrong password, key file or YubiKey') if keyfile or self.key_choice.yubikey
                           else _('Wrong password'))
            elif isinstance(result, yubikey.YubiKeyError):
                self.toast(_('The YubiKey didn\'t answer: {error}').format(error=result))
            elif isinstance(result, Exception):
                self.toast(_('The vault couldn\'t be opened: {error}').format(error=result))
            elif self.index + 1 < len(self.vaults):
                self.index += 1
                self._ask_password()
            else:
                self.answer(0)
            return GLib.SOURCE_REMOVE
        threading.Thread(target=run, daemon=True).start()

    def touch(self):
        GLib.idle_add(lambda: self.toast(_('Touch your YubiKey')) and False)

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=4))

    def answer(self, status):
        self.app.answer = status
        self.close()


class GuardApp(Adw.Application):
    def __init__(self, vaults, kind, password):
        super().__init__(application_id=APP_ID + '.Guard', flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.vaults = vaults
        self.kind = kind
        self.password = password
        self.answer = NO

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, 'style.css'))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(os.path.join(HERE, 'icons'))

    def do_activate(self):
        GuardWindow(self, self.vaults, self.kind, self.password).start()


def ask(vaults, kind, password):
    GLib.set_application_name(_('Passwords'))
    app = GuardApp(vaults, kind, password)
    app.run([sys.argv[0]])
    return app.answer
