import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GioUnix from 'gi://GioUnix';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import St from 'gi://St'

import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as Util from 'resource:///org/gnome/shell/misc/util.js';
import {QuickSettingsMenu} from 'resource:///org/gnome/shell/ui/quickSettings.js';

import * as Sensors from './sensors.js';

import {Extension, gettext as _} from 'resource:///org/gnome/shell/extensions/extension.js';

import * as Values from './values.js';
import * as MenuItem from './menuItem.js';
import * as SensorCatalog from './helpers/catalog.js';
import * as Tiles from './tiles.js';
import {GameOverlay} from './overlay.js';
import {GameReaper} from './games.js';

// same grid as the shell's own quick settings
const QUICK_SETTINGS_COLUMNS = 2;

// the fan service of Hardware Hoeen, which names the fans in GNOME Settings (system bus, readable by everyone)
const FANS_BUS_NAME = 'io.github.rettungsreifen.Fans';
const FANS_OBJECT_PATH = '/io/github/rettungsreifen/Fans';
const FANS_INTERFACE = 'io.github.rettungsreifen.Fans1';
// hwmon chips of graphics cards, whose fans are not the mainboard's
const GPU_CHIPS = ['amdgpu', 'radeon', 'nouveau', 'i915', 'xe'];

let vitalsMenu;

