// The data behind the widgets and the Dynamic Island: the timer, the music playing, the weather.

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Soup from 'gi://Soup?version=3.0';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {MprisSource} from 'resource:///org/gnome/shell/ui/mpris.js';

const USEC = 1000000;
const TIMER_TICK_MSEC = 250;

/* ---------- timer ---------- */

// The end time is kept in the settings, so a timer goes on through the lock screen and shell restarts.
export const TimerModel = GObject.registerClass({
    GTypeName: 'HoeenWidgetsTimerModel',
    Signals: {
        'changed': {},
        'finished': {},
    },
}, class TimerModel extends GObject.Object {
    constructor(settings) {
        super();
        this._settings = settings;
        this._finished = false;
        this._tickId = 0;
        this._lastShown = -1;
        this._settings.connectObject('changed', () => this._sync(), this);
        this._sync();
    }

    get duration() {
        return this._settings.get_int('timer-duration');
    }

    get state() {
        if (this._finished)
            return 'finished';
        if (this._settings.get_int64('timer-end') > 0)
            return 'running';
        if (this._settings.get_int('timer-remaining') > 0)
            return 'paused';
        return 'idle';
    }

    // seconds left, rounded up like a kitchen timer
    get remaining() {
        switch (this.state) {
        case 'running':
            return Math.max(0, Math.ceil((this._settings.get_int64('timer-end') - GLib.get_real_time()) / USEC));
        case 'paused':
            return this._settings.get_int('timer-remaining');
        case 'finished':
            return 0;
        default:
            return this.duration;
        }
    }

    get progress() {
        return Math.min(1, this.remaining / Math.max(1, this.duration));
    }

    start() {
        const seconds = this.state === 'paused' ? this.remaining : this.duration;
        this._finished = false;
        this._settings.set_int('timer-remaining', 0);
        this._settings.set_int64('timer-end', GLib.get_real_time() + seconds * USEC);
    }

    // a new length, started right away (the timer widget's usual lengths)
    startWith(seconds) {
        this._finished = false;
        this._settings.set_int('timer-duration', seconds);
        this._settings.set_int('timer-remaining', 0);
        this._settings.set_int64('timer-end', GLib.get_real_time() + seconds * USEC);
    }

    pause() {
        if (this.state !== 'running')
            return;
        const left = this.remaining;
        this._settings.set_int64('timer-end', 0);
        this._settings.set_int('timer-remaining', Math.max(1, left));
    }

    reset() {
        this._finished = false;
        this._settings.set_int64('timer-end', 0);
        this._settings.set_int('timer-remaining', 0);
        this._sync();
    }

    // more or less time: the length while idle, the time left while running or paused
    adjust(seconds) {
        switch (this.state) {
        case 'running':
            this._settings.set_int64('timer-end', Math.max(GLib.get_real_time() + USEC,
                this._settings.get_int64('timer-end') + seconds * USEC));
            break;
        case 'paused':
            this._settings.set_int('timer-remaining', Math.max(1, this._settings.get_int('timer-remaining') + seconds));
            break;
        default:
            this._finished = false;
            this._settings.set_int('timer-duration', Math.min(86400, Math.max(60, this.duration + seconds)));
        }
    }

    dismiss() {
        this._finished = false;
        this.emit('changed');
    }

    _sync() {
        const running = this.state === 'running';
        if (running && !this._tickId) {
            this._tickId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, TIMER_TICK_MSEC, () => this._tick());
        } else if (!running && this._tickId) {
            GLib.Source.remove(this._tickId);
            this._tickId = 0;
        }
        this._lastShown = -1;
        if (running)
            this._tick();
        else
            this.emit('changed');
    }

    _tick() {
        if (this._settings.get_int64('timer-end') <= GLib.get_real_time()) {
            this._tickId = 0;
            this._finished = true;
            this._settings.set_int64('timer-end', 0);
            this.emit('finished');
            return GLib.SOURCE_REMOVE;
        }
        const left = this.remaining;
        if (left !== this._lastShown) {
            this._lastShown = left;
            this.emit('changed');
        }
        return GLib.SOURCE_CONTINUE;
    }

    destroy() {
        if (this._tickId) {
            GLib.Source.remove(this._tickId);
            this._tickId = 0;
        }
        this._settings.disconnectObject(this);
        this._settings = null;
    }
});

/* ---------- music ---------- */

const POSITION_INTERVAL_MSEC = 1000;

