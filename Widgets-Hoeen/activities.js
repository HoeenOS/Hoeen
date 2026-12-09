// What else the Dynamic Island tells about, besides music and the timer: files coming in over Air Share, a device
// that starts charging or runs low, and headphones that connect (with their left, right and case batteries).

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';

const AIRSHARE = 'io.github.rettungsreifen.AirShare';
const AIRSHARE_PATH = '/io/github/rettungsreifen/AirShare';
const AIRSHARE_INTERFACE = 'io.github.rettungsreifen.AirShare1';

const BATTERIES = 'io.github.rettungsreifen.Batteries';
const BATTERIES_PATH = '/io/github/rettungsreifen/Batteries';
const BATTERIES_INTERFACE = 'io.github.rettungsreifen.Batteries1';

const UPOWER = 'org.freedesktop.UPower';
const UPOWER_PATH = '/org/freedesktop/UPower';
const UPOWER_DEVICE = 'org.freedesktop.UPower.Device';
const UPOWER_DISPLAY_DEVICE = '/org/freedesktop/UPower/devices/DisplayDevice';
const UPOWER_LINE_POWER = 1;
const UPOWER_CHARGING = 1;
const UPOWER_DISCHARGING = 2;

const BLUEZ = 'org.bluez';
const BLUEZ_DEVICE = 'org.bluez.Device1';
const BLUEZ_BATTERY = 'org.bluez.Battery1';
const AUDIO_ICONS = ['audio-headset', 'audio-headphones', 'audio-card'];

export const LOW_BATTERY = 20;
// a level has to come back above this before running low is told again
const LOW_BATTERY_RESET = 25;

// UPower's device kinds: their names and symbols
const KINDS = {
    2: ['Battery', 'battery-symbolic'],
    5: ['Mouse', 'input-mouse-symbolic'],
    6: ['Keyboard', 'input-keyboard-symbolic'],
    8: ['Phone', 'phone-symbolic'],
    10: ['Tablet', 'tablet-symbolic'],
    12: ['Controller', 'input-gaming-symbolic'],
    13: ['Pen', 'input-tablet-symbolic'],
    14: ['Touchpad', 'input-touchpad-symbolic'],
    17: ['Headset', 'audio-headset-symbolic'],
    18: ['Speakers', 'audio-speakers-symbolic'],
    19: ['Headphones', 'audio-headphones-symbolic'],
};

function systemCall(bus, name, path, iface, method, params, type) {
    return new Promise((resolve, reject) => {
        bus.call(name, path, iface, method, params, type ? new GLib.VariantType(type) : null,
            Gio.DBusCallFlags.NONE, 5000, null, (conn, result) => {
                try {
                    resolve(conn.call_finish(result).recursiveUnpack());
                } catch (e) {
                    reject(e);
                }
            });
    });
}

/* Files coming in: the Air Share service's Transfer signal (it is not started from here). */
export const AirShareActivity = GObject.registerClass({
    Signals: {'transfer': {param_types: [GObject.TYPE_JSOBJECT]}},
}, class AirShareActivity extends GObject.Object {
    _init() {
        super._init();
        this._id = Gio.DBus.session.signal_subscribe(AIRSHARE, AIRSHARE_INTERFACE, 'Transfer', AIRSHARE_PATH, null,
            Gio.DBusSignalFlags.NONE, (conn, sender, path, iface, signal, params) => {
                try {
                    this.emit('transfer', JSON.parse(params.deepUnpack()[0]));
                } catch (e) {
                    logError(e, 'Dynamic Island: Air Share transfer');
                }
            });
    }

    answer(id, accept) {
        Gio.DBus.session.call(AIRSHARE, AIRSHARE_PATH, AIRSHARE_INTERFACE, accept ? 'Accept' : 'Decline',
            new GLib.Variant('(s)', [id]), null, Gio.DBusCallFlags.NO_AUTO_START, -1, null, null);
    }

    destroy() {
        Gio.DBus.session.signal_unsubscribe(this._id);
    }
});

