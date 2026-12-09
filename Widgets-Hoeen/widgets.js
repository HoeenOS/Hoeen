// The desktop widgets: glass cards in macOS sizes (small 1 × 1 cells, medium 2 × 1, large 2 × 2; see layout.js).
// Each widget builds itself for one size; a new size is a new card.

import Cairo from 'cairo';
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GioUnix from 'gi://GioUnix';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Pango from 'gi://Pango';
import Shell from 'gi://Shell';
import St from 'gi://St';

import {gettext as _} from 'resource:///org/gnome/shell/extensions/extension.js';

import {loadCover} from './cover.js';
import {entryConfig} from './layout.js';
import {NOTE_CHECKED, NOTE_UNCHECKED, parseList} from './models.js';

const ORANGE = [1.0, 0.584, 0.0];
const TIMER_PRESETS = [1, 3, 5, 10, 15, 30];

export function formatDuration(seconds) {
    seconds = Math.max(0, Math.round(seconds));
    const h = Math.floor(seconds / 3600);
    const m = Math.floor(seconds % 3600 / 60);
    const s = seconds % 60;
    const mm = h > 0 ? String(m).padStart(2, '0') : String(m);
    return `${h > 0 ? `${h}:` : ''}${mm}:${String(s).padStart(2, '0')}`;
}

function label(text, styleClass, params = {}) {
    return new St.Label({text, style_class: styleClass, ...params});
}

function ellipsize(...labels) {
    for (const text of labels)
        text.clutter_text.ellipsize = Pango.EllipsizeMode.END;
}

function iconButton(iconName, styleClass, accessibleName, callback) {
    const button = new St.Button({
        style_class: `hoeen-widget-button ${styleClass}`,
        child: new St.Icon({icon_name: iconName}),
        accessible_name: accessibleName,
        can_focus: true,
    });
    button.connect('clicked', callback);
    return button;
}

function vbox(params = {}) {
    return new St.BoxLayout({orientation: Clutter.Orientation.VERTICAL, ...params});
}

function spacer() {
    return new St.Widget({y_expand: true});
}

/* ---------- times, the apps the widgets belong to ---------- */

export const CLOCK_APP = 'io.github.rettungsreifen.Clock.desktop';
export const CALENDAR_APP = 'io.github.rettungsreifen.Calendar.desktop';
export const WEATHER_APP = 'io.github.rettungsreifen.Weather.desktop';
export const REMINDERS_APP = 'io.github.rettungsreifen.Reminders.desktop';
export const NOTES_APP = 'io.github.rettungsreifen.Notes.desktop';
export const VITALS_APP = 'io.github.rettungsreifen.Vitals.desktop';
const WHITE = [1, 1, 1];
const GREEN = [0.188, 0.82, 0.345];
const RED = [1.0, 0.271, 0.227];

let interfaceSettings = null;

// 07:30 or 7:30 AM, as the top bar shows the time
export function formatClock(dt) {
    interfaceSettings ??= new Gio.Settings({schema_id: 'org.gnome.desktop.interface'});
    return interfaceSettings.get_string('clock-format') === '12h' ? dt.format('%l:%M %p').trim() : dt.format('%H:%M');
}

export function formatHM(hour, minute) {
    return formatClock(GLib.DateTime.new_local(2024, 1, 1, hour, minute, 0));
}

// ISO weekdays (1 Monday … 7 Sunday) in the locale's order
function weekDays() {
    const start = Shell.util_get_week_start() || 7;
    return [...Array(7).keys()].map(i => (start - 1 + i) % 7 + 1);
}

function weekdayName(isoDay) {
    // 1 January 2024 was a Monday
    return GLib.DateTime.new_local(2024, 1, isoDay, 0, 0, 0).format('%a');
}

// when an alarm repeats, as Clock Hoeen says it
export function daysText(days = []) {
    const set = new Set(days);
    if (!set.size)
        return '';
    if (set.size === 7)
        return _('Every Day');
    if (set.size === 5 && [1, 2, 3, 4, 5].every(d => set.has(d)))
        return _('Weekdays');
    if (set.size === 2 && set.has(6) && set.has(7))
        return _('Weekends');
    return weekDays().filter(d => set.has(d)).map(weekdayName).join(' ');
}

// "in 7 h 12 min"
function untilText(seconds) {
    const minutes = Math.max(0, Math.ceil(seconds / 60));
    const days = Math.floor(minutes / 1440), hours = Math.floor(minutes % 1440 / 60), rest = minutes % 60;
    const parts = [];
    if (days)
        parts.push(_('%d d').format(days));
    if (hours)
        parts.push(_('%d h').format(hours));
    if (rest || !parts.length)
        parts.push(_('%d min').format(rest));
    return _('in %s').format(parts.join(' '));
}

// a city's hours against here: "Today, +7 h"; short: "+7 h"
function offsetText(tz, now, short = false) {
    const there = now.to_timezone(tz);
    const minutes = Math.round((there.get_utc_offset() - now.get_utc_offset()) / 60e6);
    const dayDiff = there.get_year() * 400 + there.get_day_of_year() - (now.get_year() * 400 + now.get_day_of_year());
    const day = dayDiff === 0 ? _('Today') : dayDiff > 0 ? _('Tomorrow') : _('Yesterday');
    if (minutes === 0)
        return short ? _('Here') : day;
    const h = Math.floor(Math.abs(minutes) / 60), m = Math.abs(minutes) % 60;
    const amount = `${minutes > 0 ? '+' : '−'}${h ? `${h} h` : ''}${h && m ? ' ' : ''}${m ? `${m} min` : ''}`;
    return short ? amount : `${day}, ${amount}`;
}

function cityName(city) {
    if (city)
        return city.name;
    const ident = GLib.TimeZone.new_local().get_identifier() ?? '';
    return ident.includes('/') ? ident.split('/').pop().replaceAll('_', ' ') : _('Local');
}

// Opens the app a widget belongs to (on one of its pages: a desktop action, or with arguments); false when it
// isn't installed
export function openApp(desktopId, {action = null, args = []} = {}) {
    const info = GioUnix.DesktopAppInfo.new(desktopId);
    if (!info)
        return false;
    const context = global.create_app_launch_context(0, -1);
    if (action) {
        info.launch_action(action, context);
    } else if (args.length) {
        const command = [info.get_executable(), ...args].map(arg => GLib.shell_quote(arg)).join(' ');
        Gio.AppInfo.create_from_commandline(command, null, Gio.AppInfoCreateFlags.SUPPORTS_STARTUP_NOTIFICATION)
            .launch([], context);
    } else {
        info.launch([], context);
    }
    return true;
}

// an on/off switch like the iPhone's (the widgets' buttons keep their clicks)
function toggleSwitch(active, accessibleName, callback) {
    const knob = new St.Widget({style_class: 'hoeen-switch-knob', y_align: Clutter.ActorAlign.CENTER});
    const button = new St.Button({
        style_class: 'hoeen-switch',
        toggle_mode: true,
        checked: active,
        child: knob,
        can_focus: true,
        accessible_name: accessibleName,
        y_align: Clutter.ActorAlign.CENTER,
    });
    const sync = () => {
        knob.x_align = button.checked ? Clutter.ActorAlign.END : Clutter.ActorAlign.START;
    };
    sync();
    button.connect('notify::checked', () => {
        sync();
        callback(button.checked);
    });
    return button;
}

function isNight(dt) {
    return dt.get_hour() < 6 || dt.get_hour() >= 18;
}

// an analog face like the iPhone's world clocks: white by day, black by night (Clock Hoeen draws the same)
function drawCityFace(cr, width, height, dt) {
    const night = isNight(dt);
    const radius = Math.min(width, height) / 2 - 1;
    const k = radius / 66;
    const face = night ? [0.11, 0.11, 0.118] : [0.98, 0.98, 0.98];
    const ink = night ? [1, 1, 1] : [0.08, 0.08, 0.09];
    const minute = dt.get_minute() + dt.get_second() / 60;
    const hour = dt.get_hour() % 12 + minute / 60;

    cr.translate(width / 2, height / 2);
    cr.arc(0, 0, radius, 0, 2 * Math.PI);
    cr.setSourceRGBA(...face, 1);
    cr.fillPreserve();
    cr.setLineWidth(Math.max(1, k));
    cr.setSourceRGBA(...ink, night ? 0.25 : 0.12);
    cr.stroke();
    for (let m = 0; m < 60; m += 5) {
        const angle = m * Math.PI / 30;
        cr.setLineWidth(1.6 * k);
        cr.setSourceRGBA(...ink, 0.85);
        cr.moveTo(Math.sin(angle) * radius * 0.84, -Math.cos(angle) * radius * 0.84);
        cr.lineTo(Math.sin(angle) * radius * 0.94, -Math.cos(angle) * radius * 0.94);
        cr.stroke();
    }
    if (radius > 40) {
        cr.selectFontFace('SF Pro Display', Cairo.FontSlant.NORMAL, Cairo.FontWeight.BOLD);
        cr.setFontSize(radius * 0.2);
        cr.setSourceRGBA(...ink, 1);
        for (let n = 1; n <= 12; n++) {
            const angle = n * Math.PI / 6;
            const text = String(n);
            const extents = cr.textExtents(text);
            cr.moveTo(Math.sin(angle) * radius * 0.66 - extents.width / 2 - extents.xBearing,
                -Math.cos(angle) * radius * 0.66 - extents.height / 2 - extents.yBearing);
            cr.showText(text);
        }
    }
    const hand = (angle, length, lineWidth) => {
        cr.setSourceRGBA(...ink, 1);
        cr.setLineWidth(lineWidth * k);
        cr.setLineCap(Cairo.LineCap.ROUND);
        cr.moveTo(-Math.sin(angle) * radius * 0.1, Math.cos(angle) * radius * 0.1);
        cr.lineTo(Math.sin(angle) * radius * length, -Math.cos(angle) * radius * length);
        cr.stroke();
    };
    hand(hour * Math.PI / 6, 0.5, 4.5);
    hand(minute * Math.PI / 30, 0.78, 3.2);
    cr.arc(0, 0, 3.4 * k, 0, 2 * Math.PI);
    cr.setSourceRGBA(...ink, 1);
    cr.fill();
}

// redraws on every full minute, until the widget is gone
function everyMinute(widget, callback) {
    let id = 0;
    const schedule = () => {
        const delay = 60000 - Math.floor(GLib.get_real_time() / 1000) % 60000 + 50;
        id = GLib.timeout_add(GLib.PRIORITY_DEFAULT, delay, () => {
            callback();
            schedule();
            return GLib.SOURCE_REMOVE;
        });
    };
    schedule();
    widget.connect('destroy', () => {
        if (id)
            GLib.source_remove(id);
        id = 0;
    });
}

/* ---------- weather codes (WMO, as Open-Meteo gives them) ---------- */

