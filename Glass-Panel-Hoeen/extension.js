import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import St from 'gi://St';

import * as Layout from 'resource:///org/gnome/shell/ui/layout.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension, InjectionManager} from 'resource:///org/gnome/shell/extensions/extension.js';

import {AppGridCollection} from './appgrid.js';
import {FolderGlass} from './folders.js';
import {ScreenshotMarkUp} from './screenshots.js';

// how the shell tracks the top bar by default (layout.js)
const DEFAULT_PANEL_CHROME = {affectsStruts: true, trackFullscreen: true};
// like a dock: windows may go underneath the bar and we hide/reveal it ourselves
const FLOATING_PANEL_CHROME = {affectsStruts: false, trackFullscreen: false};

// windows that push the bar away when they reach into it (not the desktop, docks, menus...)
const COVERING_TYPES = [
    Meta.WindowType.NORMAL,
    Meta.WindowType.DIALOG,
    Meta.WindowType.MODAL_DIALOG,
    Meta.WindowType.UTILITY,
];

// The bar slides like Dash2Dock: every frame the dock covers a fixed share of the remaining way, an
// exponential ease-out that EASE_OUT_EXPO reproduces exactly. Speed and frame rate are read from Dash2Dock.
const DASH2DOCK = 'dash2dock-lite@icedman.github.com';
// our fork of it (the same inside), taken when it is there
const DOCK_HOEEN = 'dock-hoeen@rettungsreifen';

// the one that runs (one installed but turned off has no docks)
function dockExtension() {
    return [DOCK_HOEEN, DASH2DOCK].map(uuid => Main.extensionManager.lookup(uuid)?.stateObj)
        .find(extension => extension?.docks?.length) ?? null;
}
const DOCK_DEFAULT_SPEED = 0.5; // Dash2Dock's default autohide-speed
const DOCK_FRAME = 15; // ms, Dash2Dock's ANIM_INTERVAL (+ ANIM_INTERVAL_PAD per animation-fps step)
const HIDE_DELAY = 0; // ms, Dash2Dock starts sliding away as soon as the pointer leaves it
// When a window closes its app may quit; Dash2Dock then rebuilds its icons and fast-forwards its animation
// in that frame, which would make a dock that is just sliding in jump. Bar and dock wait this long together.
const APP_SETTLE_DELAY = 100; // ms
const POINTER_POLL = 30; // ms
// pushing the pointer this far against the top edge within the timeout brings the bar back (a bit lighter than the
// hot corner's 100 px), so simply moving to a window's title bar or close button does not
const PRESSURE_THRESHOLD = 70; // px
const PRESSURE_TIMEOUT = 1000; // ms

export default class GlassPanelExtension extends Extension {
    enable() {
        Main.panel.add_style_class_name('glass-panel');
        this._folders = new FolderGlass(dockExtension);
        this._folders.enable();
        this._appGrid = new AppGridCollection();
        this._appGrid.enable();
        this._screenshots = new ScreenshotMarkUp();
        this._screenshots.enable();

        this._covered = null;
        this._fullscreen = false;
        this._revealed = false;
        this._clickThrough = false;
        this._unredirectDisabled = false;
        this._pointerWatchId = 0;
        this._pointerAwaySince = 0;
        this._syncLater = 0;
        this._settleDelayId = 0;
        this._lastWindowClosed = 0;
        this._windows = new Set();
        this._barrier = null;
        this._barrierGeometry = null;

        this._retrackPanel(FLOATING_PANEL_CHROME);

        this._pressureBarrier = new Layout.PressureBarrier(PRESSURE_THRESHOLD, PRESSURE_TIMEOUT, Shell.ActionMode.NORMAL);
        this._pressureBarrier.connect('trigger', () => this._reveal());

        this._keepOverviewBelowBar();

        global.display.connectObject(
            'window-created', (display, window) => this._trackWindow(window),
            'in-fullscreen-changed', () => this._queueSync(),
            'restacked', () => this._queueSync(),
            this);
        global.workspace_manager.connectObject('active-workspace-changed', () => this._queueSync(), this);
        Main.overview.connectObject('showing', () => this._queueSync(), 'hidden', () => this._queueSync(), this);
        Main.layoutManager.connectObject('monitors-changed', () => this._queueSync(), this);

        global.get_window_actors().forEach(actor => this._trackWindow(actor.meta_window));
        this._sync();
    }

