"""The backup itself, for the user services (hoeen-backup.service from the timer, hoeen-backup-now.service for Back Up
Now): `hoeen-backup --run [--automatic]`. Failures and a backup disk missing for ten days are said in a notification.
Without GTK: it runs without a window."""

import signal
import sys
import time

from gi.repository import Gio, GLib

from . import engine
from .i18n import _


def notify(summary, body):
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        bus.call_sync('org.freedesktop.Notifications', '/org/freedesktop/Notifications',
                      'org.freedesktop.Notifications', 'Notify',
                      GLib.Variant('(susssasa{sv}i)', (_('Backup'), 0, 'deja-dup', summary, body, [], {}, -1)),
                      None, Gio.DBusCallFlags.NONE, -1, None)
    except GLib.Error:
        pass


def run_backup(automatic):
    def stop(*_args):
        raise SystemExit(1)
    signal.signal(signal.SIGTERM, stop)
    try:
        made = engine.run(automatic=automatic)
    except engine.Busy:
        return 0
    except SystemExit:
        return 1
    except Exception as error:  # noqa: BLE001 - every failure is said, then the next hour tries again
        notify(_('Backup Failed'), _(str(error)))
        return 1
    if made is None and automatic:
        # a reminder when the disk wasn't there for long (once a day)
        settings, status = engine.config(), engine.state()
        last = status.get('last') or 0
        if settings['disk'] and settings['automatic'] and last and time.time() - last > 10 * 86400 and \
                time.time() - status.get('reminded', 0) > 86400:
            status['reminded'] = time.time()
            engine.save_state(status)
            notify(_('Backup Disk Missing'), _('There was no backup for {days} days. Connect the backup disk.')
                   .format(days=int((time.time() - last) // 86400)))
    return 0




def main(argv=None):
    argv = argv or sys.argv
    return run_backup('--automatic' in argv)
