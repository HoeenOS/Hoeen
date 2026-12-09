#!/usr/bin/python3
"""Test only: hoeen-rgbd in Python and in C, each against a fake OpenRGB SDK server (protocol 4, made-up devices),
on the private session bus this runs on (rgbd.sh: dbus-run-session). Both go through the same steps; every packet the
server gets, every answer, every DevicesChanged and the kept settings after each step must be the same. Never the
real RGB server (a free port, not 6742) or systemd (rgbd.sh puts a fake systemctl first in PATH).

rgbd-compare.py PYTHON_RGBD C_RGBD WORKDIR"""

import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time

from gi.repository import Gio, GLib

PYTHON_RGBD, C_RGBD, WORK = sys.argv[1:4]
BUS_NAME = 'io.github.rettungsreifen.Rgb'
OBJECT_PATH = '/io/github/rettungsreifen/Rgb'
INTERFACE = 'io.github.rettungsreifen.Rgb1'
SYSTEMCTL_LOG = os.environ['HOEEN_TEST_SYSTEMCTL_LOG']

# ---------- the fake server ----------

SPEED, DIR_LR, BRIGHT, PER_LED, SPECIFIC, RANDOM = 1, 2, 16, 32, 64, 128
MODE_KEYS = ('speed_min', 'speed_max', 'brightness_min', 'brightness_max', 'colors_min', 'colors_max', 'speed',
             'brightness', 'direction', 'color_mode')


def mode(name, value, flags, color_mode=0, colors=(), colors_min=0, colors_max=0, speed=(0, 0, 0),
         brightness=(0, 0, 0), direction=0):
    return {'name': name, 'value': value, 'flags': flags, 'speed_min': speed[0], 'speed_max': speed[1],
            'brightness_min': brightness[0], 'brightness_max': brightness[1], 'colors_min': colors_min,
            'colors_max': colors_max, 'speed': speed[2], 'brightness': brightness[2], 'direction': direction,
            'color_mode': color_mode, 'colors': list(colors)}


def device(type_, name, location, modes, active, zones=(), leds=(), colors=(), serial='', vendor='', description='',
           version=''):
    return {'type': type_, 'name': name, 'vendor': vendor, 'description': description, 'version': version,
            'serial': serial, 'location': location, 'modes': modes, 'active_mode': active, 'zones': list(zones),
            'leds': list(leds), 'colors': list(colors)}


def devices():
    return [
        device(0, 'ASUS ROG STRIX B760-I', 'I2C: /dev/i2c-3, address 0x4E', [
            mode('Direct', 0xff, PER_LED, 1),
            mode('Off', 0, 0),
            mode('Static', 1, SPECIFIC | BRIGHT, 2, [0xff0000], 1, 1, brightness=(0, 255, 255)),
            mode('Breathing', 2, SPEED | BRIGHT | SPECIFIC | RANDOM, 2, [0xff, 0xff00], 1, 2, speed=(0, 4, 2),
                 brightness=(0, 255, 128)),
            mode('Spectrum Cycle', 4, SPEED | BRIGHT, 0, speed=(0, 4, 1), brightness=(0, 100, 100)),
            mode('Rainbow Wave', 5, SPEED | DIR_LR | BRIGHT, 0, speed=(4, 0, 2), brightness=(0, 100, 50)),
        ], 0, zones=[('Aura Addressable 1', 1, 0, 120, 4, None, [('Segment 1', 0, 0, 2), ('Segment 2', 0, 2, 2)]),
                     ('Aura Mainboard', 2, 4, 4, 4, (2, 2, [0, 1, 2, 3]), [])],
            leds=[f'Aura LED {i}' for i in range(8)], colors=[0x00ff00] * 8, serial='9876543210', vendor='ASUS',
            description='ASUS Aura USB', version='AULA3-6K75'),
        device(5, 'Razer Huntsman V2', 'HID: /dev/hidraw5', [
            mode('Direct', 0, PER_LED, 1),
            mode('Off', 1, 0),
            mode('Static', 2, SPECIFIC, 2, [0xffffff], 1, 1),
            mode('Breathing', 3, SPECIFIC | RANDOM, 2, [], 1, 2),
            mode('Spectrum Cycle', 4, 0),
            mode('Wave', 5, DIR_LR, 0, direction=1),
        ], 4, zones=[('Keyboard', 2, 6, 6, 6, (2, 3, [0, 1, 2, 3, 4, 5]), [])], leds=[f'Key: {k}' for k in 'QWERTY'],
            colors=[0] * 6, serial='PM2213H00001234', vendor='Razer', description='Razer Device'),
        device(1, 'Corsair Vengeance Pro RGB', 'I2C: /dev/i2c-0, address 0x58', [
            mode('Spectrum Cycle', 0, SPEED | BRIGHT, 0, speed=(1, 10, 5), brightness=(5, 5, 5)),
            mode('Rainbow', 1, 0),
            mode('Color Pulse', 2, SPECIFIC, 2, [], 2, 0),
            mode('Direct', 3, PER_LED, 1),
        ], 0, vendor='Corsair'),
        # a type this client doesn't know, two modes of one name (the last counts), "Pulse" for breathing
        device(99, 'Lüfter-Hub ✓', '', [
            mode('STATIC', 0, SPECIFIC, 2, [0x112233], 1, 1),
            mode('static', 1, 0),
            mode('Pulse', 2, SPECIFIC, 2, [1, 2, 3], 3, 3),
        ], 0, leds=['A', 'B'], colors=[5, 6]),
    ]


