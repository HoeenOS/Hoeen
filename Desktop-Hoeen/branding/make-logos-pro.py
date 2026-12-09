#!/usr/bin/python3
"""Writes Hoeen's diamond logo, drawn like a logo rather than an illustration, next to this file:
hoeen-logo.svg (the logo the user chose: four diamonds tiled into a larger one), hoeen-logo-about.svg (the same,
128 px: GNOME Settings' About page shows a logo file at its own size and never shrinks it), hoeen-logo-symbolic.svg
(the same in one colour, solid, for small icons), hoeen-logo-white.svg (the same four diamonds, plain: flat, white with a
touch of grey, for dark grounds like the boot screen; hoeen-logo-white-sharp.svg the same with sharp tips), and the other variants of the drafts: hoeen-logo-pro-cross.svg (with a small
diamond at each tip), hoeen-logo-pro-column.svg and hoeen-logo-pro-row.svg (the pieces in a line).

The geometry is set by ratios: a small diamond is half a large one, every gap is the same (a little less between two
tips, which look further apart than two edges), the rim is a fixed share of a diamond's size. The depth is drawn
crisp, without blur and without a drop shadow, so the mark stays clean when small."""

import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
SIZE = 512
HALF = SIZE / 2
REACH = 224                # the mark's reach from the middle: 32 px of air to the edges

# ratios, in units of a large diamond (middle to tip)
SMALL = 0.5                # a small diamond
GAP = 0.2                  # between two parallel edges
TIP_GAP = GAP * 0.9        # between two tips
RIM = 0.19                 # the rim, inward
CORNER = 0.16              # where the rounding of a tip starts, from the tip

# colours: silver rims, graphite hollows; a cool grey, a little blue in it
RIM_TOP, RIM_BOTTOM, RIM_LINE = '#d6dae0', '#a4abb5', '#848b96'
HOLLOW_TOP, HOLLOW_BOTTOM = '#272b31', '#4b525c'
SYMBOLIC = '#2e3436'
WHITE = '#e8e8e8'          # the plain one: white, a little grey


def diamond(cx, cy, r, corner):
    """the outline of a diamond around cx, cy with rounded tips (sharp ones when corner is 0)"""
    tips = [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)]
    if not corner:
        return 'M' + 'L'.join(f'{x:.2f} {y:.2f}' for x, y in tips) + 'Z'
    parts = []
    for i, (x, y) in enumerate(tips):
        px, py = tips[i - 1]
        nx, ny = tips[(i + 1) % 4]
        t = corner / math.dist((x, y), (px, py))
        a = (x + (px - x) * t, y + (py - y) * t)
        b = (x + (nx - x) * t, y + (ny - y) * t)
        parts.append(f'{"M" if i == 0 else "L"}{a[0]:.2f} {a[1]:.2f}Q{x:.2f} {y:.2f} {b[0]:.2f} {b[1]:.2f}')
    return ''.join(parts) + 'Z'


def layout(kind, unit):
    """where the diamonds are, as (x, y, size) around the middle, in px"""
    large, small = unit, unit * SMALL
    if kind in ('four', 'cross'):
        near = large + GAP * unit / math.sqrt(2)          # four large ones tiled with GAP between their edges
        far = near + large + TIP_GAP * unit + small
        pieces = [(0, -near, large), (near, 0, large), (0, near, large), (-near, 0, large)]
        if kind == 'cross':
            pieces += [(0, -far, small), (far, 0, small), (0, far, small), (-far, 0, small)]
    else:
        near = large + TIP_GAP * unit / 2                  # two large ones tip to tip
        far = near + large + TIP_GAP * unit + small
        pieces = [(0, -far, small), (0, -near, large), (0, near, large), (0, far, small)]
        if kind == 'row':
            pieces = [(y, x, r) for x, y, r in pieces]
    return pieces


def reach(kind):
    """how far the mark reaches from the middle, in units of a large diamond"""
    return max(max(abs(x), abs(y)) + r for x, y, r in layout(kind, 1))


