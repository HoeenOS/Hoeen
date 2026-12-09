#!/usr/bin/python3
"""Hoeen's look for Windows programs: Wine's own theme (dlls/light.msstyles, from Wine 11.x dlls/aero.msstyles, the
same files) in Hoeen's colors, light and dark
(MacTahoe's: the accent #0088FF; dark #333333 windows, #242424 views, #dadada text; light #f5f5f5, white,
#363636), with round buttons, and Inter instead of Tahoma.

hoeen-theme.py SOURCE OUT VARIANT: SOURCE is Wine's theme folder; OUT gets a copy of it in VARIANT (light or dark)
that Wine's build makes into its theme file as before (its images are rendered anew from the recoloured
SVGs, as Wine's tools/buildimage does: rsvg-convert, then ImageMagick), and OUT/hoeen-VARIANT.reg: what the drive
needs besides the theme file (Windows' colours, Inter for Windows' fonts, smooth text, light or dark for newer apps).
Windows Apps puts the theme into the drive and imports that file, following the desktop's light or dark style."""

import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

# the theme in the drive, where the .reg file points
DRIVE_THEME = 'C:\\windows\\resources\\themes\\hoeen\\hoeen-{variant}.msstyles'

# Wine's colours → ours (lower case, six digits). White is the surface of most controls: its colour depends on the
# control (CATEGORIES); in symbols (*glyph*) it stays white: a mark on blue
COLOURS = {
    'light': {
        '#aeaeae': '#c4c4c4',                        # borders
        '#3096fa': '#0088ff', '#0091ea': '#0088ff',  # the accent: hover, focus
        '#2979ff': '#0074d9',                        # pressed, checked
        '#bbdefb': '#b8dcff', '#b3e5fc': '#b8dcff',  # selected items
        '#e3f2fd': '#e3f1ff', '#e1f5fe': '#e3f1ff',  # items under the pointer
        '#000000': '#363636', '#0a0a0a': '#363636', '#282828': '#3a3a3a', '#2d2d2d': '#3a3a3a',
        '#5a5a5a': '#5e5e5e',
        '#d50000': '#e0443e', '#ff1744': '#ed5f5d',  # close buttons
    },
    'dark': {
        '#aeaeae': '#5a5a5a',
        '#3096fa': '#0088ff', '#0091ea': '#0088ff',
        '#2979ff': '#0074d9',
        '#bbdefb': '#0b4a8a', '#b3e5fc': '#0b4a8a',
        '#e3f2fd': '#1c3a5a', '#e1f5fe': '#1c3a5a',
        '#000000': '#dadada', '#0a0a0a': '#dadada', '#282828': '#d0d0d0', '#2d2d2d': '#d0d0d0',
        '#5a5a5a': '#b0b0b0', '#787878': '#9a9a9a', '#909090': '#808080', '#a6a6a6': '#6e6e6e',
        '#bdbdbd': '#5e5e5e', '#f5f5f5': '#2b2b2b',
        '#d50000': '#e0443e', '#ff1744': '#ed5f5d',
    },
}
WHITES = {'#ffffff', '#fefefe', '#fffffe', '#fffff9', '#fdffff'}
# white by kind of control, dark: buttons lighter than the window, fields and lists darker
CATEGORIES = [
    ('check', r'^(checkbox|radiobutton)'),
    ('scroll', r'^(scrollbar_thumb|scrollbar_gripper)'),
    ('thumb', r'^trackbar_thumb'),
    ('field', r'^(edit_|combobox_border|listview|explorer_|treeview|header|scrollbar_(lower|upper)_track|'
              r'trackbar_slider_track)'),
    ('tab', r'^tab_'),
    ('menu', r'^(menu_|tooltip_)'),
    ('pane', r'^(rebar_background|status_|groupbox|taskdialog_secondary_panel|taskdialog_footnote|window_)'),
    ('button', r'.'),
]
WHITE = {
    'light': {'scroll': '#cdcdcd'},     # a scroll bar's thumb grey, as on the desktop (Wine's: white on white)
    'dark': {'check': '#3c3c3c', 'scroll': '#6a6a6a', 'thumb': '#6a6a6a', 'field': '#2b2b2b', 'tab': '#333333',
             'menu': '#2d2d2d', 'pane': '#333333', 'button': '#4a4a4a'},
}
# symbols: Wine's grey ones lighter in the dark (they lie on the controls, not on the window)
GLYPH_GREYS = {'dark': {'#aeaeae': '#a0a0a0'}}
# a 24-bit image has no transparency: what it is drawn on (Wine: white)
FLATTEN = {'light': '#ffffff', 'dark': '#333333'}
# rounder: buttons like MacTahoe's (6 px), check boxes
RADIUS = {'blue_button.svg': 3.0, 'blue_checkbox_': 1.5}

