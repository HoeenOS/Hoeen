import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

/*
 * Gaming overlay, like MSI Afterburner's on screen display: while a game is in front, a small glass card in its top
 * left corner shows the frame rate and the graphics card, processor and memory (on/off in the preferences).
 *
 * A window is a game when Steam or Lutris started it: they give games an environment variable of their own
 * (SteamAppId/SteamGameId, LUTRIS_GAME_UUID; Lutris finds its games' processes the same way), and Steam's Proton
 * windows are named steam_app_<id>. Optionally any full screen window counts.
 *
 * The frame rate counts the frames the game's window gets on screen (its actor is damaged once per new frame), so a
 * game rendering faster than the monitor refreshes shows the monitor's rate. While the card is shown the game is
 * composited instead of scanned out directly, otherwise the shell could not draw on top of it.
 */

// the rows of the card, each with its values; of several keys for a value the first one that has a reading is shown
// (NVIDIA cards report utilization, others usage; the processor package's temperature, else the hottest sensor)
const ROWS = [
    {name: 'GPU', group: 'gpu', values: [['_gpu#1_utilization_', '_gpu#1_usage_'], ['_gpu#1_temperature_'], ['_gpu#1_power_']]},
    {name: 'VRAM', group: 'gpu', values: [['_gpu#1_memory_used_']]},
    {name: 'CPU', group: 'processor', values: [['_processor_usage_'], ['_temperature_processor_0_', '__temperature_max__']]},
    {name: 'RAM', group: 'memory', values: [['_memory_allocated_']]},
];

export const GAME_VARIABLE = /^(SteamGameId|SteamAppId|LUTRIS_GAME_UUID)=(.+)$/;
// the Steam client itself and its web views carry Steam's variables too
export const NOT_GAMES = /^(steam|steamwebhelper)$/i;
const FPS_INTERVAL = 1000; // ms
const MARGIN = 12; // px from the game's top left corner
const FADE_MSEC = 200;

export function readEnvironment(pid) {
    return new Promise(resolve => {
        Gio.File.new_for_path(`/proc/${pid}/environ`).load_contents_async(null, (file, result) => {
            try {
                let [, bytes] = file.load_contents_finish(result);
                resolve(new TextDecoder().decode(bytes).split('\0'));
            } catch {
                // the process is gone, or not ours
                resolve([]);
            }
        });
    });
}

function startedAsGame(environment) {
    return environment.some(variable => {
        let match = GAME_VARIABLE.exec(variable);
        return match && match[2] !== '0';
    });
}

export class GameOverlay {
    constructor(vitals) {
        // the Vitals panel button: its settings, sensor watchers and polling
        this._vitals = vitals;
        this._settings = vitals._settings;
        // window → Promise<bool>, whether Steam or Lutris started it
        this._started = new WeakMap();
        this._window = null;
        this._syncCount = 0;
        this._watchId = 0;
        this._readings = new Map();
        this._frames = 0;
        this._framesSince = 0;
        this._fpsId = 0;
        this._unredirectDisabled = false;

        this._build();

        global.display.connectObject(
            'notify::focus-window', () => this._sync(),
            'in-fullscreen-changed', () => this._sync(), this);
        Main.overview.connectObject(
            'showing', () => this._sync(),
            'hidden', () => this._sync(), this);
        this._settings.connectObject(
            'changed::game-overlay', () => this._sync(),
            'changed::game-overlay-fullscreen', () => this._sync(), this);
        this._sync();
    }

    _build() {
        this._card = new St.BoxLayout({
            style_class: 'vitals-game-overlay',
            orientation: Clutter.Orientation.VERTICAL,
            visible: false,
            opacity: 0,
        });

        let fpsRow = new St.BoxLayout({style_class: 'vitals-game-overlay-fps-row'});
        this._fps = new St.Label({style_class: 'vitals-game-overlay-fps', text: '–', y_align: Clutter.ActorAlign.END});
        let unit = new St.Label({style_class: 'vitals-game-overlay-unit', text: 'FPS', y_align: Clutter.ActorAlign.END});
        this._frametime = new St.Label({
            style_class: 'vitals-game-overlay-frametime',
            x_expand: true,
            x_align: Clutter.ActorAlign.END,
            y_align: Clutter.ActorAlign.END,
        });
        fpsRow.add_child(this._fps);
        fpsRow.add_child(unit);
        fpsRow.add_child(this._frametime);
        this._card.add_child(fpsRow);

        let layout = new Clutter.GridLayout({column_spacing: 10, row_spacing: 2});
        let grid = new St.Widget({style_class: 'vitals-game-overlay-grid', layout_manager: layout});
        this._rows = ROWS.map((row, r) => {
            let name = new St.Label({style_class: `vitals-game-overlay-name vitals-game-overlay-${row.group}`, text: row.name});
            layout.attach(name, 0, r, 1, 1);
            let values = row.values.map((keys, c) => {
                let label = new St.Label({style_class: 'vitals-game-overlay-value', x_align: Clutter.ActorAlign.END});
                layout.attach(label, c + 1, r, 1, 1);
                return {keys, label};
            });
            return {name, values};
        });
        this._card.add_child(grid);

        // in front of the windows, also full screen ones; not reactive, so clicks go through to the game
        Main.layoutManager.addTopChrome(this._card);
    }

