// Search Hoeen: a search window like macOS's Spotlight. Super+Space opens it over whatever is in front; what is typed
// is looked for in the apps, the settings and what other apps' search providers find (as the overview's search does),
// in the names of the files and folders in the home folder, and it is calculated when it is arithmetic. The last row
// searches the web. Enter opens the selected row, Ctrl+Enter shows a file in Files, Escape closes.
//
// Lean: no index and nothing running while closed; the files are looked for when asked (as Files' Search Everywhere
// does), one folder level after the other, stopped by the next key typed.

import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Pango from 'gi://Pango';
import Shell from 'gi://Shell';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {ensureActorVisibleInScrollView} from 'resource:///org/gnome/shell/misc/animationUtils.js';
import {Extension, gettext as _} from 'resource:///org/gnome/shell/extensions/extension.js';

Gio._promisify(Gio.File.prototype, 'enumerate_children_async');
Gio._promisify(Gio.FileEnumerator.prototype, 'next_files_async');
Gio._promisify(Gio.FileEnumerator.prototype, 'close_async');
Gio._promisify(Gio.DBusConnection.prototype, 'call');

const ICON_SIZE = 32;
const MAX_APPS = 5;
const MAX_PER_PROVIDER = 3;
const MAX_FILES = 6;
const FILE_DEPTH = 7;                   // folder levels below the home folder
const FILE_VISITS = 30000;              // names looked at per search at most
const FILE_BATCH = 200;
const SKIPPED_FOLDERS = new Set(['node_modules', '__pycache__', 'site-packages']);
const FILE_ATTRIBUTES = 'standard::name,standard::display-name,standard::type,standard::is-hidden,standard::icon';
const DELAY_MS = 120;                   // a typing pause before searching
// files: the search of its own (Nautilus' provider would start Nautilus for it)
const SKIPPED_PROVIDERS = new Set(['org.gnome.Nautilus.desktop']);
const BLUR_ROUNDS = (Shell.BlurEffect?.list_properties?.() ?? []).some(property => property.name === 'corner-radius');

// ---------- arithmetic ----------

// + - * / ^ % ( ) and × ÷, a decimal comma or point; null when the text isn't arithmetic
export function calculate(input) {
    const text = input.replace(/\s+/g, '').replace(/[×·]/g, '*').replace(/÷/g, '/');
    if (!/^[-+*/^%().,\d]+$/.test(text) || !/\d/.test(text) || !/[-+*/^%]/.test(text.replace(/^[-+]/, '')))
        return null;
    let pos = 0;
    const number = () => {
        const match = /^(?:\d+(?:[.,]\d+)?|[.,]\d+)/.exec(text.slice(pos));
        if (!match)
            throw new Error('a number expected');
        pos += match[0].length;
        return parseFloat(match[0].replace(',', '.'));
    };
    let expression;
    const primary = () => {
        if (text[pos] === '(') {
            pos++;
            const value = expression();
            if (text[pos] !== ')')
                throw new Error('a ) expected');
            pos++;
            return value;
        }
        return number();
    };
    const postfix = () => {
        let value = primary();
        while (text[pos] === '%') {
            pos++;
            value /= 100;
        }
        return value;
    };
    const unary = () => {
        if (text[pos] === '-' || text[pos] === '+')
            return text[pos++] === '-' ? -unary() : unary();
        return postfix();
    };
    const power = () => {
        const base = unary();
        if (text[pos] === '^') {
            pos++;
            return base ** power();
        }
        return base;
    };
    const term = () => {
        let value = power();
        while (text[pos] === '*' || text[pos] === '/')
            value = text[pos++] === '*' ? value * power() : value / power();
        return value;
    };
    expression = () => {
        let value = term();
        while (text[pos] === '+' || text[pos] === '-')
            value = text[pos++] === '+' ? value + term() : value - term();
        return value;
    };
    try {
        const value = expression();
        if (pos !== text.length || !Number.isFinite(value))
            return null;
        const shown = String(Number(value.toPrecision(12)));
        return /,/.test(text) ? shown.replace('.', ',') : shown;
    } catch {
        return null;
    }
}

// ---------- files ----------

