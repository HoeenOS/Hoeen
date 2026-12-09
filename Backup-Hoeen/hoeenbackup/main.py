"""Backup Hoeen: the home folder backed up every hour to a disk of your own, like macOS's Time Machine (engine.py
makes the backups). The window: the backup disk (chosen from the connected ones, erased for backups when it has a
file system backups can't be kept on), the last and next backup, Back Up Automatically, Back Up Now with its
progress, folders left out, and Restore Files: the backups by their time, each looked into folder by folder, items
put back where they were.

Backups run as a user service (hoeen-backup-now.service for Back Up Now, hoeen-backup.timer every hour), so they go
on when the window closes; the window follows them through the state file.

`hoeen-backup --run` makes a backup now, `--run --automatic` one when it is due (the timer's): run.py."""

import datetime
import json
import os
import sys
import time

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import engine  # noqa: E402
from .i18n import _  # noqa: E402

APP_ID = 'io.github.rettungsreifen.Backup'
HERE = os.path.dirname(os.path.abspath(__file__))
UDISKS = 'org.freedesktop.UDisks2'


def when(timestamp):
    """"Today, 14:05", "Yesterday, 13:05", "20.10.2026, 10:00" """
    moment = datetime.datetime.fromtimestamp(timestamp) if isinstance(timestamp, (int, float)) else timestamp
    today = datetime.date.today()
    clock = moment.strftime('%H:%M')
    if moment.date() == today:
        return _('Today, {time}').format(time=clock)
    if moment.date() == today - datetime.timedelta(days=1):
        return _('Yesterday, {time}').format(time=clock)
    return moment.strftime(_('%d.%m.%Y, %H:%M'))


def systemctl(*args):
    try:
        Gio.Subprocess.new(['systemctl', '--user', '--no-block'] + list(args), Gio.SubprocessFlags.NONE)
    except GLib.Error:
        pass


# ---------- choosing the disk ----------