const WEATHER = [
    [[0], N_('Clear'), 'weather-clear', 'sun'],
    [[1], N_('Mostly Clear'), 'weather-few-clouds', 'sun'],
    [[2], N_('Partly Cloudy'), 'weather-few-clouds', 'cloud'],
    [[3], N_('Cloudy'), 'weather-overcast', 'cloud'],
    [[45, 48], N_('Fog'), 'weather-fog', 'cloud'],
    [[51, 53, 55, 56, 57], N_('Drizzle'), 'weather-showers-scattered', 'rain'],
    [[61, 63, 65, 66, 67], N_('Rain'), 'weather-showers', 'rain'],
    [[71, 73, 75, 77], N_('Snow'), 'weather-snow', 'snow'],
    [[80, 81, 82], N_('Showers'), 'weather-showers-scattered', 'rain'],
    [[85, 86], N_('Snow Showers'), 'weather-snow', 'snow'],
    [[95, 96, 99], N_('Thunderstorm'), 'weather-storm', 'storm'],
];

function N_(text) {
    return text;
}

function weatherInfo(code, day) {
    const [, text, icon, tone] = WEATHER.find(([codes]) => codes.includes(code)) ?? [[], N_('Unknown'), 'weather-severe-alert', 'cloud'];
    const night = !day && (icon === 'weather-clear' || icon === 'weather-few-clouds');
    return {
        text: _(text),
        icon: `${icon}${night ? '-night' : ''}-symbolic`,
        tone: night ? 'moon' : tone,
    };
}

function degrees(value) {
    return `${Math.round(value)}°`;
}

/* ---------- the card ---------- */

export const WidgetCard = GObject.registerClass({
    GTypeName: 'HoeenWidgetsCard',
}, class WidgetCard extends St.Widget {
    _init(type, size, id = type) {
        super._init({
            style_class: `hoeen-widget hoeen-widget-${size} hoeen-widget-${type}`,
            reactive: true,
            layout_manager: new Clutter.BinLayout(),
        });
        this.widgetId = id;
        this.widgetType = type;
        this.widgetSize = size;
        // the entry's settings it shows other than the size (entryConfig(); only a Vitals widget has some)
        this.config = '';
        // where on the desktop it is: {grid, col, row}
        this.spot = null;
        // while editing: the remove button and the resize handle around it (desktop.js)
        this.editFrame = null;
        this.resizeHandle = null;
        this._editCover = null;
        // not vfunc_destroy(): Clutter runs that a second time when the object is freed, inside the garbage collector
        this.connect('destroy', () => this._onDestroy());
    }

    _onDestroy() {
    }

    // other settings of the entry than the size, taken on without a new card
    applyConfig(_entry) {
    }

    // a click on it (not on one of its buttons, not while editing): its app, like on macOS
    activate(_x, _y) {
    }

    // while editing the content can't be used: a cover over it takes the presses, for moving the widget
    setEditing(editing) {
        this._editCover?.destroy();
        this._editCover = null;
        if (editing) {
            this._editCover = new St.Widget({reactive: true, x_expand: true, y_expand: true});
            this.add_child(this._editCover);
        }
    }
});

/* ---------- weather ---------- */

export const WeatherWidget = GObject.registerClass({
    GTypeName: 'HoeenWidgetsWeatherWidget',
}, class WeatherWidget extends WidgetCard {
    // its place in Weather Hoeen (the app, else the place's settings)
    activate() {
        const place = this._weather.location;
        const args = place ? ['--name', place.name ?? '', '--latitude', String(place.latitude), '--longitude',
            String(place.longitude)] : [];
        if (!openApp(WEATHER_APP, {args}) && !place)
            this._openPreferences?.();
    }

    _init(models, size, openPreferences) {
        super._init('weather', size);
        this._weather = models.weather;
        this._openPreferences = openPreferences;
        this._openPreferences = openPreferences;

        this._stack = new St.Widget({layout_manager: new Clutter.BinLayout(), x_expand: true, y_expand: true});
        this.add_child(this._stack);

        this._place = label('', 'hoeen-weather-place-name');
        const place = new St.BoxLayout({style_class: 'hoeen-weather-place'});
        place.add_child(this._place);
        place.add_child(new St.Icon({icon_name: 'find-location-symbolic', style_class: 'hoeen-weather-place-icon'}));
        this._temperature = label('', 'hoeen-weather-temperature');
        this._icon = new St.Icon({style_class: 'hoeen-weather-icon'});
        this._condition = label('', 'hoeen-weather-condition');
        this._range = label('', 'hoeen-weather-range');
        ellipsize(this._place, this._condition);

        this._content = vbox({x_expand: true, y_expand: true});
        if (size === 'small') {
            // like macOS: the place and temperature on top, the sky at the bottom
            this._icon.x_align = Clutter.ActorAlign.START;
            this._content.add_child(place);
            this._content.add_child(this._temperature);
            this._content.add_child(spacer());
            this._content.add_child(this._icon);
            this._content.add_child(this._condition);
            this._content.add_child(this._range);
        } else {
            const top = new St.BoxLayout({x_expand: true});
            const left = vbox({x_expand: true});
            left.add_child(place);
            left.add_child(this._temperature);
            const right = vbox({x_align: Clutter.ActorAlign.END});
            for (const actor of [this._icon, this._condition, this._range]) {
                actor.x_align = Clutter.ActorAlign.END;
                right.add_child(actor);
            }
            top.add_child(left);
            top.add_child(right);

            this._hours = new St.BoxLayout({style_class: 'hoeen-weather-hours', x_expand: true});
            this._hours.layout_manager.homogeneous = true;
            this._content.add_child(top);
            if (size === 'large') {
                this._content.add_child(this._hours);
                this._content.add_child(new St.Widget({style_class: 'hoeen-weather-separator', x_expand: true}));
                this._days = vbox({style_class: 'hoeen-weather-days', x_expand: true, y_expand: true});
                this._content.add_child(this._days);
            } else {
                this._content.add_child(spacer());
                this._content.add_child(this._hours);
            }
        }
        this._stack.add_child(this._content);

        // no place chosen yet, or no connection
        this._message = vbox({style_class: 'hoeen-widget-message', x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER});
        this._messageIcon = new St.Icon({icon_name: 'weather-few-clouds-symbolic', style_class: 'hoeen-widget-message-icon'});
        this._messageText = label('', 'hoeen-widget-message-text', {x_align: Clutter.ActorAlign.CENTER});
        this._messageText.clutter_text.line_wrap = true;
        this._messageButton = new St.Button({style_class: 'hoeen-widget-pill', x_align: Clutter.ActorAlign.CENTER, can_focus: true});
        this._messageButton.connect('clicked', () => {
            if (this._weather.location)
                this._weather.refresh();
            else
                this._openPreferences();
        });
        this._message.add_child(this._messageIcon);
        this._message.add_child(this._messageText);
        this._message.add_child(this._messageButton);
        this._stack.add_child(this._message);

        this._weather.connectObject('changed', () => this._update(), this);
        this._update();
    }

    _update() {
        const data = this._weather.data;
        this._content.visible = !!data;
        this._message.visible = !data;

        if (!data) {
            const noLocation = !this._weather.location;
            this._messageText.text = noLocation ? _('Choose a place for the weather') : _('Weather unavailable');
            this._messageButton.label = noLocation ? _('Choose…') : _('Try Again');
            return;
        }

        const now = weatherInfo(data.code, data.day);
        this._place.text = data.name;
        this._temperature.text = degrees(data.temperature);
        this._icon.icon_name = now.icon;
        this._icon.style_class = `hoeen-weather-icon hoeen-tone-${now.tone}`;
        this._condition.text = now.text;
        this._range.text = _('H:%s L:%s').format(degrees(data.high), degrees(data.low));

        if (this._hours) {
            this._hours.destroy_all_children();
            data.forecast.forEach((hour, i) => {
                const info = weatherInfo(hour.code, hour.day);
                const column = vbox({style_class: 'hoeen-weather-hour', x_expand: true});
                column.add_child(label(i === 0 ? _('Now') : String(hour.hour), 'hoeen-weather-hour-time', {x_align: Clutter.ActorAlign.CENTER}));
                column.add_child(new St.Icon({icon_name: info.icon, style_class: `hoeen-weather-hour-icon hoeen-tone-${info.tone}`,
                    x_align: Clutter.ActorAlign.CENTER}));
                column.add_child(label(degrees(hour.temperature), 'hoeen-weather-hour-temperature', {x_align: Clutter.ActorAlign.CENTER}));
                this._hours.add_child(column);
            });
        }

        if (this._days)
            this._updateDays(data.days);
    }

    // the next days, each with a bar from its low to its high within the week's range, like macOS
    _updateDays(days) {
        this._days.destroy_all_children();
        const shown = days.slice(0, 5);
        if (!shown.length)
            return;
        const min = Math.min(...shown.map(day => day.low));
        const max = Math.max(...shown.map(day => day.high));
        shown.forEach((day, i) => {
            const info = weatherInfo(day.code, true);
            const row = new St.BoxLayout({style_class: 'hoeen-weather-day', x_expand: true, y_expand: true});
            const [year, month, dayOfMonth] = day.date.split('-').map(Number);
            const date = GLib.DateTime.new_local(year, month, dayOfMonth, 12, 0, 0);
            row.add_child(label(i === 0 ? _('Today') : date.format('%a'), 'hoeen-weather-day-name', {y_align: Clutter.ActorAlign.CENTER}));
            row.add_child(new St.Icon({icon_name: info.icon, style_class: `hoeen-weather-day-icon hoeen-tone-${info.tone}`,
                y_align: Clutter.ActorAlign.CENTER}));
            row.add_child(label(degrees(day.low), 'hoeen-weather-day-low', {y_align: Clutter.ActorAlign.CENTER}));
            const bar = new St.DrawingArea({style_class: 'hoeen-weather-day-bar', x_expand: true, y_align: Clutter.ActorAlign.CENTER});
            bar.connect('repaint', area => this._drawRange(area, day, min, max));
            row.add_child(bar);
            row.add_child(label(degrees(day.high), 'hoeen-weather-day-high', {y_align: Clutter.ActorAlign.CENTER}));
            this._days.add_child(row);
        });
    }

    _drawRange(area, day, min, max) {
        const cr = area.get_context();
        const [width, height] = area.get_surface_size();
        const radius = height / 2;
        const span = Math.max(1, max - min);
        const pill = (x0, x1) => {
            cr.newSubPath();
            cr.arc(x0 + radius, radius, radius, Math.PI / 2, Math.PI * 1.5);
            cr.arc(x1 - radius, radius, radius, -Math.PI / 2, Math.PI / 2);
            cr.closePath();
        };
        pill(0, width);
        cr.setSourceRGBA(1, 1, 1, 0.15);
        cr.fill();

        // cold blue to warm orange over the week's range
        const start = (day.low - min) / span * width;
        const end = Math.min(width, Math.max(start + height, (day.high - min) / span * width));
        const gradient = new Cairo.LinearGradient(0, 0, width, 0);
        gradient.addColorStopRGBA(0, 0.39, 0.82, 1, 1);
        gradient.addColorStopRGBA(0.5, 0.2, 0.84, 0.29, 1);
        gradient.addColorStopRGBA(1, 1, 0.62, 0.04, 1);
        pill(Math.min(start, width - height), end);
        cr.setSource(gradient);
        cr.fill();
        cr.$dispose();
    }

    _onDestroy() {
        this._weather?.disconnectObject(this);
        this._weather = null;
    }
});

/* ---------- analog clock ---------- */

