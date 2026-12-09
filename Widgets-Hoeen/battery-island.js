// A glass bubble of its own beside the top bar's left island: the batteries of what is connected (mouse, keyboard,
// controller, headphones ...), a symbol and the level each, green while charging and red when low. A click opens a
// glass card with every device by name and, for earbuds, their left, right and case batteries. Hidden while nothing
// with a battery is there (a laptop's own battery doesn't count: the bar shows it already).
//
// The top bar's islands are its three boxes (Glass Panel Hoeen draws them as glass), and the bar has no place for a
// fourth, so the bubble is chrome of its own beside the left box, following it (and the bar sliding away).

import Clutter from 'gi://Clutter';
import Meta from 'gi://Meta';
import Pango from 'gi://Pango';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {gettext as _} from 'resource:///org/gnome/shell/extensions/extension.js';

import {boltArea} from './widgets.js';

// the space between the left island and the bubble, as between the islands and the screen's edge
const GAP = 8;
// at most this many devices in the bar; the card lists all
const MAX_SHOWN = 6;
const BAR_WIDTH = 64;

function stateClass(item) {
    if (item.charging)
        return ' hoeen-battery-charging';
    return item.low ? ' hoeen-battery-low' : '';
}

function percent(level) {
    return _('%d %%').format(Math.round(level));
}

export class BatteryIsland {
    constructor(batteries) {
        this._model = batteries;

        this._box = new St.BoxLayout({style_class: 'hoeen-battery-island-box', y_align: Clutter.ActorAlign.CENTER});
        this._bubble = new St.Button({
            style_class: 'hoeen-battery-island',
            child: this._box,
            can_focus: true,
            accessible_name: _('Batteries'),
            visible: false,
        });
        Main.layoutManager.addTopChrome(this._bubble, {trackFullscreen: true});

        // the card: a menu of the bubble, so a click elsewhere or Escape closes it
        this._menu = new PopupMenu.PopupMenu(this._bubble, 0.5, St.Side.TOP);
        this._menu.box.add_style_class_name('hoeen-battery-menu');
        this._menu.actor.hide();
        Main.uiGroup.add_child(this._menu.actor);
        this._manager = new PopupMenu.PopupMenuManager(this._bubble);
        this._manager.addMenu(this._menu);
        this._menu.connect('open-state-changed', (menu, open) => {
            if (open)
                this._bubble.add_style_pseudo_class('checked');
            else
                this._bubble.remove_style_pseudo_class('checked');
        });
        this._bubble.connect('clicked', () => {
            if (!this._menu.isOpen)
                this._fillMenu();
            this._menu.toggle();
        });

        Main.panel._leftBox.connectObject('notify::allocation', () => this._queuePlace(), this);
        Main.panel.connectObject('notify::translation-y', () => this._place(), 'notify::visible', () => this._sync(), this);
        Main.layoutManager.connectObject('monitors-changed', () => this._queuePlace(), this);
        this._model.connectObject('changed', () => this._sync(), this);
        this._placeLater = 0;
        this._sync();
    }

    // not while the bar is being laid out (the left box tells its new size then): just before the next frame
    _queuePlace() {
        if (this._placeLater)
            return;
        this._placeLater = global.compositor.get_laters().add(Meta.LaterType.BEFORE_REDRAW, () => {
            this._placeLater = 0;
            this._place();
            return false;
        });
    }

    _place() {
        const leftBox = Main.panel._leftBox;
        if (!this._bubble || !leftBox.mapped)
            return;
        const [x, y] = leftBox.get_transformed_position();
        const [width, height] = leftBox.get_transformed_size();
        this._bubble.set_position(Math.round(x + width + GAP), Math.round(y));
        this._bubble.height = Math.round(height);
    }

    _sync() {
        // the computer's own battery is in the bar already (the system menu's)
        const devices = this._model.devices.filter(device => !device.computer);
        this._box.destroy_all_children();
        for (const device of devices.slice(0, MAX_SHOWN)) {
            const item = new St.BoxLayout({style_class: 'hoeen-battery-item', y_align: Clutter.ActorAlign.CENTER});
            const state = stateClass(device);
            item.add_child(new St.Icon({icon_name: device.icon, style_class: `hoeen-battery-icon${state}`,
                y_align: Clutter.ActorAlign.CENTER}));
            if (device.charging)
                item.add_child(boltArea(`hoeen-battery-bolt${state}`));
            item.add_child(new St.Label({text: percent(device.level), style_class: `hoeen-battery-level${state}`,
                y_align: Clutter.ActorAlign.CENTER}));
            this._box.add_child(item);
        }
        this._bubble.visible = devices.length > 0 && Main.panel.visible;
        if (!this._bubble.visible)
            this._menu.close();
        else if (this._menu.isOpen)
            this._fillMenu();
        this._queuePlace();
    }

    _row(icon, name, level, charging, low, indent) {
        const item = new PopupMenu.PopupBaseMenuItem({reactive: false, can_focus: false,
            style_class: `hoeen-battery-row${indent ? ' hoeen-battery-row-part' : ''}`});
        const state = stateClass({charging, low});
        item.add_child(new St.Icon({icon_name: icon, style_class: `hoeen-battery-row-icon${state}`,
            y_align: Clutter.ActorAlign.CENTER}));
        const text = new St.Label({text: name, x_expand: true, y_align: Clutter.ActorAlign.CENTER,
            style_class: 'hoeen-battery-row-name'});
        text.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        item.add_child(text);
        const track = new St.Widget({style_class: 'hoeen-battery-track', y_align: Clutter.ActorAlign.CENTER});
        const fill = new St.Widget({style_class: `hoeen-battery-fill${state}`});
        fill.width = Math.max(4, Math.round(BAR_WIDTH * Math.min(100, level) / 100));
        track.add_child(fill);
        item.add_child(track);
        const levelBox = new St.BoxLayout({style_class: 'hoeen-battery-row-level-box', y_align: Clutter.ActorAlign.CENTER});
        if (charging)
            levelBox.add_child(boltArea(`hoeen-battery-bolt${state}`));
        levelBox.add_child(new St.Label({text: percent(level), x_expand: true, y_align: Clutter.ActorAlign.CENTER,
            style_class: `hoeen-battery-row-level${state}`}));
        item.add_child(levelBox);
        return item;
    }

    _fillMenu() {
        this._menu.removeAll();
        this._menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem(_('Batteries')));
        for (const device of this._model.devices) {
            const name = device.computer ? _('This Computer') : device.name;
            this._menu.addMenuItem(this._row(device.icon, name, device.level, device.charging, device.low, false));
            for (const part of device.parts) {
                this._menu.addMenuItem(this._row(part.key === 'case' ? 'media-removable-symbolic' : device.icon,
                    _(part.name), part.level, part.charging, part.low, true));
            }
        }
    }

    destroy() {
        if (this._placeLater)
            global.compositor.get_laters().remove(this._placeLater);
        this._placeLater = 0;
        Main.panel._leftBox.disconnectObject(this);
        Main.panel.disconnectObject(this);
        Main.layoutManager.disconnectObject(this);
        this._model.disconnectObject(this);
        this._menu.destroy();
        Main.layoutManager.removeChrome(this._bubble);
        this._bubble.destroy();
        this._bubble = null;
    }
}
