#!/usr/bin/python3
"""Writes Hoeen's logo for fastfetch (hoeen-fastfetch.txt next to this file): the four diamonds of hoeen-logo.svg
in text, their edges in the logo's silver ($1), their insides (#) in its graphite ($2), colours set in
fastfetch-config.jsonc.

A line of the Hoeen terminal is about twice as high as a character is wide, so each diamond's edges climb two
columns a row (.' and '.): the diamonds, and the whole (19 rows, 38 columns), are square there. (Judged by
screenshots of the terminal itself; a chat or an editor with more space between lines shows them higher.)"""

import os

HERE = os.path.dirname(os.path.abspath(__file__))
H = 4      # a diamond's half height, in rows
GAP = 1    # rows between neighbouring diamonds


def grid():
    a = H + GAP
    centers = [(0, -a), (2 * a, 0), (0, a), (-2 * a, 0)]
    rows, cols = 2 * (a + H) + 1, 4 * (a + H) + 4
    cells = [[' '] * cols for _ in range(rows)]
    ox, oy = cols // 2, rows // 2
    for cx, cy in centers:
        mid = ox + cx
        for k in range(-H, H + 1):
            row = cells[oy + cy + k]
            if abs(k) == H:            # the top and bottom tips
                row[mid - 1] = row[mid] = '.' if k < 0 else "'"
                continue
            w = 2 * (H - abs(k))
            left, right = mid - w - 1, mid + w
            if k < 0:
                row[left:left + 2], row[right - 1:right + 1] = ['.', "'"], ["'", '.']
            elif k > 0:
                row[left:left + 2], row[right - 1:right + 1] = ["'", '.'], ['.', "'"]
            else:                      # the side tips
                row[left + 1] = row[right - 1] = ':'
            for c in range(left + 2, right - 1):
                row[c] = '#'
    lines = [''.join(r).rstrip() for r in cells]
    indent = min(len(line) - len(line.lstrip()) for line in lines if line.strip())
    return [line[indent:] for line in lines]


def coloured(line):
    """$1 before the edges, $2 before the insides"""
    out, current = [], None
    for ch in line:
        want = None if ch == ' ' else ('2' if ch == '#' else '1')
        if want and want != current:
            out.append('$' + want)
            current = want
        out.append(ch)
    return ''.join(out)


lines = grid()
with open(os.path.join(HERE, 'hoeen-fastfetch.txt'), 'w') as f:
    f.write('\n'.join(coloured(line) for line in lines) + '\n')
print('\n'.join(lines))
print(f'{len(lines)} rows, {max(map(len, lines))} columns')
