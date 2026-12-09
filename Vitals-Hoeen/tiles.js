import Clutter from 'gi://Clutter';
import GObject from 'gi://GObject';
import Pango from 'gi://Pango';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {BarLevel} from 'resource:///org/gnome/shell/ui/barLevel.js';
import {QuickSettingsItem} from 'resource:///org/gnome/shell/ui/quickSettings.js';

// room kept free below an opened tile menu (menu header, paddings, margins)
const MENU_RESERVED_HEIGHT = 150;
const MENU_MIN_HEIGHT = 120;
const MENU_MAX_HEIGHT = 480;

// St.BoxLayout swapped `vertical` for `orientation` in GNOME 48
function verticalBox(params) {
    let box = new St.BoxLayout(params);
    if ('orientation' in box)
        box.orientation = Clutter.Orientation.VERTICAL;
    else
        box.vertical = true;
    return box;
}

/*
 * A sensor group rendered like a quick settings menu toggle: round icon,
 * title, live subtitle and an arrow that slides open the sensor list.
 * The widget tree and style classes mirror QuickMenuToggle so the shell
 * theme (MacTahoe) styles it exactly like its own quick settings tiles.
 */
export const SensorTile = GObject.registerClass({
    GTypeName: 'VitalsHoeenSensorTile',
}, class SensorTile extends QuickSettingsItem {
    _init(gicon, title) {
        super._init({
            style_class: 'quick-toggle-has-menu vitals-tile',
            hasMenu: true,
        });

        this._gicon = gicon;
        this._title = title;
        this._status = '';

        let box = new St.BoxLayout({ x_expand: true });
        this.set_child(box);

        this._contents = new St.Button({
            style_class: 'quick-toggle button',
            can_focus: true,
            x_expand: true,
        });
        box.add_child(this._contents);

        let contentBox = new St.BoxLayout({ x_expand: true });
        this._contents.set_child(contentBox);

        this._icon = new St.Icon({
            style_class: 'quick-toggle-icon',
            gicon: gicon,
            x_expand: false,
        });
        contentBox.add_child(this._icon);

        let titleBox = verticalBox({
            y_align: Clutter.ActorAlign.CENTER,
            x_align: Clutter.ActorAlign.START,
            x_expand: true,
        });
        contentBox.add_child(titleBox);

        this._titleLabel = new St.Label({
            style_class: 'quick-toggle-title',
            text: title,
            y_align: Clutter.ActorAlign.CENTER,
            x_align: Clutter.ActorAlign.START,
            x_expand: true,
        });
        this._titleLabel.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        titleBox.add_child(this._titleLabel);
        this._contents.label_actor = this._titleLabel;

        this._subtitleLabel = new St.Label({
            style_class: 'quick-toggle-subtitle vitals-tile-value',
            y_align: Clutter.ActorAlign.CENTER,
            x_align: Clutter.ActorAlign.START,
            x_expand: true,
        });
        this._subtitleLabel.clutter_text.ellipsize = Pango.EllipsizeMode.END;
        titleBox.add_child(this._subtitleLabel);

        box.add_child(new St.Widget({ style_class: 'quick-toggle-separator' }));

        this._menuButton = new St.Button({
            style_class: 'quick-toggle-menu-button icon-button',
            child: new St.Icon({ icon_name: 'go-next-symbolic' }),
            can_focus: true,
            x_expand: false,
            y_expand: true,
        });
        box.add_child(this._menuButton);

        // highlighted icon = this group has sensors pinned to the top bar
        this.bind_property('checked', this._contents, 'checked', GObject.BindingFlags.SYNC_CREATE);
        this.bind_property('checked', this._menuButton, 'checked', GObject.BindingFlags.SYNC_CREATE);

        this._contents.connect('clicked', () => this.menu.open());
        this._menuButton.connect('clicked', () => this.menu.open());

        // sensor rows live in a section wrapped by a scroll view, so long lists stay on screen
        this.section = new PopupMenu.PopupMenuSection();
        this.menu.addMenuItem(this.section);
        this.menu.box.remove_child(this.section.actor);

        this._scrollView = new St.ScrollView({
            style_class: 'vitals-tile-scroll',
            hscrollbar_policy: St.PolicyType.NEVER,
            vscrollbar_policy: St.PolicyType.AUTOMATIC,
            overlay_scrollbars: true,
            child: this.section.actor,
        });
        this.menu.box.add_child(this._scrollView);

        // runs before QuickToggleMenu measures its target height
        this.menu.connect('open-state-changed', (menu, isOpen) => {
            if (isOpen) this._fitScrollView();
        });

        this._syncHeader();

        this.connect('destroy', () => {
            this.section.destroy();
            this.menu.destroy();
        });
    }

    get title() {
        return this._title;
    }

    set title(title) {
        this._title = title;
        this._titleLabel.text = title;
        this._syncHeader();
    }

    setIcon(gicon) {
        this._gicon = gicon;
        this._icon.gicon = gicon;
        this._syncHeader();
    }

    setStatus(text, style) {
        this._subtitleLabel.text = text;
        this._subtitleLabel.style = style || null;

        if (this._status != text) {
            this._status = text;
            this._syncHeader();
        }
    }

    _syncHeader() {
        this.menu.setHeader(this._gicon, this._title, this._status);
    }

    _fitScrollView() {
        let grid = this.get_parent();
        if (!grid) return;

        let monitorIndex = Main.layoutManager.findIndexForActor(this);
        let workArea = Main.layoutManager.getWorkAreaForMonitor(monitorIndex);
        let scaleFactor = St.ThemeContext.get_for_stage(global.stage).scale_factor;

        let [, gridY] = grid.get_transformed_position();
        let free = (workArea.y + workArea.height - gridY - grid.height) / scaleFactor - MENU_RESERVED_HEIGHT;
        let maxHeight = Math.max(MENU_MIN_HEIGHT, Math.min(MENU_MAX_HEIGHT, Math.floor(free)));

        this._scrollView.style = `max-height: ${maxHeight}px;`;
    }
});