# Windows' colours (the theme's [SysMetrics], and the registry's Control Panel\Colors), its name → the registry's
SYSTEM_COLOURS = {
    'light': {
        'Scrollbar': '245 245 245', 'Background': '245 245 245', 'ActiveCaption': '245 245 245',
        'InactiveCaption': '235 235 235', 'Menu': '255 255 255', 'Window': '255 255 255',
        'WindowFrame': '196 196 196', 'MenuText': '54 54 54', 'WindowText': '54 54 54', 'CaptionText': '54 54 54',
        'ActiveBorder': '245 245 245', 'InactiveBorder': '245 245 245', 'AppWorkSpace': '235 235 235',
        'Highlight': '0 136 255', 'HighlightText': '255 255 255', 'BtnFace': '245 245 245',
        'BtnShadow': '196 196 196', 'GrayText': '150 150 150', 'BtnText': '54 54 54',
        'InactiveCaptionText': '150 150 150', 'BtnHighlight': '255 255 255', 'DkShadow3d': '160 160 160',
        'Light3d': '235 235 235', 'InfoText': '54 54 54', 'InfoBk': '255 255 255',
        'ButtonAlternateFace': '255 255 255', 'HotTracking': '0 136 255', 'GradientActiveCaption': '245 245 245',
        'GradientInactiveCaption': '235 235 235', 'MenuHilight': '0 136 255', 'MenuBar': '245 245 245',
    },
    'dark': {
        'Scrollbar': '43 43 43', 'Background': '36 36 36', 'ActiveCaption': '51 51 51',
        'InactiveCaption': '45 45 45', 'Menu': '45 45 45', 'Window': '36 36 36',
        'WindowFrame': '90 90 90', 'MenuText': '218 218 218', 'WindowText': '218 218 218',
        'CaptionText': '218 218 218', 'ActiveBorder': '51 51 51', 'InactiveBorder': '51 51 51',
        'AppWorkSpace': '36 36 36', 'Highlight': '0 136 255', 'HighlightText': '255 255 255',
        'BtnFace': '51 51 51', 'BtnShadow': '38 38 38', 'GrayText': '120 120 120', 'BtnText': '218 218 218',
        'InactiveCaptionText': '150 150 150', 'BtnHighlight': '74 74 74', 'DkShadow3d': '26 26 26',
        'Light3d': '64 64 64', 'InfoText': '218 218 218', 'InfoBk': '45 45 45',
        'ButtonAlternateFace': '51 51 51', 'HotTracking': '51 153 255', 'GradientActiveCaption': '51 51 51',
        'GradientInactiveCaption': '45 45 45', 'MenuHilight': '0 136 255', 'MenuBar': '51 51 51',
    },
}
REGISTRY_NAMES = {
    'ActiveCaption': 'ActiveTitle', 'InactiveCaption': 'InactiveTitle', 'CaptionText': 'TitleText',
    'Highlight': 'Hilight', 'HighlightText': 'HilightText', 'BtnFace': 'ButtonFace', 'BtnShadow': 'ButtonShadow',
    'BtnText': 'ButtonText', 'InactiveCaptionText': 'InactiveTitleText', 'BtnHighlight': 'ButtonHilight',
    'DkShadow3d': 'ButtonDkShadow', 'Light3d': 'ButtonLight', 'InfoBk': 'InfoWindow',
    'HotTracking': 'HotTrackingColor', 'GradientActiveCaption': 'GradientActiveTitle',
    'GradientInactiveCaption': 'GradientInactiveTitle',
}
# the theme's other colours ("Key = r g b"), dark (light: only the text and the accent)
INI_COLOURS = {
    'light': {
        ('TextColor', '0 0 0'): '54 54 54', ('BodyTextColor', '0 0 0'): '54 54 54',
        ('*', '48 150 250'): '0 136 255', ('*', '41 121 255'): '0 116 217', ('*', '174 174 174'): '196 196 196',
        ('*', '213 0 0'): '224 68 62',
    },
    'dark': {
        ('TextColor', '0 0 0'): '218 218 218', ('BodyTextColor', '0 0 0'): '218 218 218',
        ('TextColor', '166 166 166'): '110 110 110', ('TextColor', '189 189 189'): '100 100 100',
        ('TextColor', '174 174 174'): '140 140 140', ('TextColor', '255 255 255'): '255 255 255',
        ('TextColor', '41 121 255'): '51 153 255', ('TextColor', '48 150 250'): '51 153 255',
        ('FillColor', '255 255 255'): '43 43 43', ('FillColor', '244 244 244'): '51 51 51',
        ('FillColor', '245 245 245'): '51 51 51', ('FillColor', '227 227 227'): '61 61 61',
        ('FillColor', '189 189 189'): '90 90 90', ('FillColor', '48 150 250'): '0 136 255',
        ('FillColor', '213 0 0'): '224 68 62',
        ('BorderColor', '174 174 174'): '90 90 90', ('Color', '174 174 174'): '90 90 90',
        ('EdgeLightColor', '255 255 255'): '74 74 74', ('EdgeHighLightColor', '255 255 255'): '74 74 74',
        ('EdgeFillColor', '255 255 255'): '51 51 51', ('EdgeShadowColor', '189 189 189'): '38 38 38',
        ('EdgeDkShadowColor', '158 158 158'): '26 26 26',
    },
}
FONTS = [
    ('CaptionFont = Tahoma, 10, bold', 'CaptionFont = Inter, 9, bold'),
    ('SmallCaptionFont = Tahoma, 8, bold', 'SmallCaptionFont = Inter, 8, bold'),
    ('MenuFont = Tahoma, 8', 'MenuFont = Inter, 9'),
    ('StatusFont = Tahoma, 8', 'StatusFont = Inter, 9'),
    ('MsgBoxFont = Tahoma, 8', 'MsgBoxFont = Inter, 9'),
    ('IconTitleFont = Tahoma, 8', 'IconTitleFont = Inter, 9'),
]
COLOUR = re.compile(r'((?:fill|stroke|stop-color|flood-color|color)\s*[:=]\s*"?)(#[0-9a-fA-F]{6}|#[0-9a-fA-F]{3})\b')