export const ClockWidget = GObject.registerClass({
    GTypeName: 'HoeenWidgetsClockWidget',
}, class ClockWidget extends WidgetCard {
    _init(models, size) {
        super._init('clock', size);
        this._face = new St.DrawingArea({x_expand: true, y_expand: true, style_class: 'hoeen-clock-face'});
        this._face.connect('repaint', area => this._draw(area));
        this.add_child(this._face);

        // one redraw a second, on the second
        this._tickId = 0;
        this._schedule();
    }

    activate() {
        openApp(CLOCK_APP, {action: 'world'});
    }

    _schedule() {
        const delay = 1000 - Math.floor(GLib.get_real_time() / 1000) % 1000;
        this._tickId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, delay, () => {
            this._face.queue_repaint();
            this._schedule();
            return GLib.SOURCE_REMOVE;
        });
    }

    _draw(area) {
        const cr = area.get_context();
        const [width, height] = area.get_surface_size();
        const radius = Math.min(width, height) / 2 - 2;
        // the small clock's proportions, at any size
        const k = radius / 66;
        const now = GLib.DateTime.new_now_local();
        const seconds = now.get_second();
        const minutes = now.get_minute() + seconds / 60;
        const hours = now.get_hour() % 12 + minutes / 60;

        cr.translate(width / 2, height / 2);

        // face
        cr.arc(0, 0, radius, 0, 2 * Math.PI);
        cr.setSourceRGBA(1, 1, 1, 0.08);
        cr.fill();

        // numbers
        cr.selectFontFace('SF Pro Display', Cairo.FontSlant.NORMAL, Cairo.FontWeight.BOLD);
        cr.setFontSize(radius * 0.2);
        for (let n = 1; n <= 12; n++) {
            const angle = n * Math.PI / 6;
            const text = String(n);
            const extents = cr.textExtents(text);
            cr.setSourceRGBA(1, 1, 1, 0.9);
            cr.moveTo(Math.sin(angle) * radius * 0.78 - extents.width / 2 - extents.xBearing,
                -Math.cos(angle) * radius * 0.78 - extents.height / 2 - extents.yBearing);
            cr.showText(text);
        }

        // minute marks
        cr.setLineWidth(k);
        cr.setSourceRGBA(1, 1, 1, 0.3);
        for (let m = 0; m < 60; m++) {
            if (m % 5 === 0)
                continue;
            const angle = m * Math.PI / 30;
            cr.moveTo(Math.sin(angle) * radius * 0.93, -Math.cos(angle) * radius * 0.93);
            cr.lineTo(Math.sin(angle) * radius * 0.97, -Math.cos(angle) * radius * 0.97);
            cr.stroke();
        }

        const hand = (angle, length, lineWidth, rgba) => {
            cr.setSourceRGBA(...rgba);
            cr.setLineWidth(lineWidth * k);
            cr.setLineCap(Cairo.LineCap.ROUND);
            cr.moveTo(-Math.sin(angle) * radius * 0.12, Math.cos(angle) * radius * 0.12);
            cr.lineTo(Math.sin(angle) * radius * length, -Math.cos(angle) * radius * length);
            cr.stroke();
        };
        hand(hours * Math.PI / 6, 0.5, 4.5, [1, 1, 1, 1]);
        hand(minutes * Math.PI / 30, 0.75, 3.5, [1, 1, 1, 1]);
        hand(seconds * Math.PI / 30, 0.85, 1.4, [...ORANGE, 1]);

        cr.arc(0, 0, 3.5 * k, 0, 2 * Math.PI);
        cr.setSourceRGBA(...ORANGE, 1);
        cr.fill();
        cr.arc(0, 0, 1.4 * k, 0, 2 * Math.PI);
        cr.setSourceRGBA(0.11, 0.11, 0.12, 1);
        cr.fill();
        cr.$dispose();
    }

    _onDestroy() {
        if (this._tickId) {
            GLib.Source.remove(this._tickId);
            this._tickId = 0;
        }
    }
});

/* ---------- calendar (Calendar Hoeen) ---------- */

const UPCOMING = {small: 0, medium: 2, large: 3};

function eventTime(event) {
    if (event.allDay)
        return _('All day');
    return formatClock(GLib.DateTime.new_from_unix_local(event.start));
}

function eventDay(event, today) {
    const day = GLib.DateTime.new_from_unix_local(event.start);
    const days = Math.round((GLib.DateTime.new_local(day.get_year(), day.get_month(), day.get_day_of_month(), 0, 0, 0)
        .to_unix() - today.to_unix()) / 86400);
    if (days <= 0)
        return '';
    return days === 1 ? _('Tomorrow') : day.format('%a %-d');
}

// The month with today in red; medium also today and what comes next (from Calendar Hoeen), large the month with a
// dot under days with events and the next events below. A click on a day opens it in Calendar Hoeen.
export const CalendarWidget = GObject.registerClass({
    GTypeName: 'HoeenWidgetsCalendarWidget',
}, class CalendarWidget extends WidgetCard {
    _init(models, size) {
        super._init('calendar', size);
        this._large = size === 'large';
        this._events = models.calendarEvents;
        this._cells = [];
        this._grid = new St.Widget({
            style_class: 'hoeen-calendar-grid',
            layout_manager: new Clutter.GridLayout({column_homogeneous: true, row_homogeneous: true}),
            x_expand: true,
            y_expand: !this._large,
        });
        this._upcoming = null;

        if (size === 'medium') {
            // today and what comes next on the left, the month on the right
            const box = new St.BoxLayout({style_class: 'hoeen-calendar-medium', x_expand: true, y_expand: true});
            const today = vbox({style_class: 'hoeen-calendar-today-box'});
            this._weekday = label('', 'hoeen-calendar-weekday-name');
            this._day = label('', 'hoeen-calendar-big-day');
            today.add_child(this._weekday);
            today.add_child(this._day);
            this._upcoming = vbox({style_class: 'hoeen-calendar-upcoming', y_expand: true});
            today.add_child(this._upcoming);
            const month = vbox({x_expand: true});
            this._month = label('', 'hoeen-calendar-month');
            month.add_child(this._month);
            month.add_child(this._grid);
            box.add_child(today);
            box.add_child(month);
            this.add_child(box);
        } else {
            const box = vbox({x_expand: true, y_expand: true});
            const header = new St.BoxLayout({style_class: 'hoeen-calendar-header'});
            this._month = label('', 'hoeen-calendar-month', {x_expand: !this._large});
            header.add_child(this._month);
            if (this._large) {
                this._year = label('', 'hoeen-calendar-year');
                header.add_child(this._year);
            }
            box.add_child(header);
            box.add_child(this._grid);
            if (this._large) {
                this._upcoming = vbox({style_class: 'hoeen-calendar-upcoming hoeen-calendar-upcoming-large', y_expand: true});
                box.add_child(this._upcoming);
            }
            this.add_child(box);
        }

        this._dayId = 0;
        this._events?.acquire();
        this._events?.connectObject('changed', () => this._update(), this);
        this._update();
    }

    // a day: that day in the Calendar, elsewhere: today
    activate(x, y) {
        for (const {cell, date} of this._cells) {
            const [ok, cx, cy] = cell.transform_stage_point(x, y);
            if (ok && cx >= 0 && cy >= 0 && cx < cell.width && cy < cell.height) {
                openApp(CALENDAR_APP, {args: ['--date', date.format('%Y-%m-%d'), '--view', 'day']});
                return;
            }
        }
        openApp(CALENDAR_APP, {args: ['--date', GLib.DateTime.new_now_local().format('%Y-%m-%d')]});
    }

    _update() {
        const today = GLib.DateTime.new_now_local();
        const layout = this._grid.layout_manager;
        const weekStart = Shell.util_get_week_start();
        const first = GLib.DateTime.new_local(today.get_year(), today.get_month(), 1, 0, 0, 0);
        const offset = (first.get_day_of_week() % 7 - weekStart + 7) % 7;
        const days = GLib.Date.get_days_in_month(today.get_month(), today.get_year());

        this._month.text = this._large ? today.format('%B') : today.format('%B').toUpperCase();
        if (this._year)
            this._year.text = today.format('%Y');
        if (this._weekday) {
            this._weekday.text = today.format('%A').toUpperCase();
            this._day.text = String(today.get_day_of_month());
        }
        this._grid.destroy_all_children();
        this._cells = [];

        // weekday letters, starting with the locale's first day
        for (let i = 0; i < 7; i++) {
            // 7 January 2024 was a Sunday
            const weekday = GLib.DateTime.new_local(2024, 1, 7 + (weekStart + i) % 7, 0, 0, 0);
            const name = this._large ? weekday.format('%a') : weekday.format('%a').slice(0, 1).toUpperCase();
            layout.attach(label(name, 'hoeen-calendar-weekday', {x_align: Clutter.ActorAlign.CENTER}), i, 0, 1, 1);
        }

        for (let d = 1; d <= days; d++) {
            const cell = offset + d - 1;
            const date = first.add_days(d - 1);
            const isToday = d === today.get_day_of_month();
            const weekend = [0, 6].includes((weekStart + cell) % 7);
            const style = ['hoeen-calendar-day', isToday && 'hoeen-calendar-today', weekend && !isToday && 'hoeen-calendar-weekend']
                .filter(Boolean).join(' ');
            const box = vbox({style_class: 'hoeen-calendar-cell', x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER});
            box.add_child(label(String(d), style, {x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER}));
            // the large one has room for a dot under days with events (the others don't, as on macOS)
            if (this._large) {
                const dot = new St.Widget({style_class: 'hoeen-calendar-dot', x_align: Clutter.ActorAlign.CENTER});
                dot.opacity = this._events?.hasEvents(date) ? 255 : 0;
                box.add_child(dot);
            }
            layout.attach(box, cell % 7, 1 + Math.floor(cell / 7), 1, 1);
            this._cells.push({cell: box, date});
        }

        if (this._upcoming)
            this._showUpcoming(today);

        // again just after midnight
        const tomorrow = GLib.DateTime.new_local(today.get_year(), today.get_month(), today.get_day_of_month(), 0, 0, 1).add_days(1);
        const seconds = Math.max(1, Math.ceil(tomorrow.to_unix() - today.to_unix()));
        if (this._dayId)
            GLib.Source.remove(this._dayId);
        this._dayId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, seconds, () => {
            this._dayId = 0;
            this._update();
            return GLib.SOURCE_REMOVE;
        });
    }

    // what comes next: a bar in the calendar's color, the title, when
    _showUpcoming(now) {
        this._upcoming.destroy_all_children();
        const today = GLib.DateTime.new_local(now.get_year(), now.get_month(), now.get_day_of_month(), 0, 0, 0);
        const events = this._events?.upcoming(UPCOMING[this.widgetSize]) ?? [];
        if (!events.length) {
            const text = !this._events?.available ? _('Events come from Calendar Hoeen') : _('No more events');
            const none = label(text, 'hoeen-calendar-no-events');
            none.clutter_text.line_wrap = true;
            this._upcoming.add_child(none);
            return;
        }
        for (const event of events) {
            const row = new St.BoxLayout({style_class: 'hoeen-calendar-event', x_expand: true});
            const bar = new St.Widget({style_class: 'hoeen-calendar-event-bar', y_expand: true});
            bar.set_style(`background-color: ${/^#[0-9a-f]{3,8}$/i.test(event.color) ? event.color : '#62a0ea'};`);
            row.add_child(bar);
            const text = vbox({x_expand: true, y_align: Clutter.ActorAlign.CENTER});
            const title = label(event.summary, 'hoeen-calendar-event-title');
            const day = eventDay(event, today);
            const when = label(day ? `${day}, ${eventTime(event)}` : eventTime(event), 'hoeen-calendar-event-time');
            ellipsize(title, when);
            text.add_child(title);
            text.add_child(when);
            row.add_child(text);
            this._upcoming.add_child(row);
        }
    }

    _onDestroy() {
        if (this._dayId) {
            GLib.Source.remove(this._dayId);
            this._dayId = 0;
        }
        this._events?.disconnectObject(this);
        this._events?.release();
        this._events = null;
    }
});

