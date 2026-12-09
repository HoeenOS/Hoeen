#!/usr/bin/python3
"""Test only (in the VM, as the user, in the session): what Firefox uses. Firefox is started once with the user's
profile (extensions the policies install get installed, uBlock fetches its filter lists), then each run on a fresh
copy of that profile: one empty tab, and twice a fixed set of everyday pages (news with ads, video, encyclopedia,
code, shop). Measured: the memory (PSS) of all Firefox processes by kind, CPU while loading and at rest, the data
received. Results to the host: ffmeasure.py LABEL [URL] (PUT to URL/ff-LABEL.json, vmserve.py)."""

import configparser
import json
import os
import shutil
import signal
import subprocess
import sys
import time

LABEL = sys.argv[1] if len(sys.argv) > 1 else 'run'
UPLOAD = sys.argv[2] if len(sys.argv) > 2 else 'http://10.0.2.2:8765/upload'
PAGES = [
    'https://www.spiegel.de/',
    'https://www.bild.de/',
    'https://www.chefkoch.de/',
    'https://www.t-online.de/',
    'https://www.youtube.com/',
    'https://de.wikipedia.org/wiki/Linux',
    'https://github.com/',
    'https://www.amazon.de/',
]
HZ = os.sysconf('SC_CLK_TCK')
WARMUP = int(os.environ.get('FFM_WARMUP', 45))   # the first start: extensions installed, uBlock's lists compiled


def log(*args):
    print(time.strftime('%H:%M:%S'), *args, flush=True)


def firefox_pids():
    out = []
    for pid in os.listdir('/proc'):
        if not pid.isdigit():
            continue
        try:
            exe = os.readlink(f'/proc/{pid}/exe')
        except OSError:
            continue
        if '/firefox/' in exe:
            out.append(int(pid))
    return out


def info(pid):
    try:
        comm = open(f'/proc/{pid}/comm').read().strip()
        pss = int(next(line.split()[1] for line in open(f'/proc/{pid}/smaps_rollup') if line.startswith('Pss:')))
        fields = open(f'/proc/{pid}/stat').read().rsplit(')', 1)[1].split()
        return {'comm': comm, 'pss_kb': pss, 'cpu_ticks': int(fields[11]) + int(fields[12])}
    except (OSError, StopIteration, ValueError):
        return None


def snapshot():
    procs = {pid: info(pid) for pid in firefox_pids()}
    return {pid: p for pid, p in procs.items() if p}


def memory(procs):
    kinds = {}
    for p in procs.values():
        kind = kinds.setdefault(p['comm'], {'count': 0, 'pss_kb': 0})
        kind['count'] += 1
        kind['pss_kb'] += p['pss_kb']
    return {'total_pss_kb': sum(p['pss_kb'] for p in procs.values()), 'processes': len(procs), 'kinds': kinds}


def cpu_seconds(procs):
    return sum(p['cpu_ticks'] for p in procs.values()) / HZ


def received():
    total = 0
    for line in open('/proc/net/dev').readlines()[2:]:
        name, data = line.split(':', 1)
        if name.strip() != 'lo':
            total += int(data.split()[0])
    return total


def main_pid():
    pids = set(firefox_pids())
    for pid in pids:
        try:
            ppid = int(open(f'/proc/{pid}/stat').read().rsplit(')', 1)[1].split()[1])
        except OSError:
            continue
        if ppid not in pids:
            return pid
    return None


def stop():
    pid = main_pid()
    if pid:
        os.kill(pid, signal.SIGTERM)
    for _ in range(60):
        if not firefox_pids():
            return
        time.sleep(0.5)
    for pid in firefox_pids():
        os.kill(pid, signal.SIGKILL)
    time.sleep(1)


def default_profile():
    for base in (os.path.expanduser('~/.mozilla/firefox'), os.path.expanduser('~/.config/mozilla/firefox')):
        ini = os.path.join(base, 'profiles.ini')
        if os.path.exists(ini):
            config = configparser.ConfigParser()
            config.read(ini)
            for section in config.sections():
                if config[section].get('Default') == '1' or section.startswith('Install'):
                    path = config[section].get('Path') or config[section].get('Default')
                    if path:
                        return path if path.startswith('/') else os.path.join(base, path)
    raise SystemExit('no Firefox profile')