def six(colour):
    colour = colour.lower()
    return '#' + ''.join(c * 2 for c in colour[1:]) if len(colour) == 4 else colour


def category(name):
    stem = re.sub(r'^blue_', '', name)
    return next(kind for kind, pattern in CATEGORIES if re.search(pattern, stem))


def recolour_svg(name, text, variant):
    glyph = 'glyph' in name
    kind = category(name)
    # SVG's default fill is black: made explicit, so that it is recoloured like the others
    head = re.search(r'<svg\b[^>]*>', text)
    if head and not re.search(r'\sfill="', head.group(0)):
        text = text[:head.start()] + head.group(0).replace('<svg', '<svg fill="#000000"', 1) + text[head.end():]

    def colour(match):
        source = six(match.group(2))
        if source in WHITES:
            target = '#ffffff' if glyph else WHITE[variant].get(kind, source)
        elif glyph and source in GLYPH_GREYS.get(variant, {}):
            target = GLYPH_GREYS[variant][source]
        else:
            target = COLOURS[variant].get(source, source)
        return match.group(1) + target

    text = COLOUR.sub(colour, text)
    for prefix, factor in RADIUS.items():
        if name.startswith(prefix):
            text = re.sub(r'\b(r[xy])="([0-9.]+)"', lambda m: f'{m.group(1)}="{float(m.group(2)) * factor:.5g}"', text)
    if variant == 'dark' and kind == 'check':
        # the box's inside: drawn (Wine leaves it empty, on white)
        text = re.sub(r'(<rect\b[^>]*\bstroke="[^"]+"[^>]*?)(/?>)',
                      lambda m: m.group(1) + ('' if ' fill=' in m.group(1) else f' fill="{WHITE[variant]["check"]}"')
                      + m.group(2), text)
    return text


def render(svg, bmp, variant):
    """an SVG made into the BMP Wine's build takes, as tools/buildimage does"""
    depth = re.search(r'id="bitmap:\d*-(\d+)"', open(svg).read())
    png = bmp + '.png'
    command = ['rsvg-convert', svg, '-o', png]
    if depth and depth.group(1) == '24':
        command[1:1] = ['--background-color', FLATTEN[variant]]
    subprocess.run(command, check=True)
    magick = shutil.which('magick') or 'convert'
    if depth and depth.group(1) == '24':
        subprocess.run([magick, png, '-alpha', 'off', '-type', 'TrueColor', bmp], check=True)
    else:
        subprocess.run([magick, png, bmp], check=True)
    os.unlink(png)