def hotplugged():
    return device(6, 'Razer Basilisk V3 Pro', 'BLE: AA:BB:CC:DD:EE:FF', [
        mode('Direct', 0, PER_LED, 1),
        mode('Static', 1, SPECIFIC | BRIGHT, 2, [0], 1, 1, brightness=(0, 100, 100)),
        mode('Breathing', 2, SPECIFIC, 2, [0], 1, 2),
        mode('Spectrum Cycle', 3, SPEED, 0, speed=(0, 2, 1)),
    ], 3, leds=['Logo', 'Scroll', 'Under'], colors=[0, 0, 0], vendor='Razer')


def text(value):
    raw = value.encode() + b'\0'
    return struct.pack('<H', len(raw)) + raw


def pack_mode(m):
    out = text(m['name']) + struct.pack('<iI', m['value'], m['flags'])
    out += struct.pack('<10I', *(m[k] for k in MODE_KEYS))
    return out + struct.pack('<H', len(m['colors'])) + b''.join(struct.pack('<I', c) for c in m['colors'])


def pack_device(d):
    out = struct.pack('<i', d['type'])
    for key in ('name', 'vendor', 'description', 'version', 'serial', 'location'):
        out += text(d[key])
    out += struct.pack('<Hi', len(d['modes']), d['active_mode'])
    out += b''.join(pack_mode(m) for m in d['modes'])
    out += struct.pack('<H', len(d['zones']))
    for name, zone_type, leds_min, leds_max, leds, matrix, segments in d['zones']:
        out += text(name) + struct.pack('<iIII', zone_type, leds_min, leds_max, leds)
        data = b''
        if matrix:
            height, width, cells = matrix
            data = struct.pack('<II', height, width) + b''.join(struct.pack('<I', c) for c in cells)
        out += struct.pack('<H', len(data)) + data
        out += struct.pack('<H', len(segments))
        for segment, segment_type, start, count in segments:
            out += text(segment) + struct.pack('<iII', segment_type, start, count)
    out += struct.pack('<H', len(d['leds']))
    for i, led in enumerate(d['leds']):
        out += text(led) + struct.pack('<I', i)
    out += struct.pack('<H', len(d['colors'])) + b''.join(struct.pack('<I', c) for c in d['colors'])
    return struct.pack('<I', len(out) + 4) + out


class Unpack:
    def __init__(self, data):
        self.data, self.pos = data, 0

    def take(self, fmt):
        value = struct.unpack_from(fmt, self.data, self.pos)
        self.pos += struct.calcsize(fmt)
        return value

    def text(self):
        (length,) = self.take('<H')
        raw = self.data[self.pos:self.pos + length]
        self.pos += length
        return raw.rstrip(b'\0').decode()


