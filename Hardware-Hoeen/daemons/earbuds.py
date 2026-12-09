# Left, right and case battery of wireless earbuds, which Bluetooth's own battery level (one number, if any) leaves
# out. Each maker has its own way:
#
# - Soundcore, Samsung Galaxy Buds and Sony talk over a serial channel of their own (RFCOMM) while connected: this
#   module registers a BlueZ profile for it, asks for the battery and follows the updates. The protocols are from
#   OpenSCQ30 (Soundcore), GalaxyBudsClient (Galaxy Buds) and Gadgetbridge (Sony).
# - AirPods and Beats say it in their Bluetooth LE advertisements (Apple's "proximity pairing" message, in 10 %
#   steps), and earbuds with Google Fast Pair in its battery notification. Those are only seen while scanning, which
#   needs no pairing: a short LE scan when such earbuds connect and every few minutes after.
#
# Everything runs on the system bus as the user (BlueZ lets the user of the session do that).

import os
import re
import struct
import sys
import time

from gi.repository import Gio, GLib, GLibUnix

BLUEZ = 'org.bluez'
DEVICE = 'org.bluez.Device1'
ADAPTER = 'org.bluez.Adapter1'
PROFILE_PATH = '/io/github/rettungsreifen/Batteries/profile'
PROFILE_XML = '''
<node>
  <interface name="org.bluez.Profile1">
    <method name="Release"/>
    <method name="NewConnection">
      <arg type="o" name="device" direction="in"/>
      <arg type="h" name="fd" direction="in"/>
      <arg type="a{sv}" name="properties" direction="in"/>
    </method>
    <method name="RequestDisconnection">
      <arg type="o" name="device" direction="in"/>
    </method>
  </interface>
</node>
'''

SPP_UUID = '00001101-0000-1000-8000-00805f9b34fb'
SOUNDCORE_UUID = re.compile(r'^0cf12d31-fac3-4553-bd80-d6832e7([0-9a-f]{5})$')
GALAXY_UUID = '2e73a4ad-332d-41fc-90e2-16bef06523f2'
SONY_UUIDS = ('96cc203e-5068-46ad-b32d-e316f5e069ba', '956c7b26-d49a-4ba8-b03f-b17d393cb6e2')
FAST_PAIR_UUID = '0000fe2c-0000-1000-8000-00805f9b34fb'

VENDOR_APPLE = 0x004C
VENDOR_SAMSUNG = 0x0075
VENDOR_SONY = 0x054C
AUDIO_ICONS = ('audio-headset', 'audio-headphones', 'audio-card')

SCAN_SEC = 8                     # an LE scan for advertisements ...
SCAN_EVERY_SEC = 10 * 60         # ... when earbuds connect and this often while they stay connected
CONNECT_DELAY_SEC = 3            # earbuds take a moment after connecting before their channel answers
RETRY_SEC = 30
FAST_PAIR_MIN_RSSI = -70         # Fast Pair says nothing about which earbuds it is: only near ones count

# Soundcore: the level scale where it isn't 0-5, and where the case level sits in the state packet (counted from its
# end) for the models where that is known
SOUNDCORE_SCALE = {'3954': 100, '3959': 10}
SOUNDCORE_CASE_FROM_END = {'3947': 19}
# the true wireless models of OpenSCQ30, whose state packets start with TWS status and both buds' batteries
SOUNDCORE_DUAL = {'3031', '3909', '3926', '3930', '3931', '3933', '3936', '3944', '3945', '3947', '3948', '3949',
                  '3951', '3952', '3954', '3955', '3959', '3968'}
SOUNDCORE_DUAL_NAMES = re.compile(r'liberty|space a40|life (p|dot|note)|sport x|aerofit|\b(r50|p20|p2|p3|a20|a30|a40)\b',
                                  re.IGNORECASE)


def part(level, charging=False):
    if level is None:
        return None
    return {'level': max(0, min(100, int(round(level)))), 'charging': bool(charging)}


def modalias_ids(modalias):
    # "bluetooth:v004Cp200Ed0A10" -> (0x004C, 0x200E); "usb:..." for devices with a USB vendor id
    m = re.match(r'^(?:bluetooth|usb):v([0-9A-Fa-f]{4})p([0-9A-Fa-f]{4})', modalias or '')
    return (int(m.group(1), 16), int(m.group(2), 16)) if m else (None, None)


