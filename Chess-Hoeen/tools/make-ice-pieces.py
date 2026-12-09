#!/usr/bin/env python3
"""Makes the "Ice" piece set (hoeenchess/pieces/ice/) from Colin M.L. Burnett's pieces (pieces/cburnett/,
GPL-2.0-or-later): the same shapes, coloured like ice. White is frosted white going to a pale blue, with a brighter
band across it like light on ice; black is a deep sea blue, its outlines darker and its inner lines pale ice. Our
own colouring, under the same license as the pieces it comes from.

Run: tools/make-ice-pieces.py"""

import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
PIECES = os.path.join(HERE, '..', 'hoeenchess', 'pieces')
SOURCE, OUT = os.path.join(PIECES, 'cburnett'), os.path.join(PIECES, 'ice')

# from the top left to the bottom right of the 45 x 45 square, the same across all of a piece's parts
GRADIENTS = '''<defs>
<linearGradient id="ice-w" gradientUnits="userSpaceOnUse" x1="10" y1="5" x2="35" y2="41">
<stop offset="0" stop-color="#ffffff"/><stop offset="0.38" stop-color="#eef9fe"/>
<stop offset="0.5" stop-color="#cbe9f6"/><stop offset="0.56" stop-color="#e2f4fb"/>
<stop offset="1" stop-color="#9dd1ea"/></linearGradient>
<linearGradient id="ice-b" gradientUnits="userSpaceOnUse" x1="10" y1="5" x2="35" y2="41">
<stop offset="0" stop-color="#3f8fbd"/><stop offset="0.38" stop-color="#1f6390"/>
<stop offset="0.5" stop-color="#2f7aa8"/><stop offset="0.56" stop-color="#174d74"/>
<stop offset="1" stop-color="#0b2c47"/></linearGradient>
</defs>'''

# (side, fill or stroke, colour in the source) -> colour here
COLOURS = {
    ('w', 'fill', '#fff'): 'url(#ice-w)',
    ('w', 'stroke', '#000'): '#1d4a66',
    ('w', 'fill', '#000'): '#1d4a66',          # the knight's eye and nostril
    ('b', 'fill', '#000'): 'url(#ice-b)',
    ('b', 'stroke', '#000'): '#06192a',
    ('b', 'stroke', '#fff'): '#bfe6f6',        # the lines inside the black pieces
    ('b', 'fill', '#ececec'): '#bfe6f6',
    ('b', 'stroke', '#ececec'): '#bfe6f6',
}
SHORT = {'#ffffff': '#fff', '#000000': '#000'}


def recolour(svg, side):
    def swap(match):
        what, between, colour = match.groups()
        colour = SHORT.get(colour.lower(), colour.lower())
        return what + between + COLOURS.get((side, what, colour), colour)
    svg = re.sub(r'(fill|stroke)(="|:\s*)(#[0-9a-fA-F]{3,6})', swap, svg)
    svg = re.sub(r'<!--.*?-->\n?', '', svg, flags=re.S)
    svg = svg.replace('<?xml version="1.0" encoding="UTF-8"?>\n', '')
    svg = re.sub(r'(<svg[^>]*>)', lambda m: m.group(1) + GRADIENTS, svg, count=1)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<!-- Chess Hoeen\'s "Ice": Colin M.L. Burnett\'s pieces '
            '(GPL-2.0-or-later), coloured like ice by tools/make-ice-pieces.py -->\n' + svg)


def main():
    os.makedirs(OUT, exist_ok=True)
    for name in sorted(os.listdir(SOURCE)):
        if not name.endswith('.svg'):
            continue
        with open(os.path.join(SOURCE, name)) as f:
            svg = recolour(f.read(), name[0])
        left = set(re.findall(r'(?:fill|stroke)(?:="|:\s*)(#[0-9a-fA-F]{3,6})', svg)) - set(COLOURS.values())
        if left:
            print(f'{name}: colours not changed: {", ".join(sorted(left))}')
        with open(os.path.join(OUT, name), 'w') as f:
            f.write(svg)
    print('written:', OUT)


if __name__ == '__main__':
    main()
