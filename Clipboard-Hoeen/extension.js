// Clipboard Hoeen: the clipboard's history, like Windows' Win+V. Super+V shows what was copied (text and pictures),
// newest first; clicking an entry (or Enter) puts it back into the clipboard and pastes it into the window in front.
// Entries can be pinned: those stay (also through a restart), all others are kept in memory only and are gone when the
// session ends. A password copied by an app that marks it as secret (Passwords, KeePassXC: the clipboard's
// x-kde-passwordManagerHint) is never kept.

import Clutter from 'gi://Clutter';
import Cogl from 'gi://Cogl';
import GdkPixbuf from 'gi://GdkPixbuf';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Pango from 'gi://Pango';
import Shell from 'gi://Shell';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {ensureActorVisibleInScrollView} from 'resource:///org/gnome/shell/misc/animationUtils.js';
import {Extension, gettext as _} from 'resource:///org/gnome/shell/extensions/extension.js';

const SECRET_HINT = 'x-kde-passwordManagerHint';
const SECRET_RESTORE_US = 2 * GLib.USEC_PER_SEC;    // GNOME puts a quitting app's copy back at once
const TEXT_TYPES = ['text/plain;charset=utf-8', 'text/plain', 'UTF8_STRING', 'STRING', 'TEXT'];
const MAX_TEXT = 512 * 1024;            // longer text isn't kept (characters)
const MAX_IMAGE = 16 * 1024 * 1024;     // nor a bigger picture (bytes)
const MAX_IMAGES = 5;                   // pictures among the entries not pinned: the oldest go first
const PREVIEW_LINES = 4;
const PREVIEW_CHARS = 240;
const PICTURE_WIDTH = 300;           // a picture's preview fits into this
const PICTURE_HEIGHT = 110;
const PASTE_DELAY_MS = 150;             // after the popup let go of the keyboard, before the paste keys
const KEY_STEP_MS = 25;
// windows that paste with Ctrl+Shift+V
const TERMINALS = /terminal|console|ptyxis|kgx|kitty|alacritty|foot|wezterm|konsole|xterm|tilix|blackbox/i;

const BLUR_ROUNDS = (Shell.BlurEffect?.list_properties?.() ?? []).some(property => property.name === 'corner-radius');

// a PNG's size from its header (no decoding)
function pngSize(bytes) {
    const data = bytes.toArray();
    if (data.length < 24 || data[1] !== 0x50 || data[2] !== 0x4e || data[3] !== 0x47)
        return null;
    const word = at => ((data[at] << 24) | (data[at + 1] << 16) | (data[at + 2] << 8) | data[at + 3]) >>> 0;
    return [word(16), word(20)];
}

// a picture's preview, its size kept: made once per entry, in a thread (a screenshot may be large)
function pictureActor(entry) {
    const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
    const actor = new St.Widget({style_class: 'clipboard-hoeen-picture', x_align: Clutter.ActorAlign.START});
    let gone = false;
    actor.connect('destroy', () => (gone = true));
    const show = thumb => {
        actor.set({content: thumb.content, width: thumb.width / scale, height: thumb.height / scale});
    };
    if (entry.thumb) {
        show(entry.thumb);
        return actor;
    }
    const size = pngSize(entry.bytes);
    if (size) {
        const fit = Math.min(1, PICTURE_WIDTH / size[0], PICTURE_HEIGHT / size[1]);
        actor.set_size(Math.max(1, Math.round(size[0] * fit)), Math.max(1, Math.round(size[1] * fit)));
    }
    const stream = Gio.MemoryInputStream.new_from_bytes(entry.bytes);
    GdkPixbuf.Pixbuf.new_from_stream_at_scale_async(stream, PICTURE_WIDTH * scale, PICTURE_HEIGHT * scale, true, null,
        (_source, result) => {
            try {
                const pixbuf = GdkPixbuf.Pixbuf.new_from_stream_finish(result);
                const content = St.ImageContent.new_with_preferred_size(pixbuf.width, pixbuf.height);
                content.set_bytes(global.stage.context.get_backend().get_cogl_context(), pixbuf.read_pixel_bytes(),
                    pixbuf.has_alpha ? Cogl.PixelFormat.RGBA_8888 : Cogl.PixelFormat.RGB_888,
                    pixbuf.width, pixbuf.height, pixbuf.rowstride);
                entry.thumb = {content, width: pixbuf.width, height: pixbuf.height};
                if (!gone)
                    show(entry.thumb);
            } catch (e) {
                console.warn(`Clipboard Hoeen: no preview of a picture: ${e.message}`);
            }
        });
    return actor;
}