    disable() {
        this._stopPointerWatch();
        this._stopSettleDelay();
        if (this._syncLater) {
            global.compositor.get_laters().remove(this._syncLater);
            this._syncLater = 0;
        }

        this._windows.forEach(window => window.disconnectObject(this));
        this._windows.clear();
        this._injections.clear();
        this._injections = null;
        this._relayoutOverview();
        this._overviewLayout = null;
        Main.layoutManager.panelBox.disconnectObject(this);

        global.display.disconnectObject(this);
        global.workspace_manager.disconnectObject(this);
        Main.overview.disconnectObject(this);
        Main.layoutManager.disconnectObject(this);

        this._removeBarrier();
        this._pressureBarrier.destroy();
        this._pressureBarrier = null;

        Main.panel.remove_all_transitions();
        Main.panel.translation_y = 0;
        this._setClickThrough(false);
        this._setUnredirect(true);

        // gives windows their space below the bar back and the shell control over fullscreen hiding
        this._retrackPanel(DEFAULT_PANEL_CHROME);

        Main.panel.remove_style_class_name('glass-panel');
        this._folders.disable();
        this._folders = null;
        this._appGrid.disable();
        this._appGrid = null;
        this._screenshots.disable();
        this._screenshots = null;
    }

    // The overview starts its search entry, workspaces and app grid at the top of the work area.
    // Without the bar's strut that is the very top of the screen, under the clock island,
    // so give the overview the space below the bar it would get from the strut.
    _keepOverviewBelowBar() {
        this._injections = new InjectionManager();
        this._overviewLayout = Main.overview._overview?._controls?.layout_manager ?? null;
        if (!this._overviewLayout?._updateWorkAreaBox)
            return;

        this._injections.overrideMethod(Object.getPrototypeOf(this._overviewLayout), '_updateWorkAreaBox',
            original => function () {
                original.call(this);
                const panelHeight = Main.layoutManager.panelBox.height;
                if (this._workAreaBox.y1 < panelHeight)
                    this._workAreaBox.y1 = panelHeight;
            });

        Main.layoutManager.panelBox.connectObject('notify::height', () => this._relayoutOverview(), this);
        this._relayoutOverview();
    }

    _relayoutOverview() {
        if (!this._overviewLayout)
            return;
        this._overviewLayout._updateWorkAreaBox();
        this._overviewLayout.layout_changed();
    }

    _retrackPanel(params) {
        const {panelBox} = Main.layoutManager;
        Main.layoutManager.untrackChrome(panelBox);
        Main.layoutManager.trackChrome(panelBox, {...params});
    }

    _trackWindow(window) {
        if (!window || this._windows.has(window))
            return;

        this._windows.add(window);
        window.connectObject(
            'position-changed', () => this._queueSync(),
            'size-changed', () => this._queueSync(),
            'workspace-changed', () => this._queueSync(),
            'notify::minimized', () => this._queueSync(),
            'unmanaged', () => {
                window.disconnectObject(this);
                this._windows.delete(window);
                this._lastWindowClosed = GLib.get_monotonic_time();
                this._queueSync();
            },
            this);
        this._queueSync();
    }

    // coalesce the many window signals (e.g. while dragging) into one check per frame
    _queueSync() {
        if (this._syncLater)
            return;
        this._syncLater = global.compositor.get_laters().add(Meta.LaterType.BEFORE_REDRAW, () => {
            this._syncLater = 0;
            this._sync();
            return GLib.SOURCE_REMOVE;
        });
    }

    _sync() {
        // the top bar always lives on the primary monitor
        const monitor = Main.layoutManager.primaryMonitor;
        const inOverview = Main.overview.visible;
        this._fullscreen = !inOverview && !!monitor?.inFullscreen;
        const covered = !inOverview && this._panelCovered(monitor);

        const changed = covered !== this._covered;
        this._covered = covered;

        if (changed && covered) {
            this._stopSettleDelay();
            this._conceal();
        } else if (changed && GLib.get_monotonic_time() - this._lastWindowClosed < 200 * 1000) {
            this._stopSettleDelay();
            this._settleDelayId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, APP_SETTLE_DELAY, () => {
                this._settleDelayId = 0;
                this._dock();
                this._nudgeDock();
                return GLib.SOURCE_REMOVE;
            });
        } else if (changed) {
            this._stopSettleDelay();
            this._dock();
        }