# ------------------------------------------------------------------ advertisements

def parse_apple(data):
    """AirPods / Beats proximity pairing message (manufacturer data of Apple, type 0x07): model, left, right, case."""
    if len(data) < 9 or data[0] != 0x07:
        return None
    model = data[4] << 8 | data[3]
    status, battery, charge = data[5], data[6], data[7]
    # which bud is the primary flips the nibbles
    flip = not status & 0x20
    left, right = (battery >> 4, battery & 0x0F) if flip else (battery & 0x0F, battery >> 4)
    flags, case = charge >> 4, charge & 0x0F

    def level(value):
        return value * 10 if value <= 10 else None

    return {
        'model': model,
        'left': part(level(left), flags & (0x02 if flip else 0x01)),
        'right': part(level(right), flags & (0x01 if flip else 0x02)),
        'case': part(level(case), flags & 0x04),
    }


def parse_fast_pair(data):
    """Fast Pair's battery notification (service data 0xFE2C, not discoverable): left, right, case."""
    if len(data) < 2 or data[0] != 0x00:
        return None
    i = 1
    while i < len(data):
        length, kind = data[i] >> 4, data[i] & 0x0F
        values = data[i + 1:i + 1 + length]
        if kind in (0x3, 0x4) and len(values) >= 2:
            def battery(b):
                return part(b & 0x7F, b & 0x80) if b & 0x7F <= 100 else None
            parts = [battery(b) for b in values[:3]]
            return {'left': parts[0], 'right': parts[1], 'case': parts[2] if len(parts) > 2 else None}
        i += 1 + length
    return None


# ------------------------------------------------------------------ serial protocols

class Protocol:
    """One maker's battery protocol over a connected RFCOMM socket: feed() gets what arrives, send() writes,
    report() hands over the parts that changed."""

    def __init__(self, send, report, device):
        self.send = send
        self.report = report
        self.device = device

    def start(self):
        pass

    def refresh(self):
        pass

    def feed(self, data):
        pass


class Soundcore(Protocol):
    OUT = bytes([0x08, 0xEE, 0x00, 0x00, 0x00])
    IN = bytes([0x09, 0xFF, 0x00, 0x00, 0x01])

    def __init__(self, send, report, device, model):
        super().__init__(send, report, device)
        self.model = model
        self.scale = SOUNDCORE_SCALE.get(model, 5)
        self.buffer = b''

    def packet(self, command, body=b''):
        length = len(self.OUT) + 2 + 2 + len(body) + 1
        data = self.OUT + bytes(command) + struct.pack('<H', length) + body
        return data + bytes([sum(data) & 0xFF])

    def start(self):
        self.refresh()

    def refresh(self):
        # the state packet has everything; the battery requests answer on models that don't send it
        self.send(self.packet((0x01, 0x01)))
        self.send(self.packet((0x01, 0x03)))
        self.send(self.packet((0x01, 0x04)))

    def level(self, value):
        return value * 100 / self.scale if 0 <= value <= self.scale else None

    def feed(self, data):
        self.buffer += data
        while True:
            start = self.buffer.find(self.IN)
            if start < 0:
                self.buffer = self.buffer[-4:]
                return
            self.buffer = self.buffer[start:]
            if len(self.buffer) < 9:
                return
            length = struct.unpack_from('<H', self.buffer, 7)[0]
            if length < 10 or length > 4096:
                self.buffer = self.buffer[1:]
                continue
            if len(self.buffer) < length:
                return
            packet, self.buffer = self.buffer[:length], self.buffer[length:]
            if sum(packet[:-1]) & 0xFF != packet[-1]:
                continue
            self.handle(tuple(packet[5:7]), packet[9:-1])

    def handle(self, command, body):
        parts = {}
        if command == (0x01, 0x01) and len(body) >= 6 and self.dual():
            parts['left'] = part(self.level(body[2]), body[4] == 1)
            parts['right'] = part(self.level(body[3]), body[5] == 1)
            offset = SOUNDCORE_CASE_FROM_END.get(self.model)
            if offset and len(body) > offset:
                parts['case'] = part(self.level(body[len(body) - offset]))
        elif command == (0x01, 0x03) and len(body) >= 2:
            parts['left'] = part(self.level(body[0]))
            parts['right'] = part(self.level(body[1]))
        elif command == (0x01, 0x04) and len(body) >= 2:
            parts['left_charging'] = body[0] == 1
            parts['right_charging'] = body[1] == 1
        if parts:
            self.report(parts)

    def dual(self):
        if self.model:
            return self.model in SOUNDCORE_DUAL
        return bool(SOUNDCORE_DUAL_NAMES.search(self.device.name))


