#!/usr/bin/python3
"""Test only: what Hoeen uses, measured in a running session (the test VM): memory (PSS) of every process at rest,
CPU, wake-ups, disk writes and network over minutes of doing nothing, the services and timers that run, the boot,
the disk, then each of our apps alone (started, measured, closed), and GNOME Shell's CPU with and without the
extensions. Run as the user in the session, right after logging in:

    SUDO_PASSWORD=… measure.py [URL]     (sudo only for the memory of other users' processes and the system's disk)

Writes the results as JSON to URL with PUT (e.g. a server on the host), or to ./hoeen-measure.json."""

import json
import os
import signal
import subprocess
import sys
import time
import urllib.request

HZ = os.sysconf('SC_CLK_TCK')
PAGE = os.sysconf('SC_PAGE_SIZE')
SETTLE = int(os.environ.get('SETTLE', 120))        # after the login, before measuring
IDLE = int(os.environ.get('IDLE', 180))            # the window of doing nothing
APP_START = 10                                    # seconds an app gets to start before it is measured
APP_IDLE = 15                                     # seconds of the app open and untouched
APPS = ['io.github.rettungsreifen.Files', 'io.github.rettungsreifen.TextEditor', 'io.github.rettungsreifen.Calculator',
        'io.github.rettungsreifen.Clock', 'io.github.rettungsreifen.Calendar', 'io.github.rettungsreifen.Weather',
        'io.github.rettungsreifen.Reminders', 'io.github.rettungsreifen.Notes', 'io.github.rettungsreifen.Preview',
        'io.github.rettungsreifen.Player', 'io.github.rettungsreifen.Contacts', 'io.github.rettungsreifen.Backup',
        'io.github.rettungsreifen.Chess', 'io.github.rettungsreifen.Fusion', 'io.github.rettungsreifen.DiskUtility',
        'io.github.rettungsreifen.Vitals', 'io.github.rettungsreifen.Passwords', 'org.gnome.Settings']
ME = os.getuid()
SELF = os.getpid()
results = {'started': time.strftime('%Y-%m-%d %H:%M:%S')}


def log(*args):
    print(time.strftime('%H:%M:%S'), *args, flush=True)


def run(*argv, root=False):
    if root:
        argv = ('sudo', '-S', '-p', '') + argv
    done = subprocess.run(argv, capture_output=True, text=True,
                          input=(os.environ.get('SUDO_PASSWORD', '') + '\n') if root else None)
    return done.stdout.strip()


# ---------- processes

def pids():
    return [int(p) for p in os.listdir('/proc') if p.isdigit()]


def read(path):
    try:
        with open(path, 'rb') as f:
            return f.read().decode(errors='replace')
    except OSError:
        return None


def describe(pid):
    """name (a Python program by its script), owner, parent, command line; None when gone"""
    stat = read(f'/proc/{pid}/stat')
    status = read(f'/proc/{pid}/status')
    if stat is None or status is None:
        return None
    comm = stat[stat.index('(') + 1:stat.rindex(')')]
    fields = stat[stat.rindex(')') + 2:].split()
    cmdline = (read(f'/proc/{pid}/cmdline') or '').split('\0')
    cmdline = [c for c in cmdline if c]
    name = comm
    if cmdline and os.path.basename(cmdline[0]).startswith('python') and len(cmdline) > 1:
        name = os.path.basename(next((c for c in cmdline[1:] if not c.startswith('-')), cmdline[1]))
    uid = int(next(line.split()[1] for line in status.splitlines() if line.startswith('Uid:')))
    return {'pid': pid, 'name': name, 'uid': uid, 'ppid': int(fields[1]), 'kernel': not cmdline,
            'cmd': ' '.join(cmdline)[:200]}


def cpu_of(pid):
    stat = read(f'/proc/{pid}/stat')
    status = read(f'/proc/{pid}/status')
    if stat is None or status is None:
        return None
    fields = stat[stat.rindex(')') + 2:].split()
    switches = sum(int(line.split()[1]) for line in status.splitlines() if 'ctxt_switches:' in line)
    return int(fields[11]) + int(fields[12]), switches


