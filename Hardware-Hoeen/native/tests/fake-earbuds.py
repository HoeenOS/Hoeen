#!/usr/bin/python3
# test only: hoeen-earbuds, started by D-Bus activation (writes "started" to $EARBUDS_LOG): the headset's buds and a
# pair UPower doesn't list
import json, os
from gi.repository import Gio, GLib
open(os.environ['EARBUDS_LOG'], 'a').write('started\n')
XML = '''<node><interface name="io.github.rettungsreifen.Earbuds1"><method name="Watch"/><method name="GetEarbuds"><arg type="s" direction="out"/></method>
<signal name="Changed"/></interface></node>'''
BUDS = [{'address': 'AA:BB:CC:DD:EE:FF', 'name': 'Buds', 'path': '/org/bluez/hci0/dev_AA', 'icon': 'audio-headset',
         'left': {'level': 70, 'charging': False}, 'right': {'level': 60, 'charging': False}, 'case': None,
         'source': 'apple', 'updated': 1},
        {'address': '11:22:33:44:55:66', 'name': 'Other Buds', 'path': '/org/bluez/hci0/dev_11', 'icon': 'audio-headphones',
         'left': {'level': 40, 'charging': True}, 'right': {'level': 45, 'charging': True}, 'case': {'level': 90, 'charging': False},
         'source': 'fastpair', 'updated': 2}]
def call(conn, sender, path, iface, method, params, inv):
    inv.return_value(GLib.Variant('(s)', (json.dumps(BUDS),)) if method == 'GetEarbuds' else None)
def acquired(conn, name):
    conn.register_object('/io/github/rettungsreifen/Earbuds', Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], call, None, None)
Gio.bus_own_name(Gio.BusType.SESSION, 'io.github.rettungsreifen.Earbuds', 0, acquired, None, None)
GLib.MainLoop().run()