/* A device that starts charging, or runs low: UPower's devices. */
export const PowerActivity = GObject.registerClass({
    Signals: {
        'charging': {param_types: [GObject.TYPE_JSOBJECT]},
        'low': {param_types: [GObject.TYPE_JSOBJECT]},
    },
}, class PowerActivity extends GObject.Object {
    _init() {
        super._init();
        this._devices = new Map();        // UPower path -> {name, icon, percentage, state, low}
        this._cancelled = false;
        const bus = Gio.DBus.system;
        this._ids = [
            bus.signal_subscribe(UPOWER, UPOWER, 'DeviceAdded', UPOWER_PATH, null, Gio.DBusSignalFlags.NONE,
                (c, s, p, i, n, params) => this._add(params.deepUnpack()[0], false)),
            bus.signal_subscribe(UPOWER, UPOWER, 'DeviceRemoved', UPOWER_PATH, null, Gio.DBusSignalFlags.NONE,
                (c, s, p, i, n, params) => this._devices.delete(params.deepUnpack()[0])),
            bus.signal_subscribe(UPOWER, 'org.freedesktop.DBus.Properties', 'PropertiesChanged', null, UPOWER_DEVICE,
                Gio.DBusSignalFlags.NONE, (c, s, path, i, n, params) => this._changed(path, params.recursiveUnpack()[1])),
        ];
        systemCall(bus, UPOWER, UPOWER_PATH, UPOWER, 'EnumerateDevices', null, '(ao)').then(([paths]) => {
            for (const path of paths)
                this._add(path, true);
        }).catch(() => {});
    }

    async _add(path, initial) {
        if (path === UPOWER_DISPLAY_DEVICE)
            return;
        let props;
        try {
            [props] = await systemCall(Gio.DBus.system, UPOWER, path, 'org.freedesktop.DBus.Properties', 'GetAll',
                new GLib.Variant('(s)', [UPOWER_DEVICE]), '(a{sv})');
        } catch (e) {
            return;
        }
        if (this._cancelled || props.Type === UPOWER_LINE_POWER || !props.IsPresent)
            return;
        const [kindName, icon] = KINDS[props.Type] ?? ['Device', 'battery-symbolic'];
        const device = {
            path,
            name: props.PowerSupply ? kindName : props.Model || kindName,
            icon: props.PowerSupply ? 'battery-symbolic' : icon,
            percentage: props.Percentage,
            state: props.State,
            low: props.Percentage < LOW_BATTERY,
        };
        this._devices.set(path, device);
        // a device that appears while charging (a cable plugged into a mouse) says so too
        if (!initial && device.state === UPOWER_CHARGING)
            this.emit('charging', {...device});
    }

    _changed(path, changed) {
        const device = this._devices.get(path);
        if (!device)
            return;
        const wasCharging = device.state === UPOWER_CHARGING;
        if ('Percentage' in changed)
            device.percentage = changed.Percentage;
        if ('State' in changed)
            device.state = changed.State;
        if (device.state === UPOWER_CHARGING && !wasCharging)
            this.emit('charging', {...device});
        if (device.percentage >= LOW_BATTERY_RESET || device.state === UPOWER_CHARGING)
            device.low = false;
        else if (device.state === UPOWER_DISCHARGING && device.percentage > 0 &&
                 device.percentage < LOW_BATTERY && !device.low) {
            device.low = true;
            this.emit('low', {...device});
        }
    }

    destroy() {
        this._cancelled = true;
        this._ids.forEach(id => Gio.DBus.system.signal_unsubscribe(id));
    }
});

/* Headphones that connect: BlueZ's devices; their batteries from the Hoeen battery service, else Bluetooth's own. */
export const HeadphonesActivity = GObject.registerClass({
    Signals: {
        'connected': {param_types: [GObject.TYPE_JSOBJECT]},
        'batteries': {param_types: [GObject.TYPE_JSOBJECT]},
    },
}, class HeadphonesActivity extends GObject.Object {
    _init() {
        super._init();
        this._devices = new Map();        // BlueZ path -> {name, icon, address, connected, audio}
        this._cancelled = false;
        const bus = Gio.DBus.system;
        this._ids = [
            bus.signal_subscribe(BLUEZ, 'org.freedesktop.DBus.ObjectManager', 'InterfacesAdded', '/', null,
                Gio.DBusSignalFlags.NONE, (c, s, p, i, n, params) => {
                    const [path, interfaces] = params.recursiveUnpack();
                    if (interfaces[BLUEZ_DEVICE])
                        this._update(path, interfaces[BLUEZ_DEVICE], true);
                }),
            bus.signal_subscribe(BLUEZ, 'org.freedesktop.DBus.Properties', 'PropertiesChanged', null, BLUEZ_DEVICE,
                Gio.DBusSignalFlags.NONE, (c, s, path, i, n, params) => {
                    this._update(path, params.recursiveUnpack()[1], false);
                }),
        ];
        this._batteriesId = Gio.DBus.session.signal_subscribe(BATTERIES, BATTERIES_INTERFACE, 'Changed', BATTERIES_PATH,
            null, Gio.DBusSignalFlags.NONE, () => this.emit('batteries', {}));
        systemCall(bus, BLUEZ, '/', 'org.freedesktop.DBus.ObjectManager', 'GetManagedObjects', null, '(a{oa{sa{sv}}})')
            .then(([objects]) => {
                for (const [path, interfaces] of Object.entries(objects)) {
                    if (interfaces[BLUEZ_DEVICE])
                        this._update(path, interfaces[BLUEZ_DEVICE], true);
                }
            }).catch(() => {});
    }

    _update(path, props, initial) {
        if (this._cancelled)
            return;
        const device = this._devices.get(path) ?? {path, connected: false};
        const wasConnected = device.connected;
        if ('Alias' in props || 'Name' in props)
            device.name = props.Alias || props.Name;
        if ('Address' in props)
            device.address = props.Address;
        if ('Icon' in props)
            device.icon = props.Icon;
        if ('Connected' in props)
            device.connected = props.Connected;
        this._devices.set(path, device);
        if (!initial && device.connected && !wasConnected && AUDIO_ICONS.includes(device.icon))
            this.emit('connected', {...device});
    }

    /* {left, right, case, single} for headphones, each {level, charging} or null */
    async batteries(device) {
        const result = {left: null, right: null, case: null, single: null};
        try {
            const [json] = await systemCall(Gio.DBus.session, BATTERIES, BATTERIES_PATH, BATTERIES_INTERFACE,
                'GetEarbuds', null, '(s)');
            const buds = JSON.parse(json).find(b => b.path === device.path);
            if (buds)
                return {...result, left: buds.left, right: buds.right, case: buds.case};
        } catch (e) {
            // no battery service
        }
        try {
            const [percentage] = await systemCall(Gio.DBus.system, BLUEZ, device.path,
                'org.freedesktop.DBus.Properties', 'Get', new GLib.Variant('(ss)', [BLUEZ_BATTERY, 'Percentage']), '(v)');
            result.single = {level: percentage, charging: false};
        } catch (e) {
            // no level over Bluetooth
        }
        return result;
    }

    destroy() {
        this._cancelled = true;
        this._ids.forEach(id => Gio.DBus.system.signal_unsubscribe(id));
        Gio.DBus.session.signal_unsubscribe(this._batteriesId);
    }
});