/* ---------- timer ---------- */

export const TimerWidget = GObject.registerClass({
    GTypeName: 'HoeenWidgetsTimerWidget',
}, class TimerWidget extends WidgetCard {
    _init(models, size) {
        super._init('timer', size);
        this._timer = models.timer;

        const ringBin = new St.Widget({layout_manager: new Clutter.BinLayout(), x_expand: size === 'small', y_expand: true});
        this._ring = new St.DrawingArea({style_class: 'hoeen-timer-ring', x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER});
        this._ring.connect('repaint', area => this._draw(area));
        this._time = label('', 'hoeen-timer-time', {x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER});
        ringBin.add_child(this._ring);
        ringBin.add_child(this._time);

        // scrolling on the ring sets the time, a minute per step
        ringBin.reactive = true;
        ringBin.connect('scroll-event', (_actor, event) => {
            const direction = event.get_scroll_direction();
            if (direction === Clutter.ScrollDirection.UP)
                this._timer.adjust(60);
            else if (direction === Clutter.ScrollDirection.DOWN)
                this._timer.adjust(-60);
            return Clutter.EVENT_STOP;
        });

        const buttons = new St.BoxLayout({style_class: 'hoeen-timer-buttons', x_align: Clutter.ActorAlign.CENTER});
        this._left = iconButton('list-remove-symbolic', '', _('Less Time'), () => this._leftClicked());
        this._main = iconButton('media-playback-start-symbolic', 'hoeen-widget-button-primary', _('Start'), () => this._mainClicked());
        this._right = iconButton('list-add-symbolic', '', _('More Time'), () => this._timer.adjust(60));
        buttons.add_child(this._left);
        buttons.add_child(this._main);
        buttons.add_child(this._right);

        if (size === 'medium') {
            // the ring on the left; on the right the usual lengths, one click each, and the buttons
            const box = new St.BoxLayout({style_class: 'hoeen-timer-medium', x_expand: true, y_expand: true});
            const right = vbox({style_class: 'hoeen-timer-side', x_expand: true, y_align: Clutter.ActorAlign.CENTER});
            const presets = new St.Widget({
                style_class: 'hoeen-timer-presets',
                layout_manager: new Clutter.GridLayout({column_homogeneous: true, row_spacing: 6, column_spacing: 6}),
                x_expand: true,
            });
            TIMER_PRESETS.forEach((minutes, i) => {
                const preset = new St.Button({
                    style_class: 'hoeen-widget-pill hoeen-timer-preset',
                    label: _('%d min').format(minutes),
                    can_focus: true,
                    x_expand: true,
                });
                preset.connect('clicked', () => this._timer.startWith(minutes * 60));
                presets.layout_manager.attach(preset, i % 3, Math.floor(i / 3), 1, 1);
            });
            right.add_child(presets);
            right.add_child(buttons);
            box.add_child(ringBin);
            box.add_child(right);
            this.add_child(box);
        } else {
            const box = vbox({x_expand: true, y_expand: true});
            box.add_child(ringBin);
            box.add_child(buttons);
            this.add_child(box);
        }

        this._timer.connectObject('changed', () => this._update(), this);
        this._update();
    }

    activate() {
        openApp(CLOCK_APP, {action: 'timer'});
    }

    _leftClicked() {
        if (this._timer.state === 'idle')
            this._timer.adjust(-60);
        else
            this._timer.reset();
    }

    _mainClicked() {
        switch (this._timer.state) {
        case 'running':
            this._timer.pause();
            break;
        case 'finished':
            this._timer.reset();
            break;
        default:
            this._timer.start();
        }
    }

    _update() {
        const state = this._timer.state;
        this._time.text = state === 'finished' ? _('Done') : formatDuration(this._timer.remaining);
        this._main.child.icon_name = state === 'running' ? 'media-playback-pause-symbolic'
            : state === 'finished' ? 'object-select-symbolic' : 'media-playback-start-symbolic';
        this._main.accessible_name = state === 'running' ? _('Pause') : state === 'finished' ? _('Done') : _('Start');
        this._left.child.icon_name = state === 'idle' ? 'list-remove-symbolic' : 'edit-undo-symbolic';
        this._left.accessible_name = state === 'idle' ? _('Less Time') : _('Reset');
        this._ring.queue_repaint();
    }

    _draw(area) {
        const cr = area.get_context();
        const [width, height] = area.get_surface_size();
        const lineWidth = Math.max(7, Math.min(width, height) / 13);
        const radius = Math.min(width, height) / 2 - lineWidth / 2 - 1;
        const progress = this._timer.state === 'idle' ? 1 : this._timer.progress;

        cr.translate(width / 2, height / 2);
        cr.setLineWidth(lineWidth);
        cr.setLineCap(Cairo.LineCap.ROUND);
        cr.arc(0, 0, radius, 0, 2 * Math.PI);
        cr.setSourceRGBA(...ORANGE, 0.22);
        cr.stroke();
        if (progress > 0) {
            cr.arc(0, 0, radius, -Math.PI / 2, -Math.PI / 2 + progress * 2 * Math.PI);
            cr.setSourceRGBA(...ORANGE, 1);
            cr.stroke();
        }
        cr.$dispose();
    }

    _onDestroy() {
        this._timer?.disconnectObject(this);
        this._timer = null;
    }
});

/* ---------- alarms (Clock Hoeen) ---------- */

const ALARM_ROWS = {small: 0, medium: 3, large: 6};

// Clock Hoeen's alarms: small the next one big, medium and large a list, each with its switch; a click opens Clock's
// alarms
export const AlarmsWidget = GObject.registerClass({
    GTypeName: 'HoeenWidgetsAlarmsWidget',
}, class AlarmsWidget extends WidgetCard {
    _init(models, size) {
        super._init('alarms', size);
        this._alarms = models.alarms;
        this._stack = new St.Widget({layout_manager: new Clutter.BinLayout(), x_expand: true, y_expand: true});
        this.add_child(this._stack);
        this._content = null;
        if (!this._alarms) {
            this._stack.add_child(this._message(_('Install Clock Hoeen for alarms'), null));
            return;
        }
        // not right away: a switch that changed an alarm would be rebuilt while it still tells about it
        this._alarms.connectObject('changed', () => this._queueUpdate(), this);
        // "in 7 h 12 min"
        everyMinute(this, () => this._update());
        this._updateId = 0;
        this._update();
    }

    _queueUpdate() {
        this._updateId ||= GLib.idle_add(GLib.PRIORITY_DEFAULT, () => {
            this._updateId = 0;
            this._update();
            return GLib.SOURCE_REMOVE;
        });
    }

    activate() {
        openApp(CLOCK_APP, {action: 'alarms'});
    }

    _message(text, buttonLabel) {
        const box = vbox({style_class: 'hoeen-widget-message', x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER});
        box.add_child(new St.Icon({icon_name: 'alarm-symbolic', style_class: 'hoeen-widget-message-icon', x_align: Clutter.ActorAlign.CENTER}));
        const text_ = label(text, 'hoeen-widget-message-text', {x_align: Clutter.ActorAlign.CENTER});
        text_.clutter_text.line_wrap = true;
        box.add_child(text_);
        if (buttonLabel) {
            const button = new St.Button({style_class: 'hoeen-widget-pill', label: buttonLabel, x_align: Clutter.ActorAlign.CENTER, can_focus: true});
            button.connect('clicked', () => this.activate());
            box.add_child(button);
        }
        return box;
    }

    _header(text) {
        const header = new St.BoxLayout({style_class: 'hoeen-alarms-header'});
        header.add_child(new St.Icon({icon_name: 'alarm-symbolic', style_class: 'hoeen-alarms-header-icon', y_align: Clutter.ActorAlign.CENTER}));
        header.add_child(label(text, 'hoeen-alarms-header-text', {y_align: Clutter.ActorAlign.CENTER}));
        return header;
    }

    _update() {
        this._content?.destroy();
        const alarms = this._alarms.sorted;
        const next = this._alarms.next();
        if (!alarms.length) {
            this._content = this._message(_('No Alarms'), _('Add Alarm'));
        } else if (this.widgetSize === 'small') {
            this._content = this._small(next ?? {alarm: alarms[0], time: null});
        } else {
            this._content = this._list(alarms, next);
        }
        this._stack.add_child(this._content);
    }

    _what(alarm) {
        return [alarm.label || _('Alarm'), daysText(alarm.days)].filter(Boolean).join(', ');
    }

    _small({alarm, time}) {
        const box = vbox({style_class: 'hoeen-alarms-small', x_expand: true, y_expand: true});
        box.add_child(this._header(time ? _('NEXT ALARM') : _('ALARM')));
        box.add_child(spacer());
        const timeLabel = label(formatHM(alarm.hour, alarm.minute), `hoeen-alarms-big-time${alarm.enabled ? '' : ' hoeen-alarms-off'}`);
        box.add_child(timeLabel);
        const what = label(this._what(alarm), 'hoeen-alarms-what');
        ellipsize(what);
        box.add_child(what);
        const bottom = new St.BoxLayout({style_class: 'hoeen-alarms-bottom'});
        bottom.add_child(label(time ? untilText(time - GLib.DateTime.new_now_local().to_unix()) : _('Off'),
            'hoeen-alarms-until', {x_expand: true, y_align: Clutter.ActorAlign.CENTER}));
        bottom.add_child(toggleSwitch(alarm.enabled, _('On'), on => this._alarms.setEnabled(alarm.id, on)));
        box.add_child(bottom);
        return box;
    }

    _list(alarms, next) {
        const box = vbox({style_class: `hoeen-alarms-list hoeen-alarms-list-${this.widgetSize}`, x_expand: true, y_expand: true});
        const header = this._header(_('ALARMS'));
        if (next) {
            const until = label(untilText(next.time - GLib.DateTime.new_now_local().to_unix()), 'hoeen-alarms-until',
                {x_expand: true, x_align: Clutter.ActorAlign.END, y_align: Clutter.ActorAlign.CENTER});
            header.add_child(until);
        }
        box.add_child(header);
        // the one that rings next first, then by time
        const ordered = next ? [next.alarm, ...alarms.filter(a => a.id !== next.alarm.id)] : alarms;
        for (const alarm of ordered.slice(0, ALARM_ROWS[this.widgetSize])) {
            const row = new St.BoxLayout({style_class: 'hoeen-alarms-row', x_expand: true});
            const off = alarm.enabled ? '' : ' hoeen-alarms-off';
            row.add_child(label(formatHM(alarm.hour, alarm.minute), `hoeen-alarms-time${off}`, {y_align: Clutter.ActorAlign.CENTER}));
            const what = label(this._what(alarm), `hoeen-alarms-what${off}`, {x_expand: true, y_align: Clutter.ActorAlign.CENTER});
            ellipsize(what);
            row.add_child(what);
            row.add_child(toggleSwitch(alarm.enabled, this._what(alarm), on => this._alarms.setEnabled(alarm.id, on)));
            box.add_child(row);
        }
        return box;
    }

    _onDestroy() {
        if (this._updateId)
            GLib.source_remove(this._updateId);
        this._updateId = 0;
        this._alarms?.disconnectObject(this);
        this._alarms = null;
    }
});

