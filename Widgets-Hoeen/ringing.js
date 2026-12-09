// Clock Hoeen's alarms ring here, in GNOME Shell, so also while the app is closed: a notification that stays (also
// over Do Not Disturb, as an urgent one) with Snooze and Stop, and the alarm sound again and again until one of them
// is chosen, at most ten minutes.

import Gio from 'gi://Gio';
import GioUnix from 'gi://GioUnix';
import GLib from 'gi://GLib';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as MessageTray from 'resource:///org/gnome/shell/ui/messageTray.js';

import {formatHM} from './widgets.js';

const SOUND = 'alarm-clock-elapsed';
const SOUND_EVERY_MSEC = 3000;
const RING_SECONDS = 10 * 60;
const CLOCK_APP = 'io.github.rettungsreifen.Clock.desktop';

export class AlarmRinger {
    constructor(alarms) {
        this._alarms = alarms;
        this._ringing = new Map();      // alarm id -> {notification, soundId, endId}
        this._source = null;
        this._alarms.connectObject('ring', (model, json) => this._ring(JSON.parse(json)), this);
    }

    _getSource() {
        if (!this._source) {
            this._source = new MessageTray.Source({title: 'Clock', iconName: 'alarm-symbolic'});
            this._source.connect('destroy', () => {
                this._source = null;
            });
            Main.messageTray.add(this._source);
        }
        return this._source;
    }

    _ring(alarm) {
        this._stop(alarm.id);
        const time = formatHM(alarm.hour, alarm.minute);
        const notification = new MessageTray.Notification({
            source: this._getSource(),
            title: alarm.label || 'Alarm',
            body: time,
            urgency: MessageTray.Urgency.CRITICAL,
            resident: true,
        });
        notification.addAction(`Snooze (${this._alarms.snoozeMinutes} min)`, () => {
            this._alarms.snooze(alarm.id);
            this._stop(alarm.id);
        });
        notification.addAction('Stop', () => this._stop(alarm.id));
        notification.connect('activated', () => {
            this._stop(alarm.id);
            GioUnix.DesktopAppInfo.new(CLOCK_APP)?.launch_action('alarms', global.create_app_launch_context(0, -1));
        });
        // closing it is Stop too
        notification.connect('destroy', () => this._stop(alarm.id, false));

        const play = () => global.display.get_sound_player().play_from_theme(SOUND, alarm.label || 'Alarm', null);
        play();
        const ringing = {
            notification,
            soundId: GLib.timeout_add(GLib.PRIORITY_DEFAULT, SOUND_EVERY_MSEC, () => {
                play();
                return GLib.SOURCE_CONTINUE;
            }),
            endId: GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, RING_SECONDS, () => {
                ringing.endId = 0;
                this._stop(alarm.id);
                return GLib.SOURCE_REMOVE;
            }),
        };
        this._ringing.set(alarm.id, ringing);
        this._getSource().addNotification(notification);
    }

    get ringing() {
        return this._ringing.size > 0;
    }

    _stop(id, destroyNotification = true) {
        const ringing = this._ringing.get(id);
        if (!ringing)
            return;
        this._ringing.delete(id);
        if (ringing.soundId)
            GLib.source_remove(ringing.soundId);
        if (ringing.endId)
            GLib.source_remove(ringing.endId);
        if (destroyNotification)
            ringing.notification.destroy();
    }

    destroy() {
        this._alarms.disconnectObject(this);
        [...this._ringing.keys()].forEach(id => this._stop(id));
        this._source?.destroy();
        this._source = null;
    }
}
