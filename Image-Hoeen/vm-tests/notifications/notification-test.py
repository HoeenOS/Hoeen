#!/usr/bin/python3
"""Test only: sends one kind of desktop notification, to see how GNOME Shell (51) shows it in Hoeen's look.
The desktop launchers install.sh puts on the desktop each start one kind: notification-test.py KIND.

The kinds and what GNOME Shell does with them (from its messageTray.js / notificationDaemon.js):
  normal     a banner for about 4 seconds, then in the list (the clock in the top bar opens it)
  low        urgency low: no banner at all, only in the list
  critical   urgency critical: stays until closed, opens expanded, also with Do Not Disturb and over full screen
  buttons    buttons and a click on the notification itself; says afterwards which one it was
  resident   stays after a button was pressed (resident); counts the presses in the same notification
  transient  gone from the list once its banner is gone
  image      a picture in place of the app's icon (image-path)
  sound      plays a sound of the sound theme when it shows (sound-name)
  progress   one notification that changes itself (replaces_id) from 0 to 100 %
  many       five at once: at most three banners wait in the queue, the others go straight to the list
  long       a long text with bold, italic and underlined words: shortened in the banner, whole when expanded
  app        an app's own notification (GNotification, as GTK apps send them): priority high, buttons
  dnd        switches Do Not Disturb on for 20 seconds: a normal one shows no banner, a critical one still does

All but "app" are sent as notify-send does: named "Benachrichtigungstest", with their own icon, but tied to no app.
GNOME Shell removes the notifications of an app (one it knows by its launcher, the "desktop-entry" hint) the moment the
program that sent them ends; ours end right after sending, so their notifications would be gone in a second. "app"
comes from the hidden launcher install.sh makes (io.github.rettungsreifen.NotificationTest): GNotifications stay.
Each start is its own group in the list. Kinds with buttons wait up to two minutes for a press."""

import sys

import gi

gi.require_version('Gio', '2.0')
from gi.repository import Gio, GLib  # noqa: E402

APP_ID = 'io.github.rettungsreifen.NotificationTest'
APP_NAME = 'Benachrichtigungstest'
WAIT_SECONDS = 120
LOGO = '/usr/share/pixmaps/hoeen-logo.svg'

bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
loop = GLib.MainLoop()
handlers = {}           # notification id -> function(action)


def notify(title, body, *, urgency=1, actions=(), hints=None, replaces=0, icon='preferences-system-notifications'):
    """a notification through org.freedesktop.Notifications, tied to no app (see above); gives back its id"""
    all_hints = {'urgency': GLib.Variant('y', urgency)}
    all_hints.update(hints or {})
    reply = bus.call_sync('org.freedesktop.Notifications', '/org/freedesktop/Notifications',
                          'org.freedesktop.Notifications', 'Notify',
                          GLib.Variant('(susssasa{sv}i)', (APP_NAME, replaces, icon, title, body, list(actions),
                                                            all_hints, -1)),
                          GLib.VariantType('(u)'), Gio.DBusCallFlags.NONE, -1, None)
    return reply.unpack()[0]


def _signal(_bus, _sender, _path, _interface, name, parameters):
    if name == 'ActionInvoked':
        ident, action = parameters.unpack()
        if ident in handlers:
            handlers[ident](action)
    elif name == 'NotificationClosed':
        ident, _reason = parameters.unpack()
        if handlers.pop(ident, None) and not handlers:
            loop.quit()


def wait_for_presses():
    bus.signal_subscribe('org.freedesktop.Notifications', 'org.freedesktop.Notifications', None,
                         '/org/freedesktop/Notifications', None, Gio.DBusSignalFlags.NONE, _signal)
    GLib.timeout_add_seconds(WAIT_SECONDS, loop.quit)
    loop.run()


def after(seconds, function):
    GLib.timeout_add(int(seconds * 1000), lambda: function() and False)


# ---------- the kinds

