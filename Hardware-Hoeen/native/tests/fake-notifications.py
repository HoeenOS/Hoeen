#!/usr/bin/python3
# test only: org.freedesktop.Notifications on the (private) session bus, writing each Notify as a JSON line to argv[1];
# "ActionInvoked ID KEY" or "Closed ID REASON" lines in argv[2] (a FIFO-less file, read every 0.2 s) are sent as signals
import json, sys
from gi.repository import Gio, GLib
XML = '''<node><interface name="org.freedesktop.Notifications">
<method name="Notify"><arg type="s"/><arg type="u"/><arg type="s"/><arg type="s"/><arg type="s"/><arg type="as"/>
<arg type="a{sv}"/><arg type="i"/><arg type="u" direction="out"/></method>
<signal name="ActionInvoked"><arg type="u"/><arg type="s"/></signal>
<signal name="NotificationClosed"><arg type="u"/><arg type="u"/></signal></interface></node>'''
log, commands = sys.argv[1], sys.argv[2]
state = {'id': 0, 'done': 0, 'conn': None}
def call(conn, sender, path, iface, method, params, inv):
    app, _, icon, summary, body, actions, hints, _ = params.unpack()
    state['id'] += 1
    with open(log, 'a') as f:
        f.write(json.dumps({'id': state['id'], 'app': app, 'summary': summary, 'body': body, 'actions': actions}, ensure_ascii=False) + '\n')
    inv.return_value(GLib.Variant('(u)', (state['id'],)))
def poll():
    try:
        lines = open(commands).read().splitlines()
    except OSError:
        return True
    for line in lines[state['done']:]:
        kind, a, b = line.split()
        if kind == 'ActionInvoked':
            state['conn'].emit_signal(None, '/org/freedesktop/Notifications', 'org.freedesktop.Notifications', 'ActionInvoked', GLib.Variant('(us)', (int(a), b)))
        else:
            state['conn'].emit_signal(None, '/org/freedesktop/Notifications', 'org.freedesktop.Notifications', 'NotificationClosed', GLib.Variant('(uu)', (int(a), int(b))))
    state['done'] = len(lines)
    return True
def acquired(conn, name):
    state['conn'] = conn
    conn.register_object('/org/freedesktop/Notifications', Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], call, None, None)
Gio.bus_own_name(Gio.BusType.SESSION, 'org.freedesktop.Notifications', 0, acquired, None, None)
GLib.timeout_add(200, poll)
GLib.MainLoop().run()
