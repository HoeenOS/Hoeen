// App folders in the overview (the folder tiles in the app grid and the opened folder) and its search (the field and
// the bubbles of results other than apps: Settings' pages, files…) in the dock's glass: its dark tint and corner radius
// (Dash2Dock's own settings, read from the running dock) with the inner glow every glass surface of Glass Panel has.
// The colors are only known at run time, so the rules are written into a stylesheet of their own, made anew when the
// overview opens and the dock's look changed.

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

// Glass Panel's base glass and radius, for when no dock runs
const BASE = [28 / 255, 28 / 255, 30 / 255, 0.72];
const RADIUS = 28;
const GLOW = 'inset 0 0 4px rgba(255, 255, 255, 0.35)';

// a color a little lighter and less see-through, as Glass Panel's hover (+20, +0.06) and pressed (+36, +0.10)
function lighter([r, g, b, a], step, alpha) {
    const channel = c => Math.min(255, Math.round(c * 255 + step));
    return `rgba(${channel(r)}, ${channel(g)}, ${channel(b)}, ${Math.min(1, a + alpha).toFixed(3)})`;
}

function stylesheet(color, radius) {
    const base = lighter(color, 0, 0);
    const hover = lighter(color, 20, 0.06);
    const pressed = lighter(color, 36, 0.10);
    return `/* made by Glass Panel Hoeen (folders.js) from the dock's look */
.app-folder {
  background-color: ${base} !important;
  box-shadow: ${GLOW};
  border-radius: ${radius}px !important;
}
.app-folder:hover, .app-folder:focus { background-color: ${hover} !important; }
.app-folder:active, .app-folder:highlighted, .app-folder:selected, .app-folder:checked {
  background-color: ${pressed} !important;
}
.app-folder-dialog {
  background-color: ${base} !important;
  box-shadow: ${GLOW} !important;
  border-radius: ${radius}px !important;
  color: white;
}
.app-folder-dialog .folder-name-container .folder-name-label { color: white; }
.app-folder-dialog .folder-name-container .edit-folder-button {
  background-color: rgba(255, 255, 255, 0.15);
  box-shadow: ${GLOW};
  color: white;
}
.app-folder-dialog .folder-name-container .edit-folder-button:hover { background-color: rgba(255, 255, 255, 0.2); }
.app-folder-dialog .folder-name-container .edit-folder-button:checked,
.app-folder-dialog .folder-name-container .edit-folder-button:active { background-color: rgba(255, 255, 255, 0.25); }
#overview .search-entry {
  background-color: ${base} !important;
  box-shadow: ${GLOW} !important;
  border: none !important;
  border-radius: ${radius}px !important;
  color: white;
  caret-color: white;
  selection-background-color: rgba(255, 255, 255, 0.3);
  selected-color: white;
}
#overview .search-entry:hover { background-color: ${hover} !important; }
#overview .search-entry:focus { background-color: ${hover} !important; }
#overview .search-entry .search-entry-icon, #overview .search-entry StLabel.hint-text { color: rgba(255, 255, 255, 0.6); }
#overview .search-section-content {
  background-color: ${base} !important;
  box-shadow: ${GLOW} !important;
  border: none !important;
  border-radius: ${radius}px !important;
  color: white;
}
#overview .search-section-content .list-search-result { border-radius: ${Math.max(8, radius - 12)}px; }
#overview .search-section-content .list-search-result:hover { background-color: rgba(255, 255, 255, 0.1) !important; }
#overview .search-section-content .list-search-result:focus,
#overview .search-section-content .list-search-result:selected,
#overview .search-section-content .list-search-result:active { background-color: rgba(255, 255, 255, 0.18) !important; }
#overview .search-section-content .list-search-result-title { color: white; }
#overview .search-section-content .list-search-result-description,
#overview .search-section-content .list-search-provider-details { color: rgba(255, 255, 255, 0.6); }
`;
}

export class FolderGlass {
    // dockExtension: () => the running dock extension (its background_color and computed_border_radius) or null
    constructor(dockExtension) {
        this._dockExtension = dockExtension;
        this._file = Gio.File.new_for_path(GLib.build_filenamev([GLib.get_user_runtime_dir(), 'glass-panel-hoeen',
            'folders.css']));
        this._loaded = null; // the St.Theme our stylesheet is in
        this._css = '';
    }

    enable() {
        this._update();
        // a new shell theme (User Themes) starts without it
        St.ThemeContext.get_for_stage(global.stage).connectObject('changed', () => this._load(), this);
        Main.overview.connectObject('showing', () => this._update(), this);
    }

    disable() {
        Main.overview.disconnectObject(this);
        St.ThemeContext.get_for_stage(global.stage).disconnectObject(this);
        this._unload();
        this._css = '';
    }

    _look() {
        const dock = this._dockExtension();
        const color = dock?.background_color;
        const radius = dock?.computed_border_radius;
        return [
            Array.isArray(color) && color.length >= 4 ? color : BASE,
            Number.isFinite(radius) && radius > 0 ? radius : RADIUS,
        ];
    }

    _update() {
        const css = stylesheet(...this._look());
        if (css === this._css && this._loaded)
            return;
        this._unload();
        this._css = css;
        try {
            this._file.get_parent().make_directory_with_parents(null);
        } catch (error) {
            if (!error.matches(Gio.IOErrorEnum, Gio.IOErrorEnum.EXISTS))
                throw error;
        }
        this._file.replace_contents(new TextEncoder().encode(css), null, false,
            Gio.FileCreateFlags.REPLACE_DESTINATION, null);
        this._load();
    }

    _load() {
        if (!this._css)
            return;
        const theme = St.ThemeContext.get_for_stage(global.stage).get_theme();
        if (this._loaded === theme)
            return;
        // noted BEFORE loading: loading makes the theme context say 'changed' at once, which calls this again; noted
        // after, that went round until "too much recursion" and left the stylesheet in dozens of times and the shell
        // half styled (the quick settings in GNOME's grey until the next login), after every new theme: locking and
        // unlocking, light/dark, high contrast
        this._loaded = theme;
        // a new theme (Main.loadTheme) takes the custom stylesheets of the one before over: ours is in it already
        if (this._isIn(theme))
            return;
        theme.load_stylesheet(this._file);
    }

    _unload() {
        // out of the theme in use too: a new one took it over from the one it was loaded into
        const current = St.ThemeContext.get_for_stage(global.stage).get_theme();
        for (const theme of new Set([current, this._loaded])) {
            for (let i = 0; theme && i < 50 && this._isIn(theme); i++)
                theme.unload_stylesheet(this._file);
        }
        this._loaded = null;
    }

    _isIn(theme) {
        return theme.get_custom_stylesheets().some(file => file?.equal(this._file));
    }
}
