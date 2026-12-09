#!/usr/bin/python3
"""Turns Fedora's recipe for the first start's setup (gnome-initial-setup) into Hoeen's (in the image's setup stage):
our page that asks for the desktop's widgets and Vitals (gnome-initial-setup/pages/widgets, wired in by
hoeen-setup.patch, which also asks for the account early, makes the user's Windows drive meanwhile and waits for it
on the last page, and gives GNOME Shell's mode for the setup MacTahoe's look), the time zone map for the dark glass
window (make-map.py turns the setup's own map into
continents on nothing), and the German texts of our page. Its version gets ".hoeen" in the release (the Containerfile
sets it), so the image's package is replaced by this one."""

import re
import sys

PREP = r'''
# ---- Hoeen: the widgets page, the map for the glass window ----
mkdir -p hoeen-src
tar -xzf %{SOURCE900} -C hoeen-src
cp -r hoeen-src/pages/widgets gnome-initial-setup/pages/
patch -p1 < hoeen-src/hoeen-setup.patch
python3 hoeen-src/make-map.py gnome-initial-setup/pages/timezone/data/bg.png gnome-initial-setup/pages/timezone/data/bg_dim.png
# the setup's obsolete entries (#~) would win over ours for the same text
msgattrib --no-obsolete po/de.po -o po/de.po
msgcat --use-first po/de.po hoeen-src/po/de.po -o po/de.po
rm -rf hoeen-src
'''

path = sys.argv[1]
spec = open(path).read()

source = re.search(r'^Source0?:.*$', spec, re.M)
if not source:
    sys.exit('setup-spec: no Source line in ' + path)
spec = spec[:source.end()] + '\nSource900: hoeen-setup.tar.gz' + spec[source.end():]

setup = re.search(r'^%autosetup.*$', spec, re.M) or re.search(r'^%setup.*$', spec, re.M)
if not setup:
    sys.exit('setup-spec: no %autosetup or %setup in ' + path)
spec = spec[:setup.end()] + '\n' + PREP + spec[setup.end():]

open(path, 'w').write(spec)
print('setup-spec: our page added to', path)