def crc16_xmodem(data):
    crc = 0
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = (crc << 1) ^ 0x1021 if crc & 0x8000 else crc << 1
            crc &= 0xFFFF
    return crc


class GalaxyBuds(Protocol):
    STATUS = 0x60
    EXTENDED_STATUS = 0x61
    PLACEMENT_CASE = 3

    def __init__(self, send, report, device, legacy):
        super().__init__(send, report, device)
        # the first Galaxy Buds (2019) frame their messages differently and say nothing about the case
        self.legacy = legacy
        self.som, self.eom = (0xFE, 0xEE) if legacy else (0xFD, 0xDD)
        self.buffer = b''

    def feed(self, data):
        self.buffer += data
        while True:
            start = self.buffer.find(bytes([self.som]))
            if start < 0:
                self.buffer = b''
                return
            self.buffer = self.buffer[start:]
            if len(self.buffer) < 6:
                return
            if self.legacy:
                size = self.buffer[2]
                header = 3
            else:
                size = struct.unpack_from('<H', self.buffer, 1)[0] & 0x3FF
                header = 3
            total = header + size + 1
            if size < 3 or size > 1000:
                self.buffer = self.buffer[1:]
                continue
            if len(self.buffer) < total:
                return
            frame, self.buffer = self.buffer[:total], self.buffer[total:]
            if frame[-1] != self.eom:
                continue
            body = frame[header:header + size]           # id, payload, crc (little endian)
            if crc16_xmodem(body[:-2]) != struct.unpack('<H', body[-2:])[0]:
                continue
            self.handle(body[0], body[1:-2])

    def handle(self, msg_id, payload):
        if msg_id == self.EXTENDED_STATUS:
            # revision, ear type, left, right, coupled, main connection, placement, case
            if len(payload) < 4:
                return
            left, right = payload[2], payload[3]
            placement = payload[6] if not self.legacy and len(payload) > 7 else None
            case = payload[7] if placement is not None else None
        elif msg_id == self.STATUS:
            if len(payload) < 3:
                return
            left, right = payload[1], payload[2]
            placement = payload[5] if not self.legacy and len(payload) > 6 else None
            case = payload[6] if placement is not None else None
        else:
            return
        in_case_left = placement is not None and placement >> 4 == self.PLACEMENT_CASE
        in_case_right = placement is not None and placement & 0x0F == self.PLACEMENT_CASE
        self.report({
            'left': part(left if 0 < left <= 100 else None, in_case_left),
            'right': part(right if 0 < right <= 100 else None, in_case_right),
            'case': part(case if case is not None and 0 < case <= 100 else None),
        })