function previewText(text) {
    const lines = text.replace(/\r\n?/g, '\n').replace(/\t/g, '    ').split('\n');
    while (lines.length > 1 && !lines[0].trim())
        lines.shift();
    while (lines.length > 1 && !lines[lines.length - 1].trim())
        lines.pop();
    const shown = lines.slice(0, PREVIEW_LINES)
        .map(line => (line.length > PREVIEW_CHARS ? `${line.slice(0, PREVIEW_CHARS)}…` : line))
        .join('\n');
    return [shown, Math.max(0, lines.length - PREVIEW_LINES)];
}

function age(time) {
    const minutes = Math.floor((Date.now() - time) / 60000);
    if (minutes < 1)
        return _('Just now');
    if (minutes < 60)
        return _('%d min ago').format(minutes);
    if (minutes < 24 * 60)
        return _('%d h ago').format(Math.floor(minutes / 60));
    return GLib.DateTime.new_from_unix_local(Math.floor(time / 1000)).format('%x');
}

// ---------- what was copied ----------

class History {
    constructor(settings, dir) {
        this._settings = settings;
        this._dir = dir;
        this._nextId = 1;
        this.entries = [];      // newest first; pinned ones among them, where they were
        this._load();
    }

    _entry(kind, value, pinned = false) {
        return {
            id: this._nextId++,
            kind,
            text: kind === 'text' ? value : null,
            bytes: kind === 'image' ? value : null,
            time: Date.now(),
            pinned,
            thumb: null,
        };
    }

    _same(entry, kind, value) {
        if (entry.kind !== kind)
            return false;
        return kind === 'text' ? entry.text === value : entry.bytes.equal(value);
    }

    add(kind, value) {
        const index = this.entries.findIndex(entry => this._same(entry, kind, value));
        let entry;
        if (index >= 0) {
            [entry] = this.entries.splice(index, 1);
            entry.time = Date.now();
        } else {
            entry = this._entry(kind, value);
        }
        this.entries.unshift(entry);
        this.trim();
    }

    trim() {
        const size = this._settings.get_int('history-size');
        let kept = 0, images = 0;
        this.entries = this.entries.filter(entry => {
            if (entry.pinned)
                return true;
            kept++;
            if (entry.kind === 'image')
                images++;
            return kept <= size && (entry.kind !== 'image' || images <= MAX_IMAGES);
        });
    }

    remove(entry) {
        this.entries = this.entries.filter(other => other !== entry);
        if (entry.pinned)
            this._save();
    }

    // as Windows does: what is pinned stays
    clear() {
        this.entries = this.entries.filter(entry => entry.pinned);
    }

    pin(entry) {
        entry.pinned = !entry.pinned;
        this.trim();
        this._save();
    }

    // pinned entries: pinned.json in the extension's data folder, pictures beside it; only this user can read them
    _load() {
        try {
            const [, contents] = GLib.file_get_contents(GLib.build_filenamev([this._dir, 'pinned.json']));
            for (const saved of JSON.parse(new TextDecoder().decode(contents))) {
                if (saved.kind === 'text' && typeof saved.text === 'string') {
                    this.entries.push(this._entry('text', saved.text, true));
                } else if (saved.kind === 'image' && /^pin-\d+\.png$/.test(saved.file ?? '')) {
                    const [, data] = GLib.file_get_contents(GLib.build_filenamev([this._dir, saved.file]));
                    this.entries.push(this._entry('image', new GLib.Bytes(data), true));
                }
            }
        } catch (e) {
            if (!e.matches?.(GLib.FileError, GLib.FileError.NOENT))
                console.warn(`Clipboard Hoeen: pinned entries not read: ${e.message}`);
        }
    }