def system_counters():
    stat = read('/proc/stat').splitlines()
    cpu = [int(v) for v in stat[0].split()[1:]]
    counters = {'cpu_busy': sum(cpu) - cpu[3] - cpu[4], 'cpu_all': sum(cpu)}
    for line in stat:
        if line.startswith(('ctxt', 'intr')):
            counters[line.split()[0]] = int(line.split()[1])
    written = read_sectors = 0
    for line in read('/proc/diskstats').splitlines():
        parts = line.split()
        if parts[2].startswith(('vd', 'sd', 'nvme')) and not parts[2][-1].isdigit() or parts[2].endswith('n1'):
            read_sectors += int(parts[5])
            written += int(parts[9])
    counters['disk_read_kb'], counters['disk_written_kb'] = read_sectors // 2, written // 2
    rx = tx = 0
    for line in read('/proc/net/dev').splitlines()[2:]:
        name, data = line.split(':', 1)
        if name.strip() != 'lo':
            rx += int(data.split()[0])
            tx += int(data.split()[8])
    counters['net_rx_kb'], counters['net_tx_kb'] = rx // 1024, tx // 1024
    return counters


def window(seconds, only=None):
    """what every process (or those in only) did in so many seconds of nobody touching anything"""
    def sample():
        out = {}
        for pid in (only or pids()):
            value = cpu_of(pid)
            if value:
                out[pid] = value
        return out
    before, counters_before, start = sample(), system_counters(), time.monotonic()
    time.sleep(seconds)
    after, counters_after, elapsed = sample(), system_counters(), time.monotonic() - start
    processes = []
    for pid, (ticks, switches) in after.items():
        if pid in before:
            d_ticks, d_switches = ticks - before[pid][0], switches - before[pid][1]
            if d_ticks or d_switches:
                info = describe(pid) or {'pid': pid, 'name': '?'}
                processes.append({**info, 'cpu_s': d_ticks / HZ, 'wakeups_per_s': d_switches / elapsed})
    processes.sort(key=lambda p: (p['cpu_s'], p['wakeups_per_s']), reverse=True)
    totals = {k: counters_after[k] - counters_before[k] for k in counters_after}
    totals['cpu_percent'] = 100 * totals.pop('cpu_busy') / max(1, totals.pop('cpu_all'))
    totals['seconds'] = elapsed
    totals['ctxt_per_s'] = totals.pop('ctxt') / elapsed
    totals['intr_per_s'] = totals.pop('intr') / elapsed
    return {'totals': totals, 'processes': processes}


PSS_DUMP = r'''
import json, os
out = {}
for p in os.listdir('/proc'):
    if not p.isdigit():
        continue
    try:
        with open(f'/proc/{p}/smaps_rollup') as f:
            values = {l.split(':')[0]: int(l.split()[1]) for l in f if l.split(':')[0] in ('Rss', 'Pss', 'Pss_Anon', 'Swap')}
        out[p] = values
    except (OSError, ValueError, IndexError):
        pass
print(json.dumps(out))
'''


def memory_of_all():
    """PSS (each shared page split among those sharing it) of every process, in KB"""
    dump = run('python3', '-c', PSS_DUMP, root=True)
    try:
        values = json.loads(dump)
    except ValueError:
        values = {}
    processes = []
    for pid, value in values.items():
        info = describe(int(pid))
        if info and value.get('Pss'):
            processes.append({**info, 'pss_kb': value['Pss'], 'rss_kb': value.get('Rss', 0),
                              'anon_kb': value.get('Pss_Anon', 0), 'swap_kb': value.get('Swap', 0)})
    processes.sort(key=lambda p: p['pss_kb'], reverse=True)
    return processes


def meminfo():
    return {line.split(':')[0]: int(line.split()[1]) for line in read('/proc/meminfo').splitlines()}


# ---------- the parts

def boot():
    return {'analyze': run('systemd-analyze'), 'blame': run('systemd-analyze', 'blame', '--no-pager').splitlines()[:20],
            'uptime_s': float(read('/proc/uptime').split()[0])}


def services():
    def units(*extra):
        return run('systemctl', *extra, 'list-units', '--type=service', '--state=running', '--no-pager', '--plain',
                   '--no-legend').splitlines()
    return {'system': units(), 'user': units('--user'),
            'timers': run('systemctl', 'list-timers', '--no-pager', '--no-legend').splitlines(),
            'user_timers': run('systemctl', '--user', 'list-timers', '--no-pager', '--no-legend').splitlines()}


def disk():
    return {'df': run('df', '-h', '--output=target,fstype,size,used,avail', '/', '/sysroot', '/var', '/var/home'),
            'home': run('du', '-sh', os.path.expanduser('~')),
            'journal': run('journalctl', '--disk-usage'),
            'ostree_repo': run('du', '-sh', '/sysroot/ostree/repo', root=True),
            'var': run('du', '-sh', '--exclude=/var/home', '/var', root=True),
            'deployments': run('rpm-ostree', 'status')}


