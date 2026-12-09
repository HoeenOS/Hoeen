#!/bin/bash
# The Hoeen image in a VM, like VM-Hoeen does it for the Arch system:
#   ./vm.sh disk   a VM disk of the image built last (bootc-image-builder; asks for your password: building a disk
#                  needs root, so the image is handed to root's podman first). Where bootc-image-builder doesn't know
#                  the image's Fedora yet, the image installs itself onto the disk (bootc install); its first start
#                  then asks for the user, as a new computer does.
#   ./vm.sh        starts the VM (Ctrl+Alt+F: a window and back, Ctrl+Alt+G frees the mouse); user and password as
#                  in ../VM-Hoeen/vm.conf (hoeen / hoeen)
#   ./vm.sh fresh  starts it from the disk as it was made (what changed in it is thrown away)
#   ./vm.sh update the image built last into the running VM: through a local registry (podman's container
#                  hoeen-registry, 127.0.0.1:5000, the VM reaches it as 10.0.2.2:5000), so only what changed is sent
#                  and fetched; the VM switches to it (rpm-ostree rebase, then upgrade) and restarts. Much quicker than
#                  a new disk; only the first start's setup needs a new disk (./vm.sh disk). Its Software Update page
#                  then finds the updates pushed there, as a computer finds them in Hoeen's registry. The pushes are
#                  signed (a key made once in ~/.local/share/hoeen-signing) and the VM takes only signed ones.
#   ./vm.sh online the running VM follows Hoeen's registry (ghcr.io/hoeenos/hoeen:latest, publish.sh puts the updates
#                  there), as an installed computer does: it switches to the newest image there (checked with Hoeen's
#                  key) and restarts; from then on its Software Update page finds what is published. ./vm.sh update
#                  takes it back to the local registry.
#   The VM has a second disk (data.qcow2, empty at first: erase it in Disk Utility), for the drives inside a computer.
#   --no-gl        without 3D acceleration: then QEMU can take screenshots of it (qmp.sock: screendump)
#   --headless     without a window (for scripts: screenshots through qmp.sock, commands through the guest agent)
#   --disk=FILE    one more disk inside the VM (a raw file, or .qcow2), e.g. another system's for a dual-boot test
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=../VM-Hoeen/vm.conf
source "$HERE/../VM-Hoeen/vm.conf"
IMAGE=${HOEEN_IMAGE:-localhost/hoeen:latest}
DIR=$VM_DIR/image
DISK=$DIR/qcow2/disk.qcow2
RAW=$DIR/disk.raw
RUN=$DIR/run.qcow2
CODE=/usr/share/edk2/x64/OVMF_CODE.4m.fd
VARS=$DIR/OVMF_VARS.4m.fd
BUILDER=quay.io/centos-bootc/bootc-image-builder:latest
DATA=$DIR/data.qcow2
REGISTRY=127.0.0.1:5000

# the local registry: podman's container hoeen-registry (its blobs in the volume hoeen-registry)
ensure_registry() {
    if ! podman container exists hoeen-registry; then
        podman run -d --name hoeen-registry -p 127.0.0.1:5000:5000 -v hoeen-registry:/var/lib/registry \
            -e REGISTRY_STORAGE_DELETE_ENABLED=true docker.io/library/registry:2 > /dev/null
    elif [ "$(podman inspect -f '{{.State.Running}}' hoeen-registry)" != true ]; then
        podman start hoeen-registry > /dev/null
    fi
}

# the key the pushes are signed with (sigstore, as Universal Blue signs its images), made once: the VM takes only images
# signed with it (hoeen-vm-update --key). Kept outside the project; the passphrase beside it, as a build server keeps
# it among its secrets
SIGNING=${HOEEN_SIGNING:-${XDG_DATA_HOME:-$HOME/.local/share}/hoeen-signing}
ensure_signing_key() {
    [ -s "$SIGNING/hoeen-vm.private" ] && [ -s "$SIGNING/hoeen-vm.pub" ] && return
    echo "==> A key to sign the images with ($SIGNING)"
    mkdir -p "$SIGNING"
    chmod 700 "$SIGNING"
    (umask 077; head -c 32 /dev/urandom | base64 > "$SIGNING/hoeen-vm.passphrase")
    podman run --rm --network none -v "$SIGNING:/keys:Z" --entrypoint skopeo "$IMAGE" \
        generate-sigstore-key --output-prefix /keys/hoeen-vm --passphrase-file /keys/hoeen-vm.passphrase
    chmod 600 "$SIGNING/hoeen-vm.private"
}

