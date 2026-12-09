#!/bin/bash
# The image's base, made once and kept while only our parts change (the Containerfile's first step of the last
# stage; setup.sh does what depends on our parts, after them): what our parts need from Fedora, the GNOME apps Hoeen
# has its own of taken out, Wine as Hoeen needs it, the SELinux rule for Wine, Hoeen OS's name instead of Fedora's,
# the boot splash and the initramfs with it, Firefox's install hash. All of it changes only with Fedora's packages,
# packages.add/.remove, the Wine stage or the boot splash; then podman builds it again, else it comes from its cache.
set -euxo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
list() { grep -v '^\s*#' "$1" | grep -v '^\s*$'; }

# ---- packages ----
# shellcheck disable=SC2046
dnf -y install $(list "$HERE/packages.add")
# power profiles (the quick settings' and Settings' Power Mode): power-profiles-daemon, small and in C, in place of
# Fedora's tuned-ppd and tuned (two Python daemons, 50 MB at rest; tuned goes with packages.remove)
if rpm -q tuned-ppd > /dev/null 2>&1; then
    dnf -y swap tuned-ppd power-profiles-daemon
fi
rpm -q power-profiles-daemon > /dev/null || { echo "power-profiles-daemon missing" >&2; exit 1; }
# the GNOME apps Hoeen has its own of, as far as the image has them (Nautilus stays: GNOME's file chooser uses it)
remove=()
for package in $(list "$HERE/packages.remove"); do
    if rpm -q "$package" > /dev/null 2>&1; then
        remove+=("$package")
    fi
