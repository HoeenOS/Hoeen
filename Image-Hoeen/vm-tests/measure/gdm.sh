#!/bin/bash
# test only: which of our session services the login screen's own session (GDM's user) started this boot
{
gdm=$(id -u gdm)
echo "== gdm's uid: $gdm; mine: $(id -u)"
echo "== user managers that started ours (systemd[PID] → its user)"
journalctl -b --no-pager -o short-monotonic | grep -E 'systemd\[[0-9]+\]: Started (hoeen|.*Hoeen)' > /tmp/started.txt
for pid in $(grep -oE 'systemd\[[0-9]+\]' /tmp/started.txt | grep -oE '[0-9]+' | sort -u); do
    echo "-- systemd[$pid]: $(journalctl -b --no-pager -o cat _PID="$pid" -n 1 --output-fields=_UID -o json | grep -oE '"_UID":"[0-9]+"')"
    grep "systemd\[$pid\]" /tmp/started.txt | sed -E 's/^\[ *([0-9.]+)\].*Started /  \1 s: /'
done
echo "== gdm's processes now"; ps -u gdm -o pid=,rss=,args= | grep -iv 'grep' | cut -c1-120
echo "== ours started for gdm (its log lines)"
journalctl -b --no-pager -o short-monotonic _UID="$gdm" | grep -iE 'hoeen|rettungsreifen|openrgb|rgb-server' | head -25
} > /tmp/gdm.txt 2>&1
curl -sf -T /tmp/gdm.txt http://10.0.2.2:8765/upload/gdm.txt && echo "gdm: sent"
