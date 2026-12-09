// The widgets on the desktop: above the wallpaper and below the windows, on a grid of cells on every monitor
// (layout.js). A widget moves by dragging, also to another monitor, and snaps to the grid. Editing (from the
// desktop's or a widget's menu) brings the desktop in front of the windows with the grid, a handle on each widget
// to make it bigger or smaller, and the widget gallery.

import Cairo from 'cairo';
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GioUnix from 'gi://GioUnix';
import GLib from 'gi://GLib';
import Mtk from 'gi://Mtk';
import Shell from 'gi://Shell';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {gettext as _} from 'resource:///org/gnome/shell/extensions/extension.js';

import {Gallery} from './gallery.js';
import {DesktopIcons, ICON_SIZES} from './icons.js';
import {CELL, GAP, MARGIN, SIZES, SIZE_NAMES, VITALS_STYLES, WIDGET_INFO, entryConfig, newEntry, parseLayout, serializeLayout} from './layout.js';
import {SENSOR_GROUPS, WIDGETS, sensorGroup} from './widgets.js';

const DASH2DOCK = 'dash2dock-lite@icedman.github.com';
// our fork of Dash2Dock (the same inside), taken when it is there
const DOCK_HOEEN = 'dock-hoeen@rettungsreifen';

// the one that runs (one installed but turned off has no docks)
function dockExtension() {
    return [DOCK_HOEEN, DASH2DOCK].map(uuid => Main.extensionManager.lookup(uuid)?.stateObj)
        .find(extension => extension?.docks?.length) ?? null;
}
const DRAG_THRESHOLD = 6;
// how far the remove button and the resize handle reach past a widget's corners
const FRAME = 8;
const MOVE_MSEC = 200;
// where a dragged widget will land glides after it from cell to cell
const DROP_MSEC = 220;
const EDIT_FADE_MSEC = 250;
// macOS tints widgets while an app is in front; clicking the desktop brings the colors back
const FOCUSED_DESATURATION = 0.7;
const FOCUSED_OPACITY = 210;

/* ---------- the grid ---------- */

// the monitors' connector names (DP-1 …), so a widget stays on its monitor when their order changes
function monitorConnectors() {
    const names = [];
    for (const logical of global.backend.get_monitor_manager().get_logical_monitors())
        names[logical.get_number()] = logical.get_monitors().map(monitor => monitor.get_connector()).join('+');
    return names;
}

// how far down the top bar reaches: to the bottom of its islands (with Glass Panel Hoeen only they are glass, the
// bar between them is transparent), which without it fill the bar's height
function barReach() {
    const islands = [Main.panel._leftBox, Main.panel._centerBox, Main.panel._rightBox].filter(box => box?.has_allocation());
    const bottom = Math.max(0, ...islands.map(box => box.allocation.y2));
    return bottom > 0 ? Math.round(Main.panel.y + bottom) : Main.layoutManager.panelBox.height;
}

// Dock Hoeen's (or Dash2Dock's) docks where they rest, also while hidden: monitor index → the edge and how far in from
// it the dock's glass reaches. A dock rests its edge distance from the edge, and its glass reaches 1.5 × its padding past the icons on
// both sides (DockBackground.update() in Dash2Dock's dockItems.js).
function dockReaches() {
    const reaches = new Map();
    for (const dock of dockExtension()?.docks ?? []) {
        const background = dock?._background;
        if (!background || !dock._monitor)
            continue;
        const thickness = dock.isVertical?.() ? background.width : background.height;
        if (!(thickness > 0))
            continue;
        const side = ['top', 'bottom', 'left', 'right'].includes(dock._position) ? dock._position : 'bottom';
        const reach = Math.round((dock._edge_distance ?? 0) + thickness - 1.5 * (background._padding ?? 0));
        reaches.set(dock._monitor.index, {side, reach});
    }
    return reaches;
}

// per monitor: cells about the size of a small widget, the same distance from all four sides: from the top bar and the
// dock where they are, from a panel that keeps its space, or else from the monitor's edge; the cells stretch a little so
// they fill the space exactly
function makeGrids() {
    const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
    const cell = CELL * scale, gap = GAP * scale, margin = MARGIN * scale;
    const connectors = monitorConnectors();
    const layoutManager = Main.layoutManager;
    const docks = dockReaches();
    return layoutManager.monitors.map(monitor => {
        // how far in from each edge something of the shell reaches
        const area = layoutManager.getWorkAreaForMonitor(monitor.index);
        const reach = {
            top: area.y - monitor.y,
            bottom: monitor.y + monitor.height - area.y - area.height,
            left: area.x - monitor.x,
            right: monitor.x + monitor.width - area.x - area.width,
        };
        if (monitor.index === layoutManager.primaryIndex)
            reach.top = Math.max(reach.top, barReach());
        const dock = docks.get(monitor.index);
        if (dock)
            reach[dock.side] = Math.max(reach[dock.side], dock.reach);

        const top = monitor.y + reach.top + margin;
        const left = monitor.x + reach.left + margin;
        const right = monitor.x + monitor.width - reach.right - margin;
        const bottom = monitor.y + monitor.height - reach.bottom - margin;
        const cols = Math.max(1, Math.round((right - left + gap) / (cell + gap)));
        const rows = Math.max(1, Math.round((bottom - top + gap) / (cell + gap)));
        const cellWidth = (right - left - (cols - 1) * gap) / cols;
        const cellHeight = (bottom - top - (rows - 1) * gap) / rows;
        return {
            index: monitor.index,
            connector: connectors[monitor.index] ?? `monitor-${monitor.index}`,
            monitor: {x: monitor.x, y: monitor.y, width: monitor.width, height: monitor.height},
            x: left,
            y: top,
            width: right - left,
            height: bottom - top,
            cols,
            rows,
            gap,
            cellWidth,
            cellHeight,
            pitchX: cellWidth + gap,
            pitchY: cellHeight + gap,
        };
    });
}

// what of the grids the drawn cells and the widgets' places depend on
function gridsKey(grids) {
    return JSON.stringify(grids.map(({connector, x, y, width, height, cols, rows}) => [connector, x, y, width, height, cols, rows]));
}

