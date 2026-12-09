"""Disk Utility Hoeen: drives and volumes like macOS's Disk Utility, in the MacTahoe look.

The sidebar lists the drives (Internal, External, Disk Images) with their volumes beneath. A drive's page: its name,
model and size, a bar of its volumes and free space, and a table (connection, partition map, health, temperature...);
a volume's page: a bar of used and free space and its mount point, type, UUID... The toolbar: First Aid (check and
repair), Erase (a volume, or the whole drive with a new partition map), Mount or Unmount, Eject; the menu: Rename,
Unlock or Lock (LUKS), Show in Files, Create Image (a copy of a drive or volume into a file) and Restore Image (an
image, say Hoeen's ISO, onto a drive).

Everything goes through UDisks (which asks for the password through polkit where needed). The drive Hoeen runs from
cannot be erased or overwritten."""

import os
import sys
import threading

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('UDisks', '2.0')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, UDisks  # noqa: E402

APP_ID = 'io.github.rettungsreifen.DiskUtility'
HERE = os.path.dirname(os.path.abspath(__file__))
COLORS = ['#0a84ff', '#30d158', '#ff9f0a', '#bf5af2', '#ff375f', '#64d2ff', '#ffd60a', '#ac8e68']
SYSTEM_MOUNTS = ('/', '/boot', '/boot/efi', '/efi', '/home', '/usr', '/var')
# UDisks type, name, what it is for, longest label
FORMATS = [
    ('exfat', 'ExFAT', 'For Linux, Windows and Mac; files of any size', 15),
    ('vfat', 'FAT32', 'For almost everything, files up to 4 GB', 11),
    ('ext4', 'Linux (Ext4)', 'For Linux only', 16),
    ('btrfs', 'Linux (Btrfs)', 'For Linux only, with snapshots', 255),
    ('ntfs', 'NTFS', 'For Windows', 32),
]
SCHEMES = [('gpt', 'GUID Partition Map'), ('dos', 'Master Boot Record')]
CHUNK = 4 * 1024 * 1024


def no_options():
    return GLib.Variant('a{sv}', {})


def options(**values):
    return GLib.Variant('a{sv}', {key.replace('_', '-'): GLib.Variant('b' if isinstance(value, bool) else 's', value)
                                  for key, value in values.items()})


def owned(fs_type):
    """a Linux file system made to belong to the user who erased it (else only root could write on it; FAT, exFAT and
    NTFS have no owners: udisks mounts them as the user's)"""
    return {'take_ownership': True} if fs_type in ('ext4', 'btrfs', 'xfs', 'f2fs') else {}


def message(error):
    Gio.DBusError.strip_remote_error(error)
    return error.message


class Volume:
    """a partition, or a drive's whole block when it has no partition map; unlocked LUKS shows what is inside"""

    def __init__(self, client, disk, obj, color):
        self.client = client
        self.disk = disk
        self.obj = obj
        self.path = obj.get_object_path()
        self.color = color
        self.block = obj.get_block()
        self.partition = obj.get_partition()
        self.encrypted = obj.get_encrypted()
        self.inner = None
        if self.encrypted:
            clear = client.get_cleartext_block(self.block)
            self.inner = client.get_object(clear.get_object_path()) if clear else None
        target = self.inner or obj
        self.fs = target.get_filesystem()
        self.fs_block = target.get_block()
        self.swap = target.get_swapspace()
        self.offset = self.partition.props.offset if self.partition else 0
        self.size = self.partition.props.size if self.partition else self.block.props.size

    @property
    def mount_points(self):
        return list(self.fs.props.mount_points) if self.fs else []

    @property
    def system(self):
        """in use by the running system: mounted at /, /boot..., or active swap"""
        return any(m in SYSTEM_MOUNTS for m in self.mount_points) or bool(self.swap and self.swap.props.active)

    @property
    def locked(self):
        return bool(self.encrypted and not self.inner)

    @property
    def name(self):
        label = self.fs_block.props.id_label if self.fs_block else ''
        if label:
            return label
        if self.partition and self.partition.props.name:
            return self.partition.props.name
        if self.mount_points == ['/']:
            return 'System'
        if self.partition:
            table = self.client.get_partition_table(self.partition)
            kind = self.client.get_partition_type_for_display(table.props.type, self.partition.props.type)
            if kind and kind not in ('Linux Filesystem', 'Basic Data', 'Microsoft Basic Data'):
                return kind
        return 'Untitled'

    def kind(self):
        block = self.fs_block or self.block
        if self.locked:
            text = 'Encrypted (locked)'
        elif block.props.id_usage:
            text = self.client.get_id_for_display(block.props.id_usage, block.props.id_type, block.props.id_version,
                                                  False)
            if self.inner:
                text = f'{text}, encrypted'
        else:
            text = 'Unknown'
        return text

    def usage(self):
        """(used, free) of the mounted filesystem, or None"""
        for mount in self.mount_points:
            try:
                info = os.statvfs(mount)
            except OSError:
                continue
            total = info.f_blocks * info.f_frsize
            free = info.f_bavail * info.f_frsize
            return total - free, free
        return None

    def icon(self):
        if self.locked or self.inner:
            return 'changes-prevent-symbolic' if self.locked else 'changes-allow-symbolic'
        if self.mount_points == ['/']:
            return 'drive-harddisk-system-symbolic'
        return 'drive-harddisk-symbolic' if not self.disk.external else 'media-removable-symbolic'


