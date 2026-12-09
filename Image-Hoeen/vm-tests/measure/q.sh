#!/bin/bash
# test only: input sources / ibus engines, gnome-software's autostart, and two apps with GTK's GL renderer vs cairo
o=/tmp/q.txt
{
echo "== input sources: $(gsettings get org.gnome.desktop.input-sources sources)"
echo "== ibus preload: $(gsettings get org.freedesktop.ibus.general preload-engines 2>&1)"
echo "== ibus engine now: $(ibus engine 2>&1)"
echo "== typing-booster: $(ps -o pid=,ppid=,args= -C python3 | grep typing)"
ppid=$(ps -o ppid= -C python3 -o args= | awk '/typing/{print $1}' | head -1)
echo "== its parent: $(ps -o args= -p "$(pgrep -f typing-booster | head -1 | xargs -r ps -o ppid= -p)")"
echo "== locale: $(localectl status | tr '\n' ' ')"
echo "== autostart software: $(ls /etc/xdg/autostart/ | grep -i -E 'software|firefox|ibus' | tr '\n' ' ')"
echo "== firefox dbus service: $(grep -l 'firefox' /usr/share/dbus-1/services/* 2>/dev/null | tr '\n' ' ')"
pss() { local t=0; for p in $(pgrep -f "$1"); do v=$(awk '/^Pss:/{print $2}' /proc/$p/smaps_rollup 2>/dev/null); t=$((t + ${v:-0})); done; echo $((t / 1024)); }
for app in hoeen-text-editor hoeen-files; do
  for r in default cairo; do
    if [ $r = cairo ]; then GSK_RENDERER=cairo setsid -f $app > /dev/null 2>&1; else setsid -f $app > /dev/null 2>&1; fi
    sleep 10; echo "== $app renderer=$r: $(pss "bin/$app$") MB PSS"; kill $(pgrep -f "bin/$app$") 2>/dev/null; sleep 3
  done
done
} > $o 2>&1
curl -sf -T $o http://10.0.2.2:8765/upload/q.txt
