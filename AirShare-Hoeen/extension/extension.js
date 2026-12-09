import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Pango from 'gi://Pango';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {QuickMenuToggle, SystemIndicator} from 'resource:///org/gnome/shell/ui/quickSettings.js';
import {Extension, gettext as _} from 'resource:///org/gnome/shell/extensions/extension.js';

// hoeen-airshared, D-Bus activated when switched on (or a setting changes); while off it isn't running (it ends a
// minute after the last use), so its state then comes from the file it leaves (STATE_FILE), not from waking it
const STATE_FILE = GLib.build_filenamev([GLib.get_user_runtime_dir(), 'hoeen-airshare', 'state.json']);
const BUS_NAME = 'io.github.rettungsreifen.AirShare';
const OBJECT_PATH = '/io/github/rettungsreifen/AirShare';
const INTERFACE = 'io.github.rettungsreifen.AirShare1';

const ICON = 'hoeen-airshare-symbolic';
const TICK_SEC = 15;
const PLACE_TRIES = 20;
const PLACE_DELAY_MS = 500;

function windowLabel(minutes) {
    if (minutes === 0)
        return _('Until Turned Off');
    if (minutes === 60)
        return _('For 1 Hour');
    return _('For %d Minutes').format(minutes);
}

function wrappingItem() {
    const item = new PopupMenu.PopupMenuItem('', {reactive: false, can_focus: false});
    item.label.clutter_text.set({line_wrap: true, ellipsize: Pango.EllipsizeMode.NONE});
    item.add_style_class_name('hoeen-airshare-note');
    return item;
}

// "Photo.jpg", "3 files", "a link"
function transferWhat(transfer) {
    if (transfer.text)
        return /^https?:\/\//.test(transfer.text) ? _('a link') : _('some text');
    if (transfer.files.length === 1)
        return transfer.files[0];
    if (transfer.files.length > 1)
        return _('%d files').format(transfer.files.length);
    return _('files');
}