def start(profile, urls):
    return subprocess.Popen(['firefox', '--no-remote', '--profile', profile, *urls],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def fresh_copy(profile, name):
    target = f'/tmp/ffm-{name}'
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(profile, target, symlinks=True, ignore=shutil.ignore_patterns('lock', '.parentlock', 'cache2'))
    userjs = os.path.join(target, 'user.js')
    if os.environ.get('FFM_NOTHEME'):
        # without MacTahoe's Firefox theme: no chrome folder, none of the settings hoeen-look-setup gives it
        chrome = os.path.join(target, 'chrome')
        if os.path.islink(chrome):
            os.unlink(chrome)
        else:
            shutil.rmtree(chrome, ignore_errors=True)
        theme_prefs = []
        if os.path.exists(userjs):
            theme_prefs = [line.split('"')[1] for line in open(userjs) if line.startswith('user_pref("')]
            os.unlink(userjs)
        # what user.js set stays in prefs.js after a start
        prefsjs = os.path.join(target, 'prefs.js')
        if theme_prefs and os.path.exists(prefsjs):
            lines = [line for line in open(prefsjs) if not any(f'"{name}"' in line for name in theme_prefs)]
            with open(prefsjs, 'w') as f:
                f.writelines(lines)
    if os.environ.get('FFM_SLEEP'):
        # Hoeen's tabs that sleep (hoeen.cfg) after a minute instead of 30
        with open(userjs, 'a') as f:
            f.write('user_pref("hoeen.tabs.sleepAfterMinutes", %d);\n' % int(os.environ['FFM_SLEEP']))
    return target


def run(profile, name, urls, load=60, rest=30, late=0):
    copy = fresh_copy(profile, name)
    net0, t0 = received(), time.monotonic()
    before = snapshot()
    start(copy, urls)
    time.sleep(load)
    loaded = snapshot()
    load_cpu = cpu_seconds(loaded) - cpu_seconds(before)
    time.sleep(rest)
    rested = snapshot()
    common = {pid: p for pid, p in rested.items() if pid in loaded}
    rest_cpu = cpu_seconds(common) - cpu_seconds({pid: loaded[pid] for pid in common})
    result = {'memory': memory(rested), 'cpu_load_s': round(load_cpu, 2),
              'cpu_rest_percent': round(100 * rest_cpu / rest, 2),
              'received_mb': round((received() - net0) / 1e6, 1), 'seconds': round(time.monotonic() - t0)}
    if late:
        # a while later: what settles (an extension's start-up garbage collected)
        time.sleep(late)
        result['memory_late'] = memory(snapshot())
    stop()
    shutil.rmtree(copy, ignore_errors=True)
    log(name, result['memory']['total_pss_kb'] // 1024, 'MB', result['memory']['processes'], 'processes',
        result['received_mb'], 'MB received')
    return result


def main():
    stop()
    profile = default_profile()
    log('profile', profile)
    # once with the profile itself: what the policies install gets installed, uBlock fetches its lists
    start(profile, ['about:blank'])
    time.sleep(WARMUP)
    stop()
    extensions = []
    try:
        data = json.load(open(os.path.join(profile, 'extensions.json')))
        extensions = sorted(a['id'] for a in data['addons'] if a.get('location') != 'app-builtin' and a.get('active'))
    except (OSError, ValueError, KeyError):
        pass
    results = {'label': LABEL, 'extensions': extensions,
               'env': {k: v for k, v in os.environ.items() if k.startswith('FFM_')}, 'blank': run(profile, 'blank', ['about:blank'], 25, 15)}
    results['pages'] = [run(profile, f'pages{i}', PAGES, late=int(os.environ.get('FFM_LATE', 0))) for i in (1, 2)]
    results['pages_list'] = PAGES
    path = f'/tmp/ff-{LABEL}.json'
    with open(path, 'w') as f:
        json.dump(results, f, indent=1)
    # a file, not a pipe: vmserve.py needs the length up front
    subprocess.run(['curl', '-sf', '-T', path, f'{UPLOAD}/ff-{LABEL}.json'], check=False)
    log('sent')


main()
