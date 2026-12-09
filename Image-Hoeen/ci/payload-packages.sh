#!/bin/bash
# The packages the image takes its payload from (build.sh: PAYLOAD), built where there is no Hoeen repository: in an
# Arch Linux container, for GitHub's workflow (.github/workflows/image.yml) or to try that here:
#
#     podman run --rm -v "$PWD":/src:ro -v /tmp/out:/out docker.io/library/archlinux:latest \
#         /src/Image-Hoeen/ci/payload-packages.sh /out
#
# Our packages are only files (makepkg packs them; what they need at run time comes with Fedora), omdrop-owl is built
# from its pinned upstream commit with Air Share's patches (AirShare-Hoeen/build-radio.sh does the same at home). Not
# signed: build.sh only unpacks them. Runs as root; makepkg runs as the user "builder".
set -euo pipefail

SRC=${SRC:-/src}
OUT=${1:?where the packages go}
# the parts the image needs (build-repo.sh's quick packages, but the installer, which is Arch's)
PARTS=(Clock-Hoeen Calendar-Hoeen Weather-Hoeen Reminders-Hoeen Hardware-Hoeen AirShare-Hoeen Desktop-Hoeen
       Notes-Hoeen Vitals-Hoeen/app Files-Hoeen TextEditor-Hoeen Calculator-Hoeen Preview-Hoeen Player-Hoeen
       Camera-Hoeen DiskUtility-Hoeen WindowsApps-Hoeen Passwords-Hoeen Backup-Hoeen Contacts-Hoeen Chess-Hoeen
       Fusion-Hoeen Photos-Hoeen Mail-Hoeen Epic-Hoeen)
OMDROP=https://github.com/t4t5/omdrop-owl.git
OMDROP_COMMIT=$(sed -n 's/^COMMIT=\([0-9a-f]*\).*/\1/p' "$SRC/AirShare-Hoeen/build-radio.sh")

echo "==> The tools (the PKGBUILDs' makedepends and what their build steps call)"
pacman -Syu --noconfirm --needed base-devel git rsync python sassc glib2 libxml2 imagemagick libjxl librsvg \
    gnome-backgrounds json-glib libnm gettext gtk-update-icon-cache > /dev/null

useradd -m builder 2> /dev/null || true
echo 'builder ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/builder
# a copy to build in (makepkg writes its version into the PKGBUILDs): what git has of the checkout, without what
# builds and tests leave there (.gitignore)
work=/home/builder/src
rm -rf "$work"
mkdir -p "$work"
git -c safe.directory='*' -C "$SRC" ls-files -z --cached --others --exclude-standard \
    | (cd "$SRC" && tar --null --no-recursion -T - -cf -) | tar -xf - -C "$work"
mkdir -p "$OUT"
chown -R builder: /home/builder "$OUT"

as_builder() { runuser -u builder -- env HOME=/home/builder "$@"; }

for part in "${PARTS[@]}"; do
    echo "==> $part"
    (cd "$work/$part" && as_builder env PKGDEST="$OUT" SRCDEST=/home/builder/sources BUILDDIR=/home/builder/build \
        makepkg --force --cleanbuild --nodeps --noconfirm > "/home/builder/${part//\//-}.log" 2>&1) || {
        tail -40 "/home/builder/${part//\//-}.log"
        echo "Building $part failed" >&2
        exit 1
    }
done

echo "==> omdrop-owl ($OMDROP_COMMIT)"
tree=/home/builder/omdrop-owl
as_builder git clone -q "$OMDROP" "$tree"
as_builder git -C "$tree" checkout -q "$OMDROP_COMMIT"
for patch in "$work"/AirShare-Hoeen/patches/omdrop-owl-*.patch; do
    as_builder git -C "$tree" apply "$patch"
done
# its own build needs come from Arch (--syncdeps, through sudo)
(cd "$tree" && as_builder env PKGDEST="$OUT" makepkg --force --cleanbuild --syncdeps --noconfirm \
    > /home/builder/omdrop-owl.log 2>&1) || {
    tail -40 /home/builder/omdrop-owl.log
    echo "Building omdrop-owl failed" >&2
    exit 1
}

rm -f "$OUT"/*-debug-*.pkg.tar.zst
# root's again (in a rootless container that is the user who started it)
chown -R 0:0 "$OUT"
echo "==> Done:"
ls "$OUT"
