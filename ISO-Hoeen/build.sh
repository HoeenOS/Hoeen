#!/bin/bash
# Builds Hoeen's ISO: a live system with the Hoeen desktop, to try it from a USB stick and to install it (Install Hoeen
# opens by itself and is first in the dock). It is Arch's archiso with its releng profile, and on top of it:
#
#   - our package repository (../build-repo.sh, built first) in the build and on the stick (/opt/hoeen-repo),
#   - hoeen-desktop and hoeen-installer, graphics drivers for whatever computer it starts on,
#   - the live user "hoeen", logged in straight away, no screen lock,
#   - NetworkManager (the top bar's Wi-Fi) instead of systemd-networkd and iwd,
#   - the language, keyboard and time zone of this computer (iso.conf to choose others).
#
#     ./build.sh            builds ~/.cache/hoeen-iso/out/hoeen-<date>-x86_64.iso (asks for your password: archiso's
#                           mkarchiso runs as root); write it to a stick with Disks, or: sudo dd if=… of=/dev/sdX
#     ./build.sh --no-repo  takes the repository as it is
#     ./build.sh --profile  only makes the profile (~/.cache/hoeen-iso/profile), no ISO
#     ./test.sh             starts the ISO in a VM with an empty disk to install onto
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(dirname "$HERE")
# shellcheck source=iso.conf
source "$HERE/iso.conf"
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/hoeen-iso
REPO=${HOEEN_REPO:-${XDG_DATA_HOME:-$HOME/.local/share}/hoeen-repo}/x86_64
RELENG=${RELENG:-/usr/share/archiso/configs/releng}
PROFILE=$CACHE/profile

say() { echo "==> $*"; }
die() { echo "$*" >&2; exit 1; }

[ "$(id -u)" != 0 ] || die "Run this as your normal user; it uses sudo itself."
only_profile=no
skip_repo=no
for arg in "$@"; do
    case "$arg" in
        --profile) only_profile=yes ;;
        --no-repo) skip_repo=yes ;;
        *) die "Unknown option $arg (--no-repo, --profile)" ;;
    esac
done
[ -d "$RELENG" ] || die "archiso is missing: sudo pacman -S archiso"
[ "$only_profile" = yes ] || command -v mkarchiso > /dev/null || die "archiso is missing: sudo pacman -S archiso"

# this computer's language, keyboard and time zone, unless iso.conf names others
LIVE_LOCALE=${LIVE_LOCALE:-$(. /etc/locale.conf 2>/dev/null; echo "${LANG:-en_US.UTF-8}")}
LIVE_KEYMAP=${LIVE_KEYMAP:-$(. /etc/vconsole.conf 2>/dev/null; echo "${KEYMAP:-us}")}
LIVE_XKB=${LIVE_XKB:-$(localectl status 2>/dev/null | awk -F': ' '/X11 Layout/ { print $2 }')}
LIVE_XKB=${LIVE_XKB:-us}
LIVE_TIMEZONE=${LIVE_TIMEZONE:-$(timedatectl show -p Timezone --value 2>/dev/null || echo UTC)}

if [ "$skip_repo" = no ]; then
    say "Our packages (../build-repo.sh)"
    "$ROOT/build-repo.sh"
fi
[ -e "$REPO/hoeen.db" ] || die "No package repository in $REPO: run ../build-repo.sh"

# ---------- the profile: releng with ours on top ----------

say "The profile (archiso's releng, Hoeen on top) in $PROFILE"
mkdir -p "$CACHE"
rm -rf "${PROFILE:?}"
cp -a "$RELENG" "$PROFILE"
cp -a "$HERE/overlay/." "$PROFILE/"
air=$PROFILE/airootfs

cat >> "$PROFILE/profiledef.sh" <<'EOF'

