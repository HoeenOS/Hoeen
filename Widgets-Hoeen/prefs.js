// Settings: which widgets are on the desktop, the weather's place and unit, and the Dynamic Island.

import Adw from 'gi://Adw';
import Gio from 'gi://Gio';
import GioUnix from 'gi://GioUnix';
import GLib from 'gi://GLib';
import Gtk from 'gi://Gtk?version=4.0';
import Soup from 'gi://Soup?version=3.0';

import {ExtensionPreferences, gettext as _, ngettext} from 'resource:///org/gnome/Shell/Extensions/js/extensions/prefs.js';

import {SIZE_NAMES, WIDGET_INFO, newEntry, parseLayout, serializeLayout} from './layout.js';

export default class WidgetsPreferences extends ExtensionPreferences {
    fillPreferencesWindow(window) {
        // Hoeen: the settings are a page of GNOME Settings when it has one; this window is only the fallback
        if (GioUnix.DesktopAppInfo.new('gnome-widgets-panel.desktop')) {
            Gio.Subprocess.new(['gnome-control-center', 'widgets'], Gio.SubprocessFlags.NONE);
            // the prefs host wants a page before the window can go
            window.add(new Adw.PreferencesPage());
            GLib.idle_add(GLib.PRIORITY_DEFAULT, () => {
                window.close();
                return GLib.SOURCE_REMOVE;
            });
            return;
        }

        const settings = this.getSettings();
        window._settings = settings;
        window.set_default_size(560, 720);

        const page = new Adw.PreferencesPage({title: _('Widgets'), icon_name: 'view-grid-symbolic'});
        window.add(page);

        /* the widgets */
        const widgetsGroup = new Adw.PreferencesGroup({
            title: _('Desktop Widgets'),
            description: _('Right-click the desktop and choose Edit Widgets… to move widgets on the grid of every screen and to resize them.'),
        });
        const layout = () => parseLayout(settings.get_string('layout'));
        for (const [id, info] of Object.entries(WIDGET_INFO)) {
            if (info.multiple) {
                widgetsGroup.add(this._multipleRow(settings, layout, id, info));
                continue;
            }
            const row = new Adw.SwitchRow({title: _(info.name)});
            row.add_prefix(new Gtk.Image({icon_name: info.icon, valign: Gtk.Align.CENTER}));
            const sync = () => {
                const entry = layout().find(other => other.id === id);
                row.active = !!entry;
                row.subtitle = entry ? _(SIZE_NAMES[entry.size]) : '';
            };
            sync();
            settings.connect('changed::layout', sync);
            row.connect('notify::active', () => {
                const current = layout();
                if (row.active === current.some(other => other.id === id))
                    return;
                const wanted = row.active ? [...current, newEntry(id, undefined, current)] : current.filter(other => other.id !== id);
                settings.set_string('layout', serializeLayout(wanted));
            });
            widgetsGroup.add(row);
        }
        const arrange = new Adw.ButtonRow({title: _('Restore the Default Widgets')});
        arrange.connect('activated', () => settings.reset('layout'));
        widgetsGroup.add(arrange);
        page.add(widgetsGroup);

        /* weather */
        const weatherGroup = new Adw.PreferencesGroup({
            title: _('Weather'),
            description: _('Forecasts from Open-Meteo (open-meteo.com).'),
        });
        const placeRow = new Adw.ActionRow({title: _('Place')});
        const showPlace = () => {
            try {
                placeRow.subtitle = JSON.parse(settings.get_string('weather-location')).label ?? '';
            } catch {
                placeRow.subtitle = _('None chosen yet');
            }
        };
        showPlace();
        settings.connect('changed::weather-location', showPlace);
        weatherGroup.add(placeRow);

        const search = new Adw.EntryRow({title: _('Search for a Place'), show_apply_button: true});
        weatherGroup.add(search);

        const unitRow = new Adw.ComboRow({
            title: _('Temperature'),
            model: Gtk.StringList.new([_('Celsius (°C)'), _('Fahrenheit (°F)')]),
        });
        unitRow.selected = settings.get_string('temperature-unit') === 'fahrenheit' ? 1 : 0;
        unitRow.connect('notify::selected', () => settings.set_string('temperature-unit', unitRow.selected === 1 ? 'fahrenheit' : 'celsius'));
        weatherGroup.add(unitRow);
        page.add(weatherGroup);

        const resultsGroup = new Adw.PreferencesGroup({title: _('Places Found'), visible: false});
        page.add(resultsGroup);
        let results = [];

        const session = new Soup.Session({user_agent: 'Widgets Hoeen (GNOME Shell extension)', timeout: 15});
        const showResults = (places, message) => {
            results.forEach(row => resultsGroup.remove(row));
            results = [];
            if (message) {
                const row = new Adw.ActionRow({title: message});
                resultsGroup.add(row);
                results.push(row);
            }
            for (const place of places) {
                const where = [place.admin1, place.country].filter(Boolean).join(', ');
                const row = new Adw.ActionRow({title: place.name, subtitle: where, activatable: true});
                row.add_suffix(new Gtk.Image({icon_name: 'go-next-symbolic'}));
                row.connect('activated', () => {
                    settings.set_string('weather-location', JSON.stringify({
                        name: place.name,
                        label: where ? `${place.name}, ${where}` : place.name,
                        latitude: place.latitude,
                        longitude: place.longitude,
                    }));
                    search.text = '';
                    showResults([], null);
                    resultsGroup.visible = false;
                });
                resultsGroup.add(row);
                results.push(row);
            }
            resultsGroup.visible = results.length > 0;
        };

        search.connect('apply', () => {
            const query = search.text.trim();
            if (!query)
                return;
            const language = (GLib.get_language_names()[0] ?? 'en').slice(0, 2);
            const url = `https://geocoding-api.open-meteo.com/v1/search?name=${encodeURIComponent(query)}&count=8&language=${language}&format=json`;
            const message = Soup.Message.new('GET', url);
            session.send_and_read_async(message, GLib.PRIORITY_DEFAULT, null, (source, result) => {
                try {
                    const bytes = source.send_and_read_finish(result);
                    const json = JSON.parse(new TextDecoder().decode(bytes.toArray()));
                    const places = json.results ?? [];
                    showResults(places, places.length ? null : _('No place found'));
                } catch (e) {
                    showResults([], _('Search failed: %s').format(e.message));
                }
            });
        });

        /* Dynamic Island */
        const islandGroup = new Adw.PreferencesGroup({title: _('Dynamic Island')});
        const islandRow = new Adw.SwitchRow({
            title: _('Dynamic Island'),
            subtitle: _('Music, a timer, Air Share, charging and headphones in the top bar’s clock island'),
        });
        settings.bind('dynamic-island', islandRow, 'active', 0);
        islandGroup.add(islandRow);
        const batteryRow = new Adw.SwitchRow({
            title: _('Battery Bubble'),
            subtitle: _('The batteries of a connected mouse, keyboard, controller, headphones … beside the top bar’s left island'),
        });
        settings.bind('battery-island', batteryRow, 'active', 0);
        islandGroup.add(batteryRow);
        page.add(islandGroup);

        window.connect('close-request', () => session.abort());
    }

    // a widget that can be on the desktop more than once (Vitals): how many there are, and a button for one more
    _multipleRow(settings, layout, type, info) {
        const row = new Adw.ActionRow({title: _(info.name)});
        row.add_prefix(new Gtk.Image({icon_name: info.icon, valign: Gtk.Align.CENTER}));
        const add = new Gtk.Button({icon_name: 'list-add-symbolic', valign: Gtk.Align.CENTER, tooltip_text: _('Add a Widget')});
        add.add_css_class('flat');
        add.connect('clicked', () => {
            const current = layout();
            settings.set_string('layout', serializeLayout([...current, newEntry(type, undefined, current)]));
        });
        row.add_suffix(add);
        const sync = () => {
            const count = layout().filter(entry => entry.type === type).length;
            row.subtitle = count ? ngettext('%d on the desktop', '%d on the desktop', count).format(count)
                : _('Right-click it on the desktop to choose its sensors and style');
        };
        sync();
        settings.connect('changed::layout', sync);
        return row;
    }
}
