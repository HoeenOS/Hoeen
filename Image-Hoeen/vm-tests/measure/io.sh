#!/bin/bash
d=$(mktemp -d)
curl -sf -o "$d/io.py" http://10.0.2.2:8765/io.py
start=$(date '+%F %T')
echo hoeen | sudo -S -p '' python3 "$d/io.py" "$start" now > "$d/io.json" 2> "$d/io.err"
curl -sf -T "$d/io.json" http://10.0.2.2:8765/upload/io2.json; curl -sf -T "$d/io.err" http://10.0.2.2:8765/upload/io2.err