    _save() {
        try {
            GLib.mkdir_with_parents(this._dir, 0o700);
            const saved = [], files = new Set();
            for (const entry of this.entries.filter(other => other.pinned)) {
                if (entry.kind === 'text') {
                    saved.push({kind: 'text', text: entry.text});
                } else {
                    const file = `pin-${saved.length}.png`;
                    GLib.file_set_contents_full(GLib.build_filenamev([this._dir, file]), entry.bytes.toArray(),
                        GLib.FileSetContentsFlags.CONSISTENT, 0o600);
                    files.add(file);
                    saved.push({kind: 'image', file});
                }
            }
            GLib.file_set_contents_full(GLib.build_filenamev([this._dir, 'pinned.json']),
                JSON.stringify(saved), GLib.FileSetContentsFlags.CONSISTENT, 0o600);
            // pictures no longer pinned
            const dir = Gio.File.new_for_path(this._dir);
            const children = dir.enumerate_children('standard::name', Gio.FileQueryInfoFlags.NONE, null);
            let info;
            while ((info = children.next_file(null))) {
                const name = info.get_name();
                if (/^pin-\d+\.png$/.test(name) && !files.has(name))
                    dir.get_child(name).delete(null);
            }
            children.close(null);
        } catch (e) {
            console.warn(`Clipboard Hoeen: pinned entries not saved: ${e.message}`);
        }
    }
}

// ---------- the popup ----------

class HistoryPopup {
    constructor(extension) {
        this._extension = extension;
        this._backdrop = null;
    }

    get isOpen() {
        return this._backdrop !== null;
    }

    toggle() {
        if (this.isOpen)
            this.close();
        else
            this.open();
    }

