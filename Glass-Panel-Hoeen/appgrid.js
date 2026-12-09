// The app grid of the overview (Super) as the collection of every app, like macOS's Launchpad: GNOME leaves the apps
// pinned to the dash out of the grid and its folders, and unpins an app that is dragged from the dash into the grid.
// Here they stay in the grid, the dash only shows them once more; the dash is changed only by its own menu ("Unpin")
// and by dragging within it.
//
// GNOME asks its favorites (this._appFavorites.isFavorite) in exactly these places: which apps the grid and a folder
// load, whether a drag needs a placeholder icon in the grid, and whether a drop into the grid unpins. For those calls
// the views get favorites that call nothing a favorite.

import Clutter from 'gi://Clutter';
import St from 'gi://St';

import * as AppDisplay from 'resource:///org/gnome/shell/ui/appDisplay.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {InjectionManager} from 'resource:///org/gnome/shell/extensions/extension.js';

function withoutFavorites(original) {
    return function (...args) {
        const favorites = this._appFavorites;
        if (!favorites)
            return original.apply(this, args);
        this._appFavorites = Object.create(favorites, {isFavorite: {value: () => false}});
        try {
            return original.apply(this, args);
        } finally {
            this._appFavorites = favorites;
        }
    };
}

// A folder's tile shows its first apps small: GNOME 2 × 2; with more than four apps 3 × 3, like macOS's folders
const SUBICON_FRACTION = 0.27;

function folderIcon(original) {
    return function (size, ...args) {
        const items = this._orderedItems.filter(item => item.app);
        if (items.length <= 4)
            return original.call(this, size, ...args);
        const layout = new Clutter.GridLayout({row_homogeneous: true, column_homogeneous: true});
        const icon = new St.Widget({
            layout_manager: layout,
            x_align: Clutter.ActorAlign.CENTER,
            style: `width: ${size}px; height: ${size}px;`,
        });
        const subSize = Math.floor(SUBICON_FRACTION * size);
        const rtl = icon.get_text_direction() === Clutter.TextDirection.RTL;
        for (let i = 0; i < 9; i++) {
            const bin = new St.Bin({style: `width: ${subSize}px; height: ${subSize}px;`});
            if (i < items.length)
                bin.child = items[i].app.create_icon_texture(subSize);
            layout.attach(bin, rtl ? 2 - i % 3 : i % 3, Math.floor(i / 3), 1, 1);
        }
        return icon;
    };
}

export class AppGridCollection {
    enable() {
        this._injections = new InjectionManager();
        for (const name of ['_loadApps', '_onDragBegin', 'acceptDrop'])
            this._injections.overrideMethod(AppDisplay.AppDisplay.prototype, name, withoutFavorites);
        this._injections.overrideMethod(AppDisplay.FolderView.prototype, '_loadApps', withoutFavorites);
        this._injections.overrideMethod(AppDisplay.FolderView.prototype, 'createFolderIcon', folderIcon);
        this._redisplay();
    }

    disable() {
        this._injections.clear();
        this._injections = null;
        this._redisplay();
    }

    // the grid and its folders load their apps again (they do so by themselves when apps or favorites change)
    _redisplay() {
        const appDisplay = Main.overview._overview?.controls?._appDisplay;
        if (!appDisplay)
            return;
        for (const folder of appDisplay._folderIcons ?? []) {
            folder.view?._redisplay();
            folder.icon?.update?.();
        }
        appDisplay._redisplay();
    }
}