class FakeOpenRGB:
    """OpenRGB's SDK server as far as hoeen-rgbd uses it: what it gets is logged, modes and colors are kept."""

    def __init__(self, port=0, with_devices=True):
        self.devices = devices() if with_devices else []
        self.log = []
        self.clients = []
        self.lock = threading.Lock()
        self.listener = socket.create_server(('127.0.0.1', port))
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                sock, _ = self.listener.accept()
            except OSError:
                return
            with self.lock:
                self.clients.append(sock)
            threading.Thread(target=self._serve, args=(sock,), daemon=True).start()

    @staticmethod
    def _read(sock, length):
        data = b''
        while len(data) < length:
            chunk = sock.recv(length - len(data))
            if not chunk:
                raise OSError('closed')
            data += chunk
        return data

    def _send(self, sock, device, packet, payload=b''):
        sock.sendall(b'ORGB' + struct.pack('<III', device, packet, len(payload)) + payload)

    def _serve(self, sock):
        try:
            while True:
                header = self._read(sock, 16)
                assert header[:4] == b'ORGB'
                index, packet, size = struct.unpack('<III', header[4:])
                payload = self._read(sock, size) if size else b''
                with self.lock:
                    self.log.append([index, packet, payload.hex()])
                    self._handle(sock, index, packet, payload)
        except OSError:
            pass

    def _handle(self, sock, index, packet, payload):
        if packet == 40:   # protocol version: the server's
            self._send(sock, 0, 40, struct.pack('<I', 4))
        elif packet == 0:
            self._send(sock, 0, 0, struct.pack('<I', len(self.devices)))
        elif packet == 1:
            self._send(sock, index, 1, pack_device(self.devices[index]))
        elif packet == 150:
            data = struct.pack('<H', 2) + text('Gaming') + text('Ruhig')
            self._send(sock, 0, 150, struct.pack('<I', len(data) + 4) + data)
        elif packet == 152 and payload.rstrip(b'\0') == b'Gaming':
            for d in self.devices:
                d['active_mode'] = len(d['modes']) - 1
        elif packet == 1101:   # as RGBController::SetModeDescription
            r = Unpack(payload)
            r.take('<I')
            (mode_index,) = r.take('<i')
            m = {'name': r.text()}
            m['value'], m['flags'] = r.take('<iI')
            m.update(zip(MODE_KEYS, r.take('<10I')))
            (count,) = r.take('<H')
            m['colors'] = list(r.take(f'<{count}I')) if count else []
            d = self.devices[index]
            if 0 <= mode_index < len(d['modes']):
                d['modes'][mode_index] = m
                d['active_mode'] = mode_index
        elif packet == 1050:
            r = Unpack(payload)
            r.take('<I')
            (count,) = r.take('<H')
            colors = list(r.take(f'<{count}I'))
            d = self.devices[index]
            d['colors'][:len(colors)] = colors[:len(d['colors'])]

    def hotplug(self):
        """a device connected: the client is told the list changed"""
        with self.lock:
            self.devices.append(hotplugged())
            for sock in self.clients:
                try:
                    self._send(sock, 0, 100)
                except OSError:
                    pass

    def drop_clients(self):
        """as when OpenRGB is restarted: every connection ends"""
        with self.lock:
            for sock in self.clients:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                    sock.close()
                except OSError:
                    pass
            self.clients = []

    def stop(self):
        self.drop_clients()
        self.listener.close()


# ---------- driving hoeen-rgbd ----------

bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
signals = [0]
bus.signal_subscribe(None, INTERFACE, 'DevicesChanged', OBJECT_PATH, None, Gio.DBusSignalFlags.NONE,
                     lambda *_: signals.__setitem__(0, signals[0] + 1))


def wait(seconds):
    """time passes; signals arrive"""
    end = time.monotonic() + seconds
    context = GLib.MainContext.default()
    while time.monotonic() < end:
        while context.pending():
            context.iteration(False)
        time.sleep(0.02)
    while context.pending():
        context.iteration(False)


def has_owner():
    reply = bus.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'NameHasOwner',
                          GLib.Variant('(s)', (BUS_NAME,)), None, Gio.DBusCallFlags.NONE, 5000, None)
    return reply.unpack()[0]