    open() {
        if (this.isOpen || Main.sessionMode.isLocked)
            return;
        const monitor = Main.layoutManager.currentMonitor ?? Main.layoutManager.primaryMonitor;
        if (!monitor)
            return;

        // all of the screen: a click beside the card closes it
        this._backdrop = new St.Widget({reactive: true, name: 'clipboard-hoeen'});
        this._backdrop.add_constraint(new Clutter.BindConstraint({
            source: global.stage,
            coordinate: Clutter.BindCoordinate.ALL,
        }));
        this._backdrop.connect('button-press-event', (_actor, event) => {
            const [x, y] = event.get_coords();
            const [left, top] = this._card.get_transformed_position();
            const [width, height] = this._card.get_transformed_size();
            if (x < left || x > left + width || y < top || y > top + height)
                this.close();
            return Clutter.EVENT_PROPAGATE;
        });
        Main.layoutManager.uiGroup.add_child(this._backdrop);

        this._card = new St.BoxLayout({
            style_class: 'clipboard-hoeen-card',
            orientation: Clutter.Orientation.VERTICAL,
            reactive: true,
        });
        if (BLUR_ROUNDS) {
            const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
            this._card.add_effect(new Shell.BlurEffect({
                mode: Shell.BlurMode.BACKGROUND,
                radius: 40 * scale,
                brightness: 0.75,
                corner_radius: 24 * scale,
            }));
        } else {
            this._card.add_style_class_name('solid');
        }
        this._backdrop.add_child(this._card);

        const header = new St.BoxLayout({style_class: 'clipboard-hoeen-header'});
        header.add_child(new St.Label({
            text: _('Clipboard'),
            style_class: 'clipboard-hoeen-title',
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
        }));
        this._clearButton = new St.Button({label: _('Clear All'), style_class: 'clipboard-hoeen-clear', can_focus: true});
        this._clearButton.connect('clicked', () => {
            this._extension.history.clear();
            this._refresh();
            this._search.grab_key_focus();
        });
        header.add_child(this._clearButton);
        this._card.add_child(header);

        this._search = new St.Entry({
            style_class: 'clipboard-hoeen-search',
            hint_text: _('Search'),
            can_focus: true,
            x_expand: true,
            primary_icon: new St.Icon({icon_name: 'edit-find-symbolic', style_class: 'clipboard-hoeen-search-icon'}),
        });
        this._search.clutter_text.connect('text-changed', () => this._refresh());
        this._search.clutter_text.connect('activate', () => {
            const [first] = this._buttons;
            if (first)
                this._choose(first._entry);
        });
        this._card.add_child(this._search);

        this._list = new St.BoxLayout({style_class: 'clipboard-hoeen-list', orientation: Clutter.Orientation.VERTICAL});
        this._scroll = new St.ScrollView({
            style_class: 'clipboard-hoeen-scroll',
            hscrollbar_policy: St.PolicyType.NEVER,
            vscrollbar_policy: St.PolicyType.AUTOMATIC,
            overlay_scrollbars: true,
            x_expand: true,
        });
        this._scroll.set_child(this._list);
        this._card.add_child(this._scroll);

        this._empty = new St.Label({style_class: 'clipboard-hoeen-empty', x_align: Clutter.ActorAlign.CENTER});
        this._empty.clutter_text.set({line_wrap: true, ellipsize: Pango.EllipsizeMode.NONE});
        this._card.add_child(this._empty);

        this._card.connect('key-press-event', this._onKeyPress.bind(this));
        this._refresh();

        // a bit above the middle of the screen the pointer is on, like the Search window
        const [, width] = this._card.get_preferred_width(-1);
        this._card.set_position(
            Math.round(monitor.x + (monitor.width - width) / 2),
            Math.round(monitor.y + monitor.height * 0.16));

        this._grab = Main.pushModal(this._backdrop, {actionMode: Shell.ActionMode.POPUP});
        // GNOME 51's grabs say whether another one took over (before: which devices they hold)
        const lost = this._grab.is_revoked?.() ??
            ((this._grab.get_seat_state?.() ?? Clutter.GrabState.KEYBOARD) & Clutter.GrabState.KEYBOARD) === 0;
        if (lost) {
            this.close();
            return;
        }
        this._search.grab_key_focus();

        this._card.set_pivot_point(0.5, 0);
        this._card.set({opacity: 0, scale_x: 0.96, scale_y: 0.96});
        this._card.ease({opacity: 255, scale_x: 1, scale_y: 1, duration: 160, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
    }

    close() {
        if (!this.isOpen)
            return;
        if (this._grab) {
            Main.popModal(this._grab);
            this._grab = null;
        }
        this._backdrop.destroy();
        this._backdrop = null;
        this._card = this._search = this._list = this._scroll = this._empty = this._clearButton = null;
        this._buttons = [];
    }

    _refresh() {
        const history = this._extension.history;
        const query = this._search.get_text().trim().toLowerCase();
        this._list.destroy_all_children();
        this._buttons = [];

        const shown = history.entries.filter(entry =>
            !query || (entry.kind === 'text' && entry.text.toLowerCase().includes(query)));
        const pinned = shown.filter(entry => entry.pinned);
        const recent = shown.filter(entry => !entry.pinned);
        if (pinned.length) {
            this._list.add_child(new St.Label({text: _('Pinned'), style_class: 'clipboard-hoeen-section'}));
            pinned.forEach(entry => this._list.add_child(this._row(entry)));
            if (recent.length)
                this._list.add_child(new St.Label({text: _('Recent'), style_class: 'clipboard-hoeen-section'}));
        }
        recent.forEach(entry => this._list.add_child(this._row(entry)));

        this._scroll.visible = shown.length > 0;
        this._clearButton.visible = history.entries.some(entry => !entry.pinned);
        this._empty.visible = shown.length === 0;
        if (query)
            this._empty.text = _('Nothing copied contains “%s”.').format(query);
        else
            this._empty.text = _('Nothing copied yet.\nWhat you copy shows up here.');
    }

    _row(entry) {
        const row = new St.BoxLayout({style_class: 'clipboard-hoeen-row', x_expand: true});
        const button = new St.Button({style_class: 'clipboard-hoeen-item', can_focus: true, x_expand: true});
        button._entry = entry;
        const content = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, x_expand: true});
        let detail;
        if (entry.kind === 'image') {
            content.add_child(pictureActor(entry));
            const size = pngSize(entry.bytes);
            detail = size ? _('Picture, %d × %d').format(size[0], size[1]) : _('Picture');
        } else {
            const [shown, more] = previewText(entry.text);
            const label = new St.Label({text: shown, style_class: 'clipboard-hoeen-text', x_expand: true});
            label.clutter_text.set({
                line_wrap: true,
                line_wrap_mode: Pango.WrapMode.WORD_CHAR,
                ellipsize: Pango.EllipsizeMode.END,
            });
            content.add_child(label);
            detail = more > 0 ? _('%d more lines').format(more) : '';
        }
        // when it was copied; not for pinned ones (after a restart that is unknown)
        const meta = [detail, entry.pinned ? '' : age(entry.time)].filter(Boolean).join(' · ');
        if (meta)
            content.add_child(new St.Label({text: meta, style_class: 'clipboard-hoeen-meta'}));
        button.set_child(content);
        button.connect('clicked', () => this._choose(entry));
        this._buttons.push(button);
        row.add_child(button);

        const actions = new St.BoxLayout({
            style_class: 'clipboard-hoeen-actions',
            orientation: Clutter.Orientation.VERTICAL,
            y_align: Clutter.ActorAlign.START,
        });
        const pin = new St.Button({
            style_class: `clipboard-hoeen-action${entry.pinned ? ' pinned' : ''}`,
            child: new St.Icon({icon_name: 'view-pin-symbolic', icon_size: 14}),
            accessible_name: entry.pinned ? _('Unpin') : _('Pin'),
        });
        pin.connect('clicked', () => {
            this._extension.history.pin(entry);
            this._refresh();
        });
        const remove = new St.Button({
            style_class: 'clipboard-hoeen-action',
            child: new St.Icon({icon_name: 'window-close-symbolic', icon_size: 14}),
            accessible_name: _('Remove'),
        });
        remove.connect('clicked', () => {
            this._extension.history.remove(entry);
            this._refresh();
        });
        actions.add_child(pin);
        actions.add_child(remove);
        row.add_child(actions);
        return row;
    }

