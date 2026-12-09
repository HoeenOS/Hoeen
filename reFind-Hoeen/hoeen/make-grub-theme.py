#!/usr/bin/python3
"""Hoeen's boot menu: reFind-Hoeen's look (EvenBetter rEFInd's dark theme) for GRUB, which Hoeen keeps as its boot
loader (signed by Fedora: Secure Boot, updates and rollbacks through ostree's boot entries go on as they are).

    make-grub-theme.py OUT LOGO.svg FONT.otf ICONS

LOGO is Hoeen's plain white logo (../Desktop-Hoeen/branding/hoeen-logo-white.svg), ICONS the theme's big icons
(../icons/256-96: os_*.png). What it makes, for hoeen-grub-theme (Image-Hoeen/image/files/usr/libexec):

- theme-logo.txt: what a computer with Hoeen alone shows while GRUB starts it, the logo alone on black, where and as
  big as the boot splash shows it next (Plymouth: 144 px, 42 % down). It is GRUB's menu, shown for a second: a black
  box lies over the entries while GRUB counts down (a component GRUB hides when the countdown stops), so a key shows
  them. (Fedora's signed GRUB has no command for a background picture, and loads no modules with Secure Boot: its
  graphical menu is the only thing that draws a picture.)
- theme.txt: the same menu without the box (the logo, the entries under it, rEFInd's big icon of the system): when
  the menu is asked for at the next start
- theme-systems.txt: the menu when there are other systems on the computer: every entry with its system's icon from
  the rEFInd theme (os/*.png, made the size the menu shows them; os/hoeen.png is Hoeen's logo), as rEFInd shows one
  icon per system (GRUB lists the entries one under the other, rEFInd puts them in a row)
- both: a pitch-black screen, the entries in Source Code Pro ExtraLight, grey, the chosen one white in the theme's
  thin white frame (a GRUB pixmap style: select_*.png), the keys at the bottom; the fonts as GRUB's .pf2 (grub2-mkfont)

Run in the image's build (Containerfile.parts, stage grubtheme)."""

import glob
import io
import os
import subprocess
import sys

from PIL import Image

LOGO_SIZE = 144          # as Plymouth's splash shows it (Image-Hoeen/image/plymouth-theme.py)
LOGO_TOP = 0.42          # Plymouth's WatermarkVerticalAlignment (hoeen.plymouth): the logo's top at 42 % of the room
ICON_SIZE = 80           # a system's icon in the menu with other systems
FRAME = 2                # the frame's line (the theme's selection_dark-big.png: a thin white square)
ITEM_FONT_SIZE = 24      # the theme's font is Source Code Pro ExtraLight
HELP_FONT_SIZE = 16
HELP = 'Use arrow keys to move cursor; Enter to boot; E to edit the entry, C for a command line'


def render(svg, size):
    """the SVG as a picture size px wide, cut to what's drawn (as Plymouth's splash cuts it)"""
    png = subprocess.run(['rsvg-convert', '-w', '1024', '-h', '1024', svg], check=True, capture_output=True).stdout
    image = Image.open(io.BytesIO(png)).convert('RGBA')
    image = image.crop(image.getbbox())
    image.thumbnail((size, size), Image.LANCZOS)
    return image