def start(impl, config, port, env=None, args=()):
    command = [sys.executable, PYTHON_RGBD] if impl == 'py' else [C_RGBD]
    environment = dict(os.environ, XDG_CONFIG_HOME=config, HOEEN_RGB_KEEP_SERVER='1')
    environment.update(env or {})
    for key, value in list(environment.items()):
        if value is None:
            del environment[key]
    process = subprocess.Popen(command + ['--port', str(port), *args], env=environment,
                               stderr=open(os.path.join(WORK, f'{impl}.stderr'), 'a'))
    for _ in range(200):
        if has_owner():
            return process
        if process.poll() is not None:
            break
        time.sleep(0.05)
    raise SystemExit(f'{impl}: hoeen-rgbd did not start')


def stop(process):
    if process.poll() is None:
        process.terminate()
        process.wait(5)
    for _ in range(100):
        if not has_owner():
            return
        time.sleep(0.05)


def call(method, *args):
    signature = {'GetState': None, 'SetDevice': '(us)', 'SetAll': '(s)', 'LoadProfile': '(s)'}[method]
    try:
        reply = bus.call_sync(BUS_NAME, OBJECT_PATH, INTERFACE, method,
                              GLib.Variant(signature, args) if signature else None, None,
                              Gio.DBusCallFlags.NO_AUTO_START, 20000, None)
    except GLib.Error as e:
        return {'ok': False, 'error': e.message.split(f'{INTERFACE}.Error: ', 1)[-1]}
    return {'ok': True, 'state': json.loads(reply.unpack()[0]) if method == 'GetState' else None}


def kept(config):
    try:
        with open(os.path.join(config, 'hoeen-rgb', 'state.json')) as f:
            return json.load(f)
    except OSError:
        return None


def run_steps(steps, config, server):
    """each step's answer, the DevicesChanged signals since the step before, the kept settings after it"""
    results = []
    for step in steps:
        before = signals[0]
        if step[0] == 'wait':
            wait(step[1])
            result = {}
        elif step[0] == 'hotplug':
            server.hotplug()
            result = {}
        elif step[0] == 'restart server':
            server.drop_clients()
            result = {}
        else:
            result = call(*step[1:]) if step[0] in ('msg', 'fail') else call(*step)
            if step[0] == 'fail':
                result.pop('error', None)   # only that it fails: the two say the same in other words
            wait(0.1)
        result['step'] = [str(s) for s in step]
        result['signals'] = signals[0] - before
        result['kept'] = kept(config)
        results.append(result)
    return results


# steps as GNOME Settings' RGB page takes them (cc-rgb-panel.c, cc-rgb-device-page.c), and wrong ones
PANEL = [
    ('GetState',),
    ('SetAll', '{"off": true}'),
    ('SetAll', '{"on": true}'),              # nothing kept: white everywhere
    ('SetDevice', 0, '{"mode": 2, "color": "#ff8000"}'),
    ('SetDevice', 1, '{"mode": 0, "color": "#00ff00"}'),
    ('SetDevice', 0, '{"mode": 3, "color": "#123456", "speed": 3, "brightness": 999}'),
    ('SetDevice', 2, '{"color": "#abcdef"}'),
    ('SetDevice', 3, '{"mode": 0, "color": "#010203"}'),
    ('SetDevice', 2, '{"mode": 0, "brightness": 3}'),
    ('SetAll', '{"brightness": 37}'),
    ('SetAll', '{"effect": "rainbow"}'),
    ('SetAll', '{"effect": "breathing", "color": "#00ff80"}'),
    ('SetAll', '{"color": "#0000ff"}'),
    ('SetAll', '{"effect": "cycle", "brightness": 100}'),
    ('SetAll', '{"effect": "static"}'),
    ('SetAll', '{"brightness": 50.6}'),
    ('GetState',),
    ('SetAll', '{"off": true}'),
    ('GetState',),
    ('SetAll', '{"on": true}'),              # the kept settings come back
    ('msg', 'SetDevice', 9, '{}'),
    ('msg', 'SetDevice', 0, '{"mode": 99}'),
    ('msg', 'SetDevice', 0, '{"mode": -1, "color": "#ffffff"}'),
    ('fail', 'SetDevice', 0, '{"mode": 2, "color": "#zz0000"}'),
    ('fail', 'SetDevice', 0, '{"mode": 2, "brightness": "abc"}'),
    ('fail', 'SetAll', 'not json'),
    ('SetDevice', 0, '{"mode": 2, "color": "##00ff00", "brightness": "60", "speed": null}'),
    ('SetDevice', 1, '{"mode": 3, "color": "#FFAA00", "speed": 1.9}'),
    ('hotplug',),
    ('wait', 2.5),                           # looked at a second after the server said; the mouse gets "all"
    ('GetState',),
    ('restart server',),
    ('wait', 4.5),                           # reconnected after 3 s, the kept settings applied again
    ('GetState',),
    ('LoadProfile', 'Gaming'),
    ('GetState',),
    ('SetAll', '{"on": true}'),
    ('GetState',),
]