    _onKeyPress(_actor, event) {
        const symbol = event.get_key_symbol();
        if (symbol === Clutter.KEY_Escape) {
            this.close();
            return Clutter.EVENT_STOP;
        }
        const focus = global.stage.key_focus;
        const index = this._buttons.indexOf(focus);
        let next = null;
        if (symbol === Clutter.KEY_Down)
            next = index < 0 ? this._buttons[0] : this._buttons[index + 1];
        else if (symbol === Clutter.KEY_Up && index >= 0)
            next = index === 0 ? this._search : this._buttons[index - 1];
        if (next) {
            next.grab_key_focus();
            if (next !== this._search)
                ensureActorVisibleInScrollView(this._scroll, next);
            return Clutter.EVENT_STOP;
        }
        if (symbol === Clutter.KEY_Delete && index >= 0) {
            this._extension.history.remove(this._buttons[index]._entry);
            this._refresh();
            (this._buttons[Math.min(index, this._buttons.length - 1)] ?? this._search).grab_key_focus();
            return Clutter.EVENT_STOP;
        }
        // typing on an entry goes on in the search field
        const character = event.get_key_unicode();
        if (index >= 0 && character && character.length === 1 && character >= ' ') {
            this._search.grab_key_focus();
            this._search.clutter_text.insert_text(character, -1);
            return Clutter.EVENT_STOP;
        }
        return Clutter.EVENT_PROPAGATE;
    }

    _choose(entry) {
        this._extension.use(entry);
        const paste = this._extension.settings.get_boolean('paste') && !Main.overview.visible;
        this.close();
        if (paste)
            this._extension.pasteSoon();
    }
}

// ---------- the extension ----------

export default class ClipboardHoeen extends Extension {
    enable() {
        this.settings = this.getSettings();
        this.history = new History(this.settings,
            GLib.build_filenamev([GLib.get_user_data_dir(), 'clipboard-hoeen']));
        this._clipboard = St.Clipboard.get_default();
        this._serial = 0;
        this._secret = false;
        this._secretGone = 0;
        this._selection = global.display.get_selection();
        this._selection.connectObject('owner-changed', this._onOwnerChanged.bind(this), this);
        this.settings.connectObject('changed::history-size', () => this.history.trim(), this);
        this._popup = new HistoryPopup(this);
        Main.sessionMode.connectObject('updated', () => {
            if (Main.sessionMode.isLocked)
                this._popup.close();
        }, this);
        Main.wm.addKeybinding('show-history', this.settings, Meta.KeyBindingFlags.IGNORE_AUTOREPEAT,
            Shell.ActionMode.NORMAL | Shell.ActionMode.OVERVIEW, () => this._popup.toggle());
    }

