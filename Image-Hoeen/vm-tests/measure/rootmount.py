#!/usr/bin/python3
"""Test only (as root, in the VM): what lies beneath the system's root mount (statx + statmount, Linux 6.8+): the
kernel's rootfs (a ramfs that still holds the initramfs) or nullfs (the initramfs was a mount of its own, detached
by systemd's pivot_root)."""
import ctypes
import os
import struct
import urllib.request

libc = ctypes.CDLL(None, use_errno=True)
SYS_STATX, SYS_STATMOUNT = 332, 457
STATX_MNT_ID_UNIQUE = 0x4000
SB_BASIC, MNT_BASIC, FS_TYPE = 0x1, 0x2, 0x20


def unique_mount_id(path):
    buf = ctypes.create_string_buffer(256)
    if libc.syscall(SYS_STATX, -100, path.encode(), 0, STATX_MNT_ID_UNIQUE, buf) != 0:
        raise OSError(ctypes.get_errno(), 'statx')
    return struct.unpack_from('<Q', buf.raw, 144)[0]


def statmount(mount_id):
    request = struct.pack('<IIQQ', 24, 0, mount_id, SB_BASIC | MNT_BASIC | FS_TYPE)
    buf = ctypes.create_string_buffer(4096)
    if libc.syscall(SYS_STATMOUNT, request, buf, 4096, 0) != 0:
        raise OSError(ctypes.get_errno(), f'statmount {mount_id:#x}')
    raw = buf.raw
    magic = struct.unpack_from('<Q', raw, 24)[0]
    fs_type_offset = struct.unpack_from('<I', raw, 36)[0]
    mnt_id, parent_id, old_id, old_parent = struct.unpack_from('<QQII', raw, 40)
    header = 0x200   # struct statmount is 512 bytes before its strings in current kernels; found below if not
    strings = raw[header:]
    fs_type = strings[fs_type_offset:].split(b'\0', 1)[0].decode(errors='replace')
    return {'id': hex(mnt_id), 'parent': hex(parent_id), 'old_id': old_id, 'old_parent': old_parent,
            'magic': hex(magic), 'fs_type': fs_type}


out = []
current = unique_mount_id('/')
for _ in range(4):
    info = statmount(current)
    out.append(str(info))
    if info['parent'] == info['id']:
        out.append('(the root of the mount namespace)')
        break
    current = int(info['parent'], 16)
out.append('ramfs magic is 0x858458f6, tmpfs 0x1021994')
text = '\n'.join(out) + '\n'
print(text)
request = urllib.request.Request('http://10.0.2.2:8765/upload/rootmount.txt', data=text.encode(), method='PUT')
urllib.request.urlopen(request, timeout=10)
