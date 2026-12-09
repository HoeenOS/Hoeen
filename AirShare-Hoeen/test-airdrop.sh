#!/bin/bash
# Manual AirDrop test without the desktop parts: receive a file from an iPhone, with every log kept.
#
# Builds and installs omdrop-owl (AWDL in userspace through OWL, GPL) with the patches in patches/ when changed,
# fetches omdrop's receiver (MIT), then makes the PC visible to Apple devices for 10 minutes.
# Intel cards can't run Wi-Fi and AirDrop at once (omdrop-owl's "exclusive" mode), so Wi-Fi is
# off for the window and the internet has to come over the LAN cable. Ctrl+C, or the end of the
# window, gives Wi-Fi back. Run as your normal user from this folder.
#
# Logs of each run: ~/.cache/airshare-hoeen/logs/
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/airshare-hoeen
LOGS=$CACHE/logs
PLUGIN_REPO=https://github.com/brentkearney/omdrop-plugin.git
PLUGIN_COMMIT=6af4908310a4fcd1ba7800fcc7b83156bbd7ee77         # 0.16.1
HELPER=/usr/lib/omdrop/omdrop-discoverable
RUN=/run/omdrop-owl
WINDOW=600
NAME=$(uname -n)
OUT=$(xdg-user-dir DOWNLOAD 2>/dev/null || echo "$HOME/Downloads")/AirDrop

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user; it uses sudo itself." >&2
    exit 1
fi

# Wi-Fi goes down for the window: refuse unless the internet already runs over something else.
dev=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{ for (i = 1; i < NF; i++) if ($i == "dev") { print $(i + 1); exit } }')
if [ -z "$dev" ] || [ -e "/sys/class/net/$dev/phy80211" ]; then
    echo "The internet runs over Wi-Fi (${dev:-no route}). Plug in the LAN cable first: Wi-Fi is off while AirDrop is visible." >&2
    exit 1
fi
if [ -e /sys/class/net/awdl0 ]; then
    echo "AirDrop is already visible; turn Air Share off in the quick settings first." >&2
    exit 1
fi

fetch() {  # REPO COMMIT DIR
    [ -d "$3/.git" ] || git clone -q "$1" "$3"
    git -C "$3" cat-file -e "$2^{commit}" 2>/dev/null || git -C "$3" fetch -q origin
    git -C "$3" checkout -q --force "$2"
}

mkdir -p "$CACHE" "$LOGS" "$OUT"
sudo -v

echo "==> 1/3 AirDrop radio (omdrop-owl)"
"$HERE/build-radio.sh" --if-changed

echo "==> 2/3 AirDrop receiver (omdrop)"
fetch "$PLUGIN_REPO" "$PLUGIN_COMMIT" "$CACHE/omdrop-plugin"

echo "==> 3/3 Visible as \"$NAME\" for $((WINDOW / 60)) minutes (Wi-Fi is off meanwhile)"
start=$(date +%s)
receiver=

cleanup() {
    trap - EXIT INT TERM
    set +e
    [ -n "$receiver" ] && kill "$receiver" 2>/dev/null
    echo
    echo "==> Stopping AirDrop, Wi-Fi comes back"
    sudo "$HELPER" stop || true
    run_logs="$LOGS/$(date +%Y%m%d-%H%M%S)"
    mkdir -p "$run_logs"
    sudo cp "$RUN"/log "$RUN"/owl.log "$RUN"/announce.log "$run_logs/" 2>/dev/null || true
    sudo chown -R "$(id -u):$(id -g)" "$run_logs"
    mv "$LOGS/receiver.log" "$run_logs/" 2>/dev/null || true
    sudo journalctl -k --since "@$start" --no-pager > "$run_logs/kernel.log" 2>&1 || true
    "$HELPER" status > "$run_logs/status" 2>&1 || true
    for _ in $(seq 20); do
        nmcli -t -f DEVICE,TYPE,STATE device | grep -q ':wifi:connected$' && break
        sleep 1
    done
    nmcli -t -f DEVICE,TYPE,STATE device | grep ':wifi:' || true
    echo "Logs: $run_logs"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

rc=0
sudo "$HELPER" start "$WINDOW" || rc=$?
if [ "$rc" != 0 ] && [ "$rc" != 5 ]; then
    echo "AirDrop did not start (exit $rc):"
    sudo tail -20 "$RUN/log" 2>/dev/null
    exit 1
fi
"$HELPER" status

python3 "$CACHE/omdrop-plugin/bin/airdrop-serve.py" --iface awdl0 --port 8771 \
    --name "$NAME" --outdir "$OUT" > "$LOGS/receiver.log" 2>&1 &
receiver=$!

cat <<EOF

On the iPhone: Control Center → AirDrop → "Everyone for 10 Minutes", Wi-Fi and Bluetooth on.
Then share a photo → AirDrop, and wait on that screen for "$NAME" to appear (up to a minute).
Received files go to $OUT. Ctrl+C ends the test.

EOF

# The receiver's own messages, without its debug chatter; ends with the receiver.
tail -n +1 -F --pid="$receiver" "$LOGS/receiver.log" 2>/dev/null | grep --line-buffered -v ' DEBUG ' &
# Until the receiver or awdl0 (gone at the end of the window) goes. Keeps sudo's timestamp fresh for
# the stop at the end.
heard=no
n=0
while kill -0 "$receiver" 2>/dev/null && [ -e /sys/class/net/awdl0 ]; do
    if [ "$heard" = no ] && "$HELPER" status | grep -q 'rx_proven=true'; then
        heard=yes
        echo "$(date +%H:%M:%S) The PC hears an Apple device"
    fi
    n=$((n + 1))
    [ $((n % 60)) = 0 ] && { sudo -n -v 2>/dev/null || true; }
    sleep 1
done
