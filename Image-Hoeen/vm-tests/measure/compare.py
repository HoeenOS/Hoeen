#!/usr/bin/python3
"""Test only: two of measure.py's results side by side: compare.py before.json after.json"""

import json
import sys
from collections import defaultdict


def group(process):
    """which part of the system a process belongs to (as report.py groups them)"""
    name, cmd = process.get('name', ''), process.get('cmd', '')
    if process.get('kernel'):
        return 'Kernel'
    if 'hoeen' in cmd or 'rettungsreifen' in cmd or name.startswith('hoeen'):
        return 'Hoeen (unsere Dienste/Apps)'
    if name in ('gnome-shell', 'Xwayland', 'mutter-x11-frames') or name.startswith('gjs'):
        return 'GNOME Shell'
    if name.startswith(('gsd-', 'gnome-', 'gvfs', 'evolution', 'at-spi', 'xdg-', 'dconf', 'ibus', 'goa', 'localsearch',
                        'tracker', 'gcr', 'gdm', 'org.gnome', 'pipewire', 'wireplumber', 'mutter')):
        return 'GNOME-Dienste'
    return 'System (systemd, Netz, Treiber …)'


before, after = (json.load(open(path)) for path in sys.argv[1:3])
MB = 1024


def used(data):
    mem = data['meminfo_rest']
    return (mem['MemTotal'] - mem['MemAvailable']) / MB


def by(data, key):
    out = defaultdict(int)
    for p in data['memory_rest']:
        out[key(p)] += p['pss_kb']
    return out


def row(name, a, b, unit='MB', digits=0):
    change = b - a
    print(f'{name:38} {a:9.{digits}f} {b:9.{digits}f} {change:+9.{digits}f} {unit}')


print(f"{'':38} {'vorher':>9} {'nachher':>9} {'Änderung':>9}")
print('== Speicher in Ruhe')
row('belegt (MemTotal − MemAvailable)', used(before), used(after))
total_a, total_b = (sum(p['pss_kb'] for p in d['memory_rest']) / MB for d in (before, after))
row('alle Prozesse (PSS)', total_a, total_b)
row('Prozesse (Anzahl)', len(before['memory_rest']), len(after['memory_rest']), '')
ga, gb = by(before, group), by(after, group)
for name in sorted(set(ga) | set(gb), key=lambda n: -ga.get(n, 0)):
    row('  ' + name, ga.get(name, 0) / MB, gb.get(name, 0) / MB)

print('== größte Änderungen je Prozess (PSS)')
na, nb = by(before, lambda p: p['name']), by(after, lambda p: p['name'])
changes = sorted(set(na) | set(nb), key=lambda n: abs(nb.get(n, 0) - na.get(n, 0)), reverse=True)
for name in changes[:25]:
    row('  ' + name, na.get(name, 0) / MB, nb.get(name, 0) / MB, 'MB', 1)

print('== Leerlauf')
ta, tb = before['idle']['totals'], after['idle']['totals']
row('CPU aller Kerne', ta['cpu_percent'], tb['cpu_percent'], '%', 2)
row('Kontextwechsel/s', ta['ctxt_per_s'], tb['ctxt_per_s'], '/s')
row('Platte geschrieben (in der Messzeit)', ta['disk_written_kb'] / 1024, tb['disk_written_kb'] / 1024, 'MB', 1)
row('laufende Dienste (System)', len(before['services']['system']), len(after['services']['system']), '')
row('laufende Dienste (Benutzer)', len(before['services']['user']), len(after['services']['user']), '')

print('== Apps (PSS nach 10 s)')
apps_b = {a['id']: a for a in after['apps']}
for app in before['apps']:
    other = apps_b.get(app['id'])
    if other:
        row('  ' + app['id'].split('.')[-1], app['memory']['pss_kb'] / MB, other['memory']['pss_kb'] / MB)

sh_a, sh_b = before['shell'], after['shell']
cpu = lambda ps: sum(p['cpu_s'] for p in ps)
print('== GNOME Shell 60 s in Ruhe')
row('mit Erweiterungen (CPU-Sekunden)', cpu(sh_a['with']), cpu(sh_b['with']), 's', 2)