KEPT = {
    'devices': {
        'ASUS ROG STRIX B760-I|I2C: /dev/i2c-3, address 0x4E': {'mode': 'Breathing', 'color': '#336699', 'speed': 1,
                                                               'brightness': 50},
        'Razer Huntsman V2|PM2213H00001234': {'mode': 'Direct', 'color': '#ff00ff'},
        'Lüfter-Hub ✓|': {'mode': 'Pulse', 'color': '#808080'},
        'Gone|somewhere': {'mode': 'Static', 'color': '#ffffff'},
    },
    'profile': None, 'off': False, 'effect': 'breathing', 'all': {'color': '#00ffff', 'brightness': 80},
}


def phase_panel(impl):
    config = os.path.join(WORK, impl, 'panel')
    server = FakeOpenRGB()
    process = start(impl, config, server.port)
    results = run_steps(PANEL, config, server)
    stop(process)
    server.stop()
    return {'results': results, 'packets': server.log, 'devices': server.devices}


def phase_login(impl):
    """at login with settings kept (in the earlier MacTahoe folder): applied; a device that connects later too"""
    config = os.path.join(WORK, impl, 'login')
    os.makedirs(os.path.join(config, 'mactahoe-rgb'))
    with open(os.path.join(config, 'mactahoe-rgb', 'state.json'), 'w') as f:
        json.dump(KEPT, f)
    server = FakeOpenRGB()
    process = start(impl, config, server.port)
    results = run_steps([('wait', 1), ('GetState',), ('hotplug',), ('wait', 2.5), ('GetState',)], config, server)
    stop(process)
    server.stop()
    moved = not os.path.exists(os.path.join(config, 'mactahoe-rgb'))
    return {'results': results, 'packets': server.log, 'devices': server.devices, 'moved': moved}


def free_port():
    with socket.create_server(('127.0.0.1', 0)) as s:
        return s.getsockname()[1]


def phase_late(impl):
    """the RGB server starts after the service: it is tried every 2 s"""
    config = os.path.join(WORK, impl, 'late')
    os.makedirs(os.path.join(config, 'hoeen-rgb'))
    with open(os.path.join(config, 'hoeen-rgb', 'state.json'), 'w') as f:
        json.dump(dict(KEPT, off=True), f)
    port = free_port()
    process = start(impl, config, port)
    started = time.monotonic()
    first = run_steps([('GetState',)], config, None)
    wait(max(0, 1 - (time.monotonic() - started)))
    server = FakeOpenRGB(port)
    results = first + run_steps([('wait', 3.5), ('GetState',)], config, server)
    stop(process)
    server.stop()
    return {'results': results, 'packets': server.log, 'devices': server.devices}


def phase_dump(impl):
    config = os.path.join(WORK, impl, 'dump')
    command = [sys.executable, PYTHON_RGBD] if impl == 'py' else [C_RGBD]
    environment = dict(os.environ, XDG_CONFIG_HOME=config, HOEEN_RGB_KEEP_SERVER='1')
    server = FakeOpenRGB()
    out = subprocess.run(command + ['--port', str(server.port), '--dump'], env=environment, capture_output=True,
                         text=True, timeout=20)
    server.stop()
    down = subprocess.run(command + ['--port', str(free_port()), '--dump'], env=environment, capture_output=True,
                          text=True, timeout=20)
    return {'dump': json.loads(out.stdout), 'code': out.returncode, 'packets': server.log,
            'down': [down.returncode, down.stdout, down.stderr.strip()]}