function spotRect(spot, size) {
    const {grid, col, row} = spot;
    const [w, h] = SIZES[size];
    const x = Math.round(grid.x + col * grid.pitchX), y = Math.round(grid.y + row * grid.pitchY);
    return {
        x,
        y,
        width: Math.round(grid.x + (col + w) * grid.pitchX - grid.gap) - x,
        height: Math.round(grid.y + (row + h) * grid.pitchY - grid.gap) - y,
    };
}

function drawGrid(area, grid) {
    const cr = area.get_context();
    const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
    const width = grid.cellWidth - 1, height = grid.cellHeight - 1, radius = 22 * scale;
    cr.setLineWidth(scale);
    for (let col = 0; col < grid.cols; col++) {
        for (let row = 0; row < grid.rows; row++) {
            const x = Math.round(col * grid.pitchX) + 0.5, y = Math.round(row * grid.pitchY) + 0.5;
            cr.newSubPath();
            cr.arc(x + width - radius, y + radius, radius, -Math.PI / 2, 0);
            cr.arc(x + width - radius, y + height - radius, radius, 0, Math.PI / 2);
            cr.arc(x + radius, y + height - radius, radius, Math.PI / 2, Math.PI);
            cr.arc(x + radius, y + radius, radius, Math.PI, Math.PI * 1.5);
            cr.closePath();
        }
    }
    cr.setSourceRGBA(1, 1, 1, 0.07);
    cr.fillPreserve();
    cr.setSourceRGBA(1, 1, 1, 0.22);
    cr.stroke();
    cr.$dispose();
}

// which cells are taken, by which widget
class Cells {
    constructor(grids) {
        this._cells = grids.map(grid => new Array(grid.cols * grid.rows).fill(null));
    }

    fits(grid, col, row, size) {
        const [w, h] = SIZES[size];
        if (col < 0 || row < 0 || col + w > grid.cols || row + h > grid.rows)
            return false;
        const cells = this._cells[grid.index];
        for (let r = row; r < row + h; r++) {
            for (let c = col; c < col + w; c++) {
                if (cells[r * grid.cols + c])
                    return false;
            }
        }
        return true;
    }

    take({grid, col, row}, size, id) {
        const [w, h] = SIZES[size];
        for (let r = row; r < row + h; r++) {
            for (let c = col; c < col + w; c++)
                this._cells[grid.index][r * grid.cols + c] = id;
        }
    }

    // the free spot nearest to `near`; without it the first one, column by column from the top left
    free(grid, size, near = null) {
        let best = null, bestDistance = Infinity;
        for (let col = 0; col < grid.cols; col++) {
            for (let row = 0; row < grid.rows; row++) {
                if (!this.fits(grid, col, row, size))
                    continue;
                if (!near)
                    return {grid, col, row};
                const distance = Math.hypot(col - near.col, row - near.row);
                if (distance < bestDistance) {
                    best = {grid, col, row};
                    bestDistance = distance;
                }
            }
        }
        return best;
    }
}

// the round handle on the bottom right corner, following the widget's corner
function drawResizeHandle(area, radius, inset) {
    const cr = area.get_context();
    const [width, height] = area.get_surface_size();
    const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
    cr.setLineCap(Cairo.LineCap.ROUND);
    cr.setLineWidth(5 * scale);
    cr.setSourceRGBA(1, 1, 1, 0.9);
    cr.arc(width - inset - radius, height - inset - radius, radius - 3 * scale, Math.PI * 0.08, Math.PI * 0.42);
    cr.stroke();
    cr.$dispose();
}

function isInButton(card, actor) {
    for (; actor && actor !== card; actor = actor.get_parent()) {
        if (actor instanceof St.Button)
            return true;
    }
    return false;
}

// Open in Terminal: Hoeen's terminal (or GNOME's) in the desktop folder, else the home folder
function openTerminal() {
    const desktop = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP);
    const folder = desktop && GLib.file_test(desktop, GLib.FileTest.IS_DIR) ? desktop : GLib.get_home_dir();
    for (const [program, flag] of [['hoeen-terminal', '-w'], ['kgx', '--working-directory'], ['gnome-terminal', '--working-directory']]) {
        if (GLib.find_program_in_path(program)) {
            Gio.Subprocess.new([program, flag, folder], Gio.SubprocessFlags.NONE);
            return;
        }
    }
    Main.notify(_('No terminal is installed'));
}

/* ---------- the desktop ---------- */