def normal():
    notify('Normal', 'Steht etwa 4 Sekunden oben und landet dann in der Liste (Klick auf die Uhr oben). '
                     'Bei „Nicht stören“ oder einem Vollbild-Fenster: kein Banner, nur in der Liste.')


def low():
    notify('Niedrig', 'Ohne Banner: diese Benachrichtigung erscheint nur in der Liste unter der Uhr.', urgency=0)


def critical():
    notify('Kritisch', 'Bleibt stehen, bis du sie schließt, und ist gleich aufgeklappt. Kommt auch bei „Nicht '
                       'stören“ und über Vollbild-Fenstern. (So meldet sich z. B. ein fast leerer Akku.)',
           urgency=2, icon='dialog-error')


def buttons():
    def pressed(action):
        names = {'default': 'die Benachrichtigung selbst', 'reply': '„Antworten“', 'later': '„Später“'}
        notify('Gedrückt', f'Du hast {names.get(action, action)} angeklickt.', hints={'transient': GLib.Variant('b', True)})
    ident = notify('Mit Knöpfen', 'Drück einen der Knöpfe oder klick auf die Benachrichtigung selbst. Danach sagt '
                                  'eine neue, was angekommen ist.',
                   actions=('default', 'Öffnen', 'reply', 'Antworten', 'later', 'Später'), icon='mail-unread')
    handlers[ident] = pressed
    wait_for_presses()


def resident():
    count = [0]

    def pressed(action):
        if action != 'count':
            return
        count[0] += 1
        notify('Bleibt stehen', f'„Zählen“ {count[0]}-mal gedrückt. Sie bleibt trotzdem in der Liste (resident).',
               actions=('count', 'Zählen'), hints={'resident': GLib.Variant('b', True)}, replaces=ident,
               icon='emblem-important')
    ident = notify('Bleibt stehen', 'Drück „Zählen“ ein paar Mal: eine normale Benachrichtigung verschwindet nach '
                                    'einem Knopfdruck, diese bleibt (resident) und zählt mit.',
                   actions=('count', 'Zählen'), hints={'resident': GLib.Variant('b', True)}, icon='emblem-important')
    handlers[ident] = pressed
    wait_for_presses()


def transient():
    notify('Vorübergehend', 'Verschwindet mit dem Banner und bleibt nicht in der Liste (transient). Schau danach in '
                            'die Liste: sie ist nicht da.', hints={'transient': GLib.Variant('b', True)},
           icon='appointment-soon')


def image():
    notify('Mit Bild', 'Statt des App-Symbols zeigt sie ein Bild (hier das Hoeen-Logo).',
           hints={'image-path': GLib.Variant('s', LOGO)})


def sound():
    notify('Mit Ton', 'Spielt beim Erscheinen den Ton „message-new-instant“ – wenn Töne für Benachrichtigungen an '
                      'sind und der Ton nicht leise gestellt ist.',
           hints={'sound-name': GLib.Variant('s', 'message-new-instant')}, icon='audio-volume-high')


def progress():
    ident = notify('Kopiere Dateien …', bar(0), icon='emblem-synchronizing')
    steps = list(range(10, 101, 10))

    def step():
        if steps:
            notify('Kopiere Dateien …', bar(steps.pop(0)), replaces=ident, icon='emblem-synchronizing')
            return True
        notify('Fertig kopiert', 'Dieselbe Benachrichtigung hat sich 10-mal selbst ersetzt (replaces_id), statt '
                                 '10 neue zu machen.', replaces=ident, icon='emblem-synchronizing')
        loop.quit()
        return False
    GLib.timeout_add(600, step)
    loop.run()


def bar(percent):
    filled = percent // 10
    return '▰' * filled + '▱' * (10 - filled) + f'  {percent} %'


def many():
    for i in range(1, 6):
        notify(f'Nachricht {i} von 5', 'Höchstens 3 Banner warten in der Schlange; die anderen gehen gleich in die '
                                       'Liste. In der Liste stehen sie gestapelt unter einem Namen (pro App bis zu '
                                       '10, die ältesten fallen heraus).', icon='edit-copy')


