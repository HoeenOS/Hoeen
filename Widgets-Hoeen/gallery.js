// The widget gallery shown while editing, at the bottom of the main monitor like on macOS: a tile per widget
// (a click puts it on the desktop), the settings, and Done.

import Clutter from 'gi://Clutter';
import GObject from 'gi://GObject';
import St from 'gi://St';

import {gettext as _} from 'resource:///org/gnome/shell/extensions/extension.js';

import {WIDGET_INFO} from './layout.js';

export const Gallery = GObject.registerClass({
    GTypeName: 'HoeenWidgetsGallery',
    Signals: {
        'add': {param_types: [GObject.TYPE_STRING]},
        'settings': {},
        'done': {},
    },
}, class Gallery extends St.BoxLayout {
    _init() {
        super._init({style_class: 'hoeen-widgets-gallery', reactive: true});

        const title = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, style_class: 'hoeen-widgets-gallery-title',
            y_align: Clutter.ActorAlign.CENTER});
        title.add_child(new St.Label({text: _('Widgets'), style_class: 'hoeen-widgets-gallery-heading'}));
        const hint = new St.Label({
            text: _('Drag a widget to move it, also to another screen. Drag its corner to make it bigger or smaller.'),
            style_class: 'hoeen-widgets-gallery-hint',
        });
        hint.clutter_text.line_wrap = true;
        title.add_child(hint);
        this.add_child(title);

        this._tiles = new Map();
        const tiles = new St.BoxLayout({style_class: 'hoeen-widgets-gallery-tiles'});
        for (const [id, info] of Object.entries(WIDGET_INFO)) {
            const box = new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, style_class: 'hoeen-widgets-gallery-tile-box'});
            const icon = new St.Bin({
                style_class: `hoeen-widgets-gallery-icon hoeen-widgets-gallery-icon-${id}`,
                child: new St.Icon({icon_name: info.icon}),
                x_align: Clutter.ActorAlign.CENTER,
            });
            // a bin layout only puts a child in a corner when it expands
            const badge = new St.Icon({icon_name: 'object-select-symbolic', style_class: 'hoeen-widgets-gallery-badge',
                x_expand: true, y_expand: true, x_align: Clutter.ActorAlign.END, y_align: Clutter.ActorAlign.END});
            const iconStack = new St.Widget({layout_manager: new Clutter.BinLayout(), x_align: Clutter.ActorAlign.CENTER});
            iconStack.add_child(icon);
            iconStack.add_child(badge);
            box.add_child(iconStack);
            box.add_child(new St.Label({text: _(info.name), style_class: 'hoeen-widgets-gallery-name', x_align: Clutter.ActorAlign.CENTER}));

            const tile = new St.Button({style_class: 'hoeen-widgets-gallery-tile', child: box, can_focus: true, accessible_name: _(info.name)});
            tile.connect('clicked', () => this.emit('add', id));
            tiles.add_child(tile);
            this._tiles.set(id, {tile, badge});
        }
        this.add_child(tiles);

        const settings = new St.Button({
            style_class: 'hoeen-widget-button hoeen-widgets-gallery-settings',
            child: new St.Icon({icon_name: 'emblem-system-symbolic'}),
            accessible_name: _('Widget Settings'),
            y_align: Clutter.ActorAlign.CENTER,
            can_focus: true,
        });
        settings.connect('clicked', () => this.emit('settings'));
        const done = new St.Button({style_class: 'hoeen-widgets-gallery-done', label: _('Done'), y_align: Clutter.ActorAlign.CENTER, can_focus: true});
        done.connect('clicked', () => this.emit('done'));
        this.add_child(settings);
        this.add_child(done);
    }

    // the widgets already on the desktop get a check mark and can't be added again (a Vitals widget can, as often as wanted)
    update(shownTypes) {
        for (const [id, {tile, badge}] of this._tiles) {
            const shown = !WIDGET_INFO[id].multiple && shownTypes.includes(id);
            badge.visible = shown;
            tile.reactive = !shown;
            if (shown)
                tile.add_style_pseudo_class('shown');
            else
                tile.remove_style_pseudo_class('shown');
        }
    }
});