class Sony(Protocol):
    HEADER, TRAILER, ESCAPE = 0x3E, 0x3C, 0x3D
    ACK, COMMAND = 0x01, 0x0C

    def __init__(self, send, report, device):
        super().__init__(send, report, device)
        self.buffer = b''
        self.sequence = 0
        self.version = None
        self.queue = []
        self.waiting = False

    def frame(self, kind, sequence, payload):
        body = bytes([kind, sequence]) + struct.pack('>I', len(payload)) + bytes(payload)
        body += bytes([sum(body) & 0xFF])
        escaped = bytearray()
        for b in body:
            if b in (self.HEADER, self.TRAILER, self.ESCAPE):
                escaped += bytes([self.ESCAPE, b & 0xEF])
            else:
                escaped.append(b)
        return bytes([self.HEADER]) + bytes(escaped) + bytes([self.TRAILER])

    def request(self, payload):
        self.queue.append(payload)
        self.pump()

    def pump(self):
        if self.waiting or not self.queue:
            return
        self.waiting = True
        self.send(self.frame(self.COMMAND, self.sequence, self.queue.pop(0)))

    def start(self):
        self.request([0x00, 0x00])          # init: the answer tells protocol version 1 from 2

    def refresh(self):
        if self.version == 1:
            for kind in (0x00, 0x01, 0x02):
                self.request([0x10, kind])
        elif self.version == 2:
            for kind in (0x00, 0x09, 0x01, 0x0A):
                self.request([0x22, kind])

    def feed(self, data):
        self.buffer += data
        while True:
            start = self.buffer.find(bytes([self.HEADER]))
            end = self.buffer.find(bytes([self.TRAILER]), start + 1) if start >= 0 else -1
            if start < 0 or end < 0:
                if start < 0:
                    self.buffer = b''
                return
            raw, self.buffer = self.buffer[start + 1:end], self.buffer[end + 1:]
            body = bytearray()
            escaped = False
            for b in raw:
                if escaped:
                    body.append(b | 0x10)
                    escaped = False
                elif b == self.ESCAPE:
                    escaped = True
                else:
                    body.append(b)
            if len(body) < 7 or sum(body[:-1]) & 0xFF != body[-1]:
                continue
            kind, sequence = body[0], body[1]
            length = struct.unpack_from('>I', body, 2)[0]
            payload = bytes(body[6:6 + length])
            if kind == self.ACK:
                self.sequence = sequence
                self.waiting = False
                self.pump()
                continue
            self.send(self.frame(self.ACK, 1 - sequence, b''))
            self.handle(payload)

    def handle(self, payload):
        if not payload:
            return
        code = payload[0]
        if code == 0x01 and self.version is None:
            self.version = 1 if len(payload) <= 4 else 2
            self.refresh()
            return
        if code not in ((0x11, 0x13) if self.version == 1 else (0x23, 0x25)) or len(payload) < 4:
            return
        kind = payload[1]
        dual = (0x01,) if self.version == 1 else (0x09, 0x01)
        case = 0x02 if self.version == 1 else 0x0A
        if kind in dual and len(payload) >= 6:
            self.report({'left': part(payload[2] or None, payload[3] == 1),
                         'right': part(payload[4] or None, payload[5] == 1)})
        elif kind == case:
            self.report({'case': part(payload[2], payload[3] == 1)})


# ------------------------------------------------------------------ devices and links

class Device:
    def __init__(self, path, props):
        self.path = path
        self.props = {}
        self.update(props)

    def update(self, props):
        self.props.update(props)

    @property
    def address(self):
        return self.props.get('Address', '')

    @property
    def name(self):
        return self.props.get('Alias') or self.props.get('Name') or self.address

    @property
    def connected(self):
        return bool(self.props.get('Connected'))

    @property
    def uuids(self):
        return [u.lower() for u in self.props.get('UUIDs', [])]

    @property
    def vendor(self):
        return modalias_ids(self.props.get('Modalias'))[0]

    @property
    def product(self):
        return modalias_ids(self.props.get('Modalias'))[1]

    @property
    def audio(self):
        return self.props.get('Icon') in AUDIO_ICONS

    def serial_protocol(self):
        """(uuid, source name, factory) for the maker's serial channel, or None."""
        uuids = self.uuids
        for uuid in uuids:
            m = SOUNDCORE_UUID.match(uuid)
            if m:
                model = m.group(1)[1:]
                return uuid, 'soundcore', lambda send, report: Soundcore(send, report, self, model)
        if GALAXY_UUID in uuids:
            return GALAXY_UUID, 'galaxy', lambda send, report: GalaxyBuds(send, report, self, legacy=False)
        for uuid in SONY_UUIDS:
            if uuid in uuids:
                return uuid, 'sony', lambda send, report: Sony(send, report, self)
        name = self.name.lower()
        if SPP_UUID in uuids:
            if self.vendor == VENDOR_SAMSUNG and 'galaxy buds' in name:
                return SPP_UUID, 'galaxy', lambda send, report: GalaxyBuds(send, report, self, legacy=True)
            if 'soundcore' in name:
                return SPP_UUID, 'soundcore', lambda send, report: Soundcore(send, report, self, None)
        return None