var VitalsMenuButton = GObject.registerClass({
    GTypeName: 'VitalsHoeenMenuButton',
}, class VitalsMenuButton extends PanelMenu.Button {
    _init(extensionObject) {
        super._init(0.0, 'Vitals', true);

        // use the shell's quick settings menu so the theme styles it like its own quick settings
        this.setMenu(new QuickSettingsMenu(this, QUICK_SETTINGS_COLUMNS));
        this.menu.box.add_style_class_name('vitals-quick-settings');

        this._extensionObject = extensionObject;
        this._settings = extensionObject.getSettings();

        this._sensorIcons = SensorCatalog.sensorCatalog;

        // list with the prefixes for the according themes, the index of each
        // item must match the index on the combo box
        this._sensorsIconPathPrefix = ['/icons/original/', '/icons/gnome/'];

        this._sensorMenuItems = {};
        this._hotLabels = {};
        this._hotItems = {};
        this._groups = {};
        this._meters = {};
        this._sensorGroups = {};
        this._widths = {};
        this._numGpus = 1;
        this._newGpuDetected = false;
        this._newGpuDetectedCount = 0;
        this._last_query = new Date().getTime();

        // other extensions watching sensors (Widgets Hoeen), see watchSensors()
        this._watchers = new Map();
        this._nextWatcherId = 1;
        this._readings = new Map();
        this._pendingReadings = new Map();
        this._flushId = 0;
        this._queryId = 0;

        // fans: names from the fan service ("chip/number" → name), and per sensor key its hardware label and speed
        this._fanNames = new Map();
        this._fanNamesCancellable = null;
        this._fanLabels = new Map();
        this._fanSpeeds = new Map();
        this._fanHeading = null;

        // the gaming overlay asks for the sensors once a second while it is shown
        this._fastPolling = false;
        this._gameOverlay = null;

        this._sensors = new Sensors.Sensors(this._settings, this._sensorIcons, _);
        this._values = new Values.Values(this._settings, this._sensorIcons);
        this._menuLayout = new St.BoxLayout({
            clip_to_allocation: true,
            x_align: Clutter.ActorAlign.START,
            y_align: Clutter.ActorAlign.CENTER,
            reactive: true,
            x_expand: true,
            style_class: 'vitals-panel-menu'
        });

        this._drawMenu();
        this.add_child(this._menuLayout);
        this._refreshTimeoutId = null;

        this._connectSettingsSignals();

        this._initializeMenu();

        // start off with fresh sensors
        this._querySensors();
        this._loadFanNames();

        // start monitoring sensors
        this._initializeTimer();

        this._gameOverlay = new GameOverlay(this);
        this._gameReaper = new GameReaper(this._settings);
    }

    _connectSettingsSignals() {
        this._settings.connectObject(
            'changed::update-time', this._initializeTimer.bind(this),
            'changed::position-in-panel', this._positionInPanelChanged.bind(this),
            'changed::menu-centered', this._positionInPanelChanged.bind(this),
            this);

        let settings = [ 'use-higher-precision', 'alphabetize', 'hide-zeros',
                         'fixed-widths', 'hide-icons', 'unit', 'icon-style',
                         'memory-measurement', 'include-public-ip', 'network-public-ip-interval',
                         'network-public-ip-show-flag', 'network-public-ip-provider', 'network-speed-format', 'network-speed-unit', 'storage-measurement',
                         'include-static-info', 'include-static-gpu-info' ];

        for (let setting of settings)
            this._settings.connectObject('changed::' + setting, this._redrawMenu.bind(this), this);

        for (let setting of SensorCatalog.colorSettingsKeys())
            this._settings.connectObject('changed::' + setting, this._thresholdColorsChanged.bind(this), this);

        for (let sensor in this._sensorIcons)
            this._settings.connectObject('changed::show-' + sensor, this._showHideSensorsChanged.bind(this), this);
    }

    _thresholdColorsChanged() {
        this._values.resetHistory(this._numGpus);
        this._querySensors();
    }

    _initializeMenu() {
        // round glass buttons on top, like the quick settings system row
        let actionRow = new Tiles.ActionRow('Vitals');

        actionRow.addButton('view-refresh-symbolic', _('Refresh'), () => {
            // soft reset: clear history without rediscovering hardware (rediscover races
            // _queryGpu when DRM indices are briefly empty and disables the group header)
            this._sensors.resetHistory(false);
            this._values.resetHistory(this._numGpus);

            // make sure timer fires at next full interval
            this._initializeTimer();

            // refresh sensors now
            this._querySensors();
        });

        actionRow.addButton('org.gnome.SystemMonitor-symbolic', _('System Monitor'), () => {
            this.menu.close();
            // Vitals' own system monitor (the Vitals app), GNOME's where that isn't installed
            let command = this._settings.get_string('monitor-cmd').split(" ");
            if (command[0] === 'hoeen-vitals' && !GLib.find_program_in_path('hoeen-vitals'))
                command = ['gnome-system-monitor'];
            Util.spawn(command);
        });

        actionRow.addButton('preferences-system-symbolic', _('Preferences'), () => {
            this.menu.close();
            this._openPreferences();
        });

        this.menu.addItem(actionRow, QUICK_SETTINGS_COLUMNS);

        // processor and memory load as slider style meters
        for (let sensor of ['processor', 'memory']) {
            let gicon = Gio.icon_new_for_string(this._sensorIconPath(sensor));
            let meter = new Tiles.SensorMeter(gicon, _(this._ucFirst(sensor)));
            this._meters[sensor] = meter;
            this.menu.addItem(meter, QUICK_SETTINGS_COLUMNS);
        }

        // display sensor categories
        for (let sensor in this._sensorIcons) {
            // groups associated sensors under a quick settings tile
            if (sensor in this._groups) continue;

            //handle gpus separately.
            if (sensor === 'gpu') continue;

            this._initializeMenuGroup(sensor, sensor);
        }

        for (let i = 1; i <= this._numGpus; i++)
            this._initializeMenuGroup('gpu#' + i, 'gpu', (this._numGpus > 1 ? ' ' + i : ''));

        // meters follow the visibility of their sensor group
        for (let sensor in this._meters)
            this._groups[sensor].bind_property('visible', this._meters[sensor], 'visible', GObject.BindingFlags.SYNC_CREATE);

        // query sensors on menu open
        this.menu.connectObject('open-state-changed', (menu, isMenuOpen) => {
            if (isMenuOpen) {
                // make sure timer fires at next full interval
                this._initializeTimer();

                // refresh sensors now
                this._querySensors();

                // a fan may have been renamed in GNOME Settings
                this._loadFanNames();
            }
        }, this);
    }

    _initializeMenuGroup(groupName, optionName, menuSuffix = '') {
        let gicon = Gio.icon_new_for_string(this._sensorIconPath(groupName));
        let tile = new Tiles.SensorTile(gicon, _(this._ucFirst(groupName) + menuSuffix));
        tile.setStatus(_('No Data'));
        this._groups[groupName] = tile;

        // shown once it has something (a computer without fans, a battery or sensors: no empty tiles), unless the
        // user has asked to not include it
        tile.hasData = false;
        tile.optionName = optionName;
        tile.hide();

        this.menu.addItem(tile);
    }

    _groupHasData(group) {
        let tile = this._groups[group];
        if (!tile || tile.hasData)
            return;
        tile.hasData = true;
        tile.visible = this._settings.get_boolean('show-' + tile.optionName);
    }

    _removeMissingHotSensors(hotSensors) {
        for (let i = hotSensors.length - 1; i >= 0; i--) {
            let sensor = hotSensors[i];

            // make sure default icon (if any) stays visible
            if (sensor == '_default_icon_') continue;

            // removes sensors that are no longer available
            if (!this._sensorMenuItems[sensor]) {
                hotSensors.splice(i, 1);
                this._removeHotItem(sensor);
            }
        }

        return hotSensors;
    }

    _saveHotSensors(hotSensors) {
        // removes any sensors that may not currently be available
        hotSensors = this._removeMissingHotSensors(hotSensors);

        this._settings.set_strv('hot-sensors', hotSensors.filter(
            function(item, pos) {
                return hotSensors.indexOf(item) == pos;
            }
        ));
    }

    _initializeTimer() {
        this._destroyTimer();

        // used to query sensors and update display
        let update_time = this._fastPolling ? 1 : this._settings.get_int('update-time');
        this._refreshTimeoutId = GLib.timeout_add_seconds(
            GLib.PRIORITY_DEFAULT,
            update_time,
            (self) => {
                // always query sensors (for panel display when hot)
                this._querySensors();
                return GLib.SOURCE_CONTINUE;
            }
        );
    }

    // every second instead of the chosen interval, while the gaming overlay is shown
    setFastPolling(fast) {
        if (fast === this._fastPolling)
            return;
        this._fastPolling = fast;
        this._sensors.setFastPolling(fast);
        this._initializeTimer();
    }

    // the Vitals page of GNOME Settings when it has one (Hoeen), else the extension's own window
    _openPreferences() {
        if (GioUnix.DesktopAppInfo.new('gnome-vitals-panel.desktop'))
            Util.spawn(['gnome-control-center', 'vitals']);
        else
            this._extensionObject.openPreferences();
    }

    _createHotItem(key, value, gicon, style) {
        let item = new St.BoxLayout({
            style_class: 'vitals-panel-item',
        });
        this._hotItems[key] = item;
        this._menuLayout.add_child(item);
        // a pinned sensor this machine doesn't have (none in a VM) goes from the bar after a while: _hideEmptyHotItems
        item.hasValue = Boolean(value);

        if (!this._settings.get_boolean('hide-icons') || key == '_default_icon_') {
            let icon = this._defaultIcon(key);
            if (gicon) icon.gicon = gicon;
            item.add_child(icon);
        }

        // don't add a label when no sensors are in the panel
        if (key == '_default_icon_') return;

        let label = new St.Label({
            style_class: 'vitals-panel-label',
            text: (value)?value:'\u2026', // ...
            style: style || null,
            y_expand: true,
            y_align: Clutter.ActorAlign.CENTER
        });
        // attempt to prevent ellipsizes
        label.get_clutter_text().ellipsize = 0;
        // keep track of label for removal later
        this._hotLabels[key] = label;
        // prevent "called on the widget"  "which is not in the stage" errors by adding before width below
        item.add_child(label);

        // support for fixed widths #55, save label (text) width
        this._widths[key] = label.get_clutter_text().width;
    }

    _showHideSensorsChanged(self, sensor) {
        const sensorName = sensor.substr(5);
        if(sensorName === 'gpu') {
            for(let i = 1; i <= this._numGpus; i++) {
                let tile = this._groups[sensorName + '#' + i];
                tile.visible = tile.hasData && this._settings.get_boolean(sensor);
            }
        } else {
            let tile = this._groups[sensorName];
            tile.visible = tile.hasData && this._settings.get_boolean(sensor);
        }

        // prefs may have removed this group's sensors from hot-sensors; rebuild panel/menu
        this._redrawMenu();
    }

    _positionInPanelChanged() {
        this.container.get_parent().remove_child(this.container);
        let position = this._positionInPanel();

        // allows easily addressable boxes
        let boxes = {
            left: Main.panel._leftBox,
            center: Main.panel._centerBox,
            right: Main.panel._rightBox
        };

        // update position when changed from preferences
        boxes[position[0]].insert_child_at_index(this.container, position[1]);
    }

    _removeHotItems(){
        for (let key in this._hotItems) {
            this._removeHotItem(key);
        }
    }

    _removeHotItem(key) {
        if (key in this._hotItems) {
            delete this._hotLabels[key];
            delete this._widths[key];
            this._hotItems[key].destroy();
            delete this._hotItems[key];
        }
    }

    _redrawHotSensors() {
        this._removeHotItems();
        this._drawMenu();
        this._syncTileStates();
        this._values.resetHistory(this._numGpus);
        this._querySensors();
    }

    _redrawMenu() {
        for (let key in this._sensorMenuItems) {
            if (key.includes('-group')) continue;
            let item = this._sensorMenuItems[key];
            delete this._sensorMenuItems[key];
            delete this._sensorGroups[key];
            item.destroy();
        }

        // group tiles persist across row rebuilds; refresh pack (original vs gnome)
        for (let groupName in this._groups)
            this._groups[groupName].setIcon(Gio.icon_new_for_string(this._sensorIconPath(groupName)));

        for (let sensor in this._meters)
            this._meters[sensor].setIcon(Gio.icon_new_for_string(this._sensorIconPath(sensor)));

        this._sensors.resetHistory(false);
        this._redrawHotSensors();
    }

    _drawMenu() {
        // grab list of selected menubar icons
        let hotSensors = this._settings.get_strv('hot-sensors');
        for (let key of Object.values(hotSensors)) {
            // fixes issue #225 which started when _max_ was moved to the end
            if (key == '__max_network-download__') key = '__network-rx_max__';
            if (key == '__max_network-upload__') key = '__network-tx_max__';

            // reuse dropdown value/icon/style so pin doesn't flash "…" or uncolored text
            let menuItem = this._sensorMenuItems[key];
            this._createHotItem(key, menuItem?.value, menuItem?.gicon, menuItem?.valueStyle);
        }

        if (this._hideEmptyId)
            GLib.Source.remove(this._hideEmptyId);
        // after a few rounds of reading (the graphics card's nvidia-smi starts slower than the rest)
        let wait = Math.max(10, 3 * this._settings.get_int('update-time'));
        this._hideEmptyId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, wait, () => {
            this._hideEmptyId = 0;
            this._hideEmptyHotItems();
            return GLib.SOURCE_REMOVE;
        });
    }

    // Pinned sensors that never got a value (the hardware isn't there: a VM has no temperatures, fans or graphics
    // card load) leave the bar instead of showing "…"; one that gets a value later comes back. While none of them has
    // a value they all stay, so the bar's button never is empty.
    _hideEmptyHotItems() {
        let items = Object.entries(this._hotItems).filter(([key]) => key != '_default_icon_').map(([, item]) => item);
        if (!items.some(item => item.hasValue))
            return;
        for (let item of items) {
            if (!item.hasValue)
                item.hide();
        }
    }

    _destroyTimer() {
        if (this._refreshTimeoutId != null) {
            GLib.Source.remove(this._refreshTimeoutId);
            this._refreshTimeoutId = null;
        }
    }

    _updateDisplay(label, value, type, key, style) {
        // update sensor value in menubar
        let hotLabel = this._hotLabels[key];
        if (hotLabel) {
            hotLabel.set_text(value);
            hotLabel.style = style;
            this._hotItems[key].hasValue = true;
            this._hotItems[key].show();

            // support for fixed widths #55
            if (this._settings.get_boolean('fixed-widths')) {
                // grab text box width and see if new text is wider than old text
                let width2 = hotLabel.get_clutter_text().width;
                if (width2 > this._widths[key]) {
                    hotLabel.set_width(width2);
                    this._widths[key] = width2;
                }
            }
        }

        // have we added this sensor before?
        let item = this._sensorMenuItems[key];
        if (item) {
            // update sensor value in the group
            item.value = value;
            item.valueStyle = style;
        } else if (type.includes('-group')) {
            // update subtitle of the group tile
            let group = type.split('-')[0];
            let tile = this._groups[group];
            if (tile) {
                tile.setStatus(value, style);
                this._sensorMenuItems[type] = tile;
                this._groupHasData(group);
            }
        } else {
            // add item to group for the first time
            let sensor = { 'label': label, 'value': value, 'type': type }
            this._appendMenuItem(sensor, key);
            this._sensorMenuItems[key].valueStyle = style;
        }
    }

    _appendMenuItem(sensor, key) {
        let split = sensor.type.split('-');
        let type = split[0];
        let icon = (split.length == 2)?'icon-' + split[1]:'icon';
        let gicon = Gio.icon_new_for_string(this._sensorIconPath(type, icon));

        let item = new MenuItem.MenuItem(gicon, key, sensor.label, sensor.value, this._hotLabels[key]);
        item.connect('toggle', (self) => {
            let hotSensors = this._settings.get_strv('hot-sensors');

            if (self.checked) {
                // add selected sensor to panel
                hotSensors.push(self.key);
            } else {
                // remove selected sensor from panel
                hotSensors.splice(hotSensors.indexOf(self.key), 1);
            }

            if (hotSensors.length <= 0) {
                // add generic icon to panel when no sensors are selected
                hotSensors.push('_default_icon_');
            } else {
                let defIconPos = hotSensors.indexOf('_default_icon_');
                if (defIconPos >= 0)
                    hotSensors.splice(defIconPos, 1);
            }

            // this code is called asynchronously - make sure to save it for next round
            this._saveHotSensors(hotSensors);
            this._redrawHotSensors();
        });

        this._sensorMenuItems[key] = item;
        this._sensorGroups[key] = type;
        let i = Object.keys(this._sensorMenuItems[key]).length;

        // alphabetize the sensors for these categories
        if (this._settings.get_boolean('alphabetize')) {
            let menuItems = this._groups[type].section._getMenuItems();
            for (i = 0; i < menuItems.length; i++)
                // use natural sort order for system load, etc (not with the fans' heading, whose label is an actor)
                if (menuItems[i] instanceof MenuItem.MenuItem &&
                    menuItems[i].label.localeCompare(item.label, undefined, { numeric: true, sensitivity: 'base' }) > 0)
                    break;
        }

        this._groups[type].section.addMenuItem(item, i);
        this._groupHasData(type);
        if (type == 'fan')
            this._sortFans();

        // pinned sensors light up the icon of their tile
        if (key in this._hotLabels)
            this._syncTileStates();
    }

    _syncTileStates() {
        let pinned = new Set();
        for (let key in this._hotLabels)
            pinned.add(this._sensorGroups[key]);

        for (let groupName in this._groups)
            this._groups[groupName].checked = pinned.has(groupName);
    }

    /* fans */

    // Fans by the names the fan service gives them in GNOME Settings (also when renamed there), else named the way it
    // names them: "it8689_90040607 fan2" is "System Fan 1". The sensor key stays the hardware name, so fans pinned to the
    // top bar or shown in a widget stay where they are.
    _displayLabel(label, type) {
        if (type != 'fan')
            return label;
        let match = /^(\S+) fan(\d+)$/.exec(label);
        if (!match)
            return label;
        // Frank Crawford's it87 driver adds the Gigabyte board id to the chip's name: "it8689_90040607"
        let chip = match[1].startsWith('it') ? match[1].split('_')[0] : match[1];
        let number = parseInt(match[2]);
        let name = this._fanNames.get(chip + '/' + number);
        if (name)
            return name;
        if (GPU_CHIPS.includes(chip))
            return number > 1 ? _('Graphics Card Fan %d').format(number) : _('Graphics Card Fan');
        return number == 1 ? _('CPU Fan') : _('System Fan %d').format(number - 1);
    }

    _loadFanNames() {
        this._fanNamesCancellable?.cancel();
        let cancellable = new Gio.Cancellable();
        this._fanNamesCancellable = cancellable;

        Gio.DBus.system.call(FANS_BUS_NAME, FANS_OBJECT_PATH, FANS_INTERFACE, 'GetState', null, new GLib.VariantType('(s)'),
            Gio.DBusCallFlags.NO_AUTO_START, -1, cancellable, (connection, result) => {
                let names = new Map();
                try {
                    let [state] = connection.call_finish(result).deepUnpack();
                    for (let fan of JSON.parse(state).fans ?? []) {
                        // "it8689/pwm2" drives the fan read from fan2_input
                        let id = /^([^/]+)\/pwm(\d+)$/.exec(fan.id ?? '');
                        let name = fan.settings?.name || fan.default_name;
                        if (id && name)
                            names.set(id[1] + '/' + id[2], name);
                    }
                } catch (e) {
                    // without the fan service the fans keep the names of its rules
                    if (cancellable.is_cancelled())
                        return;
                }
                this._fanNamesCancellable = null;
                this._fanNames = names;
                this._relabelFans();
            });
    }

    // new names show at once, in the menu and in the widgets watching a fan
    _relabelFans() {
        for (let [key, hardwareLabel] of this._fanLabels) {
            let label = this._displayLabel(hardwareLabel, 'fan');
            let item = this._sensorMenuItems[key];
            if (item && item.label != label)
                item.label = label;
            let reading = this._readings.get(key);
            if (reading && reading.label != label)
                this._recordReading({ ...reading, label });
        }
        this._sortFans();
    }

    _fanRead(key, label, value) {
        let speed = parseFloat(value) || 0;
        let wasConnected = this._fanSpeeds.has(key) ? this._fanSpeeds.get(key) > 0 : null;
        this._fanLabels.set(key, label);
        this._fanSpeeds.set(key, speed);
        if (wasConnected !== null && wasConnected != speed > 0)
            this._sortFans();
    }

    // the fans that turn on top, then the group's average, maximum and minimum, and the fans standing still (not
    // connected) below them under a heading of their own; each part in the order of the names
    _sortFans() {
        let section = this._groups['fan']?.section;
        if (!section)
            return;
        if (!this._fanHeading) {
            this._fanHeading = new PopupMenu.PopupSeparatorMenuItem(_('Not Connected'));
            this._fanHeading.add_style_class_name('vitals-menu-heading');
            section.addMenuItem(this._fanHeading);
        }

        let idle = item => this._fanSpeeds.has(item.key) && this._fanSpeeds.get(item.key) <= 0;
        let rank = item => item.key.startsWith('__') ? 1 : idle(item) ? 2 : 0;
        let rows = section._getMenuItems().filter(item => item instanceof MenuItem.MenuItem);
        rows.sort((a, b) => rank(a) - rank(b) || a.label.localeCompare(b.label, undefined, { numeric: true }));
        let firstIdle = rows.find(idle);
        this._fanHeading.visible = !!firstIdle && firstIdle !== rows[0];

        let position = 0;
        for (let item of rows) {
            if (item === firstIdle)
                section.moveMenuItem(this._fanHeading, position++);
            section.moveMenuItem(item, position++);
            if (idle(item))
                item.add_style_class_name('vitals-menu-item-idle');
            else
                item.remove_style_class_name('vitals-menu-item-idle');
        }
    }

    _defaultIcon(key) {
        let split = key.replaceAll('_', ' ').trim().split(' ')[0].split('-');
        let type = split[0];

        let icon = new St.Icon({
          style_class: 'system-status-icon vitals-panel-icon-' + type,
            reactive: true
        });

        // second condition prevents crash due to issue #225, which started when _max_ was moved to the end
        // don't use the default system icon if the type is a gpu; use the universal gpu icon instead
        if (type == 'default' || (!(type in this._sensorIcons) && !type.startsWith('gpu'))) {
            icon.gicon = Gio.icon_new_for_string(this._sensorIconPath('system'));
        } else { // support for hide icons #80
            let iconObj = (split.length == 2)?'icon-' + split[1]:'icon';
            icon.gicon = Gio.icon_new_for_string(this._sensorIconPath(type, iconObj));
        }

        return icon;
    }

    _sensorIconPath(sensor, icon = 'icon') {
        let sensorKey = sensor;

        // If the sensor is a numbered gpu, use the gpu icon. Otherwise use whatever icon associated with the sensor name.
        if (sensor.startsWith('gpu')) sensorKey = 'gpu';

        // allows country flags to show
        const icons = this._sensorIcons[sensorKey];
        if (sensorKey === 'network' && icon.startsWith('icon-') && !(icons && icons[icon])) {
            let cc = icon.slice('icon-'.length);
            if (/^[a-z]{2}$/.test(cc))
                return this._extensionObject.path + '/icons/flags/1x1/' + cc + '.svg';
        }

        const iconPathPrefixIndex = this._settings.get_int('icon-style');
        return this._extensionObject.path + this._sensorsIconPathPrefix[iconPathPrefixIndex] + icons[icon];
    }

    _ucFirst(string) {
        if(string.startsWith('gpu')) return 'Graphics';
        return string.charAt(0).toUpperCase() + string.slice(1);
    }

    _positionInPanel() {
        let alignment = '';
        let gravity = 0;
        let arrow_pos = 0;

        switch (this._settings.get_int('position-in-panel')) {
            case 0: // left
                alignment = 'left';
                gravity = -1;
                arrow_pos = 1;
                break;
            case 1: // center
                alignment = 'center';
                gravity = -1;
                arrow_pos = 0.5;
                break;
            case 2: // right
                alignment = 'right';
                gravity = 0;
                arrow_pos = 0;
                break;
            case 3: // far left
                alignment = 'left';
                gravity = 0;
                arrow_pos = 1;
                break;
            case 4: // far right
                alignment = 'right';
                gravity = -1;
                arrow_pos = 0;
                break;
        }

        let centered = this._settings.get_boolean('menu-centered')
        if (centered) arrow_pos = 0.5;

        // set arrow position when initializing and moving vitals
        this.menu._arrowAlignment = arrow_pos;

        return [alignment, gravity];
    }

    _querySensors() {
        // figure out last run time
        let now = new Date().getTime();
        let dwell = (now - this._last_query) / 1000;
        this._last_query = now;

        // panel labels and watched sensors only when closed — `_default_icon_` is in _hotItems, not _hotLabels
        // empty set still queries so dwell-based sensors keep warm baselines
        let wantedKeys = this.menu.isOpen ? null : this._wantedKeys();

        this._sensors.query((label, value, type, format) => {
            let typeKey = type.replace('-group', '');
            if (/^network-(?!rx$|tx$)/.test(typeKey)) typeKey = 'network';
            let key = '_' + typeKey + '_' + label.replaceAll(' ', '_').toLowerCase() + '_';

            // if a sensor is disabled, gray it out
            if (key in this._sensorMenuItems) {
                this._sensorMenuItems[key].setSensitive((value!='disabled'));

                // don't continue below, last known value is shown
                if (value == 'disabled') return;
            } else if (value == 'disabled' && type.includes('-group')) {
                // group headers are not menu rows; formatting 'disabled' yields NaN
                return;
            }

            // add/initialize any gpu groups that we haven't added yet
            if (typeKey.startsWith('gpu') && typeKey !== 'gpu#1') {
                const split = typeKey.split('#');
                if(split.length == 2 && this._numGpus < parseInt(split[1])) {
                    // occasionally two lines from nvidia-smi will be read at once
                    // so we only actually update the number of gpus if we have recieved multiple lines at least 3 times in a row
                    // i.e. we make sure that mutiple queries have detected a new gpu back-to-back
                    if(this._newGpuDetectedCount < 2) {
                        this._newGpuDetected = true;
                        return;
                    }

                    this._numGpus = parseInt(split[1]);
                    this._newGpuDetectedCount = 0;
                    this._newGpuDetected = false;
                    // change label for gpu 1 from "Graphics" to "Graphics 1" since we have multiple gpus now
                    this._groups['gpu#1'].title = this._ucFirst('gpu#1') + ' 1';
                    for(let i = 2; i <= this._numGpus; i++)
                        if(!('gpu#' + i in this._groups))
                            this._initializeMenuGroup('gpu#' + i, 'gpu', ' ' + i);
                }
            }

            if (type == 'fan')
                this._fanRead(key, label, value);

            let items = this._values.returnIfDifferent(dwell, this._displayLabel(label, type), value, type, format, key);
            for (let item of items) {
                // feed processor/memory meters with the raw fraction
                let meter = item.type.endsWith('-group') ? this._meters[item.type.slice(0, -'-group'.length)] : null;
                if (meter) meter.update(value, item.value, item.style);

                if (item.type.startsWith('network-') && item.type.length == 10 && item.type != 'network-rx' && item.type != 'network-tx') {
                    // Geo / flags: stable key (no country in key); type stays network-<cc> for icon-us etc.
                    const stem = item.type.slice('network-'.length);
                    let flagGIcon = Gio.icon_new_for_string(this._sensorIconPath('network', 'icon-' + stem));
                    if (this._hotItems[item.key] && !this._settings.get_boolean('hide-icons')) {
                        // change icon in menu bar
                        let icon = this._hotItems[item.key].get_first_child();
                        if (icon instanceof St.Icon)
                        icon.gicon = flagGIcon;
                    }
                    // change icon in dropdown
                    let menuRow = this._sensorMenuItems[item.key];
                    if (menuRow) menuRow.gicon = flagGIcon;
                }

                this._updateDisplay(_(item.label), item.value, item.type, item.key, item.style);
                this._recordReading(item);
            }
        }, dwell, wantedKeys);

        //if a new gpu has been detected during the last query, then increment the amount of times we've detected a new gpu
        if(this._newGpuDetected) this._newGpuDetectedCount++;
        else this._newGpuDetectedCount = 0;
        this._newGpuDetected = false;
    }

    /* sensors for other extensions (Widgets Hoeen) */

    // the panel's sensors and the watched ones; null when a watcher wants all of them
    _wantedKeys() {
        let keys = new Set(Object.keys(this._hotLabels));
        for (let watcher of this._watchers.values()) {
            if (!watcher.keys)
                return null;
            for (let key of watcher.keys) {
                keys.add(key);
                // a group's value (its average) needs all of the group's sensors
                let group = /^_(temperature|voltage|fan)-group_$/.exec(key);
                if (group)
                    keys.add('__' + group[1] + '_avg__');
            }
        }
        return keys;
    }

    _recordReading(item) {
        let key = item.key || '_' + item.type + '_';
        let reading = {
            key,
            label: item.label,
            value: item.value,
            number: item.number ?? null,
            format: item.format ?? '',
            type: item.type,
            style: item.style,
        };
        this._readings.set(key, reading);
        if (this._watchers.size === 0)
            return;

        // the sensors answer one by one; watchers get them together
        this._pendingReadings.set(key, reading);
        if (!this._flushId)
            this._flushId = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => this._flushReadings());
    }

    _flushReadings() {
        this._flushId = 0;
        let changed = [...this._pendingReadings.values()];
        this._pendingReadings.clear();
        for (let watcher of this._watchers.values()) {
            let wanted = watcher.keys ? changed.filter(reading => watcher.keys.has(reading.key)) : changed;
            if (wanted.length)
                watcher.callback(wanted);
        }
        return GLib.SOURCE_REMOVE;
    }

    // newly watched sensors are read right away, not with the next round
    _queueQuery() {
        if (!this._queryId) {
            this._queryId = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
                this._queryId = 0;
                this._querySensors();
                return GLib.SOURCE_REMOVE;
            });
        }
    }

    // keys: sensor keys as the menu uses them (_processor_usage_ …), or null for all sensors; callback(readings) gets
    // the ones that changed, each {key, label, value (text), number, format, type, style}
    watchSensors(keys, callback) {
        let id = this._nextWatcherId++;
        this._watchers.set(id, {keys: keys ? new Set(keys) : null, callback});
        this._queueQuery();
        return id;
    }

    updateWatch(id, keys) {
        let watcher = this._watchers.get(id);
        if (!watcher)
            return;
        watcher.keys = keys ? new Set(keys) : null;
        this._queueQuery();
    }

    unwatchSensors(id) {
        this._watchers.delete(id);
    }

    readings(keys) {
        if (!keys)
            return [...this._readings.values()];
        return keys.map(key => this._readings.get(key)).filter(Boolean);
    }

    // every sensor there is: the ones read so far and the temperature, voltage and fan sensors found (the menu reads
    // those only when they are wanted); fans also say whether they are connected (turning)
    sensorList() {
        let list = new Map();
        for (let reading of this._readings.values()) {
            if (!reading.type.endsWith('-group'))
                list.set(reading.key, {key: reading.key, label: reading.label, type: reading.type});
        }
        for (let [type, labels] of Object.entries(this._sensors.discoveredSensors())) {
            for (let label of labels) {
                let key = '_' + type + '_' + label.replaceAll(' ', '_').toLowerCase() + '_';
                if (!list.has(key))
                    list.set(key, {key, label: this._displayLabel(label, type), type});
            }
            if (labels.length < 2)
                continue;
            for (let [suffix, label] of [['avg', 'Average'], ['min', 'Minimum'], ['max', 'Maximum']]) {
                let key = '__' + type + '_' + suffix + '__';
                if (!list.has(key))
                    list.set(key, {key, label, type});
            }
        }
        for (let sensor of list.values()) {
            if (this._fanSpeeds.has(sensor.key))
                sensor.connected = this._fanSpeeds.get(sensor.key) > 0;
        }
        return [...list.values()];
    }

    sensorIcon(type) {
        let split = type.replace(/-group$/, '').split('-');
        let icon = split.length === 2 ? 'icon-' + split[1] : 'icon';
        return Gio.icon_new_for_string(this._sensorIconPath(split[0], icon));
    }

    destroy() {
        // first: it stops watching sensors and turns fast polling off, which starts the timer again
        this._gameOverlay?.destroy();
        this._gameOverlay = null;
        this._gameReaper?.destroy();
        this._gameReaper = null;

        this._destroyTimer();
        if (this._hideEmptyId) {
            GLib.Source.remove(this._hideEmptyId);
            this._hideEmptyId = 0;
        }
        if (this._flushId) {
            GLib.Source.remove(this._flushId);
            this._flushId = 0;
        }
        if (this._queryId) {
            GLib.Source.remove(this._queryId);
            this._queryId = 0;
        }
        this._fanNamesCancellable?.cancel();
        this._fanNamesCancellable = null;
        this._fanHeading = null;
        this._watchers.clear();
        this._readings.clear();
        this._pendingReadings.clear();
        this._sensors.destroy();

        this._settings.disconnectObject(this);
        this.menu.disconnectObject(this);

        this._hotLabels = {};
        this._hotItems = {};
        this._sensorMenuItems = {};
        this._sensorGroups = {};
        this._meters = {};

        super.destroy();
    }
});

