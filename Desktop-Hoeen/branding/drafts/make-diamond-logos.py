#!/usr/bin/python3
"""Writes three drafts of Hoeen's logo next to this file, without the big diamond around them: diamonds standing on a
corner, each a flat grey rim around a darker sunken hollow (lit from the top left, like hoeen-logo-three.svg),
small ones at the ends and larger ones towards the middle:
hoeen-logo-column.svg (one above the other), hoeen-logo-row.svg (side by side), hoeen-logo-cross.svg (both)."""

import os

HERE = os.path.dirname(os.path.abspath(__file__))
LARGE, SMALL, GAP, RIM = 72, 40, 12, 14
NEAR = LARGE + GAP / 2                 # the larger ones' middle from the logo's middle
FAR = NEAR + LARGE + GAP + SMALL       # the small ones'
assert FAR + SMALL <= 246


def diamond(cx, cy, r, corner):
    """a diamond around cx, cy with rounded tips (corner: how far from each tip the rounding starts)"""
    tips = [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)]
    parts = []
    for i, (x, y) in enumerate(tips):
        px, py = tips[i - 1]
        nx, ny = tips[(i + 1) % 4]
        t = corner / ((x - px) ** 2 + (y - py) ** 2) ** 0.5
        a = (x + (px - x) * t, y + (py - y) * t)
        b = (x + (nx - x) * t, y + (ny - y) * t)
        parts.append(f'{"M" if i == 0 else "L"} {a[0]:.1f} {a[1]:.1f} Q {x:.1f} {y:.1f} {b[0]:.1f} {b[1]:.1f}')
    return ' '.join(parts) + ' Z'


def piece(i, x, y, r):
    """one diamond: the grey rim, the sunken hollow in it with the rim's shadow and a little light"""
    inner = r - RIM
    hollow = diamond(x, y, inner, 9)
    return f'''
    <clipPath id="h{i}"><path d="{hollow}"/></clipPath>
    <path d="{diamond(x, y, r, 16)}" fill="url(#rim)"/>
    <path d="{diamond(x, y, r - 1.2, 15)}" fill="none" stroke="#6f737a" stroke-opacity="0.6" stroke-width="2"/>
    <path d="{hollow}" fill="url(#hollow)"/>
    <g clip-path="url(#h{i})">
      <path d="{diamond(x + 6, y + 8, inner + 3, 9)}" fill="none" stroke="#000000" stroke-opacity="0.55"
            stroke-width="12" filter="url(#blur)"/>
      <path d="{diamond(x - 5, y - 6, inner + 3, 9)}" fill="none" stroke="#ffffff" stroke-opacity="0.18"
            stroke-width="7" filter="url(#blur)"/>
    </g>
    <path d="{hollow}" fill="none" stroke="#2f3237" stroke-opacity="0.5" stroke-width="2"/>'''


def svg(title, places):
    pieces = ''.join(piece(i, x, y, r) for i, (x, y, r) in enumerate(places))
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<!-- Hoeen, a draft (make-diamond-logos.py): {title} -->
<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512">
  <defs>
    <linearGradient id="rim" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#a9adb4"/>
      <stop offset="1" stop-color="#90949b"/>
    </linearGradient>
    <linearGradient id="hollow" x1="0.2" y1="0" x2="0.8" y2="1">
      <stop offset="0" stop-color="#3e4248"/>
      <stop offset="1" stop-color="#6c7179"/>
    </linearGradient>
    <filter id="blur" x="-30%" y="-30%" width="160%" height="160%">
      <feGaussianBlur stdDeviation="3.5"/>
    </filter>
    <filter id="shadow" x="-30%" y="-30%" width="160%" height="160%">
      <feGaussianBlur in="SourceAlpha" stdDeviation="6"/>
      <feOffset dy="5"/>
      <feComponentTransfer><feFuncA type="linear" slope="0.2"/></feComponentTransfer>
      <feMerge><feMergeNode/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>
  </defs>
  <g transform="translate(256 256)" filter="url(#shadow)">{pieces}
  </g>
</svg>
'''


column = [(0, -FAR, SMALL), (0, -NEAR, LARGE), (0, NEAR, LARGE), (0, FAR, SMALL)]
row = [(y, x, r) for x, y, r in column]
cross = column + row
for name, title, places in (('column', 'four diamonds one above the other', column),
                            ('row', 'four diamonds side by side', row),
                            ('cross', 'eight diamonds, one above the other and side by side', cross)):
    with open(os.path.join(HERE, f'hoeen-logo-{name}.svg'), 'w') as out:
        out.write(svg(title, places))
    print('wrote', f'hoeen-logo-{name}.svg')
