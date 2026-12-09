import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {UnlockDialog} from 'resource:///org/gnome/shell/ui/unlockDialog.js';
import {Extension, InjectionManager} from 'resource:///org/gnome/shell/extensions/extension.js';

// macOS shows the wallpaper itself, sharp and not darkened
const BACKGROUND_BRIGHTNESS = 1.0;
const BACKGROUND_BLUR = 0;

// share of the primary monitor's height above the date and below the password field
const CLOCK_TOP = 0.07;
const PROMPT_BOTTOM = 0.08;

/*
 * Clock at the top and password prompt at the bottom of the primary monitor, notifications in
 * between. The clock and the prompt live in the same Shell.Stack; their y_align puts them
 * at its top and bottom. Everything else is placed like in GNOME's UnlockDialogLayout.
 */
const LockScreenLayout = GObject.registerClass({
    GTypeName: 'HoeenLockScreenLayout',
}, class LockScreenLayout extends Clutter.LayoutManager {
    _init(dialog) {
        super._init();
        this._dialog = dialog;
    }

    vfunc_get_preferred_width(container, forHeight) {
        return this._dialog._stack.get_preferred_width(forHeight);
    }

    vfunc_get_preferred_height(container, forWidth) {
        return this._dialog._stack.get_preferred_height(forWidth);
    }

    vfunc_allocate(container, box) {
        const dialog = this._dialog;
        const [width, height] = box.get_size();

        const [, stackWidth] = dialog._stack.get_preferred_width(-1);
        const [, notificationsWidth] = dialog._notificationsBox.get_preferred_width(-1);
        const columnWidth = Math.max(stackWidth, notificationsWidth);
        const x1 = Math.floor((width - columnWidth) / 2);
        const top = Math.round(height * CLOCK_TOP);
        const bottom = Math.round(height * (1 - PROMPT_BOTTOM));
        const childBox = new Clutter.ActorBox();

        childBox.set_origin(x1, top);
        childBox.set_size(columnWidth, bottom - top);
        dialog._stack.allocate(childBox);

        const [, clockHeight] = dialog._clock.get_preferred_height(columnWidth);
        const [, promptHeight] = dialog._promptBox.visible
            ? dialog._promptBox.get_preferred_height(columnWidth) : [0, 0];
        const [, notificationsHeight] = dialog._notificationsBox.get_preferred_height(columnWidth);
        const notificationsY = top + clockHeight;
        const notificationsSpace = Math.max(0, bottom - promptHeight - notificationsY);
        childBox.set_origin(x1, notificationsY);
        childBox.set_size(columnWidth, Math.min(notificationsHeight, notificationsSpace));
        dialog._notificationsBox.allocate(childBox);

        // auth method button (bottom start) and user switch buttons (bottom end), as in GNOME
        for (const [actor, atEnd] of [[dialog._authIndicatorButton, false], [dialog._bottomButtonGroup, true]]) {
            if (!actor.visible)
                continue;
            const [, , natWidth, natHeight] = actor.get_preferred_size();
            const rtl = actor.get_text_direction() === Clutter.TextDirection.RTL;
            childBox.set_origin(atEnd === rtl ? box.x1 : box.x2 - natWidth, box.y2 - natHeight);
            childBox.set_size(natWidth, natHeight);
            actor.allocate(childBox);
        }
    }
});