/* ---------- world clock (Clock Hoeen) ---------- */

const WORLD_CLOCKS = {small: 1, medium: 4, large: 6};

// Clock Hoeen's world clocks: small the first city, medium four faces in a row, large a list with the time; without
// cities, the time here. A click opens Clock's world clocks.
export const WorldClockWidget = GObject.registerClass({
    GTypeName: 'HoeenWidgetsWorldClockWidget',
}, class WorldClockWidget extends WidgetCard {
    _init(models, size) {
        super._init('worldclock', size);
        this._clock = models.clock;
        this._faces = [];
        this._labels = [];
        this._stack = new St.Widget({layout_manager: new Clutter.BinLayout(), x_expand: true, y_expand: true});
        this.add_child(this._stack);
        this._content = null;
        this._clock?.connectObject('changed::world-clocks', () => this._build(), this);
        everyMinute(this, () => this._tick());
        this._build();
    }

    activate() {
        openApp(CLOCK_APP, {action: 'world'});
    }

    _cities() {
        const cities = this._clock ? parseList(this._clock, 'world-clocks') : [];
        const valid = cities.filter(city => {
            try {
                return city.tz && GLib.TimeZone.new_identifier(city.tz);
            } catch (e) {
                return false;
            }
        });
        return (valid.length ? valid : [null]).slice(0, WORLD_CLOCKS[this.widgetSize]);
    }

    _tz(city) {
        return city ? GLib.TimeZone.new_identifier(city.tz) : GLib.TimeZone.new_local();
    }

    _face(city, styleClass) {
        const tz = this._tz(city);
        const area = new St.DrawingArea({style_class: styleClass, x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER});
        area.connect('repaint', () => {
            const cr = area.get_context();
            const [width, height] = area.get_surface_size();
            drawCityFace(cr, width, height, GLib.DateTime.new_now(tz));
            cr.$dispose();
        });
        this._faces.push(area);
        return area;
    }

    _build() {
        this._content?.destroy();
        this._faces = [];
        this._labels = [];
        const cities = this._cities();
        const now = GLib.DateTime.new_now_local();
        if (this.widgetSize === 'large') {
            const list = vbox({style_class: 'hoeen-world-list', x_expand: true, y_expand: true});
            for (const city of cities) {
                const row = new St.BoxLayout({style_class: 'hoeen-world-row', x_expand: true});
                row.add_child(this._face(city, 'hoeen-world-face-row'));
                const text = vbox({x_expand: true, y_align: Clutter.ActorAlign.CENTER});
                const name = label(cityName(city), 'hoeen-world-name');
                ellipsize(name);
                text.add_child(name);
                const offset = label('', 'hoeen-world-offset');
                text.add_child(offset);
                row.add_child(text);
                const time = label('', 'hoeen-world-time', {y_align: Clutter.ActorAlign.CENTER});
                row.add_child(time);
                this._labels.push({city, offset, time});
                list.add_child(row);
            }
            this._content = list;
        } else {
            const grid = new St.Widget({
                style_class: `hoeen-world-grid hoeen-world-${this.widgetSize}`,
                layout_manager: new Clutter.GridLayout({column_homogeneous: true}),
                x_expand: true,
                y_expand: true,
            });
            cities.forEach((city, i) => {
                const cell = vbox({style_class: 'hoeen-world-cell', x_expand: true, y_expand: true, y_align: Clutter.ActorAlign.CENTER});
                cell.add_child(this._face(city, 'hoeen-world-face'));
                const name = label(cityName(city), 'hoeen-world-name', {x_align: Clutter.ActorAlign.CENTER});
                ellipsize(name);
                cell.add_child(name);
                const offset = label('', 'hoeen-world-offset', {x_align: Clutter.ActorAlign.CENTER});
                cell.add_child(offset);
                this._labels.push({city, offset, time: null});
                grid.layout_manager.attach(cell, i, 0, 1, 1);
            });
            this._content = grid;
        }
        this._stack.add_child(this._content);
        this._tick(now);
    }

    _tick(now = GLib.DateTime.new_now_local()) {
        const short = this.widgetSize === 'medium';
        for (const {city, offset, time} of this._labels) {
            const tz = this._tz(city);
            offset.text = city ? offsetText(tz, now, short) : _('Local time');
            if (time)
                time.text = formatClock(now.to_timezone(tz));
        }
        this._faces.forEach(face => face.queue_repaint());
    }

    _onDestroy() {
        this._clock?.disconnectObject(this);
        this._clock = null;
    }
});

/* ---------- music ---------- */

export const MusicWidget = GObject.registerClass({
    GTypeName: 'HoeenWidgetsMusicWidget',
}, class MusicWidget extends WidgetCard {
    _init(models, size) {
        super._init('music', size);
        this._music = models.music;
        this._coverUrl = null;
        this._coverCancellable = null;

        this._cover = new St.Bin({style_class: 'hoeen-music-cover',
            child: new St.Icon({icon_name: 'audio-x-generic-symbolic', style_class: 'hoeen-music-cover-icon'})});
        this._app = label('', 'hoeen-music-app');
        this._title = label('', 'hoeen-music-title');
        this._artist = label('', 'hoeen-music-artist');
        ellipsize(this._app, this._title, this._artist);
        this._playPause = iconButton('media-playback-start-symbolic', 'flat hoeen-music-play', _('Play'), () => this._music.playPause());

        if (size === 'small') {
            // the cover and play on top, the song below
            const box = vbox({x_expand: true, y_expand: true});
            const top = new St.BoxLayout({x_expand: true});
            this._cover.x_expand = true;
            this._cover.x_align = Clutter.ActorAlign.START;
            this._playPause.y_align = Clutter.ActorAlign.START;
            top.add_child(this._cover);
            top.add_child(this._playPause);
            box.add_child(top);
            box.add_child(spacer());
            box.add_child(this._title);
            box.add_child(this._artist);
            this.add_child(box);
        } else {
            this._previous = iconButton('media-skip-backward-symbolic', 'flat', _('Previous'), () => this._music.previous());
            this._next = iconButton('media-skip-forward-symbolic', 'flat', _('Next'), () => this._music.next());
            const controls = new St.BoxLayout({style_class: 'hoeen-music-controls'});
            controls.add_child(this._previous);
            controls.add_child(this._playPause);
            controls.add_child(this._next);

            const progress = vbox({style_class: 'hoeen-music-progress', x_expand: true});
            this._track = new St.Widget({style_class: 'hoeen-music-track', x_expand: true});
            this._fill = new St.Widget({style_class: 'hoeen-music-fill'});
            this._track.add_child(this._fill);
            this._track.connect('notify::allocation', () => this._updatePosition());
            const times = new St.BoxLayout({x_expand: true});
            this._elapsed = label('', 'hoeen-music-time', {x_expand: true});
            this._left = label('', 'hoeen-music-time');
            times.add_child(this._elapsed);
            times.add_child(this._left);
            progress.add_child(this._track);
            progress.add_child(times);

            const info = vbox({style_class: 'hoeen-music-info', x_expand: true, y_align: Clutter.ActorAlign.CENTER});
            info.add_child(this._app);
            info.add_child(this._title);
            info.add_child(this._artist);

            if (size === 'large') {
                // a big cover with the song next to it, the progress and controls along the bottom
                const box = vbox({style_class: 'hoeen-music-large', x_expand: true, y_expand: true});
                const top = new St.BoxLayout({style_class: 'hoeen-music', x_expand: true});
                this._title.clutter_text.line_wrap = true;
                top.add_child(this._cover);
                top.add_child(info);
                controls.x_align = Clutter.ActorAlign.CENTER;
                box.add_child(top);
                box.add_child(spacer());
                box.add_child(progress);
                box.add_child(controls);
                this.add_child(box);
            } else {
                const box = new St.BoxLayout({style_class: 'hoeen-music', x_expand: true, y_expand: true});
                this._cover.y_align = Clutter.ActorAlign.CENTER;
                info.add_child(progress);
                info.add_child(controls);
                box.add_child(this._cover);
                box.add_child(info);
                this.add_child(box);
            }
        }

        this._music.connectObject(
            'changed', () => this._update(),
            'position-changed', () => this._updatePosition(), this);
        if (this._track)
            this._music.holdPosition();
        this._update();
    }

    _update() {
        const player = this._music.player;
        this._app.text = (player?.app?.get_name() ?? player?.source?.title ?? '').toUpperCase();
        this._title.text = player ? this._music.title : _('Not Playing');
        this._artist.text = player ? this._music.artist : _('Music from any player shows here');
        this._playPause.child.icon_name = this._music.playing ? 'media-playback-pause-symbolic' : 'media-playback-start-symbolic';
        this._playPause.accessible_name = this._music.playing ? _('Pause') : _('Play');
        this._playPause.reactive = !!player;
        if (this._previous) {
            this._previous.reactive = !!player?.canGoPrevious;
            this._next.reactive = !!player?.canGoNext;
        }

        const url = player ? this._music.coverUrl : '';
        if (url !== this._coverUrl) {
            this._coverUrl = url;
            this._coverCancellable?.cancel();
            this._coverCancellable = new Gio.Cancellable();
            this._cover.style = null;
            this._cover.child.visible = true;
            if (url) {
                loadCover(url, this._coverCancellable).then(path => {
                    if (path && this._coverUrl === url) {
                        this._cover.style = `background-image: url("file://${path}");`;
                        this._cover.child.visible = false;
                    }
                }).catch(() => {});
            }
        }
        this._updatePosition();
    }

    _updatePosition() {
        if (!this._track)
            return;
        const {position, length} = this._music;
        const known = !!this._music.player && length > 0;
        this._track.opacity = known ? 255 : 0;
        this._elapsed.text = known ? formatDuration(position / 1000000) : '';
        this._left.text = known ? `−${formatDuration((length - position) / 1000000)}` : '';
        const width = this._track.allocation.get_width();
        this._fill.width = known && width > 0 ? Math.round(width * Math.min(1, position / length)) : 0;
    }

    _onDestroy() {
        this._coverCancellable?.cancel();
        if (this._music) {
            if (this._track)
                this._music.releasePosition();
            this._music.disconnectObject(this);
            this._music = null;
        }
    }
});

/* ---------- Vitals ---------- */

