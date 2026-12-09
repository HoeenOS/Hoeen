#!/bin/bash
# Builds GNOME Settings the Hoeen way and installs it in place of Arch's package (same name, pkgrel with the build's
# time added, "1.202610160036": every build is a new version, so systems that get it from Hoeen's repository
# update): the Fans, RGB Lighting, Vitals and Widgets pages, Color and Multitasking as pages of Displays, Keyboard and
# Mouse & Touchpad as one page with tabs, Internet Accounts (calendars and contacts) in place of Online Accounts, the
# Apps page as a list of installed apps (kind, size, Uninstall),
# battery times of wireless devices on the Power page, and the sidebar grouped like macOS's System Settings. When an update of gnome-control-center brings back
# Arch's own build, pacman says so; run this again then. Run as your normal user.
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
WORK=${XDG_CACHE_HOME:-$HOME/.cache}/hardware-hoeen/gnome-control-center
STAMP=${XDG_CACHE_HOME:-$HOME/.cache}/hardware-hoeen/settings-build.stamp

if [ "$(id -u)" = 0 ]; then
    echo "Run this as your normal user; makepkg asks for your password itself." >&2
    exit 1
fi

# build the version that is installed (for ours, the Arch release it was made from)
installed=$(pacman -Q gnome-control-center | awk '{print $2}')

# what was built: the installed version and the pages and patch here
stamp="$installed $(cd "$HERE/gnome-control-center" && find panels po hoeen-settings.patch -type f -print0 | sort -z |
    xargs -0 sha256sum | sha256sum | cut -d' ' -f1)"
# --if-changed (used by update.sh): nothing to do when that is what is installed
if [ "${1:-}" = --if-changed ] && [ "$(cat "$STAMP" 2>/dev/null)" = "$stamp" ]; then
    echo "==> GNOME Settings is up to date"
    exit 0
fi
pkgver=${installed%-*}
pkgrel=${installed##*-}
pkgrel=${pkgrel%%.*}
tag="$pkgver-$pkgrel"
echo "==> GNOME Settings $tag"

rm -rf "$WORK"
mkdir -p "$(dirname "$WORK")"
git clone --quiet --depth 1 --branch "$tag" \
    https://gitlab.archlinux.org/archlinux/packaging/packages/gnome-control-center.git "$WORK"

# makepkg checks the signature of GNOME's release tag with the key Arch ships next to the recipe
gpg --quiet --import "$WORK"/keys/pgp/*.asc

tar -czf "$WORK/hoeen-panels.tar.gz" -C "$HERE/gnome-control-center" panels po hoeen-settings.patch

{ echo; echo "# ---- Hoeen: own pages and a new arrangement ----"; echo "pkgrel+=.$(date -u +%Y%m%d%H%M)"; } \
    >> "$WORK/PKGBUILD"
cat >> "$WORK/PKGBUILD" <<'EOF'

source+=(hoeen-panels.tar.gz)
b2sums+=(SKIP)
# Internet Accounts lists evolution-data-server's accounts
depends+=(evolution-data-server)

eval "_arch_$(declare -f prepare)"

prepare() {
  _arch_prepare
  cd "$srcdir/$pkgbase"
  cp -r "$srcdir/panels/fans" "$srcdir/panels/rgb" "$srcdir/panels/vitals" "$srcdir/panels/widgets" \
    "$srcdir/panels/help" "$srcdir/panels/parental" "$srcdir/panels/internet-accounts" panels/
  # the System panel's pages of ours: Acknowledgements, Software Update, Storage
  cp -r "$srcdir"/panels/system/* panels/system/
  # the Apps panel's Folders page (what an app from the app store may open)
  cp -r "$srcdir/panels/applications/folders" panels/applications/
  git apply "$srcdir/hoeen-settings.patch"
  # GNOME's obsolete entries (#~) would win over ours for the same text
  msgattrib --no-obsolete po/de.po -o po/de.po
  msgcat --use-first po/de.po "$srcdir/po/de.po" -o po/de.po
}
EOF

cd "$WORK"
# -s installs the build tools (asks for your password), -r removes them again afterwards; --noconfirm, so that a
# mistyped answer at pacman's questions cannot stop the build or skip the install after it
makepkg --syncdeps --rmdeps --install --nocheck --noconfirm

# the installed version is now ours (pkgrel .1)
installed=$(pacman -Q gnome-control-center | awk '{print $2}')
echo "$installed ${stamp#* }" > "$STAMP"

echo
echo "==> Done. Open Settings: Vitals, Fans and RGB Lighting are a group of their own, Widgets is next to Appearance,"
echo "    Keyboard & Mouse is one page, Color Management and Multitasking are in Displays, Internet Accounts (calendars"
echo "    and contacts) replaces Online Accounts, and Power shows how long wireless devices' batteries last."
