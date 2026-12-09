"""The hardware Vitals reads, read the same way: temperatures, voltages and fans of the kernel's hwmon chips (fans by
the names Hardware Hoeen's fan service gives them), the graphics card (NVIDIA through nvidia-smi, AMD through its
driver's files), the batteries UPower knows (mice, keyboards, headphones …), the disks and network interfaces."""

import glob
import json
import os
import shutil

import psutil
from gi.repository import Gio, GLib

GPU_CHIPS = ('amdgpu', 'radeon', 'nouveau', 'i915', 'xe')
# chips by what they are, for the lists' headings
CHIP_NAMES = {
    'coretemp': 'Processor', 'k10temp': 'Processor', 'zenpower': 'Processor', 'nvme': 'NVMe SSD',
    'jc42': 'Memory Module', 'acpitz': 'ACPI', 'gigabyte_wmi': 'Mainboard (Gigabyte WMI)', 'iwlwifi_1': 'Wi-Fi',
    'amdgpu': 'Graphics Card', 'nouveau': 'Graphics Card', 'i915': 'Graphics', 'xe': 'Graphics',
}


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def _number(path):
    value = _read(path)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class Hardware:
    def __init__(self):
        self.fan_names = {}
        # the temperature sensors' names on GNOME Settings' Fans page: "it8689/temp2" is "Chipset"
        self.sensor_names = {}
        self.gpu = None                 # the newest reading of the graphics card
        self.batteries = []
        self._nvidia = shutil.which('nvidia-smi')
        self._load_fan_names()

    # ---------- hwmon: temperatures, voltages, fans ----------

    def _load_fan_names(self):
        """the names of the fans in GNOME Settings' Fans page (Hardware Hoeen's fan service), when it runs"""
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
            reply = bus.call_sync('io.github.rettungsreifen.Fans', '/io/github/rettungsreifen/Fans',
                                  'io.github.rettungsreifen.Fans1', 'GetState', None, GLib.VariantType('(s)'),
                                  Gio.DBusCallFlags.NO_AUTO_START, 2000, None)
            state = json.loads(reply.unpack()[0])
            for sensor in state.get('sensors', []):
                if sensor.get('id') and sensor.get('label'):
                    self.sensor_names[sensor['id']] = sensor['label']
            for fan in state.get('fans', []):
                chip, _slash, pwm = fan.get('id', '').partition('/pwm')
                name = (fan.get('settings') or {}).get('name') or fan.get('default_name')
                if chip and pwm.isdigit() and name:
                    self.fan_names[(chip, int(pwm))] = name
        except (GLib.Error, ValueError):
            pass

    def _fan_label(self, chip, number):
        chip = chip.split('_')[0] if chip.startswith('it') else chip
        if (chip, number) in self.fan_names:
            return self.fan_names[(chip, number)]
        if chip in GPU_CHIPS:
            return 'Graphics Card Fan' if number == 1 else f'Graphics Card Fan {number}'
        return 'CPU Fan' if number == 1 else f'System Fan {number - 1}'

    def hwmon(self):
        """{'temperature'|'voltage'|'fan': [(chip heading, label, value)]}"""
        found = {'temperature': [], 'voltage': [], 'fan': []}
        bases = sorted(glob.glob('/sys/class/hwmon/hwmon*'), key=lambda b: int(b.rsplit('hwmon', 1)[1] or 0))
        chips = [_read(f'{b}/name') or _read(f'{b}/device/name') or os.path.basename(b) for b in bases]
        seen = {}
        for base, chip in zip(bases, chips):
            # the fan service's id of the chip: "it8689" for "it8689_90040607", "jc42-2" for the second jc42
            service_chip = chip.split('_')[0] if chip.startswith('it8') else chip
            if chips.count(chip) > 1:
                seen[chip] = seen.get(chip, 0) + 1
                service_chip = f'{chip}-{seen[chip]}'
            # the mainboard's Super I/O chip (ITE, Nuvoton, Fintek, Winbond) by what it is
            heading = 'Mainboard' if chip.startswith(('it8', 'nct6', 'f71', 'w83')) else CHIP_NAMES.get(chip, chip)
            for path in sorted(glob.glob(f'{base}/*_input'), key=lambda p: (len(p), p)):
                kind, _u, rest = os.path.basename(path).partition('_')
                prefix = ''.join(c for c in kind if c.isalpha())
                number = int(''.join(c for c in kind if c.isdigit()) or 0)
                value = _number(path)
                if value is None:
                    continue
                label = _read(f'{base}/{kind}_label')
                if prefix == 'temp':
                    # nothing measured (an unused sensor reads 0, some -128)
                    if value <= 0:
                        continue
                    named = self.sensor_names.get(f'{service_chip}/temp{number}')
                    found['temperature'].append((heading, named or label or f'Temperature {number}', value / 1000))
                elif prefix == 'in':
                    found['voltage'].append((heading, label or f'Voltage {number}', value / 1000))
                elif prefix == 'fan':
                    found['fan'].append((heading, self._fan_label(chip, number), value))
        return found

    # ---------- the graphics card ----------

    def read_gpu(self, done):
        """reads the graphics card in the background; done() when self.gpu is new"""
        if self._nvidia:
            fields = 'name,utilization.gpu,temperature.gpu,memory.used,memory.total,power.draw,fan.speed,clocks.gr'
            try:
                process = Gio.Subprocess.new([self._nvidia, f'--query-gpu={fields}', '--format=csv,noheader,nounits'],
                                             Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
            except GLib.Error:
                self._nvidia = None
                return

            def finished(process, result):
                try:
                    _ok, out, _err = process.communicate_utf8_finish(result)
                    values = [v.strip() for v in out.splitlines()[0].split(',')]
                    number = lambda v: float(v) if v.replace('.', '', 1).isdigit() else None  # noqa: E731
                    self.gpu = {'name': values[0], 'usage': number(values[1]), 'temperature': number(values[2]),
                                'memory_used': (number(values[3]) or 0) * 1024 * 1024,
                                'memory_total': (number(values[4]) or 0) * 1024 * 1024,
                                'power': number(values[5]), 'fan': number(values[6]), 'clock': number(values[7])}
                except (GLib.Error, IndexError, ValueError):
                    self.gpu = None
                done()
            process.communicate_utf8_async(None, None, finished)
            return
        # AMD's driver tells its load and memory in its device folder
        for card in sorted(glob.glob('/sys/class/drm/card[0-9]')):
            device = f'{card}/device'
            usage = _number(f'{device}/gpu_busy_percent')
            if usage is None:
                continue
            temps = [_number(p) for p in glob.glob(f'{device}/hwmon/hwmon*/temp1_input')]
            power = [_number(p) for p in glob.glob(f'{device}/hwmon/hwmon*/power1_average')]
            self.gpu = {'name': 'Graphics Card', 'usage': usage,
                        'temperature': temps[0] / 1000 if temps and temps[0] else None,
                        'memory_used': _number(f'{device}/mem_info_vram_used') or 0,
                        'memory_total': _number(f'{device}/mem_info_vram_total') or 0,
                        'power': power[0] / 1e6 if power and power[0] else None, 'fan': None, 'clock': None}
            break
        done()

    # ---------- batteries ----------

    def read_batteries(self):
        """the batteries UPower knows: [(name, percent, charging, kind)]"""
        batteries = []
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
            paths = bus.call_sync('org.freedesktop.UPower', '/org/freedesktop/UPower', 'org.freedesktop.UPower',
                                  'EnumerateDevices', None, GLib.VariantType('(ao)'), Gio.DBusCallFlags.NONE, 2000,
                                  None).unpack()[0]
            for path in paths:
                props = bus.call_sync('org.freedesktop.UPower', path, 'org.freedesktop.DBus.Properties', 'GetAll',
                                      GLib.Variant('(s)', ('org.freedesktop.UPower.Device',)),
                                      GLib.VariantType('(a{sv})'), Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]
                # line power (type 1) has no battery; a battery that isn't there neither
                if props.get('Type') == 1 or not props.get('IsPresent', True):
                    continue
                name = props.get('Model') or ('Battery' if props.get('PowerSupply') else 'Device')
                batteries.append((name.strip(), props.get('Percentage', 0.0), props.get('State') == 1,
                                  props.get('Type', 0)))
        except GLib.Error:
            pass
        self.batteries = batteries
        return batteries


def disks():
    """the mounted disks: [(mount point, device, used, total)], the system's first"""
    seen, result = set(), []
    for part in psutil.disk_partitions(all=False):
        if part.device in seen or part.fstype in ('squashfs', 'tmpfs', 'overlay') or '/snap/' in part.mountpoint:
            continue
        seen.add(part.device)
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        result.append((part.mountpoint, part.device, usage.used, usage.total))
    return sorted(result, key=lambda d: (d[0] != '/', d[0]))


def interfaces():
    """the network interfaces that are up, with their addresses: [(name, [addresses])]"""
    stats = psutil.net_if_stats()
    result = []
    for name, addresses in psutil.net_if_addrs().items():
        if name == 'lo' or not stats.get(name) or not stats[name].isup:
            continue
        shown = [a.address.split('%')[0] for a in addresses if a.family in (2, 10)]
        result.append((name, shown))
    return sorted(result)
