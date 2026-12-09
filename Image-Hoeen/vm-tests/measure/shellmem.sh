#!/bin/bash
# test only: GNOME Shell's memory 90 s or more after logging in, with a label (with / without extensions: switching
# them off in a running shell frees nothing, so each is a fresh login), plus what is left of the initramfs.
# In the VM's terminal: curl -s http://10.0.2.2:8765/shellmem.sh | bash -s LABEL
label=${1:-shell}
pid=$(pgrep -u "$USER" -x gnome-shell | head -1)
age=$(ps -o etimes= -p "$pid" | tr -d ' ')
[ "$age" -lt 90 ] && sleep $((90 - age))
{
echo "== $label: gnome-shell $(ps -o etimes= -p "$pid" | tr -d ' ') s after it started"
grep -E '^(Rss|Pss|Pss_Anon|Pss_File|Pss_Shmem):' "/proc/$pid/smaps_rollup" | tr -s ' ' | paste -sd' '
echo "extensions on: $(gsettings get org.gnome.shell disable-user-extensions | sed 's/true/none (all off)/;s/false/as set/')" \
     "$(gnome-extensions list --enabled 2>/dev/null | wc -l) enabled"
echo "== $(grep -E '^(MemTotal|MemAvailable|Unevictable|Shmem):' /proc/meminfo | tr -s ' ' | paste -sd' ')"
echo "== the switch from the initramfs"
journalctl -b --no-pager -o short-monotonic -u initrd-switch-root.service 2>/dev/null | tail -4
} > "/tmp/shellmem-$label.txt" 2>&1
curl -sf -T "/tmp/shellmem-$label.txt" "http://10.0.2.2:8765/upload/shellmem-$label.txt" && echo "shellmem: sent"
