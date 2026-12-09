#!/bin/bash
# Makes the image Hoeen after our parts are in (the Containerfile's last step; quick, as it runs at every build):
# what Arch's pacman hooks do after every update (dconf, schemas, icon caches, fonts, the hidden apps), Fedora's names
# in our defaults, the check that our compiled programs find their libraries, the services switched on. What changes
# seldom (packages, Wine, the name, the boot splash) is setup-base.sh's, in a layer of its own before.
set -euxo pipefail

# our compiled programs find all their libraries (the payload's other parts are only scripts and data)
missing=$(for file in /usr/bin/hoeen-* /usr/lib/hoeen-rgb/* /usr/lib/omdrop/* /usr/lib/hardware-hoeen/*; do
    if [ -f "$file" ] && [ "$(head -c 4 "$file" | od -An -c | tr -d ' ')" = '177ELF' ]; then
        ldd "$file" | grep 'not found' | sed "s|^|$file: |"
    fi
done)
if [ -n "$missing" ]; then
    echo "Libraries missing in the image:" >&2
    echo "$missing" >&2
    exit 1
fi

# ---- Fedora's names: its Firefox is org.mozilla.firefox, Arch's (whose name our defaults use) firefox ----
if [ ! -e /usr/share/applications/firefox.desktop ] && [ -e /usr/share/applications/org.mozilla.firefox.desktop ]; then
    sed -i "s/'firefox\.desktop'/'org.mozilla.firefox.desktop'/g" /etc/dconf/db/hoeen.d/00-hoeen
fi

# ---- Fedora's Firefox looks for native messaging hosts in /usr/lib64 (Arch's, which our packages are, in /usr/lib):
# Passwords' host for KeePassXC-Browser there too ----
mkdir -p /usr/lib64/mozilla/native-messaging-hosts
for host in /usr/lib/mozilla/native-messaging-hosts/*.json; do
    if [ -e "$host" ]; then
        ln -sf "$host" /usr/lib64/mozilla/native-messaging-hosts/
    fi
done

# ---- Hoeen's Firefox start script (hoeen-look) next to Fedora's Firefox: Firefox reads it only from its own folder,
# and doesn't start when the one named is missing, so both files or none ----
if [ -d /usr/lib64/firefox/defaults/pref ] && [ -e /usr/lib/firefox/hoeen.cfg ] && \
   [ -e /usr/lib/firefox/defaults/pref/hoeen.js ]; then
    cp /usr/lib/firefox/hoeen.cfg /usr/lib64/firefox/hoeen.cfg
    cp /usr/lib/firefox/defaults/pref/hoeen.js /usr/lib64/firefox/defaults/pref/hoeen.js
    if [ -d /usr/lib/firefox/hoeen ]; then
        rm -rf /usr/lib64/firefox/hoeen
        cp -r /usr/lib/firefox/hoeen /usr/lib64/firefox/hoeen
    fi
fi

# ---- what Arch's pacman hooks do, done here once ----
rm -rf /usr/share/libalpm
/usr/lib/hoeen-defaults/hoeen-hide-apps
glib-compile-schemas /usr/share/glib-2.0/schemas
# the file types our parts bring (Passwords: .kdbx) and which apps open which, so they open in ours ("Open With" too)
update-mime-database /usr/share/mime
update-desktop-database -q /usr/share/applications
# our defaults first, Fedora's and Universal Blue's below them
for db in local site distro; do
    if [ -d "/etc/dconf/db/$db.d" ] && ! grep -qx "system-db:$db" /etc/dconf/profile/user; then
        echo "system-db:$db" >> /etc/dconf/profile/user
    fi
done
dconf update
for theme in /usr/share/icons/MacTahoe* /usr/share/icons/hicolor; do
    gtk-update-icon-cache -qf "$theme" || true
done
# Inter in SF Pro's place: Fedora turns fontconfig's rules on by links in /etc/fonts/conf.d (Arch by conf.default)
ln -sf /usr/share/fontconfig/conf.avail/60-hoeen-sans.conf /etc/fonts/conf.d/60-hoeen-sans.conf
rm -rf /usr/share/fontconfig/conf.default
fc-cache -s
fc-match 'SF Pro Display' | grep -q Inter || { echo "SF Pro doesn't become Inter" >&2; exit 1; }
python3 -m compileall -q /usr/share/hoeen-*/ /usr/lib/hardware-hoeen /usr/lib/airshare-hoeen || true

# ---- services: the fans for the system; in every user's session RGB, batteries, the memory guard, the Windows
# drive made ahead at the first login, the notification when an update is ready, the hourly backup and the question
# whether a new network is private ----
systemctl enable hoeen-fand.service
# the boot menu in reFind-Hoeen's look (puts the theme where GRUB finds it, and the other systems on the computer into
# its menu, at every start when something changed)
systemctl enable hoeen-grub-theme.service
systemctl --global enable hoeen-rgb-server.service hoeen-rgbd.service hoeen-batteryd.service hoeen-guardd.service \
    hoeen-windows-prepare.service hoeen-update-notify.service hoeen-backup.timer hoeen-network-profile.service

# ---- Hoeen kept lean: what runs only when needed, or not at all (measured in the VM: vm-tests/measure) ----
# GNOME's session targets: GNOME Software's background service (102 MB at rest; the system's updates are Hoeen's own
# service's, the Flatpaks' Universal Blue's timers'; Software starts when opened), the file indexer (nothing of
# Hoeen's searches through it; GTK's file chooser searches without it), SIM cards (ModemManager below), smart cards,
# USBGuard (not installed). A line that isn't there any more stops the build: GNOME changed them, look again.
drop_want() {
    grep -qx "Wants=$2" "/usr/lib/systemd/user/$1" || { echo "$1 has no Wants=$2 any more" >&2; exit 1; }
    sed -i "/^Wants=$2\$/d" "/usr/lib/systemd/user/$1"
}
drop_want gnome-session-services.target gnome-software.service
drop_want gnome-session-services.target localsearch-3.service
drop_want gnome-session-services.target org.gnome.SettingsDaemon.Wwan.target
drop_want gnome-session-basic-services.target org.gnome.SettingsDaemon.Smartcard.target
drop_want gnome-session-basic-services.target org.gnome.SettingsDaemon.UsbProtection.target
# Japanese input (Mozc) started X11 at every login just in case (Xwayland, its window frames and ibus' X11 part: 74 MB);
# GNOME starts them by itself when an X11 program comes. ibus' emoji panel (20 MB at rest): GTK's own (Ctrl+.) stays
rm -f /etc/xdg/autostart/ibus-mozc-launch-xwayland.desktop /usr/share/ibus/component/gtkextension.xml
# ModemManager only where there is a modem (files/usr/lib/udev/rules.d/99-hoeen-modemmanager.rules starts it then);
# systemd's user-namespace service (nobody here uses it: six processes waiting)
systemctl disable ModemManager.service systemd-nsresourced.socket
systemctl enable power-profiles-daemon.service
# GNOME's own GTK programs drawn by cairo as ours (no graphics driver loaded: ~115 MB less each while it runs):
# Settings and Nautilus (behind every app's file chooser) through their D-Bus services; the portals and GNOME Software
# through drop-ins of their units (files/usr/lib/systemd/user/*.service.d/hoeen-cairo.conf)
for service in org.gnome.Settings org.gnome.Nautilus org.freedesktop.FileManager1; do
    file=/usr/share/dbus-1/services/$service.service
    grep -q '^Exec=/usr/bin/' "$file" || { echo "$file: no Exec=/usr/bin/ to put GSK_RENDERER before" >&2; exit 1; }
    sed -i 's|^Exec=/usr/bin/|Exec=/usr/bin/env GSK_RENDERER=cairo /usr/bin/|' "$file"
done
# fwupd ends a minute after its last use (files/etc/fwupd/fwupd.conf), its file root's only, as Fedora has it
chmod 640 /etc/fwupd/fwupd.conf

# ---- systemd's GPT auto-mounter stays off: where /boot is part of the system's partition (bootc install), it put an
# automount of the EFI partition under ostree's /boot, and stopping that at shutdown took /boot away before the update
# was put in place ("Remounting /boot read-write: Invalid argument": the update was lost). The EFI partition is
# bootupd's, the system's partitions are named on the kernel's command line ----
mkdir -p /etc/systemd/system-generators
ln -sf /dev/null /etc/systemd/system-generators/systemd-gpt-auto-generator

# ---- the firewall (Hardware Hoeen's zones): a network nobody said is private is public, where other computers can't
# connect (Fedora Workstation's zone lets them in on every port above 1024, on every network) ----
sed -i 's/^DefaultZone=.*/DefaultZone=hoeen-public/' /etc/firewalld/firewalld.conf
grep -qx 'DefaultZone=hoeen-public' /etc/firewalld/firewalld.conf || { echo "firewalld's default zone not set" >&2; exit 1; }
firewall-offline-cmd --check-config > /dev/null || { echo "firewalld doesn't take Hoeen's zones" >&2; exit 1; }
systemctl is-enabled -q firewalld.service || systemctl enable firewalld.service

# ---- Hoeen's updates: images from Hoeen's registry (ghcr.io/hoeenos) only when signed with Hoeen's key, as Universal
# Blue's own are checked (the public key: image/files/etc/pki/containers/hoeen.pub; where the signatures are:
# registries.d/hoeen.yaml; the private key only where the images are published: publish.sh) ----
python3 - <<'EOF'
import json, os
path = '/etc/containers/policy.json'
with open(path) as f:
    policy = json.load(f)
policy.setdefault('transports', {}).setdefault('docker', {})['ghcr.io/hoeenos'] = [{
    'type': 'sigstoreSigned', 'keyPath': '/etc/pki/containers/hoeen.pub',
    'signedIdentity': {'type': 'matchRepository'}}]
with open(path + '.new', 'w') as f:
    json.dump(policy, f, indent=4)
    f.write('\n')
os.replace(path + '.new', path)
EOF
grep -q 'BEGIN PUBLIC KEY' /etc/pki/containers/hoeen.pub || { echo "Hoeen's public key is missing" >&2; exit 1; }

# ---- the test VM (vm.sh update): QEMU's guest agent may run /usr/libexec/hoeen-vm-update unconfined (Fedora's
# switch for the agent's own hooks; the agent runs only in a VM whose host asks for it), not rpm-ostree itself.
# -N: no policy to load into a running kernel while the image is built ----
semanage import -N <<'EOF'
boolean -m --on virt_qemu_ga_run_unconfined
fcontext -a -t virt_qemu_ga_unconfined_exec_t /usr/libexec/hoeen-vm-update
EOF
rm -rf /etc/selinux/targeted/previous

# ---- what Silverblue would put on a new system as Flatpaks (shown in the build log, to look through) ----
ls -la /usr/share/flatpak/preinstall.d/ /etc/flatpak/preinstall.d/ 2>/dev/null || true
cat /usr/share/flatpak/preinstall.d/* /etc/flatpak/preinstall.d/* 2>/dev/null || true

# ---- what was left behind in /var and /run (a system's /var is its own, not the image's) ----
rm -rf /var/lib/dnf /var/cache/libdnf5 /var/cache/ldconfig/aux-cache /var/log/dnf5.log* /run/dnf