class DiskDialog(Adw.Dialog):
    """the connected disks (not the system's), to choose one for backups; one with a file system backups can't be kept
    on is offered to be erased for it (ext4, "Hoeen Backup", owned by the user)"""

    def __init__(self, window):
        super().__init__(title=_('Choose a Backup Disk'), content_width=440)
        self.window = window
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=['boxed-list'])
        self.list.connect('row-activated', self._chosen)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=12, margin_bottom=24,
                      margin_start=18, margin_end=18)
        box.append(Gtk.Label(label=_('A disk only for backups is best: an external one, connected now and then or '
                                     'always.'), wrap=True, xalign=0, css_classes=['dim-label']))
        box.append(self.list)
        self.status = Gtk.Label(wrap=True, css_classes=['dim-label'], visible=False)
        box.append(self.status)
        view = Adw.ToolbarView(content=box)
        view.add_top_bar(Adw.HeaderBar())
        self.set_child(view)
        self.fill()

    def disks(self):
        """(device, name, size, file system kind, uuid) of the partitions of drives that aren't the system's"""
        try:
            out = Gio.Subprocess.new(['lsblk', '-J', '-b', '-o', 'PATH,LABEL,SIZE,FSTYPE,UUID,MOUNTPOINTS,TYPE,HOTPLUG,'
                                      'MODEL,PKNAME'], Gio.SubprocessFlags.STDOUT_PIPE)
            _ok, data, _err = out.communicate_utf8(None, None)
        except GLib.Error:
            return []
        found = []
        drives = json.loads(data or '{"blockdevices": []}')['blockdevices']
        system_disks = self.system_disks()

        def system(device):
            mounts = [m for m in (device.get('mountpoints') or []) if m]
            return any(m in ('/', '/boot', '/boot/efi', '/sysroot', '/var', '/usr') or m.startswith('/sysroot')
                       for m in mounts) or any(system(c) for c in device.get('children') or [])

        for drive in drives:
            if drive.get('type') != 'disk' or system(drive) or drive.get('path') in system_disks or \
                    (drive.get('path') or '').startswith('/dev/zram'):
                continue
            parts = [c for c in drive.get('children') or [] if c.get('type') == 'part'] or [drive]
            for part in parts:
                if part.get('fstype') in (None, 'swap', 'crypto_LUKS') and part is not drive:
                    continue
                name = part.get('label') or drive.get('model') or os.path.basename(part.get('path') or '')
                found.append((part['path'], name.strip(), int(part.get('size') or 0), part.get('fstype') or '',
                              part.get('uuid') or ''))
        return found

    @staticmethod
    def system_disks():
        """the disks the running system is on (where /, /sysroot, /boot, /var or the home folders come from): never
        offered, even where their mount points can't be seen"""
        disks = set()
        for target in ('/', '/sysroot', '/boot', '/boot/efi', '/var', '/usr', '/home', '/var/home'):
            try:
                out = Gio.Subprocess.new(['findmnt', '-no', 'SOURCE', target], Gio.SubprocessFlags.STDOUT_PIPE |
                                         Gio.SubprocessFlags.STDERR_SILENCE)
                source = (out.communicate_utf8(None, None)[1] or '').strip().split('[')[0]
                if not source.startswith('/dev/'):
                    continue
                parent = Gio.Subprocess.new(['lsblk', '-no', 'PKNAME', source], Gio.SubprocessFlags.STDOUT_PIPE |
                                            Gio.SubprocessFlags.STDERR_SILENCE)
                name = (parent.communicate_utf8(None, None)[1] or '').strip().splitlines()
                disks.add('/dev/' + name[0] if name and name[0] else source)
            except GLib.Error:
                continue
        return disks

    def fill(self):
        while row := self.list.get_row_at_index(0):
            self.list.remove(row)
        disks = self.disks()
        for device, name, size, kind, uuid in disks:
            row = Adw.ActionRow(title=GLib.markup_escape_text(name),
                                subtitle=f'{GLib.format_size(size)} · {kind or "—"}', activatable=True)
            row.add_prefix(Gtk.Image(icon_name='drive-harddisk-usb-symbolic'))
            row.add_suffix(Gtk.Image(icon_name='go-next-symbolic'))
            row.disk = (device, name, size, kind, uuid)
            self.list.append(row)
        self.list.set_visible(bool(disks))
        self.status.set_label(_('No disk found. Connect one.'))
        self.status.set_visible(not disks)

    def _chosen(self, _list, row):
        device, name, _size, kind, uuid = row.disk
        if kind in engine.SUITABLE and uuid:
            self._use(device, name, uuid)
            return
        ask = Adw.AlertDialog(heading=_('Erase “{name}” for Backups?').format(name=name),
                              body=_('“{name}” has a file system backups can\'t be kept on ({kind}). Erasing it makes '
                                     'it a backup disk: everything on it is deleted for good.')
                              .format(name=name, kind=kind or '—'))
        ask.add_response('cancel', _('Cancel'))
        ask.add_response('erase', _('Erase'))
        ask.set_response_appearance('erase', Adw.ResponseAppearance.DESTRUCTIVE)
        ask.set_close_response('cancel')
        ask.connect('response', lambda _d, r: r == 'erase' and self._erase(device))
        ask.present(self)

    def _use(self, device, name, uuid):
        settings = engine.config()
        settings['disk'] = {'uuid': uuid, 'name': name}
        engine.save_config(settings)
        if engine.mount_point(device) is None:
            try:
                Gio.Subprocess.new(['udisksctl', 'mount', '-b', device], Gio.SubprocessFlags.STDOUT_SILENCE)
            except GLib.Error:
                pass
        self.close()
        self.window.refresh()

    def _erase(self, device):
        """through UDisks2: unmounted, made ext4 "Hoeen Backup" (the user owning it), mounted"""
        self.status.set_label(_('Erasing…'))
        self.status.set_visible(True)
        self.list.set_sensitive(False)
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)

        def failed(error):
            self.list.set_sensitive(True)
            self.status.set_label(_('The disk could not be erased: {error}').format(error=error))

        def call(path, interface, method, args, done, timeout=-1):
            def finished(bus, result):
                try:
                    done(bus.call_finish(result))
                except GLib.Error as error:
                    Gio.DBusError.strip_remote_error(error)
                    failed(error.message)
            bus.call(UDISKS, path, interface, method, args, None, Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION,
                     timeout, None, finished)

        def resolved(reply):
            paths = reply.unpack()[0]
            if not paths:
                failed(device)
                return
            block = paths[0]
            options = {'label': GLib.Variant('s', 'Hoeen Backup'), 'take-ownership': GLib.Variant('b', True),
                       'update-partition-type': GLib.Variant('b', True), 'tear-down': GLib.Variant('b', True)}

            def formatted(_reply):
                def mounted(_reply):
                    uuid = ''
                    for _attempt in range(20):
                        try:
                            out = Gio.Subprocess.new(['lsblk', '-no', 'UUID', device],
                                                     Gio.SubprocessFlags.STDOUT_PIPE)
                            uuid = (out.communicate_utf8(None, None)[1] or '').strip()
                        except GLib.Error:
                            pass
                        if uuid:
                            break
                        time.sleep(0.25)
                    if not uuid:
                        failed(device)
                        return
                    self._use(device, 'Hoeen Backup', uuid)
                call(block, 'org.freedesktop.UDisks2.Filesystem', 'Mount', GLib.Variant('(a{sv})', ({},)), mounted)
            call(block, 'org.freedesktop.UDisks2.Block', 'Format', GLib.Variant('(sa{sv})', ('ext4', options)),
                 formatted, 10 * 60 * 1000)

        def unmounted(_reply=None):
            call('/org/freedesktop/UDisks2/Manager', 'org.freedesktop.UDisks2.Manager', 'ResolveDevice',
                 GLib.Variant('(a{sv}a{sv})', ({'path': GLib.Variant('s', device)}, {})), resolved)

        if engine.mount_point(device) is None:
            unmounted()
        else:
            try:
                done = Gio.Subprocess.new(['udisksctl', 'unmount', '-b', device], Gio.SubprocessFlags.STDOUT_SILENCE)
                done.wait_async(None, lambda *_: unmounted())
            except GLib.Error as error:
                failed(error.message)