class Disk:
    """a drive (or a loop device: a disk image) and its volumes"""

    def __init__(self, client, obj):
        self.client = client
        self.obj = obj
        self.drive = obj.get_drive()
        self.loop = None
        if self.drive:
            self.block = client.get_block_for_drive(self.drive, False)
        else:
            self.block = obj.get_block()
            self.loop = obj.get_loop()
        self.block_obj = client.get_object(self.block.get_object_path()) if self.block else None
        self.path = obj.get_object_path()
        info = client.get_object_info(obj)
        self.name = info.get_name() or (self.block.props.device if self.block else '')
        self.description = info.get_description() or ''
        icon = info.get_icon_symbolic()
        names = icon.get_names() if isinstance(icon, Gio.ThemedIcon) else []
        self.icon = names[0] if names else 'drive-harddisk-symbolic'
        self.size = self.block.props.size if self.block else 0
        self.table = self.block_obj.get_partition_table() if self.block_obj else None
        bus = self.drive.props.connection_bus if self.drive else ''
        self.external = bool(self.drive and (self.drive.props.removable or bus in ('usb', 'sdio', 'ieee1394')))
        self.section = 'Disk Images' if self.loop else 'External' if self.external else 'Internal'
        self.volumes = []
        if not self.block_obj:
            return
        if self.table:
            parts = [p for p in client.get_partitions(self.table) if not p.props.is_container]
            parts.sort(key=lambda p: p.props.offset)
            for index, part in enumerate(parts):
                self.volumes.append(Volume(client, self, client.get_object(part.get_object_path()),
                                           COLORS[index % len(COLORS)]))
        elif self.block.props.id_usage:
            self.volumes.append(Volume(client, self, self.block_obj, COLORS[0]))

    @property
    def system(self):
        return any(v.system for v in self.volumes)

    def connection(self):
        if self.loop:
            return 'Disk Image'
        if self.obj.get_nvme_controller():
            return 'NVMe'
        bus = self.drive.props.connection_bus if self.drive else ''
        if bus == 'usb':
            return 'USB'
        if bus == 'sdio':
            return 'SD Card'
        if self.obj.get_drive_ata():
            return 'SATA'
        return bus.upper() or 'Unknown'

    def health(self):
        """[(label, value)] from SMART: health, temperature, hours powered on"""
        rows = []
        ata = self.obj.get_drive_ata()
        nvme = self.obj.get_nvme_controller()
        if ata and ata.props.smart_supported and ata.props.smart_updated:
            failing = ata.props.smart_failing or ata.props.smart_num_attributes_failing > 0
            rows.append(('Health', 'Failing — back up now' if failing else 'Good'))
            kelvin, seconds = ata.props.smart_temperature, ata.props.smart_power_on_seconds
            if kelvin > 0:
                rows.append(('Temperature', f'{kelvin - 273.15:.0f} °C'))
            if seconds > 0:
                rows.append(('Powered On', f'{seconds // 3600:,} hours'))
        elif nvme and nvme.props.smart_updated:
            warnings = list(nvme.props.smart_critical_warning)
            rows.append(('Health', ('Warning: ' + ', '.join(warnings)) if warnings else 'Good'))
            if nvme.props.smart_temperature > 0:
                rows.append(('Temperature', f'{nvme.props.smart_temperature - 273.15:.0f} °C'))
            if nvme.props.smart_power_on_hours > 0:
                rows.append(('Powered On', f'{nvme.props.smart_power_on_hours:,} hours'))
        return rows


def read_disks(client):
    disks = []
    for obj in client.get_object_manager().get_objects():
        if obj.get_drive():
            disk = Disk(client, obj)
        elif obj.get_loop() and obj.get_block() and obj.get_loop().props.backing_file and \
                not obj.get_block().props.hint_ignore and not obj.get_partition():
            disk = Disk(client, obj)
        else:
            continue
        if disk.block and disk.size > 0:
            disks.append(disk)
    order = {'Internal': 0, 'External': 1, 'Disk Images': 2}
    disks.sort(key=lambda d: (order[d.section], d.block.props.device))
    return disks


def rgba(color):
    value = Gdk.RGBA()
    value.parse(color)
    return value


class UsageBar(Gtk.DrawingArea):
    """the colored bar: segments of (fraction, color) from the left, the rest grey"""

    def __init__(self, segments, height=22, radius=6):
        super().__init__(css_classes=['disk-bar'], content_height=height, hexpand=True)
        self.segments = segments
        self.radius = radius
        self.set_draw_func(self._draw)

    def _draw(self, _area, cr, width, height):
        if width <= 0 or height <= 0:
            return
        r = min(self.radius, height / 2, width / 2)
        cr.new_sub_path()
        for cx, cy, start in ((width - r, r, -0.5), (width - r, height - r, 0), (r, height - r, 0.5), (r, r, 1)):
            cr.arc(cx, cy, r, start * 3.14159265, (start + 0.5) * 3.14159265)
        cr.close_path()
        cr.clip()
        Gdk.cairo_set_source_rgba(cr, rgba('rgba(128,128,128,0.22)'))
        cr.paint()
        x = 0.0
        for fraction, color in self.segments:
            w = max(0.0, fraction) * width
            if w > 0:
                w = max(w, 4.0)  # a small partition stays visible, like an EFI one next to a big system
                Gdk.cairo_set_source_rgba(cr, rgba(color))
                cr.rectangle(x, 0, max(w - 1.5, 1.5), height)  # a hairline between neighbours, like macOS
                cr.fill()
            x += w


