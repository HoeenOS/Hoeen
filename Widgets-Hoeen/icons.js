// The desktop's icons are what is in the desktop folder (XDG's, ~/Desktop), as desktops always showed it and as Files
// shows it: its files and folders, and app launchers (.desktop files) with the app's icon and name. "Add to Desktop"
// in an app's menu (the app grid's, the dock's), Add App Icon… in the desktop's menu and an app dragged from the dock
// onto the desktop put a copy of the app's launcher there, as Windows puts a shortcut there; what is saved there or
// made with New ▸ shows up at once. A double click opens an icon, dragging moves it (onto a folder: into it), its
// right-click menu has Open, Open With, Show in Files, Rename, Move to Trash.
//
// Several are selected as on Windows' desktop: a drag over the empty desktop draws a box, the icons it touches are
// selected (with Ctrl held, besides those that were), Ctrl+click adds or takes away one. The selected icons move
// together (and go into a folder together), their menu opens, shows or removes all of them, and while no window has
// the keyboard Delete moves them to the trash, Enter opens them, F2 renames one, Ctrl+A selects all, Escape none.
//
// Launchers run only when they are trusted, as on GNOME's desktops (metadata::trusted and executable): those made
// here are; any other asks first and shows what it would run. A launcher named like an installed app opens that app.
//
// The icons sit on the widgets' grid: each of its cells split into 1 × 1, 2 × 2 or 3 × 3 slots (Large, Medium, Small
// Icons) with the same gap between them as between the cells, so the icons keep the widgets' distances, beside a
// widget and from the edges, and fill the desktop from the top left like Windows' (the user's wish: new icons on
// the left); the widgets come first, an icon makes way to the nearest free slot. The "desktop-icons" setting keeps where they are (JSON: [{name, monitor, col,
// row}], name the file's name in the folder, col counted from the right, in slots of the current size), in the
// order they came, which is the order they fill free slots in.

import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Pango from 'gi://Pango';
import Shell from 'gi://Shell';
import St from 'gi://St';

import * as AppFavorites from 'resource:///org/gnome/shell/ui/appFavorites.js';
import {AppMenu} from 'resource:///org/gnome/shell/ui/appMenu.js';
import * as Dialog from 'resource:///org/gnome/shell/ui/dialog.js';
import * as DND from 'resource:///org/gnome/shell/ui/dnd.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as ModalDialog from 'resource:///org/gnome/shell/ui/modalDialog.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {InjectionManager, gettext as _} from 'resource:///org/gnome/shell/extensions/extension.js';

// the pictures', PDFs' and videos' thumbnails, made by GNOME's thumbnailers as Files makes them
let GnomeDesktop = null;
try {
    GnomeDesktop = (await import('gi://GnomeDesktop?version=4.0')).default;
} catch {
    GnomeDesktop = null;
}

for (const method of ['enumerate_children_async', 'load_contents_async', 'set_attributes_async',
    'set_display_name_async', 'make_directory_async', 'create_async', 'trash_async', 'delete_async', 'move_async'])
    Gio._promisify(Gio.File.prototype, method);
Gio._promisify(Gio.File.prototype, 'replace_contents_bytes_async', 'replace_contents_finish');
Gio._promisify(Gio.FileEnumerator.prototype, 'next_files_async');
Gio._promisify(Gio.FileEnumerator.prototype, 'close_async');
Gio._promisify(Gio.OutputStream.prototype, 'close_async');
Gio._promisify(Gio.Subprocess.prototype, 'communicate_utf8_async');
if (GnomeDesktop) {
    for (const method of ['generate_thumbnail_async', 'save_thumbnail_async', 'create_failed_thumbnail_async'])
        Gio._promisify(GnomeDesktop.DesktopThumbnailFactory.prototype, method);
}

// View → Large, Medium, Small Icons in the desktop's menu: how many slots a widget cell has across and down, the
// largest icon (smaller when the slot is too low for it and its name)
export const ICON_SIZES = {
    large: {name: 'Large Icons', perCell: 1, icon: 128},
    medium: {name: 'Medium Icons', perCell: 2, icon: 64},
    small: {name: 'Small Icons', perCell: 3, icon: 40},
};
// in px, as in the stylesheet: the padding around the icon (.hoeen-desktop-icon-image), the space between it and the
// name (.hoeen-desktop-icon), and what stays free below the name
const IMAGE_PADDING = 4;
const SPACING = 2;
const BELOW = 4;
const DRAG_THRESHOLD = 6;
const MOVE_MSEC = 200;
// the folder's changes come in bursts (a download, a copy): read it once they settle
const RELOAD_MSEC = 150;
const ATTRIBUTES = [
    'standard::name', 'standard::display-name', 'standard::edit-name', 'standard::icon', 'standard::content-type',
    'standard::type', 'standard::size', 'standard::is-hidden', 'standard::is-backup', 'time::modified',
    'thumbnail::path', 'thumbnail::is-valid', 'thumbnail::failed', 'metadata::trusted', 'access::can-execute',
    'access::can-rename', 'access::can-trash', 'unix::mode',
].join(',');
const THUMBNAIL_LARGEST = 200 * 1024 * 1024;
const OPEN_WITH_MOST = 8;

function scaleFactor() {
    return St.ThemeContext.get_for_stage(global.stage).scale_factor;
}

// the desktop folder: Desktop or its translation, as xdg-user-dirs named it (GLib falls back to ~/Desktop)
function desktopFolder() {
    const path = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP) ??
        GLib.build_filenamev([GLib.get_home_dir(), 'Desktop']);
    return Gio.File.new_for_path(path);
}

function byName(a, b) {
    return a.localeCompare(b, undefined, {numeric: true, sensitivity: 'base'});
}

function isCancelled(error) {
    return error instanceof GLib.Error && error.matches(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED);
}

// per monitor: the widgets' cells (Desktop's grids) split into slots, with the cells' gap between them too, so a
// widget's cells are exactly some of the slots and the outer slots end where the outer cells do
function makeSlots(grid, size) {
    const n = size.perCell;
    return {
        grid,
        // col 0 is the right-most column
        cols: grid.cols * n,
        rows: grid.rows * n,
        width: (grid.cellWidth - (n - 1) * grid.gap) / n,
        height: (grid.cellHeight - (n - 1) * grid.gap) / n,
        pitchX: grid.pitchX / n,
        pitchY: grid.pitchY / n,
    };
}

function slotRect(slots, col, row) {
    const x = Math.round(slots.grid.x + (slots.cols - 1 - col) * slots.pitchX);
    const y = Math.round(slots.grid.y + row * slots.pitchY);
    return {
        x,
        y,
        width: Math.round(slots.grid.x + (slots.cols - 1 - col) * slots.pitchX + slots.width) - x,
        height: Math.round(slots.grid.y + row * slots.pitchY + slots.height) - y,
    };
}

// a slot with half the gap around it: where an icon is let go shows this
function dropRect(slots, col, row) {
    const rect = slotRect(slots, col, row);
    const grow = Math.round((slots.pitchX - slots.width) / 4);
    return {x: rect.x - grow, y: rect.y - grow, width: rect.width + 2 * grow, height: rect.height + 2 * grow};
}

// another size: the same place in slots of that size (the cell it was in, as near to where it was in it)
function convertSpot(value, from, to) {
    return Math.floor(value * to / from);
}

function overlaps(a, b) {
    return a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
}

// key: 'name' (desktop-icons) or 'app' (desktop-apps, the icons' first setting)
function parseEntries(text, key = 'name') {
    let entries;
    try {
        entries = JSON.parse(text || '[]');
    } catch {
        entries = [];
    }
    if (!Array.isArray(entries))
        return [];
    const seen = new Set();
    const isSlot = value => Number.isInteger(value) && value >= 0;
    return entries.filter(entry => typeof entry?.[key] === 'string' && !seen.has(entry[key]) && seen.add(entry[key]))
        .map(entry => {
            const placed = isSlot(entry.col) && isSlot(entry.row);
            return {
                name: entry[key],
                monitor: typeof entry.monitor === 'string' ? entry.monitor : undefined,
                col: placed ? entry.col : undefined,
                row: placed ? entry.row : undefined,
            };
        });
}

// which slots are taken: by the widgets (any slot they touch) and by the icons placed so far
class Slots {
    constructor(slotGrids, widgetRects) {
        this._grids = slotGrids;
        this._widgetRects = widgetRects;
        this._taken = slotGrids.map(() => new Set());
    }

    fits(slots, col, row) {
        if (col < 0 || row < 0 || col >= slots.cols || row >= slots.rows)
            return false;
        if (this._taken[slots.grid.index].has(`${col},${row}`))
            return false;
        const rect = slotRect(slots, col, row);
        return !this._widgetRects.some(widget => overlaps(rect, widget));
    }