done
if [ ${#remove[@]} -gt 0 ]; then
    dnf -y remove "${remove[@]}"
fi
# what we add and the desktop itself must be there: dnf passes over what it can't install (a package another one
# obsoletes) with "Nothing to do", and a removal takes what needs it with it
# shellcheck disable=SC2046
missing=$(rpm -q gnome-shell gdm gnome-control-center $(list "$HERE/packages.add") | grep 'not installed' || true)
if [ -n "$missing" ]; then
    echo "Missing after the packages step (not installable, e.g. obsoleted by another package, or taken out with" >&2
    echo "something in packages.remove):" >&2
    echo "$missing" >&2
    exit 1
fi
# Fedora's logos swapped for neutral ones (what Fedora asks of systems made from it)
dnf -y swap fedora-logos generic-logos
if rpm -q fedora-logos-httpd > /dev/null 2>&1; then
    dnf -y swap fedora-logos-httpd generic-logos-httpd
fi
dnf clean all

# SELinux: Wine's 32-bit part needs execmod on /usr, which composefs makes the kernel check as kernel_t too
# (image/selinux/hoeen-wine.cil explains); -n: no policy to load into a running kernel while the image is built
semodule -n -i "$HERE/selinux/hoeen-wine.cil"
semodule -l | grep -qx hoeen-wine || { echo "SELinux module hoeen-wine missing" >&2; exit 1; }
rm -rf /etc/selinux/targeted/previous

# Wine as Hoeen needs it (the Containerfile's stage "wine", from the source of the same Wine): the DLLs
# ../wine/hoeen-wine.patch changes in place of Fedora's, and Hoeen's look for Windows programs (themes: light and dark,
# with the colours, fonts and settings Windows Apps imports into a drive with them); wine-build tells Windows Apps
# when drives made before need bringing up to them
wine_version=$(rpm -q --qf '%{VERSION}-%{RELEASE}' wine-core.x86_64)
if [ "$wine_version" != "$(cat /tmp/hoeen/wine/VERSION)" ]; then
    echo "Wine $wine_version is installed, the stage \"wine\" built its DLLs for $(cat /tmp/hoeen/wine/VERSION):" \
         "build again with ./build.sh --fresh-wine" >&2
    exit 1
fi
for arch in x86_64-windows i386-windows; do
    install -m 644 /tmp/hoeen/wine/$arch/*.dll "/usr/lib64/wine-wow64/wine/$arch/"
done
install -Dm644 -t /usr/share/hoeen-windows/themes /tmp/hoeen/wine/themes/*
install -m 644 /tmp/hoeen/wine/BUILD-ID /usr/share/hoeen-windows/wine-build

# ---- Hoeen OS, not Fedora: our name and logo (os-release: the first start's welcome, Settings' About page, the
# boot menu; the logo itself comes with our parts) ----
version=$(sed -n 's/^VERSION_ID=//p' /usr/lib/os-release)
sed -i -e 's/^NAME=.*/NAME="Hoeen OS"/' \
    -e 's/^PRETTY_NAME=.*/PRETTY_NAME="Hoeen OS"/' \
    -e "s/^VERSION=.*/VERSION=\"$version\"/" \
    -e 's/^LOGO=.*/LOGO=hoeen-logo/' \
    -e 's/^DEFAULT_HOSTNAME=.*/DEFAULT_HOSTNAME="hoeen"/' \
    -e '/^HOME_URL=/d' -e '/^DOCUMENTATION_URL=/d' -e '/^SUPPORT_URL=/d' -e '/^BUG_REPORT_URL=/d' \
    -e '/^VARIANT=/d' -e '/^VARIANT_ID=/d' /usr/lib/os-release
printf 'VARIANT="Hoeen"\nVARIANT_ID=hoeen\n' >> /usr/lib/os-release

# the boot splash: Hoeen's (files/usr/share/plymouth/themes/hoeen): its logo with a spinner, and "Restarting…" or
# "Shutting Down…" when the computer restarts or shuts down, in the system's language (Plymouth translates its texts
# with its own catalog: ours added to the German one); the splash runs from the initramfs, which is made anew with it
python3 "$HERE/plymouth-theme.py" /tmp/hoeen/boot/hoeen-logo.svg /usr/share/plymouth/themes/hoeen \
    /usr/share/plymouth/themes/spinner
catalog=/usr/share/locale/de/LC_MESSAGES/plymouth.mo
msgunfmt "$catalog" > /tmp/plymouth-de.po
cat >> /tmp/plymouth-de.po <<'PO'

msgid "Restarting…"
msgstr "Wird neu gestartet…"

msgid "Shutting Down…"
msgstr "Wird heruntergefahren…"
PO
msgfmt -o "$catalog" /tmp/plymouth-de.po
rm -f /tmp/plymouth-de.po
plymouth-set-default-theme hoeen
kernel=$(ls /usr/lib/modules)
dracut --no-hostonly --kver "$kernel" --reproducible --zstd --add ostree -f "/usr/lib/modules/$kernel/initramfs.img"
chmod 0600 "/usr/lib/modules/$kernel/initramfs.img"

# ---- Firefox finds the profile hoeen-look-setup makes (with MacTahoe's Firefox theme) under a hash of the folder
# it is installed in, Fedora's another than Arch's: Firefox started once without a window writes it down ----
probe=$(mktemp -d)
HOME=$probe XDG_CONFIG_HOME=$probe/.config MOZ_NO_REMOTE=1 MOZ_DISABLE_CONTENT_SANDBOX=1 \
    timeout 120 firefox --headless --no-remote --screenshot "$probe/shot.png" about:blank > /dev/null 2>&1 || true
hash=$(sed -n 's/^\[\([0-9A-F]\{16\}\)\]$/\1/p' "$probe"/.config/mozilla/firefox/installs.ini \
    "$probe"/.mozilla/firefox/installs.ini 2> /dev/null | head -1 || true)
rm -rf "${probe:?}"
mkdir -p /usr/share/hoeen-look
if [ -n "$hash" ]; then
    echo "$hash" > /usr/share/hoeen-look/firefox-install-hash
else
    echo "WARNING: Firefox's install hash unknown; new users' Firefox starts without MacTahoe's theme" >&2
fi

# ---- what dnf left behind in /var and /run (a system's /var is its own, not the image's) ----
rm -rf /var/lib/dnf /var/cache/libdnf5 /var/cache/ldconfig/aux-cache /var/log/dnf5.log* /run/dnf