class Link:
    """A connected serial channel: reads into the protocol, writes for it."""

    def __init__(self, fd, protocol_factory, report, closed):
        self.fd = fd
        self.closed = closed
        os.set_blocking(fd, False)
        self.protocol = protocol_factory(self.send, report)
        self.watch = GLibUnix.fd_add_full(GLib.PRIORITY_DEFAULT, fd,
                                          GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR,
                                          self.on_ready)
        self.protocol.start()

    def send(self, data):
        try:
            os.write(self.fd, data)
        except OSError as e:
            print(f'earbuds: write failed: {e}', file=sys.stderr)

    def on_ready(self, fd, condition):
        if condition & GLib.IOCondition.IN:
            try:
                data = os.read(fd, 4096)
            except BlockingIOError:
                return GLib.SOURCE_CONTINUE
            except OSError:
                data = b''
            if data:
                try:
                    self.protocol.feed(data)
                except Exception as e:  # noqa: BLE001 -- a bad packet must not take the service down
                    print(f'earbuds: {e!r}', file=sys.stderr)
                return GLib.SOURCE_CONTINUE
        self.watch = 0
        self.close()
        return GLib.SOURCE_REMOVE

    def close(self):
        if self.watch:
            GLib.source_remove(self.watch)
            self.watch = 0
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1
            self.closed()