        this._setClickThrough(covered);
        this._syncBarrier(monitor);
        this._syncUnredirect();
        if (!this._settleDelayId)
            this._nudgeDock();
    }

    _stopSettleDelay() {
        if (this._settleDelayId) {
            GLib.Source.remove(this._settleDelayId);
            this._settleDelayId = 0;
        }
    }

    // Dash2Dock re-checks for windows over the dock on a 750 ms timer, so after opening or closing a
    // window (or opening the overview) the dock follows up to most of a second later than the bar.
    // Let it decide right away with its own check, which also keeps it while the pointer is on it.
    _nudgeDock() {
        const docks = dockExtension()?.docks ?? [];
        for (const {autohider} of docks) {
            if (!autohider?._enabled || !autohider._checkOverlap)
                continue;
            const covered = autohider._checkOverlap();
            if (covered && autohider._shown)
                autohider.hide();
            else if (!covered && !autohider._shown)
                autohider.show();
        }
    }

    // the pressure edge only exists while a window pushes the bar away
    _syncBarrier(monitor) {
        const geometry = this._covered && monitor ? `${monitor.x},${monitor.y},${monitor.width}` : null;
        if (geometry === this._barrierGeometry)
            return;

        this._removeBarrier();
        if (!geometry)
            return;

        this._barrier = new Meta.Barrier({
            backend: global.backend,
            x1: monitor.x, x2: monitor.x + monitor.width,
            y1: monitor.y, y2: monitor.y,
            directions: Meta.BarrierDirection.POSITIVE_Y,
        });
        this._pressureBarrier.addBarrier(this._barrier);
        this._barrierGeometry = geometry;
    }

    _removeBarrier() {
        if (!this._barrier)
            return;
        this._pressureBarrier.removeBarrier(this._barrier);
        this._barrier.destroy();
        this._barrier = null;
        this._barrierGeometry = null;
    }

    _panelCovered(monitor) {
        if (!monitor)
            return false;
        if (monitor.inFullscreen)
            return true;

        const workspace = global.workspace_manager.get_active_workspace();
        const top = monitor.y;
        const bottom = monitor.y + (Main.panel.height || 40);

        for (const window of this._windows) {
            if (window.minimized || window.get_monitor() !== monitor.index)
                continue;
            if (!window.located_on_workspace(workspace) || !COVERING_TYPES.includes(window.get_window_type()))
                continue;

            const rect = window.get_frame_rect();
            if (rect.y < bottom && rect.y + rect.height > top &&
                rect.x < monitor.x + monitor.width && rect.x + rect.width > monitor.x)
                return true;
        }
        return false;
    }

    // nothing reaches into the bar (anymore): it stays, sliding back in like the dock if it was away
    _dock() {
        this._stopPointerWatch();
        this._revealed = false;

        Main.layoutManager.panelBox.show();
        Main.panel.remove_all_transitions();
        Main.panel.ease({
            translation_y: 0,
            duration: this._slideDuration(),
            mode: Clutter.AnimationMode.EASE_OUT_EXPO,
        });
    }

    // a window reaches into the bar: slide it up until the pointer pushes against the top edge
    _conceal() {
        this._stopPointerWatch();
        this._revealed = false;

        // only the bar itself moves out of the screen: hiding panelBox would make the shell
        // recompute the work area and re-configure every window each time
        Main.panel.remove_all_transitions();
        Main.panel.ease({
            translation_y: -Main.panel.height,
            duration: this._slideDuration(),
            mode: Clutter.AnimationMode.EASE_OUT_EXPO,
            onComplete: () => this._syncUnredirect(),
        });
    }

    // slide the bar down in front of the windows
    _reveal() {
        if (!this._covered || this._revealed)
            return;
        this._revealed = true;
        this._syncUnredirect();

        Main.panel.remove_all_transitions();
        Main.panel.ease({
            translation_y: 0,
            duration: this._slideDuration(),
            mode: Clutter.AnimationMode.EASE_OUT_EXPO,
        });

        this._startPointerWatch();
    }

    // Dash2Dock moves share = (150 + 300 * speed * scale) / 1000 of the remaining way each frame, i.e. the
    // remaining way after t ms is D * (1 - share)^(t / frame), and it is in place once that is below 1 px:
    // t = frame * ln(D) / -ln(1 - share). EASE_OUT_EXPO leaves D * 2^(-10 t / duration), in place at
    // t = duration * ln(D) / (10 ln 2). Choosing the duration so that both arrive at the same time keeps
    // the bar (40 px way) and the dock (its height plus margins) in step although the dock travels further.
    _slideDuration() {
        const extension = dockExtension();
        const speed = extension?.autohide_speed ?? DOCK_DEFAULT_SPEED;
        const frame = DOCK_FRAME + (extension?.animation_fps ?? 0) * DOCK_FRAME;
        const {scaleFactor} = St.ThemeContext.get_for_stage(global.stage);
        const share = Math.min(0.9, (150 + 300 * speed * scaleFactor) / 1000);

        const dock = extension?.dock;
        const dockWay = dock?._background ? dock._background.height + 2 * Math.abs(dock._edge_distance ?? 0) : 0;
        const barWay = Main.panel.height || 40;
        const wayRatio = dockWay > barWay ? Math.log(dockWay) / Math.log(barWay) : 1;

        return Math.round(-10 * frame * Math.LN2 / Math.log(1 - share) * wayRatio);
    }

    // slide back up once the pointer left the bar and no menu of it is open
    _startPointerWatch() {
        this._pointerAwaySince = 0;
        this._pointerWatchId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, POINTER_POLL, () => {
            if (this._pointerNearPanel() || this._panelMenuOpen()) {
                this._pointerAwaySince = 0;
                return GLib.SOURCE_CONTINUE;
            }

            const now = GLib.get_monotonic_time();
            if (!this._pointerAwaySince)
                this._pointerAwaySince = now;
            if (now - this._pointerAwaySince < HIDE_DELAY * 1000)
                return GLib.SOURCE_CONTINUE;

            this._pointerWatchId = 0;
            this._conceal();
            return GLib.SOURCE_REMOVE;
        });
    }

    _stopPointerWatch() {
        if (this._pointerWatchId) {
            GLib.Source.remove(this._pointerWatchId);
            this._pointerWatchId = 0;
        }
    }

    _pointerNearPanel() {
        const [x, y] = global.get_pointer();
        const monitor = Main.layoutManager.primaryMonitor;
        if (!monitor || x < monitor.x || x >= monitor.x + monitor.width)
            return false;
        return y <= monitor.y + Main.panel.height + 4;
    }

    _panelMenuOpen() {
        return Object.values(Main.panel.statusArea).some(indicator => indicator?.menu?.isOpen);
    }

    // The shell's bar is one reactive actor across the whole monitor, so in front of a window its transparent
    // gaps between the islands would swallow the clicks meant for the window's title bar and buttons. While a
    // window lies under the bar only the islands take clicks; the gaps let them through to the window.
    _setClickThrough(enabled) {
        if (enabled === this._clickThrough)
            return;
        this._clickThrough = enabled;

        Main.panel.reactive = !enabled;
        for (const island of [Main.panel._leftBox, Main.panel._centerBox, Main.panel._rightBox])
            island.reactive = enabled;
    }

    // Without the bar's strut a maximized window covers the whole monitor, and mutter then scans it out
    // directly and stops drawing the shell on top: the bar and the dock flicker. The shell avoids this
    // for its own OSDs and banners the same way. Fullscreen apps keep direct scanout while the bar is away.
    _syncUnredirect() {
        const drawnOver = this._revealed || (this._covered && !this._fullscreen);
        this._setUnredirect(!drawnOver);
    }

    _setUnredirect(enabled) {
        if (enabled === !this._unredirectDisabled)
            return;
        if (enabled)
            global.compositor.enable_unredirect();
        else
            global.compositor.disable_unredirect();
        this._unredirectDisabled = !enabled;
    }
}
