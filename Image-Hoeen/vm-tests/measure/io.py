#!/usr/bin/python3
# test only (root): bytes each process writes in 120 s of nobody doing anything, and who wrote to the journal in
# the measurement's idle window; JSON to stdout
import collections, json, os, subprocess, sys, time
def sample():
    out = {}
    for p in os.listdir('/proc'):
        if not p.isdigit():
            continue
        try:
            io = dict(l.split(': ') for l in open(f'/proc/{p}/io').read().splitlines())
            comm = open(f'/proc/{p}/comm').read().strip()
            cmd = open(f'/proc/{p}/cmdline', 'rb').read().replace(b'\0', b' ').decode(errors='replace')[:120]
            out[p] = (int(io['write_bytes']), int(io['wchar']), comm, cmd)
        except (OSError, ValueError, KeyError):
            pass
    return out
def disk():
    w = 0
    for line in open('/proc/diskstats'):
        f = line.split()
        if f[2] in ('vda', 'sda', 'nvme0n1'):
            w += int(f[9]) * 512
    return w
a, da = sample(), disk()
time.sleep(120)
b, db = sample(), disk()
rows = []
for p, (wb, wc, comm, cmd) in b.items():
    if p in a and (wb - a[p][0] or wc - a[p][1]):
        rows.append({'name': comm, 'cmd': cmd, 'write_bytes': wb - a[p][0], 'wchar': wc - a[p][1]})
rows.sort(key=lambda r: (r['write_bytes'], r['wchar']), reverse=True)
j = subprocess.run(['journalctl', '--since', sys.argv[1], '--until', sys.argv[2], '-o', 'json',
                    '--output-fields=_COMM,SYSLOG_IDENTIFIER,_SYSTEMD_UNIT,_SYSTEMD_USER_UNIT,MESSAGE'],
                   capture_output=True, text=True).stdout.splitlines()
talkers = collections.Counter()
samples = {}
for line in j:
    e = json.loads(line)
    who = e.get('SYSLOG_IDENTIFIER') or e.get('_COMM') or '?'
    talkers[who] += 1
    samples.setdefault(who, str(e.get('MESSAGE', ''))[:160])
print(json.dumps({'disk_written_120s': db - da, 'processes': rows[:30], 'journal_lines': len(j),
                  'journal_talkers': talkers.most_common(25), 'journal_samples': samples}, indent=1))