# Hoeen (ISO-Hoeen/build.sh)
iso_name="hoeen"
iso_label="HOEEN_$(date --date="@${SOURCE_DATE_EPOCH:-$(date +%s)}" +%Y%m)"
iso_publisher="Hoeen"
iso_application="Hoeen Live"
file_permissions+=(
  ["/etc/sudoers.d/10-hoeen-live"]="0:0:440"
  ["/usr/local/bin/hoeen-live-user"]="0:0:755"
)
EOF
{ echo; cat "$HERE/packages.hoeen"; } >> "$PROFILE/packages.x86_64"
# the boot menus name Hoeen; the live system writes into RAM, up to 4 GB (archiso's 256 MB is too little for GNOME)
sed -i 's/Arch Linux install medium/Hoeen/g; s/Arch Linux/Hoeen (Arch Linux)/g' \
    "$PROFILE"/efiboot/loader/entries/*.conf "$PROFILE"/syslinux/*.cfg "$PROFILE"/grub/*.cfg 2>/dev/null || true
sed -i '/^options /s/$/ cow_spacesize=4G/' "$PROFILE"/efiboot/loader/entries/*.conf
sed -i '/^ *APPEND .*archisobasedir/s/$/ cow_spacesize=4G/' "$PROFILE"/syslinux/*.cfg
sed -i '/^ *linux .*archisobasedir/s/$/ cow_spacesize=4G/' "$PROFILE"/grub/*.cfg

# NetworkManager instead of systemd-networkd and iwd; GDM, Bluetooth, the live user
units=$air/etc/systemd/system
rm -f "$units"/multi-user.target.wants/{iwd,systemd-networkd}.service \
      "$units"/sockets.target.wants/systemd-networkd.socket \
      "$units"/network-online.target.wants/systemd-networkd-wait-online.service \
      "$units"/dbus-org.freedesktop.network1.service
rm -rf "$units"/systemd-networkd-wait-online.service.d
mkdir -p "$units"/{multi-user,bluetooth,network-online}.target.wants
ln -sf /usr/lib/systemd/system/NetworkManager.service "$units/multi-user.target.wants/NetworkManager.service"
ln -sf /usr/lib/systemd/system/NetworkManager-dispatcher.service "$units/dbus-org.freedesktop.nm-dispatcher.service"
ln -sf /usr/lib/systemd/system/NetworkManager-wait-online.service \
    "$units/network-online.target.wants/NetworkManager-wait-online.service"
ln -sf /usr/lib/systemd/system/bluetooth.service "$units/bluetooth.target.wants/bluetooth.service"
ln -sf /usr/lib/systemd/system/gdm.service "$units/display-manager.service"
ln -sf /etc/systemd/system/hoeen-live-user.service "$units/multi-user.target.wants/hoeen-live-user.service"

# the language, keyboard and time zone
echo "hoeen" > "$air/etc/hostname"
echo "LANG=$LIVE_LOCALE" > "$air/etc/locale.conf"
printf '%s UTF-8\nen_US.UTF-8 UTF-8\n' "${LIVE_LOCALE%.UTF-8}.UTF-8" | sort -u > "$air/etc/locale.gen"
echo "KEYMAP=$LIVE_KEYMAP" > "$air/etc/vconsole.conf"
install -Dm644 /dev/stdin "$air/etc/X11/xorg.conf.d/00-keyboard.conf" <<EOF
Section "InputClass"
    Identifier "system-keyboard"
    MatchIsKeyboard "on"
    Option "XkbLayout" "$LIVE_XKB"
EndSection
EOF
ln -sf "/usr/share/zoneinfo/$LIVE_TIMEZONE" "$air/etc/localtime"

# the live session: the installer first in the dock and opening by itself, no screen lock or blanking
favorites=$(sed -n 's/^favorite-apps=\[\(.*\)\]$/\1/p' "$ROOT/Desktop-Hoeen/defaults/00-hoeen")
install -Dm644 /dev/stdin "$air/etc/dconf/db/hoeen.d/60-live" <<EOF
# Hoeen's live system (ISO-Hoeen/build.sh), after Hoeen's defaults
[org/gnome/shell]
favorite-apps=['io.github.rettungsreifen.Installer.desktop',$favorites]

[org/gnome/desktop/input-sources]
sources=[('xkb', '$LIVE_XKB')]

[org/gnome/desktop/screensaver]
lock-enabled=false

[org/gnome/desktop/session]
idle-delay=uint32 0
EOF
install -Dm644 "$ROOT/Installer-Hoeen/data/io.github.rettungsreifen.Installer.desktop" \
    "$air/etc/xdg/autostart/io.github.rettungsreifen.Installer.desktop"

# the build installs from our repository without checking it (built and signed here; this computer's pacman doesn't
# know Hoeen's key and would fail even with "Optional"); the live system has it from the stick, checked with
# hoeen-keyring
install -Dm644 "$PROFILE/pacman.conf" "$air/etc/pacman.conf"
add_repo() { # file siglevel server
    awk -v sig="$2" -v server="$3" \
        '/^\[core\]/ && !done { print "[hoeen]\nSigLevel = " sig "\nServer = " server "\n"; done = 1 } { print }' \
        "$1" > "$1.new"
    mv "$1.new" "$1"
}
add_repo "$PROFILE/pacman.conf" "Never" "file://$REPO"
add_repo "$air/etc/pacman.conf" "Required" "file:///opt/hoeen-repo"
install -d "$air/opt/hoeen-repo"
cp -a "$REPO/." "$air/opt/hoeen-repo/"
echo "HOEEN_REPO_URL='$HOEEN_REPO_URL'" > "$air/etc/hoeen-installer.conf"

# ---------- the ISO ----------

if [ "$only_profile" = yes ]; then
    echo "The profile: $PROFILE"
    exit 0
fi

say "The ISO (mkarchiso as root: your password; it downloads Arch's packages, several minutes)"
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
mkdir -p "$CACHE/out"
sudo rm -rf "${CACHE:?}/work"
sudo mkarchiso -v -w "$CACHE/work" -o "$CACHE/out" "$PROFILE"
sudo rm -rf "${CACHE:?}/work"
iso=$(ls -t "$CACHE"/out/hoeen-*.iso | head -1)
sudo chown "$(id -u):$(id -g)" "$iso"
echo
echo "Done: $iso ($(du -h "$iso" | cut -f1)). ./test.sh tries it in a VM."
