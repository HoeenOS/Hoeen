import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import GnomeDesktop from 'gi://GnomeDesktop';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {BackgroundManager} from 'resource:///org/gnome/shell/ui/background.js';
import {MonitorConstraint} from 'resource:///org/gnome/shell/ui/layout.js';
import {LoginDialog} from 'resource:///org/gnome/shell/gdm/loginDialog.js';
import {Extension, InjectionManager} from 'resource:///org/gnome/shell/extensions/extension.js';

// share of the primary monitor's height above the date and below the password field, as on the lock screen
const CLOCK_TOP = 0.07;
const PROMPT_BOTTOM = 0.08;

export default class LoginScreenExtension extends Extension {
    enable() {
        this._injections = new InjectionManager();
        this._dialog = null;
        this._bgManagers = [];
        this._activateId = 0;
        this._autoActivated = false;

        // the greeter opens its dialog when the startup animation is prepared, possibly after we are enabled
        const extension = this;
        this._injections.overrideMethod(LoginDialog.prototype, 'open', original => function (...args) {
            const opened = original.apply(this, args);
            extension._attach(this);
            return opened;
        });

        if (Main.screenShield?._dialog instanceof LoginDialog)
            this._attach(Main.screenShield._dialog);
    }

    disable() {
        this._detach();
        this._injections.clear();
        this._injections = null;
    }

    _attach(dialog) {
        if (this._dialog === dialog)
            return;
        this._detach();

        this._dialog = dialog;
        dialog.connectObject('destroy', () => this._detach(true), this);
        const group = dialog.get_parent();

        // the gdm user's desktop background on every monitor, under the dialog. install.sh sets it to a blurred and
        // dimmed copy of your wallpaper: GNOME's blur effect leaves monitors left of the primary one empty here
        this._backgrounds = new Clutter.Actor();
        this._backgrounds.connect('destroy', () => {
            this._bgManagers.forEach(manager => manager.destroy());
            this._bgManagers = [];
            this._backgrounds = null;
        });
        group.insert_child_below(this._backgrounds, null);

        // date and a large time at the top of the primary monitor, fading in with the dialog
        this._clockBin = new St.Widget({layout_manager: new Clutter.BinLayout()});
        this._clockBin.connect('destroy', () => (this._clockBin = null));
        this._clockBin.add_constraint(new MonitorConstraint({primary: true}));
        this._clock = new St.BoxLayout({
            style_class: 'hoeen-login-clock',
            orientation: Clutter.Orientation.VERTICAL,
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.START,
            x_expand: true,
            y_expand: true,
        });
        this._date = new St.Label({style_class: 'hoeen-login-clock-date', x_align: Clutter.ActorAlign.CENTER});
        this._time = new St.Label({style_class: 'hoeen-login-clock-time', x_align: Clutter.ActorAlign.CENTER});
        this._clock.add_child(this._date);
        this._clock.add_child(this._time);
        this._clockBin.add_child(this._clock);
        group.insert_child_above(this._clockBin, this._backgrounds);
        this._opacityBinding = dialog.bind_property('opacity', this._clockBin, 'opacity', GObject.BindingFlags.SYNC_CREATE);

        this._wallClock = new GnomeDesktop.WallClock({time_only: true});
        this._wallClock.connectObject('notify::clock', () => this._updateClock(), this);
        this._updateClock();

        Main.layoutManager.connectObject('monitors-changed', () => this._updateMonitors(), this);
        this._updateMonitors();

        // the large clock replaces the one in the top bar
        Main.sessionMode.connectObject('updated', () => Main.panel.statusArea.dateMenu?.container.hide(), this);
        Main.panel.statusArea.dateMenu?.container.hide();

        // no distribution logo under the password field
        dialog._logoBin.hide();

        // avatar and password field at the bottom instead of the middle
        this._injections.overrideMethod(dialog, '_getFixedTopActorAllocation', original => function (dialogBox, actor) {
            const box = original.call(this, dialogBox, actor);
            const bottom = dialogBox.y2 - Math.round((dialogBox.y2 - dialogBox.y1) * PROMPT_BOTTOM);
            box.set_origin(box.x1, bottom - box.get_height());
            return box;
        });
        dialog.queue_relayout();

        // with a single account, ask for its password right away like macOS (once; Escape still shows the list)
        dialog._userList.connectObject('item-added', () => this._queueActivateSingleUser(), this);
        dialog._userSelectionBox.connectObject('notify::visible', () => this._queueActivateSingleUser(), this);
        this._queueActivateSingleUser();
    }

    _detach(destroyed = false) {
        if (this._activateId) {
            GLib.Source.remove(this._activateId);
            this._activateId = 0;
        }

        const dialog = this._dialog;
        if (!dialog)
            return;
        this._dialog = null;

        this._injections.restoreMethod(dialog, '_getFixedTopActorAllocation');
        if (!destroyed) {
            dialog.disconnectObject(this);
            dialog._userList.disconnectObject(this);
            dialog._userSelectionBox.disconnectObject(this);
            dialog._logoBin.show();
            dialog.queue_relayout();
        }

        Main.sessionMode.disconnectObject(this);
        Main.panel.statusArea.dateMenu?.container.show();
        Main.layoutManager.disconnectObject(this);

        this._wallClock.disconnectObject(this);
        this._wallClock.run_dispose();
        this._wallClock = null;

        this._opacityBinding.unbind();
        this._opacityBinding = null;
        // when the shell quits, the dialog's parent may have destroyed them already
        this._clockBin?.destroy();
        this._clock = this._date = this._time = null;
        this._backgrounds?.destroy();
    }

    _updateMonitors() {
        // like GNOME's lock screen
        this._bgManagers.forEach(manager => manager.destroy());
        this._bgManagers = [];
        this._backgrounds.destroy_all_children();
        Main.layoutManager.monitors.forEach((monitor, monitorIndex) => {
            const {x, y, width, height} = monitor;
            const widget = new St.Widget({x, y, width, height});
            this._bgManagers.push(new BackgroundManager({container: widget, monitorIndex, controlPosition: false}));
            this._backgrounds.add_child(widget);
        });

        const primary = Main.layoutManager.primaryMonitor;
        // St resets margins from CSS, so move it down
        this._clock.translation_y = primary ? Math.round(primary.height * CLOCK_TOP) : 0;
    }

    _updateClock() {
        // macOS writes the date as "Thursday, June 29"
        const german = (GLib.getenv('LC_TIME') || GLib.getenv('LANG') || '').startsWith('de');
        this._date.text = GLib.DateTime.new_now_local().format(german ? '%A, %-d. %B' : '%A, %B %-d');
        this._time.text = this._wallClock.clock;
    }

    _queueActivateSingleUser() {
        if (this._autoActivated || this._activateId)
            return;

        // the user list adds all accounts in one go; look once it is done
        this._activateId = GLib.idle_add(GLib.PRIORITY_DEFAULT, () => {
            this._activateId = 0;
            const dialog = this._dialog;
            if (dialog?._userSelectionBox.visible && dialog._userList.numItems() === 1) {
                this._autoActivated = true;
                const [item] = dialog._userList._items.values();
                dialog._onUserListActivated(item);
            }
            return GLib.SOURCE_REMOVE;
        });
    }
}