export default class VitalsExtension extends Extension {
    enable() {
        vitalsMenu = new VitalsMenuButton(this);
        let position = vitalsMenu._positionInPanel();
        Main.panel.addToStatusArea('vitalsHoeenMenu', vitalsMenu, position[1], position[0]);
        // off (Hoeen's default, the first start's setup asks): the sensors stay out of the top bar, but Vitals keeps
        // measuring for the widgets that show them
        this._settings = this.getSettings();
        this._settings.bind('show-in-panel', vitalsMenu.container, 'visible', Gio.SettingsBindFlags.GET);
    }

    disable() {
        Gio.Settings.unbind(vitalsMenu.container, 'visible');
        this._settings = null;
        vitalsMenu.destroy();
        vitalsMenu = null;
    }

    // for other extensions, through Main.extensionManager.lookup('Vitals-Hoeen@rettungsreifen').stateObj; see
    // VitalsMenuButton.watchSensors(). Watchers end with disable(); watch again once the extension is back.
    sensorApiReady() {
        return !!vitalsMenu;
    }

    watchSensors(keys, callback) {
        return vitalsMenu?.watchSensors(keys, callback) ?? 0;
    }

    updateWatch(id, keys) {
        vitalsMenu?.updateWatch(id, keys);
    }

    unwatchSensors(id) {
        vitalsMenu?.unwatchSensors(id);
    }

    readings(keys) {
        return vitalsMenu?.readings(keys) ?? [];
    }

    sensorList() {
        return vitalsMenu?.sensorList() ?? [];
    }

    sensorIcon(type) {
        return vitalsMenu?.sensorIcon(type) ?? null;
    }
}