// the files and folders below the home folder whose names contain the text, the nearest first
async function findFiles(query, cancellable, found) {
    const needle = query.toLowerCase();
    let level = [Gio.File.new_for_path(GLib.get_home_dir())];
    let visits = 0, count = 0;
    for (let depth = 0; depth < FILE_DEPTH && level.length; depth++) {
        const following = [];
        for (const folder of level) {
            let enumerator;
            try {
                enumerator = await folder.enumerate_children_async(FILE_ATTRIBUTES,
                    Gio.FileQueryInfoFlags.NOFOLLOW_SYMLINKS, GLib.PRIORITY_LOW, cancellable);
            } catch (e) {
                if (e.matches?.(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                    throw e;
                continue;
            }
            try {
                for (;;) {
                    const infos = await enumerator.next_files_async(FILE_BATCH, GLib.PRIORITY_LOW, cancellable);
                    if (!infos.length)
                        break;
                    for (const info of infos) {
                        visits++;
                        if (info.get_is_hidden())
                            continue;
                        const name = info.get_display_name();
                        const child = folder.get_child(info.get_name());
                        const isFolder = info.get_file_type() === Gio.FileType.DIRECTORY;
                        if (isFolder && !SKIPPED_FOLDERS.has(name))
                            following.push(child);
                        // launchers (the desktop's apps) are found among the apps
                        if (name.toLowerCase().includes(needle) && !name.endsWith('.desktop')) {
                            found(child, info);
                            if (++count >= MAX_FILES)
                                return;
                        }
                    }
                    if (visits >= FILE_VISITS)
                        return;
                }
            } finally {
                enumerator.close_async(GLib.PRIORITY_LOW, null).catch(() => {});
            }
        }
        level = following;
    }
}

// "~/Documents/Notes"
function shortPath(file) {
    const home = GLib.get_home_dir();
    const path = file.get_parent()?.get_path() ?? '';
    return path === home ? '~' : path.startsWith(`${home}/`) ? `~${path.slice(home.length)}` : path;
}

// ---------- the window ----------

class SearchWindow {
    constructor(extension) {
        this._extension = extension;
        this._backdrop = null;
        this._delayId = 0;
        this._cancellable = null;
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

        this._backdrop = new St.Widget({reactive: true, name: 'search-hoeen'});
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
            style_class: 'search-hoeen-card',
            orientation: Clutter.Orientation.VERTICAL,
            reactive: true,
        });
        if (BLUR_ROUNDS) {
            const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
            this._card.add_effect(new Shell.BlurEffect({
                mode: Shell.BlurMode.BACKGROUND,
                radius: 40 * scale,
                brightness: 0.75,
                corner_radius: 26 * scale,
            }));
        } else {
            this._card.add_style_class_name('solid');
        }
        this._backdrop.add_child(this._card);

        this._entry = new St.Entry({
            style_class: 'search-hoeen-entry',
            hint_text: _('Search'),
            can_focus: true,
            x_expand: true,
            primary_icon: new St.Icon({icon_name: 'edit-find-symbolic', style_class: 'search-hoeen-entry-icon'}),
        });
        this._entry.clutter_text.connect('text-changed', () => this._queue());
        this._entry.clutter_text.connect('activate', () => this._activate(this._selected, false));
        this._entry.clutter_text.connect('key-press-event', this._onKeyPress.bind(this));
        this._card.add_child(this._entry);

        this._list = new St.BoxLayout({style_class: 'search-hoeen-list', orientation: Clutter.Orientation.VERTICAL});
        this._scroll = new St.ScrollView({
            style_class: 'search-hoeen-scroll',
            hscrollbar_policy: St.PolicyType.NEVER,
            vscrollbar_policy: St.PolicyType.AUTOMATIC,
            overlay_scrollbars: true,
            x_expand: true,
            visible: false,
        });
        this._scroll.set_child(this._list);
        this._card.add_child(this._scroll);

        this._rows = [];
        this._selected = 0;
        this._results = new Map();

        const [, width] = this._card.get_preferred_width(-1);
        this._card.set_position(
            Math.round(monitor.x + (monitor.width - width) / 2),
            Math.round(monitor.y + monitor.height * 0.2));

        this._grab = Main.pushModal(this._backdrop, {actionMode: Shell.ActionMode.POPUP});
        const lost = this._grab.is_revoked?.() ??
            ((this._grab.get_seat_state?.() ?? Clutter.GrabState.KEYBOARD) & Clutter.GrabState.KEYBOARD) === 0;
        if (lost) {
            this.close();
            return;
        }
        this._entry.grab_key_focus();

        this._card.set_pivot_point(0.5, 0);
        this._card.set({opacity: 0, scale_x: 0.97, scale_y: 0.97});
        this._card.ease({opacity: 255, scale_x: 1, scale_y: 1, duration: 150, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
    }

    close() {
        if (!this.isOpen)
            return;
        this._cancel();
        if (this._grab) {
            Main.popModal(this._grab);
            this._grab = null;
        }
        this._backdrop.destroy();
        this._backdrop = null;
        this._card = this._entry = this._list = this._scroll = null;
        this._rows = [];
        this._results = new Map();
    }

    _cancel() {
        if (this._delayId) {
            GLib.source_remove(this._delayId);
            this._delayId = 0;
        }
        this._cancellable?.cancel();
        this._cancellable = null;
    }

    // ---------- searching ----------

    _queue() {
        this._cancel();
        const query = this._entry.get_text().trim();
        this._results = new Map();
        this._selected = 0;
        this._selectedByUser = false;
        if (!query) {
            this._render();
            return;
        }
        // what needs no waiting at once: the arithmetic and the web
        this._addCalculation(query);
        this._render();
        this._delayId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, DELAY_MS, () => {
            this._delayId = 0;
            this._search(query);
            return GLib.SOURCE_REMOVE;
        });
    }

    _addCalculation(query) {
        const result = calculate(query);
        if (result === null)
            return;
        this._results.set('calculator', {
            title: _('Calculator'),
            rows: [{
                key: 'calculator',
                icon: () => new St.Icon({icon_name: 'accessories-calculator-symbolic', icon_size: ICON_SIZE}),
                name: `= ${result}`,
                description: _('Enter copies the result'),
                activate: () => {
                    St.Clipboard.get_default().set_text(St.ClipboardType.CLIPBOARD, result);
                    Main.osdWindowManager.showAll?.(Gio.ThemedIcon.new('edit-copy-symbolic'), _('Copied'), null, null);
                },
            }],
        });
    }

    _search(query) {
        const cancellable = new Gio.Cancellable();
        this._cancellable = cancellable;
        const terms = query.split(/\s+/).filter(Boolean);
        const providers = Main.overview.searchController?._searchResults?._providers ?? [];
        providers.forEach((provider, order) => {
            if (SKIPPED_PROVIDERS.has(provider.id))
                return;
            this._searchProvider(provider, order, terms, cancellable).catch(e => {
                if (!e.matches?.(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                    console.debug(`Search Hoeen: ${provider.id}: ${e.message}`);
            });
        });
        if (this._extension.settings.get_boolean('search-files') && query.length >= 2) {
            const rows = [];
            let pending = 0;
            findFiles(query, cancellable, (file, info) => {
                rows.push(this._fileRow(file, info));
                // shown in batches: one render per main loop turn
                if (!pending++) {
                    GLib.idle_add(GLib.PRIORITY_DEFAULT, () => {
                        pending = 0;
                        if (!cancellable.is_cancelled())
                            this._show('files', _('Files'), rows.slice());
                        return GLib.SOURCE_REMOVE;
                    });
                }
            }).catch(e => {
                if (!e.matches?.(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                    console.debug(`Search Hoeen: files: ${e.message}`);
            });
        }
    }

    async _searchProvider(provider, order, terms, cancellable) {
        const ids = await provider.getInitialResultSet(terms, cancellable);
        if (cancellable.is_cancelled() || !ids?.length)
            return;
        const isApps = provider.id === 'applications';
        const top = isApps ? ids.slice(0, MAX_APPS) : provider.filterResults(ids, MAX_PER_PROVIDER);
        const metas = await provider.getResultMetas(top, cancellable);
        if (cancellable.is_cancelled() || !metas?.length)
            return;
        const title = isApps ? _('Applications') : provider.appInfo?.get_name() ?? provider.id;
        const rows = metas.map(meta => ({
            key: `${provider.id}:${meta.id}`,
            icon: () => meta.createIcon?.(ICON_SIZE) ?? new St.Icon({icon_name: 'system-search-symbolic',
                icon_size: ICON_SIZE}),
            name: meta.name,
            description: isApps ? null : meta.description,
            activate: () => {
                if (isApps)
                    Shell.AppSystem.get_default().lookup_app(meta.id)?.activate();
                else
                    provider.activateResult(meta.id, terms);
            },
        }));
        this._show(isApps ? 'applications' : `provider:${provider.id}`, title, rows, order);
    }

    _fileRow(file, info) {
        const isFolder = info.get_file_type() === Gio.FileType.DIRECTORY;
        return {
            key: `file:${file.get_uri()}`,
            icon: () => new St.Icon({
                gicon: info.get_icon() ?? Gio.ThemedIcon.new(isFolder ? 'folder' : 'text-x-generic'),
                icon_size: ICON_SIZE,
            }),
            name: info.get_display_name(),
            description: shortPath(file),
            activate: () => Gio.AppInfo.launch_default_for_uri(file.get_uri(),
                global.create_app_launch_context(0, -1)),
            // Ctrl+Enter: the file in its folder, in Files (the file manager's D-Bus interface)
            reveal: () => Gio.DBus.session.call('org.freedesktop.FileManager1', '/org/freedesktop/FileManager1',
                'org.freedesktop.FileManager1', 'ShowItems', new GLib.Variant('(ass)', [[file.get_uri()], '']),
                null, Gio.DBusCallFlags.NONE, -1, null).catch(e => console.warn(`Search Hoeen: ${e.message}`)),
        };
    }

    _show(key, title, rows, order = 0) {
        if (!this.isOpen)
            return;
        this._results.set(key, {title, rows, order});
        this._render();
    }

    // ---------- the rows ----------

    // the calculation, the apps, the other providers in the overview's order, the files, the web
    _sections() {
        const query = this._entry.get_text().trim();
        if (!query)
            return [];
        const sections = [];
        const calculator = this._results.get('calculator');
        if (calculator)
            sections.push(calculator);
        const applications = this._results.get('applications');
        if (applications)
            sections.push(applications);
        [...this._results.entries()]
            .filter(([key]) => key.startsWith('provider:'))
            .sort(([, a], [, b]) => a.order - b.order)
            .forEach(([, section]) => sections.push(section));
        const files = this._results.get('files');
        if (files)
            sections.push(files);
        sections.push({title: _('Web'), rows: [this._webRow(query)]});
        return sections;
    }

    _webRow(query) {
        return {
            key: 'web',
            icon: () => new St.Icon({icon_name: 'web-browser-symbolic', icon_size: ICON_SIZE}),
            name: _('Search the Web for “%s”').format(query),
            description: null,
            activate: () => this._extension.searchWeb(query),
        };
    }

    _render() {
        if (!this.isOpen)
            return;
        // the selected row stays selected while more results come in
        const selectedKey = this._rows[this._selected]?.key;
        // where the pointer is as the rows appear: rows coming in under a pointer that doesn't move don't take the
        // selection from the keyboard (Enter would open what the resting pointer happens to be over)
        this._pointerAtRender = global.get_pointer().slice(0, 2);
        this._pointerMoved = false;
        this._list.destroy_all_children();
        this._rows = [];
        for (const section of this._sections()) {
            this._list.add_child(new St.Label({text: section.title, style_class: 'search-hoeen-section'}));
            for (const row of section.rows) {
                const index = this._rows.length;
                this._rows.push(row);
                this._list.add_child(this._rowActor(row, index));
            }
        }
        const kept = this._rows.findIndex(row => row.key === selectedKey);
        this._select(kept >= 0 && this._selectedByUser ? kept : 0, false);
        this._scroll.visible = this._rows.length > 0;
        if (this._rows.length)
            this._card.add_style_class_name('open');
        else
            this._card.remove_style_class_name('open');
    }

    _rowActor(row, index) {
        const button = new St.Button({style_class: 'search-hoeen-row', x_expand: true, track_hover: true});
        const box = new St.BoxLayout({style_class: 'search-hoeen-row-box', x_expand: true});
        const icon = row.icon();
        icon.y_align = Clutter.ActorAlign.CENTER;
        box.add_child(icon);
        const labels = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
        });
        const name = new St.Label({text: row.name ?? '', style_class: 'search-hoeen-name'});
        name.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        labels.add_child(name);
        if (row.description) {
            const description = new St.Label({
                text: row.description.replace(/\s+/g, ' '),
                style_class: 'search-hoeen-description',
            });
            description.clutter_text.ellipsize = Pango.EllipsizeMode.END;
            labels.add_child(description);
        }
        box.add_child(labels);
        button.set_child(box);
        button.connect('clicked', () => this._activate(index, false));
        // the pointer selects a row only when it moves: over it, or onto it
        const follow = () => {
            if (!button.hover)
                return;
            if (!this._pointerMoved) {
                const [x, y] = global.get_pointer();
                const [rx, ry] = this._pointerAtRender ?? [NaN, NaN];
                if (x === rx && y === ry)
                    return;
                this._pointerMoved = true;
            }
            if (this._selected !== index) {
                this._selectedByUser = true;
                this._select(index, false);
            }
        };
        button.connect('notify::hover', follow);
        button.connect('motion-event', () => {
            follow();
            return Clutter.EVENT_PROPAGATE;
        });
        row.actor = button;
        return button;
    }

    _select(index, scroll = true) {
        this._rows.forEach((row, at) => row.actor?.[at === index ? 'add_style_pseudo_class' : 'remove_style_pseudo_class']('selected'));
        this._selected = index;
        const actor = this._rows[index]?.actor;
        if (scroll && actor)
            ensureActorVisibleInScrollView(this._scroll, actor);
    }

    _activate(index, reveal) {
        const row = this._rows[index];
        if (!row)
            return;
        this.close();
        if (Main.overview.visible)
            Main.overview.hide();
        try {
            if (reveal && row.reveal)
                row.reveal();
            else
                row.activate();
        } catch (e) {
            console.warn(`Search Hoeen: ${e.message}`);
        }
    }

    _onKeyPress(_actor, event) {
        const symbol = event.get_key_symbol();
        const control = (event.get_state() & Clutter.ModifierType.CONTROL_MASK) !== 0;
        switch (symbol) {
        case Clutter.KEY_Escape:
            if (this._entry.get_text())
                this._entry.set_text('');
            else
                this.close();
            return Clutter.EVENT_STOP;
        case Clutter.KEY_Down:
        case Clutter.KEY_Up:
            if (this._rows.length) {
                const step = symbol === Clutter.KEY_Down ? 1 : -1;
                this._selectedByUser = true;
                this._select((this._selected + step + this._rows.length) % this._rows.length);
            }
            return Clutter.EVENT_STOP;
        case Clutter.KEY_Return:
        case Clutter.KEY_KP_Enter:
            this._activate(this._selected, control);
            return Clutter.EVENT_STOP;
        default:
            return Clutter.EVENT_PROPAGATE;
        }
    }
}

// ---------- the extension ----------

export default class SearchHoeen extends Extension {
    enable() {
        this.settings = this.getSettings();
        this._window = new SearchWindow(this);
        Main.sessionMode.connectObject('updated', () => {
            if (Main.sessionMode.isLocked)
                this._window.close();
        }, this);
        Main.wm.addKeybinding('show-search', this.settings, Meta.KeyBindingFlags.IGNORE_AUTOREPEAT,
            Shell.ActionMode.NORMAL | Shell.ActionMode.OVERVIEW, () => this._window.toggle());
    }

    disable() {
        Main.wm.removeKeybinding('show-search');
        Main.sessionMode.disconnectObject(this);
        this._window.close();
        this._window = null;
        this.settings = null;
    }

    // the browser's own search engine where it takes one on its command line (Firefox), else the address set or
    // DuckDuckGo's
    searchWeb(query) {
        const url = this.settings.get_string('web-search-url');
        const browser = Gio.AppInfo.get_default_for_uri_scheme('https');
        const context = global.create_app_launch_context(0, -1);
        if (!url && browser && /firefox/i.test(browser.get_id() ?? '')) {
            const command = Gio.AppInfo.create_from_commandline(
                `${GLib.shell_quote(browser.get_executable())} --search ${GLib.shell_quote(query)}`,
                null, Gio.AppInfoCreateFlags.NONE);
            command.launch([], context);
            return;
        }
        const address = (url || 'https://duckduckgo.com/?q=%s').replace('%s', encodeURIComponent(query));
        Gio.AppInfo.launch_default_for_uri(address, context);
    }
}