def legend(color, title, detail):
    box = Gtk.Box(spacing=8)
    dot = UsageBar([(1.0, color)], height=12, radius=3)
    dot.set_content_width(12)
    dot.set_hexpand(False)
    dot.set_valign(Gtk.Align.START)
    dot.set_margin_top(4)
    box.append(dot)
    text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    text.append(Gtk.Label(label=title, xalign=0, css_classes=['disk-legend-title'], ellipsize=3, max_width_chars=22))
    text.append(Gtk.Label(label=detail, xalign=0, css_classes=['dim-label', 'caption', 'numeric']))
    box.append(text)
    return box


def info_table(rows):
    """macOS's two columns of label: value pairs, in a rounded card"""
    grid = Gtk.Grid(column_homogeneous=True, css_classes=['card', 'disk-info'])
    half = (len(rows) + 1) // 2
    for index, (label, value) in enumerate(rows):
        column, row = (0, index) if index < half else (1, index - half)
        cell = Gtk.Box(spacing=10, css_classes=['disk-info-cell'] + (['odd'] if row % 2 else []))
        cell.append(Gtk.Label(label=f'{label}:', xalign=0, css_classes=['dim-label']))
        cell.append(Gtk.Label(label=value, xalign=1, hexpand=True, selectable=True, wrap=True,
                              wrap_mode=2, justify=Gtk.Justification.RIGHT))
        grid.attach(cell, column, row, 1, 1)
    return grid


class CopyDialog(Adw.Dialog):
    """writes an image onto a drive, or a drive into an image, in a thread, with progress"""

    def __init__(self, title, detail, source_fd, target_fd, total, done):
        super().__init__(title=title, content_width=420, can_close=False)
        self.cancelled = threading.Event()
        self.total = max(1, total)
        self.done = done
        self.progress = Gtk.ProgressBar(show_text=False)
        self.label = Gtk.Label(css_classes=['dim-label', 'numeric'], label='Starting…')
        self.cancel = Gtk.Button(label='Cancel', halign=Gtk.Align.CENTER, css_classes=['pill'])
        self.cancel.connect('clicked', lambda *_: self.cancelled.set())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=18, margin_bottom=22,
                      margin_start=24, margin_end=24)
        box.append(Gtk.Label(label=detail, wrap=True, justify=Gtk.Justification.CENTER))
        box.append(self.progress)
        box.append(self.label)
        box.append(self.cancel)
        view = Adw.ToolbarView(content=box)
        view.add_top_bar(Adw.HeaderBar(show_end_title_buttons=False))
        self.set_child(view)
        threading.Thread(target=self._copy, args=(source_fd, target_fd), daemon=True).start()

    def _copy(self, source_fd, target_fd):
        written, error = 0, None
        try:
            while not self.cancelled.is_set():
                chunk = os.read(source_fd, CHUNK)
                if not chunk:
                    break
                view = memoryview(chunk)
                while view:
                    view = view[os.write(target_fd, view):]
                written += len(chunk)
                GLib.idle_add(self._show, written)
            GLib.idle_add(self.label.set_label, 'Writing the last data…')
            os.fsync(target_fd)
        except OSError as e:
            error = e.strerror or str(e)
        finally:
            os.close(source_fd)
            os.close(target_fd)
        GLib.idle_add(self._finished, written, error)

    def _show(self, written):
        self.progress.set_fraction(min(1.0, written / self.total))
        self.label.set_label(f'{GLib.format_size(written)} of {GLib.format_size(self.total)}')
        return GLib.SOURCE_REMOVE

    def _finished(self, written, error):
        self.set_can_close(True)
        self.close()
        self.done(error, self.cancelled.is_set())
        return GLib.SOURCE_REMOVE


class DiskWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Disk Utility', default_width=1000, default_height=680)
        self.client = UDisks.Client.new_sync(None)
        self.disks = []
        self.selected = None  # object path of the shown drive or volume
        self.busy = 0

        # the sidebar
        self.list = Gtk.ListBox(css_classes=['navigation-sidebar'])
        self.list.set_header_func(self._header)
        self.list.connect('row-selected', self._row_selected)
        sidebar_view = Adw.ToolbarView(content=Gtk.ScrolledWindow(child=self.list,
                                                                  hscrollbar_policy=Gtk.PolicyType.NEVER))
        sidebar_view.add_top_bar(Adw.HeaderBar(show_title=False))
        sidebar = Adw.NavigationPage(title='Disk Utility', child=sidebar_view)

        # the page
        self.page_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=18, margin_bottom=24,
                                margin_start=24, margin_end=24)
        scroller = Gtk.ScrolledWindow(child=Adw.Clamp(child=self.page_box, maximum_size=860),
                                      hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.title = Adw.WindowTitle(title='Disk Utility')
        header = Adw.HeaderBar(title_widget=self.title)
        self.buttons = {}
        for key, icon, label, tooltip, callback in (
                ('aid', 'emblem-ok-symbolic', 'First Aid', 'Check the volume and repair it', self.first_aid),
                ('erase', 'edit-clear-all-symbolic', 'Erase', 'Erase the volume or the whole drive', self.erase),
                ('mount', 'folder-open-symbolic', 'Mount', 'Mount or unmount the volume', self.mount_toggle),
                ('eject', 'media-eject-symbolic', 'Eject', 'Unmount everything and power the drive off',
                 self.eject)):
            button = Gtk.Button(child=Adw.ButtonContent(icon_name=icon, label=label), tooltip_text=tooltip,
                                css_classes=['flat', 'disk-tool'])
            button.connect('clicked', lambda *_a, c=callback: c())
            self.buttons[key] = button
        for key in ('eject', 'mount', 'erase', 'aid'):
            header.pack_end(self.buttons[key])
        menu = Gio.Menu()
        first = Gio.Menu()
        first.append('Rename…', 'win.rename')
        first.append('Unlock…', 'win.unlock')
        first.append('Lock', 'win.lock')
        first.append('Show in Files', 'win.show')
        menu.append_section(None, first)
        images = Gio.Menu()
        images.append('Open Disk Image…', 'win.open-image')
        images.append('Create Image…', 'win.create-image')
        images.append('Restore Image…', 'win.restore-image')
        menu.append_section(None, images)
        header.pack_start(Gtk.MenuButton(icon_name='view-more-symbolic', menu_model=menu, tooltip_text='More'))
        self.spinner = Adw.Spinner(visible=False)
        header.pack_start(self.spinner)
        content_view = Adw.ToolbarView(content=scroller)
        content_view.add_top_bar(header)
        self.toasts = Adw.ToastOverlay(child=content_view)
        content = Adw.NavigationPage(title='Disk', child=self.toasts)

        self.split = Adw.NavigationSplitView(sidebar=sidebar, content=content, min_sidebar_width=230,
                                             max_sidebar_width=300)
        self.set_content(self.split)
        breakpoint_ = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 640sp'))
        breakpoint_.add_setter(self.split, 'collapsed', True)
        self.add_breakpoint(breakpoint_)
        self.add_css_class('disk-window')

        for name, callback in (('rename', self.rename), ('unlock', self.unlock), ('lock', self.lock),
                               ('show', self.show_in_files), ('create-image', self.create_image),
                               ('restore-image', self.restore_image), ('open-image', self.open_image)):
            action = Gio.SimpleAction.new(name, None)
            action.connect('activate', lambda *_a, c=callback: c())
            self.add_action(action)
        # select a drive or volume by its device (for tests and the command line): win.select('/dev/sda')
        select = Gio.SimpleAction.new('select', GLib.VariantType('s'))
        select.connect('activate', lambda _a, device: self.select_device(device.get_string()))
        self.add_action(select)

        self.client.connect('changed', lambda *_: self.refresh())
        self.refresh()

    # ---------- the sidebar ----------

    def refresh(self):
        self.disks = read_disks(self.client)
        keep = self.selected
        self.list.remove_all()
        for disk in self.disks:
            self.list.append(self._row(disk, disk.name, disk.icon, f'{self._size(disk.size)}'))
            for volume in disk.volumes:
                self.list.append(self._row(volume, volume.name, volume.icon(), self._size(volume.size), indent=True))
        row = self._find_row(keep) or self.list.get_row_at_index(0)
        if row:
            self.list.select_row(row)
        else:
            self._show(None)

    def _row(self, item, name, icon, detail, indent=False):
        box = Gtk.Box(spacing=8, margin_start=18 if indent else 0)
        box.append(Gtk.Image(icon_name=icon))
        box.append(Gtk.Label(label=name, xalign=0, hexpand=True, ellipsize=3))
        box.append(Gtk.Label(label=detail, css_classes=['dim-label', 'caption', 'numeric']))
        row = Gtk.ListBoxRow(child=box)
        row.item = item
        row.section = item.section if isinstance(item, Disk) else item.disk.section
        return row

    def _header(self, row, before):
        if before is None or before.section != row.section:
            row.set_header(Gtk.Label(label=row.section, xalign=0, css_classes=['heading', 'disk-section']))
        else:
            row.set_header(None)

    def _find_row(self, path):
        index = 0
        while path and (row := self.list.get_row_at_index(index)):
            if row.item.path == path:
                return row
            index += 1
        return None

    def select_device(self, device):
        index = 0
        while row := self.list.get_row_at_index(index):
            block = row.item.block
            if block and block.props.device == device:
                self.list.select_row(row)
                return
            index += 1

    def _row_selected(self, _list, row):
        self._show(row.item if row else None)
        if row:
            self.split.set_show_content(True)

    def _size(self, size):
        return self.client.get_size_for_display(size, False, False)

    def current(self):
        row = self.list.get_selected_row()
        return row.item if row else None

    # ---------- the page ----------

    def _show(self, item):
        self.selected = item.path if item else None
        while child := self.page_box.get_first_child():
            self.page_box.remove(child)
        if item is None:
            self.page_box.append(Adw.StatusPage(icon_name='drive-harddisk-symbolic', title='No Drives',
                                                vexpand=True))
            self.title.set_title('Disk Utility')
            self.title.set_subtitle('')
        elif isinstance(item, Disk):
            self._show_disk(item)
        else:
            self._show_volume(item)
        self._update_buttons(item)

    def _top(self, icon, name, detail, size, size_note):
        top = Gtk.Box(spacing=16)
        top.append(Gtk.Image(icon_name=icon, pixel_size=64, css_classes=['disk-icon']))
        names = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, hexpand=True, spacing=2)
        names.append(Gtk.Label(label=name, xalign=0, css_classes=['title-2'], ellipsize=3))
        names.append(Gtk.Label(label=detail, xalign=0, css_classes=['dim-label'], wrap=True))
        top.append(names)
        sizes = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        sizes.append(Gtk.Label(label=size, xalign=1, css_classes=['title-2', 'numeric']))
        sizes.append(Gtk.Label(label=size_note, xalign=1, css_classes=['dim-label', 'caption-heading']))
        top.append(sizes)
        return top

    def _show_disk(self, disk):
        drive = disk.drive
        scheme = self.client.get_partition_table_type_for_display(disk.table.props.type) if disk.table else None
        kind = 'Disk Image' if disk.loop else ('Solid State Drive' if drive and drive.props.rotation_rate == 0
                                               else 'Hard Disk' if drive and drive.props.rotation_rate > 0
                                               else disk.description)
        self.title.set_title(disk.name)
        self.title.set_subtitle(f'{self._size(disk.size)} {disk.connection()} {kind}')
        count = len(disk.volumes)
        self.page_box.append(self._top(disk.icon, disk.name, f'{disk.connection()} {kind}'
                                       + (f' · {scheme}' if scheme else ''), self._size(disk.size),
                                       'SHARED BY ' + (f'{count} VOLUMES' if count != 1 else '1 VOLUME')))

        segments, used = [], 0
        cursor = 0
        for volume in disk.volumes:
            gap = volume.offset - cursor
            if gap > 16 * 1024 * 1024:
                segments.append((gap / disk.size, 'rgba(0,0,0,0)'))
            segments.append((volume.size / disk.size, volume.color))
            cursor = volume.offset + volume.size
            used += volume.size
        self.page_box.append(UsageBar(segments))
        legends = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=4, row_spacing=10,
                              column_spacing=18, homogeneous=True)
        for volume in disk.volumes:
            legends.append(legend(volume.color, volume.name, self._size(volume.size)))
        free = max(0, disk.size - used)
        if disk.table and free > 16 * 1024 * 1024:
            legends.append(legend('rgba(128,128,128,0.35)', 'Free', self._size(free)))
        self.page_box.append(legends)

        rows = [('Location', 'External' if disk.external else 'Disk Image' if disk.loop else 'Internal'),
                ('Connection', disk.connection()),
                ('Capacity', self._size(disk.size)),
                ('Partition Map', scheme or 'None'),
                ('Device', disk.block.props.device)]
        if drive:
            rows += [('Model', drive.props.model or '—'), ('Serial Number', drive.props.serial or '—')]
        if disk.loop:
            rows.append(('Image File', disk.loop.props.backing_file))
        rows += disk.health()
        if disk.system:
            rows.append(('In Use', 'Hoeen runs from this drive'))
        self.page_box.append(info_table(rows))

    def _show_volume(self, volume):
        kind = volume.kind()
        part_kind = ''
        if volume.partition:
            table = self.client.get_partition_table(volume.partition)
            part_kind = self.client.get_partition_type_for_display(table.props.type, volume.partition.props.type)
        self.title.set_title(volume.name)
        self.title.set_subtitle(f'{self._size(volume.size)} {kind}')
        mounts = volume.mount_points
        self.page_box.append(self._top(volume.icon(), volume.name,
                                       f'{kind} volume on {volume.disk.name}', self._size(volume.size),
                                       'MOUNTED' if mounts else 'LOCKED' if volume.locked else 'NOT MOUNTED'))
        usage = volume.usage()
        legends = Gtk.Box(spacing=28)
        if usage:
            used, free = usage
            self.page_box.append(UsageBar([(used / max(1, used + free), volume.color)]))
            legends.append(legend(volume.color, 'Used', self._size(used)))
            legends.append(legend('rgba(128,128,128,0.35)', 'Free', self._size(free)))
        else:
            self.page_box.append(UsageBar([(1.0, volume.color)]))
            legends.append(legend(volume.color, volume.name, self._size(volume.size)))
        self.page_box.append(legends)

        block = volume.fs_block or volume.block
        rows = [('Mount Point', ', '.join(mounts) if mounts else 'Not mounted'),
                ('Type', kind + (f' · {part_kind}' if part_kind else '')),
                ('Capacity', self._size(volume.size))]
        if usage:
            rows += [('Used', self._size(usage[0])), ('Available', self._size(usage[1]))]
        rows += [('Device', block.props.device),
                 ('UUID', block.props.id_uuid or '—')]
        if volume.partition:
            rows.append(('Partition', f'{volume.partition.props.number} on {volume.disk.block.props.device}'))
        if volume.encrypted:
            rows.append(('Encryption', 'LUKS, locked' if volume.locked else 'LUKS, unlocked'))
        if volume.system:
            rows.append(('In Use', 'By the running system'))
        self.page_box.append(info_table(rows))

    def _update_buttons(self, item):
        volume = item if isinstance(item, Volume) else None
        disk = item if isinstance(item, Disk) else (volume.disk if volume else None)
        mounted = bool(volume and volume.mount_points)
        can_fs = bool(volume and volume.fs)
        self.buttons['aid'].set_sensitive(can_fs and not volume.system)
        self.buttons['erase'].set_sensitive(bool(disk) and not (volume.system if volume else disk.system))
        self.buttons['mount'].set_sensitive(can_fs and not volume.system)
        self.buttons['mount'].get_child().set_label('Unmount' if mounted else 'Mount')
        self.buttons['eject'].set_sensitive(bool(disk) and (disk.external or bool(disk.loop)) and not disk.system)
        enabled = {
            'rename': can_fs and not volume.locked,
            'unlock': bool(volume and volume.locked),
            'lock': bool(volume and volume.inner and not volume.system),
            'show': mounted,
            'create-image': bool(disk) and not (volume.system if volume else disk.system),
            'restore-image': bool(disk) and not (volume.system if volume else disk.system),
        }
        for name, on in enabled.items():
            self.lookup_action(name).set_enabled(on)

    # ---------- doing ----------

    def toast(self, text, timeout=4):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=timeout))

    def _busy(self, delta):
        self.busy += delta
        self.spinner.set_visible(self.busy > 0)

    def call(self, proxy, method, args, done=None, failed=None):
        """proxy.call_<method>(*args) without blocking; done(result) or a toast with the error"""
        self._busy(1)

        def finished(source, result):
            self._busy(-1)
            try:
                value = getattr(source, f'call_{method}_finish')(result)
            except GLib.Error as error:
                text = message(error)
                if failed:
                    failed(text)
                elif 'dismissed' not in text.lower() and 'not authorized' not in text.lower():
                    self.toast(text, 6)
                return
            if done:
                done(value)
        getattr(proxy, f'call_{method}')(*args, None, finished)

    def unmount_all(self, volumes, then):
        """unmounts (and locks nothing) the volumes' filesystems, then then()"""
        mounted = [v for v in volumes if v.mount_points]
        if not mounted:
            then()
            return
        self.call(mounted[0].fs, 'unmount', (no_options(),),
                  lambda _r: self.unmount_all(volumes[volumes.index(mounted[0]) + 1:], then))

    def mount_toggle(self):
        volume = self.current()
        if not isinstance(volume, Volume) or not volume.fs:
            return
        if volume.mount_points:
            self.call(volume.fs, 'unmount', (no_options(),), lambda _r: self.toast(f'“{volume.name}” unmounted'))
        else:
            self.call(volume.fs, 'mount', (no_options(),), lambda where: self.toast(f'Mounted at {where}'))

    def eject(self):
        item = self.current()
        disk = item.disk if isinstance(item, Volume) else item
        if not isinstance(disk, Disk):
            return

        def ejected(_r=None):
            self.toast(f'“{disk.name}” can be removed now')

        def after_unmount():
            if disk.loop:
                self.call(disk.loop, 'delete', (no_options(),), ejected)
            elif disk.drive.props.ejectable:
                self.call(disk.drive, 'eject', (no_options(),), ejected)
            elif disk.drive.props.can_power_off:
                self.call(disk.drive, 'power_off', (no_options(),), ejected)
            else:
                ejected()
        self.unmount_all(disk.volumes, after_unmount)

    def first_aid(self):
        volume = self.current()
        if not isinstance(volume, Volume) or not volume.fs or volume.system:
            return
        dialog = Adw.AlertDialog(heading=f'Run First Aid on “{volume.name}”?',
                                 body='First Aid checks the volume for errors and repairs them if needed. The volume '
                                      'is unmounted while it runs.')
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('run', 'Run')
        dialog.set_response_appearance('run', Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response('run')
        dialog.connect('response', lambda _d, r: r == 'run' and self._first_aid(volume))
        dialog.present(self)

    def _first_aid(self, volume):
        was_mounted = bool(volume.mount_points)
        fs = volume.fs

        def remount():
            if was_mounted:
                self.call(fs, 'mount', (no_options(),))

        def repaired(ok):
            self.toast(f'“{volume.name}” was repaired' if ok else f'“{volume.name}” could not be repaired', 6)
            remount()

        def checked(consistent):
            if consistent:
                self.toast(f'“{volume.name}” is fine: no errors found', 5)
                remount()
            else:
                self.toast(f'Errors on “{volume.name}”: repairing…', 3)
                self.call(fs, 'repair', (no_options(),), repaired, lambda text: (self.toast(text, 6), remount()))
        self.unmount_all([volume], lambda: self.call(fs, 'check', (no_options(),), checked,
                                                     lambda text: (self.toast(text, 6), remount())))

    def _formats(self):
        manager = self.client.get_manager()
        found = []
        for kind, name, note, longest in FORMATS:
            try:
                available = manager.call_can_format_sync(kind, None)[0]
            except GLib.Error:
                available = False
            if available:
                found.append((kind, name, note, longest))
        return found

    def erase(self):
        item = self.current()
        if item is None or (item.system if isinstance(item, Volume) else item.system):
            return
        formats = self._formats()
        if not formats:
            self.toast('No tools to format are installed (exfatprogs, dosfstools, e2fsprogs)', 6)
            return
        whole = isinstance(item, Disk)
        what = item.name
        dialog = Adw.AlertDialog(heading=f'Erase “{what}”?',
                                 body=('Erasing the drive deletes everything on all its volumes and gives it one new '
                                       'volume.' if whole else 'Erasing deletes all data on this volume.')
                                 + ' This cannot be undone.')
        group = Adw.PreferencesGroup()
        name = Adw.EntryRow(title='Name', text='Untitled')
        group.add(name)
        kind = Adw.ComboRow(title='Format', model=Gtk.StringList.new([f[1] for f in formats]))
        kind.set_subtitle(formats[0][2])
        kind.connect('notify::selected', lambda row, _p: row.set_subtitle(formats[row.get_selected()][2]))
        group.add(kind)
        scheme = Adw.ComboRow(title='Scheme', model=Gtk.StringList.new([s[1] for s in SCHEMES]), visible=whole)
        group.add(scheme)
        dialog.set_extra_child(group)
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('erase', 'Erase')
        dialog.set_response_appearance('erase', Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response('cancel')

        def answered(_dialog, response):
            if response != 'erase':
                return
            fs_type, _n, _note, longest = formats[kind.get_selected()]
            label = name.get_text().strip()[:longest] or 'Untitled'
            if fs_type == 'vfat':
                label = label.upper()
            if whole:
                self._erase_disk(item, SCHEMES[scheme.get_selected()][0], fs_type, label)
            else:
                self._erase_volume(item, fs_type, label)
        dialog.connect('response', answered)
        dialog.present(self)

    def _erase_volume(self, volume, fs_type, label):
        def format_():
            self.call(volume.block, 'format', (fs_type, options(label=label, update_partition_type=True,
                                                                tear_down=True, **owned(fs_type))),
                      lambda _r: self.toast(f'Erased: “{label}”'))
        self.unmount_all([volume], format_)

    def _erase_disk(self, disk, scheme, fs_type, label):
        block_path = disk.block.get_object_path()

        def partition(tries=0):
            self.client.settle()
            obj = self.client.get_object(block_path)
            table = obj.get_partition_table() if obj else None
            if table is None:
                if tries < 25:
                    GLib.timeout_add(200, partition, tries + 1)
                else:
                    self.toast('The new partition map did not appear', 6)
                return GLib.SOURCE_REMOVE
            self.call(table, 'create_partition_and_format',
                      (1024 * 1024, 0, '', '', no_options(), fs_type, options(label=label, **owned(fs_type))),
                      lambda _r: self.toast(f'Erased “{disk.name}”: one volume “{label}”'))
            return GLib.SOURCE_REMOVE

        def wipe():
            self.call(disk.block, 'format', (scheme, options(tear_down=True)), lambda _r: partition())
        self.unmount_all(disk.volumes, wipe)

    def rename(self):
        volume = self.current()
        if not isinstance(volume, Volume) or not volume.fs:
            return
        dialog = Adw.AlertDialog(heading='Rename Volume')
        entry = Adw.EntryRow(title='Name', text=volume.name)
        group = Adw.PreferencesGroup()
        group.add(entry)
        dialog.set_extra_child(group)
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('rename', 'Rename')
        dialog.set_response_appearance('rename', Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response('rename')
        dialog.connect('response', lambda _d, r: r == 'rename' and self.call(
            volume.fs, 'set_label', (entry.get_text().strip(), no_options())))
        dialog.present(self)

    def unlock(self):
        volume = self.current()
        if not isinstance(volume, Volume) or not volume.locked:
            return
        dialog = Adw.AlertDialog(heading=f'Unlock “{volume.name}”', body='Enter the passphrase of this volume.')
        entry = Adw.PasswordEntryRow(title='Passphrase')
        group = Adw.PreferencesGroup()
        group.add(entry)
        dialog.set_extra_child(group)
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('unlock', 'Unlock')
        dialog.set_response_appearance('unlock', Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response('unlock')
        dialog.connect('response', lambda _d, r: r == 'unlock' and self.call(
            volume.encrypted, 'unlock', (entry.get_text(), no_options())))
        dialog.present(self)

    def lock(self):
        volume = self.current()
        if isinstance(volume, Volume) and volume.inner:
            self.unmount_all([volume], lambda: self.call(volume.encrypted, 'lock', (no_options(),)))

    def show_in_files(self):
        volume = self.current()
        if isinstance(volume, Volume) and volume.mount_points:
            Gtk.FileLauncher.new(Gio.File.new_for_path(volume.mount_points[0])).launch(self, None, None)

    # ---------- images ----------

    def _open_fd(self, block, method, done):
        """UDisks opens the device for us (with polkit) and hands over a file descriptor"""
        def opened(result):
            handle, fd_list = result
            done(fd_list.get(handle.get_handle()))
        self.call(block, method, (no_options(), None), opened)

    def open_image(self):
        filters = Gio.ListStore(item_type=Gtk.FileFilter)
        images = Gtk.FileFilter(name='Disk Images')
        for suffix in ('iso', 'img', 'raw'):
            images.add_suffix(suffix)
        filters.append(images)
        dialog = Gtk.FileDialog(title='Open Disk Image', filters=filters)

        def chosen(dialog, result):
            try:
                self.attach_image(dialog.open_finish(result))
            except GLib.Error:
                pass
        dialog.open(self, None, chosen)

    def attach_image(self, file):
        """an image (an ISO...) attached read-only as a loop device: it shows under Disk Images and its volumes
        are mounted like a USB stick's (what GNOME's Disk Image Mounter did); Eject detaches it again"""
        path = file.get_path()
        if not path:
            self.toast('Only images on this computer can be opened', 6)
            return
        try:
            fd = os.open(path, os.O_RDONLY)
        except OSError as e:
            self.toast(e.strerror, 6)
            return
        fds = Gio.UnixFDList.new_from_array([fd])  # takes the descriptor

        def attached(result):
            device, _fds = result
            self.selected = device
            self.toast(f'“{file.get_basename()}” is attached', 4)
        self.call(self.client.get_manager(), 'loop_setup', (GLib.Variant('h', 0), options(read_only=True), fds),
                  attached)

    def create_image(self):
        item = self.current()
        if item is None:
            return
        block = item.block
        filters = Gio.ListStore(item_type=Gtk.FileFilter)
        raw = Gtk.FileFilter(name='Disk Images')
        raw.add_suffix('img')
        raw.add_suffix('iso')
        filters.append(raw)
        dialog = Gtk.FileDialog(title='Create Image', initial_name=f'{item.name}.img', filters=filters)

        def chosen(dialog, result):
            try:
                file = dialog.save_finish(result)
            except GLib.Error:
                return
            try:
                target = os.open(file.get_path(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
            except OSError as e:
                self.toast(e.strerror, 6)
                return

            def start(source):
                CopyDialog('Create Image', f'Copying “{item.name}” into {file.get_basename()}', source, target,
                           block.props.size,
                           lambda error, cancelled: self.toast(error or ('Cancelled' if cancelled
                                                                         else f'Created {file.get_basename()}'), 6)
                           ).present(self)
            self._open_fd(block, 'open_for_backup', start)
        dialog.save(self, None, chosen)

    def restore_image(self):
        item = self.current()
        if item is None or (item.system if isinstance(item, Volume) else item.system):
            return
        filters = Gio.ListStore(item_type=Gtk.FileFilter)
        images = Gtk.FileFilter(name='Disk Images')
        for suffix in ('iso', 'img', 'raw'):
            images.add_suffix(suffix)
        filters.append(images)
        dialog = Gtk.FileDialog(title='Restore Image', filters=filters)

        def chosen(dialog, result):
            try:
                file = dialog.open_finish(result)
            except GLib.Error:
                return
            size = os.path.getsize(file.get_path())
            if size > item.block.props.size:
                self.toast(f'{file.get_basename()} ({GLib.format_size(size)}) is larger than “{item.name}”', 6)
                return
            confirm = Adw.AlertDialog(
                heading=f'Restore onto “{item.name}”?',
                body=f'Everything on “{item.name}” is replaced by {file.get_basename()}. This cannot be undone.')
            confirm.add_response('cancel', 'Cancel')
            confirm.add_response('restore', 'Restore')
            confirm.set_response_appearance('restore', Adw.ResponseAppearance.DESTRUCTIVE)
            confirm.set_close_response('cancel')
            confirm.connect('response', lambda _d, r: r == 'restore' and self._restore(item, file, size))
            confirm.present(self)
        dialog.open(self, None, chosen)

    def _restore(self, item, file, size):
        volumes = item.volumes if isinstance(item, Disk) else [item]
        try:
            source = os.open(file.get_path(), os.O_RDONLY)
        except OSError as e:
            self.toast(e.strerror, 6)
            return

        def start(target):
            CopyDialog('Restore Image', f'Writing {file.get_basename()} onto “{item.name}”', source, target, size,
                       lambda error, cancelled: self.toast(error or ('Cancelled — the drive is incomplete now'
                                                                     if cancelled else
                                                                     f'“{item.name}” is restored'), 8)
                       ).present(self)
        self.unmount_all(volumes, lambda: self._open_fd(item.block, 'open_for_restore', start))


class DiskApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, 'style.css'))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

    def do_activate(self):
        window = self.get_active_window() or DiskWindow(self)
        window.present()

    def do_open(self, files, _n, _hint):
        """disk images opened from Files: attached"""
        window = self.get_active_window() or DiskWindow(self)
        window.present()
        for file in files:
            window.attach_image(file)


def main(argv=None):
    return DiskApp().run(argv or sys.argv)
