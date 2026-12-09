#!/usr/bin/python3
# test only: UPower (a mouse discharging, a headset, the line power, the display device) and BlueZ (a connected
# headset) on the private "system" bus
import sys
from gi.repository import Gio, GLib
V = GLib.Variant
UP = '/org/freedesktop/UPower/devices/'
DEVICES = {
    UP + 'mouse_dev_1': {'Type': V('u', 5), 'Percentage': V('d', 52.0), 'State': V('u', 2), 'IsPresent': V('b', True),
                         'TimeToEmpty': V('x', 0), 'TimeToFull': V('x', 0), 'Model': V('s', 'MX Master'),
                         'Serial': V('s', 'mouse-serial'), 'NativePath': V('s', 'hidpp_battery_0'),
                         'PowerSupply': V('b', False), 'HasHistory': V('b', True)},
    UP + 'headset_dev_AA': {'Type': V('u', 17), 'Percentage': V('d', 80.0), 'State': V('u', 2), 'IsPresent': V('b', True),
                            'TimeToEmpty': V('x', 0), 'TimeToFull': V('x', 0), 'Model': V('s', 'Buds'),
                            'Serial': V('s', 'aa:bb:cc:dd:ee:ff'), 'NativePath': V('s', '/org/bluez/hci0/dev_AA'),
                            'PowerSupply': V('b', False), 'HasHistory': V('b', False)},
    UP + 'line_power_AC': {'Type': V('u', 1), 'Online': V('b', True)},
    UP + 'DisplayDevice': {'Type': V('u', 2), 'Percentage': V('d', 50.0)},
}
now = int(GLib.get_real_time() / 1e6)
HISTORY = [(now - 7200 + i * 600, 70.0 - i * 1.5, 2) for i in range(12)]   # the mouse: 1.5 % per 10 minutes
UPOWER_XML = '''<node><interface name="org.freedesktop.UPower"><method name="EnumerateDevices"><arg type="ao" direction="out"/></method>
<signal name="DeviceAdded"><arg type="o"/></signal><signal name="DeviceRemoved"><arg type="o"/></signal></interface></node>'''
DEVICE_XML = '''<node><interface name="org.freedesktop.UPower.Device"><method name="GetHistory"><arg type="s"/><arg type="u"/><arg type="u"/>
<arg type="a(udu)" direction="out"/></method></interface></node>'''
OM_XML = '''<node><interface name="org.freedesktop.DBus.ObjectManager"><method name="GetManagedObjects"><arg type="a{oa{sa{sv}}}" direction="out"/></method>
<signal name="InterfacesAdded"><arg type="o"/><arg type="a{sa{sv}}"/></signal><signal name="InterfacesRemoved"><arg type="o"/><arg type="as"/></signal></interface></node>'''
def upower(conn, sender, path, iface, method, params, inv):
    if method == 'EnumerateDevices':
        inv.return_value(V('(ao)', (list(DEVICES),)))
    elif method == 'GetHistory':
        inv.return_value(V('(a(udu))', (HISTORY if path.endswith('mouse_dev_1') else [],)))
    elif method == 'GetAll':
        inv.return_value(GLib.Variant.new_tuple(GLib.Variant('a{sv}', DEVICES[path])))
def bluez(conn, sender, path, iface, method, params, inv):
    device = {'org.bluez.Device1': {'Connected': V('b', True), 'Icon': V('s', 'audio-headset'),
                                    'Address': V('s', 'AA:BB:CC:DD:EE:FF'), 'Name': V('s', 'Buds')}}
    inv.return_value(V('(a{oa{sa{sv}}})', ({'/org/bluez/hci0/dev_AA': device},)))
def acquired(conn, name):
    if name == 'org.freedesktop.UPower':
        conn.register_object('/org/freedesktop/UPower', Gio.DBusNodeInfo.new_for_xml(UPOWER_XML).interfaces[0], upower, None, None)
        props = Gio.DBusNodeInfo.new_for_xml('<node><interface name="org.freedesktop.DBus.Properties"><method name="GetAll"><arg type="s"/><arg type="a{sv}" direction="out"/></method></interface></node>').interfaces[0]
        for path in DEVICES:
            conn.register_object(path, Gio.DBusNodeInfo.new_for_xml(DEVICE_XML).interfaces[0], upower, None, None)
            conn.register_object(path, props, upower, None, None)
    elif 'nobluez' not in sys.argv:
        conn.register_object('/', Gio.DBusNodeInfo.new_for_xml(OM_XML).interfaces[0], bluez, None, None)
Gio.bus_own_name(Gio.BusType.SYSTEM, 'org.freedesktop.UPower', 0, acquired, None, None)
if 'nobluez' not in sys.argv:
    Gio.bus_own_name(Gio.BusType.SYSTEM, 'org.bluez', 0, acquired, None, None)
GLib.MainLoop().run()