def piece(i, x, y, r):
    rim = r * RIM
    corner = r * CORNER
    inner = r - rim
    hollow = diamond(x, y, inner, corner * inner / r)
    # the rim's shadow on the hollow's floor along its upper edges, and light caught by its lower edges: the hollow
    # moved down (and up) a little, cut out of the hollow itself
    shade = max(1.5, r * 0.07)
    return f'''
  <g>
    <path d="{diamond(x, y, r, corner)}" fill="url(#rim)"/>
    <path d="{diamond(x, y, r - 0.75, corner)}" fill="none" stroke="{RIM_LINE}" stroke-width="1.5"/>
    <clipPath id="hollow{i}"><path d="{hollow}"/></clipPath>
    <path d="{hollow}" fill="url(#hollow)"/>
    <g clip-path="url(#hollow{i})">
      <path d="{hollow}{diamond(x, y + shade, inner, corner * inner / r)}" fill="#000000" fill-opacity="0.35"
            fill-rule="evenodd"/>
      <path d="{hollow}{diamond(x, y - shade * 0.6, inner, corner * inner / r)}" fill="#ffffff" fill-opacity="0.12"
            fill-rule="evenodd"/>
    </g>
  </g>'''


def write(kind, title, name=None, size=SIZE):
    unit = REACH / reach(kind)
    pieces = ''.join(piece(i, HALF + x, HALF + y, r) for i, (x, y, r) in enumerate(layout(kind, unit)))
    svg = f'''<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 {SIZE} {SIZE}">
  <title>Hoeen</title>
  <desc>{title} (made by make-logos-pro.py)</desc>
  <defs>
    <linearGradient id="rim" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="{RIM_TOP}"/>
      <stop offset="1" stop-color="{RIM_BOTTOM}"/>
    </linearGradient>
    <linearGradient id="hollow" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="{HOLLOW_TOP}"/>
      <stop offset="1" stop-color="{HOLLOW_BOTTOM}"/>
    </linearGradient>
  </defs>{pieces}
</svg>
'''
    name = name or f'hoeen-logo-pro-{kind}.svg'
    with open(os.path.join(HERE, name), 'w') as out:
        out.write(svg)
    print(f'wrote {name} (a large diamond: {unit:.1f} px)')


def write_symbolic():
    # 16 x 16: the four middle diamonds, solid, with the same gap as in the mark
    unit = 7.6 / (1 + GAP / math.sqrt(2) + 1)
    near = unit + GAP * unit / math.sqrt(2)
    shapes = ''.join(f'<path d="{diamond(8 + x, 8 + y, unit, unit * CORNER)}"/>'
                     for x, y in ((0, -near), (near, 0), (0, near), (-near, 0)))
    svg = f'''<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">
  <title>Hoeen</title>
  <g fill="{SYMBOLIC}">{shapes}</g>
</svg>
'''
    with open(os.path.join(HERE, 'hoeen-logo-symbolic.svg'), 'w') as out:
        out.write(svg)
    print('wrote hoeen-logo-symbolic.svg')


def write_white(name='hoeen-logo-white.svg', corner=CORNER, desc='plain white'):
    # the mark's four diamonds as they are, solid: no rim, no hollow
    unit = REACH / reach('four')
    shapes = ''.join(f'\n    <path d="{diamond(HALF + x, HALF + y, r, r * corner)}"/>' for x, y, r in layout('four', unit))
    svg = f'''<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="{SIZE}" height="{SIZE}" viewBox="0 0 {SIZE} {SIZE}">
  <title>Hoeen</title>
  <desc>four diamonds tiled into a larger one, {desc} (made by make-logos-pro.py)</desc>
  <g fill="{WHITE}">{shapes}
  </g>
</svg>
'''
    with open(os.path.join(HERE, name), 'w') as out:
        out.write(svg)
    print('wrote', name)


write('four', 'four diamonds tiled into a larger one', 'hoeen-logo.svg')
write('four', 'four diamonds tiled into a larger one, at the size of the About page', 'hoeen-logo-about.svg', 128)
write('cross', 'four diamonds tiled into a larger one, a small one at each of its tips')
write('column', 'four diamonds one above the other, small at the ends')
write('row', 'four diamonds side by side, small at the ends')
write_symbolic()
write_white()
write_white('hoeen-logo-white-sharp.svg', 0, 'plain white, sharp tips')
