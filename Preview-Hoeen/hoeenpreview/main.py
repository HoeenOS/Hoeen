"""Preview Hoeen: pictures and PDFs like macOS's Preview, in the MacTahoe look.

Pictures (every format Glycin reads, the way GNOME's image viewer does: JPEG, PNG, WebP, HEIC, AVIF, JPEG XL, SVG …):
fitted to the window or zoomed (Ctrl and the wheel, a pinch, + - 0), turned, the others of the folder with ← →, their
details at the side, copied (Ctrl+C), moved to the trash (Delete).

PDFs (Poppler): the pages one below the other, fitted to the width or zoomed, the pages small at the side to jump to,
"page 3 of 20", find in the text (Ctrl+F), printing (Ctrl+P), a password asked for when the PDF has one.

Fonts (TrueType, OpenType and their collections): a sample in sizes from small to large, like macOS's Font Book, and
Install, which puts the font in ~/.local/share/fonts for every app.

Import from Scanner: the scanners SANE finds (USB and network ones), a page from the flatbed or all from the feeder,
saved as PDF or pictures and opened here."""

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading

import cairo

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('Gly', '2')
gi.require_version('GlyGtk4', '2')
gi.require_version('Poppler', '0.18')
gi.require_version('Pango', '1.0')
gi.require_version('PangoCairo', '1.0')
from gi.repository import (Adw, Gdk, GdkPixbuf, Gio, GLib, Gly, GlyGtk4, GObject, Gtk, Pango, PangoCairo,  # noqa: E402
                           Poppler)

from . import livetext  # noqa: E402
from .markup import MarkupEditor  # noqa: E402

APP_ID = 'io.github.rettungsreifen.Preview'
HERE = os.path.dirname(os.path.abspath(__file__))
IMAGE_TYPES = list(Gly.Loader.get_mime_types())
BOTH_WAYS = GObject.BindingFlags.BIDIRECTIONAL | GObject.BindingFlags.SYNC_CREATE
PAGE_GAP = 16
FONT_TYPES = ('font/ttf', 'font/otf', 'font/collection', 'font/sfnt', 'application/x-font-ttf',
              'application/x-font-otf', 'application/vnd.ms-opentype')
FONTS = os.path.join(GLib.get_user_data_dir(), 'fonts')
SCAN_SETTINGS = os.path.join(GLib.get_user_config_dir(), 'hoeen-preview', 'scan.json')
SCAN_FORMATS = (('pdf', 'PDF', '.pdf'), ('jpeg', 'JPEG Picture', '.jpg'), ('png', 'PNG Picture', '.png'))
RESOLUTIONS = (75, 150, 300, 600, 1200)
SAMPLE = 'The quick brown fox jumps over the lazy dog.'
# fontconfig's weights and Pango's (CSS's): fontconfig's table, between its points as fontconfig does
WEIGHTS = ((0, 100), (40, 200), (50, 300), (55, 350), (75, 380), (80, 400), (100, 500), (180, 600), (200, 700),
           (205, 800), (210, 900), (215, 1000))


def is_pdf(file):
    content_type, _uncertain = Gio.content_type_guess(file.get_basename(), None)
    return Gio.content_type_is_a(content_type, 'application/pdf')


def is_font(file):
    content_type, _uncertain = Gio.content_type_guess(file.get_basename(), None)
    return any(Gio.content_type_is_a(content_type, t) for t in FONT_TYPES)


def pango_weight(fc_weight):
    for (fc_low, low), (fc_high, high) in zip(WEIGHTS, WEIGHTS[1:]):
        if fc_weight <= fc_high:
            return round(low + (high - low) * (fc_weight - fc_low) / max(1, fc_high - fc_low))
    return 1000


def is_image(info):
    return any(Gio.content_type_is_a(info.get_content_type() or '', t) for t in IMAGE_TYPES)


# ---------- pictures ----------

class ImageView(Gtk.ScrolledWindow):
    """a picture, fitted or zoomed; ← → step through the folder's pictures"""

    def __init__(self, window):
        super().__init__(css_classes=['preview-canvas'])
        self.window = window
        self.texture = None
        self.zoom = None              # None: fitted to the window
        self.picture = Gtk.Picture(can_shrink=True, content_fit=Gtk.ContentFit.CONTAIN, hexpand=True, vexpand=True)
        # Live Text over the picture, as large as it
        self.text_layer = livetext.LiveTextLayer(self)
        overlay = Gtk.Overlay(child=self.picture)
        overlay.add_overlay(self.text_layer)
        self.set_child(overlay)
        self.reading = None
        scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect('scroll', self._scrolled)
        self.add_controller(scroll)
        pinch = Gtk.GestureZoom()
        pinch.connect('begin', lambda *_: setattr(self, '_pinch_start', self.current_zoom()))
        pinch.connect('scale-changed', lambda _g, scale: self.set_zoom(self._pinch_start * scale))
        self.add_controller(pinch)
        self.files = []
        self.index = 0

    def current_zoom(self):
        if self.zoom is not None or not self.texture:
            return self.zoom or 1.0
        width, height = self.get_width() or 1, self.get_height() or 1
        return min(1.0, width / self.texture.get_width(), height / self.texture.get_height())

    def set_zoom(self, zoom):
        if not self.texture:
            return
        if zoom is None:
            self.zoom = None
            self.picture.set_size_request(-1, -1)
            self.picture.set_can_shrink(True)
        else:
            self.zoom = max(0.05, min(zoom, 16))
            self.picture.set_can_shrink(False)
            self.picture.set_size_request(int(self.texture.get_width() * self.zoom),
                                          int(self.texture.get_height() * self.zoom))
        self.window.update_zoom_label()

    def _scrolled(self, controller, _dx, dy):
        if controller.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK:
            self.set_zoom(self.current_zoom() * (0.9 if dy > 0 else 1.1))
            return True
        return False

    def load(self, file, with_folder=True):
        self.file = file
        loader = Gly.Loader.new(file)

        def loaded(loader, result):
            try:
                image = loader.load_finish(result)
                frame = image.next_frame()
                texture = GlyGtk4.frame_get_texture(frame)
            except GLib.Error as error:
                self.window.problem(f'“{file.get_basename()}” cannot be shown: {error.message}')
                return
            self.texture = texture
            self.picture.set_paintable(texture)
            self.forget_text()
            self.set_zoom(None)
            self.window.image_loaded(file, texture)
        loader.load_async(None, loaded)
        if with_folder:
            self._list_folder(file)

    def _list_folder(self, file):
        """the pictures next to this one, by name, for ← →"""
        parent = file.get_parent()
        self.files, self.index = [file], 0
        if not parent:
            return

        def listed(folder, result):
            try:
                infos = folder.enumerate_children_finish(result)
                names = []
                for info in infos:
                    if is_image(info) and not info.get_is_hidden():
                        names.append(info.get_name())
            except GLib.Error:
                return
            names.sort(key=str.casefold)
            self.files = [parent.get_child(name) for name in names] or [file]
            self.index = next((i for i, f in enumerate(self.files) if f.equal(file)), 0)
            self.window.update_title()
        parent.enumerate_children_async('standard::name,standard::content-type,standard::is-hidden',
                                        Gio.FileQueryInfoFlags.NONE, GLib.PRIORITY_DEFAULT, None, listed)

    def step(self, delta):
        if len(self.files) > 1:
            self.index = (self.index + delta) % len(self.files)
            self.load(self.files[self.index], with_folder=False)

    def rotate(self, clockwise):
        if not self.texture:
            return
        pixbuf = Gdk.pixbuf_get_from_texture(self.texture)
        turned = pixbuf.rotate_simple(GdkPixbuf.PixbufRotation.CLOCKWISE if clockwise
                                      else GdkPixbuf.PixbufRotation.COUNTERCLOCKWISE)
        self.texture = Gdk.Texture.new_for_pixbuf(turned)
        self.picture.set_paintable(self.texture)
        self.forget_text()
        self.set_zoom(self.zoom)

    # ---------- Live Text ----------

    def read_text(self, done):
        """done(True) once Tesseract has read the picture (its words become selectable), done(False) when it
        found none, done(None) when it failed"""
        texture = self.texture
        token = object()
        self._read_token = token

        def read(words, error=None):
            # stopped (another picture, Live Text off): nothing to say
            if self._read_token is not token or texture is not self.texture:
                return
            self.reading = None
            if words is None:
                self.window.problem(f'The text could not be read: {error}')
                done(None)
                return
            self.text_layer.show_words(words)
            done(bool(words))
        self.reading = livetext.recognize(texture, read)

    def forget_text(self):
        self._read_token = None
        if self.reading:
            self.reading.force_exit()
            self.reading = None
        self.text_layer.clear()
        self.window.text_forgotten()


