#!/usr/bin/python3
# test only: Hoeen's update service on the (private) system bus: GetStatus answers argv[1]'s content; the file's
# changes are sent as Changed signals
import os, sys
from gi.repository import Gio, GLib
NAME = 'io.github.rettungsreifen.Updates'
XML = f'<node><interface name="{NAME}"><method name="GetStatus"><arg type="s" direction="out"/></method><signal name="Changed"><arg type="s"/></signal></interface></node>'
path = sys.argv[1]
state = {'conn': None, 'mtime': 0}
def call(conn, sender, p, iface, method, params, inv):
    inv.return_value(GLib.Variant('(s)', (open(path).read(),)))
def poll():
    m = os.stat(path).st_mtime_ns
    if m != state['mtime'] and state['conn']:
        state['mtime'] = m
        state['conn'].emit_signal(None, '/io/github/rettungsreifen/Updates', NAME, 'Changed', GLib.Variant('(s)', (open(path).read(),)))
    return True
def acquired(conn, name):
    state['conn'] = conn
    conn.register_object('/io/github/rettungsreifen/Updates', Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], call, None, None)
Gio.bus_own_name(Gio.BusType.SYSTEM, NAME, 0, acquired, None, None)
GLib.timeout_add(200, poll)
GLib.MainLoop().run()
