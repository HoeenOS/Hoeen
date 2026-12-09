#!/bin/bash
# test only: the fan and RGB services (in C since 2026-11-18) in a VM, which has no fans to drive and nothing that
# glows: what runs after login, that both left where nothing needs them (the RGB service with the RGB server), that
# GNOME Settings' pages start them again and get answers. Run two minutes or more after login, in the VM's terminal:
# curl -s http://10.0.2.2:8765/fr.sh | bash
L=/usr/lib/hardware-hoeen
call() { gdbus call --"$1" --dest "io.github.rettungsreifen.$2" --object-path "/io/github/rettungsreifen/$2" \
    --method "io.github.rettungsreifen.${2}1.GetState"; }
{
echo "== $(cut -d. -f1 /proc/uptime) s after boot"
echo "== programs"; for p in hoeen-fand hoeen-rgbd hoeen-fan-detect; do echo "$p: $(file -b "$L/$p" | cut -d, -f1)"; done
echo "== left by now? fans: $(systemctl is-active hoeen-fand), RGB: $(systemctl --user is-active hoeen-rgbd)," \
     "RGB server: $(systemctl --user is-active hoeen-rgb-server)"
echo "== fan service log"; journalctl -b --no-pager -o short-monotonic -u hoeen-fand | tail -6
echo "== RGB log"; journalctl --user -b --no-pager -o short-monotonic -u hoeen-rgbd -u hoeen-rgb-server | tail -10
echo "== the RGB page asks"; call session Rgb | cut -c1-400
sleep 4; call session Rgb | cut -c1-400
echo "   RGB: $(systemctl --user is-active hoeen-rgbd), RGB server: $(systemctl --user is-active hoeen-rgb-server)"
pid=$(systemctl --user show -p MainPID --value hoeen-rgbd)
echo "   $(readlink /proc/"$pid"/exe): $(grep '^Pss:' /proc/"$pid"/smaps_rollup | tr -s ' ')"
echo "== the fan page asks"; call system Fans | cut -c1-600
echo "   fans: $(systemctl is-active hoeen-fand), memory (its cgroup) $(systemctl show -p MemoryCurrent --value hoeen-fand) bytes"
echo "== --dump"; "$L/hoeen-rgbd" --dump | head -c 300; echo; "$L/hoeen-fand" --dump 2>&1 | head -c 300; echo
echo "== errors of ours this boot"
journalctl -b --no-pager -p warning -o cat -u hoeen-fand | tail -5
journalctl --user -b --no-pager -p warning -o cat -u hoeen-rgbd -u hoeen-rgb-server | tail -5
} > /tmp/fr.txt 2>&1
curl -sf -T /tmp/fr.txt http://10.0.2.2:8765/upload/fr.txt && echo "fr: sent"
