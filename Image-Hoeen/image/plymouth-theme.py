#!/usr/bin/python3
"""The images of Hoeen's boot splash (files/usr/share/plymouth/themes/hoeen/hoeen.plymouth): its logo
(watermark.png) and a spinner like the Mac's (throbber-*.png: twelve spokes, the brightest one going round).

plymouth-theme.py LOGO.svg THEME_DIR [SPINNER_THEME_DIR]: the password prompt's images (entry, bullet, lock, …) are
taken from Fedora's spinner theme when its folder is given."""

import math
import os
import shutil
import sys

import gi
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import GdkPixbuf  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

LOGO_SIZE = 144
SPINNER_SIZE = 30
FRAMES = 36          # Plymouth shows about 30 a second: a turn a little more than a second
SPOKES = 12
SUPERSAMPLE = 8
PROMPT_IMAGES = ('entry.png', 'bullet.png', 'lock.png', 'capslock.png', 'keyboard.png', 'keymap-render.png')


def logo(svg, path):
    pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(svg, 1024, 1024)
    tmp = path + '.tmp.png'
    pixbuf.savev(tmp, 'png', [], [])
    image = Image.open(tmp).convert('RGBA')
    os.unlink(tmp)
    image = image.crop(image.getbbox())
    image.thumbnail((LOGO_SIZE, LOGO_SIZE), Image.LANCZOS)
    image.save(path)


def spinner_frame(lead):
    """the spokes, the one at angle `lead` (in spokes, fractional) brightest, the ones behind it fading"""
    size = SPINNER_SIZE * SUPERSAMPLE
    image = Image.new('RGBA', (size, size), (255, 255, 255, 0))
    draw = ImageDraw.Draw(image)
    centre = size / 2
    inner, outer, width = size * 0.24, size * 0.47, size * 0.085
    for spoke in range(SPOKES):
        behind = (lead - spoke) % SPOKES          # 0: the leading spoke
        alpha = 0.22 + 0.78 * max(0.0, 1 - behind / (SPOKES * 0.75))
        angle = 2 * math.pi * spoke / SPOKES - math.pi / 2
        x1, y1 = centre + inner * math.cos(angle), centre + inner * math.sin(angle)
        x2, y2 = centre + outer * math.cos(angle), centre + outer * math.sin(angle)
        colour = (255, 255, 255, round(255 * alpha))
        draw.line((x1, y1, x2, y2), fill=colour, width=round(width))
        for x, y in ((x1, y1), (x2, y2)):         # round ends
            r = width / 2
            draw.ellipse((x - r, y - r, x + r, y + r), fill=colour)
    return image.resize((SPINNER_SIZE, SPINNER_SIZE), Image.LANCZOS)


def main():
    svg, theme = sys.argv[1], sys.argv[2]
    spinner_theme = sys.argv[3] if len(sys.argv) > 3 else None
    os.makedirs(theme, exist_ok=True)
    logo(svg, os.path.join(theme, 'watermark.png'))
    for frame in range(FRAMES):
        spinner_frame(SPOKES * frame / FRAMES).save(os.path.join(theme, f'throbber-{frame + 1:04d}.png'))
    if spinner_theme:
        for name in PROMPT_IMAGES:
            source = os.path.join(spinner_theme, name)
            if os.path.exists(source):
                shutil.copy(source, os.path.join(theme, name))


if __name__ == '__main__':
    main()
