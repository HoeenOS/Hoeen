#!/usr/bin/python3
"""Test only: a readable summary of measure.py's JSON: report.py hoeen-measure.json"""

import json
import re
import sys
from collections import defaultdict

data = json.load(open(sys.argv[1]))
MB = 1024


def group(process):
    """which part of the system a process belongs to"""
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


def table(rows, header):
    widths = [max(len(str(r[i])) for r in rows + [header]) for i in range(len(header))]
    line = lambda r: '  '.join(str(v).rjust(w) if i else str(v).ljust(w) for i, (v, w) in enumerate(zip(r, widths)))
    print(line(header))
    for r in rows:
        print(line(r))
    print()


mem = data['meminfo_rest']
print('== Speicher in Ruhe (nach dem Anmelden, Terminal offen)')
used = mem['MemTotal'] - mem['MemAvailable']
print(f"belegt {used / MB:.0f} MB von {mem['MemTotal'] / MB:.0f} MB; davon Cache {mem['Cached'] / MB:.0f} MB, "
      f"Kernel-Slab {mem['Slab'] / MB:.0f} MB, Shmem {mem['Shmem'] / MB:.0f} MB; Swap benutzt "
      f"{(mem['SwapTotal'] - mem['SwapFree']) / MB:.0f} MB")
processes = data['memory_rest']
groups = defaultdict(lambda: [0, 0])
for p in processes:
    groups[group(p)][0] += p['pss_kb']
    groups[group(p)][1] += 1
total = sum(v[0] for v in groups.values())
table([(g, f'{v[0] / MB:.0f} MB', v[1]) for g, v in sorted(groups.items(), key=lambda kv: -kv[1][0])] +
      [('zusammen (PSS)', f'{total / MB:.0f} MB', sum(v[1] for v in groups.values()))], ('Teil', 'PSS', 'Prozesse'))
by_name = defaultdict(lambda: [0, 0])
for p in processes:
    by_name[p['name']][0] += p['pss_kb']
    by_name[p['name']][1] += 1
table([(n, f'{v[0] / MB:.1f} MB', v[1]) for n, v in sorted(by_name.items(), key=lambda kv: -kv[1][0])[:30]],
      ('Prozess', 'PSS', 'Anzahl'))

idle = data['idle']
t = idle['totals']
print(f"== Leerlauf {t['seconds']:.0f} s: CPU {t['cpu_percent']:.2f} % (aller Kerne), {t['ctxt_per_s']:.0f} "
      f"Kontextwechsel/s, {t['intr_per_s']:.0f} Interrupts/s, Platte geschrieben {t['disk_written_kb']} KB, "
      f"gelesen {t['disk_read_kb']} KB, Netz {t['net_rx_kb']} KB rein / {t['net_tx_kb']} KB raus")
table([(p['name'], f"{p['cpu_s']:.2f} s", f"{100 * p['cpu_s'] / t['seconds']:.2f} %", f"{p['wakeups_per_s']:.1f}")
       for p in idle['processes'][:25]], ('Prozess', 'CPU-Zeit', 'CPU', 'Aufwachen/s'))

print('== Dienste')
s = data['services']
print(f"System: {len(s['system'])} laufend, Benutzer: {len(s['user'])} laufend")
for line in s['system'] + s['user']:
    if 'hoeen' in line:
        print('  ', re.sub(r'\s+', ' ', line)[:110])
print('Timer:')
for line in s['timers'] + s['user_timers']:
    print('  ', re.sub(r'\s+', ' ', line)[:150])
print()

print('== Start')
print(data['boot']['analyze'])
for line in data['boot']['blame'][:12]:
    print('  ', line.strip())
print()

print('== Platte')
d = data['disk']
print(d['df'])
print('Home:', d['home'], '| Journal:', d['journal'], '| ostree:', d['ostree_repo'], '| /var ohne Home:', d['var'])
print()

print('== Apps (einzeln gestartet, nach 10 s gemessen, 15 s offen und unberührt)')
table([(a['id'].split('.')[-1], f"{a['memory']['pss_kb'] / MB:.0f} MB", f"{a['memory']['rss_kb'] / MB:.0f} MB",
        f"{a.get('idle_cpu_s', 0):.2f} s", f"{a.get('idle_wakeups_per_s', 0):.1f}",
        ', '.join(a['started_with_it'])[:60] or '-') for a in data['apps']],
      ('App', 'PSS', 'RSS', 'CPU 15 s', 'Aufw./s', 'mitgestartet'))

sh = data['shell']
cpu = lambda ps: sum(p['cpu_s'] for p in ps)
wake = lambda ps: sum(p['wakeups_per_s'] for p in ps)
print('== GNOME Shell 60 s in Ruhe')
print(f"mit unseren Erweiterungen: {cpu(sh['with']):.2f} s CPU, {wake(sh['with']):.1f} Aufwachen/s")
print(f"ohne Erweiterungen:        {cpu(sh['without']):.2f} s CPU, {wake(sh['without']):.1f} Aufwachen/s")
print(f"Speicher (PSS) ohne: {sh['memory_without']['pss_kb'] / MB:.0f} MB, wieder mit: "
      f"{sh['memory_after_back_on']['pss_kb'] / MB:.0f} MB")