class Earbuds:
    def __init__(self, bus, on_changed):
        self.bus = bus
        self.on_changed = on_changed
        self.devices = {}                 # BlueZ path -> Device
        self.parts = {}                   # address -> {'left', 'right', 'case', 'source', 'updated'}
        self.links = {}                   # BlueZ path -> Link
        self.profiles = {}                # uuid -> profile object path
        self.pending = {}                 # BlueZ path -> timeout id of a connection attempt
        self.adverts = {}                 # advertiser path -> (kind, parsed, rssi, time)
        self.scanning = None              # adapter path while scanning
        self.scan_id = 0
        self.node = Gio.DBusNodeInfo.new_for_xml(PROFILE_XML)

    # ---------- BlueZ objects ----------

    def start(self):
        self.bus.signal_subscribe(BLUEZ, 'org.freedesktop.DBus.ObjectManager', 'InterfacesAdded', '/', None,
                                  Gio.DBusSignalFlags.NONE, self.on_added)
        self.bus.signal_subscribe(BLUEZ, 'org.freedesktop.DBus.ObjectManager', 'InterfacesRemoved', '/', None,
                                  Gio.DBusSignalFlags.NONE, self.on_removed)
        self.bus.signal_subscribe(BLUEZ, 'org.freedesktop.DBus.Properties', 'PropertiesChanged', None, DEVICE,
                                  Gio.DBusSignalFlags.NONE, self.on_properties)
        try:
            objects = self.bus.call_sync(BLUEZ, '/', 'org.freedesktop.DBus.ObjectManager', 'GetManagedObjects', None,
                                         None, Gio.DBusCallFlags.NONE, -1, None).unpack()[0]
        except GLib.Error as e:
            print(f'earbuds: BlueZ: {e.message}', file=sys.stderr)
            objects = {}
        for path, interfaces in objects.items():
            if DEVICE in interfaces:
                self.add_device(path, interfaces[DEVICE])
        GLib.timeout_add_seconds(SCAN_EVERY_SEC, self.periodic)

    def on_added(self, _conn, _sender, _path, _iface, _signal, params):
        path, interfaces = params.unpack()
        if DEVICE in interfaces:
            self.add_device(path, interfaces[DEVICE])

    def on_removed(self, _conn, _sender, _path, _iface, _signal, params):
        path, interfaces = params.unpack()
        if DEVICE in interfaces:
            self.adverts.pop(path, None)
            device = self.devices.pop(path, None)
            if device:
                self.disconnected(device)

    def on_properties(self, _conn, _sender, path, _iface, _signal, params):
        _interface, changed, _invalidated = params.unpack()
        device = self.devices.get(path)
        if device is None:
            device = self.add_device(path, changed)
        else:
            was_connected = device.connected
            device.update(changed)
            if 'Connected' in changed and changed['Connected'] != was_connected:
                if device.connected:
                    self.connected(device)
                else:
                    self.disconnected(device)
            elif 'UUIDs' in changed and device.connected and path not in self.links:
                self.connected(device)
        if {'ManufacturerData', 'ServiceData'} & changed.keys() or ('RSSI' in changed and path in self.adverts):
            self.advert(device)

    def add_device(self, path, props):
        device = Device(path, props)
        self.devices[path] = device
        if device.connected:
            self.connected(device)
        if 'ManufacturerData' in props or 'ServiceData' in props:
            self.advert(device)
        return device

    # ---------- connected earbuds ----------

    def connected(self, device):
        if not device.audio:
            return
        if device.serial_protocol():
            self.schedule_link(device, CONNECT_DELAY_SEC)
        elif self.wants_adverts(device):
            self.scan()

    def disconnected(self, device):
        timeout = self.pending.pop(device.path, None)
        if timeout:
            GLib.source_remove(timeout)
        link = self.links.pop(device.path, None)
        if link:
            link.close()
        if self.parts.pop(device.address, None) is not None:
            self.on_changed()

    def wants_adverts(self, device):
        return device.audio and device.connected and not device.serial_protocol()

    def schedule_link(self, device, delay):
        if device.path in self.pending or device.path in self.links:
            return

        def attempt():
            self.pending.pop(device.path, None)
            self.open_link(device)
            return GLib.SOURCE_REMOVE

        self.pending[device.path] = GLib.timeout_add_seconds(delay, attempt)

    def open_link(self, device):
        if not device.connected or device.path in self.links:
            return
        # only once the connection is fully up (services resolved): opening a channel while it is still being set up
        # gets "br-connection-busy" and may stand in its way
        if not device.props.get('ServicesResolved'):
            self.schedule_link(device, CONNECT_DELAY_SEC)
            return
        protocol = device.serial_protocol()
        if not protocol:
            return
        uuid = protocol[0]
        try:
            self.register_profile(uuid)
        except GLib.Error as e:
            print(f'earbuds: cannot register a profile for {uuid}: {e.message}', file=sys.stderr)
            return

        def done(bus, result):
            try:
                bus.call_finish(result)
            except GLib.Error as e:
                # busy right after connecting, or the phone holds the channel: try again later
                print(f'earbuds: {device.name}: {e.message}', file=sys.stderr)
                if device.connected and device.path not in self.links:
                    self.schedule_link(device, RETRY_SEC)

        self.bus.call(BLUEZ, device.path, DEVICE, 'ConnectProfile', GLib.Variant('(s)', (uuid,)), None,
                      Gio.DBusCallFlags.NONE, 30000, None, done)

    def register_profile(self, uuid):
        if uuid in self.profiles:
            return
        path = f'{PROFILE_PATH}/p{len(self.profiles)}'
        registration = self.bus.register_object(path, self.node.interfaces[0], self.on_profile_call, None, None)
        options = {'Role': GLib.Variant('s', 'client'), 'Name': GLib.Variant('s', 'Earbud battery'),
                   'AutoConnect': GLib.Variant('b', False)}
        try:
            self.bus.call_sync(BLUEZ, '/org/bluez', 'org.bluez.ProfileManager1', 'RegisterProfile',
                               GLib.Variant('(osa{sv})', (path, uuid, options)), None, Gio.DBusCallFlags.NONE, -1,
                               None)
        except GLib.Error:
            self.bus.unregister_object(registration)
            raise
        self.profiles[uuid] = path

    def on_profile_call(self, _conn, _sender, _path, _iface, method, params, invocation):
        if method == 'NewConnection':
            device_path, fd_index, _props = params.unpack()
            fd = invocation.get_message().get_unix_fd_list().get(fd_index)
            invocation.return_value(None)
            device = self.devices.get(device_path)
            protocol = device.serial_protocol() if device else None
            if not protocol or device_path in self.links:
                os.close(fd)
                return
            _uuid, source, factory = protocol

            def closed():
                if self.links.get(device_path) is link:
                    del self.links[device_path]
                    if device.connected:
                        self.schedule_link(device, RETRY_SEC)

            link = Link(fd, factory, lambda parts: self.report(device, source, parts), closed)
            self.links[device_path] = link
        elif method == 'RequestDisconnection':
            link = self.links.pop(params.unpack()[0], None)
            if link:
                link.close()
            invocation.return_value(None)
        else:
            invocation.return_value(None)

    def report(self, device, source, parts):
        entry = self.parts.setdefault(device.address, {'left': None, 'right': None, 'case': None})
        before = dict(entry)
        for key in ('left', 'right', 'case'):
            if key in parts and parts[key] is not None:
                entry[key] = parts[key]
        for side in ('left', 'right'):
            charging = parts.get(f'{side}_charging')
            if charging is not None and entry[side]:
                entry[side] = dict(entry[side], charging=charging)
        entry['source'] = source
        entry['updated'] = int(time.time())
        if {k: entry[k] for k in ('left', 'right', 'case')} != {k: before.get(k) for k in ('left', 'right', 'case')}:
            self.on_changed()

    def refresh(self):
        """Ask the connected earbuds again (their updates arrive by themselves too)."""
        for link in self.links.values():
            link.protocol.refresh()

    # ---------- advertisements ----------

    def periodic(self):
        self.refresh()
        if any(self.wants_adverts(d) for d in self.devices.values()):
            self.scan()
        return GLib.SOURCE_CONTINUE

    def adapter(self):
        for path in self.devices:
            return path.rsplit('/', 1)[0]
        return None

    def scan(self):
        adapter = self.adapter()
        if not adapter or self.scanning:
            return
        try:
            self.bus.call_sync(BLUEZ, adapter, ADAPTER, 'SetDiscoveryFilter',
                               GLib.Variant('(a{sv})', ({'Transport': GLib.Variant('s', 'le'),
                                                         'DuplicateData': GLib.Variant('b', True)},)),
                               None, Gio.DBusCallFlags.NONE, -1, None)
            self.bus.call_sync(BLUEZ, adapter, ADAPTER, 'StartDiscovery', None, None, Gio.DBusCallFlags.NONE, -1, None)
        except GLib.Error as e:
            print(f'earbuds: cannot scan: {e.message}', file=sys.stderr)
            return
        self.scanning = adapter
        self.scan_id = GLib.timeout_add_seconds(SCAN_SEC, self.stop_scan)

    def stop_scan(self):
        self.scan_id = 0
        if self.scanning:
            try:
                self.bus.call_sync(BLUEZ, self.scanning, ADAPTER, 'StopDiscovery', None, None,
                                   Gio.DBusCallFlags.NONE, -1, None)
            except GLib.Error:
                pass
            self.scanning = None
        self.match_adverts()
        return GLib.SOURCE_REMOVE

    def stop(self):
        if self.scan_id:
            GLib.source_remove(self.scan_id)
            self.stop_scan()
        for link in list(self.links.values()):
            link.close()

    def advert(self, device):
        props = device.props
        rssi = props.get('RSSI')
        manufacturer = props.get('ManufacturerData') or {}
        service = {k.lower(): v for k, v in (props.get('ServiceData') or {}).items()}
        parsed = None
        if VENDOR_APPLE in manufacturer:
            parsed = parse_apple(bytes(manufacturer[VENDOR_APPLE]))
            kind = 'apple'
        if parsed is None and FAST_PAIR_UUID in service:
            parsed = parse_fast_pair(bytes(service[FAST_PAIR_UUID]))
            kind = 'fastpair'
        if parsed is None:
            return
        self.adverts[device.path] = (kind, parsed, rssi if rssi is not None else -127, time.time())
        if not self.scanning:
            self.match_adverts()

    def match_adverts(self):
        """Give each connected pair of earbuds the nearest advertisement that fits it."""
        now = time.time()
        fresh = [(k, p, r) for k, p, r, t in self.adverts.values() if now - t < SCAN_EVERY_SEC]
        self.adverts = {path: a for path, a in self.adverts.items() if now - a[3] < SCAN_EVERY_SEC}
        others = [d for d in self.devices.values() if self.wants_adverts(d) and d.vendor != VENDOR_APPLE]
        for device in self.devices.values():
            if not self.wants_adverts(device):
                continue
            if device.vendor == VENDOR_APPLE:
                found = [(r, p) for k, p, r in fresh if k == 'apple' and p['model'] == device.product]
            elif len(others) == 1:
                # nothing in a Fast Pair notification tells whose earbuds they are: only one candidate, near
                found = [(r, p) for k, p, r in fresh if k == 'fastpair' and r >= FAST_PAIR_MIN_RSSI]
            else:
                found = []
            if found:
                _rssi, parsed = max(found, key=lambda f: f[0])
                self.report(device, 'apple' if device.vendor == VENDOR_APPLE else 'fastpair', parsed)

    # ---------- what the service reports ----------

    def get(self):
        result = []
        for device in self.devices.values():
            entry = self.parts.get(device.address)
            if not device.connected or not entry:
                continue
            known = [entry[k] for k in ('left', 'right', 'case') if entry.get(k)]
            if len(known) < 2 and not entry.get('case'):
                continue
            result.append({
                'address': device.address,
                'name': device.name,
                'path': device.path,
                'icon': device.props.get('Icon', ''),
                'left': entry.get('left'),
                'right': entry.get('right'),
                'case': entry.get('case'),
                'source': entry.get('source'),
                'updated': entry.get('updated'),
            })
        return result