push_image() {
    ensure_registry
    ensure_signing_key
    # podman puts the signature beside the image in the registry (sigstore attachments)
    mkdir -p "${XDG_CONFIG_HOME:-$HOME/.config}/containers/registries.d"
    printf 'docker:\n  %s/hoeen:\n    use-sigstore-attachments: true\n' "$REGISTRY" \
        > "${XDG_CONFIG_HOME:-$HOME/.config}/containers/registries.d/hoeen-vm.yaml"
    echo "==> $IMAGE to the local registry (only the layers that changed), signed"
    podman push --tls-verify=false --compression-format zstd \
        --sign-by-sigstore-private-key "$SIGNING/hoeen-vm.private" --sign-passphrase-file "$SIGNING/hoeen-vm.passphrase" \
        "$IMAGE" "$REGISTRY/hoeen:latest"
}

update_vm() {
    agent() { python3 "$HERE/vm-agent.py" "$DIR/guest-agent.sock" "$@"; }
    agent /usr/bin/true || exit 1
    push_image
    echo "==> The VM fetches what changed and switches to it"
    # (SELinux lets the guest agent run rpm-ostree only through this script of the image)
    if ! agent /usr/bin/test -x /usr/libexec/hoeen-vm-update; then
        echo "The VM can't update itself: one made from an older image lacks /usr/libexec/hoeen-vm-update." >&2
        echo "Make its disk anew once with ./vm.sh disk." >&2
        exit 1
    fi
    # the VM's rpm-ostreed has ended in the middle of a big download ("Bus owner changed"); what it fetched stays, so
    # it goes on where it was
    # from then on it takes only images signed with this key; a VM whose image is older than that knows no --key
    # (it says how to use it, exit 2) and switches unchecked once more: the next update makes it check
    local key status
    key=$(base64 -w0 "$SIGNING/hoeen-vm.pub")
    # right after it started the VM's own automatic update may be at work ("Transaction in progress: automatic"):
    # then it waits half a minute between tries
    for try in 1 2 3 4 5 6; do
        status=0
        agent /usr/libexec/hoeen-vm-update --key "$key" || status=$?
        if [ "$status" = 2 ]; then
            echo "==> The VM's image doesn't check signatures yet: this once without"
            status=0
            agent /usr/libexec/hoeen-vm-update || status=$?
        fi
        [ "$status" = 0 ] && break
        if [ "$try" = 6 ]; then
            echo "The VM couldn't update itself (six tries; its messages are above)." >&2
            exit 1
        fi
        echo "==> Again in 30 seconds (try $((try + 1)) of 6)"
        sleep 30
    done
    echo "==> Restarting the VM into it"
    agent /usr/libexec/hoeen-vm-update --reboot || true
}

online_vm() {
    agent() { python3 "$HERE/vm-agent.py" "$DIR/guest-agent.sock" "$@"; }
    agent /usr/bin/true || exit 1
    if ! agent /usr/bin/grep -q -- --online /usr/libexec/hoeen-vm-update; then
        echo "The VM's image can't follow Hoeen's registry yet: ./vm.sh update brings it a newer one first." >&2
        exit 1
    fi
    echo "==> The VM switches to Hoeen's registry (ghcr.io/hoeenos/hoeen:latest)"
    local status
    for try in 1 2 3 4 5 6; do
        status=0
        agent /usr/libexec/hoeen-vm-update --online || status=$?
        [ "$status" = 0 ] && break
        if [ "$try" = 6 ]; then
            echo "The VM couldn't switch (six tries; its messages are above)." >&2
            exit 1
        fi
        echo "==> Again in 30 seconds (try $((try + 1)) of 6)"
        sleep 30
    done
    echo "==> Restarting the VM into it"
    agent /usr/libexec/hoeen-vm-update --reboot || true
}

make_disk() {
    mkdir -p "$DIR"
    # the user of the VM (bootc-image-builder makes it), in the wheel group: sudo works
    cat > "$DIR/config.toml" <<EOF
[[customizations.user]]
name = "$USER_NAME"
password = "$USER_PASSWORD"
groups = ["wheel"]

[[customizations.filesystem]]
mountpoint = "/"
minsize = "$DISK_SIZE"
EOF
    # root's podman fetches it from the local registry: only the layers it doesn't have yet (podman save | podman load
    # copied all 10 GB every time); its previous one, untagged by this one, goes
    push_image
    echo "==> Root's podman fetches $IMAGE (only what it doesn't have)"
    sudo podman pull --tls-verify=false "$REGISTRY/hoeen:latest"
    sudo podman tag "$REGISTRY/hoeen:latest" "$IMAGE"
    sudo podman image prune -f > /dev/null
    sudo rm -rf "${DIR:?}/qcow2" "$RAW" "$RUN" "$VARS"
    echo "==> Making the disk (bootc-image-builder)"
    if ! sudo podman run --rm -it --privileged --pull=newer --security-opt label=type:unconfined_t \
        -v "$DIR":/output -v "$DIR/config.toml":/config.toml:ro \
        -v /var/lib/containers/storage:/var/lib/containers/storage \
        "$BUILDER" --type qcow2 --rootfs btrfs "$IMAGE"; then
        echo "==> bootc-image-builder couldn't; the image installs itself onto the disk instead (bootc install)"
        sudo rm -rf "${DIR:?}/qcow2"
        truncate -s "$DISK_SIZE" "$RAW"
        sudo podman run --rm --privileged --pid=host --security-opt label=type:unconfined_t \
            -v /dev:/dev -v /var/lib/containers:/var/lib/containers -v "$DIR":/output \
            "$IMAGE" bootc install to-disk --via-loopback --generic-image --filesystem btrfs --wipe /output/disk.raw
    fi
    sudo chown -R "$(id -u):$(id -g)" "$DIR"
    echo "==> Done: the disk is in $DIR. Start it: ./vm.sh"
}

