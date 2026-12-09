#!/usr/bin/python3
"""Test only (as root, in the VM): where the memory the kernel can't free ("Unevictable" in /proc/meminfo) is: every
such page by its kind (mapped by a process or not, anonymous or a file's, swap-backed = tmpfs/shm or not = ramfs,
mlocked) and the memory cgroup it is charged to. Sends the result to the host (vmserve.py)."""
import collections
import os
import struct
import subprocess
import urllib.request

UNEVICTABLE, MMAP, ANON, SWAPBACKED, MLOCKED = 18, 11, 12, 14, 33
PAGE_MB = os.sysconf('SC_PAGE_SIZE') / 1024 / 1024

kinds, groups = collections.Counter(), collections.Counter()
with open('/proc/kpageflags', 'rb') as flags_file, open('/proc/kpagecgroup', 'rb') as cgroup_file:
    while True:
        flags_chunk, cgroup_chunk = flags_file.read(8 * 65536), cgroup_file.read(8 * 65536)
        if not flags_chunk:
            break
        flags = struct.unpack(f'<{len(flags_chunk) // 8}Q', flags_chunk)
        cgroups = struct.unpack(f'<{len(cgroup_chunk) // 8}Q', cgroup_chunk)
        for i, value in enumerate(flags):
            if value >> UNEVICTABLE & 1:
                kinds[('mapped' if value >> MMAP & 1 else 'not mapped',
                       'anon' if value >> ANON & 1 else 'file',
                       'swap-backed (tmpfs/shm)' if value >> SWAPBACKED & 1 else 'not swap-backed (ramfs …)',
                       'mlocked' if value >> MLOCKED & 1 else '')] += 1
                groups[cgroups[i] if i < len(cgroups) else 0] += 1

paths = {}
for folder, _dirs, _files in os.walk('/sys/fs/cgroup'):
    paths[os.stat(folder).st_ino] = folder[len('/sys/fs/cgroup'):] or '/'

lines = [line for line in open('/proc/meminfo') if line.split(':')[0] in
         ('MemTotal', 'MemAvailable', 'Unevictable', 'Mlocked', 'Shmem', 'Cached')]
out = ['== /proc/meminfo', *[line.rstrip() for line in lines],
       f'== unevictable pages: {sum(kinds.values()) * PAGE_MB:.0f} MB by kind']
out += [f'{count * PAGE_MB:8.1f} MB  {" / ".join(k for k in kind if k)}' for kind, count in kinds.most_common()]
out.append('== by memory cgroup (0: none)')
out += [f'{count * PAGE_MB:8.1f} MB  {paths.get(ino, ino)}' for ino, count in groups.most_common(12)]
dmesg = subprocess.run(['dmesg'], capture_output=True, text=True).stdout.splitlines()
out.append('== boot: the initramfs')
out += [line for line in dmesg if any(w in line for w in ('initrd', 'initramfs', 'Unpacking', 'Freeing'))][:10]
out.append('== the bottom of the mount tree')
out += open('/proc/self/mountinfo').read().splitlines()[:2]
out.append('== ramfs / rootfs mounts: ' + subprocess.run(['findmnt', '-rn', '-t', 'ramfs,rootfs'],
                                                         capture_output=True, text=True).stdout.strip())
text = '\n'.join(out) + '\n'
request = urllib.request.Request('http://10.0.2.2:8765/upload/unevictable.txt', data=text.encode(), method='PUT')
urllib.request.urlopen(request, timeout=10)
print('unevictable: sent')