// the sensor groups of Vitals, in the order the menus show them, and their colors (macOS system colors)
export const SENSOR_GROUPS = [
    ['processor', N_('Processor'), 'CPU', [0.04, 0.52, 1.0]],
    ['memory', N_('Memory'), 'RAM', [0.19, 0.82, 0.35]],
    ['gpu', N_('Graphics'), 'GPU', [0.75, 0.35, 0.95]],
    ['temperature', N_('Temperature'), N_('Temp'), [1.0, 0.62, 0.04]],
    ['fan', N_('Fans'), N_('Fan'), [0.39, 0.82, 1.0]],
    ['voltage', N_('Voltage'), N_('Volt'), [1.0, 0.84, 0.04]],
    ['system', N_('System'), N_('System'), [1.0, 0.22, 0.37]],
    ['network', N_('Network'), N_('Net'), [0.35, 0.78, 0.98]],
    ['storage', N_('Storage'), N_('Disk'), [1.0, 0.84, 0.04]],
    ['battery', N_('Battery'), N_('Battery'), [0.19, 0.82, 0.35]],
];

// how many sensors fit, as columns × rows
const VITALS_GRID = {
    rings: {small: [2, 2], medium: [4, 1], large: [3, 3]},
    bars: {small: [1, 3], medium: [2, 3], large: [1, 7]},
    list: {small: [1, 5], medium: [2, 5], large: [1, 11]},
    graphs: {small: [1, 2], medium: [2, 2], large: [2, 4]},
    numbers: {small: [1, 2], medium: [2, 2], large: [2, 3]},
};

// labels that only make sense with their group ("Usage" of the processor or of the memory)
const GENERIC_LABELS = ['Usage', 'Utilization', 'Average', 'Minimum', 'Maximum', 'Temperature', 'Fan', 'Frequency', 'Total', 'Used',
    'Free', 'Available', 'Percentage', 'Power Rate'];

