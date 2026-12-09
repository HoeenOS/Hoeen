#!/bin/bash
# test only: did the initramfs' trim run right before the switch (initrd-switch-root.service's ExecStartPre)?
{
journalctl -b --no-pager -o short-monotonic -u initrd-switch-root.service | head -12
echo "== everything about the trim"; journalctl -b --no-pager -o short-monotonic | grep -iE 'hoeen-initrd-trim|ExecStartPre|switch-root.service' | head -10
echo "== in this initramfs"; lsinitrd -f usr/lib/systemd/system/initrd-switch-root.service.d/hoeen-initrd-trim.conf 2>&1 | head -4
lsinitrd -f usr/lib/systemd/system/initrd-switch-root.service 2>&1 | grep -vE '^#|^$'
} > /tmp/trim.txt 2>&1
curl -sf -T /tmp/trim.txt http://10.0.2.2:8765/upload/trim.txt && echo "trim: sent"
