#!/bin/bash
# fetched by the VM (test only): the measurement, its results back to the host
d=$(mktemp -d)
curl -sf -o "$d/measure.py" http://10.0.2.2:8765/measure.py
SUDO_PASSWORD=hoeen python3 "$d/measure.py" http://10.0.2.2:8765/upload/measure.json > "$d/log" 2>&1
curl -sf -T "$d/log" http://10.0.2.2:8765/upload/measure.log
