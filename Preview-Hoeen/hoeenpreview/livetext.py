"""Live Text: the text in a picture, read when asked (Tesseract), to be selected and copied like text.

Tesseract reads the picture as it is shown (rotated too) in the languages of the system and English, in the
background; nothing runs before Live Text is switched on, and the words are forgotten with the next picture.
"""

import os
import shutil
import tempfile

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

# the system's languages as Tesseract names them
TESSERACT_NAMES = {'de': 'deu', 'en': 'eng', 'fr': 'fra', 'es': 'spa', 'it': 'ita', 'nl': 'nld', 'pl': 'pol',
                   'pt': 'por', 'tr': 'tur', 'ru': 'rus', 'uk': 'ukr', 'cs': 'ces', 'da': 'dan', 'sv': 'swe',
                   'nb': 'nor', 'fi': 'fin', 'hu': 'hun', 'el': 'ell', 'ja': 'jpn', 'zh': 'chi_sim', 'ko': 'kor'}
_installed = None


def available():
    return shutil.which('tesseract') is not None


def languages():
    """'deu+eng': the system's languages Tesseract has, English last"""
    global _installed
    if _installed is None:
        try:
            ok, out, _err, _status = GLib.spawn_command_line_sync('tesseract --list-langs')
            _installed = set(out.decode().split()[1:]) if ok else set()
        except GLib.Error:
            _installed = set()
    wanted = []
    for name in GLib.get_language_names():
        code = TESSERACT_NAMES.get(name.split('_')[0].split('.')[0])
        if code and code in _installed and code not in wanted:
            wanted.append(code)
    if 'eng' in _installed and 'eng' not in wanted:
        wanted.append('eng')
    return '+'.join(wanted) or 'eng'


class Word:
    __slots__ = ('text', 'x', 'y', 'w', 'h', 'line', 'paragraph')

    def __init__(self, text, x, y, w, h, line, paragraph):
        self.text, self.x, self.y, self.w, self.h = text, x, y, w, h
        self.line, self.paragraph = line, paragraph


def parse_tsv(tsv):
    """Tesseract's TSV: the words (level 5) in reading order, with their line and paragraph"""
    words = []
    for row in tsv.splitlines()[1:]:
        fields = row.split('\t')
        if len(fields) < 12 or fields[0] != '5':
            continue
        text = fields[11].strip()
        try:
            confidence = float(fields[10])
        except ValueError:
            continue
        if not text or confidence < 0:
            continue
        block, paragraph, line = fields[2], fields[3], fields[4]
        x, y, w, h = (int(value) for value in fields[6:10])
        words.append(Word(text, x, y, w, h, (block, paragraph, line), (block, paragraph)))
    return words


def text_of(words):
    """the words as text: a space within a line, a line break between lines, an empty line between paragraphs"""
    out = []
    for index, word in enumerate(words):
        if index:
            previous = words[index - 1]
            if word.paragraph != previous.paragraph:
                out.append('\n\n')
            elif word.line != previous.line:
                out.append('\n')
            else:
                out.append(' ')
        out.append(word.text)
    return ''.join(out)


def recognize(texture, done):
    """done(words) or done(None, message), in the main loop"""
    folder = GLib.get_user_runtime_dir() or None
    handle, path = tempfile.mkstemp(prefix='hoeen-preview-', suffix='.png', dir=folder)
    os.close(handle)
    try:
        texture.save_to_png(path)
        process = Gio.Subprocess.new(['tesseract', path, 'stdout', '-l', languages(), 'tsv'],
                                     Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE)
    except GLib.Error as error:
        os.unlink(path)
        done(None, error.message)
        return None

    def finished(process, result):
        try:
            _ok, out, err = process.communicate_utf8_finish(result)
        except GLib.Error as error:
            out, err = None, error.message
        finally:
            if os.path.exists(path):
                os.unlink(path)
        if process.get_if_exited() and process.get_exit_status() == 0 and out is not None:
            done(parse_tsv(out))
        else:
            done(None, (err or '').strip().splitlines()[-1] if (err or '').strip() else 'Tesseract failed')
    cancellable = Gio.Cancellable()
    process.communicate_utf8_async(None, cancellable, finished)
    return process


class LiveTextLayer(Gtk.DrawingArea):
    """over the picture: the words found, the selected ones marked; dragging selects in reading order"""

    def __init__(self, view):
        super().__init__(hexpand=True, vexpand=True, can_target=False)
        self.view = view
        self.words = []
        self.start = self.end = None
        self.set_draw_func(self._draw)
        drag = Gtk.GestureDrag()
        drag.connect('drag-begin', self._begin)
        drag.connect('drag-update', self._update)
        self.add_controller(drag)
        self.set_cursor(Gdk.Cursor.new_from_name('text'))

    def show_words(self, words):
        self.words = words or []
        self.start = self.end = None
        self.set_can_target(bool(self.words))
        self.queue_draw()

    def clear(self):
        self.show_words([])

    @property
    def active(self):
        return bool(self.words)

    def _mapping(self):
        texture = self.view.texture
        width, height = self.get_width() or 1, self.get_height() or 1
        scale = min(width / texture.get_width(), height / texture.get_height())
        return scale, (width - texture.get_width() * scale) / 2, (height - texture.get_height() * scale) / 2

    def _word_at(self, x, y):
        """the word under the point, else the nearest (a line's words count more than others)"""
        if not self.words or not self.view.texture:
            return None
        scale, ox, oy = self._mapping()
        px, py = (x - ox) / scale, (y - oy) / scale
        best, best_distance = None, None
        for index, word in enumerate(self.words):
            dx = max(word.x - px, 0, px - (word.x + word.w))
            dy = max(word.y - py, 0, py - (word.y + word.h))
            distance = dx + dy * 4
            if best_distance is None or distance < best_distance:
                best, best_distance = index, distance
        return best

    def selected(self):
        if self.start is None or self.end is None:
            return []
        first, last = sorted((self.start, self.end))
        return self.words[first:last + 1]

    def select_all(self):
        if self.words:
            self.start, self.end = 0, len(self.words) - 1
            self.queue_draw()

    def _begin(self, _gesture, x, y):
        self.start = self.end = self._word_at(x, y)
        self._origin = (x, y)
        self.queue_draw()

    def _update(self, _gesture, dx, dy):
        self.end = self._word_at(self._origin[0] + dx, self._origin[1] + dy)
        self.queue_draw()

    def _draw(self, _area, cr, _width, _height):
        if not self.words or not self.view.texture:
            return
        scale, ox, oy = self._mapping()
        accent = Adw.StyleManager.get_default().get_accent_color_rgba()
        chosen = set(id(word) for word in self.selected())
        # every word faintly (what can be selected), the selected ones clearly, a line's neighbours joined
        for selected_pass in (False, True):
            alpha = 0.35 if selected_pass else 0.08
            cr.set_source_rgba(accent.red, accent.green, accent.blue, alpha)
            previous = None
            for word in self.words:
                if selected_pass and id(word) not in chosen:
                    previous = None
                    continue
                x, y = ox + word.x * scale, oy + word.y * scale
                w, h = word.w * scale, word.h * scale
                pad = max(1.5, h * 0.12)
                if previous is not None and previous.line == word.line:
                    # the gap between two words of a line belongs to the selection
                    gap_x = ox + (previous.x + previous.w) * scale
                    cr.rectangle(gap_x, y - pad, x - gap_x, h + 2 * pad)
                cr.rectangle(x - pad, y - pad, w + 2 * pad, h + 2 * pad)
                previous = word
            cr.fill()
