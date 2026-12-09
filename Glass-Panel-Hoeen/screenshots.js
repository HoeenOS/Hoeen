// A screenshot's notification gets "Mark Up", as macOS's screenshot thumbnail opens Markup: Preview Hoeen opens the
// screenshot just saved ready for drawing on it (hoeen-preview --markup). GNOME keeps the file it saved to itself, so
// it is found as the newest picture in the screenshots folder, saved moments before the notification came.

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Gettext from 'gettext';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const PREVIEW = 'hoeen-preview';
const NEWER_THAN_US = 10 * GLib.USEC_PER_SEC;

// GNOME Shell's own words (its translations), as screenshot.js names the source, the notification and the folder
const shell = text => Gettext.dgettext('gnome-shell', text);

function newestScreenshot() {
    const pictures = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES) || GLib.get_home_dir();
    const folder = Gio.File.new_for_path(GLib.build_filenamev([pictures, shell('Screenshots')]));
    let newest = null, newestTime = 0;
    try {
        const children = folder.enumerate_children('standard::name,time::modified,time::modified-usec',
            Gio.FileQueryInfoFlags.NONE, null);
        let info;
        while ((info = children.next_file(null))) {
            if (!info.get_name().endsWith('.png'))
                continue;
            const time = info.get_modification_date_time()?.to_unix_usec() ?? 0;
            if (time > newestTime) {
                newest = folder.get_child(info.get_name());
                newestTime = time;
            }
        }
        children.close(null);
    } catch {
        return null;
    }
    return newest && GLib.get_real_time() - newestTime < NEWER_THAN_US ? newest : null;
}

export class ScreenshotMarkUp {
    enable() {
        if (!GLib.find_program_in_path(PREVIEW))
            return;
        Main.messageTray.connectObject('source-added', (_tray, source) => this._watch(source), this);
        Main.messageTray.getSources().forEach(source => this._watch(source));
    }

    disable() {
        Main.messageTray.disconnectObject(this);
        for (const source of Main.messageTray.getSources())
            source.disconnectObject(this);
    }

    _watch(source) {
        if (source.iconName !== 'screenshooter-symbolic' && source.title !== shell('Screen Capture'))
            return;
        source.connectObject('notification-added', (_source, notification) => {
            if (notification.title !== shell('Screenshot Captured'))
                return;
            const file = newestScreenshot();
            if (!file)
                return;
            notification.addAction(Gettext.dgettext('glass-panel-hoeen', 'Mark Up'), () => {
                try {
                    const app = Gio.AppInfo.create_from_commandline(`${PREVIEW} --markup %f`, null,
                        Gio.AppInfoCreateFlags.NONE);
                    app.launch([file], global.create_app_launch_context(0, -1));
                } catch (e) {
                    console.warn(`Glass Panel Hoeen: no Mark Up: ${e.message}`);
                }
                Main.overview.hide();
                Main.panel.closeCalendar();
            });
        }, this);
    }
}