export class Desktop {
    constructor(extension, settings, models) {
        this._extension = extension;
        this._settings = settings;
        this._models = models;
        this._layout = [];
        this._cards = new Map();
        this._grids = [];
        this._gridKey = '';
        this._drag = null;
        this._editing = false;
        // while editing, and while editing fades out: {root, gallery, grab}
        this._edit = null;
        this._watchedBackgrounds = new WeakSet();
        this._gridCheckId = 0;
        this._dockWatchId = 0;
        this._dockBackgrounds = [];
        this._dockKey = null;
        this._dropKey = null;

        this._layer = new St.Widget({name: 'hoeenWidgets'});
        this._layer.add_effect_with_name('desaturate', new Clutter.DesaturateEffect({factor: 0}));
        // the grid, shown while editing and moving, and where a moved widget will land
        this._gridLayer = new St.Widget({opacity: 0, visible: false});
        this._drop = new St.Widget({style_class: 'hoeen-widgets-drop', visible: false});
        this._layer.add_child(this._gridLayer);
        this._layer.add_child(this._drop);
        Main.layoutManager._backgroundGroup.add_child(this._layer);
        // the shell destroys its actors when it shuts down, without disabling extensions first
        this._layer.connect('destroy', () => this._detach());

        this._menu = new PopupMenu.PopupMenu(Main.layoutManager.dummyCursor, 0, St.Side.TOP);
        this._menu.actor.add_style_class_name('background-menu');
        this._menuManager = new PopupMenu.PopupMenuManager(this._layer);
        this._menuManager.addMenu(this._menu);
        Main.uiGroup.add_child(this._menu.actor);
        this._menu.actor.hide();

        this._settings.connectObject('changed::layout', () => this._load(), this);
        Main.layoutManager.connectObject('monitors-changed', () => this._monitorsChanged(), this);
        global.display.connectObject(
            'notify::focus-window', () => this._syncFocus(),
            'workareas-changed', () => this._place(), this);
        Main.overview.connectObject(
            'showing', () => {
                this.stopEditing();
                this._syncFocus();
            },
            'hidden', () => this._syncFocus(), this);
        Main.layoutManager.panelBox.connectObject('notify::allocation', () => this._queueGridCheck(), this);
        Main.layoutManager.uiGroup.connectObject('child-added', () => this._queueDockWatch(), this);
        Main.extensionManager.connectObject('extension-state-changed', (_manager, extension) => {
            if (extension.uuid === DASH2DOCK || extension.uuid === DOCK_HOEEN)
                this._queueDockWatch();
        }, this);

        // a click on the empty desktop leaves the windows, like clicking the macOS desktop (the backgrounds take their
        // presses with gestures, so this is one too; a gesture only gets events on a reactive actor)
        const backgroundGroup = Main.layoutManager._backgroundGroup;
        this._backgroundWasReactive = backgroundGroup.reactive;
        backgroundGroup.reactive = true;
        this._desktopClick = new Clutter.ClickGesture({required_button: Clutter.BUTTON_PRIMARY});
        this._desktopClick.connect('recognize', () => {
            this._unfocusWindows();
            // a click beside the app icons leaves them unselected; the desktop's keys (Ctrl+A) work from then on
            const [x, y] = global.get_pointer();
            const target = global.stage.get_actor_at_pos(Clutter.PickMode.REACTIVE, x, y);
            if (!this._icons?.layer?.contains(target)) {
                this._icons?.deselect();
                this._icons?.takeKeys();
            }
        });
        backgroundGroup.add_action(this._desktopClick);

        // the app icons, around the widgets
        this._icons = new DesktopIcons(this, this._settings);

        this._syncBackgroundMenus();
        this._load();
        this._watchDocks();
        this._syncFocus();
    }

    // Hardware Hoeen's GNOME Settings has a page for them; else the extension's own window
    _openPreferences() {
        if (GioUnix.DesktopAppInfo.new('gnome-widgets-panel.desktop'))
            Gio.Subprocess.new(['gnome-control-center', 'widgets'], Gio.SubprocessFlags.NONE);
        else
            this._extension.openPreferences();
    }

    /* ---------- the widgets and their places ---------- */

    _load() {
        this._layout = parseLayout(this._settings.get_string('layout'));
        const entries = new Map(this._layout.map(entry => [entry.id, entry]));

        // gone, or in another size: a new card; other settings (a Vitals widget's) the card takes on itself
        for (const [id, card] of this._cards) {
            const entry = entries.get(id);
            if (entry?.size === card.widgetSize && entry.type === card.widgetType) {
                if (card.config !== entryConfig(entry))
                    card.applyConfig(entry);
                continue;
            }
            if (this._drag?.card === card)
                this._endDrag();
            card.editFrame?.destroy();
            card.destroy();
            this._cards.delete(id);
        }

        for (const entry of this._layout) {
            if (this._cards.has(entry.id))
                continue;
            const card = new WIDGETS[entry.type](this._models, entry.size, () => this._openPreferences(), entry);
            card.opacity = 0;
            card.connect('button-press-event', (actor, event) => this._onPress(actor, event));
            card.connect('motion-event', (actor, event) => this._onMotion(actor, event));
            card.connect('button-release-event', (actor, event) => this._onRelease(actor, event));
            this._layer.add_child(card);
            this._cards.set(entry.id, card);
            if (this._editing)
                this._setCardEditing(card, true);
        }

        this._place();
        this._edit?.gallery.update(this._layout.map(entry => entry.type));
    }

    // each widget on its cells; one whose cells are taken or gone gets the nearest free ones
    _place() {
        this._grids = makeGrids();
        if (!this._grids.length)
            return;
        const cells = new Cells(this._grids);
        const primary = this._grids[Main.layoutManager.primaryIndex] ?? this._grids[0];
        let found = false;

        for (const entry of this._layout) {
            const card = this._cards.get(entry.id);
            if (!card)
                continue;
            const grid = this._grids.find(other => other.connector === entry.monitor) ?? primary;
            const placed = entry.col !== undefined;
            let spot = placed && cells.fits(grid, entry.col, entry.row, entry.size) ? {grid, col: entry.col, row: entry.row} : null;
            spot ??= cells.free(grid, entry.size, placed ? entry : null);
            for (const other of this._grids)
                spot ??= cells.free(other, entry.size);
            if (!spot) {
                // no room on any monitor
                card.hide();
                card.editFrame?.hide();
                card.spot = null;
                continue;
            }

            cells.take(spot, entry.size, entry.id);
            // a new widget keeps the place it got
            if (!placed) {
                Object.assign(entry, {monitor: spot.grid.connector, col: spot.col, row: spot.row});
                found = true;
            }
            this._moveCard(card, spot);
        }

        this._updateGrids();
        if (this._edit)
            this._placeGallery(this._edit.gallery);
        if (found)
            this._save();
        this._icons?.place();
    }

    /* ---------- for the app icons ---------- */

    get grids() {
        return this._grids;
    }

    // where the widgets are (where they rest; one being dragged where it was), which the app icons keep clear of
    widgetRects() {
        const rects = [];
        for (const card of this._cards.values()) {
            if (card.spot && card.visible)
                rects.push(spotRect(card.spot, card.widgetSize));
        }
        return rects;
    }

    unfocusWindows() {
        this._unfocusWindows();
    }

