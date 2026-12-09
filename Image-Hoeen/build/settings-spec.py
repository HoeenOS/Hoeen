#!/usr/bin/python3
"""Turns Fedora's recipe for GNOME Settings into Hoeen's (in the image's settings stage): our pages (Fans, RGB
Lighting, Vitals, Widgets, Parental Controls, Help, Internet Accounts), the System panel's Acknowledgements, Software Update and Storage
pages and its System Report, the new arrangement (hoeen-settings.patch), the German texts of our pages, as
Hardware-Hoeen/build-settings.sh does to Arch's recipe;
Hoeen's logo on the About page, and no dependency on Online Accounts. Its version gets ".hoeen" in the release (the
Containerfile sets it), so the image's package is replaced by this one."""

import re
import sys

PREP = r'''
# ---- Hoeen: our pages and the new arrangement ----
mkdir -p hoeen-src
tar -xzf %{SOURCE900} -C hoeen-src
cp -r hoeen-src/panels/fans hoeen-src/panels/rgb hoeen-src/panels/vitals hoeen-src/panels/widgets \
    hoeen-src/panels/help hoeen-src/panels/parental hoeen-src/panels/internet-accounts panels/
cp -r hoeen-src/panels/system/* panels/system/
cp -r hoeen-src/panels/applications/folders panels/applications/
git apply hoeen-src/hoeen-settings.patch
# GNOME's obsolete entries (#~) would win over ours for the same text
msgattrib --no-obsolete po/de.po -o po/de.po
msgcat --use-first po/de.po hoeen-src/po/de.po -o po/de.po
rm -rf hoeen-src
'''

path = sys.argv[1]
spec = open(path).read()

source = re.search(r'^Source0?:.*$', spec, re.M)
if not source:
    sys.exit('settings-spec: no Source line in ' + path)
# (Internet Accounts lists evolution-data-server's accounts)
spec = spec[:source.end()] + '\nSource900: hoeen-panels.tar.gz\nBuildRequires: pkgconfig(libedataserver-1.2)' + \
    spec[source.end():]

setup = re.search(r'^%autosetup.*$', spec, re.M) or re.search(r'^%setup.*$', spec, re.M)
if not setup:
    sys.exit('settings-spec: no %autosetup or %setup in ' + path)
spec = spec[:setup.end()] + '\n' + PREP + spec[setup.end():]

# the About page shows Hoeen's logo, not Fedora's (one for light and dark: the logo is made for both), in the size
# made for it (Settings shows a logo file at its own size)
spec, count = re.subn(r'-D(dark_mode_)?distributor_logo=\S+',
                      r'-D\1distributor_logo=/usr/share/pixmaps/hoeen-logo-about.svg', spec)
if not count:
    sys.exit('settings-spec: no distributor_logo option in ' + path)

# no Online Accounts in Hoeen: its page is gone (hoeen-settings.patch), so Settings doesn't need its service; the
# image removes it (packages.remove)
spec, count = re.subn(r'^Requires:\s*gnome-online-accounts\b.*\n', '', spec, flags=re.M)
if not count:
    sys.exit('settings-spec: no Requires of gnome-online-accounts in ' + path)

open(path, 'w').write(spec)
print('settings-spec: our pages added to', path)
