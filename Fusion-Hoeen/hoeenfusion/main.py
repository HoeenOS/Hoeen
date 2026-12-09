"""Fusion Hoeen: push the tiles with the arrow keys (or W A S D, or a swipe with the mouse or a finger); two tiles of
the same number that meet become one with their sum. How far can you go? Boards of 4×4, 5×5 or 6×6, one move back
(Ctrl+Z), the best score of each size kept; the game goes on at the next start.

Kept light: the board is drawn only when something changes; a move slides for a fifth of a second and then nothing
runs until the next key. Drawn by GTK's cairo renderer (unless
GSK_RENDERER says otherwise): a board game needs no graphics card, and leaving it alone saves the memory its driver
takes in every program that uses it."""

import json
import os

import cairo
import gi

os.environ.setdefault('GSK_RENDERER', 'cairo')

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango, PangoCairo  # noqa: E402

from .game import Game  # noqa: E402

APP_ID = 'io.github.rettungsreifen.Fusion'
HERE = os.path.dirname(os.path.abspath(__file__))
SAVED = os.path.join(GLib.get_user_data_dir(), 'hoeen-fusion', 'state.json')
MOVE_MS = 190           # a move: sliding, then the new and the joined tiles grow in
SLIDE_PART = 0.55
# the tiles' colours, the macOS system colours one after the other (light and dark look)
COLORS = [
    ('#8e8e93', '#98989d'), ('#a2845e', '#ac8e68'), ('#007aff', '#0a84ff'), ('#5856d6', '#5e5ce6'),
    ('#af52de', '#bf5af2'), ('#ff2d55', '#ff375f'), ('#ff3b30', '#ff453a'), ('#ff9500', '#ff9f0a'),
    ('#ffcc00', '#ffd60a'), ('#34c759', '#30d158'), ('#00c7be', '#63e6e2'), ('#30b0c7', '#40c8e0'),
    ('#32ade6', '#64d2ff'),
]
DARK_TEXT = {8, 10}     # yellow and mint: dark numbers read better
KEYS = {
    Gdk.KEY_Left: 'left', Gdk.KEY_a: 'left', Gdk.KEY_A: 'left', Gdk.KEY_h: 'left',
    Gdk.KEY_Right: 'right', Gdk.KEY_d: 'right', Gdk.KEY_D: 'right', Gdk.KEY_l: 'right',
    Gdk.KEY_Up: 'up', Gdk.KEY_w: 'up', Gdk.KEY_W: 'up', Gdk.KEY_k: 'up',
    Gdk.KEY_Down: 'down', Gdk.KEY_s: 'down', Gdk.KEY_S: 'down', Gdk.KEY_j: 'down',
}

GERMAN = {
    'Fusion': 'Fusion',
    'New Game': 'Neues Spiel',
    'Undo Move': 'Zug zurücknehmen',
    'Board Size': 'Spielfeldgröße',
    'About Fusion': 'Info zu Fusion',
    'Score': 'Punkte',
    'Best': 'Bestwert',
    'No Moves Left': 'Keine Züge mehr',
    'Your score: {score}. Your best on this board: {best}.':
        'Deine Punkte: {score}. Dein Bestwert auf diesem Spielfeld: {best}.',
    'Take Back': 'Zurücknehmen',
    'New tile: {value}!': 'Neue Kachel: {value}!',
    'New best score!': 'Neuer Bestwert!',
    'Push the tiles; equal numbers become one': 'Schieb die Kacheln; gleiche Zahlen werden eins',
    'Arrow keys, W A S D or a swipe': 'Pfeiltasten, W A S D oder Wischen',
}
_language = os.environ.get('LANGUAGE') or os.environ.get('LC_ALL') or os.environ.get('LC_MESSAGES') \
    or os.environ.get('LANG') or ''


def _(text):
    return GERMAN.get(text, text) if _language.startswith('de') else text


def load():
    try:
        with open(SAVED) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(state):
    os.makedirs(os.path.dirname(SAVED), exist_ok=True)
    with open(SAVED + '.new', 'w') as f:
        json.dump(state, f)
    os.replace(SAVED + '.new', SAVED)