    // The grid keeps its distance from the top bar and the dock, which get their size a moment after the shell starts
    // and Dash2Dock builds its docks (and builds them again when its settings or the monitors change). The widgets
    // move only when the grid really changed.
    _queueGridCheck() {
        if (this._gridCheckId)
            return;
        this._gridCheckId = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this._gridCheckId = 0;
            if (gridsKey(makeGrids()) !== gridsKey(this._grids))
                this._place();
            return GLib.SOURCE_REMOVE;
        });
    }

    // Dash2Dock adds every dock it builds to the shell's ui group; look for new ones once they are in its list
    _queueDockWatch() {
        if (this._dockWatchId)
            return;
        this._dockWatchId = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this._dockWatchId = 0;
            this._watchDocks();
            return GLib.SOURCE_REMOVE;
        });
    }

    _watchDocks() {
        const backgrounds = (dockExtension()?.docks ?? [])
            .map(dock => dock?._background).filter(Boolean);
        for (const background of this._dockBackgrounds) {
            if (!backgrounds.includes(background))
                background.disconnectObject(this);
        }
        for (const background of backgrounds) {
            if (this._dockBackgrounds.includes(background))
                continue;
            background.connectObject(
                'notify::width', () => this._dockResized(),
                'notify::height', () => this._dockResized(),
                'destroy', () => {
                    this._dockBackgrounds = this._dockBackgrounds.filter(other => other !== background);
                    this._dockResized();
                }, this);
        }
        this._dockBackgrounds = backgrounds;
        this._dockResized();
    }

    // a dock's glass changes its length with every frame while the icons grow under the pointer, so only a change in
    // how far it reaches in is worth a look at the grid
    _dockResized() {
        const key = JSON.stringify([...dockReaches()]);
        if (key === this._dockKey)
            return;
        this._dockKey = key;
        this._queueGridCheck();
    }

    _moveCard(card, spot) {
        const {x, y, width, height} = spotRect(spot, card.widgetSize);
        const isNew = !card.spot;
        card.spot = spot;
        card.set_size(width, height);
        card.show();
        card.editFrame?.show();
        if (isNew) {
            card.set_position(x, y);
            card.ease({opacity: 255, duration: MOVE_MSEC, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
        } else if (this._drag?.card !== card && (card.x !== x || card.y !== y)) {
            card.ease({x, y, duration: MOVE_MSEC, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
        }
    }

    _save() {
        this._settings.set_string('layout', serializeLayout(this._layout));
    }

    _entry(id) {
        return this._layout.find(entry => entry.id === id);
    }

    // a widget from the gallery; most once, a Vitals widget as often as wanted
    _add(type) {
        if (!WIDGET_INFO[type].multiple && this._layout.some(entry => entry.type === type))
            return;
        const primary = this._grids[Main.layoutManager.primaryIndex];
        this._layout.push(newEntry(type, primary?.connector, this._layout));
        this._save();
    }

    _configure(id, changes) {
        const entry = this._entry(id);
        if (!entry)
            return;
        Object.assign(entry, changes);
        this._save();
    }

    _toggleSensor(id, key, shown) {
        const entry = this._entry(id);
        if (!entry)
            return;
        const others = entry.sensors.filter(other => other !== key);
        this._configure(id, {sensors: shown ? [...others, key] : others});
    }

    _remove(id) {
        this._layout = this._layout.filter(entry => entry.id !== id);
        this._save();
    }

    _resize(id, size) {
        const entry = this._entry(id);
        if (!entry || entry.size === size)
            return;
        entry.size = size;
        this._save();
    }

    _monitorsChanged() {
        this.stopEditing();
        this._syncBackgroundMenus();
        this._place();
    }

    /* ---------- the grid ---------- */

    _updateGrids() {
        const key = gridsKey(this._grids);
        if (key === this._gridKey)
            return;
        this._gridKey = key;
        this._gridLayer.destroy_all_children();
        for (const grid of this._grids) {
            const area = new St.DrawingArea({x: grid.x, y: grid.y, width: grid.width, height: grid.height});
            area.connect('repaint', () => drawGrid(area, grid));
            this._gridLayer.add_child(area);
        }
    }

    _showGrid(shown) {
        this._gridLayer.remove_all_transitions();
        if (shown)
            this._gridLayer.show();
        this._gridLayer.ease({
            opacity: shown ? 255 : 0,
            duration: MOVE_MSEC,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onComplete: () => {
                if (!shown)
                    this._gridLayer.hide();
            },
        });
    }

    // Where the dragged widget will land: it grows out of the widget when the drag starts, glides after it from cell to
    // cell and fades away where nothing fits or when the widget is let go. It only sets off again when the cells it
    // shows change, not with every motion, so each glide runs to its end.
    _startDrop(card) {
        this._dropKey = null;
        this._drop.remove_all_transitions();
        this._drop.set_position(card.x, card.y);
        this._drop.set_size(card.width, card.height);
        this._drop.opacity = 0;
        this._drop.show();
    }

    _showDrop(spot, size, card) {
        if (!spot) {
            this._hideDrop();
            return;
        }
        const rect = spotRect(spot, size);
        const key = [rect.x, rect.y, rect.width, rect.height].join();
        if (key === this._dropKey)
            return;
        this._dropKey = key;
        if (!this._drop.visible)
            this._startDrop(card);
        this._drop.ease({...rect, opacity: 255, duration: DROP_MSEC, mode: Clutter.AnimationMode.EASE_OUT_CUBIC});
    }

    _hideDrop() {
        if (!this._drop.visible || this._dropKey === 'hiding')
            return;
        this._dropKey = 'hiding';
        this._drop.ease({
            opacity: 0,
            duration: MOVE_MSEC,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onComplete: () => this._drop.hide(),
        });
    }

    _gridAt(x, y) {
        return this._grids.find(({monitor}) => x >= monitor.x && x < monitor.x + monitor.width && y >= monitor.y && y < monitor.y + monitor.height);
    }

    // the cells taken by all widgets but one
    _cellsWithout(card) {
        const cells = new Cells(this._grids);
        for (const other of this._cards.values()) {
            if (other !== card && other.spot)
                cells.take(other.spot, other.widgetSize, other.widgetId);
        }
        return cells;
    }

    /* ---------- moving and resizing ---------- */

    _onPress(card, event, target = global.stage.get_event_actor(event)) {
        const button = event.get_button();
        const [x, y] = event.get_coords();

        if (button === Clutter.BUTTON_SECONDARY) {
            this._openMenu(card, x, y);
            return Clutter.EVENT_STOP;
        }
        if (button !== Clutter.BUTTON_PRIMARY || this._drag || !card.spot)
            return Clutter.EVENT_PROPAGATE;

        // a widget's buttons keep their clicks (while editing, only the remove button can be reached)
        if (isInButton(card, target))
            return Clutter.EVENT_PROPAGATE;

        if (!this._editing)
            this._unfocusWindows();
        this._drag = {
            card, x, y,
            startX: card.x,
            startY: card.y,
            moved: false,
            spot: null,
            resizing: !!card.resizeHandle?.contains(target),
            // while editing, the editing layer's own grab brings the motions (a grab inside it leaves the pointer
            // stuck on the editing layer once it ends)
            grab: this._editing ? null : global.stage.grab(card),
        };
        return Clutter.EVENT_STOP;
    }

    _onMotion(card, event) {
        const drag = this._drag;
        if (drag?.card !== card)
            return Clutter.EVENT_PROPAGATE;

        const [x, y] = event.get_coords();
        const dx = x - drag.x, dy = y - drag.y;
        if (!drag.moved) {
            if (Math.hypot(dx, dy) < DRAG_THRESHOLD)
                return Clutter.EVENT_STOP;
            drag.moved = true;
            card.remove_all_transitions();
            card.opacity = 255;
            this._layer.set_child_above_sibling(card, null);
            if (card.editFrame)
                this._layer.set_child_above_sibling(card.editFrame, card);
            if (!drag.resizing)
                card.add_style_pseudo_class('dragged');
            this._startDrop(card);
            this._showGrid(true);
            // the gallery makes way for the cells below it
            this._edit?.gallery.ease({opacity: 0, duration: MOVE_MSEC, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
        }

        if (drag.resizing) {
            drag.spot = this._resizeSpot(card, x, y);
        } else {
            card.set_position(drag.startX + dx, drag.startY + dy);
            drag.spot = this._moveSpot(card, x, y);
        }
        this._showDrop(drag.spot, drag.spot?.size, card);
        return Clutter.EVENT_STOP;
    }

    // the cells under the widget, on the monitor under the pointer; when taken, the nearest free ones
    _moveSpot(card, x, y) {
        const size = card.widgetSize;
        const [w, h] = SIZES[size];
        const grid = this._gridAt(x, y) ?? card.spot.grid;
        if (w > grid.cols || h > grid.rows)
            return null;
        const col = Math.min(Math.max(Math.round((card.x - grid.x) / grid.pitchX), 0), grid.cols - w);
        const row = Math.min(Math.max(Math.round((card.y - grid.y) / grid.pitchY), 0), grid.rows - h);
        const cells = this._cellsWithout(card);
        const spot = cells.fits(grid, col, row, size) ? {grid, col, row} : cells.free(grid, size, {col, row});
        return spot ? {...spot, size} : null;
    }

    // the widget's size nearest to where the corner is dragged, from the same top left cell where it fits
    _resizeSpot(card, x, y) {
        const {grid} = card.spot;
        const wantW = (x - card.x + grid.gap) / grid.pitchX;
        const wantH = (y - card.y + grid.gap) / grid.pitchY;
        let size = card.widgetSize, best = Infinity;
        for (const candidate of WIDGET_INFO[card.widgetType].sizes) {
            const [w, h] = SIZES[candidate];
            const distance = (w - wantW) ** 2 + (h - wantH) ** 2;
            if (w <= grid.cols && h <= grid.rows && distance < best) {
                best = distance;
                size = candidate;
            }
        }
        const [w, h] = SIZES[size];
        const col = Math.min(card.spot.col, grid.cols - w);
        const row = Math.min(card.spot.row, grid.rows - h);
        const cells = this._cellsWithout(card);
        const spot = cells.fits(grid, col, row, size) ? {grid, col, row} : cells.free(grid, size, {col, row});
        return spot ? {...spot, size} : null;
    }

    _onRelease(card) {
        const drag = this._drag;
        if (drag?.card !== card)
            return Clutter.EVENT_PROPAGATE;

        this._endDrag();
        // a click: the app the widget belongs to (Clock, Calendar …)
        if (!drag.moved) {
            if (!this._editing)
                card.activate(drag.x, drag.y);
            return Clutter.EVENT_STOP;
        }

        const entry = this._entry(card.widgetId);
        if (drag.spot && entry) {
            Object.assign(entry, {monitor: drag.spot.grid.connector, col: drag.spot.col, row: drag.spot.row, size: drag.spot.size});
            this._save();
        }
        // also when nothing changed: back onto the grid
        this._place();
        return Clutter.EVENT_STOP;
    }

    _endDrag() {
        const drag = this._drag;
        if (!drag)
            return;
        this._drag = null;
        drag.grab?.dismiss();
        drag.card.remove_style_pseudo_class('dragged');
        this._hideDrop();
        if (drag.moved && !this._editing)
            this._showGrid(false);
        this._edit?.gallery.ease({opacity: 255, duration: MOVE_MSEC, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
    }

    /* ---------- menus ---------- */

    _openMenu(card, x, y) {
        this._menu.removeAll();
        if (!this._editing) {
            this._menu.addAction(_('Edit Widgets…'), () => this.edit());
            this._menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        }
        if (card.widgetType === 'vitals')
            this._addVitalsItems(card);
        if (card.widgetType === 'reminders')
            this._addRemindersItems(card);
        const {sizes} = WIDGET_INFO[card.widgetType];
        if (sizes.length > 1) {
            for (const size of sizes) {
                const item = this._menu.addAction(_(SIZE_NAMES[size]), () => this._resize(card.widgetId, size));
                item.setOrnament(size === card.widgetSize ? PopupMenu.Ornament.CHECK : PopupMenu.Ornament.NONE);
            }
            this._menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        }
        this._menu.addAction(_('Remove Widget'), () => this._remove(card.widgetId));

        // long sensor lists scroll within the screen
        const monitor = Main.layoutManager.monitors[global.display.get_monitor_index_for_rect(new Mtk.Rectangle({x, y, width: 1, height: 1}))];
        const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        this._menu.actor.style = monitor ? `max-height: ${Math.round(monitor.height * 0.85 / scale)}px;` : null;
        Main.layoutManager.setDummyCursorGeometry(x, y, 0, 0);
        this._menu.open(true);
    }

    // a Vitals widget's style, and its sensors by group; switching sensors keeps the menu open, for picking several
    // which of Reminders Hoeen's lists the widget shows
    _addRemindersItems(card) {
        const entry = this._entry(card.widgetId);
        if (!entry)
            return;
        const lists = this._models.reminders.lists;
        const current = lists.find(list => list.id === entry.list);
        const submenu = new PopupMenu.PopupSubMenuMenuItem(_('List: %s').format(current ? _(current.name) : _('Today')));
        if (!lists.length) {
            const item = submenu.menu.addAction(_('Install Reminders Hoeen to choose a list'), () => {});
            item.sensitive = false;
        }
        lists.forEach((list, i) => {
            if (i > 0 && list.smart !== lists[i - 1].smart)
                submenu.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
            const item = submenu.menu.addAction(list.smart ? _(list.name) : list.name,
                () => this._configure(card.widgetId, {list: list.id}));
            item.setOrnament(list.id === entry.list ? PopupMenu.Ornament.CHECK : PopupMenu.Ornament.NONE);
        });
        this._menu.addMenuItem(submenu);
        this._menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
    }

    _addVitalsItems(card) {
        const entry = this._entry(card.widgetId);
        if (!entry)
            return;
        const vitals = this._models.vitals;

        const styles = new PopupMenu.PopupSubMenuMenuItem(_('Style: %s').format(_(VITALS_STYLES[entry.style])));
        for (const [style, name] of Object.entries(VITALS_STYLES)) {
            const item = styles.menu.addAction(_(name), () => this._configure(card.widgetId, {style}));
            item.setOrnament(style === entry.style ? PopupMenu.Ornament.CHECK : PopupMenu.Ornament.NONE);
        }
        this._menu.addMenuItem(styles);

        const catalog = vitals.catalog();
        if (!catalog.length) {
            const item = this._menu.addAction(_('Turn on Vitals Hoeen to choose sensors'), () => {});
            item.sensitive = false;
        }
        const selected = new Set(entry.sensors);
        for (const [group, name] of SENSOR_GROUPS) {
            // a group's average, minimum and maximum first, then the sensors in natural order (Core 2 before Core 10); fans
            // that are not connected (Vitals says which) at the end, under a heading
            const extremes = ['Average', 'Minimum', 'Maximum'];
            const rank = sensor => extremes.includes(sensor.key.startsWith('__') ? sensor.label : '') ? extremes.indexOf(sensor.label) : 3;
            const idle = sensor => sensor.connected === false;
            const sensors = catalog.filter(sensor => sensorGroup(sensor.type) === group)
                .sort((a, b) => idle(a) - idle(b) || rank(a) - rank(b) || a.label.localeCompare(b.label, undefined, {numeric: true}));
            if (!sensors.length)
                continue;
            const count = sensors.filter(sensor => selected.has(sensor.key)).length;
            const submenu = new PopupMenu.PopupSubMenuMenuItem(count ? `${_(name)} · ${count}` : _(name), true);
            submenu.icon.gicon = vitals.icon(sensors[0].type);
            for (const sensor of sensors) {
                if (idle(sensor) && sensor === sensors.find(idle) && sensor !== sensors[0])
                    submenu.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem(_('Not Connected')));
                // a second graphics card's sensors say which card they are on
                const number = /#(\d+)/.exec(sensor.type)?.[1];
                const label = number && number !== '1' ? `${sensor.label} (${number})` : sensor.label;
                const item = new PopupMenu.PopupSwitchMenuItem(label, selected.has(sensor.key));
                item.activate = () => item.toggle();
                item.connect('toggled', (_item, shown) => this._toggleSensor(card.widgetId, sensor.key, shown));
                submenu.menu.addMenuItem(item);
            }
            this._menu.addMenuItem(submenu);
        }
        this._menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
    }

    // The desktop's own menu (GNOME's: Change Background, Display Settings, Settings) like Windows': View (icon
    // sizes, show icons), Sort By, Refresh, Add App Icon, Edit Widgets, Display Settings, Personalize, Open in
    // Terminal; GNOME's items are only hidden. On every monitor: the shell makes a new menu with every new background
    // (another wallpaper, other monitors), so the items go in again then.
    _syncBackgroundMenus() {
        for (const bgManager of Main.layoutManager._bgManagers) {
            this._addToBackgroundMenu(bgManager.backgroundActor);
            if (this._watchedBackgrounds.has(bgManager))
                continue;
            this._watchedBackgrounds.add(bgManager);
            bgManager.connectObject('changed', () => this._addToBackgroundMenu(bgManager.backgroundActor), this);
        }
    }

    _addToBackgroundMenu(actor) {
        const menu = actor?._backgroundMenu;
        if (!menu || menu._hoeenItems)
            return;
        const gnomeItems = menu._getMenuItems();
        gnomeItems.forEach(item => item.hide());
        const items = [];
        const add = item => {
            menu.addMenuItem(item);
            items.push(item);
            return item;
        };
        const action = (target, label, callback) => {
            const item = new PopupMenu.PopupMenuItem(label);
            item.connect('activate', callback);
            target.addMenuItem(item);
            return item;
        };
        // where the menu was opened: an app icon added from it goes there
        let point = null;

        const view = add(new PopupMenu.PopupSubMenuMenuItem(_('View')));
        const sizes = Object.entries(ICON_SIZES).map(([name, size]) =>
            [name, action(view.menu, _(size.name), () => {
                this._icons.size = name;
                this._icons.shown = true;
            })]);
        view.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        const shown = action(view.menu, _('Show Desktop Icons'), () => {
            this._icons.shown = !this._icons.shown;
        });
        const sort = add(new PopupMenu.PopupSubMenuMenuItem(_('Sort By')));
        action(sort.menu, _('Name'), () => this._icons.sortBy('name'));
        action(sort.menu, _('Size'), () => this._icons.sortBy('size'));
        action(sort.menu, _('Item Type'), () => this._icons.sortBy('type'));
        action(sort.menu, _('Date Modified'), () => this._icons.sortBy('modified'));
        items.push(action(menu, _('Refresh'), () => {
            this._place();
            this._icons.refresh();
        }));
        add(new PopupMenu.PopupSeparatorMenuItem());
        // into the desktop folder, where the menu was opened
        const at = () => point ?? global.get_pointer();
        const create = add(new PopupMenu.PopupSubMenuMenuItem(_('New')));
        action(create.menu, _('Folder'), () => this._icons.newFolder(...at()));
        action(create.menu, _('Text Document'), () => this._icons.newDocument(...at()));
        items.push(action(menu, _('Add App Icon…'), () => this._icons.pickApp(...at())));
        items.push(action(menu, _('Edit Widgets…'), () => this.edit()));
        add(new PopupMenu.PopupSeparatorMenuItem());
        items.push(menu.addSettingsAction(_('Display Settings'), 'gnome-display-panel.desktop'));
        items.push(menu.addSettingsAction(_('Personalize'), 'gnome-background-panel.desktop'));
        add(new PopupMenu.PopupSeparatorMenuItem());
        items.push(action(menu, _('Open in Files'), () => this._icons.openFolder()));
        items.push(action(menu, _('Open in Terminal'), () => openTerminal()));

        // the checks for the size and whether the icons show, as they are when the menu opens
        menu.connectObject('open-state-changed', (_menu, open) => {
            if (!open)
                return;
            point = global.get_pointer().slice(0, 2);
            for (const [name, item] of sizes)
                item.setOrnament(this._icons.shown && name === this._icons.size ? PopupMenu.Ornament.DOT : PopupMenu.Ornament.NONE);
            shown.setOrnament(this._icons.shown ? PopupMenu.Ornament.CHECK : PopupMenu.Ornament.NONE);
            view.menu.close(false);
            sort.menu.close(false);
            create.menu.close(false);
        }, this);
        menu._hoeenItems = items;
        menu._hoeenGnomeItems = gnomeItems;
    }

    _removeFromBackgroundMenus() {
        for (const bgManager of Main.layoutManager._bgManagers) {
            bgManager.disconnectObject(this);
            const menu = bgManager.backgroundActor?._backgroundMenu;
            if (!menu?._hoeenItems)
                continue;
            menu.disconnectObject(this);
            menu._hoeenItems.forEach(item => item.destroy());
            menu._hoeenGnomeItems.forEach(item => item.show());
            delete menu._hoeenItems;
            delete menu._hoeenGnomeItems;
        }
        this._watchedBackgrounds = new WeakSet();
    }

    /* ---------- editing ---------- */

    // like macOS: the desktop comes in front of the windows, with the grid, the widgets' handles and the gallery
    edit() {
        if (this._editing)
            return;
        if (this._edit) {
            // still fading out
            this._edit.root.remove_all_transitions();
            this._closeEditing();
        }
        if (Main.overview.visible)
            Main.overview.hide();
        this._endDrag();
        this._menu.close();

        const root = new St.Widget({name: 'hoeenWidgetsEditing', reactive: true, opacity: 0});
        root.add_constraint(new Clutter.BindConstraint({source: global.stage, coordinate: Clutter.BindCoordinate.SIZE}));
        // the wallpapers and the top bar, in front of the windows
        for (const bgManager of Main.layoutManager._bgManagers) {
            const background = bgManager.backgroundActor;
            root.add_child(new Clutter.Clone({source: background, x: background.x, y: background.y}));
        }
        // the app icons, which stay behind (the widgets make way for nothing, so they need not move)
        root.add_child(new Clutter.Clone({source: this._icons.layer}));
        const panelBox = Main.layoutManager.panelBox;
        root.add_child(new Clutter.Clone({source: panelBox, x: panelBox.x, y: panelBox.y}));
        Main.layoutManager.uiGroup.insert_child_below(root, global.top_window_group);

        const grab = Main.pushModal(root, {actionMode: Shell.ActionMode.POPUP});
        this._layer.get_parent().remove_child(this._layer);
        root.add_child(this._layer);

        const gallery = new Gallery();
        gallery.connect('add', (_gallery, id) => this._add(id));
        gallery.connect('settings', () => {
            this.stopEditing();
            this._openPreferences();
        });
        gallery.connect('done', () => this.stopEditing());
        root.add_child(gallery);
        gallery.update(this._layout.map(entry => entry.type));
        this._placeGallery(gallery);

        // a widget being moved or resized follows the pointer anywhere
        root.connect('captured-event', (_actor, event) => {
            const card = this._drag?.card;
            if (!card)
                return Clutter.EVENT_PROPAGATE;
            switch (event.type()) {
            case Clutter.EventType.MOTION:
                return this._onMotion(card, event);
            case Clutter.EventType.BUTTON_RELEASE:
                return this._onRelease(card);
            default:
                return Clutter.EVENT_PROPAGATE;
            }
        });

        // Escape or a click on the empty desktop ends editing
        root.connect('key-press-event', (_actor, event) => {
            if (event.get_key_symbol() !== Clutter.KEY_Escape)
                return Clutter.EVENT_PROPAGATE;
            this.stopEditing();
            return Clutter.EVENT_STOP;
        });
        root.connect('button-release-event', (_actor, event) => {
            if (global.stage.get_event_actor(event) !== root || this._pick(event) !== root)
                return Clutter.EVENT_PROPAGATE;
            this.stopEditing();
            return Clutter.EVENT_STOP;
        });
        // Clutter's idea of what is under the pointer can lag behind a moment after the layout changed (seen with
        // several monitors): a press it gives the editing layer, with a widget right there, goes to the widget
        root.connect('button-press-event', (_actor, event) => {
            if (global.stage.get_event_actor(event) !== root)
                return Clutter.EVENT_PROPAGATE;
            const target = this._pick(event);
            const card = [...this._cards.values()].find(other => other.contains(target) || other.editFrame?.contains(target));
            return card ? this._onPress(card, event, target) : Clutter.EVENT_PROPAGATE;
        });

        this._editing = true;
        this._edit = {root, gallery, grab};
        for (const card of this._cards.values())
            this._setCardEditing(card, true);
        this._showGrid(true);
        this._syncFocus();
        root.ease({opacity: 255, duration: EDIT_FADE_MSEC, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
    }

    _pick(event) {
        const [x, y] = event.get_coords();
        return global.stage.get_actor_at_pos(Clutter.PickMode.REACTIVE, x, y);
    }

    stopEditing() {
        if (!this._editing)
            return;
        this._editing = false;
        this._endDrag();
        this._menu.close();
        Main.popModal(this._edit.grab);
        this._edit.grab = null;
        for (const card of this._cards.values())
            this._setCardEditing(card, false);
        this._showGrid(false);

        const {root} = this._edit;
        root.reactive = false;
        root.ease({
            opacity: 0,
            duration: EDIT_FADE_MSEC,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onComplete: () => this._closeEditing(),
        });
    }

    // the widgets go back behind the windows
    _closeEditing() {
        if (!this._edit)
            return;
        const {root} = this._edit;
        this._edit = null;
        root.remove_child(this._layer);
        Main.layoutManager._backgroundGroup.add_child(this._layer);
        root.destroy();
        this._syncFocus();
    }

    // at the bottom of the main monitor's grid, so as far from the dock as the widgets
    _placeGallery(gallery) {
        const monitor = Main.layoutManager.primaryMonitor;
        const grid = this._grids[Main.layoutManager.primaryIndex];
        const margin = MARGIN * St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const [, naturalWidth] = gallery.get_preferred_width(-1);
        const width = Math.min(naturalWidth, monitor.width - 2 * margin);
        const [, height] = gallery.get_preferred_height(width);
        const bottom = grid ? grid.y + grid.height : monitor.y + monitor.height - margin;
        gallery.set_size(width, height);
        gallery.set_position(monitor.x + Math.round((monitor.width - width) / 2), Math.round(bottom - height));
    }

    // the remove button and the resize handle sit in a frame a little bigger than the widget, which follows it: Clutter
    // only delivers events to a child inside its parent's box
    _setCardEditing(card, editing) {
        card.setEditing(editing);
        card.editFrame?.destroy();
        card.editFrame = null;
        card.resizeHandle = null;
        if (!editing)
            return;

        const inset = FRAME * St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const frame = new St.Widget({layout_manager: new Clutter.BinLayout(), visible: card.visible});
        frame.add_constraint(new Clutter.BindConstraint({source: card, coordinate: Clutter.BindCoordinate.POSITION, offset: -inset}));
        frame.add_constraint(new Clutter.BindConstraint({source: card, coordinate: Clutter.BindCoordinate.SIZE, offset: 2 * inset}));

        // a bin layout only puts a child in a corner when it expands
        const remove = new St.Button({
            style_class: 'hoeen-widget-remove',
            child: new St.Icon({icon_name: 'list-remove-symbolic'}),
            accessible_name: _('Remove Widget'),
            x_expand: true,
            y_expand: true,
            x_align: Clutter.ActorAlign.START,
            y_align: Clutter.ActorAlign.START,
        });
        remove.connect('clicked', () => this._remove(card.widgetId));
        frame.add_child(remove);

        if (WIDGET_INFO[card.widgetType].sizes.length > 1) {
            const radius = card.get_theme_node().get_border_radius(St.Corner.BOTTOMRIGHT);
            const handle = new St.DrawingArea({
                style_class: 'hoeen-widget-resize',
                reactive: true,
                x_expand: true,
                y_expand: true,
                x_align: Clutter.ActorAlign.END,
                y_align: Clutter.ActorAlign.END,
            });
            handle.connect('repaint', () => drawResizeHandle(handle, radius, inset));
            handle.connect('button-press-event', (_actor, event) => this._onPress(card, event));
            frame.add_child(handle);
            card.resizeHandle = handle;
        }

        this._layer.add_child(frame);
        card.editFrame = frame;
    }

    /* ---------- colors ---------- */

    _unfocusWindows() {
        if (global.display.focus_window)
            global.display.unset_input_focus(global.get_current_time());
    }

    _syncFocus() {
        const focused = !this._edit && !!global.display.focus_window && !Main.overview.visible;
        this._layer.ease_property('@effects.desaturate.factor', focused ? FOCUSED_DESATURATION : 0,
            {duration: 300, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
        this._layer.ease({opacity: focused ? FOCUSED_OPACITY : 255, duration: 300, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
    }

    _detach() {
        this._settings?.disconnectObject(this);
        Main.layoutManager.disconnectObject(this);
        Main.layoutManager.panelBox.disconnectObject(this);
        Main.layoutManager.uiGroup.disconnectObject(this);
        Main.extensionManager.disconnectObject(this);
        global.display.disconnectObject(this);
        Main.overview.disconnectObject(this);
        this._dockBackgrounds.forEach(background => background.disconnectObject(this));
        this._dockBackgrounds = [];
        if (this._gridCheckId) {
            GLib.Source.remove(this._gridCheckId);
            this._gridCheckId = 0;
        }
        if (this._dockWatchId) {
            GLib.Source.remove(this._dockWatchId);
            this._dockWatchId = 0;
        }
    }

    destroy() {
        this._endDrag();
        if (this._edit) {
            if (this._edit.grab)
                Main.popModal(this._edit.grab);
            this._editing = false;
            this._edit.root.remove_all_transitions();
            this._closeEditing();
        }
        this._detach();
        this._removeFromBackgroundMenus();
        const backgroundGroup = Main.layoutManager._backgroundGroup;
        backgroundGroup.remove_action(this._desktopClick);
        backgroundGroup.reactive = this._backgroundWasReactive;
        this._desktopClick = null;
        this._icons.destroy();
        this._icons = null;
        this._menu.destroy();
        this._menu = null;
        this._menuManager = null;
        this._cards.clear();
        this._layer.destroy();
        this._layer = null;
        this._settings = null;
        this._models = null;
    }
}