/*
 * Read-only level bar styled like the quick settings volume/brightness sliders.
 */
export const SensorMeter = GObject.registerClass({
    GTypeName: 'VitalsHoeenSensorMeter',
}, class SensorMeter extends St.Bin {
    _init(gicon, accessibleName) {
        super._init({
            style_class: 'quick-slider vitals-meter',
            x_expand: true,
        });

        let box = new St.BoxLayout({ x_expand: true });
        this.set_child(box);

        this._icon = new St.Icon({ gicon: gicon });
        box.add_child(new St.Bin({
            style_class: 'icon-button flat vitals-meter-icon',
            child: this._icon,
            y_align: Clutter.ActorAlign.CENTER,
        }));

        this._bar = new BarLevel({
            style_class: 'slider vitals-meter-bar',
            accessible_name: accessibleName,
            value: 0,
            x_expand: true,
        });
        box.add_child(new St.Bin({
            style_class: 'slider-bin',
            child: this._bar,
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
        }));

        this._valueLabel = new St.Label({
            style_class: 'vitals-meter-value',
            text: '…', // ...
            y_align: Clutter.ActorAlign.CENTER,
        });
        box.add_child(this._valueLabel);
    }

    setIcon(gicon) {
        this._icon.gicon = gicon;
    }

    update(fraction, text, style) {
        let value = parseFloat(fraction);
        if (!isNaN(value))
            this._bar.value = Math.max(0, Math.min(1, value));

        this._valueLabel.text = text;
        this._valueLabel.style = style || null;
    }
});

/*
 * Top row of round glass buttons, like the quick settings system row.
 */
export const ActionRow = GObject.registerClass({
    GTypeName: 'VitalsHoeenActionRow',
}, class ActionRow extends St.Bin {
    _init(title) {
        super._init({
            style_class: 'quick-settings-system-item vitals-action-row',
            x_expand: true,
        });

        this._box = new St.BoxLayout({ x_expand: true });
        this.set_child(this._box);

        // the title is a pill of its own, so it stays readable on any background
        this._box.add_child(new St.Label({
            style_class: 'vitals-action-row-title',
            text: title,
            x_expand: true,
            x_align: Clutter.ActorAlign.START,
            y_align: Clutter.ActorAlign.CENTER,
        }));
    }

    addButton(iconName, accessibleName, callback) {
        let button = new St.Button({
            style_class: 'icon-button vitals-button-action',
            child: new St.Icon({ icon_name: iconName }),
            accessible_name: accessibleName,
            can_focus: true,
            y_align: Clutter.ActorAlign.CENTER,
        });
        button.connect('clicked', callback);
        this._box.add_child(button);
        return button;
    }
});