// The player shown: the one playing, else the one that played last.
export const MusicModel = GObject.registerClass({
    GTypeName: 'HoeenWidgetsMusicModel',
    Signals: {
        'changed': {},
        'position-changed': {},
    },
}, class MusicModel extends GObject.Object {
    constructor() {
        super();
        // the shell's own list of players, from the notification list; a new one only if it is not there
        this._source = Main.panel.statusArea.dateMenu?._messageList?._messageView?._mediaSource ?? null;
        this._ownSource = !this._source;
        this._source ??= new MprisSource();

        this.player = null;
        this._lastPlaying = null;
        this.position = 0;
        this.length = 0;
        this._positionUsers = 0;
        this._positionId = 0;
        this._cancellable = new Gio.Cancellable();

        this._source.connectObject(
            'player-added', (_source, player) => this._watch(player),
            'player-removed', (_source, player) => this._unwatch(player), this);
        this._source.players.forEach(player => this._watch(player));
        this._update();
    }

    get playing() {
        return this.player?.status === 'Playing';
    }

    get title() {
        return this.player?.trackTitle ?? '';
    }

    get artist() {
        return this.player?.trackArtists?.join(', ') ?? '';
    }

    get coverUrl() {
        return this.player?.trackCoverUrl ?? '';
    }

    _watch(player) {
        player.connectObject('changed', () => this._update(), this);
        this._update();
    }

    _unwatch(player) {
        player.disconnectObject(this);
        if (this._lastPlaying === player)
            this._lastPlaying = null;
        this._update();
    }

    _update() {
        const players = this._source.players;
        const playing = players.find(player => player.status === 'Playing');
        if (playing)
            this._lastPlaying = playing;
        this.player = playing ?? (players.includes(this._lastPlaying) ? this._lastPlaying : players[0]) ?? null;
        this.emit('changed');
    }

    playPause() {
        this.player?.playPause();
    }

    next() {
        this.player?.next();
    }

    previous() {
        this.player?.previous();
    }

    raise() {
        this.player?.raise();
    }

    // the playing position is asked for only while something shows it
    holdPosition() {
        if (this._positionUsers++ === 0) {
            this._readPosition();
            this._positionId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, POSITION_INTERVAL_MSEC, () => {
                this._readPosition();
                return GLib.SOURCE_CONTINUE;
            });
        }
    }

    releasePosition() {
        if (--this._positionUsers === 0 && this._positionId) {
            GLib.Source.remove(this._positionId);
            this._positionId = 0;
        }
    }

    _readPosition() {
        const busName = this.player?._busName;
        if (!busName || !this.playing && this.length)
            return;

        Gio.DBus.session.call(busName, '/org/mpris/MediaPlayer2', 'org.freedesktop.DBus.Properties', 'GetAll',
            new GLib.Variant('(s)', ['org.mpris.MediaPlayer2.Player']), new GLib.VariantType('(a{sv})'),
            Gio.DBusCallFlags.NONE, 1000, this._cancellable, (connection, result) => {
                try {
                    const [properties] = connection.call_finish(result).recursiveUnpack();
                    this.position = Number(properties.Position ?? 0);
                    this.length = Number(properties.Metadata?.['mpris:length'] ?? 0);
                    this.emit('position-changed');
                } catch (e) {
                    if (!e.matches(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                        this.length = 0;
                }
            });
    }

    destroy() {
        this._cancellable.cancel();
        if (this._positionId) {
            GLib.Source.remove(this._positionId);
            this._positionId = 0;
        }
        this._source.players.forEach(player => player.disconnectObject(this));
        this._source.disconnectObject(this);
        if (this._ownSource)
            this._source.run_dispose();
        this._source = null;
        this.player = this._lastPlaying = null;
    }
});

/* ---------- weather ---------- */

const WEATHER_SCHEMA = 'io.github.rettungsreifen.Weather';

// the settings of one of the Hoeen apps (Clock, Weather …), null while it isn't installed
function appSettings(id) {
    const schema = Gio.SettingsSchemaSource.get_default()?.lookup(id, true);
    return schema ? new Gio.Settings({settings_schema: schema}) : null;
}

const WEATHER_INTERVAL_SECONDS = 15 * 60;
const FORECAST_HOURS = 6;
const FORECAST_DAYS = 5;

// Open-Meteo (open-meteo.com): free, no account, for non-commercial use
export const WeatherModel = GObject.registerClass({
    GTypeName: 'HoeenWidgetsWeatherModel',
    Signals: {
        'changed': {},
    },
}, class WeatherModel extends GObject.Object {
    constructor(settings) {
        super();
        this._settings = settings;
        this.data = null;
        this.error = null;
        this._session = new Soup.Session({user_agent: 'Widgets Hoeen (GNOME Shell extension)', timeout: 20});
        this._cancellable = new Gio.Cancellable();
        this._settings.connectObject(
            'changed::weather-location', () => this.refresh(),
            'changed::temperature-unit', () => this.refresh(), this);
        this._app = appSettings(WEATHER_SCHEMA);
        this._app?.connectObject('changed::places', () => this.refresh(), this);
        this._refreshId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, WEATHER_INTERVAL_SECONDS, () => {
            this.refresh();
            return GLib.SOURCE_CONTINUE;
        });
        this.refresh();
    }

    // the widget's own place, else the first of Weather Hoeen's
    get location() {
        const valid = place => typeof place?.latitude === 'number' && typeof place?.longitude === 'number';
        try {
            const location = JSON.parse(this._settings.get_string('weather-location'));
            if (valid(location))
                return location;
        } catch {
        }
        const first = this._app ? parseList(this._app, 'places')[0] : null;
        return valid(first) ? first : null;
    }

    refresh() {
        const location = this.location;
        if (!location) {
            this.data = null;
            this.error = null;
            this.emit('changed');
            return;
        }

        const unit = this._settings.get_string('temperature-unit');
        const query = [
            `latitude=${location.latitude}`, `longitude=${location.longitude}`,
            'current=temperature_2m,weather_code,is_day',
            'hourly=temperature_2m,weather_code,is_day',
            'daily=weather_code,temperature_2m_max,temperature_2m_min',
            'timezone=auto', `forecast_days=${FORECAST_DAYS}`, `temperature_unit=${unit}`,
        ].join('&');
        const message = Soup.Message.new('GET', `https://api.open-meteo.com/v1/forecast?${query}`);

        this._session.send_and_read_async(message, GLib.PRIORITY_DEFAULT, this._cancellable, (session, result) => {
            try {
                const bytes = session.send_and_read_finish(result);
                if (message.get_status() !== Soup.Status.OK)
                    throw new Error(`HTTP ${message.get_status()}`);
                this.data = this._parse(JSON.parse(new TextDecoder().decode(bytes.toArray())), location);
                this.error = null;
            } catch (e) {
                if (e.matches?.(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                    return;
                this.error = e.message;
            }
            this.emit('changed');
        });
    }

    _parse(json, location) {
        const {current, hourly, daily} = json;
        // the hourly list starts at midnight; the forecast starts with the current hour
        const hour = current.time.slice(0, 13);
        const first = Math.max(0, hourly.time.findIndex(time => time.startsWith(hour)));
        const forecast = [];
        for (let i = first; i < Math.min(first + FORECAST_HOURS, hourly.time.length); i++) {
            forecast.push({
                hour: Number(hourly.time[i].slice(11, 13)),
                temperature: hourly.temperature_2m[i],
                code: hourly.weather_code[i],
                day: !!hourly.is_day[i],
            });
        }
        return {
            name: location.name,
            temperature: current.temperature_2m,
            code: current.weather_code,
            day: !!current.is_day,
            high: daily.temperature_2m_max[0],
            low: daily.temperature_2m_min[0],
            forecast,
            days: daily.time.map((date, i) => ({
                date,
                code: daily.weather_code[i],
                high: daily.temperature_2m_max[i],
                low: daily.temperature_2m_min[i],
            })),
        };
    }

    destroy() {
        this._cancellable.cancel();
        GLib.Source.remove(this._refreshId);
        this._refreshId = 0;
        this._settings.disconnectObject(this);
        this._app?.disconnectObject(this);
        this._app = null;
        this._session.abort();
        this._session = null;
        this._settings = null;
    }
});

/* ---------- Vitals ---------- */

const VITALS_UUID = 'Vitals-Hoeen@rettungsreifen';
const VITALS_HISTORY = 40;

// The sensors the Vitals widgets show, read by the Vitals Hoeen extension (one reader for the panel and the
// widgets). Works when Vitals is enabled later, and again after it was disabled and enabled.
export const VitalsModel = GObject.registerClass({
    GTypeName: 'HoeenWidgetsVitalsModel',
    Signals: {
        'changed': {},
    },
}, class VitalsModel extends GObject.Object {
    constructor() {
        super();
        // what each widget shows: widget id → sensor keys
        this._wanted = new Map();
        this._vitals = null;
        this._watchId = 0;
        this.readings = new Map();
        // recent numbers for the graphs, and the highest seen (the scale of sensors without a natural one)
        this._history = new Map();
        this._highest = new Map();

        Main.extensionManager.connectObject('extension-state-changed', (_manager, extension) => {
            if (extension.uuid === VITALS_UUID)
                this._attach();
        }, this);
        this._attach();
    }

    get available() {
        return !!this._vitals;
    }

    _keys() {
        return [...new Set([...this._wanted.values()].flat())];
    }

    _attach() {
        const vitals = Main.extensionManager.lookup(VITALS_UUID)?.stateObj;
        const ready = vitals?.sensorApiReady?.() ? vitals : null;
        if (ready === this._vitals && this._watchId)
            return;

        if (this._vitals && this._watchId)
            this._vitals.unwatchSensors(this._watchId);
        this._vitals = ready;
        this._watchId = 0;
        if (ready) {
            this._watchId = ready.watchSensors(this._keys(), readings => this._update(readings));
            this._update(ready.readings(this._keys()), false);
        }
        this.emit('changed');
    }

    // a widget's sensors; null when it is gone
    want(id, keys) {
        if (keys)
            this._wanted.set(id, keys);
        else
            this._wanted.delete(id);
        if (this._vitals) {
            this._vitals.updateWatch(this._watchId, this._keys());
            this._update(this._vitals.readings(this._keys()));
        }
    }

    _update(readings, notify = true) {
        for (const reading of readings) {
            this.readings.set(reading.key, reading);
            const number = this.number(reading);
            if (number === null)
                continue;
            const history = this._history.get(reading.key) ?? [];
            history.push(number);
            if (history.length > VITALS_HISTORY)
                history.shift();
            this._history.set(reading.key, history);
            this._highest.set(reading.key, Math.max(this._highest.get(reading.key) ?? 0, number));
        }
        if (notify && readings.length)
            this.emit('changed');
    }

    // the number shown, also for text values like "45%"
    number(reading) {
        if (Number.isFinite(reading?.number))
            return reading.number;
        const parsed = parseFloat(reading?.value);
        return Number.isFinite(parsed) ? parsed : null;
    }

    history(key) {
        return this._history.get(key) ?? [];
    }

    // how full a gauge is, 0 to 1: percent and temperatures on their own scale, the system load against the number of
    // processor threads, the rest against the highest seen
    fraction(reading) {
        const number = this.number(reading);
        if (number === null)
            return 0;
        const highest = this._highest.get(reading.key) ?? number;
        let fraction;
        if (reading.format === 'percent' || reading.value?.endsWith?.('%'))
            fraction = number / 100;
        else if (reading.format === 'temp')
            fraction = reading.value.endsWith('F') ? (number - 32) / 180 : number / 100;
        else if (reading.format === 'fan')
            fraction = number / Math.max(2000, highest);
        else if (reading.format === 'load')
            fraction = number / GLib.get_num_processors();
        else
            fraction = highest > 0 ? number / highest : 0;
        return Math.min(1, Math.max(0, fraction));
    }

    catalog() {
        return this._vitals?.sensorList() ?? [];
    }

    icon(type) {
        return this._vitals?.sensorIcon(type) ?? null;
    }

    destroy() {
        Main.extensionManager.disconnectObject(this);
        if (this._vitals && this._watchId)
            this._vitals.unwatchSensors(this._watchId);
        this._vitals = null;
        this._watchId = 0;
        this._wanted.clear();
    }
});

/* ---------- batteries ---------- */

const UPOWER = 'org.freedesktop.UPower';
const UPOWER_PATH = '/org/freedesktop/UPower';
const UPOWER_DEVICE = 'org.freedesktop.UPower.Device';
const UPOWER_DISPLAY_DEVICE = '/org/freedesktop/UPower/devices/DisplayDevice';
const UPOWER_LINE_POWER = 1;
const UPOWER_CHARGING = 1;
const BATTERIES = 'io.github.rettungsreifen.Batteries';
const BATTERIES_PATH = '/io/github/rettungsreifen/Batteries';
const BATTERIES_INTERFACE = 'io.github.rettungsreifen.Batteries1';
const BATTERY_CHANGED_DELAY_MSEC = 150;

export const BATTERY_LOW = 20;

// UPower's device kinds: what they are called, their symbol, and their place in the list (the computer first)
const BATTERY_KINDS = {
    2: ['Battery', 'computer-symbolic', 0],
    5: ['Mouse', 'input-mouse-symbolic', 1],
    14: ['Touchpad', 'input-touchpad-symbolic', 2],
    6: ['Keyboard', 'input-keyboard-symbolic', 3],
    17: ['Headset', 'audio-headset-symbolic', 4],
    19: ['Headphones', 'audio-headphones-symbolic', 4],
    18: ['Speakers', 'audio-speakers-symbolic', 5],
    12: ['Controller', 'input-gaming-symbolic', 6],
    13: ['Pen', 'input-tablet-symbolic', 7],
    8: ['Phone', 'phone-symbolic', 8],
    10: ['Tablet', 'tablet-symbolic', 8],
};
const OTHER_KIND = ['Device', 'battery-symbolic', 9];
const UPOWER_MOUSE = 5;
const UPOWER_KEYBOARD = 6;
// UPower takes some mice for keyboards: Logitech's Lightspeed mice (the PRO X Superlight calls itself "PRO X
// Wireless"), whose receiver also types for their buttons. A keyboard with a mouse's name is a mouse.
const MOUSE_NAME = /mouse|superlight|^(g )?pro( x)? wireless$|mx (master|anywhere|vertical|ergo)|trackball|^g(30[39]|50[23]|70[35]|90[3])\b/i;

function systemOrSessionCall(bus, name, path, iface, method, params, type, cancellable) {
    return new Promise((resolve, reject) => {
        bus.call(name, path, iface, method, params, new GLib.VariantType(type), Gio.DBusCallFlags.NONE, 5000,
            cancellable, (conn, result) => {
                try {
                    resolve(conn.call_finish(result).recursiveUnpack());
                } catch (e) {
                    reject(e);
                }
            });
    });
}

// Everything connected that has a battery: UPower's devices (mouse, keyboard, controller, headphones ... and a
// laptop's own battery) with their level and whether they charge, earbuds also with their left, right and case
// batteries from Hardware Hoeen's battery service (earbuds it reads that UPower doesn't list come as devices too).
// devices: [{id, name, icon, level, charging, low, computer, parts: [{key, name, level, charging, low}]}], sorted;
// earbuds' level is their lower bud's.
export const BatteriesModel = GObject.registerClass({
    GTypeName: 'HoeenWidgetsBatteriesModel',
    Signals: {
        'changed': {},
    },
}, class BatteriesModel extends GObject.Object {
    constructor() {
        super();
        this.devices = [];
        this._upower = new Map();          // UPower path -> properties
        this._earbuds = [];
        this._changedId = 0;
        this._cancellable = new Gio.Cancellable();
        const system = Gio.DBus.system;
        this._systemIds = [
            system.signal_subscribe(UPOWER, UPOWER, 'DeviceAdded', UPOWER_PATH, null, Gio.DBusSignalFlags.NONE,
                (c, s, p, i, n, params) => this._add(params.deepUnpack()[0])),
            system.signal_subscribe(UPOWER, UPOWER, 'DeviceRemoved', UPOWER_PATH, null, Gio.DBusSignalFlags.NONE,
                (c, s, p, i, n, params) => {
                    this._upower.delete(params.deepUnpack()[0]);
                    this._queueChanged();
                }),
            system.signal_subscribe(UPOWER, 'org.freedesktop.DBus.Properties', 'PropertiesChanged', null, UPOWER_DEVICE,
                Gio.DBusSignalFlags.NONE, (c, s, path, i, n, params) => {
                    const props = this._upower.get(path);
                    if (props) {
                        Object.assign(props, params.recursiveUnpack()[1]);
                        this._queueChanged();
                    }
                }),
        ];
        this._sessionId = Gio.DBus.session.signal_subscribe(BATTERIES, BATTERIES_INTERFACE, 'Changed', BATTERIES_PATH,
            null, Gio.DBusSignalFlags.NONE, () => this._fetchEarbuds());
        systemOrSessionCall(system, UPOWER, UPOWER_PATH, UPOWER, 'EnumerateDevices', null, '(ao)', this._cancellable)
            .then(([paths]) => paths.forEach(path => this._add(path)))
            .catch(() => {});
        this._fetchEarbuds();
    }

    async _add(path) {
        if (path === UPOWER_DISPLAY_DEVICE)
            return;
        try {
            const [props] = await systemOrSessionCall(Gio.DBus.system, UPOWER, path, 'org.freedesktop.DBus.Properties',
                'GetAll', new GLib.Variant('(s)', [UPOWER_DEVICE]), '(a{sv})', this._cancellable);
            if (props.Type === UPOWER_LINE_POWER)
                return;
            this._upower.set(path, props);
            this._queueChanged();
        } catch (e) {
            // gone again, or no UPower
        }
    }

    async _fetchEarbuds() {
        try {
            const [json] = await systemOrSessionCall(Gio.DBus.session, BATTERIES, BATTERIES_PATH, BATTERIES_INTERFACE,
                'GetEarbuds', null, '(s)', this._cancellable);
            this._earbuds = JSON.parse(json);
        } catch (e) {
            this._earbuds = [];
        }
        this._queueChanged();
    }

    _queueChanged() {
        if (this._changedId)
            return;
        this._changedId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, BATTERY_CHANGED_DELAY_MSEC, () => {
            this._changedId = 0;
            this._rebuild();
            this.emit('changed');
            return GLib.SOURCE_REMOVE;
        });
    }

    _rebuild() {
        const devices = [];
        const earbuds = [...this._earbuds];
        for (const [path, props] of this._upower) {
            if (props.IsPresent === false || !(props.Percentage > 0))
                continue;
            const type = props.Type === UPOWER_KEYBOARD && MOUSE_NAME.test(props.Model ?? '') ? UPOWER_MOUSE : props.Type;
            const [kindName, icon, order] = props.PowerSupply ? ['This Computer', 'computer-symbolic', 0]
                : BATTERY_KINDS[type] ?? OTHER_KIND;
            const serial = (props.Serial || '').toUpperCase();
            const index = earbuds.findIndex(b => b.address.toUpperCase() === serial || b.path === props.NativePath);
            const buds = index >= 0 ? earbuds.splice(index, 1)[0] : null;
            devices.push(this._device(path, props.PowerSupply ? kindName : props.Model || kindName, icon, order,
                props.Percentage, props.State === UPOWER_CHARGING, buds, !!props.PowerSupply));
        }
        // earbuds UPower doesn't know
        for (const buds of earbuds) {
            if (buds.left || buds.right)
                devices.push(this._device(buds.path, buds.name, 'audio-headphones-symbolic', 4, 0, false, buds, false));
        }
        devices.sort((a, b) => a.order - b.order || a.name.localeCompare(b.name));
        this.devices = devices;
    }

    _device(id, name, icon, order, level, charging, buds, computer) {
        const parts = [];
        for (const [key, partName] of [['left', 'Left'], ['right', 'Right'], ['case', 'Case']]) {
            const part = buds?.[key];
            if (part)
                parts.push({key, name: partName, level: part.level, charging: part.charging,
                    low: part.level <= BATTERY_LOW && !part.charging});
        }
        // earbuds: the lower bud is their level (what UPower tells for them is one of the two, or a guess)
        const sides = parts.filter(part => part.key !== 'case');
        if (sides.length) {
            level = Math.min(...sides.map(part => part.level));
            charging = sides.every(part => part.charging);
        }
        level = Math.round(level);
        return {id, name, icon, order, level, charging, low: level <= BATTERY_LOW && !charging, computer, parts};
    }

    destroy() {
        this._cancellable.cancel();
        if (this._changedId)
            GLib.source_remove(this._changedId);
        this._changedId = 0;
        this._systemIds.forEach(id => Gio.DBus.system.signal_unsubscribe(id));
        Gio.DBus.session.signal_unsubscribe(this._sessionId);
    }
});

/* ---------- Clock Hoeen: world clocks, alarms ---------- */

const CLOCK_SCHEMA = 'io.github.rettungsreifen.Clock';
// an alarm missed while the computer slept or the shell restarted still rings this long after its time
const ALARM_LATE_SECONDS = 15 * 60;
const ALARM_CHECK_MAX_MSEC = 60 * 1000;
const LOGIN1 = 'org.freedesktop.login1';

// Clock Hoeen's settings (its world clocks, alarms and timer, which its widgets show), null while it isn't installed
export function clockSettings() {
    return appSettings(CLOCK_SCHEMA);
}

export function parseList(settings, key) {
    try {
        const value = JSON.parse(settings.get_string(key));
        return Array.isArray(value) ? value : [];
    } catch (e) {
        return [];
    }
}

function nowSeconds() {
    return Math.floor(GLib.get_real_time() / USEC);
}

function atTime(day, alarm) {
    return GLib.DateTime.new_local(day.get_year(), day.get_month(), day.get_day_of_month(), alarm.hour ?? 0,
        alarm.minute ?? 0, 0);
}

// When the alarm rings next (unix seconds), null while it is off: as Clock Hoeen's store.next_ring()
export function nextRing(alarm, now = GLib.DateTime.new_now_local()) {
    if (!alarm.enabled)
        return null;
    if ((alarm.snooze ?? 0) > now.to_unix())
        return alarm.snooze;
    const days = alarm.days ?? [];
    for (let offset = 0; offset < 8; offset++) {
        const candidate = atTime(now.add_days(offset), alarm);
        if (candidate.to_unix() > now.to_unix() && (!days.length || days.includes(candidate.get_day_of_week())))
            return candidate.to_unix();
    }
    return null;
}

// the last time it was due (unix seconds), not counting a snooze
function lastDue(alarm, now) {
    const days = alarm.days ?? [];
    for (let offset = 0; offset < 8; offset++) {
        const candidate = atTime(now.add_days(-offset), alarm);
        if (candidate.to_unix() <= now.to_unix() && (!days.length || days.includes(candidate.get_day_of_week())))
            return candidate.to_unix();
    }
    return null;
}

// Clock Hoeen's alarms, rung from here so they also ring while the app is closed: 'ring' with the alarm (JSON) when
// one is due. A one-time alarm turns itself off when it has rung; Snooze sets when it rings again.
export const AlarmsModel = GObject.registerClass({
    GTypeName: 'HoeenWidgetsAlarmsModel',
    Signals: {
        'changed': {},
        'ring': {param_types: [GObject.TYPE_STRING]},
    },
}, class AlarmsModel extends GObject.Object {
    constructor(settings) {
        super();
        this._settings = settings;
        // what rang in the minute before the shell started is still rung
        this._lastCheck = nowSeconds() - 60;
        this._checkId = 0;
        this._settings.connectObject('changed::alarms', () => {
            this.emit('changed');
            this._schedule();
        }, this);
        // after the computer wakes up: what was due meanwhile, right away
        this._sleepId = Gio.DBus.system.signal_subscribe(LOGIN1, 'org.freedesktop.login1.Manager', 'PrepareForSleep',
            '/org/freedesktop/login1', null, Gio.DBusSignalFlags.NONE, (c, s, p, i, n, params) => {
                if (!params.deepUnpack()[0])
                    this._check();
            });
        this._check();
    }

    get alarms() {
        return parseList(this._settings, 'alarms');
    }

    // in the order of their times
    get sorted() {
        return this.alarms.sort((a, b) => (a.hour - b.hour) || (a.minute - b.minute));
    }

    get snoozeMinutes() {
        return this._settings.get_int('snooze-minutes');
    }

    // the alarm that rings next and when: {alarm, time (unix seconds)}, or null
    next() {
        const now = GLib.DateTime.new_now_local();
        let best = null;
        for (const alarm of this.alarms) {
            const time = nextRing(alarm, now);
            if (time && (!best || time < best.time))
                best = {alarm, time};
        }
        return best;
    }

    setEnabled(id, enabled) {
        this._change(id, alarm => {
            alarm.enabled = enabled;
            alarm.snooze = 0;
        });
    }

    snooze(id) {
        this._change(id, alarm => {
            alarm.enabled = true;
            alarm.snooze = nowSeconds() + this.snoozeMinutes * 60;
        });
    }

    _change(id, change) {
        const alarms = this.alarms;
        const alarm = alarms.find(a => a.id === id);
        if (!alarm)
            return;
        change(alarm);
        this._settings.set_string('alarms', JSON.stringify(alarms));
    }

    // checked at every full minute, and sooner when an alarm is due sooner
    _schedule() {
        if (this._checkId)
            GLib.source_remove(this._checkId);
        const nowMsec = Math.floor(GLib.get_real_time() / 1000);
        let delay = 60000 - nowMsec % 60000;
        const next = this.next();
        if (next)
            delay = Math.min(delay, next.time * 1000 - nowMsec);
        delay = Math.max(250, Math.min(ALARM_CHECK_MAX_MSEC, delay));
        this._checkId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, delay, () => {
            this._checkId = 0;
            this._check();
            return GLib.SOURCE_REMOVE;
        });
    }

    _check() {
        const now = GLib.DateTime.new_now_local();
        const nowUnix = now.to_unix();
        const alarms = this.alarms;
        const rung = [];
        let changed = false;
        for (const alarm of alarms) {
            if (!alarm.enabled)
                continue;
            const snooze = alarm.snooze ?? 0;
            let due = null;
            if (snooze > 0 && snooze <= nowUnix) {
                due = snooze;
                alarm.snooze = 0;
                changed = true;
            } else if (snooze <= 0) {
                due = lastDue(alarm, now);
            }
            if (!due || due <= this._lastCheck || nowUnix - due > ALARM_LATE_SECONDS)
                continue;
            rung.push({...alarm});
            if (!(alarm.days ?? []).length) {
                alarm.enabled = false;
                changed = true;
            }
        }
        this._lastCheck = nowUnix;
        if (changed)
            this._settings.set_string('alarms', JSON.stringify(alarms));
        rung.forEach(alarm => this.emit('ring', JSON.stringify(alarm)));
        this._schedule();
    }

    destroy() {
        if (this._checkId)
            GLib.source_remove(this._checkId);
        this._checkId = 0;
        Gio.DBus.system.signal_unsubscribe(this._sleepId);
        this._settings.disconnectObject(this);
    }
});

