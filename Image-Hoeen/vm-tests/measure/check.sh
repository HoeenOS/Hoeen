#!/bin/bash
# test only: the state of the lean services after the measurements
{
echo "== user services"; systemctl --user is-active hoeen-guardd hoeen-batteryd hoeen-network-profile hoeen-update-notify hoeen-airshared hoeen-rgbd hoeen-rgb-server hoeen-earbuds gnome-software localsearch-3 2>&1 | paste -sd' '
echo "== system services"; systemctl is-active hoeen-fand power-profiles-daemon tuned ModemManager fwupd systemd-nsresourced.socket 2>&1 | paste -sd' '
echo "== power profile: $(powerprofilesctl get 2>&1)"
echo "== our services' logs"; journalctl --user -b --no-pager -o cat -u hoeen-guardd -u hoeen-batteryd -u hoeen-network-profile -u hoeen-update-notify | grep -v "^Started\|^Starting" | tail -15
echo "== fan service"; journalctl -b --no-pager -o short -u hoeen-fand | tail -4
echo "== rgb"; journalctl --user -b --no-pager -o short -u hoeen-rgbd -u hoeen-rgb-server | tail -4
echo "== bluetooth start attempts this boot: $(journalctl -b --no-pager | grep -c 'bluetooth.service - Bluetooth service skipped')"
} > /tmp/check.txt 2>&1
curl -sf -T /tmp/check.txt http://10.0.2.2:8765/upload/check.txt
