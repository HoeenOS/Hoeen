#!/bin/bash
# test only: disk writes and journal lines over 5 minutes of nobody doing anything, without sudo
w() { awk '$3=="vda"{print $10*512}' /proc/diskstats; }
start=$(date '+%F %T'); a=$(w); sleep 300; b=$(w)
lines=$(journalctl --since "$start" --until now -q --no-pager | wc -l)
top=$(journalctl --since "$start" --until now -q --no-pager -o cat --output-fields=SYSLOG_IDENTIFIER | sort | uniq -c | sort -rn | head -8)
printf '{"seconds": 300, "written_bytes": %s, "journal_lines": %s}\n%s\n' "$((b - a))" "$lines" "$top" > /tmp/io3.txt
curl -sf -T /tmp/io3.txt http://10.0.2.2:8765/upload/io3.txt