/* ---------- Calendar Hoeen: events for the Calendar widget ---------- */

const CALENDAR_EVENTS = 'io.github.rettungsreifen.CalendarEvents';
const CALENDAR_EVENTS_PATH = '/io/github/rettungsreifen/CalendarEvents';
const CALENDAR_EVENTS_INTERFACE = 'io.github.rettungsreifen.CalendarEvents1';
const CALENDAR_REFRESH_SECONDS = 15 * 60;

function localMidnight(dt) {
    return GLib.DateTime.new_local(dt.get_year(), dt.get_month(), dt.get_day_of_month(), 0, 0, 0);
}

// The events of the calendars shown in Calendar Hoeen, from its events service (D-Bus started; GNOME Shell keeps
// calendars out of its own process): asked only while a Calendar widget wants them, from a week before the month
// to two weeks ahead. events: [{uid, summary, location, start, end, allDay, color, calendar}] (unix seconds).
export const CalendarEventsModel = GObject.registerClass({
    GTypeName: 'HoeenWidgetsCalendarEventsModel',
    Signals: {
        'changed': {},
    },
}, class CalendarEventsModel extends GObject.Object {
    constructor() {
        super();
        this.events = [];
        this.available = false;
        this._users = 0;
        this._signalId = 0;
        this._refreshId = 0;
        this._midnightId = 0;
        this._cancellable = null;
    }

    acquire() {
        if (this._users++ === 0)
            this._start();
    }

    release() {
        if (--this._users === 0)
            this._stop();
    }

    _start() {
        this._signalId = Gio.DBus.session.signal_subscribe(CALENDAR_EVENTS, CALENDAR_EVENTS_INTERFACE, 'Changed',
            CALENDAR_EVENTS_PATH, null, Gio.DBusSignalFlags.NONE, () => this._fetch());
        this._refreshId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, CALENDAR_REFRESH_SECONDS, () => {
            this._fetch();
            return GLib.SOURCE_CONTINUE;
        });
        this._scheduleMidnight();
        this._fetch();
    }

    _scheduleMidnight() {
        const now = GLib.DateTime.new_now_local();
        const seconds = localMidnight(now).add_days(1).to_unix() - now.to_unix() + 2;
        this._midnightId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, Math.max(1, seconds), () => {
            this._midnightId = 0;
            this._fetch();
            this._scheduleMidnight();
            return GLib.SOURCE_REMOVE;
        });
    }

    _stop() {
        if (this._signalId)
            Gio.DBus.session.signal_unsubscribe(this._signalId);
        for (const id of [this._refreshId, this._midnightId]) {
            if (id)
                GLib.source_remove(id);
        }
        this._signalId = this._refreshId = this._midnightId = 0;
        this._cancellable?.cancel();
        this._cancellable = null;
    }

    _range() {
        const today = localMidnight(GLib.DateTime.new_now_local());
        const month = GLib.DateTime.new_local(today.get_year(), today.get_month(), 1, 0, 0, 0);
        const until = Math.max(month.add_days(45).to_unix(), today.add_days(15).to_unix());
        return [month.add_days(-7).to_unix(), until];
    }

    _fetch() {
        this._cancellable?.cancel();
        const cancellable = new Gio.Cancellable();
        this._cancellable = cancellable;
        Gio.DBus.session.call(CALENDAR_EVENTS, CALENDAR_EVENTS_PATH, CALENDAR_EVENTS_INTERFACE, 'GetEvents',
            new GLib.Variant('(xx)', this._range()), new GLib.VariantType('(s)'), Gio.DBusCallFlags.NONE, 20000,
            cancellable, (connection, result) => {
                if (cancellable.is_cancelled())
                    return;
                try {
                    const [json] = connection.call_finish(result).deepUnpack();
                    this.events = JSON.parse(json);
                    this.available = true;
                } catch (e) {
                    // no Calendar Hoeen: no events
                    this.events = [];
                    this.available = false;
                }
                this.emit('changed');
            });
    }

    // the events on a day (local midnight)
    eventsOn(day) {
        const start = day.to_unix(), end = day.add_days(1).to_unix();
        return this.events.filter(e => e.start < end && (e.end > start || (e.end <= e.start && e.start >= start)));
    }

    hasEvents(day) {
        return this.eventsOn(day).length > 0;
    }

    // what is still to come (or going on), soonest first; whole days of today first
    upcoming(limit) {
        const now = GLib.DateTime.new_now_local().to_unix();
        return this.events.filter(e => e.end > now)
            .sort((a, b) => (a.start - b.start) || (b.allDay - a.allDay))
            .slice(0, limit);
    }

    destroy() {
        this._users = 0;
        this._stop();
    }
});