def icons(svg, source, out):
    os.makedirs(out, exist_ok=True)
    for path in sorted(glob.glob(os.path.join(source, 'os_*.png'))):
        name = os.path.basename(path)[3:]
        image = Image.open(path).convert('RGBA')
        image.thumbnail((ICON_SIZE, ICON_SIZE), Image.LANCZOS)
        image.save(os.path.join(out, name), optimize=True)
    # Hoeen's own: the logo a little smaller than the box, as the theme's icons leave air around theirs
    logo = render(svg, round(ICON_SIZE * 0.82))
    canvas = Image.new('RGBA', (ICON_SIZE, ICON_SIZE), (0, 0, 0, 0))
    canvas.alpha_composite(logo, ((ICON_SIZE - logo.width) // 2, (ICON_SIZE - logo.height) // 2))
    canvas.save(os.path.join(out, 'hoeen.png'))


def frame(out):
    """the selected entry's frame as GRUB's nine-part pixmap style: corners, edges, a see-through middle"""
    white, clear = (255, 255, 255, 255), (0, 0, 0, 0)
    corner = FRAME * 2
    parts = {
        'nw': (corner, corner, lambda x, y: x < FRAME or y < FRAME),
        'ne': (corner, corner, lambda x, y: x >= corner - FRAME or y < FRAME),
        'sw': (corner, corner, lambda x, y: x < FRAME or y >= corner - FRAME),
        'se': (corner, corner, lambda x, y: x >= corner - FRAME or y >= corner - FRAME),
        'n': (1, corner, lambda x, y: y < FRAME),
        's': (1, corner, lambda x, y: y >= corner - FRAME),
        'w': (corner, 1, lambda x, y: x < FRAME),
        'e': (corner, 1, lambda x, y: x >= corner - FRAME),
        'c': (1, 1, lambda x, y: False),
    }
    for name, (width, height, on) in parts.items():
        image = Image.new('RGBA', (width, height), clear)
        for y in range(height):
            for x in range(width):
                if on(x, y):
                    image.putpixel((x, y), white)
        image.save(os.path.join(out, f'select_{name}.png'))


# the terminal (GRUB's command line) reaches the bottom: GRUB clears only the terminal when it starts a system, and the
# keys at the bottom would stay on the screen
HEAD = f'''title-text: ""
desktop-color: "#000000"
terminal-font: "Hoeen Regular {HELP_FONT_SIZE}"
terminal-left: "10%"
terminal-top: "10%"
terminal-width: "80%"
terminal-height: "90%"
terminal-border: "0"
'''

HELP_LABEL = f'''
+ label {{
    left = 0
    top = 100%-70
    width = 100%
    align = "center"
    font = "Hoeen Regular {HELP_FONT_SIZE}"
    color = "#6a6a6a"
    text = "{HELP}"
}}
'''


def menu(left, top, width, height, icon, item_height, padding):
    return f'''
+ boot_menu {{
    left = {left}
    top = {top}
    width = {width}
    height = {height}
    item_font = "Hoeen Regular {ITEM_FONT_SIZE}"
    selected_item_font = "Hoeen Regular {ITEM_FONT_SIZE}"
    item_color = "#8a8a8a"
    selected_item_color = "#ffffff"
    icon_width = {icon}
    icon_height = {icon}
    item_icon_space = {padding if icon else 0}
    item_height = {item_height}
    item_padding = {padding}
    item_spacing = 10
    selected_item_pixmap_style = "select_*.png"
    scrollbar = false
}}
'''


def main(out, logo, font, icon_source):
    os.makedirs(out, exist_ok=True)
    render(logo, LOGO_SIZE).save(os.path.join(out, 'logo.png'))
    icons(logo, icon_source, os.path.join(out, 'os'))
    frame(out)
    for size in (ITEM_FONT_SIZE, HELP_FONT_SIZE):
        # GRUB names a font "<family> <style> <size>" and knows only bold and italic as styles: "Hoeen Regular 24"
        subprocess.run(['grub2-mkfont', '-s', str(size), '-n', 'Hoeen', '-o',
                        os.path.join(out, f'hoeen-{size}.pf2'), font], check=True)

    # Hoeen alone: the logo where Plymouth shows it (its top at 42 % of the room above and below it), one column of
    # entries under it (GRUB writes an entry's name from the left: the column is as wide as the longest name, about 24
    # of the font's 0.6 em wide letters, plus the frame's room)
    width = 460
    top = round(LOGO_TOP * LOGO_SIZE)
    bottom = LOGO_SIZE - top                         # the logo's bottom: 42% + this
    single = HEAD + f'''
+ image {{
    left = 50%-{LOGO_SIZE // 2}
    top = 42%-{top}
    file = "logo.png"
}}
''' + menu(f'50%-{width // 2}', f'42%+{bottom + 40}', width, '40%', 0, ITEM_FONT_SIZE + 22, 14) + HELP_LABEL
    with open(os.path.join(out, 'theme.txt'), 'w') as f:
        f.write("# Hoeen's boot menu: reFind-Hoeen's look (EvenBetter rEFInd, dark) in GRUB. Made by make-grub-theme.py.\n"
                + single)
    # the box over the entries and the keys: GRUB shows a component with the id __timeout__ while it counts down and
    # hides it when a key stops the countdown; all black, it leaves the logo alone on the screen. GRUB paints a theme's
    # components last to first: the box comes first, to lie on top. (When GRUB starts the system it clears the screen,
    # whatever the theme: black until the boot splash shows the logo again.)
    box = f'''
+ progress_bar {{
    id = "__timeout__"
    left = 0
    top = 42%+{bottom + 6}
    width = 100%
    height = 58%-{bottom + 6}
    fg_color = "#000000"
    bg_color = "#000000"
    border_color = "#000000"
    text = ""
}}
'''
    with open(os.path.join(out, 'theme-logo.txt'), 'w') as f:
        f.write("# Hoeen's boot screen: the logo alone while GRUB counts down, the menu when a key stops it. Made by "
                "make-grub-theme.py.\n" + HEAD + box + single[len(HEAD):])

    # with other systems: each entry with its system's icon, the column a little above the middle (four or five
    # entries: Hoeen and its previous version, the other systems, the firmware's settings)
    width = 640
    systems = ("# Hoeen's boot menu with other systems: reFind-Hoeen's look, an icon for every system. Made by "
               "make-grub-theme.py.\n" + HEAD
               + menu(f'50%-{width // 2}', '22%', width, '66%', ICON_SIZE, ICON_SIZE + 24, 12) + HELP_LABEL)
    with open(os.path.join(out, 'theme-systems.txt'), 'w') as f:
        f.write(systems)


if __name__ == '__main__':
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    main(*sys.argv[1:])