def hex_rgb(text):
    return int(text[1:3], 16) / 255, int(text[3:5], 16) / 255, int(text[5:7], 16) / 255


def rounded(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -1.5708, 0)
    cr.arc(x + w - r, y + h - r, r, 0, 1.5708)
    cr.arc(x + r, y + h - r, r, 1.5708, 3.1416)
    cr.arc(x + r, y + r, r, 3.1416, 4.7124)
    cr.close_path()


class Board(Gtk.DrawingArea):
    def __init__(self, window):
        super().__init__(hexpand=True, vexpand=True)
        self.window = window
        self.progress = 1.0
        self.animation = None
        self.style = Adw.StyleManager.get_default()
        self.style.connect('notify::dark', lambda *_: self.queue_draw())
        self.set_draw_func(self._draw)
        swipe = Gtk.GestureDrag()
        swipe.connect('drag-end', self._swiped)
        self.add_controller(swipe)

    def moved(self):
        """show the last move: slide, then grow in"""
        if self.animation is not None:
            self.animation.skip()
        if not self.get_mapped():
            self.progress = 1.0
            self.queue_draw()
            return
        target = Adw.CallbackAnimationTarget.new(self._step)
        self.animation = Adw.TimedAnimation.new(self, 0.0, 1.0, MOVE_MS, target)
        self.animation.set_easing(Adw.Easing.LINEAR)
        self.animation.connect('done', self._done)
        self.progress = 0.0
        self.animation.play()

    def _step(self, value):
        self.progress = value
        self.queue_draw()

    def _done(self, _animation):
        self.animation = None
        self.progress = 1.0
        self.queue_draw()

    def _swiped(self, _gesture, dx, dy):
        if max(abs(dx), abs(dy)) < 30:
            return
        if abs(dx) > abs(dy):
            self.window.push('right' if dx > 0 else 'left')
        else:
            self.window.push('down' if dy > 0 else 'up')

    def _draw(self, _area, cr, width, height):
        game = self.window.game
        n = game.size
        dark = self.style.get_dark()
        side = min(width, height)
        x0, y0 = (width - side) / 2, (height - side) / 2
        gap = side * (0.028 if n == 4 else 0.022)
        cell = (side - gap * (n + 1)) / n
        radius = cell * 0.17
        ink = (1, 1, 1) if dark else (0, 0, 0)
        # the board and its empty squares
        cr.set_source_rgba(*ink, 0.07)
        rounded(cr, x0, y0, side, side, radius + gap)
        cr.fill()
        cr.set_source_rgba(*ink, 0.06)
        for r in range(n):
            for c in range(n):
                rounded(cr, x0 + gap + c * (cell + gap), y0 + gap + r * (cell + gap), cell, cell, radius)
                cr.fill()

        slide = min(1.0, self.progress / SLIDE_PART)
        slide = 1 - (1 - slide) ** 3                       # eases out
        grow = max(0.0, (self.progress - SLIDE_PART) / (1 - SLIDE_PART))
        layout = PangoCairo.create_layout(cr)

        def place(row, col):
            return x0 + gap + col * (cell + gap), y0 + gap + row * (cell + gap)

        # the tiles going into others slide below them, then are gone
        tiles = ([(t, t.value) for t in game.vanished] if self.progress < 1 else []) + \
                [(t, t.value // 2 if t.merged and self.progress < SLIDE_PART else t.value) for t in game.tiles]
        for tile, value in tiles:
            if tile.new and self.progress < SLIDE_PART:
                continue                                    # comes after the others slid
            (x1, y1), (x2, y2) = place(*tile.before), place(tile.row, tile.col)
            x, y = x1 + (x2 - x1) * slide, y1 + (y2 - y1) * slide
            scale = 1.0
            if tile.new and self.progress < 1:
                scale = 0.3 + 0.7 * grow
            elif tile.merged and self.progress >= SLIDE_PART and self.progress < 1:
                scale = 1 + 0.12 * (1 - abs(grow * 2 - 1))   # a little pop
            self._tile(cr, layout, value, x, y, cell, radius, scale, dark)

    def _tile(self, cr, layout, value, x, y, cell, radius, scale, dark):
        exponent = max(1, value.bit_length() - 1)
        index = (exponent - 1) % len(COLORS)
        color = hex_rgb(COLORS[index][1 if dark else 0])
        size = cell * scale
        x += (cell - size) / 2
        y += (cell - size) / 2
        cr.set_source_rgb(*color)
        rounded(cr, x, y, size, size, radius * scale)
        cr.fill_preserve()
        # a glass shine from the top, as the dock's glass
        shine = cairo.LinearGradient(0, y, 0, y + size)
        shine.add_color_stop_rgba(0, 1, 1, 1, 0.28)
        shine.add_color_stop_rgba(0.5, 1, 1, 1, 0.06)
        shine.add_color_stop_rgba(1, 1, 1, 1, 0)
        cr.set_source(shine)
        cr.fill()
        if exponent > len(COLORS):                         # past the last colour: a ring shows it went round
            cr.set_source_rgba(1, 1, 1, 0.55)
            cr.set_line_width(max(1.5, size * 0.03))
            rounded(cr, x + size * 0.06, y + size * 0.06, size * 0.88, size * 0.88, radius * scale * 0.8)
            cr.stroke()
        text = str(value)
        font = Pango.FontDescription.from_string('Inter Display Bold')
        font.set_absolute_size(size * (0.46, 0.46, 0.4, 0.32, 0.26, 0.22, 0.19)[min(len(text), 7) - 1] * Pango.SCALE)
        layout.set_font_description(font)
        layout.set_text(text, -1)
        _ink, logical = layout.get_pixel_extents()
        cr.set_source_rgba(*((0.11, 0.11, 0.12, 0.92) if index in DARK_TEXT else (1, 1, 1, 1)))
        cr.move_to(x + (size - logical.width) / 2, y + (size - logical.height) / 2)
        PangoCairo.show_layout(cr, layout)


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=_('Fusion'), default_width=560, default_height=680,
                         width_request=320, height_request=420)
        self.saved = load()
        self.best = self.saved.get('best', {})            # board size → best score
        size = self.saved.get('size', 4)
        self.game = Game(size, self.saved.get('game') if self.saved.get('game', {}).get('size') == size else None)
        self.told = self.game.highest()
        self.beaten = False

        self.board = Board(self)
        self.score = Gtk.Label(css_classes=['fusion-number'])
        self.best_label = Gtk.Label(css_classes=['fusion-number'])
        scores = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER, margin_top=4)
        for title, label in ((_('Score'), self.score), (_('Best'), self.best_label)):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=['fusion-score'])
            box.append(Gtk.Label(label=title, css_classes=['caption-heading', 'dim-label']))
            box.append(label)
            scores.append(box)
        hint = Gtk.Label(label=_('Arrow keys, W A S D or a swipe'), css_classes=['caption', 'dim-label'],
                         margin_bottom=14, margin_top=8)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_start=18, margin_end=18,
                          margin_top=6)
        content.append(scores)
        content.append(self.board)
        content.append(hint)

        header = Adw.HeaderBar()
        new = Gtk.Button(icon_name='view-refresh-symbolic', tooltip_text=_('New Game'), action_name='win.new-game')
        undo = Gtk.Button(icon_name='edit-undo-symbolic', tooltip_text=_('Undo Move'), action_name='win.undo')
        header.pack_start(new)
        header.pack_start(undo)
        menu = Gio.Menu()
        sizes = Gio.Menu()
        for n in (4, 5, 6):
            sizes.append(f'{n} × {n}', f'win.size({n})')
        menu.append_section(_('Board Size'), sizes)
        about = Gio.Menu()
        about.append(_('About Fusion'), 'win.about')
        menu.append_section(None, about)
        header.pack_end(Gtk.MenuButton(icon_name='open-menu-symbolic', menu_model=menu))
        view = Adw.ToolbarView(content=content)
        view.add_top_bar(header)
        self.toasts = Adw.ToastOverlay(child=view)
        self.set_content(self.toasts)

        for name, callback in (('new-game', self.new_game), ('undo', self.undo), ('about', self.about)):
            action = Gio.SimpleAction.new(name, None)
            action.connect('activate', lambda _a, _p, c=callback: c())
            self.add_action(action)
        size_action = Gio.SimpleAction.new_stateful('size', GLib.VariantType('i'), GLib.Variant('i', size))
        size_action.connect('change-state', self._size_changed)
        self.add_action(size_action)
        app.set_accels_for_action('win.new-game', ['<Control>n'])
        app.set_accels_for_action('win.undo', ['<Control>z', 'BackSpace'])

        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', self._key)
        self.add_controller(keys)
        self.connect('close-request', lambda *_: self.store() or False)
        self.refresh()

    # ---------- playing ----------

    def _key(self, _controller, keyval, _code, state):
        if state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
            return False
        direction = KEYS.get(keyval)
        if direction is None:
            return False
        self.push(direction)
        return True

    def push(self, direction):
        if not self.game.move(direction):
            return
        best = self.best.get(str(self.game.size), 0)
        if self.game.score > best:
            # said once a game, when it passes the best of the games before
            if best and not self.beaten:
                self.toasts.add_toast(Adw.Toast(title=_('New best score!'), timeout=2))
            self.beaten = True
            self.best[str(self.game.size)] = self.game.score
        highest = self.game.highest()
        if highest > self.told:
            self.told = highest
            if highest >= 256:
                self.toasts.add_toast(Adw.Toast(title=_('New tile: {value}!').format(value=highest), timeout=2))
        self.board.moved()
        self.refresh()
        self.store()
        if not self.game.can_move():
            GLib.timeout_add(MOVE_MS + 300, self._over)

    def _over(self):
        dialog = Adw.AlertDialog(heading=_('No Moves Left'),
                                 body=_('Your score: {score}. Your best on this board: {best}.').format(
                                     score=self.game.score, best=self.best.get(str(self.game.size), 0)))
        dialog.add_response('undo', _('Take Back'))
        dialog.add_response('new', _('New Game'))
        dialog.set_default_response('new')
        dialog.set_response_appearance('new', Adw.ResponseAppearance.SUGGESTED)
        dialog.connect('response', lambda _d, r: self.undo() if r == 'undo' else self.new_game())
        dialog.present(self)
        return GLib.SOURCE_REMOVE

    def undo(self):
        if self.game.undo():
            self.told = self.game.highest()
            self.board.progress = 1.0
            self.board.queue_draw()
            self.refresh()
            self.store()

    def new_game(self, size=None):
        self.game = Game(size or self.game.size)
        self.told = self.game.highest()
        self.beaten = False
        self.board.moved()
        self.refresh()
        self.store()

    def _size_changed(self, action, value):
        action.set_state(value)
        if value.get_int32() != self.game.size:
            self.new_game(value.get_int32())

    def refresh(self):
        self.score.set_label(f'{self.game.score:,}'.replace(',', '.' if _language.startswith('de') else ','))
        best = self.best.get(str(self.game.size), 0)
        self.best_label.set_label(f'{best:,}'.replace(',', '.' if _language.startswith('de') else ','))
        self.lookup_action('undo').set_enabled(bool(self.game.previous))

    def store(self):
        try:
            save({'size': self.game.size, 'game': self.game.state(), 'best': self.best})
        except OSError:
            pass

    def about(self):
        dialog = Adw.AboutDialog(application_name=_('Fusion'), application_icon=APP_ID, version='1.0',
                                 comments=_('Push the tiles; equal numbers become one'),
                                 license_type=Gtk.License.GPL_3_0, developer_name='Hoeen')
        dialog.present(self)


class FusionApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_startup(self):
        Adw.Application.do_startup(self)
        GLib.set_application_name(_('Fusion'))
        Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(os.path.join(HERE, 'icons'))
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, 'style.css'))
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

    def do_activate(self):
        window = self.get_active_window() or Window(self)
        window.present()


def main(argv):
    return FusionApp().run(argv)
