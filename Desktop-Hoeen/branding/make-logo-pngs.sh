#!/bin/sh
# The white logos as PNG pictures, 2048 px down to 24 px (below that the gaps between the four diamonds blur into one
# diamond), into png/<logo>/<logo>-<size>.png next to this file. Run after make-logos-pro.py.
set -eu
cd "$(dirname "$0")"
for logo in hoeen-logo-white hoeen-logo-white-sharp; do
    mkdir -p "png/$logo"
    for size in 2048 1024 512 384 256 192 128 96 64 48 32 24; do
        rsvg-convert -w "$size" -h "$size" "$logo.svg" -o "png/$logo/$logo-$size.png"
    done
    echo "wrote png/$logo"
done