def long_text():
    notify('Langer Text', 'Im Banner wird ein langer Text gekürzt; aufgeklappt (der Pfeil, oder in der Liste) steht '
                          'er ganz da. Dazu kann der Text <b>fett</b>, <i>kursiv</i> und <u>unterstrichen</u> sein. '
                          + 'Hier geht es noch eine Weile weiter, damit man sieht, wo abgeschnitten wird: ' +
                          'Lorem ipsum dolor sit amet, consetetur sadipscing elitr, sed diam nonumy eirmod tempor '
                          'invidunt ut labore et dolore magna aliquyam erat, sed diam voluptua. At vero eos et '
                          'accusam et justo duo dolores et ea rebum. Ende.', icon='document-edit')


def app():
    """as GTK apps send them (org.gtk.Notifications, through GApplication)"""
    # unique: GNOME Shell runs the buttons' actions through the app's name on the bus (a second start hands over to
    # the first, whose notification is then sent again)
    application = Gio.Application(application_id=APP_ID)

    def answer(text):
        reply = Gio.Notification.new('Gedrückt')
        reply.set_body(f'Du hast {text} angeklickt.')
        application.send_notification('answer', reply)

    for name, text in (('open', 'die Benachrichtigung selbst'), ('reply', '„Antworten“'),
                       ('archive', '„Archivieren“')):
        action = Gio.SimpleAction.new(name, None)
        action.connect('activate', lambda _a, _p, text=text: answer(text))
        application.add_action(action)

    def activate(_app):
        notification = Gio.Notification.new('App-Benachrichtigung')
        notification.set_body('So schicken GTK-Apps (Kalender, Erinnerungen …) ihre Benachrichtigungen: über die App '
                              'selbst, mit Priorität „hoch“ und Knöpfen, die die App ausführt.')
        notification.set_priority(Gio.NotificationPriority.HIGH)
        notification.set_default_action('app.open')
        notification.add_button('Antworten', 'app.reply')
        notification.add_button('Archivieren', 'app.archive')
        notification.set_icon(Gio.ThemedIcon.new('preferences-system-notifications'))
        application.send_notification('main', notification)
        application.hold()
        GLib.timeout_add_seconds(WAIT_SECONDS, lambda: application.release() and False)

    application.connect('activate', activate)
    application.run([sys.argv[0]])


def dnd():
    settings = Gio.Settings.new('org.gnome.desktop.notifications')
    was_on = not settings.get_boolean('show-banners')
    if not was_on:
        settings.set_boolean('show-banners', False)
        Gio.Settings.sync()
    notify('Normal bei „Nicht stören“', 'Kein Banner – nur in der Liste. (Du siehst sie also gerade gar nicht.)')
    after(1.5, lambda: notify('Kritisch bei „Nicht stören“', '„Nicht stören“ ist für 20 Sekunden an. Eine normale '
                                                             'Benachrichtigung kam eben ohne Banner in die Liste; eine '
                                                             'kritische wie diese kommt trotzdem.',
                              urgency=2, icon='notification-disabled'))

    def back():
        if not was_on:
            settings.set_boolean('show-banners', True)
            Gio.Settings.sync()
            notify('„Nicht stören“ ist wieder aus', 'Banner kommen wieder wie vorher.', icon='notification-disabled')
        loop.quit()
    after(20, back)
    loop.run()


KINDS = {'normal': normal, 'low': low, 'critical': critical, 'buttons': buttons, 'resident': resident,
         'transient': transient, 'image': image, 'sound': sound, 'progress': progress, 'many': many,
         'long': long_text, 'app': app, 'dnd': dnd}

if __name__ == '__main__':
    if len(sys.argv) != 2 or sys.argv[1] not in KINDS:
        print(__doc__)
        sys.exit(2)
    KINDS[sys.argv[1]]()