    // the game in front, if any; reading a process's environment takes a moment, so only the last call shows
    async _sync() {
        let count = ++this._syncCount;
        let window = global.display.focus_window;
        let wanted = this._settings.get_boolean('game-overlay') && !Main.overview.visible && window;
        let game = wanted && await this._isGame(window) ? window : null;
        if (count !== this._syncCount || !this._card)
            return;
        this._show(game);
    }

    _isGame(window) {
        if (window.get_window_type() !== Meta.WindowType.NORMAL)
            return Promise.resolve(false);
        let wmClass = window.get_wm_class() ?? '';
        if (NOT_GAMES.test(wmClass))
            return Promise.resolve(false);
        if (/^steam_app_\d+$/.test(wmClass) ||
            (this._settings.get_boolean('game-overlay-fullscreen') && window.is_fullscreen()))
            return Promise.resolve(true);

        let started = this._started.get(window);
        if (!started) {
            let pid = window.get_pid();
            started = pid > 0 ? readEnvironment(pid).then(startedAsGame) : Promise.resolve(false);
            this._started.set(window, started);
        }
        return started;
    }

    _show(window) {
        if (window === this._window) {
            this._place();
            return;
        }
        this._unfollow();
        this._window = window;

        if (!window) {
            this._card.remove_all_transitions();
            this._card.ease({
                opacity: 0,
                duration: FADE_MSEC,
                mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                onComplete: () => this._card.hide(),
            });
            this._setUnredirect(true);
            return;
        }

        // follow the game, count its frames
        window.connectObject(
            'position-changed', () => this._place(),
            'size-changed', () => this._place(),
            'unmanaged', () => this._show(null), this);
        window.get_compositor_private()?.connectObject('damaged', () => this._frames++, this);
        this._frames = 0;
        this._framesSince = GLib.get_monotonic_time();
        this._fps.text = '–';
        this._frametime.text = '';
        this._fpsId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, FPS_INTERVAL, () => {
            this._updateFps();
            return GLib.SOURCE_CONTINUE;
        });

        // the sensors once a second while the card is shown
        let keys = ROWS.flatMap(row => row.values.flat());
        this._watchId = this._vitals.watchSensors(keys, readings => this._update(readings));
        this._update(this._vitals.readings(keys));
        this._vitals.setFastPolling(true);

        this._setUnredirect(false);
        this._place();
        this._card.remove_all_transitions();
        this._card.show();
        this._card.ease({opacity: 255, duration: FADE_MSEC, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
    }

    _unfollow() {
        if (this._window) {
            this._window.disconnectObject(this);
            this._window.get_compositor_private()?.disconnectObject(this);
        }
        if (this._fpsId) {
            GLib.Source.remove(this._fpsId);
            this._fpsId = 0;
        }
        if (this._watchId) {
            this._vitals.unwatchSensors(this._watchId);
            this._watchId = 0;
            this._vitals.setFastPolling(false);
        }
    }

    // full screen games at the corner of their monitor, windowed ones at the corner of their picture, below the title bar
    _place() {
        if (!this._window)
            return;
        let margin = MARGIN * St.ThemeContext.get_for_stage(global.stage).scale_factor;
        let monitor = Main.layoutManager.monitors[this._window.get_monitor()];
        let corner = this._window.is_fullscreen() && monitor ? monitor
            : this._window.frame_rect_to_client_rect(this._window.get_frame_rect());
        this._card.set_position(Math.round(corner.x + margin), Math.round(corner.y + margin));
    }

    _updateFps() {
        let now = GLib.get_monotonic_time();
        let seconds = (now - this._framesSince) / 1e6;
        let fps = seconds > 0 ? this._frames / seconds : 0;
        this._frames = 0;
        this._framesSince = now;
        this._fps.text = String(Math.round(fps));
        this._frametime.text = fps >= 1 ? `${(1000 / fps).toFixed(1)} ms` : '';
    }

    _update(readings) {
        for (let reading of readings)
            this._readings.set(reading.key, reading);

        for (let row of this._rows) {
            let shown = false;
            for (let {keys, label} of row.values) {
                let reading = keys.map(key => this._readings.get(key)).find(found => found?.value);
                label.text = reading?.value ?? '';
                // Vitals' warning color past a threshold
                label.style = reading?.style || null;
                label.visible = !!reading;
                shown ||= !!reading;
            }
            row.name.visible = shown;
        }
    }

    // a game shown directly by the display would hide the card
    _setUnredirect(enabled) {
        if (enabled === !this._unredirectDisabled)
            return;
        if (enabled)
            global.compositor.enable_unredirect();
        else
            global.compositor.disable_unredirect();
        this._unredirectDisabled = !enabled;
    }

    destroy() {
        this._unfollow();
        this._window = null;
        this._setUnredirect(true);
        global.display.disconnectObject(this);
        Main.overview.disconnectObject(this);
        this._settings.disconnectObject(this);
        this._card.destroy();
        this._card = null;
        this._vitals = null;
    }
}