export function sensorGroup(type) {
    return type.replace(/-group$/, '').split('-')[0].replace(/#\d+$/, '');
}

function groupInfo(type) {
    return SENSOR_GROUPS.find(([group]) => group === sensorGroup(type)) ?? ['', '', '', [1, 1, 1]];
}

// short: "CPU", "GPU Temp", "Temp max"; long: "Processor Usage", "Core 0"
// a sensor not read yet, from its key: "_gpu#1_utilization_" is the graphics card's "Utilization"
export function sensorFromKey(key) {
    const extreme = /^__(.+)_(avg|min|max)__$/.exec(key);
    if (extreme)
        return {key, type: extreme[1], label: {avg: 'Average', min: 'Minimum', max: 'Maximum'}[extreme[2]]};
    const [type, ...words] = key.replace(/^_|_$/g, '').split('_');
    const label = words.join(' ');
    return {key, type, label: label.charAt(0).toUpperCase() + label.slice(1)};
}

// hardware sensors are named after their chip: "it8689_90040607 fan1" is "Fan 1" for short
function shortLabel(sensor) {
    let label = sensor.label;
    if (!['temperature', 'voltage', 'fan'].includes(sensorGroup(sensor.type)))
        return label;
    const words = label.split(' ');
    if (words.length > 1 && words[0].length > 5 && /[_\d]/.test(words[0]))
        label = words.slice(1).join(' ');
    return label.replace(/^([a-z]+)(\d+)$/, (_match, word, number) => `${word.charAt(0).toUpperCase()}${word.slice(1)} ${number}`);
}

// short (for narrow places): "CPU", "Temp max", "Fan 1"; long: "Processor Usage", "it8689_90040607 fan1"
export function sensorName(sensor, short = false) {
    if (!GENERIC_LABELS.includes(sensor.label))
        return short ? shortLabel(sensor) : sensor.label;
    const [, name, abbreviation] = groupInfo(sensor.type);
    if (!short)
        return `${_(name)} ${sensor.label}`;
    if (sensor.label === 'Usage' || sensor.label === 'Utilization')
        return _(abbreviation);
    const extreme = {Average: 'avg', Minimum: 'min', Maximum: 'max'}[sensor.label];
    return extreme ? `${_(abbreviation)} ${extreme}` : `${_(abbreviation)} ${sensor.label}`;
}

// the group's color, or Vitals' warning color when the value passed one of its thresholds
function sensorColor(reading, type) {
    const warning = /color:\s*rgb\((\d+),\s*(\d+),\s*(\d+)\)/.exec(reading?.style ?? '');
    return warning ? warning.slice(1, 4).map(value => Number(value) / 255) : groupInfo(type)[3];
}

function roundedRect(cr, x, y, width, height, radius) {
    radius = Math.min(radius, width / 2, height / 2);
    cr.newSubPath();
    cr.arc(x + width - radius, y + radius, radius, -Math.PI / 2, 0);
    cr.arc(x + width - radius, y + height - radius, radius, 0, Math.PI / 2);
    cr.arc(x + radius, y + height - radius, radius, Math.PI / 2, Math.PI);
    cr.arc(x + radius, y + radius, radius, Math.PI, Math.PI * 1.5);
    cr.closePath();
}

export const VitalsWidget = GObject.registerClass({
    GTypeName: 'HoeenWidgetsVitalsWidget',
}, class VitalsWidget extends WidgetCard {
    _init(models, size, openPreferences, entry) {
        super._init('vitals', size, entry.id);
        this._vitals = models.vitals;
        this._stack = new St.Widget({layout_manager: new Clutter.BinLayout(), x_expand: true, y_expand: true});
        this.add_child(this._stack);
        this._cells = [];
        this.applyConfig(entry);
        this._vitals.connectObject('changed', () => this._update(), this);
    }

    // a click: Vitals, the system monitor, on the group of the widget's first sensor
    activate() {
        const group = this._keys?.length ? sensorGroup(sensorFromKey(this._keys[0]).type) : '';
        const page = {processor: 'processor', memory: 'memory', gpu: 'gpu', temperature: 'temperature', fan: 'fan',
            voltage: 'voltage', system: 'system', network: 'network', storage: 'storage', battery: 'battery'}[group];
        openApp(VITALS_APP, {args: page ? [page] : []});
    }

    // the style and the sensors (from the widget's menu)
    applyConfig(entry) {
        this.config = entryConfig(entry);
        this._style = entry.style;
        this._keys = entry.sensors;
        this._vitals.want(this.widgetId, this._keys);
        this._build();
        this._update();
    }

    _build() {
        this._stack.destroy_all_children();
        const [cols, rows] = VITALS_GRID[this._style][this.widgetSize];
        // full names only where a sensor has a whole wide row
        this._shortNames = cols > 1 || this.widgetSize === 'small' || this._style === 'numbers';
        const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const spacing = (this._style === 'list' ? 4 : 10) * scale;
        const grid = new St.Widget({
            style_class: `hoeen-vitals hoeen-vitals-${this._style}`,
            layout_manager: new Clutter.GridLayout({
                column_homogeneous: true,
                row_homogeneous: true,
                column_spacing: (this._style === 'list' ? 16 : 10) * scale,
                row_spacing: spacing,
            }),
            x_expand: true,
            y_expand: true,
        });
        this._cells = this._keys.slice(0, cols * rows).map((key, i) => {
            const cell = this._makeCell(key);
            grid.layout_manager.attach(cell.actor, i % cols, Math.floor(i / cols), 1, 1);
            return cell;
        });
        // a row's height in a list or bars, also when fewer sensors are chosen than fit
        for (let i = this._cells.length; i < cols * rows; i++)
            grid.layout_manager.attach(new St.Widget({x_expand: true, y_expand: true}), i % cols, Math.floor(i / cols), 1, 1);
        this._stack.add_child(grid);
        this._grid = grid;

        this._message = label('', 'hoeen-widget-message-text', {x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER});
        this._message.clutter_text.line_wrap = true;
        this._stack.add_child(this._message);
    }

    // a sensor's place in the widget: its parts by style, and how to show a new value
    _makeCell(key) {
        const cell = {key, type: null};
        const icon = new St.Icon({style_class: 'hoeen-vitals-icon'});
        const name = label('', 'hoeen-vitals-name');
        const value = label('—', 'hoeen-vitals-value');
        ellipsize(name, value);
        let area = null;

        switch (this._style) {
        case 'rings': {
            cell.actor = vbox({style_class: 'hoeen-vitals-cell', x_expand: true, y_expand: true, y_align: Clutter.ActorAlign.CENTER});
            const ring = new St.Widget({layout_manager: new Clutter.BinLayout(), x_align: Clutter.ActorAlign.CENTER});
            area = new St.DrawingArea({style_class: 'hoeen-vitals-ring'});
            area.connect('repaint', () => this._drawRing(area, cell));
            icon.x_align = icon.y_align = Clutter.ActorAlign.CENTER;
            ring.add_child(area);
            ring.add_child(icon);
            for (const text of [value, name])
                text.x_align = Clutter.ActorAlign.CENTER;
            cell.actor.add_child(ring);
            cell.actor.add_child(value);
            cell.actor.add_child(name);
            break;
        }
        case 'bars': {
            cell.actor = vbox({style_class: 'hoeen-vitals-cell', x_expand: true, y_align: Clutter.ActorAlign.CENTER});
            const top = new St.BoxLayout({style_class: 'hoeen-vitals-row'});
            name.x_expand = true;
            top.add_child(icon);
            top.add_child(name);
            top.add_child(value);
            area = new St.DrawingArea({style_class: 'hoeen-vitals-bar', x_expand: true});
            area.connect('repaint', () => this._drawBar(area, cell));
            cell.actor.add_child(top);
            cell.actor.add_child(area);
            break;
        }
        case 'graphs': {
            cell.actor = vbox({style_class: 'hoeen-vitals-cell', x_expand: true, y_expand: true});
            const top = new St.BoxLayout({style_class: 'hoeen-vitals-row'});
            name.x_expand = true;
            top.add_child(icon);
            top.add_child(name);
            top.add_child(value);
            area = new St.DrawingArea({style_class: 'hoeen-vitals-graph', x_expand: true, y_expand: true});
            area.connect('repaint', () => this._drawGraph(area, cell));
            cell.actor.add_child(top);
            cell.actor.add_child(area);
            break;
        }
        case 'numbers': {
            cell.actor = vbox({style_class: 'hoeen-vitals-cell', x_expand: true, y_expand: true, y_align: Clutter.ActorAlign.CENTER});
            const top = new St.BoxLayout({style_class: 'hoeen-vitals-row'});
            top.add_child(icon);
            top.add_child(name);
            value.add_style_class_name('hoeen-vitals-big');
            cell.actor.add_child(top);
            cell.actor.add_child(value);
            break;
        }
        default: {
            // list
            cell.actor = new St.BoxLayout({style_class: 'hoeen-vitals-row', x_expand: true, y_align: Clutter.ActorAlign.CENTER});
            name.x_expand = true;
            cell.actor.add_child(icon);
            cell.actor.add_child(name);
            cell.actor.add_child(value);
        }
        }

        cell.update = reading => {
            cell.reading = reading;
            const type = reading?.type ?? cell.type ?? sensorFromKey(key).type;
            // the icon comes from Vitals, so again until Vitals is there
            if (type && (type !== cell.type || !icon.gicon)) {
                cell.type = type;
                icon.gicon = this._vitals.icon(type);
                icon.set_style(`color: rgb(${groupInfo(type)[3].map(part => Math.round(part * 255)).join(', ')});`);
            }
            name.text = sensorName(reading ?? sensorFromKey(key), this._shortNames);
            value.text = reading?.value ?? '—';
            // Vitals' warning color for values past a threshold
            value.style = reading?.style || null;
            area?.queue_repaint();
        };
        return cell;
    }

    _update() {
        const available = this._vitals.available;
        this._message.visible = !available || !this._keys.length;
        this._grid.visible = !this._message.visible;
        this._message.text = !available ? _('Turn on Vitals Hoeen to see its sensors here')
            : _('Right-click to choose sensors');
        for (const cell of this._cells)
            cell.update(this._vitals.readings.get(cell.key) ?? null);
    }

    _drawRing(area, cell) {
        const cr = area.get_context();
        const [width, height] = area.get_surface_size();
        const lineWidth = Math.max(4, Math.min(width, height) / 9);
        const radius = Math.min(width, height) / 2 - lineWidth / 2 - 1;
        const color = sensorColor(cell.reading, cell.type ?? '');
        const fraction = cell.reading ? this._vitals.fraction(cell.reading) : 0;
        cr.translate(width / 2, height / 2);
        cr.setLineWidth(lineWidth);
        cr.setLineCap(Cairo.LineCap.ROUND);
        cr.arc(0, 0, radius, 0, 2 * Math.PI);
        cr.setSourceRGBA(...color, 0.22);
        cr.stroke();
        if (fraction > 0) {
            cr.arc(0, 0, radius, -Math.PI / 2, -Math.PI / 2 + fraction * 2 * Math.PI);
            cr.setSourceRGBA(...color, 1);
            cr.stroke();
        }
        cr.$dispose();
    }

    _drawBar(area, cell) {
        const cr = area.get_context();
        const [width, height] = area.get_surface_size();
        const color = sensorColor(cell.reading, cell.type ?? '');
        const fraction = cell.reading ? this._vitals.fraction(cell.reading) : 0;
        roundedRect(cr, 0, 0, width, height, height / 2);
        cr.setSourceRGBA(1, 1, 1, 0.15);
        cr.fill();
        if (fraction > 0) {
            roundedRect(cr, 0, 0, Math.max(height, width * fraction), height, height / 2);
            cr.setSourceRGBA(...color, 1);
            cr.fill();
        }
        cr.$dispose();
    }

    // the last minutes, filled below the line; percentages from 0 to 100, others between their lowest and highest
    _drawGraph(area, cell) {
        const cr = area.get_context();
        const [width, height] = area.get_surface_size();
        const color = sensorColor(cell.reading, cell.type ?? '');
        const history = this._vitals.history(cell.key);
        roundedRect(cr, 0, 0, width, height, 8);
        cr.setSourceRGBA(1, 1, 1, 0.06);
        cr.fill();
        if (history.length > 1) {
            const percent = cell.reading?.format === 'percent';
            let low = percent ? 0 : Math.min(...history), high = percent ? 100 : Math.max(...history);
            if (high - low < 1e-6) {
                low -= 1;
                high += 1;
            }
            const pad = 3;
            const step = (width - 2 * pad) / (history.length - 1);
            const y = v => height - pad - (v - low) / (high - low) * (height - 2 * pad);
            cr.moveTo(pad, y(history[0]));
            history.forEach((v, i) => cr.lineTo(pad + i * step, y(v)));
            cr.setLineWidth(2);
            cr.setLineJoin(Cairo.LineJoin.ROUND);
            cr.setSourceRGBA(...color, 1);
            cr.strokePreserve();
            cr.lineTo(pad + (history.length - 1) * step, height);
            cr.lineTo(pad, height);
            cr.closePath();
            const gradient = new Cairo.LinearGradient(0, 0, 0, height);
            gradient.addColorStopRGBA(0, ...color, 0.35);
            gradient.addColorStopRGBA(1, ...color, 0);
            cr.setSource(gradient);
            cr.fill();
        }
        cr.$dispose();
    }

    _onDestroy() {
        this._vitals?.want(this.widgetId, null);
        this._vitals?.disconnectObject(this);
        this._vitals = null;
    }
});

/* ---------- reminders (Reminders Hoeen) ---------- */

const REMINDER_ROWS = {small: 3, medium: 4, large: 8};

// A list of Reminders Hoeen (Today unless chosen in the widget's menu): its name and count in its color, the
// reminders with a round checkbox to tick them off; a click elsewhere opens the list in the app.
export const RemindersWidget = GObject.registerClass({
    GTypeName: 'HoeenWidgetsRemindersWidget',
}, class RemindersWidget extends WidgetCard {
    _init(models, size, openPreferences, entry) {
        super._init('reminders', size, entry.id);
        this._model = models.reminders;
        this._stack = new St.Widget({layout_manager: new Clutter.BinLayout(), x_expand: true, y_expand: true});
        this.add_child(this._stack);
        this._content = null;
        this._model.acquire();
        this._model.connectObject('changed', () => this._load(), this);
        this.applyConfig(entry);
    }

    applyConfig(entry) {
        this.config = entryConfig(entry);
        this._list = entry.list ?? 'today';
        this._load();
    }

    activate() {
        openApp(REMINDERS_APP, {args: ['--list', this._list]});
    }

    _load() {
        this._model?.get(this._list, REMINDER_ROWS[this.widgetSize], data => {
            if (this._model)
                this._show(data);
        });
    }

    _message(text, icon) {
        const box = vbox({style_class: 'hoeen-widget-message', x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER});
        box.add_child(new St.Icon({icon_name: icon, style_class: 'hoeen-widget-message-icon', x_align: Clutter.ActorAlign.CENTER}));
        const message = label(text, 'hoeen-widget-message-text', {x_align: Clutter.ActorAlign.CENTER});
        message.clutter_text.line_wrap = true;
        box.add_child(message);
        return box;
    }

    _show(data) {
        this._content?.destroy();
        if (!data) {
            this._content = this._message(this._model.available ? _('The list is gone') : _('Install Reminders Hoeen for reminders'),
                'checkbox-checked-symbolic');
            this._stack.add_child(this._content);
            return;
        }
        const color = /^#[0-9a-f]{3,8}$/i.test(data.color) ? data.color : '#0a84ff';
        const box = vbox({style_class: `hoeen-reminders hoeen-reminders-${this.widgetSize}`, x_expand: true, y_expand: true});
        const header = new St.BoxLayout({style_class: 'hoeen-reminders-header'});
        const title = label(_(data.title), 'hoeen-reminders-title', {x_expand: true, y_align: Clutter.ActorAlign.CENTER});
        title.set_style(`color: ${color};`);
        ellipsize(title);
        const count = label(String(data.count), 'hoeen-reminders-count', {y_align: Clutter.ActorAlign.CENTER});
        count.set_style(`color: ${color};`);
        header.add_child(title);
        header.add_child(count);
        box.add_child(header);

        if (!data.items.length) {
            const done = label(this._list === 'today' ? _('Nothing due today') : _('All done'), 'hoeen-reminders-none',
                {x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER, y_expand: true});
            box.add_child(done);
        }
        const oneLine = this.widgetSize === 'medium';
        for (const item of data.items) {
            const itemColor = /^#[0-9a-f]{3,8}$/i.test(item.color) ? item.color : color;
            const row = new St.BoxLayout({style_class: 'hoeen-reminders-row', x_expand: true});
            const check = new St.Button({style_class: 'hoeen-reminders-check', can_focus: true, accessible_name: _('Completed'),
                y_align: oneLine ? Clutter.ActorAlign.CENTER : Clutter.ActorAlign.START});
            check.set_style(`border-color: ${itemColor};`);
            check.connect('clicked', () => {
                check.set_style(`border-color: ${itemColor}; background-color: ${itemColor};`);
                this._model.setCompleted(item, true);
            });
            row.add_child(check);
            const text = oneLine ? new St.BoxLayout({x_expand: true}) : vbox({x_expand: true});
            const name = label(`${'!'.repeat(item.priority)}${item.priority ? ' ' : ''}${item.summary}`, 'hoeen-reminders-name',
                {x_expand: oneLine, y_align: Clutter.ActorAlign.CENTER});
            ellipsize(name);
            text.add_child(name);
            if (item.dueText) {
                const due = label(item.dueText, `hoeen-reminders-due${item.overdue ? ' hoeen-reminders-overdue' : ''}`,
                    {y_align: Clutter.ActorAlign.CENTER});
                ellipsize(due);
                text.add_child(due);
            }
            row.add_child(text);
            if (item.flagged)
                row.add_child(new St.Icon({icon_name: 'hoeen-flag-symbolic', fallback_icon_name: 'flag-filled-symbolic', style_class: 'hoeen-reminders-flag', y_align: Clutter.ActorAlign.START}));
            box.add_child(row);
        }
        this._content = box;
        this._stack.add_child(box);
    }

    _onDestroy() {
        this._model?.disconnectObject(this);
        this._model?.release();
        this._model = null;
    }
});

/* ---------- notes (Notes Hoeen) ---------- */

const NOTE_LINES = {small: 5, medium: 5, large: 0};
const NOTE_ROWS = 6;

// a note's line without its heading or checklist mark, and what it is
function noteLine(line) {
    for (const [mark, kind] of [['# ', 'heading'], [NOTE_UNCHECKED, 'open'], [NOTE_CHECKED, 'done']]) {
        if (line.startsWith(mark))
            return {text: line.slice(mark.length).trim(), kind};
    }
    return {text: line.trim(), kind: 'text'};
}

function noteDate(seconds) {
    const then = GLib.DateTime.new_from_unix_local(Math.floor(seconds));
    const now = GLib.DateTime.new_now_local();
    if (then.get_ymd().join() === now.get_ymd().join())
        return then.format(clockFormat24() ? '%H:%M' : '%l:%M %p').trim();
    return then.format('%x');
}

function clockFormat24() {
    try {
        return new Gio.Settings({schema_id: 'org.gnome.desktop.interface'}).get_string('clock-format') !== '12h';
    } catch {
        return true;
    }
}

// Notes Hoeen like macOS's Notes widget: the yellow name of the folder, the newest note (a pinned one first) with its
// checklist's circles; the large one lists the notes. A click opens the note in Notes.
export const NotesWidget = GObject.registerClass({
    GTypeName: 'HoeenWidgetsNotesWidget',
}, class NotesWidget extends WidgetCard {
    _init(models, size, openPreferences, entry) {
        super._init('notes', size, entry.id);
        this._model = models.notes;
        this._stack = new St.Widget({layout_manager: new Clutter.BinLayout(), x_expand: true, y_expand: true});
        this.add_child(this._stack);
        this._content = null;
        this._note = null;
        this._model.acquire();
        this._model.connectObject('changed', () => this._show(), this);
        this._show();
    }

    activate() {
        openApp(NOTES_APP, this._note ? {args: ['--note', this._note.id]} : {});
    }

    _show() {
        this._content?.destroy();
        const notes = this._model?.notes ?? [];
        this._note = notes[0] ?? null;
        const box = vbox({style_class: `hoeen-notes hoeen-notes-${this.widgetSize}`, x_expand: true, y_expand: true});
        const band = new St.BoxLayout({style_class: 'hoeen-notes-band'});
        band.add_child(new St.Icon({icon_name: 'folder-symbolic', style_class: 'hoeen-notes-band-icon', y_align: Clutter.ActorAlign.CENTER}));
        const folder = label(this._note ? this._model.folderName(this._note.folder) : _('Notes'), 'hoeen-notes-folder',
            {x_expand: true, y_align: Clutter.ActorAlign.CENTER});
        ellipsize(folder);
        band.add_child(folder);
        box.add_child(band);

        if (!this._note) {
            box.add_child(label(_('No notes yet'), 'hoeen-notes-none',
                {x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER, y_expand: true}));
        } else if (this.widgetSize === 'large') {
            for (const note of notes.slice(0, NOTE_ROWS)) {
                const row = vbox({style_class: 'hoeen-notes-item', x_expand: true});
                const lines = note.text.split('\n').filter(line => line.trim());
                const title = label(lines.length ? noteLine(lines[0]).text : _('New Note'), 'hoeen-notes-item-title');
                ellipsize(title);
                const detail = label(`${noteDate(note.modified)}  ${lines.slice(1).map(l => noteLine(l).text).join(' ')}`,
                    'hoeen-notes-item-detail');
                ellipsize(detail);
                row.add_child(title);
                row.add_child(detail);
                const button = new St.Button({child: row, x_expand: true, can_focus: true, style_class: 'hoeen-notes-item-button'});
                button.connect('clicked', () => openApp(NOTES_APP, {args: ['--note', note.id]}));
                box.add_child(button);
            }
        } else {
            const lines = this._note.text.split('\n').filter(line => line.trim());
            const title = label(lines.length ? noteLine(lines[0]).text : _('New Note'), 'hoeen-notes-title');
            ellipsize(title);
            box.add_child(title);
            box.add_child(label(noteDate(this._note.modified), 'hoeen-notes-date'));
            for (const line of lines.slice(1, 1 + NOTE_LINES[this.widgetSize])) {
                const {text, kind} = noteLine(line);
                const row = new St.BoxLayout({style_class: 'hoeen-notes-row', x_expand: true});
                if (kind === 'open' || kind === 'done')
                    row.add_child(new St.Widget({style_class: `hoeen-notes-circle${kind === 'done' ? ' hoeen-notes-circle-done' : ''}`, y_align: Clutter.ActorAlign.CENTER}));
                const text_ = label(text, `hoeen-notes-line hoeen-notes-${kind}`, {x_expand: true});
                ellipsize(text_);
                if (kind === 'done')
                    text_.clutter_text.set_markup(`<s>${GLib.markup_escape_text(text, -1)}</s>`);
                row.add_child(text_);
                box.add_child(row);
            }
        }
        this._content = box;
        this._stack.add_child(box);
    }

    _onDestroy() {
        this._model?.disconnectObject(this);
        this._model?.release();
        this._model = null;
    }
});

/* ---------- batteries ---------- */

// the list in the large size: as many devices as fit
const BATTERY_ROWS = 6;

function batteryColor(item) {
    if (item.charging)
        return GREEN;
    return item.low ? RED : WHITE;
}

function batteryPercent(level) {
    return _('%d %%').format(Math.round(level));
}

// a lightning bolt filling the area, in its CSS color: in front of the level of what is charging (also the top bar's
// battery bubble)
export function boltArea(styleClass) {
    const area = new St.DrawingArea({style_class: `hoeen-bolt ${styleClass}`, y_align: Clutter.ActorAlign.CENTER});
    area.connect('repaint', () => {
        const cr = area.get_context();
        const [width, height] = area.get_surface_size();
        const color = area.get_theme_node().get_foreground_color();
        cr.setSourceRGBA(color.red / 255, color.green / 255, color.blue / 255, color.alpha / 255);
        const points = [[0.64, 0], [0.06, 0.58], [0.46, 0.58], [0.36, 1], [0.94, 0.42], [0.54, 0.42]];
        points.forEach(([x, y], i) => {
            if (i)
                cr.lineTo(x * width, y * height);
            else
                cr.moveTo(x * width, y * height);
        });
        cr.closePath();
        cr.fill();
        cr.$dispose();
    });
    return area;
}

// the level, after a bolt while charging; green while charging, red when low
function levelBox(item, styleClass) {
    const box = new St.BoxLayout({style_class: 'hoeen-batteries-level-box', x_align: Clutter.ActorAlign.CENTER});
    const state = item.charging ? ' hoeen-batteries-charging' : item.low ? ' hoeen-batteries-low' : '';
    if (item.charging)
        box.add_child(boltArea(`hoeen-batteries-bolt${state}`));
    box.add_child(label(batteryPercent(item.level), `${styleClass}${state}`, {y_align: Clutter.ActorAlign.CENTER}));
    return box;
}

// Everything connected with a battery (BatteriesModel): mouse, keyboard, controller, headphones ..., like macOS's
// Batteries widget. Small: 2 × 2 rings (one device: one big ring), medium: four rings in a row, both with the device's
// symbol inside and its level below; large: a list with the name, and earbuds' left, right and case batteries.
export const BatteriesWidget = GObject.registerClass({
    GTypeName: 'HoeenWidgetsBatteriesWidget',
}, class BatteriesWidget extends WidgetCard {
    _init(models, size) {
        super._init('batteries', size);
        this._batteries = models.batteries;
        this._stack = new St.Widget({layout_manager: new Clutter.BinLayout(), x_expand: true, y_expand: true});
        this.add_child(this._stack);
        this._content = null;

        this._message = vbox({style_class: 'hoeen-widget-message', x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER});
        this._message.add_child(new St.Icon({icon_name: 'battery-missing-symbolic', style_class: 'hoeen-widget-message-icon',
            x_align: Clutter.ActorAlign.CENTER}));
        const text = label(_('No devices with a battery'), 'hoeen-widget-message-text', {x_align: Clutter.ActorAlign.CENTER});
        text.clutter_text.line_wrap = true;
        this._message.add_child(text);
        this._stack.add_child(this._message);

        this._batteries.connectObject('changed', () => this._update(), this);
        this._update();
    }

    _update() {
        const devices = this._batteries.devices;
        this._content?.destroy();
        this._content = null;
        this._message.visible = !devices.length;
        if (!devices.length)
            return;
        this._content = this.widgetSize === 'large' ? this._list(devices) : this._rings(devices);
        this._stack.add_child(this._content);
    }

    _rings(devices) {
        const small = this.widgetSize === 'small';
        const single = small && devices.length === 1;
        const [cols, rows] = single ? [1, 1] : small ? [2, 2] : [4, 1];
        const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
        const grid = new St.Widget({
            style_class: `hoeen-batteries hoeen-batteries-rings${single ? ' hoeen-batteries-single' : ''}`,
            layout_manager: new Clutter.GridLayout({
                column_homogeneous: true,
                row_homogeneous: true,
                column_spacing: 10 * scale,
                row_spacing: 8 * scale,
            }),
            x_expand: true,
            y_expand: true,
        });
        // the places left empty show an empty ring, like macOS
        for (let i = 0; i < cols * rows; i++) {
            const device = devices[i] ?? null;
            const cell = vbox({style_class: 'hoeen-batteries-cell', x_expand: true, y_expand: true, y_align: Clutter.ActorAlign.CENTER});
            const ring = new St.Widget({layout_manager: new Clutter.BinLayout(), x_align: Clutter.ActorAlign.CENTER});
            const area = new St.DrawingArea({style_class: 'hoeen-batteries-ring'});
            area.connect('repaint', () => this._drawRing(area, device));
            ring.add_child(area);
            if (device) {
                ring.add_child(new St.Icon({icon_name: device.icon, style_class: 'hoeen-batteries-icon',
                    x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER}));
            }
            cell.add_child(ring);
            if (device) {
                cell.add_child(levelBox(device, 'hoeen-batteries-value'));
                if (single || !small) {
                    const name = label(device.name, 'hoeen-batteries-name', {x_align: Clutter.ActorAlign.CENTER});
                    ellipsize(name);
                    cell.add_child(name);
                }
                cell.accessible_name = `${device.name} ${batteryPercent(device.level)}`;
            }
            grid.layout_manager.attach(cell, i % cols, Math.floor(i / cols), 1, 1);
        }
        return grid;
    }

    _list(devices) {
        const list = vbox({style_class: 'hoeen-batteries hoeen-batteries-list', x_expand: true, y_expand: true});
        for (const device of devices.slice(0, BATTERY_ROWS)) {
            const row = new St.BoxLayout({style_class: 'hoeen-batteries-row', x_expand: true});
            const ring = new St.Widget({layout_manager: new Clutter.BinLayout(), y_align: Clutter.ActorAlign.CENTER});
            const area = new St.DrawingArea({style_class: 'hoeen-batteries-ring'});
            area.connect('repaint', () => this._drawRing(area, device));
            ring.add_child(area);
            ring.add_child(new St.Icon({icon_name: device.icon, style_class: 'hoeen-batteries-icon',
                x_align: Clutter.ActorAlign.CENTER, y_align: Clutter.ActorAlign.CENTER}));
            row.add_child(ring);

            const text = vbox({x_expand: true, y_align: Clutter.ActorAlign.CENTER});
            const name = label(device.name, 'hoeen-batteries-name');
            ellipsize(name);
            text.add_child(name);
            // earbuds: left, right and case below the name
            if (device.parts.length) {
                const parts = new St.BoxLayout({style_class: 'hoeen-batteries-parts'});
                for (const part of device.parts) {
                    const state = part.charging ? ' hoeen-batteries-charging' : part.low ? ' hoeen-batteries-low' : '';
                    parts.add_child(label(`${_(part.name)} ${batteryPercent(part.level)}`, `hoeen-batteries-part${state}`));
                }
                text.add_child(parts);
            }
            row.add_child(text);
            row.add_child(levelBox(device, 'hoeen-batteries-value'));
            list.add_child(row);
        }
        return list;
    }

    // the ring: the level around the symbol (an empty place: only the faint ring)
    _drawRing(area, device) {
        const cr = area.get_context();
        const [width, height] = area.get_surface_size();
        const lineWidth = Math.max(3, Math.min(width, height) / 11);
        const radius = Math.min(width, height) / 2 - lineWidth / 2 - 1;
        const color = device ? batteryColor(device) : WHITE;
        cr.translate(width / 2, height / 2);
        cr.setLineWidth(lineWidth);
        cr.setLineCap(Cairo.LineCap.ROUND);
        cr.arc(0, 0, radius, 0, 2 * Math.PI);
        cr.setSourceRGBA(...color, device ? 0.22 : 0.1);
        cr.stroke();
        if (device?.level > 0) {
            cr.arc(0, 0, radius, -Math.PI / 2, -Math.PI / 2 + Math.min(100, device.level) / 100 * 2 * Math.PI);
            cr.setSourceRGBA(...color, 1);
            cr.stroke();
        }
        cr.$dispose();
    }

    _onDestroy() {
        this._batteries?.disconnectObject(this);
        this._batteries = null;
    }
});

export const WIDGETS = {
    weather: WeatherWidget,
    clock: ClockWidget,
    calendar: CalendarWidget,
    timer: TimerWidget,
    music: MusicWidget,
    vitals: VitalsWidget,
    batteries: BatteriesWidget,
    alarms: AlarmsWidget,
    worldclock: WorldClockWidget,
    reminders: RemindersWidget,
    notes: NotesWidget,
};