    disable() {
        Main.wm.removeKeybinding('show-history');
        Main.sessionMode.disconnectObject(this);
        this._selection.disconnectObject(this);
        this.settings.disconnectObject(this);
        this._popup.close();
        if (this._pasteId) {
            GLib.source_remove(this._pasteId);
            this._pasteId = 0;
        }
        this._keyboard?.run_dispose();
        this._keyboard = null;
        this._popup = this.history = this._selection = this._clipboard = this.settings = null;
    }

    _onOwnerChanged(selection, type, source) {
        if (type !== Meta.SelectionType.SELECTION_CLIPBOARD)
            return;
        // GNOME keeps what was copied when its app quits: it puts it back into the clipboard itself (a memory
        // source), without the app's secret mark. Such a copy right after a secret's app went is a secret too.
        const now = GLib.get_monotonic_time();
        if (!source) {
            this._secretGone = this._secret ? now : 0;
            this._secret = false;
            return;
        }
        const types = selection.get_mimetypes(type);
        this._secret = types.includes(SECRET_HINT) ||
            (this._secretGone > 0 && now - this._secretGone < SECRET_RESTORE_US &&
             source instanceof Meta.SelectionSourceMemory);
        this._secretGone = 0;
        if (this._secret || Main.sessionMode.isLocked)
            return;
        // only the newest copy counts when reading one takes a while
        const serial = ++this._serial;
        if (types.includes('image/png')) {
            this._clipboard.get_content(St.ClipboardType.CLIPBOARD, 'image/png', (_clipboard, bytes) => {
                // only lent for the call: a copy of its own
                const data = bytes?.toArray();
                if (serial === this._serial && this.history && data?.length > 0 && data.length <= MAX_IMAGE)
                    this.history.add('image', new GLib.Bytes(data));
            });
        } else if (types.some(mimetype => TEXT_TYPES.includes(mimetype))) {
            this._clipboard.get_text(St.ClipboardType.CLIPBOARD, (_clipboard, text) => {
                if (serial === this._serial && this.history && text && text.trim() && text.length <= MAX_TEXT)
                    this.history.add('text', text);
            });
        }
    }

    use(entry) {
        if (entry.kind === 'text')
            this._clipboard.set_text(St.ClipboardType.CLIPBOARD, entry.text);
        else
            this._clipboard.set_content(St.ClipboardType.CLIPBOARD, 'image/png', entry.bytes);
    }

    // Ctrl+V (Ctrl+Shift+V in a terminal) for the window in front, once it has the keyboard back
    pasteSoon() {
        if (this._pasteId)
            GLib.source_remove(this._pasteId);
        this._pasteId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, PASTE_DELAY_MS, () => {
            this._pasteId = 0;
            this._paste();
            return GLib.SOURCE_REMOVE;
        });
    }

    _paste() {
        const window = global.display.focus_window;
        if (!window)
            return;
        const app = `${window.get_wm_class() ?? ''} ${window.get_gtk_application_id() ?? ''} ` +
            `${window.get_sandboxed_app_id() ?? ''}`;
        const keys = [Clutter.KEY_Control_L];
        if (TERMINALS.test(app))
            keys.push(Clutter.KEY_Shift_L);
        keys.push(Clutter.KEY_v);
        if (!this._keyboard) {
            const seat = global.stage.context.get_backend().get_default_seat();
            this._keyboard = seat.create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
        }
        // one key after the other, a moment apart (pressed all at once, apps miss the shortcut)
        const steps = [...keys.map(key => [key, Clutter.KeyState.PRESSED]),
            ...keys.reverse().map(key => [key, Clutter.KeyState.RELEASED])];
        const next = () => {
            const [key, state] = steps.shift();
            this._keyboard.notify_keyval(GLib.get_monotonic_time(), key, state);
            if (!steps.length) {
                this._pasteId = 0;
                return GLib.SOURCE_REMOVE;
            }
            return GLib.SOURCE_CONTINUE;
        };
        this._pasteId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, KEY_STEP_MS, next);
    }
}
