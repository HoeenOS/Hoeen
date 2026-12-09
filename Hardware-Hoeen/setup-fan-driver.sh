#!/bin/bash
# Finds the driver of this computer's fan chip again (hoeen-fand --detect: the Super I/O chips of ITE, Nuvoton,
# Fintek, Winbond and SMSC, and the embedded controllers of Dell and ThinkPad laptops) and installs a better one where
# the kernel's cannot set the fans: Frank Crawford's it87 for Gigabyte boards (their IT8686E, IT8688E, IT8689E, ...
# keep following their own curves with the kernel's), nct6687 for MSI boards (the kernel's nct6683 only reads them).
# Both come from the AUR and are rebuilt by DKMS for every new kernel. Then checks that a fan follows.
# --offer: just say so and ask (install.sh). Run as your normal user.
set -euo pipefail

FAND=/usr/lib/hardware-hoeen/hoeen-fand

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user; it uses sudo itself." >&2
    exit 1
fi

aur() {
    if command -v yay >/dev/null; then yay -S --needed linux-headers "$@"
    elif command -v paru >/dev/null; then paru -S --needed linux-headers "$@"
    else
        echo "    Install $* from the AUR (with linux-headers), then run setup-fan-driver.sh again." >&2
        return 1
    fi
}

report=$(sudo "$FAND" --detect --json)
python3 -c 'import json, sys; r = json.loads(sys.argv[1]); print("    fan chips:", ", ".join(r["chips"]) or "none", "- driver:", ", ".join(r["modules"]) or "none"); [print("    " + a["say"]) for a in r["advice"]]' "$report"
advice=$(python3 -c 'import json, sys; print(" ".join(a["id"] for a in json.loads(sys.argv[1])["advice"]))' "$report")

changed=no
for id in $advice; do
    case $id in
        it87-dkms-git|nct6687d-dkms-git)
            if [ "${1:-}" = --offer ]; then
                read -r -p "    Install $id now? [Y/n] " answer
                case ${answer:-y} in [yY]*) ;; *) continue ;; esac
            fi
            aur "$id" || continue
            # stopping the service hands every fan back to the BIOS first
            sudo systemctl stop hoeen-fand.service || true
            if [ "$id" = it87-dkms-git ]; then
                sudo modprobe -r it87 || { sleep 2; sudo modprobe -r it87; }
                sudo modprobe it87
            else
                sudo modprobe -r nct6683 || true
                sudo rm -f /etc/modules-load.d/hoeen-fans.conf
                sudo "$FAND" --detect
            fi
            sudo systemctl start hoeen-fand.service
            changed=yes
            ;;
    esac
done
[ "${1:-}" = --offer ] && [ "$changed" = no ] && exit 0

echo "==> Test: the first fan at 100 % for 10 seconds, then back to your setting"
python3 - <<'PY'
import json
import time

from gi.repository import Gio, GLib

bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)

def call(method, *args):
    params = GLib.Variant('(ss)', args) if args else None
    reply = bus.call_sync('io.github.rettungsreifen.Fans', '/io/github/rettungsreifen/Fans',
                          'io.github.rettungsreifen.Fans1', method, params, None, Gio.DBusCallFlags.NONE, -1, None)
    return json.loads(reply.unpack()[0]) if method == 'GetState' else None

def first_fan():
    fans = [f for f in call('GetState')['fans'] if f['kind'] == 'hwmon']
    return fans[0] if fans else None

time.sleep(2)
fan = first_fan()
if fan is None:
    print('    No mainboard fan can be set on this computer.')
    raise SystemExit(0)
before, settings = fan['rpm'] or 0, fan['settings']
call('SetFan', fan['id'], json.dumps({'mode': 'fixed', 'percent': 100}))
peak = before
for _ in range(10):
    time.sleep(1)
    peak = max(peak, first_fan()['rpm'] or 0)
call('SetFan', fan['id'], json.dumps(settings))

print(f'    {fan["default_name"]}: {before} RPM before, up to {peak} RPM at 100 %')
if peak > before * 1.3:
    print('    The fan follows the settings.')
else:
    print('    The fan did not speed up. In the BIOS, set the fan header to "PWM" (or "Auto") and try again;')
    print('    a 3-pin fan on a header set to PWM cannot be slowed down or sped up.')
PY
