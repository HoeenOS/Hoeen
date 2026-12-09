// Widgets Hoeen: macOS-like desktop widgets, a Dynamic Island in the top bar's clock island and a bubble with the
// batteries of what is connected beside the bar's left island. With Clock Hoeen installed, its timer is the Timer
// widget's and its alarms ring from here.

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension, gettext as _} from 'resource:///org/gnome/shell/extensions/extension.js';

import {BatteryIsland} from './battery-island.js';
import {disposeCovers} from './cover.js';
import {Desktop} from './desktop.js';
import {DynamicIsland} from './island.js';
import {AlarmsModel, BatteriesModel, CalendarEventsModel, MusicModel, NotesModel, RemindersModel, TimerModel, VitalsModel, WeatherModel, clockSettings} from './models.js';
import {AlarmRinger} from './ringing.js';
import {formatDuration} from './widgets.js';

// whether the shell has just started: extensions are loaded once in a shell's life, enable() comes again after an
// unlock
let shellJustStarted = true;

export default class WidgetsExtension extends Extension {
    enable() {
        this._startupId = 0;
        if (shellJustStarted) {
            shellJustStarted = false;
            this._desktopAtStart();
        }
        this._settings = this.getSettings();
        // Clock Hoeen's settings: its timer, alarms and world clocks (null without it)
        const clock = clockSettings();
        if (clock)
            moveTimer(this._settings, clock);
        this._models = {
            clock,
            alarms: clock ? new AlarmsModel(clock) : null,
            timer: new TimerModel(clock ?? this._settings),
            music: new MusicModel(),
            weather: new WeatherModel(this._settings),
            vitals: new VitalsModel(),
            batteries: new BatteriesModel(),
            calendarEvents: new CalendarEventsModel(),
            reminders: new RemindersModel(),
            notes: new NotesModel(),
        };
        this._models.timer.connectObject('finished', () => this._timerFinished(), this);
        this._ringer = this._models.alarms ? new AlarmRinger(this._models.alarms) : null;

        this._desktop = new Desktop(this, this._settings, this._models);
        this._island = null;
        this._batteryIsland = null;
        this._settings.connectObject(
            'changed::dynamic-island', () => this._syncIsland(),
            'changed::battery-island', () => this._syncBatteryIsland(),
            this);
        this._syncIsland();
        this._syncBatteryIsland();
    }

    disable() {
        this._started(false);
        this._settings.disconnectObject(this);
        this._island?.destroy();
        this._island = null;
        this._batteryIsland?.destroy();
        this._batteryIsland = null;
        this._desktop.destroy();
        this._desktop = null;
        this._ringer?.destroy();
        this._ringer = null;
        this._models.timer.disconnectObject(this);
        // (the Clock's settings have nothing to end)
        Object.values(this._models).forEach(model => model?.destroy?.());
        this._models = null;
        disposeCovers();
        this._settings = null;
    }

    // after login the desktop, not the overview GNOME starts in (only then: the Super key opens it as always). The
    // shell loads extensions while it starts: before its startup animation the overview is left out of it; during the
    // animation (hiding the overview then would stop the shell's start) or after it, the overview goes once the shell
    // has started
    _desktopAtStart() {
        this._noOverview = false;
        if (!Main.layoutManager._startingUp) {
            if (Main.overview.visible)
                Main.overview.hide();
            return;
        }
        if (!Main.overview.visible && Main.sessionMode.hasOverview) {
            Main.sessionMode.hasOverview = false;
            this._noOverview = true;
        }
        this._startupId = Main.layoutManager.connect('startup-complete', () => this._started(true));
    }

    _started(leaveOverview) {
        if (!this._startupId)
            return;
        Main.layoutManager.disconnect(this._startupId);
        this._startupId = 0;
        if (this._noOverview)
            Main.sessionMode.hasOverview = true;
        this._noOverview = false;
        if (leaveOverview && Main.overview.visible)
            Main.overview.hide();
    }

    _syncIsland() {
        const wanted = this._settings.get_boolean('dynamic-island');
        if (wanted && !this._island)
            this._island = new DynamicIsland(this._models);
        else if (!wanted && this._island) {
            this._island.destroy();
            this._island = null;
        }
    }

    _syncBatteryIsland() {
        const wanted = this._settings.get_boolean('battery-island');
        if (wanted && !this._batteryIsland)
            this._batteryIsland = new BatteryIsland(this._models.batteries);
        else if (!wanted && this._batteryIsland) {
            this._batteryIsland.destroy();
            this._batteryIsland = null;
        }
    }

    _timerFinished() {
        const length = formatDuration(this._models.timer.duration);
        Main.notify(_('Timer Finished'), _('Your %s timer is done.').format(length));
        global.display.get_sound_player().play_from_theme('alarm-clock-elapsed', _('Timer finished'), null);
    }
}

// A timer running or paused in Widgets Hoeen's own settings, from before Clock Hoeen was installed, goes on in the
// Clock's (where the Timer widget and the Clock app both find it)
function moveTimer(own, clock) {
    const running = own.get_int64('timer-end') > 0 || own.get_int('timer-remaining') > 0;
    const clockIdle = clock.get_int64('timer-end') === 0 && clock.get_int('timer-remaining') === 0;
    if (!running || !clockIdle)
        return;
    clock.set_int('timer-duration', Math.max(1, Math.min(86400, own.get_int('timer-duration'))));
    clock.set_int('timer-remaining', own.get_int('timer-remaining'));
    clock.set_int64('timer-end', own.get_int64('timer-end'));
    own.set_int64('timer-end', 0);
    own.set_int('timer-remaining', 0);
}