def compare(name, py, c):
    if py == c:
        print(f'ok   {name}')
        return True
    print(f'FAIL {name}')
    if isinstance(py, list) and isinstance(c, list):
        for i, (a, b) in enumerate(zip(py, c)):
            if a != b:
                print(f'     first difference at {i}:\n       py: {json.dumps(a, ensure_ascii=False)[:1500]}\n'
                      f'       c:  {json.dumps(b, ensure_ascii=False)[:1500]}')
                break
        else:
            print(f'     lengths {len(py)} and {len(c)}')
    else:
        print(f'       py: {json.dumps(py, ensure_ascii=False)[:1500]}\n       c:  {json.dumps(c, ensure_ascii=False)[:1500]}')
    return False


def idle_case(name, state, keep, expect_exit, expect_stop):
    """C only (the Python one waits 90 s): where nothing glows, both RGB services go"""
    config = os.path.join(WORK, 'c', 'idle-' + name)
    if state:
        os.makedirs(os.path.join(config, 'hoeen-rgb'))
        with open(os.path.join(config, 'hoeen-rgb', 'state.json'), 'w') as f:
            json.dump(KEPT, f)
    if os.path.exists(SYSTEMCTL_LOG):
        os.unlink(SYSTEMCTL_LOG)
    server = FakeOpenRGB(with_devices=False)
    process = start('c', config, server.port, env={'HOEEN_RGB_NOTHING_TO_DO': '2',
                                                   'HOEEN_RGB_KEEP_SERVER': '1' if keep else None})
    try:
        process.wait(4)
    except subprocess.TimeoutExpired:
        pass
    exited = process.poll() is not None
    # asked before it ended (systemd ends what is left in a service's cgroup with it): the fake systemctl takes 0.3 s
    stopped = os.path.exists(SYSTEMCTL_LOG) and open(SYSTEMCTL_LOG).read().strip() == \
        '--user --no-block stop hoeen-rgb-server.service'
    stop(process)
    server.stop()
    good = exited == expect_exit and stopped == expect_stop
    print(f"{'ok  ' if good else 'FAIL'} nothing to do, {name}: {'ended' if exited else 'stays'}"
          f"{', the RGB server stopped' if stopped else ''}")
    return good


def main():
    good = True
    fake = os.path.dirname(SYSTEMCTL_LOG) + '/bin/systemctl'
    if shutil.which('systemctl') != fake or os.environ.get('XDG_RUNTIME_DIR', '').find(WORK) != 0:
        raise SystemExit('not isolated: the fake systemctl must come first, XDG_RUNTIME_DIR in the test folder')
    for phase in (phase_panel, phase_login, phase_late):
        py, c = phase('py'), phase('c')
        name = phase.__name__[6:]
        good &= compare(f'{name}: answers, signals and kept settings after each step', py['results'], c['results'])
        good &= compare(f'{name}: every packet the RGB server got ({len(py["packets"])})', py['packets'],
                        c['packets'])
        good &= compare(f'{name}: the devices as left', py['devices'], c['devices'])
        if 'moved' in py:
            good &= compare(f'{name}: the earlier folder moved over', [py['moved'], True], [c['moved'], True])
        with open(os.path.join(WORK, f'{name}.json'), 'w') as f:
            json.dump({'py': py, 'c': c}, f, indent=1, ensure_ascii=False)
    py, c = phase_dump('py'), phase_dump('c')
    good &= compare('--dump', [py['dump'], py['code'], py['packets']], [c['dump'], c['code'], c['packets']])
    good &= compare('--dump without a server', py['down'], c['down'])
    good &= idle_case('no devices, nothing kept', False, False, True, True)
    good &= idle_case('no devices, settings kept', True, False, False, False)
    good &= idle_case('no devices, server kept (tests)', False, True, True, False)
    sys.exit(0 if good else 1)


main()