const AirShareIndicator = GObject.registerClass(
class AirShareIndicator extends SystemIndicator {
    _init() {
        super._init();

        // in the bar while visible: Wi-Fi may be paused meanwhile
        this._icon = this._addIndicator();
        this._icon.icon_name = ICON;
        this._icon.visible = false;

        this._toggle = new QuickMenuToggle({title: _('Air Share'), iconName: ICON, toggleMode: false});
        // until the service answers; stays hidden without the airshare-hoeen package
        this._toggle.visible = false;
        this._toggle.connect('clicked', () => this._call(this._wantsOn() ? 'Stop' : 'Start'));
        this._toggle.menu.setHeader(ICON, _('Air Share'));
        this.quickSettingsItems.push(this._toggle);

        const menu = this._toggle.menu;
        this._windowItems = new Map();
        this._windowSection = new PopupMenu.PopupMenuSection();
        menu.addMenuItem(this._windowSection);
        menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        this._apple = new PopupMenu.PopupSwitchMenuItem(_('iPhone, iPad and Mac (AirDrop)'), true);
        this._apple.connect('toggled', (item, on) => this._call('SetProtocol', new GLib.Variant('(sb)', ['apple', on])));
        menu.addMenuItem(this._apple);
        this._android = new PopupMenu.PopupSwitchMenuItem(_('Android (Quick Share)'), true);
        this._android.connect('toggled', (item, on) => this._call('SetProtocol', new GLib.Variant('(sb)', ['android', on])));
        menu.addMenuItem(this._android);

        this._transferSection = new PopupMenu.PopupMenuSection();
        menu.addMenuItem(this._transferSection);
        menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        this._note = wrappingItem();
        menu.addMenuItem(this._note);
        this._help = wrappingItem();
        menu.addMenuItem(this._help);
        menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        menu.addAction(_('Open Received Files'), () => this._openFolder());

        this._state = null;
        this._lastError = null;
        this._tickId = 0;
        this._cancellable = new Gio.Cancellable();
        Gio.DBusProxy.new_for_bus(Gio.BusType.SESSION,
            Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES | Gio.DBusProxyFlags.DO_NOT_AUTO_START_AT_CONSTRUCTION, null,
            BUS_NAME, OBJECT_PATH, INTERFACE, this._cancellable, (o, result) => {
                try {
                    this._proxy = Gio.DBusProxy.new_for_bus_finish(result);
                } catch (e) {
                    if (!e.matches(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                        logError(e, 'Air Share');
                    return;
                }
                this._proxy.connectObject(
                    'g-signal', (proxy, sender, name) => {
                        if (name === 'Changed' || name === 'Transfer')
                            this._refresh();
                    },
                    'notify::g-name-owner', () => {
                        // the service came back after a restart; its going away needs no call
                        if (this._proxy.g_name_owner)
                            this._refresh();
                    }, this);
                this._refresh();
            });
    }

    _wantsOn() {
        return this._state?.state === 'on' || this._state?.state === 'starting';
    }

    _call(method, params = null) {
        this._proxy?.call(method, params, Gio.DBusCallFlags.NONE, -1, this._cancellable, (proxy, result) => {
            try {
                proxy.call_finish(result);
            } catch (e) {
                if (!e.matches(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                    logError(e, `Air Share: ${method}`);
            }
        });
    }

    _refresh() {
        // asked only when it runs: not running, it is off, as its file says
        if (!this._proxy?.g_name_owner) {
            this._syncFromFile();
            return;
        }
        this._proxy.call('GetState', null, Gio.DBusCallFlags.NO_AUTO_START, -1, this._cancellable, (proxy, result) => {
            let state;
            try {
                state = JSON.parse(proxy.call_finish(result).deepUnpack()[0]);
            } catch (e) {
                if (!(e instanceof GLib.Error && e.matches(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED)))
                    this._syncFromFile();
                return;
            }
            this._sync(state);
        });
    }

    _syncFromFile() {
        let state = null;
        try {
            const [, bytes] = GLib.file_get_contents(STATE_FILE);
            state = JSON.parse(new TextDecoder().decode(bytes));
        } catch {
            // not run yet in this session: off, with what it would say asked when it is switched on
        }
        // without the service installed there is no switch
        if (!state && !GLib.find_program_in_path('hoeen-airshared') &&
            !GLib.file_test('/usr/lib/airshare-hoeen/hoeen-airshared', GLib.FileTest.EXISTS)) {
            this._toggle.visible = false;
            return;
        }
        // never run yet: the service's own defaults (hoeen-airshared: WINDOWS, DEFAULT_WINDOW, load_settings)
        const defaults = {window: 10, windows: [10, 60, 0], apple: true, android: true, available: true, hint: '',
            error: '', name: GLib.get_host_name(), folder: '', pauses_wifi: false, offline: false};
        this._sync({...defaults, ...(state ?? {}), state: 'off', until: 0, apple_on: false, android_on: false,
            transfers: []});
    }

    _sync(state) {
        this._state = state;
        const on = state.state === 'on';
        this._toggle.visible = true;
        this._toggle.checked = this._wantsOn();
        this._icon.visible = on || state.state === 'starting';

        this._toggle.subtitle = this._subtitle();
        this._toggle.menu.setHeader(ICON, _('Air Share'), on
            ? _('Visible to everyone nearby as “%s”').format(state.name)
            : _('Not visible'));

        if (this._windowItems.size === 0) {
            for (const minutes of state.windows) {
                const item = new PopupMenu.PopupMenuItem(windowLabel(minutes));
                item.connect('activate', () => this._call('SetWindow', new GLib.Variant('(u)', [minutes])));
                this._windowSection.addMenuItem(item);
                this._windowItems.set(minutes, item);
            }
        }
        for (const [minutes, item] of this._windowItems)
            item.setOrnament(minutes === state.window ? PopupMenu.Ornament.CHECK : PopupMenu.Ornament.NONE);
        this._apple.setToggleState(state.apple);
        this._android.setToggleState(state.android);
        this._apple.setSensitive(state.available || state.apple);

        // what is coming in: a question to answer, or how far it got
        this._transferSection.removeAll();
        for (const transfer of state.transfers ?? []) {
            if (transfer.state === 'asking') {
                const item = new PopupMenu.PopupMenuItem(_('Accept %s from %s (PIN %s)').format(
                    transferWhat(transfer), transfer.sender, transfer.pin));
                item.connect('activate', () => this._call('Accept', new GLib.Variant('(s)', [transfer.id])));
                this._transferSection.addMenuItem(item);
            } else {
                const percent = transfer.size ? ` · ${Math.round(transfer.progress * 100)} %` : '';
                const item = new PopupMenu.PopupMenuItem(_('Receiving %s from %s').format(
                    transferWhat(transfer), transfer.sender) + percent, {reactive: false});
                this._transferSection.addMenuItem(item);
            }
        }

        let note = '';
        if (state.error)
            note = state.error;
        else if (state.apple && !state.available)
            note = state.hint;
        else if (state.apple && state.offline)
            note = _('Wi-Fi is off while AirDrop is visible, and this computer has no other connection to the internet.');
        else if (state.apple && state.pauses_wifi)
            note = _('Wi-Fi is off while AirDrop is visible; the internet keeps running over the cable.');
        this._note.label.text = note;
        this._note.visible = !!note;

        const help = [];
        if (state.apple)
            help.push(_('iPhones and iPads see this computer while their AirDrop is set to “Everyone for 10 Minutes”.'));
        if (state.android)
            help.push(_('Android phones on the same network find it under Quick Share.'));
        this._help.label.text = help.join('\n');
        this._help.visible = help.length > 0;

        // an error the service reports by itself (a failed start, a window ended by the radio): say so even with
        // the menu closed, but not one it still had when the shell started
        if (state.error && this._lastError !== null && state.error !== this._lastError)
            Main.notify(_('Air Share'), state.error);
        this._lastError = state.error;

        if (on && state.until && !this._tickId) {
            this._tickId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, TICK_SEC, () => {
                this._toggle.subtitle = this._subtitle();
                return GLib.SOURCE_CONTINUE;
            });
        } else if (!(on && state.until) && this._tickId) {
            GLib.source_remove(this._tickId);
            this._tickId = 0;
        }
    }

    _subtitle() {
        const state = this._state;
        switch (state?.state) {
        case 'starting':
            return _('Starting…');
        case 'stopping':
            return _('Turning off…');
        case 'on': {
            const receiving = (state.transfers ?? []).find(t => t.state !== 'asking');
            if (receiving)
                return _('Receiving…');
            if (!state.until)
                return _('Visible');
            const minutes = Math.max(1, Math.ceil((state.until - Date.now() / 1000) / 60));
            return _('%d min left').format(minutes);
        }
        default:
            if (state && !state.available && !state.android)
                return _('Unavailable');
            return null;
        }
    }

    _openFolder() {
        if (!this._state?.folder)
            return;
        Main.panel.closeQuickSettings();
        const uri = Gio.File.new_for_path(this._state.folder).get_uri();
        try {
            Gio.AppInfo.launch_default_for_uri(uri, global.create_app_launch_context(0, -1));
        } catch (e) {
            logError(e, 'Air Share: open folder');
        }
    }

    destroy() {
        this._cancellable.cancel();
        this._proxy?.disconnectObject(this);
        if (this._tickId)
            GLib.source_remove(this._tickId);
        this._tickId = 0;
        this.quickSettingsItems.forEach(item => item.destroy());
        super.destroy();
    }
});

export default class AirShareExtension extends Extension {
    enable() {
        this._indicator = new AirShareIndicator();
        Main.panel.statusArea.quickSettings.addExternalIndicator(this._indicator);
        this._placeTries = 0;
        this._placeId = 0;
        this._place();
    }

    // next to Bluetooth, as AirDrop is in macOS's Control Center; the shell sets its own toggles up asynchronously at
    // startup
    _place() {
        const bluetooth = Main.panel.statusArea.quickSettings._bluetooth?.quickSettingsItems?.[0];
        const toggle = this._indicator.quickSettingsItems[0];
        const grid = toggle.get_parent();
        if (bluetooth && grid && bluetooth.get_parent() === grid) {
            grid.set_child_above_sibling(toggle, bluetooth);
            return;
        }
        if (++this._placeTries >= PLACE_TRIES)
            return;
        this._placeId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, PLACE_DELAY_MS, () => {
            this._placeId = 0;
            this._place();
            return GLib.SOURCE_REMOVE;
        });
    }

    disable() {
        if (this._placeId)
            GLib.source_remove(this._placeId);
        this._placeId = 0;
        this._indicator.destroy();
        this._indicator = null;
    }
}
