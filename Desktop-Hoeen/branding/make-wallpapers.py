#!/usr/bin/python3
"""Writes Hoeen's wallpaper as SVG, dark and light (wallpaper-dark.svg, wallpaper-light.svg next to this file): the
sea and the sun of the logo as two lights, glass ribbons crossing from one to the other like the beam of a balance.
The PKGBUILD renders them to the pictures the desktop uses."""

import os

HERE = os.path.dirname(os.path.abspath(__file__))
W, H = 3840, 2160

# the ribbons, back to front: their upper edge (a path from the left to the right), their thickness, their opacity
RIBBONS = [
    ('M-200 1780 C 700 1580, 1400 1980, 2100 1720 S 3200 1400, 4040 1580', 150, 0.55),
    ('M-200 1580 C 760 1340, 1360 1800, 2020 1480 S 3150 1080, 4040 1300', 190, 0.75),
    ('M-200 1400 C 700 1080, 1300 1600, 1950 1270 S 3100 840, 4040 1080', 230, 1.0),
]

LOOKS = {
    'dark': {
        'sky': ['#060a16', '#0c1330', '#0a0a18'],
        'sea': ['#2d8cff', 0.7], 'sun': ['#ffab45', 0.75],
        'ribbon': [('#3aa8ff', 0.5), ('#a9c4ff', 0.2), ('#ff9a40', 0.5)],
        'glass': 0.35, 'edge': 0.55, 'vignette': 0.45, 'grain': 0.045,
    },
    'light': {
        'sky': ['#dceafa', '#eef1f8', '#fbeee2'],
        'sea': ['#4aa3ff', 0.55], 'sun': ['#ffb25e', 0.6],
        'ribbon': [('#2f8cff', 0.45), ('#ffffff', 0.35), ('#ff8a3a', 0.45)],
        'glass': 0.6, 'edge': 0.9, 'vignette': 0.08, 'grain': 0.03,
    },
}


def lower_edge(path, thickness):
    """the ribbon's lower edge: its upper one moved down, a little more on the right (the ribbon widens towards the
    sun), drawn back from the right to the left"""
    numbers = path.replace('M', '').replace('C', '').replace('S', '').replace(',', ' ').split()
    points = [(float(numbers[i]), float(numbers[i + 1])) for i in range(0, len(numbers), 2)]
    moved = [(x, y + thickness * (0.8 + 0.4 * (x + 200) / (W + 400))) for x, y in points]
    # M p0 C c1 c2 p1 S c3 p2 → back: p2 C c3' ... drawn as straight reversed cubic segments
    p0, c1, c2, p1, c3, p2 = moved
    c4 = (2 * p1[0] - c2[0], 2 * p1[1] - c2[1])  # the S's first control point
    return (f'L {p2[0]:.0f} {p2[1]:.0f} C {c3[0]:.0f} {c3[1]:.0f}, {c4[0]:.0f} {c4[1]:.0f}, {p1[0]:.0f} {p1[1]:.0f} '
            f'C {c2[0]:.0f} {c2[1]:.0f}, {c1[0]:.0f} {c1[1]:.0f}, {p0[0]:.0f} {p0[1]:.0f} Z')


def svg(look):
    sky, (sea, sea_a), (sun, sun_a) = look['sky'], look['sea'], look['sun']
    stops = ''.join(f'<stop offset="{i / 2}" stop-color="{c}" stop-opacity="{a}"/>'
                    for i, (c, a) in enumerate(look['ribbon']))
    ribbons, edges = [], []
    for path, thickness, alpha in RIBBONS:
        shape = f'{path} {lower_edge(path, thickness)}'
        ribbons.append(f'<g opacity="{alpha}"><path d="{shape}" fill="url(#ribbon)"/>'
                       f'<path d="{shape}" fill="url(#glass)"/></g>')
        edges.append(f'<path d="{path}" stroke-opacity="{look["edge"] * alpha:.2f}" stroke-width="{3 + alpha * 2:.1f}"/>')
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<!-- Hoeen's wallpaper (made by make-wallpapers.py): the sea and the sun of the logo as two lights, glass ribbons
     crossing from one to the other -->
<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
  <defs>
    <linearGradient id="sky" x1="0" y1="0" x2="0.3" y2="1">
      <stop offset="0" stop-color="{sky[0]}"/><stop offset="0.6" stop-color="{sky[1]}"/>
      <stop offset="1" stop-color="{sky[2]}"/>
    </linearGradient>
    <radialGradient id="sea" cx="0.5" cy="0.5" r="0.5">
      <stop offset="0" stop-color="{sea}" stop-opacity="{sea_a}"/>
      <stop offset="0.4" stop-color="{sea}" stop-opacity="{sea_a * 0.5:.2f}"/>
      <stop offset="1" stop-color="{sea}" stop-opacity="0"/>
    </radialGradient>
    <radialGradient id="sun" cx="0.5" cy="0.5" r="0.5">
      <stop offset="0" stop-color="{sun}" stop-opacity="{sun_a}"/>
      <stop offset="0.4" stop-color="{sun}" stop-opacity="{sun_a * 0.5:.2f}"/>
      <stop offset="1" stop-color="{sun}" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="ribbon" x1="0" y1="0" x2="1" y2="0">{stops}</linearGradient>
    <linearGradient id="glass" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#ffffff" stop-opacity="{look['glass']}"/>
      <stop offset="0.25" stop-color="#ffffff" stop-opacity="{look['glass'] * 0.2:.2f}"/>
      <stop offset="1" stop-color="#ffffff" stop-opacity="0"/>
    </linearGradient>
    <radialGradient id="vignette" cx="0.5" cy="0.45" r="0.75">
      <stop offset="0.6" stop-color="#000000" stop-opacity="0"/>
      <stop offset="1" stop-color="#000000" stop-opacity="{look['vignette']}"/>
    </radialGradient>
    <filter id="crisp" x="-5%" y="-20%" width="110%" height="140%"><feGaussianBlur stdDeviation="2.5"/></filter>
    <filter id="grain">
      <feTurbulence type="fractalNoise" baseFrequency="0.85" numOctaves="2" seed="7"/>
      <feColorMatrix type="saturate" values="0"/>
      <feComponentTransfer><feFuncA type="linear" slope="{look['grain']}"/></feComponentTransfer>
    </filter>
  </defs>
  <rect width="{W}" height="{H}" fill="url(#sky)"/>
  <ellipse cx="1150" cy="1120" rx="1250" ry="1050" fill="url(#sea)"/>
  <ellipse cx="2720" cy="960" rx="1200" ry="1000" fill="url(#sun)"/>
  <g filter="url(#crisp)">
    {"".join(ribbons)}
  </g>
  <g fill="none" stroke="#ffffff" filter="url(#crisp)">
    {"".join(edges)}
  </g>
  <rect width="{W}" height="{H}" fill="url(#vignette)"/>
  <rect width="{W}" height="{H}" filter="url(#grain)"/>
</svg>
'''


for name, look in LOOKS.items():
    with open(os.path.join(HERE, f'wallpaper-{name}.svg'), 'w') as out:
        out.write(svg(look))
    print('wrote', f'wallpaper-{name}.svg')