fresh=no
headless=no
disks=()
for arg in "$@"; do
    case "$arg" in
        disk) make_disk; exit 0 ;;
        update) update_vm; exit 0 ;;
        online) online_vm; exit 0 ;;
        fresh) fresh=yes ;;
        --no-gl) GL=no ;;
        --headless) headless=yes; GL=no ;;
        --disk=*)
            file=${arg#--disk=}
            [ -e "$file" ] || { echo "No such disk: $file" >&2; exit 1; }
            format=raw
            [[ "$file" == *.qcow2 ]] && format=qcow2
            disks+=(-drive "file=$file,format=$format,if=virtio,discard=unmap") ;;
        *) echo "Unknown command $arg (disk, fresh, update, online, --no-gl, --headless, --disk=FILE)" >&2; exit 1 ;;
    esac
done
[ "$fresh" = yes ] && rm -f "$RUN" "$VARS"

if [ -e "$DISK" ]; then
    [ -e "$RUN" ] || qemu-img create -q -f qcow2 -b "$DISK" -F qcow2 "$RUN"
elif [ -e "$RAW" ]; then
    [ -e "$RUN" ] || qemu-img create -q -f qcow2 -b "$RAW" -F raw "$RUN"
else
    echo "No disk yet: ./vm.sh disk makes it (after ./build.sh)." >&2
    exit 1
fi
[ -e "$VARS" ] || cp /usr/share/edk2/x64/OVMF_VARS.4m.fd "$VARS"
# a second disk inside the computer, empty at first (it stays when the system disk is made anew)
[ -e "$DATA" ] || qemu-img create -q -f qcow2 "$DATA" 16G

# clipboard=on: QEMU's window (version 11 here) shares the clipboard with the VM (through the vdagent channel) only when asked;
# the vdagent's mouse=off: with it on, QEMU sends the pointer through the vdagent channel instead of the tablet as soon
# as the VM's spice-vdagent answers, and in GNOME's Wayland session those positions came out wrong: the shell didn't
# react to the pointer (the top bar least of all, the VM's cursor lagging below QEMU's)
display=gtk,zoom-to-fit=on,clipboard=on
[ "$FULLSCREEN" = yes ] && display+=,full-screen=on
[ "$headless" = yes ] && display=none
if [ "$GL" = yes ]; then
    graphics=(-device virtio-vga-gl,xres=1920,yres=1080 -display "$display",gl=on)
else
    graphics=(-device virtio-vga,xres=1920,yres=1080 -display "$display")
fi

echo "The VM gets ${MEMORY} of memory." >&2
[ -n "${MEMORY_WARNING:-}" ] && echo "$MEMORY_WARNING" >&2
exec qemu-system-x86_64 \
    -name "Hoeen OS (Fedora) VM" \
    -enable-kvm -machine q35 -cpu host -smp "$CPUS" -m "$MEMORY" \
    -drive if=pflash,format=raw,readonly=on,file="$CODE" \
    -drive if=pflash,format=raw,file="$VARS" \
    -drive file="$RUN",format=qcow2,if=virtio,discard=unmap \
    -drive file="$DATA",format=qcow2,if=virtio,discard=unmap \
    "${disks[@]}" \
    "${graphics[@]}" \
    -device virtio-tablet-pci -device virtio-keyboard-pci \
    -nic user,model=virtio-net-pci \
    -audiodev pipewire,id=sound -device intel-hda -device hda-duplex,audiodev=sound \
    -device virtio-serial-pci \
    -chardev qemu-vdagent,id=vdagent,name=vdagent,clipboard=on,mouse=off \
    -device virtserialport,chardev=vdagent,name=com.redhat.spice.0 \
    -chardev socket,path="$DIR/guest-agent.sock",server=on,wait=off,id=agent \
    -device virtserialport,chardev=agent,name=org.qemu.guest_agent.0 \
    -device virtio-rng-pci \
    -device virtio-balloon-pci,free-page-reporting=on \
    -qmp unix:"$DIR/qmp.sock",server=on,wait=off
