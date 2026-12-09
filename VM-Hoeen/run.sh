#!/bin/bash
# Starts the Hoeen test VM, full screen (Ctrl+Alt+F: a window and back; ./run.sh --window starts in a window). What
# changes in it is kept in hoeen-run.qcow2 on top of the built disk; ./reset.sh (or ./run.sh --fresh) throws that
# away, back to the state after building.
# The checkout is in the VM at /mnt/hoeen (read-only; hoeen-sync there takes over its state), our package repository
# at /mnt/hoeen-repo (sudo pacman -Syu after ./build.sh --packages). Ctrl+Alt+G frees the mouse.
# qmp.sock and guest-agent.sock (in VM_DIR) let scripts take screenshots of the VM and run commands in it.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(dirname "$HERE")
# shellcheck source=vm.conf
source "$HERE/vm.conf"
FULLSCREEN=${FULLSCREEN:-yes}
REPO=${HOEEN_REPO:-${XDG_DATA_HOME:-$HOME/.local/share}/hoeen-repo}/x86_64
BASE=$VM_DIR/hoeen-base.img
RUN=$VM_DIR/hoeen-run.qcow2
CODE=/usr/share/edk2/x64/OVMF_CODE.4m.fd
VARS=$VM_DIR/OVMF_VARS.4m.fd

for arg in "$@"; do
    case "$arg" in
        --fresh) rm -f "$RUN" "$VARS" ;;
        --no-gl) GL=no ;;
        --window) FULLSCREEN=no ;;
        *) echo "Unknown option $arg (--fresh, --no-gl, --window)" >&2; exit 1 ;;
    esac
done
[ -e "$BASE" ] || { echo "No VM yet: ./build.sh builds it." >&2; exit 1; }
if [ ! -e "$VM_DIR/hoeen-base.done" ] || [ -n "$(losetup -j "$BASE" 2>/dev/null)" ]; then
    echo "The VM's building didn't finish (or is still going): ./build.sh --force builds it anew." >&2
    exit 1
fi
command -v qemu-system-x86_64 > /dev/null || { echo "QEMU is missing: sudo pacman -S qemu-desktop" >&2; exit 1; }

[ -e "$RUN" ] || qemu-img create -q -f qcow2 -b "$(basename "$BASE")" -F raw "$RUN"
[ -e "$VARS" ] || cp /usr/share/edk2/x64/OVMF_VARS.4m.fd "$VARS"
mkdir -p "$REPO"

# The VM's monitor follows QEMU's window: its size and the refresh rate of the monitor it is on (GNOME in the VM takes
# that mode as long as no other was chosen in its Settings, see the README). Full screen it matches your monitor
# pixel for pixel; a picture of another size would be scaled into the window, blurred.
# clipboard=on: QEMU's window (version 11 here) shares the clipboard with the VM (through the vdagent channel) only when asked
display=gtk,zoom-to-fit=on,clipboard=on
[ "$FULLSCREEN" = yes ] && display+=,full-screen=on
if [ "$GL" = yes ]; then
    graphics=(-device virtio-vga-gl,xres=1920,yres=1080 -display "$display",gl=on)
else
    graphics=(-device virtio-vga,xres=1920,yres=1080 -display "$display")
fi

exec qemu-system-x86_64 \
    -name "Hoeen VM" \
    -enable-kvm -machine q35 -cpu host -smp "$CPUS" -m "$MEMORY" \
    -drive if=pflash,format=raw,readonly=on,file="$CODE" \
    -drive if=pflash,format=raw,file="$VARS" \
    -drive file="$RUN",format=qcow2,if=virtio,discard=unmap \
    "${graphics[@]}" \
    -device virtio-tablet-pci -device virtio-keyboard-pci \
    -nic user,model=virtio-net-pci \
    -audiodev pipewire,id=sound -device intel-hda -device hda-duplex,audiodev=sound \
    -device virtio-serial-pci \
    -chardev qemu-vdagent,id=vdagent,name=vdagent,clipboard=on,mouse=off \
    -device virtserialport,chardev=vdagent,name=com.redhat.spice.0 \
    -chardev socket,path="$VM_DIR/guest-agent.sock",server=on,wait=off,id=agent \
    -device virtserialport,chardev=agent,name=org.qemu.guest_agent.0 \
    -virtfs local,path="$ROOT",mount_tag=hoeen,security_model=none,readonly=on \
    -virtfs local,path="$REPO",mount_tag=hoeenrepo,security_model=none,readonly=on \
    -device virtio-rng-pci \
    -device virtio-balloon-pci,free-page-reporting=on \
    -qmp unix:"$VM_DIR/qmp.sock",server=on,wait=off