# ---------- restoring ----------

class RestorePage(Adw.NavigationPage):
    """the backups by their time at the side; the chosen one looked into folder by folder (it starts in the home
    folder, as it was then); the chosen items put back where they were"""

    def __init__(self, window):
        super().__init__(title=_('Restore'), tag='restore')
        self.window = window
        self.folder = None      # the machine's folder on the disk
        self.backup = None      # the chosen backup's path
        self.relative = ''      # where in it we are

        self.backups_list = Gtk.ListBox(css_classes=['navigation-sidebar'])
        self.backups_list.connect('row-selected', self._backup_chosen)
        sidebar = Adw.ToolbarView(content=Gtk.ScrolledWindow(child=self.backups_list, vexpand=True))
        sidebar.add_top_bar(Adw.HeaderBar(show_title=False))

        self.files = Gtk.ListBox(selection_mode=Gtk.SelectionMode.MULTIPLE, css_classes=['boxed-list'],
                                 activate_on_single_click=False)
        self.files.connect('row-activated', self._file_activated)
        self.files.connect('selected-rows-changed', lambda *_: self._buttons())
        self.empty = Adw.StatusPage(icon_name='folder-symbolic', css_classes=['compact'])
        self.stack = Gtk.Stack()
        self.stack.add_named(Gtk.ScrolledWindow(child=Adw.Clamp(child=self.files, maximum_size=800, margin_top=12,
                                                                margin_bottom=12, margin_start=12, margin_end=12),
                                                vexpand=True), 'files')
        self.stack.add_named(self.empty, 'empty')
        header = Adw.HeaderBar()
        self.up = Gtk.Button(icon_name='go-up-symbolic', tooltip_text=_('Up'))
        self.up.connect('clicked', lambda *_: self._go(os.path.dirname(self.relative)))
        header.pack_start(self.up)
        self.title = Adw.WindowTitle(title=_('Restore'))
        header.set_title_widget(self.title)
        self.show = Gtk.Button(icon_name='folder-open-symbolic', tooltip_text=_('Show in Files'))
        self.show.connect('clicked', lambda *_: self._show_in_files())
        self.restore = Gtk.Button(label=_('Restore'), css_classes=['suggested-action'])
        self.restore.connect('clicked', lambda *_: self._restore())
        header.pack_end(self.restore)
        header.pack_end(self.show)
        content = Adw.ToolbarView(content=self.stack)
        content.add_top_bar(header)

        split = Adw.NavigationSplitView(sidebar=Adw.NavigationPage(title=_('Backups'), child=sidebar),
                                        content=Adw.NavigationPage(title=_('Restore'), child=content),
                                        min_sidebar_width=220, max_sidebar_width=280)
        self.set_child(split)
        self.connect('showing', lambda *_: self.fill())

    def fill(self):
        while row := self.backups_list.get_row_at_index(0):
            self.backups_list.remove(row)
        point = engine.disk_path(engine.config()['disk'])
        self.folder = engine.machine_folder(point) if point else None
        found = list(reversed(engine.backups(self.folder))) if self.folder else []
        labels = [when(moment) for moment, _path in found]
        for (moment, path), label in zip(found, labels):
            if labels.count(label) > 1:  # two in the same minute: their seconds tell them apart
                label += moment.strftime(':%S')
            row = Gtk.ListBoxRow()
            row.set_child(Gtk.Label(label=label, xalign=0, margin_top=6, margin_bottom=6, margin_start=6))
            row.path = path
            self.backups_list.append(row)
        if found:
            self.backups_list.select_row(self.backups_list.get_row_at_index(0))
        else:
            self.backup = None
            self.empty.set_title(_('No Backups Yet') if point else _('The backup disk is not connected'))
            self.empty.set_description('')
            self.stack.set_visible_child_name('empty')
            self._buttons()

    def _backup_chosen(self, _list, row):
        if row is None:
            return
        self.backup = row.path
        self._go(self.relative if os.path.isdir(os.path.join(self.backup, self.relative)) else '')

    def _go(self, relative):
        self.relative = relative.strip('/')
        while row := self.files.get_row_at_index(0):
            self.files.remove(row)
        here = os.path.join(self.backup, self.relative)
        try:
            names = sorted(os.listdir(here), key=lambda n: (not os.path.isdir(os.path.join(here, n)), n.lower()))
        except OSError:
            names = []
        names = [n for n in names if not n.startswith('.')]
        for name in names:
            path = os.path.join(here, name)
            folder = os.path.isdir(path) and not os.path.islink(path)
            row = Adw.ActionRow(title=GLib.markup_escape_text(name), activatable=True)
            row.add_prefix(Gtk.Image(icon_name='folder-symbolic' if folder else 'text-x-generic-symbolic'))
            if folder:
                row.add_suffix(Gtk.Image(icon_name='go-next-symbolic'))
            else:
                try:
                    row.set_subtitle(GLib.format_size(os.lstat(path).st_size))
                except OSError:
                    pass
            row.path = path
            row.folder = folder
            self.files.append(row)
        self.title.set_title(os.path.basename(self.relative) or _('Home'))
        self.title.set_subtitle(when(datetime.datetime.strptime(os.path.basename(self.backup), engine.STAMP)))
        self.empty.set_title(_('Empty folder'))
        self.stack.set_visible_child_name('files' if names else 'empty')
        self._buttons()

    def _buttons(self):
        self.up.set_sensitive(bool(self.backup and self.relative))
        self.show.set_sensitive(self.backup is not None)
        self.restore.set_sensitive(bool(self.files.get_selected_rows()))

    def _file_activated(self, _list, row):
        if row.folder:
            self._go(os.path.join(self.relative, os.path.basename(row.path)))

    def _show_in_files(self):
        if self.backup:
            Gtk.FileLauncher.new(Gio.File.new_for_path(os.path.join(self.backup, self.relative))).launch(
                self.window, None, None)

    def _restore(self):
        rows = self.files.get_selected_rows()
        restored = []
        try:
            for row in rows:
                restored.append(engine.restore(row.path))
        except (OSError, ValueError) as error:
            self.window.toast(_('Not restored: {error}').format(error=getattr(error, 'strerror', None) or error))
            return
        if len(restored) == 1:
            home = GLib.get_home_dir()
            where = '~' + restored[0][len(home):] if restored[0].startswith(home) else restored[0]
            self.window.toast(_('Restored to {where}').format(where=where))
        else:
            self.window.toast(_('{count} items restored').format(count=len(restored)))
        self.files.unselect_all()