def mine():
    return {pid for pid in pids() if (describe(pid) or {}).get('uid') == ME}


def tree(root, infos):
    family, todo = set(), [root]
    while todo:
        pid = todo.pop()
        family.add(pid)
        todo += [p for p, info in infos.items() if info['ppid'] == pid and p not in family]
    return family


def pss_of(pids_):
    total = {'pss_kb': 0, 'rss_kb': 0}
    for pid in pids_:
        text = read(f'/proc/{pid}/smaps_rollup') or ''
        for line in text.splitlines():
            key = line.split(':')[0]
            if key == 'Pss':
                total['pss_kb'] += int(line.split()[1])
            elif key == 'Rss':
                total['rss_kb'] += int(line.split()[1])
    return total


def app(desktop_id):
    """an app alone: started, after APP_START seconds its memory, then APP_IDLE seconds untouched, then closed"""
    before = mine()
    executable = run('grep', '-m1', '^Exec=', f'/usr/share/applications/{desktop_id}.desktop').split('=', 1)[-1]
    executable = os.path.basename(executable.split()[0]) if executable else desktop_id
    started = time.monotonic()
    launcher = subprocess.Popen(['gtk-launch', desktop_id], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(APP_START)
    launcher.wait()
    new = mine() - before - {launcher.pid, SELF}
    infos = {pid: info for pid in new if (info := describe(pid))}
    main = [pid for pid, info in infos.items() if executable in info['cmd'] or executable == info['name']]
    family = set()
    for pid in main:
        family |= tree(pid, infos)
    others = {pid: infos[pid]['name'] for pid in new - family if pid in infos}
    result = {'id': desktop_id, 'executable': executable, 'found': bool(main),
              'memory': pss_of(family), 'processes': sorted(infos[p]['name'] for p in family if p in infos),
              'started_with_it': sorted(set(others.values())), 'others_memory': pss_of(others)}
    if family:
        idle = window(APP_IDLE, only=family)
        result['idle_cpu_s'] = sum(p['cpu_s'] for p in idle['processes'])
        result['idle_wakeups_per_s'] = sum(p['wakeups_per_s'] for p in idle['processes'])
    for pid in family:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    time.sleep(3)
    result['seconds'] = time.monotonic() - started
    log(desktop_id, result['memory'], 'cpu', round(result.get('idle_cpu_s', 0), 2))
    return result


def shell_with_and_without_extensions():
    """GNOME Shell's CPU and wake-ups at rest, with our extensions and with all extensions off (switched back on after)"""
    shell = [p for p in pids() if (describe(p) or {}).get('name') == 'gnome-shell' and describe(p)['uid'] == ME]
    out = {}
    out['with'] = window(60, only=shell)['processes']
    run('gsettings', 'set', 'org.gnome.shell', 'disable-user-extensions', 'true')
    time.sleep(30)
    out['without'] = window(60, only=shell)['processes']
    out['memory_without'] = pss_of(shell)
    run('gsettings', 'set', 'org.gnome.shell', 'disable-user-extensions', 'false')
    time.sleep(20)
    out['memory_after_back_on'] = pss_of(shell)
    return out


def main():
    log('measuring; settling for', SETTLE, 's')
    results['boot'] = boot()
    time.sleep(SETTLE)
    log('memory at rest')
    results['meminfo_rest'] = meminfo()
    results['memory_rest'] = memory_of_all()
    results['pressure'] = {k: read(f'/proc/pressure/{k}') for k in ('cpu', 'memory', 'io')}
    log('doing nothing for', IDLE, 's')
    results['idle'] = window(IDLE)
    results['services'] = services()
    log('disk')
    results['disk'] = disk()
    results['apps'] = [app(desktop_id) for desktop_id in APPS]
    log('the shell with and without extensions')
    results['shell'] = shell_with_and_without_extensions()
    results['finished'] = time.strftime('%Y-%m-%d %H:%M:%S')
    data = json.dumps(results, indent=1).encode()
    target = sys.argv[1] if len(sys.argv) > 1 else None
    if target:
        urllib.request.urlopen(urllib.request.Request(target, data=data, method='PUT'), timeout=30)
        log('sent to', target)
    else:
        with open('hoeen-measure.json', 'wb') as f:
            f.write(data)
        log('written: hoeen-measure.json')


if __name__ == '__main__':
    main()
