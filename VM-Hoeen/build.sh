#!/bin/bash
# Builds the Hoeen test VM: the Hoeen desktop as a new system gets it (Arch Linux and the package hoeen-desktop from
# our package repository, see ../build-repo.sh), with the VM's own bits: its user, your keyboard, SF Pro, fastfetch.
#
#   ./build.sh            the VM (once; again with --force, which throws its disk away)
#   ./build.sh --packages only our packages anew (the repository); in the VM then: sudo pacman -Syu
#
# Run as your normal user from this folder; it asks for your password for the steps that need root (the disk image,
# installing into it). Nothing of your system is changed, besides packages pacman downloads into its cache.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(dirname "$HERE")
# shellcheck source=vm.conf
source "$HERE/vm.conf"
SF_PRO=${SF_PRO:-yes}
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/hoeen-vm
REPO=${HOEEN_REPO:-${XDG_DATA_HOME:-$HOME/.local/share}/hoeen-repo}/x86_64
BASE=$VM_DIR/hoeen-base.img

say() { echo "==> $*"; }
die() { echo "$*" >&2; exit 1; }

if [ "$(id -u)" = 0 ]; then
    die "Run this as your normal user; it uses sudo itself."
fi
mode=vm
case "${1:-}" in
    --force) mode=force ;;
    --packages) mode=packages ;;
    '') ;;
    *) die "Unknown option $1 (--force, --packages)" ;;
esac

missing=()
tools=(repo-add makepkg gpg)
[ "$mode" = packages ] || tools+=(pacstrap arch-chroot genfstab qemu-img sfdisk mkfs.fat mkfs.ext4 rsync)
for tool in "${tools[@]}"; do
    command -v "$tool" > /dev/null || missing+=("$tool")