    take(slots, col, row) {
        this._taken[slots.grid.index].add(`${col},${row}`);
    }

    // the free slot nearest to `near`; without it the first one, column by column from the top left (col counts
    // from the right)
    free(slots, near = null) {
        let best = null, bestDistance = Infinity;
        for (let col = slots.cols - 1; col >= 0; col--) {
            for (let row = 0; row < slots.rows; row++) {
                if (!this.fits(slots, col, row))
                    continue;
                if (!near)
                    return {slots, col, row};
                const distance = Math.hypot(col - near.col, row - near.row);
                if (distance < bestDistance) {
                    best = {slots, col, row};
                    bestDistance = distance;
                }
            }
        }
        return best;
    }
}

// a file in the desktop folder: what it is, how it shows
class Item {
    // previous: the same file's item from before, whose launcher is read again only when the file changed
    constructor(folder, info, appSystem, previous = null) {
        this.info = info;
        this.name = info.get_name();
        this.file = folder.get_child(this.name);
        this.mtime = info.get_attribute_uint64('time::modified');
        this.appInfo = null;
        this.app = null;
        if (info.get_file_type() === Gio.FileType.REGULAR && this.name.endsWith('.desktop')) {
            if (previous?.mtime === this.mtime && previous.isLauncher) {
                this.appInfo = previous.appInfo;
            } else {
                try {
                    this.appInfo = Gio.DesktopAppInfo.new_from_filename(this.file.get_path());
                } catch {
                    this.appInfo = null;
                }
            }
            // named like an installed app: that app opens (its windows, its own launcher)
            if (this.appInfo)
                this.app = appSystem.lookup_app(this.name);
        }
    }

    get isFolder() {
        return this.info.get_file_type() === Gio.FileType.DIRECTORY;
    }

    get isLauncher() {
        return !!this.appInfo;
    }

    get trusted() {
        return this.info.get_attribute_string('metadata::trusted') === 'true' &&
            this.info.get_attribute_boolean('access::can-execute');
    }

    // opens without asking: it runs an installed app, or it was allowed to
    get mayLaunch() {
        return !!this.app || this.trusted;
    }

    get displayName() {
        return this.appInfo?.get_name() || this.info.get_display_name();
    }

    get thumbnail() {
        const path = this.info.get_attribute_byte_string('thumbnail::path');
        const valid = !this.info.has_attribute('thumbnail::is-valid') ||
            this.info.get_attribute_boolean('thumbnail::is-valid');
        return path && valid ? path : null;
    }

    get gicon() {
        if (this.appInfo)
            return this.appInfo.get_icon() ?? new Gio.ThemedIcon({name: 'application-x-executable'});
        const thumbnail = this.thumbnail;
        if (thumbnail)
            return new Gio.FileIcon({file: Gio.File.new_for_path(thumbnail)});
        return this.info.get_icon() ?? new Gio.ThemedIcon({name: 'text-x-generic'});
    }

    // Sort By → Item Type
    get kind() {
        if (this.isLauncher)
            return _('Application');
        if (this.isFolder)
            return _('Folder');
        const type = this.info.get_content_type();
        return type ? Gio.content_type_get_description(type) : _('Document');
    }

    // what changes how it shows
    get look() {
        return [this.mtime, this.displayName, this.thumbnail, this.mayLaunch].join('\n');
    }
}

class DesktopIcon {
    constructor(item, iconSize) {
        this.actor = new St.BoxLayout({
            style_class: 'hoeen-desktop-icon',
            orientation: Clutter.Orientation.VERTICAL,
            reactive: true,
            track_hover: true,
        });
        this._iconSize = iconSize;
        this._image = new St.Bin({style_class: 'hoeen-desktop-icon-image', x_align: Clutter.ActorAlign.CENTER});
        this._label = new St.Label({style_class: 'hoeen-desktop-icon-label', x_align: Clutter.ActorAlign.CENTER});
        const text = this._label.clutter_text;
        text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        text.line_alignment = Pango.Alignment.CENTER;
        this.actor.add_child(this._image);
        this.actor.add_child(this._label);
        this.spot = null;
        this._selected = false;
        this._cut = false;
        this._look = null;
        this.setItem(item);
        this.actor.connect('notify::hover', () => this._syncLabel());
    }

    setItem(item) {
        this.item = item;
        if (item.look === this._look)
            return;
        this._look = item.look;
        this._image.child = new St.Icon({gicon: item.gicon, icon_size: this._iconSize});
        // a launcher that asks before it runs
        this._image.opacity = item.isLauncher && !item.mayLaunch ? 150 : 255;
        this.actor.accessible_name = item.displayName;
        this._label.text = item.displayName;
        this._label.clutter_text.line_wrap = false;
        this._syncLabel();
    }

    setIconSize(size) {
        if (size === this._iconSize)
            return;
        this._iconSize = size;
        this._image.child.icon_size = size;
    }

    setSelected(selected) {
        this._selected = selected;
        if (selected)
            this.actor.add_style_pseudo_class('selected');
        else
            this.actor.remove_style_pseudo_class('selected');
        this._syncLabel();
    }

    // what of it the selection box has to touch: the image and the name in one line, not the room beside them
    // (contentHeight: how high both are)
    bounds(contentHeight) {
        const {actor} = this;
        const width = Math.min(actor.width, Math.max(this._image.width, this._label.get_preferred_width(-1)[1]));
        return {x: actor.x + (actor.width - width) / 2, y: actor.y, width, height: contentHeight};
    }

    // a folder that takes the icon being dragged over it
    setDropTarget(target) {
        if (target)
            this.actor.add_style_pseudo_class('drop');
        else
            this.actor.remove_style_pseudo_class('drop');
    }

    // like the app grid: the name in one line, cut short when too long; in full (over the icons below) on the
    // selected icon, and on the pointed at one whose name is cut short
    _syncLabel() {
        const text = this._label.clutter_text;
        if (!text.line_wrap)
            this._cut = !!text.get_layout()?.is_ellipsized();
        const hovered = this.actor.hover && this._cut && !this._selected;
        const full = this._selected || hovered;
        text.line_wrap = full;
        text.ellipsize = full ? Pango.EllipsizeMode.NONE : Pango.EllipsizeMode.END;
        if (hovered)
            this._label.add_style_pseudo_class('expanded');
        else
            this._label.remove_style_pseudo_class('expanded');
        if (full)
            this.actor.get_parent()?.set_child_above_sibling(this.actor, null);
    }

    destroy() {
        this.actor.destroy();
    }
}

// Add App Icon…: every app with its icon, a search field above
const AppPicker = GObject.registerClass(
class AppPicker extends ModalDialog.ModalDialog {
    _init(choose, isOnDesktop) {
        super._init({styleClass: 'hoeen-app-picker'});
        this._choose = choose;
        this._isOnDesktop = isOnDesktop;

        this.contentLayout.add_child(new St.Label({text: _('Add App Icon'), style_class: 'hoeen-app-picker-title'}));
        this._entry = new St.Entry({hint_text: _('Search'), style_class: 'hoeen-app-picker-search', can_focus: true});
        this._entry.clutter_text.connect('text-changed', () => this._fill());
        this._entry.clutter_text.connect('activate', () => {
            const first = this._list.get_first_child();
            if (first)
                this._pick(first._appId);
        });
        this.contentLayout.add_child(this._entry);
        this._list = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, style_class: 'hoeen-app-picker-list'});
        this._scroll = new St.ScrollView({child: this._list, style_class: 'hoeen-app-picker-scroll',
            hscrollbar_policy: St.PolicyType.NEVER, vscrollbar_policy: St.PolicyType.AUTOMATIC});
        this.contentLayout.add_child(this._scroll);
        this.setButtons([{label: _('Cancel'), action: () => this.close(), key: Clutter.KEY_Escape}]);

        this._apps = Shell.AppSystem.get_default().get_installed()
            .filter(info => info.should_show())
            .map(info => Shell.AppSystem.get_default().lookup_app(info.get_id()))
            .filter(Boolean)
            .sort((a, b) => a.get_name().localeCompare(b.get_name()));
        this._fill();
        this.setInitialKeyFocus(this._entry);
    }

    _fill() {
        this._list.destroy_all_children();
        const query = this._entry.get_text().trim().toLocaleLowerCase();
        for (const app of this._apps) {
            if (query && !app.get_name().toLocaleLowerCase().includes(query))
                continue;
            const row = new St.BoxLayout({style_class: 'hoeen-app-picker-row-box', x_expand: true, x_align: Clutter.ActorAlign.START});
            row.add_child(app.create_icon_texture(32));
            row.add_child(new St.Label({text: app.get_name(), y_align: Clutter.ActorAlign.CENTER, x_expand: true}));
            if (this._isOnDesktop(app.get_id())) {
                row.add_child(new St.Label({text: _('On the Desktop'), style_class: 'hoeen-app-picker-note',
                    y_align: Clutter.ActorAlign.CENTER}));
            }
            const button = new St.Button({child: row, style_class: 'hoeen-app-picker-row', can_focus: true, x_expand: true,
                x_align: Clutter.ActorAlign.FILL});
            button._appId = app.get_id();
            button.connect('clicked', () => this._pick(app.get_id()));
            this._list.add_child(button);
        }
    }

    _pick(id) {
        this.close();
        this._choose(id);
    }
});