def recolour_rc(text, variant):
    start = text.index('BLUE_INI TEXTFILE')
    head, ini = text[:start], text[start:]
    for key in ('DisplayName', 'ToolTip'):
        name = f'"{key} = Hoeen {variant.title()}\\r\\n"'
        head = re.sub(rf'"{key} = [^"]*?\\r\\n"', lambda _: name, head, count=1)

    def line(match):
        key, value = match.group(1), match.group(2)
        if key in SYSTEM_COLOURS[variant]:
            return f'"{key} = {SYSTEM_COLOURS[variant][key]}\\r\\n"'
        colours = INI_COLOURS[variant]
        value = colours.get((key, value), colours.get(('*', value), value))
        return f'"{key} = {value}\\r\\n"'

    ini = re.sub(r'"([A-Za-z0-9]+) = (\d+ \d+ \d+)\\r\\n"', line, ini)
    for old, new in FONTS:
        ini = ini.replace(old, new)
    # the text colour of controls whose own the theme doesn't name (inactive tabs, …): every class falls back to
    # [Globals], and without it to black
    globals_line = '"[Globals]\\r\\n"\n'
    ini = ini.replace(globals_line, globals_line + f'"TextColor = {SYSTEM_COLOURS[variant]["WindowText"]}\\r\\n"\n', 1)
    return head + ini


def registry(variant):
    colours = SYSTEM_COLOURS[variant]
    lines = ['REGEDIT4', '',
             '[HKEY_CURRENT_USER\\Software\\Microsoft\\Windows\\CurrentVersion\\ThemeManager]',
             '"ThemeActive"="1"',
             '"DllName"="' + DRIVE_THEME.format(variant=variant).replace('\\', '\\\\') + '"',
             '"ColorName"="Blue"', '"SizeName"="NormalSize"', '',  # the theme's only ones (Wine's names)
             '[HKEY_CURRENT_USER\\Control Panel\\Colors]']
    lines += [f'"{REGISTRY_NAMES.get(key, key)}"="{value}"' for key, value in colours.items()]
    light = 1 if variant == 'light' else 0
    lines += ['', '[HKEY_CURRENT_USER\\Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize]',
              f'"AppsUseLightTheme"=dword:{light:08x}', f'"SystemUsesLightTheme"=dword:{light:08x}', '',
              # Windows' fonts: Inter, the desktop's (dialogs ask for "MS Shell Dlg", newer apps for Segoe UI)
              '[HKEY_LOCAL_MACHINE\\Software\\Microsoft\\Windows NT\\CurrentVersion\\FontSubstitutes]',
              '"MS Shell Dlg"="Inter"', '"MS Shell Dlg 2"="Inter"', '',
              '[HKEY_CURRENT_USER\\Software\\Wine\\Fonts\\Replacements]',
              '"Segoe UI"="Inter"', '"Tahoma"="Inter"', '"Microsoft Sans Serif"="Inter"', '',
              # smooth text, as on the desktop
              '[HKEY_CURRENT_USER\\Control Panel\\Desktop]',
              '"FontSmoothing"="2"', '"FontSmoothingType"=dword:00000002',
              '"FontSmoothingGamma"=dword:00000578', '"FontSmoothingOrientation"=dword:00000001', '']
    return '\r\n'.join(lines)


def main():
    source, out, variant = sys.argv[1:4]
    if os.path.exists(out):
        shutil.rmtree(out)
    shutil.copytree(source, out)
    svgs = sorted(name for name in os.listdir(out) if name.endswith('.svg'))
    for name in svgs:
        path = os.path.join(out, name)
        with open(path) as f:
            text = f.read()
        with open(path, 'w') as f:
            f.write(recolour_svg(name, text, variant))
    with ThreadPoolExecutor(max_workers=int(os.environ.get('JOBS', os.cpu_count() or 2))) as pool:
        for result in pool.map(lambda name: render(os.path.join(out, name),
                                                   os.path.join(out, name[:-4] + '.bmp'), variant), svgs):
            pass
    rc = next(os.path.join(out, name) for name in os.listdir(out) if name.endswith('.rc'))
    with open(rc, encoding='utf-8') as f:
        text = f.read()
    with open(rc, 'w', encoding='utf-8') as f:
        f.write(recolour_rc(text, variant))
    with open(os.path.join(out, f'hoeen-{variant}.reg'), 'w', newline='') as f:
        f.write(registry(variant))


if __name__ == '__main__':
    main()