/* ---------- Reminders Hoeen ---------- */

const REMINDERS = 'io.github.rettungsreifen.Reminders.Service';
const REMINDERS_PATH = '/io/github/rettungsreifen/Reminders/Service';
const REMINDERS_INTERFACE = 'io.github.rettungsreifen.Reminders1';

// Reminders Hoeen's reminders, from its service (D-Bus started): asked only while a Reminders widget wants them.
// 'changed' when they changed; lists is what the widgets' menu offers.
export const RemindersModel = GObject.registerClass({
    GTypeName: 'HoeenWidgetsRemindersModel',
    Signals: {
        'changed': {},
    },
}, class RemindersModel extends GObject.Object {
    constructor() {
        super();
        this.lists = [];
        this.available = false;
        this._users = 0;
        this._signalId = 0;
        this._cancellable = null;
    }

    acquire() {
        if (this._users++ > 0)
            return;
        this._cancellable = new Gio.Cancellable();
        this._signalId = Gio.DBus.session.signal_subscribe(REMINDERS, REMINDERS_INTERFACE, 'Changed', REMINDERS_PATH,
            null, Gio.DBusSignalFlags.NONE, () => {
                this._fetchLists();
                this.emit('changed');
            });
        this._fetchLists();
    }

    release() {
        if (--this._users > 0)
            return;
        if (this._signalId)
            Gio.DBus.session.signal_unsubscribe(this._signalId);
        this._signalId = 0;
        this._cancellable?.cancel();
        this._cancellable = null;
    }

    _call(method, params, type, callback) {
        Gio.DBus.session.call(REMINDERS, REMINDERS_PATH, REMINDERS_INTERFACE, method, params,
            type ? new GLib.VariantType(type) : null, Gio.DBusCallFlags.NONE, 20000, this._cancellable,
            (connection, result) => {
                try {
                    const reply = connection.call_finish(result);
                    this.available = true;
                    callback?.(reply ? reply.deepUnpack() : null, null);
                } catch (e) {
                    if (e.matches?.(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                        return;
                    this.available = false;
                    callback?.(null, e);
                }
            });
    }

    _fetchLists() {
        this._call('GetLists', null, '(s)', reply => {
            if (reply)
                this.lists = JSON.parse(reply[0]);
        });
    }

    // a list's reminders: callback({title, color, count, items} | null)
    get(list, limit, callback) {
        this._call('GetReminders', new GLib.Variant('(si)', [list, limit]), '(s)',
            reply => callback(reply ? JSON.parse(reply[0]) : null));
    }

    setCompleted(item, done) {
        this._call('SetCompleted', new GLib.Variant('(ssb)', [item.list, item.uid, done]), null, null);
    }

    destroy() {
        this._users = 1;
        this.release();
    }
});

/* ---------- notes (Notes Hoeen) ---------- */

const NOTES_FILE = GLib.build_filenamev([GLib.get_user_data_dir(), 'hoeen-notes', 'notes.json']);
// a checklist item begins with one of these (as Notes Hoeen writes it)
export const NOTE_UNCHECKED = '○ ';
export const NOTE_CHECKED = '● ';

// Notes Hoeen's notes, read from its file, and again whenever Notes saves it (it renames a new file into place): the
// ones not deleted, the pinned first, then the newest
export const NotesModel = GObject.registerClass({
    Signals: {'changed': {}},
}, class NotesModel extends GObject.Object {
    constructor() {
        super();
        this.notes = [];
        this.folders = [];
        this._users = 0;
        this._monitor = null;
        this._reloadId = 0;
        this._cancellable = null;
    }

    acquire() {
        if (this._users++ > 0)
            return;
        this._cancellable = new Gio.Cancellable();
        const file = Gio.File.new_for_path(NOTES_FILE);
        try {
            this._monitor = file.monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, null);
            this._monitor.connect('changed', () => {
                // a save is several events: read once they are over
                if (this._reloadId)
                    GLib.source_remove(this._reloadId);
                this._reloadId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 200, () => {
                    this._reloadId = 0;
                    this._load();
                    return GLib.SOURCE_REMOVE;
                });
            });
        } catch (e) {
            console.debug(`Widgets Hoeen: cannot watch the notes: ${e.message}`);
        }
        this._load();
    }

    release() {
        if (--this._users > 0)
            return;
        this._monitor?.cancel();
        this._monitor = null;
        if (this._reloadId)
            GLib.source_remove(this._reloadId);
        this._reloadId = 0;
        this._cancellable?.cancel();
        this._cancellable = null;
    }

    _load() {
        Gio.File.new_for_path(NOTES_FILE).load_contents_async(this._cancellable, (file, result) => {
            try {
                const [, bytes] = file.load_contents_finish(result);
                const data = JSON.parse(new TextDecoder().decode(bytes));
                this.folders = data.folders ?? [];
                this.notes = (data.notes ?? []).filter(note => !note.deleted)
                    .sort((a, b) => (b.pinned === true) - (a.pinned === true) || b.modified - a.modified);
            } catch (e) {
                if (e.matches?.(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                    return;
                this.notes = [];
            }
            this.emit('changed');
        });
    }

    folderName(id) {
        return this.folders.find(folder => folder.id === id)?.name ?? 'Notes';
    }

    destroy() {
        this._users = 1;
        this.release();
    }
});
