#!/usr/bin/python3
"""The time zone page's world map for Hoeen's glass window: the sea transparent, the continents a light veil, so the
map lies on the glass like the rest of the page. Made from the setup's own map when it is built (its sea one blue,
its land white, antialiased between): make-map.py bg.png bg_dim.png (both rewritten in place; bg_dim is the map
while the page waits, fainter)."""

import sys
from collections import Counter

from PIL import Image

LAND = {'bg.png': 0.42, 'bg_dim.png': 0.2}   # the continents' opacity


def veil(path, opacity):
    image = Image.open(path).convert('RGBA')
    sea = Counter(image.getdata()).most_common(1)[0][0]
    out = []
    for r, g, b, a in image.getdata():
        # how far from the sea towards white (the land), by the channel the two differ most in
        land = max((c - s) / (255 - s) for c, s in zip((r, g, b), sea[:3]) if s < 250)
        land = min(max(land, 0.0), 1.0)
        out.append((255, 255, 255, round(255 * opacity * land * a / 255)))
    image.putdata(out)
    image.save(path)


for path in sys.argv[1:]:
    veil(path, LAND[path.rsplit('/', 1)[-1]])