# ---------- fonts ----------

class FontView(Gtk.ScrolledWindow):
    """a font file: its name, the alphabet and a sample in sizes from small to large, set in the font itself (loaded
    into this app only: Install puts it where every app finds it)"""

    SIZES = (12, 18, 24, 36, 48, 72)

    def __init__(self, window):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.window = window
        self.face = None  # [family, style, full name, weight, slant, width] of the file's first face
        self.faces = 0
        self.path = None
        # fontconfig reading its fonts anew (after Install, or another app's) forgets the one loaded here: again
        PangoCairo.FontMap.get_default().connect('items-changed', self._fonts_changed)
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=36, margin_bottom=36,
                           margin_start=36, margin_end=36)
        self.set_child(Adw.Clamp(child=self.box, maximum_size=1000, tightening_threshold=800))

    def load(self, file):
        self.face = None
        while child := self.box.get_first_child():
            self.box.remove(child)
        path = file.get_path()
        try:
            process = Gio.Subprocess.new(['fc-scan', '--format', '%{family[0]}\t%{style[0]}\t%{fullname[0]}\t'
                                          '%{weight}\t%{slant}\t%{width}\n', path],
                                         Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error as error:
            self.window.problem(error.message)
            return

        def scanned(process, result):
            try:
                _ok, out, _err = process.communicate_utf8_finish(result)
            except GLib.Error as error:
                self.window.problem(error.message)
                return
            faces = [line.split('\t') for line in (out or '').splitlines() if line.count('\t') == 5]
            if not faces:
                self.window.problem(f'“{file.get_basename()}” is not a font Preview can show')
                return
            try:
                PangoCairo.FontMap.get_default().add_font_file(path)
            except GLib.Error as error:
                self.window.problem(error.message)
                return
            self.faces = len(faces)
            self.face = faces[0]
            self.path = path
            self._fill()
            self.window.font_loaded(file)
        process.communicate_utf8_async(None, None, scanned)

    def _fonts_changed(self, fontmap, *_args):
        if self.face is None or fontmap.get_family(self.face[0]) is not None:
            return
        try:
            fontmap.add_font_file(self.path)
        except GLib.Error:
            return
        GLib.idle_add(self._refill)

    def _refill(self):
        while child := self.box.get_first_child():
            self.box.remove(child)
        self._fill()

    def description(self, size):
        family, _style, _full, weight, slant, width = self.face
        font = Pango.FontDescription()
        font.set_family(family)
        font.set_weight(pango_weight(float(weight or 80)))
        font.set_style(Pango.Style.ITALIC if slant == '100' else Pango.Style.OBLIQUE if slant == '110'
                       else Pango.Style.NORMAL)
        stretches = {50: Pango.Stretch.ULTRA_CONDENSED, 63: Pango.Stretch.EXTRA_CONDENSED, 75: Pango.Stretch.CONDENSED,
                     87: Pango.Stretch.SEMI_CONDENSED, 113: Pango.Stretch.SEMI_EXPANDED, 125: Pango.Stretch.EXPANDED,
                     150: Pango.Stretch.EXTRA_EXPANDED, 200: Pango.Stretch.ULTRA_EXPANDED}
        font.set_stretch(stretches.get(round(float(width or 100)), Pango.Stretch.NORMAL))
        font.set_size(size * Pango.SCALE)
        return font

    def _text(self, text, size):
        attributes = Pango.AttrList()
        attributes.insert(Pango.attr_font_desc_new(self.description(size)))
        return Gtk.Label(label=text, attributes=attributes, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                         selectable=True)

    def _fill(self):
        family, style, full = self.face[:3]
        self.box.append(self._text(full or f'{family} {style}', 40))
        details = [family, style] + ([f'1 of {self.faces} styles in this file'] if self.faces > 1 else [])
        self.box.append(Gtk.Label(label=' · '.join(d for d in details if d), xalign=0, css_classes=['dim-label']))
        for line in ('ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz', '1234567890 .,:;!?&@€$%()'):
            self.box.append(self._text(line, 28))
        for size in self.SIZES:
            row = Gtk.Box(spacing=18)
            row.append(Gtk.Label(label=f'{size}', width_chars=3, xalign=1, valign=Gtk.Align.START, margin_top=4,
                                 css_classes=['dim-label', 'caption', 'numeric']))
            row.append(self._text(SAMPLE, size))
            self.box.append(row)

    def installed(self, file):
        """whether this font is installed already: the same file among the user's fonts, or fontconfig knowing its
        family and style"""
        if os.path.exists(os.path.join(FONTS, file.get_basename())):
            return True
        if not self.face:
            return False
        family, style = self.face[:2]
        try:
            found = Gio.Subprocess.new(['fc-list', f'{family}:style={style}', 'family'],
                                       Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
            _ok, out, _err = found.communicate_utf8(None, None)
        except GLib.Error:
            return False
        return bool((out or '').strip())

    def install(self, file, done):
        """the font into ~/.local/share/fonts, fontconfig's cache made anew there"""
        try:
            os.makedirs(FONTS, exist_ok=True)
            shutil.copyfile(file.get_path(), os.path.join(FONTS, file.get_basename()))
        except OSError as error:
            self.window.problem(f'Not installed: {error.strerror or error}')
            return
        try:
            cache = Gio.Subprocess.new(['fc-cache', FONTS], Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            done()
            return
        cache.wait_async(None, lambda *_: done())


# ---------- scanning ----------

def scanner_options(text):
    """the choices `scanimage --help -d DEVICE` lists: {'mode' | 'resolution' | 'source': (values, default)}"""
    found = {}
    for line in text.splitlines():
        match = re.match(r'\s+--(mode|resolution|source)\s+(.*?)\s+\[(.*)\]\s*$', line)
        if not match:
            continue
        name, values, default = match.groups()
        if name == 'resolution':
            span = re.match(r'(\d+)\.\.(\d+)', values)
            if span:
                low, high = map(int, span.groups())
                choices = [v for v in RESOLUTIONS if low <= v <= high] or [high]
            else:
                choices = [int(v) for v in re.findall(r'\d+', values)]
            numbers = re.findall(r'\d+', default)
            default = int(numbers[0]) if numbers else None
        else:
            choices = values.split('|')
        found[name] = (choices, default)
    return found


def mode_name(mode):
    return {'color': 'Color', 'gray': 'Grayscale', 'grey': 'Grayscale', 'lineart': 'Black & White',
            'binary': 'Black & White', 'halftone': 'Black & White'}.get(mode.lower(), mode)


def source_name(source):
    lower = source.lower()
    if 'duplex' in lower:
        return 'Document Feeder, Both Sides'
    if 'feeder' in lower or 'adf' in lower:
        return 'Document Feeder'
    return 'Flatbed' if 'flatbed' in lower or 'platen' in lower else source


def make_pdf(pages, resolution, path):
    """the scanned pages (PNG) as one PDF, each page as large as it was scanned, the pictures in it as JPEG"""
    surface = None
    for page in pages:
        pixbuf = GdkPixbuf.Pixbuf.new_from_file(page)
        width, height = pixbuf.get_width() * 72 / resolution, pixbuf.get_height() * 72 / resolution
        if surface is None:
            surface = cairo.PDFSurface(path, width, height)
        else:
            surface.set_size(width, height)
        image = cairo.ImageSurface(cairo.FORMAT_RGB24, pixbuf.get_width(), pixbuf.get_height())
        painter = cairo.Context(image)
        Gdk.cairo_set_source_pixbuf(painter, pixbuf, 0, 0)
        painter.paint()
        _ok, jpeg = pixbuf.save_to_bufferv('jpeg', ['quality'], ['85'])
        image.set_mime_data(cairo.MIME_TYPE_JPEG, jpeg)
        context = cairo.Context(surface)
        context.scale(72 / resolution, 72 / resolution)
        context.set_source_surface(image, 0, 0)
        context.paint()
        context.show_page()
    surface.finish()


class ScanDialog(Adw.Dialog):
    """Import from Scanner, as Preview on the Mac: the scanners SANE finds (USB ones, and network ones through
    sane-airscan), colour or grey, the resolution, the flatbed or every page in the feeder; saved as one PDF or as
    pictures (Documents or Pictures, or another folder); what was scanned opens"""

    def __init__(self, window):
        super().__init__(title='Import from Scanner', content_width=460)
        self.window = window
        self.devices = []
        self.options = {}
        self.settings = self._load()
        self.process = None
        self.stopped = False
        self.work = None
        self.folder = None

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vhomogeneous=False)
        spinner = Adw.SpinnerPaintable()
        searching = Adw.StatusPage(title='Looking for Scanners…', paintable=spinner, css_classes=['compact'])
        spinner.set_widget(searching)
        self.stack.add_named(searching, 'searching')
        none = Adw.StatusPage(icon_name='scanner-symbolic', title='No Scanner Found', css_classes=['compact'],
                              description='Connect one with its cable, or switch it on and make sure it is in the '
                                          'same network.')
        again = Gtk.Button(label='Search Again', css_classes=['pill'], halign=Gtk.Align.CENTER)
        again.connect('clicked', lambda *_: self.search())
        none.set_child(again)
        self.stack.add_named(none, 'none')

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24, margin_top=12, margin_bottom=24,
                       margin_start=12, margin_end=12)
        group = Adw.PreferencesGroup()
        self.device_row = Adw.ComboRow(title='Scanner')
        self.device_row.connect('notify::selected', lambda *_: self._device_chosen())
        self.mode_row = Adw.ComboRow(title='Kind')
        self.resolution_row = Adw.ComboRow(title='Resolution')
        self.source_row = Adw.ComboRow(title='Source')
        for row in (self.device_row, self.mode_row, self.resolution_row, self.source_row):
            group.add(row)
        page.append(group)
        saving = Adw.PreferencesGroup()
        self.format_row = Adw.ComboRow(title='Format', model=Gtk.StringList.new([f[1] for f in SCAN_FORMATS]))
        self.format_row.set_selected(next((i for i, f in enumerate(SCAN_FORMATS) if f[0] == self.settings.get('format')),
                                          0))
        self.format_row.connect('notify::selected', lambda *_: self._show_folder())
        self.folder_row = Adw.ActionRow(title='Save In')
        change = Gtk.Button(label='Change…', valign=Gtk.Align.CENTER, css_classes=['flat'])
        change.connect('clicked', lambda *_: self._choose_folder())
        self.folder_row.add_suffix(change)
        saving.add(self.format_row)
        saving.add(self.folder_row)
        page.append(saving)
        self.progress = Gtk.ProgressBar(visible=False, show_text=True, margin_start=12, margin_end=12)
        self.scan_button = Gtk.Button(label='Scan', css_classes=['pill', 'suggested-action'], halign=Gtk.Align.CENTER)
        self.scan_button.connect('clicked', lambda *_: self._stop() if self.process else self.scan())
        bottom = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_bottom=18)
        bottom.append(self.progress)
        bottom.append(self.scan_button)
        choose = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        choose.append(page)
        choose.append(bottom)
        self.stack.add_named(choose, 'choose')

        view = Adw.ToolbarView(content=self.stack)
        view.add_top_bar(Adw.HeaderBar())
        self.set_child(view)
        self.connect('closed', lambda *_: self._stop())
        self._show_folder()
        self.search()

    # ---------- the scanners and their choices ----------

    @staticmethod
    def _load():
        try:
            with open(SCAN_SETTINGS) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _save(self):
        try:
            os.makedirs(os.path.dirname(SCAN_SETTINGS), exist_ok=True)
            with open(SCAN_SETTINGS, 'w') as f:
                json.dump(self.settings, f)
        except OSError:
            pass

    def _run(self, argv, done):
        try:
            process = Gio.Subprocess.new(argv, Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE)
        except GLib.Error as error:
            done(None, error.message)
            return

        def finished(process, result):
            try:
                _ok, out, err = process.communicate_utf8_finish(result)
            except GLib.Error as error:
                done(None, error.message)
                return
            done(out or '', err or '')
        process.communicate_utf8_async(None, None, finished)

    def search(self):
        """scanimage lists them (network scanners take a few seconds to answer)"""
        self.stack.set_visible_child_name('searching')

        def listed(out, err):
            self.devices = []
            for line in (out or '').splitlines():
                parts = line.split('\t')
                if len(parts) == 3:
                    device, vendor, model = parts
                    name = model if vendor.lower() in ('noname', 'unknown', '') else f'{vendor} {model}'
                    self.devices.append((device, name))
            if not self.devices:
                self.stack.set_visible_child_name('none')
                return
            self.device_row.set_model(Gtk.StringList.new([name for _device, name in self.devices]))
            last = self.settings.get('device')
            self.device_row.set_selected(next((i for i, d in enumerate(self.devices) if d[0] == last), 0))
            self._device_chosen()
            self.stack.set_visible_child_name('choose')
        self._run(['scanimage', '--formatted-device-list=%d\t%v\t%m%n'], listed)

    def device(self):
        index = self.device_row.get_selected()
        return self.devices[index][0] if 0 <= index < len(self.devices) else None

    def _device_chosen(self):
        device = self.device()
        if device is None:
            return
        self.scan_button.set_sensitive(False)

        def described(out, err):
            if device != self.device():
                return
            self.options = scanner_options(out or '')
            self._fill(self.mode_row, 'mode', mode_name, self.settings.get('mode'), ('color', 'gray'))
            self._fill(self.resolution_row, 'resolution', lambda r: f'{r} dpi', self.settings.get('resolution'),
                       (300,))
            self._fill(self.source_row, 'source', source_name, self.settings.get('source'), ())
            self.scan_button.set_sensitive(True)
        self._run(['scanimage', '-d', device, '--help'], described)

    def _fill(self, row, option, name, last, preferred):
        values, default = self.options.get(option, ([], None))
        row.set_visible(len(values) > 1)
        row.set_model(Gtk.StringList.new([name(v) for v in values]))
        lowered = [str(v).lower() for v in values]
        for wish in [last] + [str(p).lower() for p in preferred] + [default]:
            if wish is not None and str(wish).lower() in lowered:
                row.set_selected(lowered.index(str(wish).lower()))
                return
        row.set_selected(0)

    def _chosen(self, row, option):
        values = self.options.get(option, ([], None))[0]
        index = row.get_selected()
        return values[index] if values and 0 <= index < len(values) else None

    def _format(self):
        return SCAN_FORMATS[self.format_row.get_selected()]

    def _show_folder(self):
        pictures = self._format()[0] != 'pdf'
        default = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES if pictures
                                            else GLib.UserDirectory.DIRECTORY_DOCUMENTS) or GLib.get_home_dir()
        self.folder = self.settings.get('folder-pictures' if pictures else 'folder-documents') or default
        self.folder_row.set_subtitle(GLib.filename_display_name(self.folder))

    def _choose_folder(self):
        dialog = Gtk.FileDialog(title='Save Scans In', initial_folder=Gio.File.new_for_path(self.folder))

        def chosen(dialog, result):
            try:
                folder = dialog.select_folder_finish(result)
            except GLib.Error:
                return
            pictures = self._format()[0] != 'pdf'
            self.settings['folder-pictures' if pictures else 'folder-documents'] = folder.get_path()
            self._save()
            self._show_folder()
        dialog.select_folder(self.window, None, chosen)

    # ---------- scanning ----------

    def scan(self):
        device = self.device()
        if device is None:
            return
        mode, resolution = self._chosen(self.mode_row, 'mode'), self._chosen(self.resolution_row, 'resolution')
        source = self._chosen(self.source_row, 'source')
        self.settings.update(device=device, mode=mode, resolution=resolution, source=source,
                             format=self._format()[0])
        self._save()
        self.work = tempfile.mkdtemp(prefix='hoeen-scan-')
        argv = ['scanimage', '-d', device, '--format=png', '-p']
        for option, value in (('--mode', mode), ('--resolution', resolution), ('--source', source)):
            if value is not None:
                argv += [option, str(value)]
        feeder = source is not None and source_name(source).startswith('Document Feeder')
        argv += [f'--batch={self.work}/page%03d.png'] if feeder else ['-o', f'{self.work}/page001.png']
        try:
            self.process = Gio.Subprocess.new(argv, Gio.SubprocessFlags.STDERR_PIPE | Gio.SubprocessFlags.STDOUT_SILENCE)
        except GLib.Error as error:
            self.window.problem(error.message)
            return
        self.stopped = False
        self._set_stop(True)
        self.progress.set_visible(True)
        self.progress.set_fraction(0)
        self.progress.set_text('Scanning…')
        self.last_message = ''
        lines = Gio.DataInputStream.new(self.process.get_stderr_pipe())
        process = self.process

        def read(stream, result):
            try:
                line, _length = stream.read_upto_finish(result)
                stream.read_byte(None)  # the \r or \n
            except GLib.Error:
                return
            if line is None:
                return
            percent = re.match(r'Progress:\s*([\d.]+)%', line.strip())
            if percent and process is self.process:
                self.progress.set_fraction(min(1.0, float(percent.group(1)) / 100))
            elif line.strip():
                self.last_message = line.strip()
                page = re.match(r'Scanning page (\d+)', line.strip())
                if page:
                    self.progress.set_text(f'Scanning page {page.group(1)}…')
            stream.read_upto_async('\r\n', 2, GLib.PRIORITY_DEFAULT, None, read)
        lines.read_upto_async('\r\n', 2, GLib.PRIORITY_DEFAULT, None, read)
        resolution_used = resolution or 300

        def ended(process, result):
            try:
                process.wait_finish(result)
            except GLib.Error:
                pass
            if process is not self.process:
                return
            self.process = None
            self._set_stop(False)
            pages = sorted(glob.glob(os.path.join(self.work, 'page*.png')))
            if self.stopped:  # stopped: what was scanned so far is not kept
                self.progress.set_visible(False)
                shutil.rmtree(self.work, ignore_errors=True)
                return
            if not pages:
                self.progress.set_visible(False)
                message = self.last_message.replace('scanimage: ', '')
                self.window.problem('Nothing was scanned' + (f': {message}' if message else ''))
                shutil.rmtree(self.work, ignore_errors=True)
                return
            self.progress.set_text('Saving…')
            self.progress.pulse()
            self._store(pages, resolution_used)
        self.process.wait_async(None, ended)

    def _set_stop(self, scanning):
        self.scan_button.set_label('Stop' if scanning else 'Scan')
        if scanning:
            self.scan_button.remove_css_class('suggested-action')
        else:
            self.scan_button.add_css_class('suggested-action')
        for row in (self.device_row, self.mode_row, self.resolution_row, self.source_row, self.format_row):
            row.set_sensitive(not scanning)

    def _store(self, pages, resolution):
        """the pages saved (in a thread: a PDF of many pages takes a moment), then the first opened"""
        kind, _label, ending = self._format()
        folder = self.folder
        work = self.work
        stamp = GLib.DateTime.new_now_local().format('%Y-%m-%d %H.%M.%S')

        def free(name):
            path = os.path.join(folder, name + ending)
            number = 2
            while os.path.exists(path):
                path = os.path.join(folder, f'{name} {number}{ending}')
                number += 1
            return path

        def save():
            try:
                os.makedirs(folder, exist_ok=True)
                if kind == 'pdf':
                    saved = [free(f'Scan {stamp}')]
                    make_pdf(pages, resolution, saved[0])
                else:
                    saved = []
                    for page in pages:
                        path = free(f'Scan {stamp}')
                        if kind == 'png':
                            shutil.copyfile(page, path)
                        else:
                            GdkPixbuf.Pixbuf.new_from_file(page).savev(path, 'jpeg', ['quality'], ['90'])
                        saved.append(path)
                GLib.idle_add(self._stored, saved, None)
            except (OSError, GLib.Error, cairo.Error) as error:
                GLib.idle_add(self._stored, [], getattr(error, 'message', None) or str(error))
            finally:
                shutil.rmtree(work, ignore_errors=True)
        threading.Thread(target=save, daemon=True).start()

    def _stored(self, saved, error):
        self.progress.set_visible(False)
        if error:
            self.window.problem(f'Not saved: {error}')
            return
        place = GLib.filename_display_name(os.path.basename(self.folder))
        what = f'“{os.path.basename(saved[0])}”' if len(saved) == 1 else f'{len(saved)} pictures'
        self.close()
        self.window.open_file(Gio.File.new_for_path(saved[0]))
        self.window.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(f'{what} saved in {place}')))

    def _stop(self):
        if self.process is not None:
            self.stopped = True
            self.process.send_signal(2)  # SIGINT: scanimage stops the scanner cleanly