// a name for a new folder or document, or a new name: like Files, the part before the extension is selected; done
// (async, name) makes or renames it, and what goes wrong shows in the dialog
const NameDialog = GObject.registerClass(
class NameDialog extends ModalDialog.ModalDialog {
    _init({title, name, action, select = name.length}, done) {
        super._init({styleClass: 'hoeen-name-dialog'});
        this._done = done;
        this.contentLayout.add_child(new Dialog.MessageDialogContent({title}));
        this._entry = new St.Entry({text: name, can_focus: true, style_class: 'hoeen-name-dialog-entry'});
        this._entry.clutter_text.connect('activate', () => this._finish());
        this._entry.clutter_text.connect('text-changed', () => this._sync());
        this.contentLayout.add_child(this._entry);
        this._error = new St.Label({style_class: 'hoeen-name-dialog-error', visible: false});
        this._error.clutter_text.line_wrap = true;
        this.contentLayout.add_child(this._error);
        this.addButton({label: _('Cancel'), action: () => this.close(), key: Clutter.KEY_Escape});
        this._button = this.addButton({label: action, action: () => this._finish(), default: true});
        this.setInitialKeyFocus(this._entry);
        this.connect('opened', () => this._entry.clutter_text.set_selection(0, select));
        this._sync();
    }

    get _name() {
        return this._entry.get_text().trim();
    }

    _valid() {
        const name = this._name;
        return !!name && !name.includes('/') && name !== '.' && name !== '..';
    }

    _sync() {
        this._button.reactive = this._valid();
        this._error.hide();
    }

    async _finish() {
        if (!this._valid() || this._busy)
            return;
        this._busy = true;
        try {
            await this._done(this._name);
            this.close();
        } catch (error) {
            this._error.text = error.message;
            this._error.show();
        } finally {
            this._busy = false;
        }
    }
});

// a launcher not made on this desktop: what it would run, before it runs
const TrustDialog = GObject.registerClass(
class TrustDialog extends ModalDialog.ModalDialog {
    _init(item, allow) {
        super._init({styleClass: 'hoeen-trust-dialog'});
        this.contentLayout.add_child(new Dialog.MessageDialogContent({
            title: _('Untrusted App Launcher'),
            description: _('“%s” is an app launcher that is not trusted yet. Only open it if you trust where it came from. It runs:')
                .format(item.displayName),
        }));
        const command = new St.Label({text: item.appInfo.get_commandline() ?? '', style_class: 'hoeen-trust-dialog-command'});
        command.clutter_text.line_wrap = true;
        command.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        this.contentLayout.add_child(command);
        this.addButton({label: _('Cancel'), action: () => this.close(), key: Clutter.KEY_Escape});
        this.addButton({label: _('Allow and Open'), action: () => {
            this.close();
            allow();
        }});
    }
});

export class DesktopIcons {
    // desktop: grids (the widgets' areas per monitor), widgetRects() and unfocusWindows() of Desktop
    constructor(desktop, settings) {
        this._desktop = desktop;
        this._settings = settings;
        this._entries = parseEntries(settings.get_string('desktop-icons'));
        this._savedText = settings.get_string('desktop-icons');
        this._items = new Map(); // file name → Item
        this._icons = new Map(); // file name → DesktopIcon
        this._pending = new Map(); // file name → where it goes, for files about to be made here
        this._loaded = false;
        this._selection = new Set();
        this._drag = null;
        this._band = null;
        this._bandStart = null;
        this._lastClick = null;
        this._mouseSettings = new Gio.Settings({schema_id: 'org.gnome.desktop.peripherals.mouse'});
        this._menuItems = new Set();
        this._cancellable = new Gio.Cancellable();
        this._reloadId = 0;
        this._serial = 0;
        this._thumbnailer = GnomeDesktop
            ? GnomeDesktop.DesktopThumbnailFactory.new(GnomeDesktop.DesktopThumbnailSize.LARGE) : null;
        this._thumbnailJobs = [];
        this._thumbnailsTried = new Set();
        this._thumbnailing = false;

        this.layer = new St.Widget({name: 'hoeenDesktopIcons'});
        Main.layoutManager._backgroundGroup.add_child(this.layer);
        // where the dragged icons will land, one for each
        this._drops = [];
        // the selection box, above the icons; it has the pointer while it is drawn
        this._bandActor = new St.Widget({style_class: 'hoeen-desktop-band', visible: false, reactive: true});
        this.layer.add_child(this._bandActor);
        this._bandActor.connect('motion-event', (_actor, event) => this._onBandMotion(event));
        this._bandActor.connect('button-release-event', () => this._endBand());
        // the keys for the selected icons: it has the keyboard after a click on the desktop (until a window has it);
        // reactive, as Clutter gives events only to those, but without a size no click finds it
        this._keys = new St.Widget({can_focus: true, reactive: true, width: 0, height: 0});
        this.layer.add_child(this._keys);
        this._keys.connect('key-press-event', (_actor, event) => this._onKey(event));
        // how high a one-line name is in the size's font (the layer's style class sets it); shown, but not to be seen:
        // St styles only what is shown, a hidden label keeps the height it first had
        this._probe = new St.Label({style_class: 'hoeen-desktop-icon-label', text: 'Hg', opacity: 0});
        this.layer.add_child(this._probe);
        this._probe.connect('notify::height', () => this._queuePlace());
        this._placeLater = 0;
        this._sizeName = this.size;
        this._iconSize = this._size().icon;
        this._contentHeight = 0;
        this._syncSizeClass();

        this._menu = new PopupMenu.PopupMenu(Main.layoutManager.dummyCursor, 0, St.Side.TOP);
        this._menu.actor.add_style_class_name('background-menu');
        this._menuManager = new PopupMenu.PopupMenuManager(this.layer);
        this._menuManager.addMenu(this._menu);
        Main.uiGroup.add_child(this._menu.actor);
        this._menu.actor.hide();

        this._appSystem = Shell.AppSystem.get_default();
        this._appSystem.connectObject('installed-changed', () => this._queueReload(), this);
        this._settings.connectObject(
            'changed::desktop-icons', () => this._entriesChanged(),
            'changed::desktop-icon-size', () => this._resize(),
            'changed::desktop-icons-shown', () => this._syncShown(),
            this);
        this._syncShown();
        // a drag over the empty desktop draws the selection box
        Main.layoutManager._backgroundGroup.connectObject(
            'button-press-event', (_actor, event) => this._onDesktopPress(event),
            'motion-event', (_actor, event) => this._onDesktopMotion(event),
            this);

        this._injectAppMenu();
        this._acceptDrops();
        this._folder = desktopFolder();
        this._watch();
        this._migrate();
        this._queueReload();
    }

    get folder() {
        return this._folder;
    }

    /* ---------- the desktop folder ---------- */