done
[ "$mode" = packages ] || [ -e /usr/share/edk2/x64/OVMF_CODE.4m.fd ] || missing+=(OVMF)
if [ ${#missing[@]} -gt 0 ]; then
    echo "Missing: ${missing[*]}. Install the VM tools first:" >&2
    die "  sudo pacman -S --needed qemu-desktop arch-install-scripts edk2-ovmf dosfstools e2fsprogs rsync"
fi
if [ "$mode" = vm ] && [ -e "$BASE" ]; then
    die "The VM is there already ($BASE). ./run.sh starts it; ./build.sh --force builds it anew (its disk is lost)."
fi
# a VM that runs uses the disk being built anew: it has to be shut down first (only --packages may run beside it)
if [ "$mode" != packages ]; then
    for pid in $(pgrep "^qemu-system"); do
        if tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -qF -- "$VM_DIR/"; then
            die "The VM is running: shut it down first (in the VM: power off, or close its window)."
        fi
    done
fi

# ---------- 1. our packages, as a package repository (the VM installs from it, and updates later) ----------

say "1/4 Our packages: the repository (../build-repo.sh)"
"$ROOT/build-repo.sh"
if [ "$mode" = packages ]; then
    echo
    echo "Done. In the VM: sudo pacman -Syu"
    exit 0
fi

# ---------- 2. the disk ----------

say "2/4 The disk ($DISK_SIZE, sparse: it grows as it fills) in $VM_DIR"
sudo -v
mkdir -p "$VM_DIR"
# a build that was cut off can leave its disk mounted: let go of it first
if [ -e "$BASE" ]; then
    for dev in $(losetup --noheadings --output NAME --associated "$BASE" 2>/dev/null); do
        for target in $(findmnt -rn -o TARGET -S "${dev}p2" 2>/dev/null); do
            sudo gpgconf --homedir "$target/etc/pacman.d/gnupg" --kill all 2>/dev/null || true
            sudo umount -R "$target" 2>/dev/null || sudo umount -lR "$target" 2>/dev/null || true
        done
        sudo losetup -d "$dev" 2>/dev/null || true
    done
fi
rm -f "$BASE" "$VM_DIR/hoeen-base.done" "$VM_DIR/hoeen-run.qcow2" "$VM_DIR/OVMF_VARS.4m.fd"
truncate -s "$DISK_SIZE" "$BASE"
sfdisk --quiet "$BASE" <<'EOF'
label: gpt
size=512MiB, type=uefi, name=ESP
type=linux, name=hoeen
EOF

MNT=$(mktemp -d)
LOOP=$(sudo losetup --find --show --partscan "$BASE")
cleanup() {
    # pacstrap's key manager keeps running in the VM's system (and the disk busy)
    [ -d "$MNT/etc/pacman.d/gnupg" ] && sudo gpgconf --homedir "$MNT/etc/pacman.d/gnupg" --kill all 2>/dev/null || true
    if ! sudo umount -R "$MNT" 2>/dev/null; then
        echo "The VM's disk is still in use; it is let go as soon as nothing uses it." >&2
        sudo umount -lR "$MNT" 2>/dev/null || true
    fi
    sudo losetup -d "$LOOP" 2>/dev/null || true
    rmdir "$MNT" 2>/dev/null || true
}
trap cleanup EXIT
# only ever the loop device of this very file
[ "$(sudo losetup --noheadings --output BACK-FILE "$LOOP" | sed 's/ *$//')" = "$(realpath "$BASE")" ] ||
    die "$LOOP is not the VM's disk; stopped."
for _ in $(seq 50); do [ -e "${LOOP}p2" ] && break; sleep 0.1; done
sudo mkfs.fat -F 32 -n ESP "${LOOP}p1" > /dev/null
sudo mkfs.ext4 -q -L hoeen "${LOOP}p2"
sudo mount "${LOOP}p2" "$MNT"
sudo mkdir -p "$MNT/boot"
sudo mount "${LOOP}p1" "$MNT/boot"

# ---------- 3. installing ----------

say "3/4 Arch Linux and the Hoeen desktop (packages pacman has in its cache are not downloaded again)"
mkdir -p "$CACHE"
conf=$CACHE/pacman.conf
# our repository first: its gnome-control-center is the one taken. Not checked here: built and signed on this very
# computer, whose pacman doesn't know Hoeen's key (it would try to fetch it, and fail even with "Optional", as the
# repository is signed); the VM's own pacman checks it, with hoeen-keyring
awk -v repo="$REPO" '/^\[core\]/ && !done { print "[hoeen]\nSigLevel = Never\nServer = file://" repo "\n"; done = 1 } { print }' \
    /etc/pacman.conf > "$conf"
packages=($(sed 's/#.*//' "$HERE/packages.base") hoeen/hoeen-desktop)
# pacman's cache may hold another build of one of our packages under the same name (from before build-repo.sh kept
# unchanged versions): pacman would take it and stop with "invalid or corrupted package". Such copies go.
cache=$(pacman-conf CacheDir 2>/dev/null | head -1)
cache=${cache:-/var/cache/pacman/pkg/}
for file in "$REPO"/*.pkg.tar.zst; do
    cached=${cache%/}/$(basename "$file")
    if [ -e "$cached" ] && ! cmp -s "$file" "$cached"; then
        echo "    a different $(basename "$file") in pacman's cache: removed"
        sudo rm -f "$cached" "$cached.sig"
    fi
done
# the VM has no fan chip: Hardware Hoeen's search for its driver (it would find yours) is skipped
sudo install -D -m 644 /dev/stdin "$MNT/etc/modules-load.d/hoeen-fans.conf" <<< '# the Hoeen VM has no fan chip'
sudo pacstrap -C "$conf" -c -K "$MNT" "${packages[@]}"
sudo gpgconf --homedir "$MNT/etc/pacman.d/gnupg" --kill all 2>/dev/null || true
sudo genfstab -U "$MNT" | sudo tee -a "$MNT/etc/fstab" > /dev/null
{
    echo '# the checkout and our package repository, shared read-only by run.sh'
    echo 'hoeen /mnt/hoeen 9p trans=virtio,version=9p2000.L,ro,nofail,x-systemd.automount 0 0'
    echo 'hoeenrepo /mnt/hoeen-repo 9p trans=virtio,version=9p2000.L,ro,nofail,x-systemd.automount 0 0'
} | sudo tee -a "$MNT/etc/fstab" > /dev/null
# updates of ours come from the shared repository (./build.sh --packages, then sudo pacman -Syu in the VM)
sudo sed -i '0,/^\[core\]/s//[hoeen]\nSigLevel = Required\nServer = file:\/\/\/mnt\/hoeen-repo\n\n[core]/' \
    "$MNT/etc/pacman.conf"
# pacstrap read our list of packages without its signature (see above): the VM's pacman, which checks it, gets it
sudo install -m 644 "$REPO/hoeen.db.sig" "$MNT/var/lib/pacman/sync/hoeen.db.sig"

# ---------- 4. what only the VM has ----------

say "4/4 The VM's own: your keyboard, SF Pro, fastfetch, no screen blanking"
# your keyboard, and no blanking (the defaults of Hoeen are in hoeen-defaults: this file comes after them)
{
    echo "# The Hoeen VM's own settings (VM-Hoeen/build.sh), after Hoeen's defaults (00-hoeen)"
    echo "[org/gnome/desktop/input-sources]"
    echo "sources=$(gsettings get org.gnome.desktop.input-sources sources 2>/dev/null || echo "[('xkb', 'us')]")"
    echo
    echo "[org/gnome/desktop/session]"
    echo "idle-delay=uint32 0"
} | sudo install -D -m 644 /dev/stdin "$MNT/etc/dconf/db/hoeen.d/50-vm"
# SF Pro as on your desktop (Hoeen itself has Inter in its place: Apple doesn't allow SF Pro to be passed on)
if [ "$SF_PRO" = yes ]; then
    fonts=$(fc-list --format '%{file}\n' 'SF Pro Display' | sort -u)
    if [ -n "$fonts" ]; then
        sudo install -d "$MNT/usr/local/share/fonts/sf-pro"
        while IFS= read -r font; do
            sudo install -m 644 "$font" "$MNT/usr/local/share/fonts/sf-pro/"
        done <<< "$fonts"
    fi
fi
# the terminal greets with fastfetch, as on your desktop: your .bashrc's lines with it, and its settings if you have
# some (the VM's user gets them from /etc/skel)
copy() { sudo rsync -a --chown=root:root --chmod=Dgo+rx,Fgo+r "$@"; }
if grep -q fastfetch ~/.bashrc 2>/dev/null; then
    { echo; echo "# from the desktop the VM was built on"; grep fastfetch ~/.bashrc; } \
        | sudo tee -a "$MNT/etc/skel/.bashrc" > /dev/null
fi
if [ -d ~/.config/fastfetch ]; then
    sudo install -d "$MNT/etc/skel/.config"
    copy --copy-links ~/.config/fastfetch "$MNT/etc/skel/.config/"
fi

# in the VM: hoeen-sync takes over the checkout's current state without building anew
sudo install -D -m 755 "$HERE/guest/hoeen-sync" "$MNT/usr/local/bin/hoeen-sync"

# the system: language, time, keyboard, the user, booting
sudo install -m 644 /etc/vconsole.conf "$MNT/etc/vconsole.conf"
grep -v '^#' /etc/locale.gen | grep . | sudo tee -a "$MNT/etc/locale.gen" > /dev/null || true
sudo install -m 644 /etc/locale.conf "$MNT/etc/locale.conf"
echo hoeen-vm | sudo tee "$MNT/etc/hostname" > /dev/null
root_uuid=$(sudo blkid -s UUID -o value "${LOOP}p2")
sudo arch-chroot "$MNT" /bin/bash -e <<EOF
ln -sf $(readlink /etc/localtime) /etc/localtime
locale-gen > /dev/null
useradd -m -G wheel -s /bin/bash "$USER_NAME"
echo "$USER_NAME:$USER_PASSWORD" | chpasswd
echo '%wheel ALL=(ALL:ALL) NOPASSWD: ALL' > /etc/sudoers.d/10-hoeen-vm
chmod 440 /etc/sudoers.d/10-hoeen-vm
systemctl enable gdm NetworkManager bluetooth cups.socket > /dev/null 2>&1
# the clipboard with the host (the guest agent starts by itself when the VM has its channel)
systemctl enable spice-vdagentd.socket > /dev/null 2>&1 || true
# the VM's disk and graphics: the initramfs carries their drivers (it is made on this machine, which has others)
sed -i 's/^MODULES=.*/MODULES=(virtio_pci virtio_blk virtio_gpu ext4 vfat)/; s/ autodetect//' /etc/mkinitcpio.conf
mkinitcpio -P > /tmp/mkinitcpio.log 2>&1 || { cat /tmp/mkinitcpio.log; exit 1; }
bootctl install --variables=no > /tmp/bootctl.log 2>&1 || bootctl install --no-variables >> /tmp/bootctl.log 2>&1 ||
    { cat /tmp/bootctl.log; exit 1; }
mkdir -p /boot/loader/entries
printf 'default hoeen.conf\ntimeout 0\n' > /boot/loader/loader.conf
printf 'title Hoeen\nlinux /vmlinuz-linux\ninitrd /initramfs-linux.img\noptions root=UUID=$root_uuid rw quiet\n' \
    > /boot/loader/entries/hoeen.conf
dconf update
EOF
if [ "$AUTOLOGIN" = yes ]; then
    printf '[daemon]\nAutomaticLoginEnable=True\nAutomaticLogin=%s\n' "$USER_NAME" |
        sudo tee "$MNT/etc/gdm/custom.conf" > /dev/null
fi

cleanup
trap - EXIT
# run.sh starts only a VM whose building got to here
touch "$VM_DIR/hoeen-base.done"
echo
echo "Done: $(du -h --apparent-size "$BASE" | cut -f1) disk, $(du -h "$BASE" | cut -f1) of it used."
echo "Start it with ./run.sh (user $USER_NAME, password $USER_PASSWORD)."