# ---------- PDFs ----------

class PdfView(Gtk.ScrolledWindow):
    """the pages one below the other, drawn at the zoom when they come into view"""

    def __init__(self, window):
        super().__init__(css_classes=['preview-canvas'])
        self.window = window
        self.document = None
        self.zoom = None              # None: the pages as wide as the window
        self.pages = []
        self.matches = {}             # page index → [rectangles]
        self.match_list = []
        self.match_index = -1
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=PAGE_GAP, halign=Gtk.Align.CENTER,
                           margin_top=PAGE_GAP, margin_bottom=PAGE_GAP)
        self.set_child(self.box)
        self.get_vadjustment().connect('value-changed', lambda *_: window.update_page_label())
        self._width = 0
        scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect('scroll', self._scrolled)
        self.add_controller(scroll)

    def do_size_allocate(self, width, height, baseline):
        Gtk.ScrolledWindow.do_size_allocate(self, width, height, baseline)
        # fitted to the width: the pages follow the window
        if width != self._width:
            self._width = width
            if self.zoom is None:
                GLib.idle_add(self._layout)

    def open(self, file, password=None):
        try:
            document = Poppler.Document.new_from_gfile(file, password, None)
        except GLib.Error as error:
            if 'password' in error.message.lower() or 'encrypted' in error.message.lower():
                self.window.ask_password(file, wrong=password is not None)
            else:
                self.window.problem(f'“{file.get_basename()}” cannot be shown: {error.message}')
            return False
        self.document = document
        while child := self.box.get_first_child():
            self.box.remove(child)
        self.pages = []
        self.cache = {}
        for index in range(document.get_n_pages()):
            area = Gtk.DrawingArea(css_classes=['preview-page'])
            area.set_draw_func(self._draw, index)
            self.box.append(area)
            self.pages.append(area)
        self.zoom = None
        self.matches, self.match_list, self.match_index = {}, [], -1
        GLib.idle_add(self._layout)
        return True

    def current_zoom(self):
        if self.zoom is not None or not self.document:
            return self.zoom or 1.0
        width, _height = self.document.get_page(0).get_size()
        available = max(200, self.get_width() - 2 * PAGE_GAP - 24)
        return min(available / width, 2.0)

    def set_zoom(self, zoom):
        self.zoom = None if zoom is None else max(0.1, min(zoom, 8))
        self._layout()
        self.window.update_zoom_label()

    def _layout(self):
        if not self.document:
            return GLib.SOURCE_REMOVE
        zoom = self.current_zoom()
        for index, area in enumerate(self.pages):
            width, height = self.document.get_page(index).get_size()
            area.set_content_width(int(width * zoom))
            area.set_content_height(int(height * zoom))
            area.queue_draw()
        return GLib.SOURCE_REMOVE

    def _scrolled(self, controller, _dx, dy):
        if controller.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK:
            self.set_zoom(self.current_zoom() * (0.9 if dy > 0 else 1.1))
            return True
        return False

    def _draw(self, area, cr, width, height, index):
        if width <= 0 or height <= 0:
            return
        page = self.document.get_page(index)
        page_width, page_height = page.get_size()
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
        cr.scale(width / page_width, height / page_height)
        page.render(cr)
        # what the search found, yellow (Poppler's rectangles count from the page's bottom)
        for rect in self.matches.get(index, []):
            current = self.match_list and self.match_list[self.match_index] == (index, rect)
            cr.set_source_rgba(1, 0.6 if current else 0.84, 0, 0.45 if current else 0.35)
            top = page_height - max(rect.y1, rect.y2)
            cr.rectangle(min(rect.x1, rect.x2), top, abs(rect.x2 - rect.x1), abs(rect.y2 - rect.y1))
            cr.fill()

    def current_page(self):
        value = self.get_vadjustment().get_value() + self.get_height() / 3
        for index, area in enumerate(self.pages):
            ok, bounds = area.compute_bounds(self.box)
            if ok and bounds.get_y() + bounds.get_height() + PAGE_GAP > value:
                return index
        return max(0, len(self.pages) - 1)

    def go_to(self, index, rect=None):
        if not self.pages:
            return
        index = max(0, min(index, len(self.pages) - 1))
        ok, bounds = self.pages[index].compute_bounds(self.box)
        if ok:
            y = bounds.get_y()
            if rect is not None:
                page_height = self.document.get_page(index).get_size()[1]
                y += (page_height - max(rect.y1, rect.y2)) * self.current_zoom() - self.get_height() / 3
            self.get_vadjustment().set_value(max(0, y))

    def find(self, text):
        self.matches, self.match_list, self.match_index = {}, [], -1
        if text and self.document:
            for index in range(self.document.get_n_pages()):
                found = self.document.get_page(index).find_text(text)
                if found:
                    self.matches[index] = found
                    self.match_list += [(index, rect) for rect in found]
        for area in self.pages:
            area.queue_draw()
        return len(self.match_list)

    def next_match(self, forward=True):
        if not self.match_list:
            return
        self.match_index = (self.match_index + (1 if forward else -1)) % len(self.match_list)
        index, rect = self.match_list[self.match_index]
        self.go_to(index, rect)
        for area in self.pages:
            area.queue_draw()

    def print_document(self, parent):
        operation = Gtk.PrintOperation(n_pages=self.document.get_n_pages(), use_full_page=True)

        def draw_page(_op, context, index):
            page = self.document.get_page(index)
            width, height = page.get_size()
            cr = context.get_cairo_context()
            scale = min(context.get_width() / width, context.get_height() / height)
            cr.scale(scale, scale)
            page.render_for_printing(cr)
        operation.connect('draw-page', draw_page)
        try:
            operation.run(Gtk.PrintOperationAction.PRINT_DIALOG, parent)
        except GLib.Error as error:
            self.window.problem(error.message)


