import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';

import {GAME_VARIABLE, NOT_GAMES, readEnvironment} from './overlay.js';

/*
 * Quitting games completely (setting game-quit-on-close, off by default): some games, Proton and Wine ones in
 * particular, keep running in the background after their window was closed, and Steam still shows them as running.
 * With the setting on, once the last window of a game Steam or Lutris started has closed and none has come back for
 * GRACE_SEC (a launcher closes before the game's own window opens), every process of that game is asked to end
 * (SIGTERM) and the ones still there KILL_DELAY_SEC later are killed (SIGKILL). A game's processes are the ones with
 * its SteamGameId / SteamAppId / LUTRIS_GAME_UUID (Proton, Wine's server and Steam's launch wrapper too); the Steam
 * client is never one of them.
 */

const GRACE_SEC = 20;
const KILL_DELAY_SEC = 5;

// the variable naming the game, e.g. "SteamGameId=1091500"
function gameVariable(environment) {
    for (let name of ['SteamGameId', 'SteamAppId', 'LUTRIS_GAME_UUID']) {
        let variable = environment.find(v => {
            let match = GAME_VARIABLE.exec(v);
            return match && match[1] === name && match[2] !== '0';
        });
        if (variable)
            return variable;
    }
    return null;
}

function readText(path) {
    return new Promise(resolve => {
        Gio.File.new_for_path(path).load_contents_async(null, (file, result) => {
            try {
                resolve(new TextDecoder().decode(file.load_contents_finish(result)[1]).trim());
            } catch {
                resolve('');
            }
        });
    });
}

// the processes with that variable (only the user's own can be read)
async function gameProcesses(variable) {
    let pids = [];
    let dir = GLib.Dir.open('/proc', 0);
    for (let name = dir.read_name(); name !== null; name = dir.read_name()) {
        if (/^\d+$/.test(name))
            pids.push(name);
    }
    dir.close();

    let found = await Promise.all(pids.map(async pid => {
        let environment = await readEnvironment(pid);
        if (!environment.includes(variable))
            return null;
        return NOT_GAMES.test(await readText(`/proc/${pid}/comm`)) ? null : pid;
    }));
    return found.filter(pid => pid !== null);
}

function signal(pids, name) {
    try {
        Gio.Subprocess.new(['kill', `-${name}`, ...pids], Gio.SubprocessFlags.STDERR_SILENCE);
    } catch (e) {
        console.warn(`Vitals: could not end the game: ${e.message}`);
    }
}

export class GameReaper {
    constructor(settings) {
        this._settings = settings;
        // game variable -> {windows, timeoutId}
        this._games = new Map();
        this._sourceIds = new Set();

        this._settings.connectObject('changed::game-quit-on-close', () => this._sync(), this);
        this._sync();
    }

    _sync() {
        let active = this._settings.get_boolean('game-quit-on-close');
        if (active === this._active)
            return;
        if (active)
            this._start();
        else
            this._stop();
    }

    _start() {
        this._active = true;
        global.display.connectObject('window-created', (_display, window) => this._track(window), this);
        for (let actor of global.get_window_actors())
            this._track(actor.meta_window);
    }

    _stop() {
        this._active = false;
        global.display.disconnectObject(this);
        for (let game of this._games.values()) {
            for (let window of game.windows)
                window.disconnectObject(this);
        }
        this._games.clear();
        this._clearSources();
    }

    async _track(window) {
        if (window.get_window_type() !== Meta.WindowType.NORMAL || NOT_GAMES.test(window.get_wm_class() ?? ''))
            return;
        let pid = window.get_pid();
        if (pid <= 0)
            return;
        let variable = gameVariable(await readEnvironment(pid));
        // the window may have closed while the environment was read
        if (!variable || !this._active || !window.get_compositor_private())
            return;

        let game = this._games.get(variable);
        if (!game) {
            game = {windows: new Set(), timeoutId: 0};
            this._games.set(variable, game);
        }
        game.windows.add(window);
        if (game.timeoutId) {
            // it came back (the launcher handed over to the game)
            this._removeSource(game.timeoutId);
            game.timeoutId = 0;
        }
        window.connectObject('unmanaged', () => this._closed(variable, window), this);
    }

    _closed(variable, window) {
        window.disconnectObject(this);
        let game = this._games.get(variable);
        if (!game)
            return;
        game.windows.delete(window);
        if (game.windows.size > 0 || game.timeoutId)
            return;

        game.timeoutId = this._addSource(GRACE_SEC, () => {
            game.timeoutId = 0;
            if (game.windows.size === 0) {
                this._games.delete(variable);
                this._quit(variable);
            }
        });
    }

    async _quit(variable) {
        let pids = await gameProcesses(variable);
        if (pids.length === 0 || !this._active)
            return;
        console.log(`Vitals: ending ${variable} (its window was closed): ${pids.join(' ')}`);
        signal(pids, 'TERM');

        this._addSource(KILL_DELAY_SEC, async () => {
            let left = await gameProcesses(variable);
            if (left.length > 0 && this._active)
                signal(left, 'KILL');
        });
    }

    _addSource(seconds, callback) {
        let id = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, seconds, () => {
            this._sourceIds.delete(id);
            callback();
            return GLib.SOURCE_REMOVE;
        });
        this._sourceIds.add(id);
        return id;
    }

    _removeSource(id) {
        GLib.source_remove(id);
        this._sourceIds.delete(id);
    }

    _clearSources() {
        for (let id of this._sourceIds)
            GLib.source_remove(id);
        this._sourceIds.clear();
    }

    destroy() {
        this._settings.disconnectObject(this);
        this._stop();
    }
}