export default class LockScreenExtension extends Extension {
    enable() {
        this._injections = new InjectionManager();

        this._injections.overrideMethod(UnlockDialog.prototype, '_updateBackgroundEffects', () => function () {
            for (const widget of this._backgroundGroup) {
                widget.get_effect('blur')?.set({
                    brightness: BACKGROUND_BRIGHTNESS,
                    radius: BACKGROUND_BLUR,
                });
            }
        });

        // GNOME swaps the clock for the prompt; keep the clock in place like on a Mac
        this._injections.overrideMethod(UnlockDialog.prototype, '_setTransitionProgress', original => function (progress) {
            original.call(this, progress);
            if (this._hoeen)
                this._clock.set({visible: true, opacity: 255, scale_x: 1, scale_y: 1, translation_y: 0});
        });

        // the dialog is created right before the shell switches into the lock screen mode
        this._dialog = null;
        this._retryId = 0;
        if (!this._attach()) {
            let tries = 0;
            this._retryId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 100, () => {
                if (this._attach() || ++tries >= 20) {
                    this._retryId = 0;
                    return GLib.SOURCE_REMOVE;
                }
                return GLib.SOURCE_CONTINUE;
            });
        }
    }

    disable() {
        if (this._retryId) {
            GLib.Source.remove(this._retryId);
            this._retryId = 0;
        }

        // on unlock the dialog is usually destroyed before we get here
        if (this._dialog) {
            this._dialog.disconnectObject(this);
            this._restore(this._dialog);
            this._dialog = null;
        }

        this._injections.clear();
        this._injections = null;
    }

    _findDialog() {
        if (Main.screenShield?._dialog instanceof UnlockDialog)
            return Main.screenShield._dialog;

        for (const child of Main.layoutManager.screenShieldGroup) {
            if (child instanceof UnlockDialog)
                return child;
            for (const grandChild of child) {
                if (grandChild instanceof UnlockDialog)
                    return grandChild;
            }
        }
        return null;
    }

    _attach() {
        const dialog = this._findDialog();
        if (!dialog)
            return false;

        this._dialog = dialog;
        dialog.connectObject('destroy', () => (this._dialog = null), this);

        const mainBox = dialog._stack.get_parent();
        dialog._hoeen = {
            mainBox,
            layout: mainBox.layout_manager,
            clockAlign: dialog._clock.y_align,
            promptAlign: dialog._promptBox.y_align,
        };

        dialog._clock.y_align = Clutter.ActorAlign.START;
        dialog._promptBox.y_align = Clutter.ActorAlign.END;

        // date above the time; no "click or press a key" hint, the password field is already there
        dialog._clock.set_child_below_sibling(dialog._clock._date, dialog._clock._time);
        dialog._clock._hint.hide();

        // macOS writes the date as "Thursday, June 29"; runs after the clock's own update. The clock disposes its
        // wall clock when destroyed, so the handler is forgotten then instead of disconnected later
        const state = dialog._hoeen;
        state.wallClockId = dialog._clock._wallClock.connect('notify::clock', () => this._formatDate(dialog));
        dialog._clock.connectObject('destroy', () => (state.wallClockId = 0), this);
        this._formatDate(dialog);

        // the music player card shows just the music, like the "Now Playing" widget (no app header),
        // with play/pause marked so it can stand out
        const styleMediaMessage = message => {
            message?._header?.hide();
            message?._playPauseButton?.add_style_class_name('hoeen-play-pause');
            // round buttons instead of ones stretched to the card's height
            for (const button of [message?._prevButton, message?._playPauseButton, message?._nextButton])
                button?.set_y_align(Clutter.ActorAlign.CENTER);
        };
        const notifications = dialog._notificationsBox;
        notifications._players?.forEach(styleMediaMessage);
        this._injections.overrideMethod(notifications, '_addPlayer', original => function (player) {
            original.call(this, player);
            styleMediaMessage(this._players.get(player));
        });

        mainBox.layout_manager = new LockScreenLayout(dialog);
        dialog._updateBackgroundEffects();
        dialog._setTransitionProgress(dialog._adjustment.value);

        // like macOS, ask for the password right away instead of after a click
        dialog._showPrompt();
        return true;
    }

    _formatDate(dialog) {
        const german = (GLib.getenv('LC_TIME') || GLib.getenv('LANG') || '').startsWith('de');
        dialog._clock._date.text = GLib.DateTime.new_now_local().format(german ? '%A, %-d. %B' : '%A, %B %-d');
    }

    _restore(dialog) {
        const state = dialog._hoeen;
        if (!state)
            return;
        delete dialog._hoeen;

        dialog._clock.disconnectObject(this);
        if (state.wallClockId) {
            dialog._clock._wallClock.disconnect(state.wallClockId);
            dialog._clock._updateClock();
        }

        state.mainBox.layout_manager = state.layout;
        dialog._clock.y_align = state.clockAlign;
        dialog._promptBox.y_align = state.promptAlign;
        dialog._clock.set_child_above_sibling(dialog._clock._date, dialog._clock._time);
        dialog._clock._hint.show();
    }
}