class Thumbnails(Gtk.ScrolledWindow):
    """the PDF's pages small, to jump to"""

    def __init__(self, view):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER, width_request=180)
        self.view = view
        self.list = Gtk.ListBox(css_classes=['navigation-sidebar', 'preview-thumbs'])
        self.list.connect('row-activated', lambda _l, row: view.go_to(row.get_index()))
        self.set_child(self.list)

    def fill(self, document):
        self.list.remove_all()
        for index in range(document.get_n_pages()):
            width, height = document.get_page(index).get_size()
            area = Gtk.DrawingArea(content_width=120, content_height=int(120 * height / width),
                                   halign=Gtk.Align.CENTER, css_classes=['preview-page'])

            def draw(area, cr, w, h, index=index):
                if w <= 0 or h <= 0:
                    return
                page = document.get_page(index)
                pw, ph = page.get_size()
                cr.set_source_rgb(1, 1, 1)
                cr.paint()
                cr.scale(w / pw, h / ph)
                page.render(cr)
            area.set_draw_func(draw)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=6, margin_bottom=6)
            box.append(area)
            box.append(Gtk.Label(label=str(index + 1), css_classes=['dim-label', 'caption']))
            self.list.append(box)

    def show_page(self, index):
        row = self.list.get_row_at_index(index)
        if row and self.list.get_selected_row() is not row:
            self.list.select_row(row)