# ---------- the window ----------

class BackupWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=_('Backup'), default_width=640, default_height=760)
        self.toasts = Adw.ToastOverlay()
        self.navigation = Adw.NavigationView()
        self.toasts.set_child(self.navigation)
        self.set_content(self.toasts)
        self.navigation.add(self._main_page())
        self.restore_page = RestorePage(self)
        self.navigation.add(self.restore_page)
        self.monitor = Gio.File.new_for_path(engine.STATE).monitor_file(Gio.FileMonitorFlags.NONE, None)
        self.monitor.connect('changed', lambda *_: self.refresh())
        GLib.timeout_add_seconds(5, lambda: self.refresh() or True)
        self.refresh()

    def _main_page(self):
        page = Adw.PreferencesPage()
        intro = Adw.PreferencesGroup()
        top = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        top.append(Gtk.Image(icon_name='deja-dup', pixel_size=96))
        top.append(Gtk.Label(label=_('Backup'), css_classes=['title-1']))
        top.append(Gtk.Label(label=_('Your files, backed up every hour to a disk of your own: each backup can be '
                                     'looked into and restored, as with Time Machine.'),
                             wrap=True, justify=Gtk.Justification.CENTER, css_classes=['dim-label']))
        intro.add(top)
        page.add(intro)

        disk = Adw.PreferencesGroup(title=_('Backup Disk'))
        self.disk_row = Adw.ActionRow(css_classes=['property'])
        self.disk_row.add_prefix(Gtk.Image(icon_name='drive-harddisk-usb-symbolic'))
        self.disk_button = Gtk.Button(valign=Gtk.Align.CENTER)
        self.disk_button.connect('clicked', lambda *_: DiskDialog(self).present(self))
        self.disk_row.add_suffix(self.disk_button)
        disk.add(self.disk_row)
        self.last_row = Adw.ActionRow(title=_('Last Backup'), css_classes=['property'])
        self.next_row = Adw.ActionRow(title=_('Next Backup'), css_classes=['property'])
        disk.add(self.last_row)
        disk.add(self.next_row)
        self.automatic = Adw.SwitchRow(title=_('Back Up Automatically'),
                                       subtitle=_('Every hour, while the backup disk is connected'))
        self.automatic.connect('notify::active', lambda *_: self._automatic_changed())
        disk.add(self.automatic)
        page.add(disk)

        actions = Adw.PreferencesGroup()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.error = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, css_classes=['error'], visible=False)
        self.progress = Gtk.ProgressBar(visible=False, show_text=True)
        self.now_button = Gtk.Button(halign=Gtk.Align.CENTER, css_classes=['pill', 'suggested-action'])
        self.now_button.connect('clicked', lambda *_: self._now_clicked())
        for widget in (self.error, self.progress, self.now_button):
            box.append(widget)
        actions.add(box)
        page.add(actions)

        restore = Adw.PreferencesGroup(title=_('Restore'))
        self.restore_row = Adw.ActionRow(title=_('Restore Files…'), subtitle=_('Look into a backup and bring files '
                                                                              'back'), activatable=True)
        self.restore_row.add_prefix(Gtk.Image(icon_name='document-open-recent-symbolic'))
        self.restore_row.add_suffix(Gtk.Image(icon_name='go-next-symbolic'))
        self.restore_row.connect('activated', lambda *_: self.navigation.push_by_tag('restore'))
        restore.add(self.restore_row)
        page.add(restore)

        self.left_out = Adw.PreferencesGroup(title=_('Left Out'), description=_(
            'Caches, the trash, apps from the app store and games from Steam are always left out: they can be had '
            'again.'))
        add = Gtk.Button(label=_('Add Folder…'), css_classes=['flat'])
        add.connect('clicked', lambda *_: self._leave_out())
        self.left_out.set_header_suffix(add)
        self.left_out_rows = []
        page.add(self.left_out)

        view = Adw.ToolbarView(content=page)
        view.add_top_bar(Adw.HeaderBar())
        return Adw.NavigationPage(title=_('Backup'), child=view, tag='main')

    # ---------- what is shown ----------

    def refresh(self):
        settings = engine.config()
        status = engine.state()
        disk = settings['disk']
        point = engine.disk_path(disk, mount=False)
        busy = engine.running()

        if disk:
            self.disk_row.set_title(GLib.markup_escape_text(disk.get('name') or ''))
            if point:
                free = os.statvfs(point)
                self.disk_row.set_subtitle(_('{free} free').format(free=GLib.format_size(free.f_bavail
                                                                                          * free.f_frsize)))
            else:
                self.disk_row.set_subtitle(_('Not connected'))
            self.disk_button.set_label(_('Change…'))
        else:
            self.disk_row.set_title(_('No backup disk chosen'))
            self.disk_row.set_subtitle('')
            self.disk_button.set_label(_('Choose Disk…'))
        self.disk_button.set_sensitive(not busy)

        last = status.get('last')
        self.last_row.set_subtitle(when(last) if last else _('Never'))
        if not settings['automatic']:
            upcoming = _('Off')
        elif not point:
            upcoming = _('When the backup disk is connected')
        else:
            due = (last or 0) + engine.INTERVAL - time.time()
            upcoming = _('In {minutes} minutes').format(minutes=int(due // 60)) if due > 90 else _('Soon')
        self.next_row.set_subtitle(upcoming)
        self._showing = True
        self.automatic.set_active(settings['automatic'])
        self._showing = False

        if busy:
            fraction = float(status.get('progress') or 0)
            self.progress.set_visible(True)
            self.progress.set_fraction(fraction)
            self.progress.set_text(_('Backing Up… {percent} %').format(percent=int(fraction * 100)))
            self.now_button.set_label(_('Stop'))
            self.now_button.remove_css_class('suggested-action')
        else:
            self.progress.set_visible(False)
            self.now_button.set_label(_('Back Up Now'))
            self.now_button.add_css_class('suggested-action')
        self.now_button.set_sensitive(busy or point is not None)
        error = status.get('error') if not busy else None
        if error:
            self.error.set_label(_('The last backup failed: {error}').format(error=_(error)))
        elif status.get('incomplete') and not busy:
            self.error.set_label(_('Some files could not be read and are missing in the last backup.'))
        self.error.set_visible(bool(error) or (bool(status.get('incomplete')) and not busy))
        self.restore_row.set_sensitive(disk is not None)
        self._fill_left_out(settings)

    def _fill_left_out(self, settings):
        for row in self.left_out_rows:
            self.left_out.remove(row)
        self.left_out_rows = []
        home = GLib.get_home_dir()
        for path in settings['excluded']:
            row = Adw.ActionRow(title=GLib.markup_escape_text(os.path.basename(path)),
                                subtitle=GLib.markup_escape_text('~' + path[len(home):] if path.startswith(home)
                                                                 else path))
            row.add_prefix(Gtk.Image(icon_name='folder-symbolic'))
            back = Gtk.Button(icon_name='list-remove-symbolic', tooltip_text=_('Back In'), valign=Gtk.Align.CENTER,
                              css_classes=['flat'])
            back.connect('clicked', lambda _b, p=path: self._back_in(p))
            row.add_suffix(back)
            self.left_out.add(row)
            self.left_out_rows.append(row)
        if not self.left_out_rows:
            row = Adw.ActionRow(title=_('Nothing left out'), css_classes=['dim-label'])
            self.left_out.add(row)
            self.left_out_rows.append(row)

    # ---------- what is asked ----------

    def _automatic_changed(self):
        if getattr(self, '_showing', False):
            return
        settings = engine.config()
        settings['automatic'] = self.automatic.get_active()
        engine.save_config(settings)
        self.refresh()

    def _now_clicked(self):
        if engine.running():
            systemctl('stop', 'hoeen-backup-now.service', 'hoeen-backup.service')
        else:
            systemctl('start', 'hoeen-backup-now.service')
        GLib.timeout_add(700, lambda: self.refresh() and False)

    def _leave_out(self):
        dialog = Gtk.FileDialog(title=_('Leave Out a Folder'), accept_label=_('Leave Out'),
                                initial_folder=Gio.File.new_for_path(GLib.get_home_dir()))

        def chosen(dialog, result):
            try:
                folder = dialog.select_folder_finish(result)
            except GLib.Error:
                return
            settings = engine.config()
            if folder.get_path() and folder.get_path() not in settings['excluded']:
                settings['excluded'].append(folder.get_path())
                engine.save_config(settings)
            self.refresh()
        dialog.select_folder(self, None, chosen)

    def _back_in(self, path):
        settings = engine.config()
        settings['excluded'] = [p for p in settings['excluded'] if p != path]
        engine.save_config(settings)
        self.refresh()

    def toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=4))


class BackupApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, 'style.css'))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

    def do_activate(self):
        (self.get_active_window() or BackupWindow(self)).present()


def main(argv=None):
    argv = argv or sys.argv
    GLib.set_application_name(_('Backup'))
    return BackupApp().run(argv)
