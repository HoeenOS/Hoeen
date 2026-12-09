#!/bin/bash
# Hoeen OS's installer ISO: Fedora's network install image (Everything netinst, 1.3 GB) with Hoeen's kickstart
# (hoeen.ks: the newest Hoeen from its registry onto the disk) and Anaconda's settings for Hoeen (updates/: the user is
# made at the first start; Hoeen's name and look). Small, because the system itself is fetched while installing: it
# needs the internet.
#
#     ./build-iso.sh [VERSION]    → ../work/iso/hoeen-os-VERSION-x86_64.iso and its .sha256 (OUT=… for elsewhere)
#
# Runs as your user; mkksiso (Fedora's lorax) works in a Fedora container. GitHub's workflow iso.yml runs it for each
# release and puts the ISO there. HOEEN_KS=FILE another kickstart (e.g. one that installs without asking, for a test).
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
VERSION=${1:-dev}
OUT=${OUT:-$HERE/../work/iso}
KS=${HOEEN_KS:-$HERE/hoeen.ks}
FEDORA=45
# Fedora's image and its checksum, from Fedora's CHECKSUM file (signed with the key "Fedora (45)
# <fedora-45-primary@fedoraproject.org>", checked when this was written)
NETINST=Fedora-Everything-netinst-x86_64-45-1.4.iso
SHA256=42abc36792f91575b2f541db19110cc661864819031e57cd5f5c9ec764ebbddf
URL=https://dl.fedoraproject.org/pub/fedora/linux/releases/$FEDORA/Everything/x86_64/iso/$NETINST
CACHE=${XDG_CACHE_HOME:-$HOME/.cache}/hoeen-iso
NAME=hoeen-os-$VERSION-x86_64.iso

command -v podman > /dev/null || { echo "podman is missing" >&2; exit 1; }
mkdir -p "$CACHE" "$OUT"
OUT=$(cd "$OUT" && pwd)

if ! echo "$SHA256  $CACHE/$NETINST" | sha256sum -c --status 2> /dev/null; then
    echo "==> Fedora's network install image ($NETINST)"
    curl -fL --retry 3 -o "$CACHE/$NETINST.part" "$URL"
    echo "$SHA256  $CACHE/$NETINST.part" | sha256sum -c --status || { echo "$NETINST: wrong checksum" >&2; exit 1; }
    mv "$CACHE/$NETINST.part" "$CACHE/$NETINST"
fi

echo "==> $NAME"
rm -f "$OUT/$NAME" "$OUT/$NAME.sha256"
# the boot menu says Hoeen OS ("Install Hoeen OS"); the updates image (Anaconda's settings) as a cpio archive, the way
# Anaconda takes it. mkksiso would make the UEFI boot image (a FAT image with the boot menu) anew with mkefiboot,
# which needs loop devices, so root: instead the changed boot menu is copied into Fedora's (mtools), and xorriso puts
# that back into the ISO with the same boot setup
podman run --rm -v "$CACHE:/in:ro" -v "$HERE/updates:/updates:ro" -v "$KS:/hoeen.ks:ro" -v "$OUT:/out" \
    "registry.fedoraproject.org/fedora:$FEDORA" sh -euc '
        dnf -q -y install lorax xorriso cpio mtools isomd5sum > /dev/null
        # the installer names Hoeen OS and its version (the product in .buildstamp)
        cp -a /updates /tmp/updates
        printf "[Main]\nProduct=Hoeen OS\nVersion=%s\nBugURL=https://github.com/HoeenOS/Hoeen/issues\nIsFinal=True\n" \
            "'"$VERSION"'" > /tmp/updates/.buildstamp
        (cd /tmp/updates && find . -mindepth 1 | LC_ALL=C sort | cpio --quiet -o -H newc -R 0:0 | gzip -9n) \
            > /tmp/updates.img
        mkksiso --skip-mkefiboot --no-md5sum --ks /hoeen.ks -u /tmp/updates.img -V Hoeen-OS-x86_64 \
            -R "Fedora '"$FEDORA"'" "Hoeen OS" "/in/'"$NETINST"'" /tmp/stage.iso
        xorriso -osirrox on -indev /tmp/stage.iso -extract /EFI/BOOT/grub.cfg /tmp/grub.cfg 2> /dev/null
        # the UEFI boot image is the ISO'"'"'s appended partition 2 (start and size in 512-byte blocks)
        set -- $(xorriso -indev /tmp/stage.iso -report_system_area plain 2> /dev/null \
            | awk "/^GPT start and size : +2 /{print \$7, \$8}")
        dd if=/tmp/stage.iso of=/tmp/efiboot.img bs=512 skip="$1" count="$2" status=none
        mcopy -o -i /tmp/efiboot.img /tmp/grub.cfg ::/EFI/BOOT/grub.cfg
        xorriso -indev /tmp/stage.iso -outdev "/out/'"$NAME"'" -boot_image any replay \
            -append_partition 2 0xef /tmp/efiboot.img 2> /dev/null
        implantisomd5 --force "/out/'"$NAME"'" > /dev/null'
(cd "$OUT" && sha256sum "$NAME" > "$NAME.sha256")
ls -l "$OUT/$NAME"