# ---------- the window ----------

class PreviewWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Preview', default_width=1000, default_height=760)
        self.file = None
        self.kind = None

        self.image = ImageView(self)
        self.pdf = PdfView(self)
        self.thumbs = Thumbnails(self.pdf)
        self.font = FontView(self)
        empty = Adw.StatusPage(icon_name='image-x-generic-symbolic', title='Preview',
                               description='Open a picture, a PDF or a font, or drop one here')
        open_button = Gtk.Button(label='Open…', css_classes=['pill', 'suggested-action'], halign=Gtk.Align.CENTER)
        open_button.connect('clicked', lambda *_: self.open_dialog())
        buttons = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, halign=Gtk.Align.CENTER)
        buttons.append(open_button)
        if shutil.which('scanimage'):
            scan_button = Gtk.Button(label='Import from Scanner…', css_classes=['pill'])
            scan_button.connect('clicked', lambda *_: self.scan_dialog())
            buttons.append(scan_button)
        empty.set_child(buttons)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(empty, 'empty')
        self.stack.add_named(self.image, 'image')
        self.stack.add_named(self.pdf, 'pdf')
        self.stack.add_named(self.font, 'font')
        self.markup = MarkupEditor(self)
        self.stack.add_named(self.markup, 'markup')
        self.markup_when_loaded = False
        self.close_after_markup = False

        # the picture's details at the side (end), the PDF's pages (start)
        self.info = Adw.PreferencesPage(width_request=260)
        self.info_group = Adw.PreferencesGroup(title='Details')
        self.info.add(self.info_group)
        self.info_rows = []
        self.inner = Adw.OverlaySplitView(content=self.stack, sidebar=self.info, sidebar_position=Gtk.PackType.END,
                                          show_sidebar=False, collapsed=True)
        self.outer = Adw.OverlaySplitView(content=self.inner, sidebar=self.thumbs, show_sidebar=False)

        header = Adw.HeaderBar()
        self.title = Adw.WindowTitle(title='Preview')
        header.set_title_widget(self.title)
        self.sidebar_button = Gtk.ToggleButton(icon_name='sidebar-show-symbolic', tooltip_text='Pages', visible=False)
        self.sidebar_button.bind_property('active', self.outer, 'show-sidebar', BOTH_WAYS)
        header.pack_start(self.sidebar_button)
        self.open_header = Gtk.Button(icon_name='document-open-symbolic', tooltip_text='Open (Ctrl+O)')
        self.open_header.connect('clicked', lambda *_: self.open_dialog())
        header.pack_start(self.open_header)
        self.scan_header = None
        if shutil.which('scanimage'):
            self.scan_header = Gtk.Button(icon_name='scanner-symbolic', tooltip_text='Import from Scanner…')
            self.scan_header.connect('clicked', lambda *_: self.scan_dialog())
            header.pack_start(self.scan_header)

        self.zoom_out = Gtk.Button(icon_name='zoom-out-symbolic', tooltip_text='Zoom Out (−)')
        self.zoom_out.connect('clicked', lambda *_: self.view().set_zoom(self.view().current_zoom() / 1.25))
        self.zoom_label = Gtk.Button(label='Fit', tooltip_text='Fit (0)', css_classes=['flat', 'numeric'])
        self.zoom_label.connect('clicked', lambda *_: self.view().set_zoom(None))
        self.zoom_in = Gtk.Button(icon_name='zoom-in-symbolic', tooltip_text='Zoom In (+)')
        self.zoom_in.connect('clicked', lambda *_: self.view().set_zoom(self.view().current_zoom() * 1.25))
        zoom = Gtk.Box(css_classes=['linked'])
        for widget in (self.zoom_out, self.zoom_label, self.zoom_in):
            zoom.append(widget)
        self.rotate_button = Gtk.Button(icon_name='object-rotate-right-symbolic', tooltip_text='Rotate (R)')
        self.rotate_button.connect('clicked', lambda *_: self.image.rotate(True))
        self.info_button = Gtk.ToggleButton(icon_name='help-about-symbolic', tooltip_text='Details (I)')
        self.info_button.bind_property('active', self.inner, 'show-sidebar', BOTH_WAYS)
        self.text_button = Gtk.ToggleButton(icon_name='hoeen-livetext-symbolic',
                                            tooltip_text='Live Text: select and copy the text in the picture (T)')
        self.text_button.connect('toggled', lambda *_: self._live_text())
        self.copy_text_button = Gtk.Button(label='Copy Text', tooltip_text='Copy all the text in the picture',
                                           visible=False)
        self.copy_text_button.connect('clicked', lambda *_: self.copy_text(everything=True))
        self.share_button = Gtk.Button(icon_name='hoeen-airshare-symbolic', tooltip_text='Share with Air Share')
        self.share_button.connect('clicked', lambda *_: self.share())
        self.markup_button = Gtk.Button(icon_name='hoeen-markup-symbolic', tooltip_text='Mark Up (Shift+Ctrl+A)')
        self.markup_button.connect('clicked', lambda *_: self.start_markup())
        self.trash_button = Gtk.Button(icon_name='user-trash-symbolic', tooltip_text='Move to Trash (Delete)')
        self.trash_button.connect('clicked', lambda *_: self.trash())
        self.search_button = Gtk.ToggleButton(icon_name='system-search-symbolic', tooltip_text='Find (Ctrl+F)')
        self.print_button = Gtk.Button(icon_name='printer-symbolic', tooltip_text='Print (Ctrl+P)')
        self.print_button.connect('clicked', lambda *_: self.pdf.document and self.pdf.print_document(self))
        self.install_button = Gtk.Button(label='Install', css_classes=['pill', 'suggested-action'],
                                         valign=Gtk.Align.CENTER, tooltip_text='Install the font for every app')
        self.install_button.connect('clicked', lambda *_: self.install_font())
        for widget in (self.trash_button, self.info_button, self.print_button, self.search_button,
                       self.rotate_button, self.markup_button, self.text_button, self.share_button,
                       self.copy_text_button, zoom,
                       self.install_button):
            header.pack_end(widget)

        self.find = Gtk.SearchEntry(placeholder_text='Find in the document', hexpand=True)
        self.find.connect('search-changed', lambda *_: self._find())
        self.find.connect('activate', lambda *_: self.pdf.next_match(True))
        self.find_count = Gtk.Label(css_classes=['dim-label', 'numeric'])
        find_box = Gtk.Box(spacing=6)
        find_box.append(self.find)
        find_box.append(self.find_count)
        for icon, forward in (('go-up-symbolic', False), ('go-down-symbolic', True)):
            button = Gtk.Button(icon_name=icon)
            button.connect('clicked', lambda _b, f=forward: self.pdf.next_match(f))
            find_box.append(button)
        self.search_bar = Gtk.SearchBar(child=Adw.Clamp(child=find_box, maximum_size=560))
        self.search_bar.connect_entry(self.find)
        self.search_button.bind_property('active', self.search_bar, 'search-mode-enabled', BOTH_WAYS)

        self.toasts = Adw.ToastOverlay(child=self.outer)
        view = Adw.ToolbarView()
        view.add_top_bar(header)
        view.add_top_bar(self.search_bar)
        view.set_content(self.toasts)
        self.set_content(view)

        keys = Gtk.ShortcutController(scope=Gtk.ShortcutScope.MANAGED)
        for trigger, callback in (
                ('<Control>o', self.open_dialog), ('Left', lambda: self.kind == 'image' and self.image.step(-1)),
                ('Right', lambda: self.kind == 'image' and self.image.step(1)),
                ('plus', lambda: self.view() and self.view().set_zoom(self.view().current_zoom() * 1.25)),
                ('equal', lambda: self.view() and self.view().set_zoom(self.view().current_zoom() * 1.25)),
                ('minus', lambda: self.view() and self.view().set_zoom(self.view().current_zoom() / 1.25)),
                ('0', lambda: self.view() and self.view().set_zoom(None)),
                ('1', lambda: self.view() and self.view().set_zoom(1.0)),
                ('r', lambda: self.kind == 'image' and self.image.rotate(True)),
                ('<Shift>r', lambda: self.kind == 'image' and self.image.rotate(False)),
                ('i', lambda: self.kind == 'image' and self.info_button.set_active(not self.info_button.get_active())),
                ('Delete', self.trash), ('<Control>c', self.copy),
                ('<Control><Shift>a', self.start_markup),
                ('t', lambda: self.kind == 'image' and livetext.available() and
                 self.text_button.set_active(not self.text_button.get_active())),
                ('<Control>a', lambda: self.kind == 'image' and self.image.text_layer.select_all()),
                ('<Control>f', lambda: self.kind == 'pdf' and self.search_button.set_active(True)),
                ('<Control>p', lambda: self.kind == 'pdf' and self.pdf.print_document(self)),
                ('Page_Down', lambda: self.kind == 'pdf' and self.pdf.go_to(self.pdf.current_page() + 1)),
                ('Page_Up', lambda: self.kind == 'pdf' and self.pdf.go_to(self.pdf.current_page() - 1))):
            keys.add_shortcut(Gtk.Shortcut(trigger=Gtk.ShortcutTrigger.parse_string(trigger),
                                           action=Gtk.CallbackAction.new(lambda *_a, c=callback: c() or True)))
        self.add_controller(keys)
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect('drop', lambda _t, files, _x, _y: bool(files.get_files()) and self.open_file(files.get_files()[0])
                     or True)
        self.add_controller(drop)
        self.connect('close-request', self._closing)
        self._show_tools()

    def view(self):
        return {'image': self.image, 'pdf': self.pdf}.get(self.kind)

    # ---------- opening ----------

    def open_dialog(self):
        filters = Gio.ListStore(item_type=Gtk.FileFilter)
        both = Gtk.FileFilter(name='Pictures, PDFs and Fonts')
        for mime in IMAGE_TYPES + ['application/pdf'] + list(FONT_TYPES):
            both.add_mime_type(mime)
        filters.append(both)
        dialog = Gtk.FileDialog(title='Open', filters=filters)

        def chosen(dialog, result):
            try:
                self.open_file(dialog.open_finish(result))
            except GLib.Error:
                pass
        dialog.open(self, None, chosen)

    def open_file(self, file, password=None):
        self.file = file
        if is_pdf(file):
            if self.pdf.open(file, password):
                self.kind = 'pdf'
                self.thumbs.fill(self.pdf.document)
                self.stack.set_visible_child_name('pdf')
                self.sidebar_button.set_active(self.pdf.document.get_n_pages() > 1)
                self.update_title()
        elif is_font(file) and file.get_path():
            self.kind = 'font'
            self.stack.set_visible_child_name('font')
            self.sidebar_button.set_active(False)
            self.install_button.set_visible(False)
            self.font.load(file)
        else:
            self.kind = 'image'
            self.stack.set_visible_child_name('image')
            self.image.load(file)
            self.sidebar_button.set_active(False)
        self._show_tools()

    def scan_dialog(self):
        ScanDialog(self).present(self)

    def ask_password(self, file, wrong):
        dialog = Adw.AlertDialog(heading=f'“{file.get_basename()}” is locked',
                                 body='The password was wrong.' if wrong else 'Enter its password to open it.')
        entry = Gtk.PasswordEntry(show_peek_icon=True, activates_default=True)
        dialog.set_extra_child(entry)
        dialog.add_response('cancel', 'Cancel')
        dialog.add_response('open', 'Open')
        dialog.set_default_response('open')
        dialog.set_response_appearance('open', Adw.ResponseAppearance.SUGGESTED)
        dialog.connect('response', lambda _d, r: r == 'open' and self.open_file(file, entry.get_text()))
        dialog.present(self)

    def font_loaded(self, file):
        self.update_title()
        self._show_install(self.font.installed(file))

    def _show_install(self, installed):
        self.install_button.set_visible(self.kind == 'font')
        self.install_button.set_sensitive(not installed)
        self.install_button.set_label('Installed' if installed else 'Install')
        self.install_button.set_css_classes(['pill'] if installed else ['pill', 'suggested-action'])

    def install_font(self):
        if self.kind != 'font' or not self.file:
            return
        file = self.file

        def done():
            self._show_install(True)
            self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(
                f'“{self.font.face[2] or file.get_basename()}” is installed: apps started from now on have it')))
        self.install_button.set_sensitive(False)
        self.font.install(file, done)

    def image_loaded(self, file, texture):
        self.file = file
        self.update_title()
        if self.markup_when_loaded:
            self.markup_when_loaded = False
            GLib.idle_add(lambda: self.start_markup() or False)
        info = file.query_info('standard::size,standard::content-type,time::modified', Gio.FileQueryInfoFlags.NONE,
                               None)
        modified = info.get_modification_date_time()
        rows = [('Name', file.get_basename()), ('Dimensions', f'{texture.get_width()} × {texture.get_height()} pixels'),
                ('Size', GLib.format_size(info.get_size())),
                ('Kind', Gio.content_type_get_description(info.get_content_type() or '')),
                ('Modified', modified.to_local().format('%x %X') if modified else '—'),
                ('Where', file.get_parent().get_path() if file.get_parent() else '')]
        for row in self.info_rows:
            self.info_group.remove(row)
        self.info_rows = []
        for title, value in rows:
            row = Adw.ActionRow(title=title, subtitle=GLib.markup_escape_text(value), subtitle_selectable=True)
            row.add_css_class('property')
            self.info_group.add(row)
            self.info_rows.append(row)

    # ---------- Live Text ----------

    def _live_text(self):
        if not self.text_button.get_active():
            self.image.forget_text()
            return
        if self.image.text_layer.active or self.image.reading:
            return
        self.text_button.set_sensitive(False)
        self.toasts.add_toast(Adw.Toast(title='Reading the text…', timeout=2))

        def read(found):
            # found: True, False (no text), None (Tesseract failed: said already)
            self.text_button.set_sensitive(True)
            if not found:
                if found is False and self.text_button.get_active():
                    self.toasts.add_toast(Adw.Toast(title='No text found in this picture'))
                self.text_button.set_active(False)
            self.copy_text_button.set_visible(self.image.text_layer.active)
        self.image.read_text(read)

    def text_forgotten(self):
        """a new picture (or turned): its text is read anew when asked"""
        if hasattr(self, 'text_button'):
            self.text_button.set_sensitive(True)
            self.text_button.set_active(False)
            self.copy_text_button.set_visible(False)

    def copy_text(self, everything=False):
        layer = self.image.text_layer
        words = layer.words if everything else layer.selected()
        if words:
            Gdk.Display.get_default().get_clipboard().set(livetext.text_of(words))
            self.toasts.add_toast(Adw.Toast(title='Text copied'))

    # ---------- marking up ----------

    def start_markup(self):
        if self.kind != 'image' or not self.image.texture or not self.file:
            return
        self.kind = 'markup'
        self.info_button.set_active(False)
        self.markup.start(self.file, self.image.texture)
        self.stack.set_visible_child_name('markup')
        self._show_tools()
        self.title.set_subtitle('Mark Up')

    def markup_done(self, saved):
        """back from marking up; saved: the file written, None when nothing was"""
        if self.close_after_markup:
            self.destroy()
            return
        self.kind = 'image'
        self.stack.set_visible_child_name('image')
        if saved:
            self.image.load(saved, with_folder=not saved.equal(self.file))
            self.toasts.add_toast(Adw.Toast(title='Saved'))
        self._show_tools()
        self.update_title()

    def _closing(self, _window):
        if self.kind == 'markup' and self.markup.changed:
            self.close_after_markup = True

            def answered(answer):
                if answer == 'discard':
                    self.destroy()
                elif answer == 'cancel':
                    self.close_after_markup = False
            # Save: saved, then markup_done closes the window
            self.markup.ask_to_save(answered)
            return True
        return False

    def update_title(self):
        if not self.file:
            return
        self.title.set_title(self.file.get_basename())
        self.set_title(f'{self.file.get_basename()} — Preview')
        if self.kind == 'image' and len(self.image.files) > 1:
            self.title.set_subtitle(f'{self.image.index + 1} of {len(self.image.files)}')
        elif self.kind == 'pdf':
            self.update_page_label()
        else:
            self.title.set_subtitle('')

    def update_page_label(self):
        if self.kind == 'pdf' and self.pdf.document:
            page = self.pdf.current_page()
            self.title.set_subtitle(f'Page {page + 1} of {self.pdf.document.get_n_pages()}')
            self.thumbs.show_page(page)

    def update_zoom_label(self):
        view = self.view()
        if view:
            self.zoom_label.set_label('Fit' if view.zoom is None else f'{view.current_zoom() * 100:.0f} %')

    def _show_tools(self):
        image, pdf = self.kind == 'image', self.kind == 'pdf'
        for widget in (self.rotate_button, self.info_button, self.trash_button, self.markup_button):
            widget.set_visible(image)
        self.text_button.set_visible(image and livetext.available())
        self.share_button.set_visible(self.kind in ('image', 'pdf') and bool(shutil.which('hoeen-airshare-send')))
        self.copy_text_button.set_visible(image and self.image.text_layer.active)
        # while marking up, only its own toolbar
        for widget in (self.open_header, self.scan_header):
            if widget:
                widget.set_visible(self.kind != 'markup')
        for widget in (self.search_button, self.print_button, self.sidebar_button):
            widget.set_visible(pdf)
        for widget in (self.zoom_out, self.zoom_label, self.zoom_in):
            widget.set_visible(image or pdf)
        if self.kind != 'font':
            self.install_button.set_visible(False)

    def _find(self):
        count = self.pdf.find(self.find.get_text())
        self.find_count.set_label(f'{count} found' if self.find.get_text() else '')
        if count:
            self.pdf.next_match(True)

    def share(self):
        if self.file and self.file.get_path():
            try:
                subprocess.Popen(['hoeen-airshare-send', self.file.get_path()], start_new_session=True)
            except OSError as error:
                self.problem(error.strerror or str(error))

    def copy(self):
        if self.kind == 'markup':
            self.markup.copy()
        elif self.kind == 'image' and self.image.text_layer.selected():
            self.copy_text()
        elif self.kind == 'image' and self.image.texture:
            Gdk.Display.get_default().get_clipboard().set(self.image.texture)
            self.toasts.add_toast(Adw.Toast(title='Copied'))

    def trash(self):
        if self.kind != 'image' or not self.file:
            return
        file = self.file
        try:
            file.trash(None)
        except GLib.Error as error:
            self.problem(error.message)
            return
        files = self.image.files
        self.image.files = [f for f in files if not f.equal(file)]
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(f'“{file.get_basename()}” moved to the trash')))
        if self.image.files:
            self.image.index = min(self.image.index, len(self.image.files) - 1)
            self.image.load(self.image.files[self.image.index], with_folder=False)
        else:
            self.kind = None
            self.stack.set_visible_child_name('empty')
            self._show_tools()

    def problem(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=6))


class PreviewApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN | Gio.ApplicationFlags.NON_UNIQUE)
        self.markup = False
        self.add_main_option('markup', 0, GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             'Open the pictures for marking up (as a screenshot\'s Mark Up does)', None)

    def do_handle_local_options(self, options):
        self.markup = options.contains('markup')
        return -1

    def do_startup(self):
        Adw.Application.do_startup(self)
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, 'style.css'))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        # the mark-up tools' icons (our own: not every icon theme has them)
        Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(os.path.join(HERE, 'icons'))

    def do_activate(self):
        PreviewWindow(self).present()

    def do_open(self, files, _n, _hint):
        # a window per file, as on macOS
        for file in files:
            window = PreviewWindow(self)
            window.markup_when_loaded = self.markup
            window.present()
            window.open_file(file)


def main(argv=None):
    return PreviewApp().run(argv or sys.argv)
