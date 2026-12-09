#!/bin/bash
# Tries Hoeen's ISO in a VM (UEFI, like most computers): the live system from the ISO, an empty 40 GB disk to install
# onto. After installing: ./test.sh --disk starts the installed system from that disk (without the ISO).
#
#     ./test.sh [ISO]       the newest ISO of build.sh, or the one named
#     ./test.sh --disk      the installed system
#     ./test.sh --fresh     a new empty disk first
#
# Like VM-Hoeen: Ctrl+Alt+G frees the mouse, Ctrl+Alt+F full screen; ~/.local/share/hoeen-iso-test/{qmp,guest-agent}.sock
# let scripts look in (screenshots, commands).
set -euo pipefail

CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/hoeen-iso
DIR=${XDG_DATA_HOME:-$HOME/.local/share}/hoeen-iso-test
DISK=$DIR/disk.qcow2
VARS=$DIR/OVMF_VARS.4m.fd
iso=''
boot=cdrom
display=(-display gtk,gl=on,zoom-to-fit=on -device virtio-vga-gl,xres=1920,yres=1080)
for arg in "$@"; do
    case "$arg" in
        --disk) boot=disk ;;
        --fresh) rm -f "$DISK" "$VARS" ;;
        # for scripts: no window, a picture qmp can take
        --headless) display=(-display none -device virtio-vga,xres=1920,yres=1080) ;;
        *.iso) iso=$arg ;;
        *) echo "Unknown option $arg" >&2; exit 1 ;;
    esac
done
[ -n "$iso" ] || iso=$(ls -t "$CACHE"/out/hoeen-*.iso 2>/dev/null | head -1 || true)
mkdir -p "$DIR"
[ -e "$DISK" ] || qemu-img create -q -f qcow2 "$DISK" 40G
[ -e "$VARS" ] || cp /usr/share/edk2/x64/OVMF_VARS.4m.fd "$VARS"

media=(-drive file="$DISK",format=qcow2,if=virtio)
if [ "$boot" = cdrom ]; then
    [ -n "$iso" ] || { echo "No ISO: ./build.sh builds it." >&2; exit 1; }
    media+=(-drive file="$iso",media=cdrom,readonly=on -boot order=d)
fi
exec qemu-system-x86_64 -name "Hoeen ISO test" -enable-kvm -machine q35 -cpu host -smp 4 -m 6G \
    -drive if=pflash,format=raw,readonly=on,file=/usr/share/edk2/x64/OVMF_CODE.4m.fd \
    -drive if=pflash,format=raw,file="$VARS" \
    "${media[@]}" "${display[@]}" \
    -device virtio-tablet-pci -device virtio-keyboard-pci \
    -nic user,model=virtio-net-pci \
    -audiodev pipewire,id=sound -device intel-hda -device hda-duplex,audiodev=sound \
    -device virtio-serial-pci \
    -chardev socket,path="$DIR/guest-agent.sock",server=on,wait=off,id=agent \
    -device virtserialport,chardev=agent,name=org.qemu.guest_agent.0 \
    -qmp unix:"$DIR/qmp.sock",server=on,wait=off