    _watch() {
        // Windows' and macOS's desktop is always there; not when it is the home folder (user-dirs.dirs says so)
        try {
            this._folder.make_directory_with_parents(null);
        } catch (error) {
            if (!error.matches(Gio.IOErrorEnum, Gio.IOErrorEnum.EXISTS))
                console.warn(`Widgets Hoeen: no desktop folder ${this._folder.get_path()}: ${error.message}`);
        }
        try {
            this._monitor = this._folder.monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, null);
            this._monitor.connect('changed', (_monitor, file, other, event) => {
                if (event === Gio.FileMonitorEvent.RENAMED && other)
                    this._renamed(file.get_basename(), other.get_basename());
                this._queueReload();
            });
        } catch (error) {
            console.warn(`Widgets Hoeen: the desktop folder is not watched: ${error.message}`);
        }
    }

    _queueReload() {
        if (this._reloadId)
            return;
        this._reloadId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, RELOAD_MSEC, () => {
            this._reloadId = 0;
            this._reload().catch(error => logError(error, 'Widgets Hoeen: reading the desktop folder'));
            return GLib.SOURCE_REMOVE;
        });
    }

    async _reload() {
        const serial = ++this._serial;
        const infos = [];
        let found = true;
        // what the folder's .hidden lists, read anew each time: GIO's is-hidden keeps the list it read for a few
        // seconds, a name added right after (Windows Apps hides a shortcut its launcher stands for) would be missed
        let hidden = new Set();
        try {
            const [contents] = await this._folder.get_child('.hidden').load_contents_async(this._cancellable);
            hidden = new Set(new TextDecoder().decode(contents).split('\n'));
        } catch (error) {
            if (isCancelled(error))
                return;
        }
        try {
            const enumerator = await this._folder.enumerate_children_async(ATTRIBUTES, Gio.FileQueryInfoFlags.NONE,
                GLib.PRIORITY_DEFAULT, this._cancellable);
            for (;;) {
                const batch = await enumerator.next_files_async(100, GLib.PRIORITY_DEFAULT, this._cancellable);
                if (!batch.length)
                    break;
                infos.push(...batch);
            }
            enumerator.close_async(GLib.PRIORITY_DEFAULT, null).catch(() => {});
        } catch (error) {
            if (isCancelled(error))
                return;
            // gone: nothing to show, but the places are kept for when it is back
            if (!error.matches(Gio.IOErrorEnum, Gio.IOErrorEnum.NOT_FOUND))
                throw error;
            found = false;
        }
        if (serial !== this._serial || !this.layer)
            return;
        this._update(infos, found, hidden);
    }

    _update(infos, found, hidden) {
        const items = new Map();
        for (const info of infos) {
            if (info.get_is_hidden() || info.get_is_backup() || hidden.has(info.get_name()))
                continue;
            const name = info.get_name();
            items.set(name, new Item(this._folder, info, this._appSystem, this._items.get(name)));
        }
        this._items = items;
        this._loaded = found;

        for (const [name, item] of items) {
            const icon = this._icons.get(name);
            if (icon)
                icon.setItem(item);
            else
                this._icons.set(name, this._makeIcon(item));
            this._thumbnail(item);
        }
        for (const [name, icon] of this._icons) {
            if (items.has(name))
                continue;
            if (this._drag?.icons.some(moved => moved.icon === icon))
                this._endDrag();
            this._selection.delete(icon);
            icon.destroy();
            this._icons.delete(name);
        }
        this._syncEntries();
        this.place();
    }

    _makeIcon(item) {
        const icon = new DesktopIcon(item, this._iconSize);
        icon.actor.opacity = 0;
        icon.actor.connect('button-press-event', (_actor, event) => this._onPress(icon, event));
        icon.actor.connect('motion-event', (_actor, event) => this._onMotion(icon, event));
        icon.actor.connect('button-release-event', () => this._onRelease(icon));
        this.layer.add_child(icon.actor);
        return icon;
    }

    // the places: those of files that are gone forgotten (once the folder was read), new files after the others, by
    // name (those made here where they were made)
    _syncEntries() {
        let changed = false;
        if (this._loaded) {
            const count = this._entries.length;
            this._entries = this._entries.filter(entry => this._items.has(entry.name));
            changed = this._entries.length !== count;
        }
        const known = new Set(this._entries.map(entry => entry.name));
        const fresh = [...this._items.values()].filter(item => !known.has(item.name))
            .sort((a, b) => byName(a.displayName, b.displayName));
        for (const item of fresh) {
            this._entries.push({name: item.name, ...this._pending.get(item.name)});
            this._pending.delete(item.name);
            changed = true;
        }
        if (changed)
            this._save();
    }

    _entriesChanged() {
        const text = this._settings.get_string('desktop-icons');
        if (text === this._savedText)
            return;
        this._savedText = text;
        this._entries = parseEntries(text);
        this._syncEntries();
        this.place();
    }

    _save() {
        this._savedText = JSON.stringify(this._entries);
        this._settings.set_string('desktop-icons', this._savedText);
    }

    // renamed in the folder (here, in Files, in a terminal): it keeps its place
    _renamed(from, to) {
        const entry = this._entries.find(other => other.name === from);
        if (entry && !this._entries.some(other => other.name === to)) {
            entry.name = to;
            this._save();
        }
        const icon = this._icons.get(from);
        if (icon && !this._icons.has(to)) {
            this._icons.delete(from);
            this._icons.set(to, icon);
        }
    }

    // where a file about to be made at x, y goes
    _pend(name, at) {
        const spot = at ? this._spotAt(at.x, at.y) : null;
        this._pending.set(name, spot ? {monitor: spot.slots.grid.connector, col: spot.col, row: spot.row} : {});
    }

    // The desktop's first icons were only a setting (desktop-apps): they become launchers in the folder, in the
    // places they had.
    _migrate() {
        const old = parseEntries(this._settings.get_string('desktop-apps'), 'app');
        if (!old.length)
            return;
        this._settings.set_string('desktop-apps', '[]');
        for (const {name: appId, monitor, col, row} of old) {
            if (!this._appSystem.lookup_app(appId) || this._entries.some(entry => entry.name === appId))
                continue;
            this._pending.set(appId, col === undefined ? {} : {monitor, col, row});
            if (!this._folder.get_child(appId).query_exists(null))
                this._makeLauncher(appId).catch(error => logError(error, `Widgets Hoeen: ${appId} to the desktop`));
        }
    }

    /* ---------- app launchers ---------- */

    // an app's launcher on the desktop: one named like the app (as Add to Desktop makes them)
    has(appId) {
        return !!this._items.get(appId)?.isLauncher || this._pending.has(appId);
    }

    // at: where it was dropped (stage coordinates), else the next free slot from the top right; an app already
    // there moves there
    async addApp(appId, at = null) {
        const existing = this._icons.get(appId);
        if (existing) {
            const spot = at ? this._spotAt(at.x, at.y, new Set([existing])) : null;
            const entry = this._entries.find(other => other.name === appId);
            if (spot && entry) {
                Object.assign(entry, {monitor: spot.slots.grid.connector, col: spot.col, row: spot.row});
                this._save();
                this.place();
            }
            return;
        }
        this._pend(appId, at);
        try {
            await this._makeLauncher(appId);
        } catch (error) {
            this._pending.delete(appId);
            const app = this._appSystem.lookup_app(appId);
            Main.notifyError(_('Cannot add “%s” to the desktop').format(app?.get_name() ?? appId), error.message);
        }
        this._queueReload();
    }

    // a copy of the app's launcher, trusted: made here, as GNOME's desktops mark the launchers they make
    async _makeLauncher(appId) {
        const source = this._appSystem.lookup_app(appId)?.app_info?.get_filename();
        if (!source)
            throw new Error(_('The app has no launcher'));
        const [contents] = await Gio.File.new_for_path(source).load_contents_async(null);
        const file = this._folder.get_child(appId);
        await file.replace_contents_bytes_async(new GLib.Bytes(contents), null, false, Gio.FileCreateFlags.NONE, null);
        await this._trust(file, 0o755);
    }

    async _trust(file, mode) {
        const info = new Gio.FileInfo();
        info.set_attribute_string('metadata::trusted', 'true');
        info.set_attribute_uint32('unix::mode', mode);
        await file.set_attributes_async(info, Gio.FileQueryInfoFlags.NONE, GLib.PRIORITY_DEFAULT, null);
    }

    removeApp(appId) {
        const item = this._items.get(appId);
        if (item?.isLauncher)
            this._trash(item);
    }

    /* ---------- thumbnails ---------- */

    _thumbnail(item) {
        const {info} = item;
        if (!this._thumbnailer || item.isFolder || item.isLauncher || item.thumbnail ||
            info.get_attribute_boolean('thumbnail::failed') || info.get_size() > THUMBNAIL_LARGEST)
            return;
        const uri = item.file.get_uri();
        const mime = info.get_content_type();
        const job = `${uri}\n${item.mtime}`;
        if (!mime || !item.mtime || this._thumbnailsTried.has(job))
            return;
        this._thumbnailsTried.add(job);
        if (!this._thumbnailer.can_thumbnail(uri, mime, item.mtime))
            return;
        this._thumbnailJobs.push({uri, mime, mtime: item.mtime});
        this._nextThumbnail();
    }

    // one after the other, each in its thumbnailer's own process
    async _nextThumbnail() {
        if (this._thumbnailing || !this._thumbnailJobs.length)
            return;
        this._thumbnailing = true;
        const {uri, mime, mtime} = this._thumbnailJobs.shift();
        try {
            const pixbuf = await this._thumbnailer.generate_thumbnail_async(uri, mime, this._cancellable);
            await this._thumbnailer.save_thumbnail_async(pixbuf, uri, mtime, this._cancellable);
        } catch (error) {
            if (isCancelled(error))
                return;
            await this._thumbnailer.create_failed_thumbnail_async(uri, mtime, this._cancellable).catch(() => {});
        }
        this._thumbnailing = false;
        if (!this.layer)
            return;
        this._queueReload();
        this._nextThumbnail();
    }

    /* ---------- where the icons are ---------- */

    // after the probe's layout: the shell's font or a stylesheet changed
    _queuePlace() {
        if (this._placeLater)
            return;
        this._placeLater = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this._placeLater = 0;
            this.place();
            return GLib.SOURCE_REMOVE;
        });
    }

    // each icon on its slot, those with a place first; one whose slot is gone or taken (a widget moved there) on the
    // nearest free one, a new one on the first free one
    place() {
        const grids = this._desktop.grids;
        if (!grids?.length)
            return;
        const size = this._size();
        this._slotGrids = grids.map(grid => makeSlots(grid, size));
        this._measure(size);
        const slots = new Slots(this._slotGrids, this._desktop.widgetRects());
        const primary = this._slotGrids[Main.layoutManager.primaryIndex] ?? this._slotGrids[0];
        let found = false;
        const entries = this._entries.filter(entry => this._icons.has(entry.name));
        for (const placed of [true, false]) {
            for (const entry of entries) {
                if ((entry.col !== undefined) !== placed)
                    continue;
                const icon = this._icons.get(entry.name);
                const grid = this._slotGrids.find(other => other.grid.connector === entry.monitor) ?? primary;
                let spot = placed && slots.fits(grid, entry.col, entry.row)
                    ? {slots: grid, col: entry.col, row: entry.row} : null;
                spot ??= slots.free(grid, placed ? entry : null);
                for (const other of this._slotGrids)
                    spot ??= slots.free(other);
                if (!spot) {
                    icon.actor.hide();
                    icon.spot = null;
                    continue;
                }
                slots.take(spot.slots, spot.col, spot.row);
                if (!placed) {
                    Object.assign(entry, {monitor: spot.slots.grid.connector, col: spot.col, row: spot.row});
                    found = true;
                }
                this._moveIcon(icon, spot);
            }
        }
        if (found)
            this._save();
    }

    // The icon and its one-line name sit in the middle of the slot, as wide as the slot and the gap beside it (the
    // name needs it; the image stays in the slot): the outer icons as far from the edges as the widgets are.
    _moveIcon(icon, spot) {
        const rect = slotRect(spot.slots, spot.col, spot.row);
        const width = Math.floor(spot.slots.pitchX);
        const x = Math.round(rect.x + (rect.width - width) / 2);
        const y = Math.round(rect.y + (rect.height - this._contentHeight) / 2);
        const isNew = !icon.spot;
        icon.spot = spot;
        icon.setIconSize(this._iconSize);
        icon.actor.set_width(width);
        icon.actor.show();
        if (isNew) {
            icon.actor.set_position(x, y);
            icon.actor.ease({opacity: 255, duration: MOVE_MSEC, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
        } else if (this._drag?.icon !== icon && (icon.actor.x !== x || icon.actor.y !== y)) {
            icon.actor.ease({x, y, duration: MOVE_MSEC, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
        }
    }

    // the slots the widgets and the icons (but those in `except`) take
    _takenSlots(except = new Set()) {
        const slots = new Slots(this._slotGrids ?? [], this._desktop.widgetRects());
        for (const icon of this._icons.values()) {
            if (!except.has(icon) && icon.spot)
                slots.take(icon.spot.slots, icon.spot.col, icon.spot.row);
        }
        return slots;
    }

    // the slot where an icon (or a drop) at x, y lands: there if free, else the nearest free one on that monitor
    _spotAt(x, y, except = new Set(), slots = this._takenSlots(except)) {
        const grids = this._slotGrids ?? [];
        const slotGrid = grids.find(({grid}) => {
            const {monitor} = grid;
            return x >= monitor.x && x < monitor.x + monitor.width && y >= monitor.y && y < monitor.y + monitor.height;
        }) ?? grids[Main.layoutManager.primaryIndex];
        if (!slotGrid)
            return null;
        // the slot with the gap around it (half on each side)
        const half = (slotGrid.pitchX - slotGrid.width) / 2;
        const fromLeft = Math.floor((x - slotGrid.grid.x + half) / slotGrid.pitchX);
        const col = Math.min(Math.max(slotGrid.cols - 1 - fromLeft, 0), slotGrid.cols - 1);
        const row = Math.min(Math.max(Math.floor((y - slotGrid.grid.y + half) / slotGrid.pitchY), 0), slotGrid.rows - 1);
        return slots.fits(slotGrid, col, row) ? {slots: slotGrid, col, row} : slots.free(slotGrid, {col, row});
    }

    _size() {
        return ICON_SIZES[this._settings.get_string('desktop-icon-size')] ?? ICON_SIZES.medium;
    }

    _syncSizeClass() {
        this.layer.style_class = `hoeen-desktop-icons-${this._sizeName in ICON_SIZES ? this._sizeName : 'medium'}`;
    }

    // The icon as large as the size allows and the lowest slot (of every monitor's) has room for, above its
    // one-line name; how high both are together.
    _measure(size) {
        const scale = scaleFactor();
        const label = this._probe.get_preferred_height(-1)[1];
        const pitch = Math.min(...this._slotGrids.map(slots => slots.pitchY));
        const room = (pitch - label) / scale - 2 * IMAGE_PADDING - SPACING - BELOW;
        this._iconSize = Math.max(16, Math.min(size.icon, 2 * Math.floor(room / 2)));
        this._contentHeight = (this._iconSize + 2 * IMAGE_PADDING + SPACING) * scale + label;
    }

    // another size: each icon in the slot of the new size where it was
    _resize() {
        const from = ICON_SIZES[this._sizeName] ?? ICON_SIZES.medium;
        const to = this._size();
        this._sizeName = this.size;
        this._syncSizeClass();
        for (const entry of this._entries) {
            if (entry.col === undefined)
                continue;
            entry.col = convertSpot(entry.col, from.perCell, to.perCell);
            entry.row = convertSpot(entry.row, from.perCell, to.perCell);
        }
        this._save();
        this.place();
    }

    _clear() {
        this._endDrag();
        this._endBand();
        this._selection.clear();
        for (const icon of this._icons.values())
            icon.destroy();
        this._icons.clear();
    }

    _syncShown() {
        this.layer.visible = this._settings.get_boolean('desktop-icons-shown');
        if (!this.layer.visible) {
            this._endBand();
            this.deselect();
        }
    }

    /* ---------- the desktop's menu: View, Sort By, Refresh, New, Add App Icon ---------- */

    get size() {
        return this._settings.get_string('desktop-icon-size');
    }

    set size(name) {
        if (name in ICON_SIZES)
            this._settings.set_string('desktop-icon-size', name);
    }

    get shown() {
        return this._settings.get_boolean('desktop-icons-shown');
    }

    set shown(shown) {
        this._settings.set_boolean('desktop-icons-shown', shown);
    }

    // like Windows' Sort By: the icons in that order from the top right, column by column ('name', 'size' (folders
    // first), 'type', 'modified' (the newest first))
    sortBy(key) {
        const name = (a, b) => byName(a.displayName, b.displayName);
        const size = item => item.isFolder ? -1 : item.info.get_size();
        const compare = {
            name,
            size: (a, b) => size(a) - size(b) || name(a, b),
            type: (a, b) => byName(a.kind, b.kind) || name(a, b),
            modified: (a, b) => b.mtime - a.mtime || name(a, b),
        }[key] ?? name;
        this._entries = [...this._items.values()].sort(compare).map(item => ({name: item.name}));
        this._save();
        this.place();
    }

    refresh() {
        this._clear();
        this._queueReload();
    }

    // a dialog to choose an app; it goes where the desktop was right-clicked
    pickApp(x, y) {
        const picker = new AppPicker(id => this.addApp(id, {x, y}), id => this.has(id));
        picker.open();
    }

    // New ▸ Folder, Text Document: named first, as in Files, then made where the desktop was right-clicked
    newFolder(x, y) {
        this._new(_('New Folder'), this._freeName(_('New Folder')), null, async file => {
            await file.make_directory_async(GLib.PRIORITY_DEFAULT, null);
        }, {x, y});
    }

    newDocument(x, y) {
        const extension = '.txt';
        this._new(_('New Text Document'), this._freeName(_('New Document'), extension), extension, async file => {
            const stream = await file.create_async(Gio.FileCreateFlags.NONE, GLib.PRIORITY_DEFAULT, null);
            await stream.close_async(GLib.PRIORITY_DEFAULT, null);
        }, {x, y});
    }

    _new(title, name, extension, make, at) {
        const select = extension ? name.length - extension.length : name.length;
        new NameDialog({title, name, select, action: _('Create')}, async chosen => {
            const file = this._folder.get_child_for_display_name(chosen);
            this._pend(file.get_basename(), at);
            try {
                await make(file);
            } catch (error) {
                this._pending.delete(file.get_basename());
                throw error;
            }
            this._queueReload();
        }).open();
    }

    _freeName(base, extension = '') {
        let name = `${base}${extension}`;
        for (let n = 2; this._items.has(name) || this._folder.get_child(name).query_exists(null); n++)
            name = `${base} ${n}${extension}`;
        return name;
    }

    openFolder() {
        this._launchUri(this._folder.get_uri(), _('Desktop'));
    }

    /* ---------- selecting ---------- */

    // only `icon` selected (none: null)
    select(icon) {
        this._setSelection(icon ? [icon] : []);
    }

    deselect() {
        this._setSelection([]);
    }

    _setSelection(icons) {
        const chosen = new Set(icons);
        for (const icon of this._selection) {
            if (!chosen.has(icon))
                icon.setSelected(false);
        }
        for (const icon of chosen) {
            if (!this._selection.has(icon))
                icon.setSelected(true);
        }
        this._selection = chosen;
    }

    // Ctrl+click: in or out of the selection
    _toggle(icon) {
        const icons = new Set(this._selection);
        if (!icons.delete(icon))
            icons.add(icon);
        this._setSelection(icons);
    }

    // the selected icons in the order they are on the desktop (column by column from the top left)
    get _selected() {
        return [...this._selection].filter(icon => icon.spot).sort((a, b) =>
            b.spot.col - a.spot.col || a.spot.row - b.spot.row);
    }

    // the desktop has the keyboard (no window has it after a click on it; the shell takes it back when one gets it)
    takeKeys() {
        if (!global.display.focus_window && this.layer.visible)
            global.stage.set_key_focus(this._keys);
    }

    _onKey(event) {
        const symbol = event.get_key_symbol();
        const ctrl = (event.get_state() & Clutter.ModifierType.CONTROL_MASK) !== 0;
        const icons = this._selected;
        switch (symbol) {
        case Clutter.KEY_Delete:
        case Clutter.KEY_KP_Delete:
            this._trashAll(icons.filter(icon => this._removable(icon.item)));
            return Clutter.EVENT_STOP;
        case Clutter.KEY_Return:
        case Clutter.KEY_KP_Enter:
            this._openAll(icons);
            return Clutter.EVENT_STOP;
        case Clutter.KEY_F2:
            if (icons.length === 1 && this._renamable(icons[0].item))
                this._rename(icons[0].item);
            return Clutter.EVENT_STOP;
        case Clutter.KEY_Escape:
            this.deselect();
            return Clutter.EVENT_STOP;
        case Clutter.KEY_a:
        case Clutter.KEY_A:
            if (!ctrl)
                return Clutter.EVENT_PROPAGATE;
            this._setSelection([...this._icons.values()].filter(icon => icon.spot && icon.actor.visible));
            return Clutter.EVENT_STOP;
        default:
            return Clutter.EVENT_PROPAGATE;
        }
    }

    /* ---------- the selection box ---------- */

    // A press on the empty desktop (the wallpaper, not an icon or a widget: those keep their presses): a drag from
    // there draws the box. The desktop's own click (which leaves the windows) and its menu keep the press.
    _onDesktopPress(event) {
        this._bandStart = null;
        if (event.get_button() !== Clutter.BUTTON_PRIMARY || this._drag || this._band || !this.layer.visible)
            return Clutter.EVENT_PROPAGATE;
        const target = global.stage.get_event_actor(event);
        const group = Main.layoutManager._backgroundGroup;
        if (target !== group && !Main.layoutManager._bgManagers.some(bg => bg.backgroundActor === target))
            return Clutter.EVENT_PROPAGATE;
        const [x, y] = event.get_coords();
        const add = (event.get_state() & Clutter.ModifierType.CONTROL_MASK) !== 0;
        this._bandStart = {x, y, add};
        return Clutter.EVENT_PROPAGATE;
    }

    _onDesktopMotion(event) {
        const start = this._bandStart;
        if (!start || this._band)
            return Clutter.EVENT_PROPAGATE;
        if (!(event.get_state() & Clutter.ModifierType.BUTTON1_MASK)) {
            this._bandStart = null;
            return Clutter.EVENT_PROPAGATE;
        }
        const [x, y] = event.get_coords();
        if (Math.hypot(x - start.x, y - start.y) < DRAG_THRESHOLD)
            return Clutter.EVENT_PROPAGATE;
        this._bandStart = null;
        this._desktop.unfocusWindows();
        this.takeKeys();
        this._menu.close();
        const actor = this._bandActor;
        this.layer.set_child_above_sibling(actor, null);
        actor.show();
        this._band = {x: start.x, y: start.y, base: start.add ? new Set(this._selection) : new Set(),
            grab: global.stage.grab(actor)};
        this._updateBand(x, y);
        return Clutter.EVENT_STOP;
    }

    _onBandMotion(event) {
        if (!this._band)
            return Clutter.EVENT_PROPAGATE;
        this._updateBand(...event.get_coords());
        return Clutter.EVENT_STOP;
    }

    // the box from where the drag began to the pointer, and the icons it touches selected (with Ctrl: besides those
    // selected before)
    _updateBand(x, y) {
        const band = this._band;
        const rect = {x: Math.min(band.x, x), y: Math.min(band.y, y), width: Math.abs(x - band.x),
            height: Math.abs(y - band.y)};
        this._bandActor.set_position(Math.round(rect.x), Math.round(rect.y));
        this._bandActor.set_size(Math.max(Math.round(rect.width), 1), Math.max(Math.round(rect.height), 1));
        const icons = new Set(band.base);
        for (const icon of this._icons.values()) {
            if (icon.spot && icon.actor.visible && overlaps(rect, icon.bounds(this._contentHeight)))
                icons.add(icon);
        }
        this._setSelection(icons);
    }

    _endBand() {
        const band = this._band;
        if (!band)
            return Clutter.EVENT_PROPAGATE;
        this._band = null;
        band.grab?.dismiss();
        this._bandActor.hide();
        return Clutter.EVENT_STOP;
    }

    /* ---------- clicks and moving ---------- */

    _onPress(icon, event) {
        const button = event.get_button();
        const [x, y] = event.get_coords();
        const ctrl = (event.get_state() & Clutter.ModifierType.CONTROL_MASK) !== 0;
        this._desktop.unfocusWindows();
        this.takeKeys();
        if (button === Clutter.BUTTON_SECONDARY) {
            // beside the selection: only this one, as on Windows
            if (!this._selection.has(icon))
                this.select(icon);
            this._openMenu(icon, x, y);
            return Clutter.EVENT_STOP;
        }
        if (button !== Clutter.BUTTON_PRIMARY || this._drag)
            return Clutter.EVENT_PROPAGATE;
        if (this._isDoubleClick(icon, event.get_time(), x, y)) {
            this.select(icon);
            this._open(icon);
            return Clutter.EVENT_STOP;
        }
        if (ctrl) {
            this._toggle(icon);
            if (!this._selection.has(icon))
                return Clutter.EVENT_STOP;
        } else if (!this._selection.has(icon)) {
            this.select(icon);
        }
        // the selected icons move with it; a click on one of them without moving leaves only it selected
        const icons = [icon, ...[...this._selection].filter(other => other !== icon && other.spot)];
        this._drag = {icon, x, y, moved: false, spots: null, folder: null, collapse: !ctrl,
            icons: icons.map(other => ({icon: other, startX: other.actor.x, startY: other.actor.y})),
            grab: global.stage.grab(icon.actor)};
        return Clutter.EVENT_STOP;
    }

    // a second press on the same icon, soon enough (the mouse's double-click setting) and near enough (GNOME 51's
    // Clutter events no longer count clicks)
    _isDoubleClick(icon, time, x, y) {
        const last = this._lastClick;
        const double = last?.icon === icon && time - last.time <= this._mouseSettings.get_int('double-click') &&
            Math.hypot(x - last.x, y - last.y) <= St.Settings.get().drag_threshold * scaleFactor();
        this._lastClick = double ? null : {icon, time, x, y};
        return double;
    }

    _onMotion(icon, event) {
        const drag = this._drag;
        if (drag?.icon !== icon)
            return Clutter.EVENT_PROPAGATE;
        const [x, y] = event.get_coords();
        const dx = x - drag.x, dy = y - drag.y;
        if (!drag.moved) {
            if (Math.hypot(dx, dy) < DRAG_THRESHOLD)
                return Clutter.EVENT_STOP;
            drag.moved = true;
            for (const {icon: moved} of [...drag.icons].reverse()) {
                moved.actor.remove_all_transitions();
                moved.actor.opacity = 255;
                this.layer.set_child_above_sibling(moved.actor, null);
            }
        }
        for (const moved of drag.icons)
            moved.icon.actor.set_position(moved.startX + dx, moved.startY + dy);
        // a folder under the pointer takes them; else the icon's middle decides where it lands, the others land as
        // far from it as they were
        const moving = new Set(drag.icons.map(moved => moved.icon));
        const folder = this._folderAt(x, y, moving);
        if (folder !== drag.folder) {
            drag.folder?.setDropTarget(false);
            folder?.setDropTarget(true);
            drag.folder = folder;
        }
        drag.spots = folder ? null : this._landing(drag, moving);
        this._showDrops(drag.spots);
        return Clutter.EVENT_STOP;
    }

    // where the dragged icons land: the one held where its middle is (or the nearest free slot), the others on its
    // monitor as far from it as they were from it (or the nearest free slot to that)
    _landing(drag, moving) {
        const leader = drag.icon;
        const slots = this._takenSlots(moving);
        const spot = this._spotAt(leader.actor.x + leader.actor.width / 2, leader.actor.y + leader.actor.height / 2,
            moving, slots);
        if (!spot)
            return null;
        slots.take(spot.slots, spot.col, spot.row);
        const spots = new Map([[leader, spot]]);
        const from = leader.spot ?? spot;
        for (const {icon} of drag.icons) {
            if (icon === leader || !icon.spot)
                continue;
            const near = {col: icon.spot.col + spot.col - from.col, row: icon.spot.row + spot.row - from.row};
            let other = slots.fits(spot.slots, near.col, near.row) ? {slots: spot.slots, ...near}
                : slots.free(spot.slots, near);
            for (const grid of this._slotGrids)
                other ??= slots.free(grid);
            if (!other)
                continue;
            slots.take(other.slots, other.col, other.row);
            spots.set(icon, other);
        }
        return spots;
    }

    _folderAt(x, y, except) {
        for (const icon of this._icons.values()) {
            if (except.has(icon) || !icon.item.isFolder || !icon.actor.visible)
                continue;
            const [ok, ax, ay] = icon.actor.transform_stage_point(x, y);
            if (ok && ax >= 0 && ay >= 0 && ax < icon.actor.width && ay < icon.actor.height)
                return icon;
        }
        return null;
    }

    _onRelease(icon) {
        const drag = this._drag;
        if (drag?.icon !== icon)
            return Clutter.EVENT_PROPAGATE;
        this._endDrag();
        if (drag.moved && drag.folder) {
            for (const {icon: moved} of drag.icons)
                this._moveInto(moved.item, drag.folder.item);
        } else if (drag.moved && drag.spots) {
            for (const [moved, spot] of drag.spots) {
                const entry = this._entries.find(other => other.name === moved.item.name);
                if (entry)
                    Object.assign(entry, {monitor: spot.slots.grid.connector, col: spot.col, row: spot.row});
            }
            this._save();
        } else if (!drag.moved && drag.collapse) {
            this.select(icon);
        }
        // also when nothing changed: back onto their slots
        this.place();
        return Clutter.EVENT_STOP;
    }

    _endDrag() {
        const drag = this._drag;
        if (!drag)
            return;
        this._drag = null;
        drag.grab?.dismiss();
        drag.folder?.setDropTarget(false);
        this._showDrops(null);
    }

    // a slot with half the gap around it lit where each dragged icon will land
    _showDrops(spots) {
        const rects = spots ? [...spots.values()].map(spot => dropRect(spot.slots, spot.col, spot.row)) : [];
        while (this._drops.length < rects.length) {
            const drop = new St.Widget({style_class: 'hoeen-desktop-icon-drop', visible: false});
            this.layer.add_child(drop);
            this._drops.push(drop);
        }
        this._drops.forEach((drop, i) => {
            const rect = rects[i];
            if (!rect) {
                drop.hide();
                return;
            }
            drop.set_position(rect.x, rect.y);
            drop.set_size(rect.width, rect.height);
            drop.show();
            this.layer.set_child_below_sibling(drop, null);
        });
    }

    /* ---------- what an icon does ---------- */

    _open(icon) {
        icon.actor.ease({
            opacity: 120,
            duration: 120,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onComplete: () => icon.actor.ease({opacity: 255, duration: 240, mode: Clutter.AnimationMode.EASE_OUT_QUAD}),
        });
        const {item} = icon;
        if (item.isLauncher)
            this._launch(item);
        else
            this._launchUri(item.file.get_uri(), item.displayName);
    }

    _openAll(icons) {
        for (const icon of icons)
            this._open(icon);
    }

    _launch(item) {
        if (item.app) {
            item.app.activate();
            return;
        }
        if (!item.trusted) {
            new TrustDialog(item, () => this._allow(item, true)).open();
            return;
        }
        try {
            item.appInfo.launch([], global.create_app_launch_context(0, -1));
        } catch (error) {
            Main.notifyError(_('Cannot open “%s”').format(item.displayName), error.message);
        }
    }

    // Allow Launching: trusted and executable (as GNOME's desktops mark it), then it runs without asking
    async _allow(item, launch) {
        try {
            await this._trust(item.file, (item.info.get_attribute_uint32('unix::mode') & 0o7777) | 0o100);
        } catch (error) {
            Main.notifyError(_('Cannot allow “%s” to open').format(item.displayName), error.message);
            return;
        }
        this._queueReload();
        if (launch) {
            try {
                item.appInfo.launch([], global.create_app_launch_context(0, -1));
            } catch (error) {
                Main.notifyError(_('Cannot open “%s”').format(item.displayName), error.message);
            }
        }
    }

    // a file or folder with its default app (folders: Files)
    _launchUri(uri, name) {
        Gio.AppInfo.launch_default_for_uri_async(uri, global.create_app_launch_context(0, -1), null, (_o, result) => {
            try {
                Gio.AppInfo.launch_default_for_uri_finish(result);
            } catch (error) {
                Main.notifyError(_('Cannot open “%s”').format(name), error.message);
            }
        });
    }

    _openWith(item, appInfo) {
        try {
            appInfo.launch([item.file], global.create_app_launch_context(0, -1));
        } catch (error) {
            Main.notifyError(_('Cannot open “%s”').format(item.displayName), error.message);
        }
    }

    // Files opens the desktop folder with the items selected
    _showInFiles(items) {
        const uris = items.map(item => item.file.get_uri());
        Gio.DBus.session.call('org.freedesktop.FileManager1', '/org/freedesktop/FileManager1',
            'org.freedesktop.FileManager1', 'ShowItems', new GLib.Variant('(ass)', [uris, '']),
            null, Gio.DBusCallFlags.NONE, -1, null, (connection, result) => {
                try {
                    connection.call_finish(result);
                } catch {
                    this.openFolder();
                }
            });
    }

    _rename(item) {
        const name = item.info.get_edit_name() || item.info.get_display_name();
        const dot = item.isFolder ? -1 : name.lastIndexOf('.');
        new NameDialog({title: _('Rename “%s”').format(name), name, select: dot > 0 ? dot : name.length,
            action: _('Rename')}, async chosen => {
            if (chosen === name)
                return;
            const renamed = await item.file.set_display_name_async(chosen, GLib.PRIORITY_DEFAULT, null);
            this._renamed(item.name, renamed.get_basename());
            this._queueReload();
        }).open();
    }

    _renamable(item) {
        return !item.isLauncher && item.info.get_attribute_boolean('access::can-rename');
    }

    // to the trash, a launcher off the desktop
    _removable(item) {
        return item.isLauncher || item.info.get_attribute_boolean('access::can-trash');
    }

    async _trashAll(icons) {
        const items = icons.map(icon => icon.item);
        if (!await this._vaultsMayGo(items))
            return;
        for (const item of items)
            this._trash(item);
    }

    // Passwords keeps password vaults (KeePass files) from going by mistake: when one is among the items or in their
    // folders, it asks twice, and for its password when its setting says so; as Files asks it. Its exit status: 0 yes,
    // 10 no, 11 it couldn't ask; another one is a Passwords older than that, which doesn't ask
    async _vaultsMayGo(items) {
        const paths = items.filter(item => !item.isLauncher).map(item => item.file.get_path()).filter(path => path);
        const guard = GLib.find_program_in_path('hoeen-passwords');
        if (!paths.length || !guard)
            return true;
        try {
            const process = Gio.Subprocess.new([guard, '--confirm-delete', '--trash', '--', ...paths],
                Gio.SubprocessFlags.STDERR_PIPE);
            const [, errors] = await process.communicate_utf8_async(null, null);
            const status = process.get_if_exited() ? process.get_exit_status() : 11;
            if (status === 11) {
                Main.notifyError(_('Not moved to the trash'),
                    _('Passwords could not ask about the password vault: %s')
                        .format((errors ?? '').trim().split('\n').pop()));
                return false;
            }
            return status !== 10;
        } catch (error) {
            Main.notifyError(_('Not moved to the trash'), error.message);
        }
        return false;
    }

    async _trash(item) {
        try {
            await item.file.trash_async(GLib.PRIORITY_DEFAULT, null);
        } catch (error) {
            // a launcher is only a copy: where there is no trash it goes for good
            if (item.isLauncher && error.matches(Gio.IOErrorEnum, Gio.IOErrorEnum.NOT_SUPPORTED))
                await item.file.delete_async(GLib.PRIORITY_DEFAULT, null).catch(e => this._cannotRemove(item, e));
            else
                this._cannotRemove(item, error);
        }
        this._queueReload();
    }

    _cannotRemove(item, error) {
        Main.notifyError(_('Cannot move “%s” to the trash').format(item.displayName), error.message);
    }

    async _moveInto(item, folder) {
        const target = folder.file.get_child(item.name);
        try {
            await item.file.move_async(target, Gio.FileCopyFlags.NOFOLLOW_SYMLINKS, GLib.PRIORITY_DEFAULT, null, null);
        } catch (error) {
            Main.notifyError(_('Cannot move “%s” into “%s”').format(item.displayName, folder.displayName),
                error.message);
        }
        this._queueReload();
    }

    // like Windows' and Files' item menu; for several selected, what can be done with all of them
    _openMenu(icon, x, y) {
        const {item} = icon;
        const menu = this._menu;
        menu.removeAll();
        Main.layoutManager.setDummyCursorGeometry(x, y, 0, 0);
        const selected = this._selected;
        if (selected.length > 1 && this._selection.has(icon)) {
            menu.addAction(_('Open'), () => this._openAll(selected));
            menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
            menu.addAction(_('Show in Files'), () => this._showInFiles(selected.map(other => other.item)));
            const removable = selected.filter(other => this._removable(other.item));
            if (removable.length) {
                const launchers = removable.every(other => other.item.isLauncher);
                menu.addAction(launchers ? _('Remove from Desktop') : _('Move to Trash'),
                    () => this._trashAll(removable));
            }
            menu.open(true);
            return;
        }
        menu.addAction(_('Open'), () => this._open(icon));
        if (item.isLauncher) {
            if (item.app?.can_open_new_window())
                menu.addAction(_('New Window'), () => item.app.open_new_window(-1));
            if (!item.mayLaunch)
                menu.addAction(_('Allow Launching'), () => this._allow(item, false));
            const id = item.app?.get_id();
            if (id && global.settings.is_writable('favorite-apps')) {
                const favorites = AppFavorites.getAppFavorites();
                menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
                menu.addAction(favorites.isFavorite(id) ? _('Unpin from Dash') : _('Pin to Dash'), () => {
                    if (favorites.isFavorite(id))
                        favorites.removeFavorite(id);
                    else
                        favorites.addFavorite(id);
                });
            }
        } else if (!item.isFolder) {
            const type = item.info.get_content_type();
            const apps = type ? Gio.AppInfo.get_recommended_for_type(type).filter(app => app.should_show())
                .slice(0, OPEN_WITH_MOST) : [];
            if (apps.length) {
                const openWith = new PopupMenu.PopupSubMenuMenuItem(_('Open With'));
                for (const app of apps)
                    openWith.menu.addAction(app.get_name(), () => this._openWith(item, app));
                menu.addMenuItem(openWith);
            }
        }
        menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        menu.addAction(_('Show in Files'), () => this._showInFiles([item]));
        if (this._renamable(item))
            menu.addAction(_('Rename…'), () => this._rename(item));
        if (this._removable(item))
            menu.addAction(item.isLauncher ? _('Remove from Desktop') : _('Move to Trash'),
                () => this._trashAll([icon]));
        menu.open(true);
    }

    /* ---------- "Add to Desktop" in the apps' menus, and drops from the dock ---------- */

    // GNOME's app menu (the app grid's icons, the dash's and the dock's): an item after "Pin to Dash"
    _injectAppMenu() {
        this._injections = new InjectionManager();
        const icons = this;
        this._injections.overrideMethod(AppMenu.prototype, 'open', original => function (...args) {
            icons._syncMenuItem(this);
            return original.apply(this, args);
        });
    }

    _syncMenuItem(menu) {
        let item = menu._hoeenDesktopItem;
        if (!item) {
            item = new PopupMenu.PopupMenuItem('');
            item.connect('activate', () => {
                const id = menu._app?.get_id();
                if (!id || !this._icons)
                    return;
                if (this.has(id))
                    this.removeApp(id);
                else
                    this.addApp(id);
            });
            item.connect('destroy', () => {
                this._menuItems.delete(item);
                delete menu._hoeenDesktopItem;
            });
            const items = menu._getMenuItems();
            const after = menu._toggleFavoriteItem ? items.indexOf(menu._toggleFavoriteItem) : -1;
            menu.addMenuItem(item, after >= 0 ? after + 1 : undefined);
            menu._hoeenDesktopItem = item;
            this._menuItems.add(item);
        }
        const app = menu._app;
        item.visible = !!app?.app_info && !app.is_window_backed();
        if (item.visible)
            item.label.text = this.has(app.get_id()) ? _('Remove from Desktop') : _('Add to Desktop');
        this._syncUninstallItem(menu);
    }

    // a Windows app (Windows Apps Hoeen's launchers, hoeen-windows-<name>.desktop; not the hidden ones of its other
    // programs, <name>--<program>): Uninstall, after App Details, as Windows' Start menu has it; Windows Apps asks
    // and runs the app's own uninstaller
    _syncUninstallItem(menu) {
        let item = menu._hoeenUninstallItem;
        if (!item) {
            item = new PopupMenu.PopupMenuItem(_('Uninstall'));
            item.connect('activate', () => {
                const id = menu._app?.get_id();
                if (!id)
                    return;
                try {
                    Gio.AppInfo.create_from_commandline(`hoeen-windows-apps --uninstall ${GLib.shell_quote(id)}`,
                        'Windows Apps', Gio.AppInfoCreateFlags.NONE).launch([], global.create_app_launch_context(0, -1));
                } catch (error) {
                    Main.notifyError(_('Cannot uninstall “%s”').format(menu._app.get_name()), error.message);
                }
            });
            item.connect('destroy', () => {
                this._menuItems.delete(item);
                delete menu._hoeenUninstallItem;
            });
            const items = menu._getMenuItems();
            const after = menu._detailsItem ? items.indexOf(menu._detailsItem) : -1;
            menu.addMenuItem(item, after >= 0 ? after + 1 : undefined);
            menu._hoeenUninstallItem = item;
            this._menuItems.add(item);
        }
        const id = menu._app?.get_id() ?? '';
        item.visible = id.startsWith('hoeen-windows-') && !id.includes('--') &&
            GLib.find_program_in_path('hoeen-windows-apps') !== null;
    }

    // an app dragged from the dock (or the dash) and let go over the desktop: the desktop's actors (wallpapers,
    // widgets, icons) all sit in the background group, which takes the drop
    _acceptDrops() {
        const group = Main.layoutManager._backgroundGroup;
        this._previousDelegate = group._delegate;
        group._delegate = {
            handleDragOver: source => source?.app?.app_info ? DND.DragMotionResult.COPY_DROP
                : DND.DragMotionResult.CONTINUE,
            acceptDrop: (source, _actor, x, y) => {
                const id = source?.app?.app_info ? source.app.get_id() : null;
                if (!id)
                    return false;
                this.addApp(id, {x, y});
                return true;
            },
        };
    }

    destroy() {
        this._cancellable.cancel();
        if (this._reloadId)
            GLib.source_remove(this._reloadId);
        this._reloadId = 0;
        if (this._placeLater)
            GLib.source_remove(this._placeLater);
        this._placeLater = 0;
        this._monitor?.cancel();
        this._monitor = null;
        this._endDrag();
        this._endBand();
        Main.layoutManager._backgroundGroup.disconnectObject(this);
        this._injections.clear();
        this._injections = null;
        for (const item of [...this._menuItems])
            item.destroy();
        this._menuItems.clear();
        const group = Main.layoutManager._backgroundGroup;
        if (this._previousDelegate === undefined)
            delete group._delegate;
        else
            group._delegate = this._previousDelegate;
        this._appSystem.disconnectObject(this);
        this._settings.disconnectObject(this);
        this._menu.destroy();
        this._menu = null;
        this._menuManager = null;
        this._icons.clear();
        this._icons = null;
        this.layer.destroy();
        this.layer = null;
    }
}
