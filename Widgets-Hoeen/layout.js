// Which widgets are where: shared by the shell and the settings window, so plain JavaScript only (no toolkit).
//
// The desktop of every monitor is a grid of cells about the size of a small widget, the same distance from all four
// sides: from the top bar and the dock where they are, from the monitor's edges elsewhere. The layout (the "layout" setting, JSON) lists the widgets in order: [{id, type, size, monitor, col, row}],
// monitor being the connector name (DP-1 …); a Vitals widget also has its style and sensors, a Reminders widget its
// list. A widget without a place, or whose place is taken or gone, gets the nearest free one.

export const CELL = 164;
export const GAP = 16;
// from the top bar, the dock (where it rests, also while it is hidden), a panel that keeps its space, or else the
// monitor's edge: the same on all four sides
export const MARGIN = 32;

// width and height in cells
export const SIZES = {
    small: [1, 1],
    medium: [2, 1],
    large: [2, 2],
};

export const SIZE_NAMES = {
    small: 'Small',
    medium: 'Medium',
    large: 'Large',
};

// the widgets, in the order the settings and the gallery show them; a "multiple" one can be on the desktop more than once
export const WIDGET_INFO = {
    weather: {name: 'Weather', icon: 'weather-few-clouds-symbolic', sizes: ['small', 'medium', 'large'], size: 'medium'},
    clock: {name: 'Clock', icon: 'preferences-system-time-symbolic', sizes: ['small', 'large'], size: 'small'},
    calendar: {name: 'Calendar', icon: 'x-office-calendar-symbolic', sizes: ['small', 'medium', 'large'], size: 'small'},
    music: {name: 'Now Playing', icon: 'audio-x-generic-symbolic', sizes: ['small', 'medium', 'large'], size: 'medium'},
    timer: {name: 'Timer', icon: 'timer-symbolic', sizes: ['small', 'medium'], size: 'small'},
    alarms: {name: 'Alarms', icon: 'alarm-symbolic', sizes: ['small', 'medium', 'large'], size: 'small'},
    worldclock: {name: 'World Clock', icon: 'globe-symbolic', sizes: ['small', 'medium', 'large'], size: 'medium'},
    vitals: {name: 'Vitals', icon: 'utilities-system-monitor-symbolic', sizes: ['small', 'medium', 'large'], size: 'small', multiple: true},
    batteries: {name: 'Batteries', icon: 'battery-good-symbolic', sizes: ['small', 'medium', 'large'], size: 'small'},
    reminders: {name: 'Reminders', icon: 'checkbox-checked-symbolic', sizes: ['small', 'medium', 'large'], size: 'small', multiple: true},
    notes: {name: 'Notes', icon: 'accessories-text-editor-symbolic', sizes: ['small', 'medium', 'large'], size: 'small'},
};

// how a Vitals widget shows its sensors
export const VITALS_STYLES = {
    rings: 'Rings',
    bars: 'Bars',
    list: 'List',
    graphs: 'Graphs',
    numbers: 'Big Numbers',
};

// processor and memory usage, the graphics card and the hottest sensor, like the usual Vitals panel
const VITALS_DEFAULT = {
    style: 'rings',
    sensors: ['_processor_usage_', '_memory_usage_', '_gpu#1_utilization_', '__temperature_max__'],
};

// the first start: a column at the top left of the main monitor
const DEFAULT_LAYOUT = [
    {id: 'weather', size: 'medium', col: 0, row: 0},
    {id: 'clock', size: 'small', col: 0, row: 1},
    {id: 'calendar', size: 'small', col: 1, row: 1},
    {id: 'music', size: 'medium', col: 0, row: 2},
    {id: 'timer', size: 'small', col: 0, row: 3},
];

const isCell = value => Number.isInteger(value) && value >= 0;

// an empty setting is the default layout; anything unusable in it is left out
export function parseLayout(text) {
    let entries = null;
    try {
        entries = text ? JSON.parse(text) : DEFAULT_LAYOUT;
    } catch {
        entries = null;
    }
    if (!Array.isArray(entries))
        entries = DEFAULT_LAYOUT;

    const seen = new Set();
    const layout = [];
    for (const entry of entries) {
        // before Vitals widgets, the id was the type
        const type = entry?.type ?? entry?.id;
        const info = WIDGET_INFO[type];
        if (!info || typeof entry.id !== 'string' || seen.has(entry.id) || (!info.multiple && entry.id !== type))
            continue;
        seen.add(entry.id);
        const placed = isCell(entry.col) && isCell(entry.row);
        const parsed = {
            id: entry.id,
            type,
            size: info.sizes.includes(entry.size) ? entry.size : info.size,
            monitor: typeof entry.monitor === 'string' ? entry.monitor : undefined,
            col: placed ? entry.col : undefined,
            row: placed ? entry.row : undefined,
        };
        if (type === 'vitals') {
            parsed.style = entry.style in VITALS_STYLES ? entry.style : VITALS_DEFAULT.style;
            parsed.sensors = Array.isArray(entry.sensors) ? entry.sensors.filter(key => typeof key === 'string') : [...VITALS_DEFAULT.sensors];
        }
        // a Reminders widget's list: today, scheduled, all, flagged or a task list's id
        if (type === 'reminders')
            parsed.list = typeof entry.list === 'string' && entry.list ? entry.list : 'today';
        layout.push(parsed);
    }
    return layout;
}

export function serializeLayout(layout) {
    return JSON.stringify(layout.map(({id, type, size, monitor, col, row, style, sensors, list}) => ({id, type, size, monitor, col, row, style, sensors, list})));
}

// a widget that is not on the desktop yet, in its usual size; it finds a place when the desktop shows it
export function newEntry(type, monitor, layout) {
    let id = type;
    if (WIDGET_INFO[type].multiple) {
        let n = 1;
        while (layout.some(entry => entry.id === `${type}-${n}`))
            n++;
        id = `${type}-${n}`;
    }
    const entry = {id, type, size: WIDGET_INFO[type].size, monitor, col: undefined, row: undefined};
    if (type === 'vitals')
        Object.assign(entry, {style: VITALS_DEFAULT.style, sensors: [...VITALS_DEFAULT.sensors]});
    if (type === 'reminders')
        entry.list = 'today';
    return entry;
}

// what of a widget's settings its card shows, other than the size (a new card for a change in size)
export function entryConfig(entry) {
    if (entry.type === 'vitals')
        return JSON.stringify([entry.style, entry.sensors]);
    return entry.type === 'reminders' ? entry.list : '';
}
