"""Chess Hoeen: chess against the computer (Stockfish, at an Elo strength from 400 to its full strength) or against
someone at the same computer, with or without a clock (bullet, blitz, rapid, classical), in the MacTahoe look.

It opens on a start menu: opponent, colour, strength, time. Pieces move by a click on them and on where they go, or by
dragging; the moves a piece has are marked. Undo (Ctrl+Z), a hint (Ctrl+H), resigning; the moves written down beside
the board; each side's clock and what it has taken above and below the board. After the game (or during it) the
analysis: Stockfish looks at every position, each move gets its kind (brilliant, great, best, excellent, good,
inaccuracy, mistake, missed chance, blunder; review.py), each side its accuracy; the moves can be gone through with
the evaluation bar, the better move as an arrow and the course of the game as a curve. The game is kept and goes on
at the next start.

Kept light: the board is drawn only when something changes (a move slides for a moment), the pieces are drawn once
per size, a clock wakes only when the time it shows changes (each second; each tenth in the last 20 seconds), and
Stockfish runs only while the computer plays or a game is analysed (engine.py). Drawn by GTK's cairo renderer (unless
GSK_RENDERER says otherwise): a board game needs no graphics card, and leaving it alone saves the memory its driver
takes in every program that uses it."""

import json
import math
import os
import random

import cairo
import gi

os.environ.setdefault('GSK_RENDERER', 'cairo')

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('GdkPixbuf', '2.0')
gi.require_version('Graphene', '1.0')
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, GObject, Graphene, Gtk, Pango, PangoCairo  # noqa: E402

from . import engine, history, review, rules, sounds  # noqa: E402

APP_ID = 'io.github.rettungsreifen.Chess'
HERE = os.path.dirname(os.path.abspath(__file__))
SAVED = os.path.join(GLib.get_user_data_dir(), 'hoeen-chess', 'game.json')
SETTINGS = os.path.join(GLib.get_user_config_dir(), 'hoeen-chess', 'settings.json')
THINK_AT_LEAST = 0.45      # seconds before the computer's move shows (an instant answer feels odd)
SLIDE_MS = 160
LOW_MS = 20000             # below this a clock shows tenths and turns red
# the start menu's time controls: minutes, increment in seconds, the kind
CLOCKS = [(1, 0, 'Bullet'), (2, 1, 'Bullet'), (3, 0, 'Blitz'), (3, 2, 'Blitz'), (5, 0, 'Blitz'), (10, 0, 'Rapid'),
          (15, 10, 'Rapid'), (30, 0, 'Classical'), (0, 0, 'No Clock')]
NO_CLOCK = len(CLOCKS) - 1
START_PIECES = {'Q': 1, 'R': 2, 'B': 2, 'N': 2, 'P': 8}
# the kinds of moves in the analysis: sign, colour, colour of the sign (macOS' system colours)
MARKS = {
    'brilliant': ('!!', '#32ade6', '#ffffff'),
    'great': ('!', '#0a84ff', '#ffffff'),
    'best': ('★', '#28b446', '#ffffff'),
    'excellent': ('✓', '#5fbf5f', '#ffffff'),
    'good': ('✓', '#8fa58c', '#ffffff'),
    'forced': ('→', '#8e8e93', '#ffffff'),
    'inaccuracy': ('?!', '#ffcc00', '#3a2c00'),
    'mistake': ('?', '#ff9500', '#ffffff'),
    'miss': ('✗', '#ff2d55', '#ffffff'),
    'blunder': ('??', '#ff3b30', '#ffffff'),
}
# the boards: name, light and dark squares, and for the dark style its own pair where it has one
BOARDS = {
    'slate': ('Slate', ('#eef1f4', '#9fb0c2'), ('#c5ccd5', '#6f8196')),
    'wood': ('Wood', ('#efd9b6', '#b78a64'), None),
    'green': ('Green', ('#ecedd4', '#789a5a'), None),
    'ocean': ('Ocean', ('#e2eff4', '#5a95ad'), None),
    'graphite': ('Graphite', ('#d9dbde', '#7a8089'), None),
    'lavender': ('Lavender', ('#ede7f6', '#9f8cc8'), None),
    'coral': ('Coral', ('#f7e9de', '#d58d72'), None),
}
# the piece sets, a folder each in pieces/ (their authors and licenses: pieces/LICENSES.md)
PIECE_SETS = {'cburnett': 'Classic', 'merida': 'Tournament', 'chessnut': 'Modern', 'celtic': 'Celtic',
              'spatial': 'Spatial', 'fantasy': 'Fantasy', 'rhosgfx': 'Warm', 'kiwen-suwi': 'Playful',
              'ice': 'Ice'}
LOOK = {'board': 'slate', 'pieces': 'cburnett', 'sound': True}      # as chosen in the preferences
LISTED = ('brilliant', 'great', 'inaccuracy', 'mistake', 'miss', 'blunder')   # signed in the list of moves
KIND_NAMES = {'brilliant': 'Brilliant', 'great': 'Great Move', 'best': 'Best Move', 'excellent': 'Excellent',
              'good': 'Good', 'forced': 'Only Move', 'inaccuracy': 'Inaccuracy', 'mistake': 'Mistake',
              'miss': 'Missed Chance', 'blunder': 'Blunder'}
COMMENTS = {
    'brilliant': '{move} is brilliant: it gives up material, and it is the best move.',
    'great': '{move} is a great move: the one good move here.',
    'best': '{move} is the best move.',
    'excellent': '{move} is excellent, nearly as good as {best}.',
    'good': '{move} is good. {best} was better.',
    'forced': '{move} was the only move.',
    'inaccuracy': '{move} is an inaccuracy. {best} was better.',
    'mistake': '{move} is a mistake. {best} was better.',
    'miss': '{move} misses a chance. {best} was better.',
    'blunder': '{move} is a blunder. {best} was better.',
}

GERMAN = {
    'Chess': 'Schach',
    'New Game': 'Neues Spiel',
    'Undo Move': 'Zug zurücknehmen',
    'Hint': 'Tipp',
    'Flip Board': 'Brett drehen',
    'About Chess': 'Info zu Schach',
    'Opponent': 'Gegner',
    'Computer': 'Computer',
    'Two Players': 'Zu zweit',
    'You Play': 'Du spielst',
    'White': 'Weiß',
    'Black': 'Schwarz',
    'Random': 'Zufällig',
    'You': 'Du',
    'Strength': 'Spielstärke',
    'Time Control': 'Bedenkzeit',
    'Bullet': 'Bullet',
    'Blitz': 'Blitz',
    'Rapid': 'Schnellschach',
    'Classical': 'Klassisch',
    'No Clock': 'Ohne Uhr',
    'Play': 'Spielen',
    'Continue Game': 'Weiterspielen',
    'Newcomer: knows the rules': 'Einsteiger: kennt die Regeln',
    'Casual player': 'Gelegenheitsspieler',
    'Advanced': 'Fortgeschritten',
    'Club level': 'Vereinsniveau',
    'Expert level': 'Expertenniveau',
    'Master level': 'Meisterniveau',
    'World class': 'Weltklasse',
    'Stockfish at full strength': 'Stockfish in voller Stärke',
    'Your move': 'Du bist am Zug',
    'The computer is thinking…': 'Der Computer denkt nach …',
    'White to move': 'Weiß ist am Zug',
    'Black to move': 'Schwarz ist am Zug',
    'Check!': 'Schach!',
    'Checkmate: You Win': 'Schachmatt: Du gewinnst',
    'Checkmate: The Computer Wins': 'Schachmatt: Der Computer gewinnt',
    'Checkmate: White Wins': 'Schachmatt: Weiß gewinnt',
    'Checkmate: Black Wins': 'Schachmatt: Schwarz gewinnt',
    'Time Is Up: You Win': 'Zeit abgelaufen: Du gewinnst',
    'Time Is Up: The Computer Wins': 'Zeit abgelaufen: Der Computer gewinnt',
    'Time Is Up: White Wins': 'Zeit abgelaufen: Weiß gewinnt',
    'Time Is Up: Black Wins': 'Zeit abgelaufen: Schwarz gewinnt',
    'Time Is Up: Draw': 'Zeit abgelaufen: Remis',
    'You Resigned': 'Du hast aufgegeben',
    'White Resigned': 'Weiß hat aufgegeben',
    'Black Resigned': 'Schwarz hat aufgegeben',
    'Draw': 'Remis',
    'Stalemate: the side to move has no move and is not in check.':
        'Patt: Wer am Zug ist, hat keinen Zug und steht nicht im Schach.',
    'Neither side has enough pieces left to checkmate.': 'Keine Seite hat genug Figuren für ein Matt.',
    'Fifty moves without a pawn moving or a piece taken.':
        'Fünfzig Züge ohne Bauernzug und ohne geschlagene Figur.',
    'The same position for the third time.': 'Dieselbe Stellung zum dritten Mal.',
    'The clock ran out, but the other side has too little left to checkmate.':
        'Die Uhr ist abgelaufen, aber die andere Seite hat zu wenig für ein Matt.',
    'Well played!': 'Gut gespielt!',
    'Try a lower strength, or see in the analysis where the game turned.':
        'Versuch es eine Stufe leichter, oder sieh in der Analyse nach, wo die Partie gekippt ist.',
    'See in the analysis where the game turned.': 'Sieh in der Analyse nach, wo die Partie gekippt ist.',
    'Close': 'Schließen',
    'Analyse Game': 'Partie analysieren',
    'Resign': 'Aufgeben',
    'Resign?': 'Aufgeben?',
    'The game ends, and the other side wins.': 'Die Partie endet, und die andere Seite gewinnt.',
    'Cancel': 'Abbrechen',
    'Moves': 'Züge',
    'Promote to': 'Umwandeln in',
    'The computer opponent needs Stockfish, which is not installed.':
        'Der Computer-Gegner braucht Stockfish, das nicht installiert ist.',
    'The analysis needs Stockfish, which is not installed.': 'Die Analyse braucht Stockfish, das nicht installiert ist.',
    'Stockfish could not be started.': 'Stockfish ließ sich nicht starten.',
    'The analysis stopped.': 'Die Analyse wurde abgebrochen.',
    'Chess against the computer or a friend': 'Schach gegen den Computer oder jemanden neben dir',
    'Looking at the Game': 'Die Partie wird analysiert',
    'Position {done} of {total}': 'Stellung {done} von {total}',
    'Game Analysis': 'Partieanalyse',
    'Accuracy': 'Genauigkeit',
    'Done': 'Fertig',
    'First Move': 'Zum Anfang',
    'Previous Move': 'Zug zurück',
    'Next Move': 'Zug vor',
    'Last Move': 'Zum Ende',
    'The start of the game. Go through the moves with ← and →, or click one.':
        'Der Anfang der Partie. Mit ← und → gehst du durch die Züge, oder klick einen an.',
    'Brilliant': 'Brillant',
    'Great Move': 'Großartig',
    'Best Move': 'Bester Zug',
    'Excellent': 'Ausgezeichnet',
    'Good': 'Gut',
    'Only Move': 'Einziger Zug',
    'Inaccuracy': 'Ungenau',
    'Mistake': 'Fehler',
    'Missed Chance': 'Chance verpasst',
    'Blunder': 'Patzer',
    '{move} is brilliant: it gives up material, and it is the best move.':
        '{move} ist brillant: Er gibt Material her und ist trotzdem der beste Zug.',
    '{move} is a great move: the one good move here.': '{move} ist großartig: der einzige gute Zug hier.',
    '{move} is the best move.': '{move} ist der beste Zug.',
    '{move} is excellent, nearly as good as {best}.': '{move} ist ausgezeichnet, fast so gut wie {best}.',
    '{move} is good. {best} was better.': '{move} ist gut. Besser war {best}.',
    '{move} was the only move.': '{move} war der einzige mögliche Zug.',
    '{move} is an inaccuracy. {best} was better.': '{move} ist ungenau. Besser war {best}.',
    '{move} is a mistake. {best} was better.': '{move} ist ein Fehler. Besser war {best}.',
    '{move} misses a chance. {best} was better.': '{move} verpasst eine Chance. Besser war {best}.',
    '{move} is a blunder. {best} was better.': '{move} ist ein Patzer. Besser war {best}.',
    'Main Menu': 'Hauptmenü',
    'Earlier Games': 'Frühere Partien',
    'Earlier Game': 'Frühere Partie',
    'No Games Yet': 'Noch keine Partien',
    'Games you finish are kept here, to look at again or to analyse.':
        'Beendete Partien werden hier aufbewahrt, zum Nachspielen oder Analysieren.',
    'None yet': 'Noch keine',
    '1 game': '1 Partie',
    '{n} games': '{n} Partien',
    'You ({colour}) against the computer, {elo}': 'Du ({colour}) gegen den Computer, {elo}',
    '1 move': '1 Zug',
    '{n} moves': '{n} Züge',
    'Checkmate': 'Schachmatt',
    'Stalemate': 'Patt',
    'Time': 'Zeit',
    'Resigned': 'Aufgegeben',
    'Not finished': 'Nicht beendet',
    'Delete': 'Löschen',
    'Delete All…': 'Alle löschen …',
    'Delete All Earlier Games?': 'Alle früheren Partien löschen?',
    'They can’t be brought back.': 'Sie lassen sich nicht zurückholen.',
    'Game deleted': 'Partie gelöscht',
    'Undo': 'Rückgängig',
    'Not Analysed Yet': 'Noch nicht analysiert',
    'Stockfish looks at every move and tells how good it was.':
        'Stockfish sieht sich jeden Zug an und sagt, wie gut er war.',
    'Preferences': 'Einstellungen',
    'Board': 'Brett',
    'Pieces': 'Figuren',
    'Sound': 'Ton',
    'Sounds': 'Töne',
    'When a piece moves, at check, when time runs short and at the end of a game':
        'Bei jedem Zug, bei Schach, wenn die Zeit knapp wird und am Ende der Partie',
    'Slate': 'Schiefer',
    'Wood': 'Holz',
    'Green': 'Grün',
    'Ocean': 'Meer',
    'Graphite': 'Graphit',
    'Lavender': 'Lavendel',
    'Coral': 'Koralle',
    'Classic': 'Klassisch',
    'Tournament': 'Turnier',
    'Modern': 'Modern',
    'Celtic': 'Keltisch',
    'Spatial': 'Räumlich',
    'Fantasy': 'Fantasie',
    'Warm': 'Warm',
    'Playful': 'Verspielt',
    'Ice': 'Eis',
}
_language = os.environ.get('LANGUAGE') or os.environ.get('LC_ALL') or os.environ.get('LC_MESSAGES') \
    or os.environ.get('LANG') or ''
GERMAN_ON = _language.startswith('de')
DECIMAL = ',' if GERMAN_ON else '.'


def _(text):
    return GERMAN.get(text, text) if GERMAN_ON else text


def load():
    try:
        with open(SAVED) as f:
            state = json.load(f)
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def save(state):
    os.makedirs(os.path.dirname(SAVED), exist_ok=True)
    with open(SAVED + '.new', 'w') as f:
        json.dump(state, f)
    os.replace(SAVED + '.new', SAVED)


def rgba(text, alpha=1.0):
    color = Gdk.RGBA()
    color.parse(text)
    color.alpha = alpha
    return color


def other(side):
    return 'b' if side == 'w' else 'w'


def elo_words(elo):
    if elo >= engine.ELO_HIGHEST:
        return _('Stockfish at full strength')
    for below, words in ((800, 'Newcomer: knows the rules'), (1200, 'Casual player'), (1600, 'Advanced'),
                         (2000, 'Club level'), (2400, 'Expert level'), (2800, 'Master level')):
        if elo < below:
            return _(words)
    return _('World class')


def elo_text(elo):
    return 'Max' if elo >= engine.ELO_HIGHEST else f'{elo} Elo'


def clock_text(ms):
    ms = max(0, int(ms))
    if ms < LOW_MS:
        tenths = ms // 100
        return f'0:{tenths // 10:02d}{DECIMAL}{tenths % 10}'
    seconds = ms // 1000
    return f'{seconds // 60}:{seconds % 60:02d}'


def clock_name(index):
    minutes, increment, kind = CLOCKS[index]
    return _(kind) if not minutes else f'{_(kind)} {minutes} + {increment}'


def taken(board, side):
    """the pieces `side` has taken (pieces of the other colour, most valuable first) and its lead in material"""
    theirs_upper = side == 'b'
    have = {}
    for piece in board:
        if piece and piece.isupper() == theirs_upper:
            have[piece.upper()] = have.get(piece.upper(), 0) + 1
    pieces = ''
    for kind in 'QRBNP':
        missing = max(0, START_PIECES[kind] - have.get(kind, 0))
        pieces += (kind if theirs_upper else kind.lower()) * missing
    worth = {'w': 0, 'b': 0}
    for piece in board:
        if piece:
            worth['w' if piece.isupper() else 'b'] += review.VALUES[piece.upper()]
    return pieces, worth[side] - worth[other(side)]


def load_settings():
    try:
        with open(SETTINGS) as f:
            stored = json.load(f)
    except (OSError, ValueError):
        stored = {}
    settings = dict(LOOK)
    if isinstance(stored, dict):
        if stored.get('board') in BOARDS:
            settings['board'] = stored['board']
        if stored.get('pieces') in PIECE_SETS:
            settings['pieces'] = stored['pieces']
        if isinstance(stored.get('sound'), bool):
            settings['sound'] = stored['sound']
    return settings


def save_settings(settings):
    try:
        os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
        with open(SETTINGS + '.new', 'w') as f:
            json.dump(settings, f)
        os.replace(SETTINGS + '.new', SETTINGS)
    except OSError:
        pass


def board_colors(name, dark):
    """light squares, dark squares, and the ink of the marks on them"""
    _name, day, night = BOARDS.get(name, BOARDS['slate'])
    if dark and night:
        return rgba(night[0]), rgba(night[1]), rgba('#2b2f36')
    return rgba(day[0]), rgba(day[1]), rgba('#5d6b7a' if night else '#2e3135')


def date_text(iso):
    when = GLib.DateTime.new_from_iso8601(iso, None) if isinstance(iso, str) else None
    return when.to_local().format('%x, %H:%M') if when is not None else ''


def move_sound(position, move):
    """the sound of a move: castling, promoting, giving check, taking, or just moving"""
    piece = position.board[move[0]].upper()
    if piece == 'K' and abs(move[1] - move[0]) == 2:
        return 'castle'
    if move[2]:
        return 'promote'
    if position.play(move).in_check():
        return 'check'
    if position.board[move[1]] or (piece == 'P' and move[1] == position.ep):
        return 'capture'
    return 'move'


def result_badge(result, opponent, side):
    """how a game ended, as written (1–0, ½–½, – unfinished), and whether that was good for the one at the computer"""
    if result is None:
        return '–', 'open'
    winner = result[1]
    if winner is None:
        return '½–½', 'draw'
    text = '1–0' if winner == 'w' else '0–1'
    if opponent != 'computer':
        return text, 'neutral'
    return text, 'won' if winner == side else 'lost'


def ending_words(result):
    if result is None:
        return _('Not finished')
    return {'checkmate': _('Checkmate'), 'stalemate': _('Stalemate'), 'time': _('Time'),
            'resign': _('Resigned')}.get(result[0], _('Draw'))


PICTURES = {}


def picture(piece, size, pieces=None):
    """the piece's picture at that size in a set (the one chosen when none is given; kept: drawn once per size)"""
    pieces = pieces or LOOK['pieces']
    key = (pieces, piece, size)
    if key not in PICTURES:
        if len(PICTURES) > 64:      # sizes or the set changed: the old ones go
            PICTURES.clear()
        name = ('w' if piece.isupper() else 'b') + piece.upper()
        PICTURES[key] = GdkPixbuf.Pixbuf.new_from_file_at_scale(os.path.join(HERE, 'pieces', pieces, name + '.svg'),
                                                                size, size, True)
    return PICTURES[key]


def paint(cr, piece, size, x, y, pieces=None):
    if not piece or size < 4:
        return
    Gdk.cairo_set_source_pixbuf(cr, picture(piece, size, pieces), x, y)
    cr.paint()


def mark_css():
    return ''.join(f'.mark-{kind} {{ background: {color}; color: {ink}; }}\n'
                   for kind, (_sign, color, ink) in MARKS.items())


class Board(Gtk.DrawingArea):
    """the board: squares, pieces, the last move, check, the chosen piece and where it may go; clicks and drags; in the
    analysis an arrow for the better move and the move's kind beside the piece"""

    __gsignals__ = {'move': (GObject.SignalFlags.RUN_FIRST, None, (str,))}

    def __init__(self):
        super().__init__(hexpand=True, vexpand=True, focusable=True)
        self.position = rules.Position.from_fen()
        self.flipped = False
        self.movable = True           # whether the user may move now (not while the computer thinks)
        self.last = None              # (from, to) of the last move
        self.hint = None              # (from, to) of a hint
        self.arrow = None             # (from, to) of the better move, in the analysis
        self.badge = None             # (square, kind) of the move shown, in the analysis
        self.selected = None
        self.targets = {}             # square → moves to it of the selected piece (several when promoting)
        self.drag = None              # (square, x, y) of a piece being dragged
        self.press = None             # (square, x, y, chosen before) where the pointer went down
        self.promotion = None         # the popover asking which piece a pawn becomes
        self.slide = None             # (piece, from, to, progress) while a move slides
        self.animation = None
        self.set_draw_func(self._draw)
        self.style = Adw.StyleManager.get_default()
        for prop in ('dark', 'accent-color-rgba'):
            self.style.connect(f'notify::{prop}', lambda *_: self.queue_draw())

        drag = Gtk.GestureDrag()
        drag.connect('drag-begin', self._drag_begin)
        drag.connect('drag-update', self._drag_update)
        drag.connect('drag-end', self._drag_end)
        self.add_controller(drag)

    # ---------- geometry ----------

    def _geometry(self):
        width, height = self.get_width(), self.get_height()
        size = max(8, min(width, height) // 8 * 8)
        return (width - size) / 2, (height - size) / 2, size / 8

    def _square_at(self, x, y):
        left, top, cell = self._geometry()
        f, r = int((x - left) // cell), int((y - top) // cell)
        if not (0 <= f < 8 and 0 <= r < 8):
            return None
        return (7 - r) * 8 + f if not self.flipped else r * 8 + (7 - f)

    def _corner(self, square):
        left, top, cell = self._geometry()
        f, r = square % 8, square // 8
        if self.flipped:
            f, r = 7 - f, 7 - r
        return left + f * cell, top + (7 - r) * cell

    # ---------- showing ----------

    def show_position(self, position, last=None, slide=None):
        """a new position; slide (piece, from, to) moves that piece there for a moment"""
        self.position = position
        self.last = last
        self.hint = self.arrow = self.badge = None
        if self.promotion is not None:
            self.promotion.popdown()
        self.selected, self.targets = None, {}
        if self.animation is not None:
            self.animation.skip()
        if slide is not None and self.get_mapped():
            self.slide = (*slide, 0.0)
            target = Adw.CallbackAnimationTarget.new(self._slid)
            self.animation = Adw.TimedAnimation.new(self, 0.0, 1.0, SLIDE_MS, target)
            self.animation.set_easing(Adw.Easing.EASE_OUT_CUBIC)
            self.animation.connect('done', self._slide_done)
            self.animation.play()
        else:
            self.slide = None
        self.queue_draw()

    def _slid(self, value):
        if self.slide is not None:
            self.slide = (*self.slide[:3], value)
            self.queue_draw()

    def _slide_done(self, animation):
        if self.animation is animation:
            self.slide = None
            self.animation = None
        self.queue_draw()

    def show_hint(self, move):
        self.hint = move
        self.queue_draw()

    def _colors(self):
        return board_colors(LOOK['board'], self.style.get_dark())

    def _draw(self, _area, cr, _width, _height):
        light, dark, ink = self._colors()
        accent = self.style.get_accent_color_rgba()
        left, top, cell = self._geometry()
        board = self.position.board
        # squares, with the last move and the chosen piece in the accent colour
        for square in range(64):
            x, y = self._corner(square)
            color = light if (square % 8 + square // 8) % 2 else dark
            cr.set_source_rgba(color.red, color.green, color.blue, 1)
            cr.rectangle(x, y, cell, cell)
            cr.fill()
            for marked, alpha in ((self.last, 0.32), (self.hint, 0.55)):
                if marked and square in marked[:2]:
                    cr.set_source_rgba(accent.red, accent.green, accent.blue, alpha)
                    cr.rectangle(x, y, cell, cell)
                    cr.fill()
            if square == self.selected:
                cr.set_source_rgba(accent.red, accent.green, accent.blue, 0.6)
                cr.rectangle(x, y, cell, cell)
                cr.fill()
        # the king in check glows red
        if self.position.in_check():
            x, y = self._corner(self.position.king(self.position.turn))
            glow = cairo.RadialGradient(x + cell / 2, y + cell / 2, 0, x + cell / 2, y + cell / 2, cell * 0.6)
            glow.add_color_stop_rgba(0, 1, 0.23, 0.19, 0.95)
            glow.add_color_stop_rgba(1, 1, 0.23, 0.19, 0)
            cr.set_source(glow)
            cr.rectangle(x, y, cell, cell)
            cr.fill()
        # the letters and numbers at the edge
        layout = PangoCairo.create_layout(cr)
        font = Pango.FontDescription.from_string('Inter Bold')
        font.set_absolute_size(max(6, int(cell * 0.14)) * Pango.SCALE)
        layout.set_font_description(font)
        for column in range(8):
            # the bottom row's files, the left column's ranks, as the board is turned
            bottom = column if not self.flipped else 63 - column
            side = (7 - column) * 8 if not self.flipped else column * 8 + 7
            for text, square, corner in ((rules.FILES[bottom % 8], bottom, 'bottom'),
                                         (str(side // 8 + 1), side, 'top')):
                x, y = self._corner(square)
                color = dark if (square % 8 + square // 8) % 2 else light
                cr.set_source_rgba(color.red, color.green, color.blue, 1)
                layout.set_text(text, -1)
                _ink, logical = layout.get_pixel_extents()
                if corner == 'bottom':
                    cr.move_to(x + cell - logical.width - cell * 0.05, y + cell - logical.height - cell * 0.02)
                else:
                    cr.move_to(x + cell * 0.05, y + cell * 0.02)
                PangoCairo.show_layout(cr, layout)
        # where the chosen piece may go: dots, rings around pieces it may take
        for square in self.targets:
            x, y = self._corner(square)
            cr.set_source_rgba(ink.red, ink.green, ink.blue, 0.28)
            if board[square]:
                cr.set_line_width(cell * 0.08)
                cr.arc(x + cell / 2, y + cell / 2, cell * 0.44, 0, 6.2832)
                cr.stroke()
            else:
                cr.arc(x + cell / 2, y + cell / 2, cell * 0.15, 0, 6.2832)
                cr.fill()
        # the pieces (the dragged and the sliding one last, on top)
        size = int(cell * 0.92)
        moving = {self.drag[0]} if self.drag else set()
        if self.slide:
            moving.add(self.slide[2])
        for square, piece in enumerate(board):
            if piece and square not in moving:
                x, y = self._corner(square)
                paint(cr, piece, size, x + (cell - size) / 2, y + (cell - size) / 2)
        if self.slide:
            piece, start, end, progress = self.slide
            (x1, y1), (x2, y2) = self._corner(start), self._corner(end)
            paint(cr, piece, size, x1 + (x2 - x1) * progress + (cell - size) / 2,
                  y1 + (y2 - y1) * progress + (cell - size) / 2)
        if self.arrow and not self.slide:
            self._draw_arrow(cr, *self.arrow, cell)
        if self.badge and not self.slide:
            self._draw_badge(cr, *self.badge, cell)
        if self.drag:
            square, x, y = self.drag
            paint(cr, board[square], int(cell * 1.05), x - cell * 0.525, y - cell * 0.525)

    def _draw_arrow(self, cr, start, end, cell):
        (x1, y1), (x2, y2) = self._corner(start), self._corner(end)
        x1, y1, x2, y2 = x1 + cell / 2, y1 + cell / 2, x2 + cell / 2, y2 + cell / 2
        length = math.hypot(x2 - x1, y2 - y1)
        shaft, head, wide, begin = cell * 0.17, cell * 0.42, cell * 0.46, cell * 0.22
        cr.save()
        cr.translate(x1, y1)
        cr.rotate(math.atan2(y2 - y1, x2 - x1))
        cr.move_to(begin, -shaft / 2)
        cr.line_to(length - head, -shaft / 2)
        cr.line_to(length - head, -wide / 2)
        cr.line_to(length, 0)
        cr.line_to(length - head, wide / 2)
        cr.line_to(length - head, shaft / 2)
        cr.line_to(begin, shaft / 2)
        cr.close_path()
        cr.set_source_rgba(0.16, 0.71, 0.27, 0.78)
        cr.fill()
        cr.restore()

    def _draw_badge(self, cr, square, kind, cell):
        sign, color, ink = MARKS[kind]
        x, y = self._corner(square)
        radius = max(7, cell * 0.17)
        cx, cy = min(x + cell - radius * 0.55, self.get_width() - radius - 1), max(y + radius * 0.55, radius + 1)
        cr.arc(cx, cy, radius + 1.5, 0, 2 * math.pi)
        cr.set_source_rgba(1, 1, 1, 0.95)
        cr.fill()
        back, fore = rgba(color), rgba(ink)
        cr.arc(cx, cy, radius, 0, 2 * math.pi)
        cr.set_source_rgba(back.red, back.green, back.blue, 1)
        cr.fill()
        layout = PangoCairo.create_layout(cr)
        font = Pango.FontDescription.from_string('Inter Heavy')
        font.set_absolute_size(int(radius * (1.15 if len(sign) == 1 else 0.95)) * Pango.SCALE)
        layout.set_font_description(font)
        layout.set_text(sign, -1)
        _ink, logical = layout.get_pixel_extents()
        cr.set_source_rgba(fore.red, fore.green, fore.blue, 1)
        cr.move_to(cx - logical.width / 2, cy - logical.height / 2)
        PangoCairo.show_layout(cr, layout)

    # ---------- choosing and moving ----------

    def _mine(self, square):
        piece = self.position.board[square] if square is not None else ''
        return bool(piece) and (piece.isupper() == (self.position.turn == 'w'))

    def _select(self, square):
        self.selected = square
        self.targets = {}
        if square is not None:
            for move in self.position.legal_moves():
                if move[0] == square:
                    self.targets.setdefault(move[1], []).append(move)
        self.queue_draw()

    def _drag_begin(self, gesture, x, y):
        self.grab_focus()
        self.press = None
        if not self.movable:
            return
        square = self._square_at(x, y)
        again = square is not None and square == self.selected
        if square not in self.targets and self._mine(square) and not again:
            self._select(square)
        self.press = (square, x, y, again)

    def _drag_update(self, gesture, dx, dy):
        if not self.press:
            return
        square, x, y, _again = self.press
        if square is not None and square == self.selected and (self.drag or abs(dx) + abs(dy) > 6):
            self.drag = (square, x + dx, y + dy)
            self.queue_draw()

    def _drag_end(self, gesture, dx, dy):
        if not self.press:
            return
        square, x, y, again = self.press
        self.press = None
        if self.drag:
            self.drag = None
            target = self._square_at(x + dx, y + dy)
            if target in self.targets and self.movable:
                self._choose(self.targets[target], animate=False)
            else:
                self.queue_draw()
            return
        # a click: onto a square the chosen piece may go; on the chosen piece again or elsewhere lets go of it
        if square in self.targets and self.movable:
            self._choose(self.targets[square], animate=True)
        elif again or not self._mine(square):
            self._select(None)

    def _choose(self, moves, animate):
        if len(moves) == 1:
            self._play(moves[0], animate)
            return
        # a pawn reaching the last rank: which piece it becomes
        box = Gtk.Box(spacing=4, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6)
        popover = Gtk.Popover(child=box, has_arrow=True)
        popover.set_parent(self)
        x, y = self._corner(moves[0][1])
        _left, _top, cell = self._geometry()
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), int(cell), int(cell)
        popover.set_pointing_to(rect)
        white = self.position.turn == 'w'
        for move in sorted(moves, key=lambda m: 'qrbn'.index(m[2])):
            piece = move[2].upper() if white else move[2]
            image = Gtk.DrawingArea(content_width=52, content_height=52)
            image.set_draw_func(lambda _a, cr, w, h, p=piece: paint(cr, p, min(w, h), 0, 0))
            button = Gtk.Button(child=image, css_classes=['flat'], tooltip_text=_('Promote to'))
            button.connect('clicked', lambda _b, m=move: (popover.popdown(), self._play(m, False)))
            box.append(button)

        def closed(popover):
            if self.promotion is popover:
                self.promotion = None
            GLib.idle_add(popover.unparent)
        popover.connect('closed', closed)
        self.promotion = popover
        popover.popup()

    def _play(self, move, animate):
        self.selected, self.targets = None, {}
        self._animate_next = animate
        self.emit('move', self.position.uci(move))


class Taken(Gtk.DrawingArea):
    """the pieces a side has taken, small and grouped, and its lead in material (+2)"""
    SIZE = 18

    def __init__(self):
        super().__init__(content_height=self.SIZE, hexpand=True, valign=Gtk.Align.CENTER)
        self.pieces, self.lead = '', 0
        self.set_draw_func(self._draw)

    def show(self, pieces, lead):
        if (pieces, lead) != (self.pieces, self.lead):
            self.pieces, self.lead = pieces, lead
            self.queue_draw()

    def _draw(self, _area, cr, _width, height):
        size, x, previous = self.SIZE, 0.0, None
        for piece in self.pieces:
            if previous is not None and piece != previous:
                x += size * 0.3
            paint(cr, piece, size, x, (height - size) / 2)
            x += size * 0.5
            previous = piece
        if self.lead > 0:
            layout = self.create_pango_layout(f'+{self.lead}')
            _ink, logical = layout.get_pixel_extents()
            color = self.get_color()
            cr.set_source_rgba(color.red, color.green, color.blue, 0.6)
            cr.move_to(x + (size * 0.6 if self.pieces else 0), (height - logical.height) / 2)
            PangoCairo.show_layout(cr, layout)


class PlayerBar(Gtk.Box):
    """above and below the board: who plays that side, what it has taken, its clock"""

    def __init__(self):
        super().__init__(spacing=8, css_classes=['chess-player'])
        self.name = Gtk.Label(xalign=0, css_classes=['heading'], ellipsize=Pango.EllipsizeMode.END)
        self.detail = Gtk.Label(xalign=0, css_classes=['dim-label', 'caption'])
        self.taken = Taken()
        self.clock = Gtk.Label(css_classes=['chess-clock'], valign=Gtk.Align.CENTER, visible=False)
        for widget in (self.name, self.detail, self.taken, self.clock):
            self.append(widget)

    def show_player(self, name, detail, pieces, lead):
        self.name.set_label(name)
        self.detail.set_label(detail)
        self.detail.set_visible(bool(detail))
        self.taken.show(pieces, lead)

    def show_clock(self, text, running=False, low=False):
        self.clock.set_visible(text is not None)
        if text is None:
            return
        self.clock.set_label(text)
        for name, on in (('running', running), ('low', low)):
            if on:
                self.clock.add_css_class(name)
            else:
                self.clock.remove_css_class(name)


class Gauge(Gtk.DrawingArea):
    """the evaluation bar beside the board in the analysis: White's part from below (from above when turned)"""

    def __init__(self):
        super().__init__(content_width=12, visible=False)
        self.value, self.flipped = 0.5, False
        self.set_draw_func(self._draw)

    def show(self, value, flipped):
        self.value, self.flipped = value, flipped
        self.queue_draw()

    def _draw(self, _area, cr, width, height):
        rounded(cr, 0, 0, width, height, min(5, width / 2))
        cr.clip()
        cr.set_source_rgba(0.24, 0.24, 0.26, 1)
        cr.paint()
        white = height * max(0.0, min(1.0, self.value))
        cr.set_source_rgba(0.96, 0.96, 0.97, 1)
        cr.rectangle(0, 0 if self.flipped else height - white, width, white)
        cr.fill()
        cr.set_source_rgba(0.55, 0.55, 0.58, 0.9)
        cr.rectangle(0, height / 2 - 0.5, width, 1)
        cr.fill()


class Graph(Gtk.DrawingArea):
    """the course of the game in the analysis: White's expected points (light) against Black's (dark) after each move;
    the notable moves as dots, the move shown as a line; a click or drag goes to a move"""

    __gsignals__ = {'chosen': (GObject.SignalFlags.RUN_FIRST, None, (int,))}

    def __init__(self, points, kinds):
        super().__init__(content_height=84, hexpand=True, css_classes=['chess-graph'])
        self.points, self.kinds, self.at = points, kinds, 0
        self.set_draw_func(self._draw)
        drag = Gtk.GestureDrag()
        drag.connect('drag-begin', lambda _g, x, _y: self._choose(x))
        drag.connect('drag-update', lambda g, dx, _dy: self._choose(g.get_start_point()[1] + dx))
        self.add_controller(drag)
        self.set_cursor_from_name('pointer')

    def _choose(self, x):
        plies = len(self.points) - 1
        width = self.get_width()
        if plies > 0 and width > 0:
            at = max(0, min(plies, round(x / width * plies)))
            if at != self.at:
                self.emit('chosen', at)

    def show_at(self, at):
        self.at = at
        self.queue_draw()

    def _draw(self, _area, cr, width, height):
        plies = len(self.points) - 1
        rounded(cr, 0, 0, width, height, 8)
        cr.clip()
        cr.set_source_rgba(0.24, 0.24, 0.26, 1)
        cr.paint()
        if plies < 1:
            return

        def at(i):
            return width * i / plies, height * (1 - self.points[i])
        cr.move_to(0, height)
        for i in range(plies + 1):
            cr.line_to(*at(i))
        cr.line_to(width, height)
        cr.close_path()
        cr.set_source_rgba(0.96, 0.96, 0.97, 1)
        cr.fill()
        cr.set_source_rgba(0.55, 0.55, 0.58, 0.8)
        cr.rectangle(0, height / 2 - 0.5, width, 1)
        cr.fill()
        accent = Adw.StyleManager.get_default().get_accent_color_rgba()
        x, _y = at(self.at)
        cr.set_source_rgba(accent.red, accent.green, accent.blue, 1)
        cr.rectangle(x - 1, 0, 2, height)
        cr.fill()
        for i, kind in enumerate(self.kinds):
            if kind in LISTED:
                color = rgba(MARKS[kind][1])
                x, y = at(i + 1)
                cr.arc(x, min(max(y, 4), height - 4), 3.5, 0, 2 * math.pi)
                cr.set_source_rgba(color.red, color.green, color.blue, 1)
                cr.fill()


def rounded(cr, x, y, width, height, radius):
    cr.new_sub_path()
    cr.arc(x + width - radius, y + radius, radius, -math.pi / 2, 0)
    cr.arc(x + width - radius, y + height - radius, radius, 0, math.pi / 2)
    cr.arc(x + radius, y + height - radius, radius, math.pi / 2, math.pi)
    cr.arc(x + radius, y + radius, radius, math.pi, 3 * math.pi / 2)
    cr.close_path()


class BoardFrame(Gtk.Widget):
    """the board as big as the space allows, square, with a player's bar above and below as wide as it, and in the
    analysis the evaluation bar at its side"""
    GAP = 6

    def __init__(self, top, board, bottom, gauge):
        super().__init__(hexpand=True, vexpand=True)
        self.parts = (top, board, bottom, gauge)
        for part in self.parts:
            part.set_parent(self)

    def do_measure(self, orientation, for_size):
        top, _board, bottom, _gauge = self.parts
        bars = [top.measure(orientation, -1)[0], bottom.measure(orientation, -1)[0]]
        if orientation == Gtk.Orientation.HORIZONTAL:
            least = max(*bars, 160)
        else:
            least = sum(bars) + 160
        return least, least, -1, -1

    def do_size_allocate(self, width, height, baseline):
        top, board, bottom, gauge = self.parts
        top_height = top.measure(Gtk.Orientation.VERTICAL, -1)[1]
        bottom_height = bottom.measure(Gtk.Orientation.VERTICAL, -1)[1]
        bar_width = max(top.measure(Gtk.Orientation.HORIZONTAL, -1)[0],
                        bottom.measure(Gtk.Orientation.HORIZONTAL, -1)[0])
        aside = gauge.measure(Gtk.Orientation.HORIZONTAL, -1)[1] + self.GAP if gauge.get_visible() else 0
        board.measure(Gtk.Orientation.HORIZONTAL, -1)
        size = min(width - 2 * aside, height - top_height - bottom_height)
        size = max(8, int(size) // 8 * 8)
        x = (width - size) // 2
        y = max(0, (height - size - top_height - bottom_height) // 2)
        span = max(size, bar_width)
        bar_x = (width - span) // 2
        place(top, bar_x, y, span, top_height)
        place(board, x, y + top_height, size, size)
        place(bottom, bar_x, y + top_height + size, span, bottom_height)
        if gauge.get_visible():
            place(gauge, x - aside, y + top_height, aside - self.GAP, size)


def place(widget, x, y, width, height):
    rect = Gdk.Rectangle()
    rect.x, rect.y, rect.width, rect.height = int(x), int(y), int(width), int(height)
    widget.size_allocate(rect, -1)


class Shown:
    """the game in the analysis: the one being played, or one from the earlier games (its record)"""

    def __init__(self, game, results, opponent, side, elo, over, live, record=None):
        self.game, self.results, self.over = game, results, over
        self.opponent, self.side, self.elo = opponent, side, elo
        self.live, self.record = live, record

    def result(self):
        return self.over or self.game.result()


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=_('Chess'), default_width=940, default_height=720,
                         width_request=360, height_request=480)
        self.engine = engine.Engine()
        self.analysis = None
        LOOK.update(load_settings())
        self.sounds = sounds.Sounds()
        self.sounds.on = LOOK['sound']
        self.previews = []
        state = load()
        self.opponent = state.get('opponent') if state.get('opponent') in ('computer', 'human') else \
            ('computer' if self.engine.available else 'human')
        if 'elo' in state:
            self.elo = int(state['elo'])
        elif 'level' in state:
            self.elo = engine.LEVEL_ELO[min(max(int(state['level']), 0), len(engine.LEVEL_ELO) - 1)]
        else:
            self.elo = engine.ELO_DEFAULT
        self.elo = min(max(self.elo // 100 * 100, engine.ELO_LOWEST), engine.ELO_HIGHEST)
        self.side = state.get('side') if state.get('side') in ('w', 'b') else 'w'
        self.side_choice = state.get('side_choice') if state.get('side_choice') in ('w', 'b', 'random') else \
            self.side
        self.clock_choice = state.get('clock_choice') if state.get('clock_choice') in range(len(CLOCKS)) else \
            NO_CLOCK
        clock = state.get('clock')
        self.clock = clock if isinstance(clock, dict) and all(k in clock for k in ('w', 'b', 'inc')) else None
        over = state.get('over')
        self.over = tuple(over) if isinstance(over, list) and len(over) == 2 else None
        self.game = rules.Game(state.get('start', rules.START), state.get('moves', []))
        results = state.get('analysis')
        self.results = results if isinstance(results, list) and len(results) == len(self.game.moves) + 1 else None
        self.game_id = state.get('id') or history.new_id()          # its entry among the earlier games
        self.game_date = state.get('date') or GLib.DateTime.new_now_local().format_iso8601()
        self.shown = None             # the game in the analysis (Shown)
        self.warned = set()           # the sides told their time runs short
        self.history_rows = []
        self.thinking = False
        self.finished = False
        self.asked_at = 0
        self.flip_override = None
        self.page = None
        self.reviewing = False
        self.review = None
        self.review_at = 0
        self.review_buttons = []
        self.clock_on = None          # the side whose clock runs
        self.clock_since = 0          # since when (monotonic µs)
        self.clock_timer = 0

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(self._build_menu(), 'menu')
        self.stack.add_named(self._build_game(), 'game')
        self.stack.add_named(self._build_analysing(), 'analysing')
        self.stack.add_named(self._build_history(), 'history')

        header = Adw.HeaderBar()
        self.title = Adw.WindowTitle(title=_('Chess'))
        header.set_title_widget(self.title)
        self.home_button = Gtk.Button(icon_name='go-home-symbolic', tooltip_text=_('Main Menu'),
                                      action_name='win.home')
        self.undo_button = Gtk.Button(icon_name='edit-undo-symbolic', tooltip_text=_('Undo Move'),
                                      action_name='win.undo')
        self.hint_button = Gtk.Button(icon_name='hoeen-chess-hint-symbolic', tooltip_text=_('Hint'),
                                      action_name='win.hint')
        for button in (self.home_button, self.undo_button, self.hint_button):
            header.pack_start(button)
        menu = Gio.Menu()
        board_section = Gio.Menu()
        board_section.append(_('Flip Board'), 'win.flip')
        game_section = Gio.Menu()
        game_section.append(_('Analyse Game'), 'win.analyse')
        game_section.append(_('Resign'), 'win.resign')
        about_section = Gio.Menu()
        about_section.append(_('Earlier Games'), 'win.history')
        about_section.append(_('Preferences'), 'win.preferences')
        about_section.append(_('About Chess'), 'win.about')
        for section in (board_section, game_section, about_section):
            menu.append_section(None, section)
        header.pack_end(Gtk.MenuButton(icon_name='open-menu-symbolic', menu_model=menu, primary=True))
        self.done_button = Gtk.Button(label=_('Done'), css_classes=['suggested-action'], action_name='win.done',
                                      visible=False)
        header.pack_end(self.done_button)
        view = Adw.ToolbarView(content=self.stack)
        view.add_top_bar(header)
        self.toasts = Adw.ToastOverlay(child=view)
        self.set_content(self.toasts)

        breakpoint = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 680sp'))
        breakpoint.add_setter(self.side_panel, 'visible', False)
        self.add_breakpoint(breakpoint)

        for name, callback in (('home', self.go_home), ('history', self.show_history),
                               ('preferences', self.show_preferences), ('undo', self.undo),
                               ('hint', self.hint), ('flip', self.flip), ('resign', self.ask_resign),
                               ('analyse', self.analyse), ('about', self.about), ('done', self.leave_review),
                               ('first', lambda: self.review_go(0)),
                               ('previous', lambda: self.review_go(self.review_at - 1)),
                               ('next', lambda: self.review_go(self.review_at + 1)),
                               ('last', lambda: self.review_go(len(self.shown.game.moves)) if self.shown else None)):
            action = Gio.SimpleAction.new(name, None)
            action.connect('activate', lambda _a, _p, c=callback: c())
            self.add_action(action)
        for name, keys in (('home', ['<Control>n']), ('preferences', ['<Control>comma']), ('undo', ['<Control>z']),
                           ('hint', ['<Control>h']),
                           ('first', ['Home']), ('previous', ['Left']), ('next', ['Right']), ('last', ['End']),
                           ('done', ['Escape'])):
            app.set_accels_for_action('win.' + name, keys)
        self.connect('close-request', self._closing)
        self.show_page('menu')

    # ---------- building ----------

    def _build_menu(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=12, margin_bottom=12,
                      margin_start=18, margin_end=18)
        box.append(Gtk.Image(icon_name='gnome-chess', pixel_size=64))

        group = Adw.PreferencesGroup()
        self.opponent_toggles = Adw.ToggleGroup(valign=Gtk.Align.CENTER)
        for name, label in (('computer', _('Computer')), ('human', _('Two Players'))):
            self.opponent_toggles.add(Adw.Toggle(name=name, label=label))
        self.opponent_row = Adw.ActionRow(title=_('Opponent'))
        self.opponent_row.add_suffix(self.opponent_toggles)
        self.side_toggles = Adw.ToggleGroup(valign=Gtk.Align.CENTER)
        for name, label in (('w', _('White')), ('random', _('Random')), ('b', _('Black'))):
            self.side_toggles.add(Adw.Toggle(name=name, label=label))
        self.side_row = Adw.ActionRow(title=_('You Play'))
        self.side_row.add_suffix(self.side_toggles)

        strength = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=10, margin_bottom=10,
                           margin_start=12, margin_end=12)
        line = Gtk.Box(spacing=8)
        line.append(Gtk.Label(label=_('Strength'), xalign=0, hexpand=True))
        self.elo_label = Gtk.Label(css_classes=['heading', 'numeric'])
        line.append(self.elo_label)
        self.elo_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, engine.ELO_LOWEST, engine.ELO_HIGHEST,
                                                  100)
        self.elo_scale.set_draw_value(False)
        self.elo_scale.set_increments(100, 400)
        self.elo_scale.connect('value-changed', lambda *_a: self._elo_changed())
        self.elo_words = Gtk.Label(xalign=0, css_classes=['dim-label', 'caption'])
        for widget in (line, self.elo_scale, self.elo_words):
            strength.append(widget)
        self.elo_row = Adw.PreferencesRow(child=strength, activatable=False)
        for row in (self.opponent_row, self.side_row, self.elo_row):
            group.add(row)
        self.opponent_toggles.connect('notify::active-name', lambda *_a: self._opponent_changed())
        box.append(group)

        times = Adw.PreferencesGroup(title=_('Time Control'))
        grid = Gtk.Grid(column_homogeneous=True, row_spacing=8, column_spacing=8)
        self.time_buttons = []
        for index, (minutes, increment, kind) in enumerate(CLOCKS):
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            inner.append(Gtk.Label(label=f'{minutes} + {increment}' if minutes else '∞', css_classes=['chess-time']))
            inner.append(Gtk.Label(label=_(kind), css_classes=['caption']))
            button = Gtk.ToggleButton(child=inner, css_classes=['chess-time-choice'])
            if self.time_buttons:
                button.set_group(self.time_buttons[0])
            button.connect('toggled', lambda b, i=index: b.get_active() and setattr(self, 'clock_choice', i))
            grid.attach(button, index % 3, index // 3, 1, 1)
            self.time_buttons.append(button)
        times.add(grid)
        box.append(times)

        earlier = Adw.PreferencesGroup()
        self.history_row = Adw.ActionRow(title=_('Earlier Games'), activatable=True)
        self.history_row.add_prefix(Gtk.Image(icon_name='document-open-recent-symbolic', valign=Gtk.Align.CENTER))
        self.history_row.add_suffix(Gtk.Image(icon_name='go-next-symbolic', valign=Gtk.Align.CENTER))
        self.history_row.connect('activated', lambda _r: self.show_history())
        earlier.add(self.history_row)
        box.append(earlier)

        # the buttons stay below, in sight however small the window
        buttons = Gtk.Box(spacing=12, halign=Gtk.Align.CENTER, margin_top=10, margin_bottom=16)
        self.continue_button = Gtk.Button(label=_('Continue Game'), css_classes=['pill'])
        self.continue_button.connect('clicked', lambda _b: self.show_page('game'))
        play = Gtk.Button(label=_('Play'), css_classes=['pill', 'suggested-action'])
        play.connect('clicked', lambda _b: self.start_game())
        buttons.append(self.continue_button)
        buttons.append(play)
        self.play_button = play
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.append(Gtk.ScrolledWindow(child=Adw.Clamp(maximum_size=500, child=box), vexpand=True,
                                       hscrollbar_policy=Gtk.PolicyType.NEVER))
        page.append(buttons)
        return page

    def _build_game(self):
        self.board = Board()
        self.board.connect('move', lambda _b, uci: self.play(uci, getattr(self.board, '_animate_next', True)))
        self.top_bar, self.bottom_bar = PlayerBar(), PlayerBar()
        self.gauge = Gauge()
        frame = BoardFrame(self.top_bar, self.board, self.bottom_bar, self.gauge)
        self.mark = Gtk.Label(css_classes=['chess-mark'], valign=Gtk.Align.CENTER, visible=False)
        self.status = Gtk.Label(css_classes=['dim-label'], wrap=True, justify=Gtk.Justification.CENTER,
                                max_width_chars=52)
        self.score = Gtk.Label(css_classes=['chess-score', 'numeric'], valign=Gtk.Align.CENTER, visible=False)
        line = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER, margin_top=8)
        for widget in (self.mark, self.status, self.score):
            line.append(widget)
        self.navigation = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER, margin_top=8, visible=False)
        for icon, action, tip in (('go-first-symbolic', 'win.first', _('First Move')),
                                  ('go-previous-symbolic', 'win.previous', _('Previous Move')),
                                  ('go-next-symbolic', 'win.next', _('Next Move')),
                                  ('go-last-symbolic', 'win.last', _('Last Move'))):
            self.navigation.append(Gtk.Button(icon_name=icon, action_name=action, tooltip_text=tip,
                                              css_classes=['circular']))
        board_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, margin_start=18, margin_end=18,
                            margin_top=6, margin_bottom=12)
        for widget in (frame, line, self.navigation):
            board_box.append(widget)

        # beside the board: the moves written down, or in the analysis its summary
        self.moves_label = Gtk.Label(xalign=0, yalign=0, wrap=True, selectable=False, css_classes=['chess-moves'],
                                     margin_start=12, margin_end=12, margin_top=6, margin_bottom=12)
        self.scroller = Gtk.ScrolledWindow(child=self.moves_label, vexpand=True,
                                           hscrollbar_policy=Gtk.PolicyType.NEVER)
        moves = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        moves.append(Gtk.Label(label=_('Moves'), xalign=0, css_classes=['caption-heading', 'dim-label'],
                               margin_start=12, margin_top=14))
        moves.append(self.scroller)
        self.review_scroller = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.side_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        self.side_stack.add_named(moves, 'moves')
        self.side_stack.add_named(self.review_scroller, 'review')
        # one width, whatever is in it (else it would change with every comment under the board); not widening
        # with the space, though things in it would (GTK passes that up unless told otherwise)
        self.side_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, width_request=290, hexpand=False,
                                  css_classes=['chess-side'])
        self.side_panel.append(Adw.Clamp(maximum_size=290, tightening_threshold=290, child=self.side_stack,
                                         vexpand=True))
        content = Gtk.Box()
        content.append(board_box)
        content.append(self.side_panel)
        return content

    def _build_analysing(self):
        self.progress = Gtk.ProgressBar(width_request=280, halign=Gtk.Align.CENTER)
        cancel = Gtk.Button(label=_('Cancel'), css_classes=['pill'], halign=Gtk.Align.CENTER)
        cancel.connect('clicked', lambda _b: self.cancel_analysis())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        box.append(self.progress)
        box.append(cancel)
        self.analysing = Adw.StatusPage(icon_name='gnome-chess', title=_('Looking at the Game'), child=box)
        return self.analysing

    def _build_history(self):
        self.history_group = Adw.PreferencesGroup(title=_('Earlier Games'))
        clear = Gtk.Button(label=_('Delete All…'), css_classes=['flat'], valign=Gtk.Align.CENTER)
        clear.connect('clicked', lambda _b: self.ask_delete_all())
        self.history_group.set_header_suffix(clear)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_top=18, margin_bottom=18, margin_start=18,
                      margin_end=18)
        box.append(self.history_group)
        listing = Gtk.ScrolledWindow(child=Adw.Clamp(maximum_size=680, child=box),
                                     hscrollbar_policy=Gtk.PolicyType.NEVER)
        empty = Adw.StatusPage(icon_name='document-open-recent-symbolic', title=_('No Games Yet'),
                               description=_('Games you finish are kept here, to look at again or to analyse.'))
        self.history_stack = Gtk.Stack()
        self.history_stack.add_named(listing, 'list')
        self.history_stack.add_named(empty, 'empty')
        return self.history_stack

    # ---------- pages ----------

    def show_page(self, name):
        self.page = name
        self.stack.set_visible_child_name(name)
        if name == 'menu':
            self._refresh_menu()
            self.play_button.grab_focus()
        game = name == 'game'
        self.home_button.set_visible(name in ('game', 'history'))
        self.undo_button.set_visible(game and not self.reviewing)
        self.hint_button.set_visible(game and not self.reviewing)
        self.done_button.set_visible(game and self.reviewing)
        if game and not self.reviewing:
            self.show_game()
            GLib.idle_add(self.next_turn)
        else:
            self._clock_sync()
            self._update_actions()
        self._update_title()

    def _update_title(self):
        if self.page == 'history':
            subtitle = _('Earlier Games')
        elif self.page == 'game' and self.reviewing:
            subtitle = _('Game Analysis') if self.review is not None else _('Earlier Game')
        elif self.page == 'game':
            parts = [_('Computer') + ' · ' + elo_text(self.elo) if self.opponent == 'computer' else _('Two Players')]
            if self.clock:
                parts.append(clock_name(self.clock_choice))
            subtitle = ' · '.join(parts)
        else:
            subtitle = ''
        self.title.set_subtitle(subtitle)

    def _refresh_menu(self):
        computer = self.engine.available
        self.opponent_toggles.set_active_name(self.opponent if computer else 'human')
        self.opponent_row.set_sensitive(computer)
        self.opponent_row.set_subtitle('' if computer else
                                       _('The computer opponent needs Stockfish, which is not installed.'))
        self.side_toggles.set_active_name(self.side_choice)
        self.elo_scale.set_value(self.elo)
        self._elo_changed()
        self.time_buttons[self.clock_choice].set_active(True)
        self._opponent_changed()
        self.continue_button.set_visible(bool(self.game.moves) and self.over is None and
                                         self.game.result() is None)
        count = history.count()
        self.history_row.set_subtitle(_('None yet') if not count else
                                      _('1 game') if count == 1 else _('{n} games').format(n=count))

    def _opponent_changed(self):
        computer = self.opponent_toggles.get_active_name() == 'computer'
        self.side_row.set_visible(computer)
        self.elo_row.set_visible(computer)

    def _elo_changed(self):
        elo = int(round(self.elo_scale.get_value() / 100) * 100)
        self.elo_label.set_label(elo_text(elo) if elo >= engine.ELO_HIGHEST else f'≈ {elo} Elo')
        self.elo_words.set_label(elo_words(elo))

    def start_game(self):
        opponent = self.opponent_toggles.get_active_name() or 'computer'
        self.side_choice = self.side_toggles.get_active_name() or 'w'
        self.elo = int(round(self.elo_scale.get_value() / 100) * 100)
        side = random.choice('wb') if self.side_choice == 'random' else self.side_choice
        self.new_game(opponent, side, self.clock_choice)

    def go_home(self):
        self.cancel_analysis(quiet=True)
        if self.reviewing:
            self._end_review()
        self.show_page('menu')

    def new_game(self, opponent, side, clock_choice=NO_CLOCK):
        self.cancel_analysis(quiet=True)
        self.engine.forget()
        self.thinking = False
        self._clock_stop()
        if self.reviewing:
            self._end_review()
        if self.game.moves and self.result() is None:     # the game left unfinished goes among the earlier ones
            self._keep_in_history()
        self.game_id = history.new_id()
        self.game_date = GLib.DateTime.new_now_local().format_iso8601()
        self.warned = set()
        minutes, increment, _kind = CLOCKS[clock_choice]
        self.opponent, self.side, self.clock_choice = opponent, side, clock_choice
        self.clock = {'base': minutes * 60000, 'inc': increment * 1000, 'w': minutes * 60000,
                      'b': minutes * 60000} if minutes else None
        self.over = None
        self.results = None
        self.flip_override = None
        self.game = rules.Game()
        self.store()
        self.show_page('game')
        self.sounds.play('start')

    # ---------- the game ----------

    def computer_side(self):
        return None if self.opponent != 'computer' else other(self.side)

    def store(self):
        clock = None
        if self.clock:
            clock = dict(self.clock)
            if self.clock_on:
                clock[self.clock_on] = self.clock_left(self.clock_on)
        try:
            save({'start': self.game.start, 'moves': self.game.uci_moves(), 'opponent': self.opponent,
                  'elo': self.elo, 'side': self.side, 'side_choice': self.side_choice,
                  'clock_choice': self.clock_choice, 'clock': clock, 'over': list(self.over) if self.over else None,
                  'analysis': self.results, 'id': self.game_id, 'date': self.game_date})
        except OSError:
            pass

    def result(self):
        return self.over or self.game.result()

    def show_game(self, slide=None):
        if self.reviewing:
            return
        position = self.game.position
        last = self.game.moves[-1][:2] if self.game.moves else None
        self.board.flipped = self.flipped_wanted()
        self.board.show_position(position, last, slide)
        result = self.result()
        self.finished = result is not None
        self.board.movable = not self.finished and not self.thinking and position.turn != self.computer_side()
        self.status.set_label(self.describe(result))
        self.show_players(position)
        sans = self.game.san_moves()
        lines = []
        for i in range(0, len(sans), 2):
            lines.append(f'{i // 2 + 1}. {sans[i]}' + (f' {sans[i + 1]}' if i + 1 < len(sans) else ''))
        self.moves_label.set_label('\n'.join(lines))
        GLib.idle_add(self._scroll_down)
        self._clock_sync()
        self._update_actions()

    def _update_actions(self):
        game = self.page == 'game'
        playing = game and not self.reviewing
        position = self.game.position
        users_turn = position.turn != self.computer_side()
        shown = self.shown.game if self.reviewing and self.shown else self.game
        enabled = {
            'home': self.page in ('game', 'history'),
            'history': self.page != 'analysing',
            'undo': playing and bool(self.game.moves) and self.over is None,
            'hint': playing and not self.finished and self.engine.available and not self.thinking and users_turn,
            'flip': game,
            'resign': playing and not self.finished,
            'analyse': ((playing and bool(self.game.moves) and not self.thinking) or
                        (game and self.reviewing and bool(shown.moves))),
            'done': game and self.reviewing,
            'first': game and self.reviewing and self.review_at > 0,
            'previous': game and self.reviewing and self.review_at > 0,
            'next': game and self.reviewing and self.review_at < len(shown.moves),
            'last': game and self.reviewing and self.review_at < len(shown.moves),
        }
        for name, on in enabled.items():
            self.lookup_action(name).set_enabled(on)

    def show_players(self, position, shown=None):
        """the bars above and below the board, for the game played or the one in the analysis"""
        opponent, me, elo = (shown.opponent, shown.side, shown.elo) if shown else (self.opponent, self.side, self.elo)
        for bar, side in self._bars():
            if opponent == 'computer':
                name, detail = (_('You'), '') if side == me else (_('Computer'), elo_text(elo))
            else:
                name, detail = (_('White') if side == 'w' else _('Black')), ''
            bar.show_player(name, detail, *taken(position.board, side))
        self._show_clocks()

    def _bars(self):
        """(bar, side) for the bar above and the one below the board"""
        top = 'w' if self.board.flipped else 'b'
        return (self.top_bar, top), (self.bottom_bar, other(top))

    def flipped_wanted(self, opponent=None, side=None):
        if self.flip_override is not None:
            return self.flip_override
        return (opponent or self.opponent) == 'computer' and (side or self.side) == 'b'

    def _scroll_down(self):
        adjustment = self.scroller.get_vadjustment()
        adjustment.set_value(adjustment.get_upper())
        return GLib.SOURCE_REMOVE

    def describe(self, result, opponent=None, side=None):
        """the game's state in words: whose move, or how it ended (for the game played, or as given)"""
        opponent, me = opponent or self.opponent, side or self.side
        turn = self.game.position.turn
        if result is None:
            if self.thinking:
                return _('The computer is thinking…')
            check = _('Check!') + ' ' if self.game.position.in_check() else ''
            if self.opponent == 'computer':
                return check + _('Your move')
            return check + (_('White to move') if turn == 'w' else _('Black to move'))
        how, winner = result
        computer = opponent == 'computer'
        if how == 'checkmate':
            if computer:
                return _('Checkmate: You Win') if winner == me else _('Checkmate: The Computer Wins')
            return _('Checkmate: White Wins') if winner == 'w' else _('Checkmate: Black Wins')
        if how == 'time':
            if winner is None:
                return _('Time Is Up: Draw')
            if computer:
                return _('Time Is Up: You Win') if winner == me else _('Time Is Up: The Computer Wins')
            return _('Time Is Up: White Wins') if winner == 'w' else _('Time Is Up: Black Wins')
        if how == 'resign':
            if computer:
                return _('You Resigned')
            return _('White Resigned') if winner == 'b' else _('Black Resigned')
        return _('Draw')

    def play(self, uci, animate=True):
        position = self.game.position
        move = position.from_uci(uci)
        if move is None or self.finished or self.reviewing:
            return
        mover = position.turn
        if self.clock and self.clock_on == mover:
            self._clock_stop()
            if self.clock[mover] <= 0:
                self._time_out(mover)
                return
            self.clock[mover] += self.clock['inc']
        piece = position.board[move[0]]
        self.sounds.play(move_sound(position, move))
        self.game.push(move)
        self.results = None
        self.store()
        self.show_game(slide=(piece, move[0], move[1]) if animate else None)
        if self.finished:
            self._keep_in_history()
            GLib.timeout_add(SLIDE_MS + 250, self.tell_result)
        else:
            self.next_turn()

    def next_turn(self):
        if (self.finished or self.page != 'game' or self.reviewing or self.thinking or
                self.game.position.turn != self.computer_side()):
            return GLib.SOURCE_REMOVE
        if not self.engine.available:
            self.toasts.add_toast(Adw.Toast(title=_('The computer opponent needs Stockfish, which is not installed.')))
            return GLib.SOURCE_REMOVE
        turn = self.game.position.turn
        self.thinking = True
        self.asked_at = GLib.get_monotonic_time()
        self.show_game()
        moves_then = len(self.game.moves)
        left = self.clock_left(turn) if self.clock else None
        pause = THINK_AT_LEAST if left is None else min(THINK_AT_LEAST, left / 60000)

        def answered(uci):
            waited = (GLib.get_monotonic_time() - self.asked_at) / 1e6

            def show():
                if not self.thinking:     # a new game, a move taken back, the time up meanwhile
                    return GLib.SOURCE_REMOVE
                self.thinking = False
                if uci and len(self.game.moves) == moves_then and not self.finished:
                    self.play(uci)
                else:
                    self.show_game()
                return GLib.SOURCE_REMOVE
            if waited < pause:
                GLib.timeout_add(int((pause - waited) * 1000), show)
            else:
                show()

        _options, _limit, careless = engine.strength(self.elo)
        if random.random() < careless:   # a weak player's careless move: any move, no need for Stockfish
            position = self.game.position
            answered(position.uci(random.choice(position.legal_moves())))
            return GLib.SOURCE_REMOVE
        try:
            self.engine.best_move(None if self.game.start == rules.START else self.game.start,
                                  self.game.uci_moves(), self.elo, answered,
                                  (left, self.clock['inc']) if left is not None else None)
        except (OSError, GLib.Error):
            self.thinking = False
            self.toasts.add_toast(Adw.Toast(title=_('Stockfish could not be started.')))
            self.show_game()
        return GLib.SOURCE_REMOVE

    def undo(self):
        if not self.game.moves or self.over is not None or self.reviewing:
            return
        if self.thinking:
            self.engine.forget()
            self.thinking = False
        self._clock_stop()
        self.game.pop()
        # against the computer back to the user's own move
        while self.game.moves and self.game.position.turn == self.computer_side():
            self.game.pop()
        self.results = None
        self.store()
        self.show_game()
        self.next_turn()

    def hint(self):
        if self.finished or self.thinking or not self.engine.available or self.reviewing:
            return
        moves_then = len(self.game.moves)

        def answered(uci):
            if uci and len(self.game.moves) == moves_then and not self.reviewing:
                move = self.game.position.from_uci(uci)
                if move:
                    self.board.show_hint(move[:2])
        try:
            self.engine.best_move(None if self.game.start == rules.START else self.game.start,
                                  self.game.uci_moves(), None, answered)
        except (OSError, GLib.Error):
            self.toasts.add_toast(Adw.Toast(title=_('Stockfish could not be started.')))

    def flip(self):
        self.flip_override = not self.board.flipped
        self.board.flipped = self.flip_override
        self.gauge.show(self.gauge.value, self.board.flipped)
        self.show_players(self.board.position, self.shown if self.reviewing else None)
        self.board.queue_draw()

    def ask_resign(self):
        if self.finished or self.reviewing:
            return
        dialog = Adw.AlertDialog(heading=_('Resign?'), body=_('The game ends, and the other side wins.'))
        dialog.add_response('cancel', _('Cancel'))
        dialog.add_response('resign', _('Resign'))
        dialog.set_response_appearance('resign', Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response('cancel')
        dialog.connect('response', lambda _d, r: self.resign() if r == 'resign' else None)
        dialog.present(self)

    def resign(self):
        if self.finished:
            return
        loser = self.side if self.opponent == 'computer' else self.game.position.turn
        self._end(('resign', other(loser)))

    def _end(self, over):
        """the game ends by time or resigning"""
        self._clock_stop()
        if self.thinking:
            self.engine.forget()
            self.thinking = False
        self.over = over
        self.store()
        self.show_game()
        self._keep_in_history()
        GLib.timeout_add(250, self.tell_result)

    def tell_result(self):
        result = self.result()
        if result is None or self.reviewing or self.page != 'game':
            return GLib.SOURCE_REMOVE
        how, winner = result
        heading = self.describe(result)
        lost = self.opponent == 'computer' and winner == other(self.side)
        if how in ('checkmate', 'time', 'resign') and winner is not None:
            if lost:
                body = _('Try a lower strength, or see in the analysis where the game turned.')
            elif how == 'resign':
                body = _('See in the analysis where the game turned.')
            else:
                body = _('Well played!')
        else:
            body = {'stalemate': _('Stalemate: the side to move has no move and is not in check.'),
                    'material': _('Neither side has enough pieces left to checkmate.'),
                    'fifty': _('Fifty moves without a pawn moving or a piece taken.'),
                    'repetition': _('The same position for the third time.'),
                    'time': _('The clock ran out, but the other side has too little left to checkmate.')}[how]
        if winner is None:
            self.sounds.play('draw')
        else:
            self.sounds.play('loss' if lost else 'win')
        dialog = Adw.AlertDialog(heading=heading, body=body)
        dialog.add_response('close', _('Close'))
        dialog.add_response('menu', _('Main Menu'))
        responses = {'menu': self.go_home}
        if self.engine.available:
            dialog.add_response('analyse', _('Analyse Game'))
            dialog.set_default_response('analyse')
            dialog.set_response_appearance('analyse', Adw.ResponseAppearance.SUGGESTED)
            responses['analyse'] = self.analyse
        else:
            dialog.set_default_response('menu')
            dialog.set_response_appearance('menu', Adw.ResponseAppearance.SUGGESTED)
        dialog.connect('response', lambda _d, r: responses.get(r, lambda: None)())
        dialog.present(self)
        return GLib.SOURCE_REMOVE

    # ---------- the clocks ----------

    def _clock_wanted(self):
        """the side whose clock should run now: both start after each side's first move"""
        if (not self.clock or self.finished or self.page != 'game' or self.reviewing or
                len(self.game.moves) < 2):
            return None
        return self.game.position.turn

    def clock_left(self, side):
        left = self.clock[side]
        if side == self.clock_on:
            left -= (GLib.get_monotonic_time() - self.clock_since) / 1000
        return left

    def _clock_stop(self):
        if self.clock_on is not None and self.clock:
            self.clock[self.clock_on] = self.clock_left(self.clock_on)
        self.clock_on = None
        if self.clock_timer:
            GLib.source_remove(self.clock_timer)
            self.clock_timer = 0

    def _clock_sync(self):
        wanted = self._clock_wanted()
        if wanted != self.clock_on:
            self._clock_stop()
            if wanted is not None:
                self.clock_on = wanted
                self.clock_since = GLib.get_monotonic_time()
                self._clock_tick()
                return
        self._show_clocks()

    def _clock_tick(self):
        """shows the clocks, and wakes again when the running one shows another time (or runs out)"""
        self.clock_timer = 0
        side = self.clock_on
        if side is None:
            return GLib.SOURCE_REMOVE
        left = self.clock_left(side)
        if left <= 0:
            self._time_out(side)
            return GLib.SOURCE_REMOVE
        if left < 10000 and side not in self.warned and side != self.computer_side():
            self.warned.add(side)
            self.sounds.play('low-time')
        self._show_clocks()
        step = 1000 if left >= LOW_MS else 100
        delay = int(left) % step + 1
        if left >= LOW_MS and left - delay < LOW_MS:
            delay = int(left - LOW_MS) + 1
        self.clock_timer = GLib.timeout_add(max(1, delay), self._clock_tick)
        return GLib.SOURCE_REMOVE

    def _show_clocks(self):
        for bar, side in self._bars():
            if not self.clock:
                bar.show_clock(None)
                continue
            left = self.clock_left(side)
            bar.show_clock(clock_text(left), side == self.clock_on, left < LOW_MS)

    def _time_out(self, side):
        self._clock_stop()
        self.clock[side] = 0
        winner = other(side) if self.game.position.can_checkmate(other(side)) else None
        self._end(('time', winner))

    # ---------- the analysis ----------

    def live_shown(self):
        return Shown(self.game, self.results, self.opponent, self.side, self.elo, self.over, live=True)

    def analyse(self):
        """analyses the game in the review (again), or the one being played"""
        if self.reviewing and self.shown is not None:
            shown = self.shown
        else:
            if not self.game.moves or self.thinking:
                return
            shown = self.live_shown()
            if self.results is not None:
                self.enter_review(shown)
                return
        if not shown.game.moves or self.analysis is not None:
            return
        if not self.engine.available:
            self.toasts.add_toast(Adw.Toast(title=_('The analysis needs Stockfish, which is not installed.')))
            return
        self._clock_stop()
        game = shown.game
        total = len(game.moves) + 1
        skip = [len(game.moves)] if game.result() is not None else []
        self.analysis = engine.Analysis(None if game.start == rules.START else game.start, game.uci_moves(), skip,
                                        self._analysed_some, lambda results: self._analysed(shown, results))
        self._analysed_some(0, total)
        try:
            self.analysis.begin()
        except (OSError, GLib.Error):
            self.analysis = None
            self.toasts.add_toast(Adw.Toast(title=_('Stockfish could not be started.')))
            return
        self.show_page('analysing')

    def _analysed_some(self, done, total):
        self.progress.set_fraction(done / total)
        self.analysing.set_description(_('Position {done} of {total}').format(done=done, total=total))

    def _analysed(self, shown, results):
        self.analysis = None
        if results is None:
            self.toasts.add_toast(Adw.Toast(title=_('The analysis stopped.')))
            self.show_page('game')
            return
        shown.results = results
        result = review.review(shown.game, results)
        if shown.live or (shown.record and shown.record.get('id') == self.game_id):
            self.results = results
            self.store()
            if self.result() is not None:
                self._keep_in_history()
        if shown.record is not None:
            shown.record['analysis'] = results
            shown.record['accuracy'] = result['accuracy']
            try:
                history.save(shown.record)
            except OSError:
                pass
        self.enter_review(shown, result, self.review_at if self.reviewing else 0)

    def cancel_analysis(self, quiet=False):
        if self.analysis is not None:
            self.analysis.cancel_all()
            self.analysis = None
            if not quiet:
                self.show_page('game')

    def enter_review(self, shown, result=None, at=0):
        self.shown = shown
        self.review = result or (review.review(shown.game, shown.results) if shown.results else None)
        self.reviewing = True
        self.engine.forget()
        self._clock_stop()
        self._build_review()
        self.side_stack.set_visible_child_name('review')
        self.navigation.set_visible(True)
        self.gauge.set_visible(self.review is not None)
        self.board.movable = False
        self.show_page('game')
        self.review_at = -1
        self.review_go(at)

    def leave_review(self):
        if not self.reviewing:
            return
        live = self.shown is None or self.shown.live
        self._end_review()
        if live:
            self.show_page('game')
        else:
            self.show_history()

    def _end_review(self):
        if self.shown is not None and not self.shown.live:
            self.flip_override = None
        self.reviewing = False
        self.review = None
        self.shown = None
        self.side_stack.set_visible_child_name('moves')
        for widget in (self.navigation, self.gauge, self.mark, self.score):
            widget.set_visible(False)

    def _build_review(self):
        result, shown = self.review, self.shown
        game = shown.game
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_start=12, margin_end=12,
                      margin_top=12, margin_bottom=12)
        names = {}
        for side in 'wb':
            if shown.opponent == 'computer':
                names[side] = _('You') if side == shown.side else _('Computer')
            else:
                names[side] = _('White') if side == 'w' else _('Black')
        self.graph = None
        if result is not None:
            box.append(Gtk.Label(label=_('Accuracy'), xalign=0, css_classes=['caption-heading', 'dim-label']))
            cards = Gtk.Box(spacing=8, homogeneous=True)
            for side in 'wb':
                value = result['accuracy'][side]
                card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=['card', 'chess-accuracy'])
                text = '–' if value is None else f'{value:.1f}'.replace('.', DECIMAL)
                card.append(Gtk.Label(label=text, css_classes=['chess-accuracy-number', 'numeric']))
                card.append(Gtk.Label(label=names[side], css_classes=['caption'],
                                      ellipsize=Pango.EllipsizeMode.END))
                cards.append(card)
            box.append(cards)

            self.graph = Graph(result['points'], [p['kind'] for p in result['plies']])
            self.graph.connect('chosen', lambda _g, at: self.review_go(at))
            box.append(self.graph)

            table = Gtk.Grid(column_spacing=8, row_spacing=5, margin_top=4)
            for column, side in ((2, 'w'), (3, 'b')):
                table.attach(Gtk.Label(label=names[side], css_classes=['caption', 'dim-label'], xalign=1,
                                       max_width_chars=9, ellipsize=Pango.EllipsizeMode.END), column, 0, 1, 1)
            counted = review.counts(result, game)
            row = 1
            for kind in review.KINDS:
                if kind == 'forced':
                    continue
                table.attach(self._mark_label(kind), 0, row, 1, 1)
                table.attach(Gtk.Label(label=_(KIND_NAMES[kind]), xalign=0, hexpand=True), 1, row, 1, 1)
                for column, side in ((2, 'w'), (3, 'b')):
                    number = counted[kind][side]
                    label = Gtk.Label(label=str(number), xalign=1,
                                      css_classes=['numeric'] + ([] if number else ['dim-label']))
                    table.attach(label, column, row, 1, 1)
                row += 1
            box.append(table)
        else:
            note = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=['card', 'chess-note'])
            note.append(Gtk.Label(label=_('Not Analysed Yet'), css_classes=['heading']))
            note.append(Gtk.Label(label=_('Stockfish looks at every move and tells how good it was.'), wrap=True,
                                  justify=Gtk.Justification.CENTER, css_classes=['dim-label']))
            if self.engine.available:
                note.append(Gtk.Button(label=_('Analyse Game'), action_name='win.analyse', halign=Gtk.Align.CENTER,
                                       css_classes=['pill', 'suggested-action'], margin_top=4))
            box.append(note)

        box.append(Gtk.Label(label=_('Moves'), xalign=0, css_classes=['caption-heading', 'dim-label'],
                             margin_top=8))
        moves = Gtk.Grid(column_spacing=2, row_spacing=1)
        sans = game.san_moves()
        self.review_buttons = []
        for i, san in enumerate(sans):
            kind = result['plies'][i]['kind'] if result is not None else None
            inner = Gtk.Box(spacing=5)
            sign = self._mark_label(kind) if kind in LISTED else Gtk.Box(width_request=18 if result else 0)
            inner.append(sign)
            inner.append(Gtk.Label(label=san, xalign=0))
            button = Gtk.Button(child=inner, css_classes=['flat', 'chess-move'], hexpand=True)
            button.connect('clicked', lambda _b, at=i + 1: self.review_go(at))
            if i % 2 == 0:
                moves.attach(Gtk.Label(label=f'{i // 2 + 1}.', xalign=1, css_classes=['dim-label', 'numeric'],
                                       width_chars=3), 0, i // 2, 1, 1)
            moves.attach(button, 1 + i % 2, i // 2, 1, 1)
            self.review_buttons.append(button)
        box.append(moves)
        self.review_box = box
        self.review_scroller.set_child(box)
        self.sans = sans

    @staticmethod
    def _mark_label(kind):
        return Gtk.Label(label=MARKS[kind][0], css_classes=['chess-mark', 'mark-' + kind], valign=Gtk.Align.CENTER,
                         tooltip_text=_(KIND_NAMES[kind]))

    def review_go(self, at):
        if not self.reviewing or self.shown is None:
            return
        shown, result = self.shown, self.review
        game = shown.game
        at = max(0, min(len(game.moves), at))
        if at == self.review_at:
            return
        slide = None
        if at == self.review_at + 1:
            move = game.moves[at - 1]
            slide = (game.positions[at - 1].board[move[0]], move[0], move[1])
            self.sounds.play(move_sound(game.positions[at - 1], move))
        if 1 <= self.review_at <= len(self.review_buttons):
            self.review_buttons[self.review_at - 1].remove_css_class('current')
        self.review_at = at
        position = game.positions[at]
        self.board.flipped = self.flipped_wanted(shown.opponent, shown.side)
        self.board.show_position(position, game.moves[at - 1][:2] if at else None, slide)
        self.board.movable = False
        ended = shown.result() if at == len(game.moves) else None
        if result is not None:
            end = ended if game.result() is not None else None
            self.score.set_label(review.score_text(shown.results[at], position, end, DECIMAL))
        self.score.set_visible(result is not None)
        if at == 0:
            self.mark.set_visible(False)
            self.status.set_label(_('The start of the game. Go through the moves with ← and →, or click one.'))
        else:
            number = f'{(at + 1) // 2}.' if at % 2 else f'{at // 2}…'
            move_text = f'{number} {self.sans[at - 1]}'
            if result is not None:
                ply = result['plies'][at - 1]
                kind = ply['kind']
                self.board.badge = (game.moves[at - 1][1], kind)
                before = game.positions[at - 1]
                best = before.from_uci(ply['best']) if ply['best'] and ply['best'] != ply['uci'] else None
                if best and kind != 'forced':
                    self.board.arrow = best[:2]
                self.mark.set_label(MARKS[kind][0])
                self.mark.set_css_classes(['chess-mark', 'mark-' + kind])
                self.mark.set_tooltip_text(_(KIND_NAMES[kind]))
                self.mark.set_visible(True)
                text = _(COMMENTS[kind]).format(move=move_text, best=before.san(best, True) if best else '')
            else:
                self.mark.set_visible(False)
                text = move_text
            if ended is not None:
                text += ' ' + self.describe(ended, shown.opponent, shown.side) + '.'
            self.status.set_label(text)
            button = self.review_buttons[at - 1]
            button.add_css_class('current')
            GLib.idle_add(self._scroll_to, button)
        if result is not None:
            self.gauge.show(result['points'][at], self.board.flipped)
            self.graph.show_at(at)
        self.show_players(position, shown)
        for bar, _side in self._bars():
            bar.show_clock(None)
        self.board.queue_draw()
        self._update_actions()

    def _scroll_to(self, button):
        """the move shown kept in sight in the list"""
        if not (self.reviewing and button.get_mapped()):
            return GLib.SOURCE_REMOVE
        found, point = button.compute_point(self.review_box, Graphene.Point())
        if found:
            adjustment = self.review_scroller.get_vadjustment()
            top, page = adjustment.get_value(), adjustment.get_page_size()
            if point.y < top or point.y + button.get_height() > top + page:
                adjustment.set_value(max(0, point.y - page / 2))
        return GLib.SOURCE_REMOVE

    # ---------- the earlier games ----------

    def _keep_in_history(self):
        """the game played among the earlier games (always the same entry: as it is now)"""
        if not self.game.moves:
            return
        record = {'id': self.game_id, 'date': self.game_date, 'start': self.game.start,
                  'moves': self.game.uci_moves(), 'opponent': self.opponent, 'elo': self.elo, 'side': self.side,
                  'clock_choice': self.clock_choice if self.clock else NO_CLOCK,
                  'over': list(self.over) if self.over else None, 'analysis': self.results}
        if self.results is not None:
            record['accuracy'] = review.review(self.game, self.results)['accuracy']
        try:
            history.save(record)
        except OSError:
            pass

    def show_history(self):
        self.cancel_analysis(quiet=True)
        if self.reviewing:
            self._end_review()
        for row in self.history_rows:
            self.history_group.remove(row)
        self.history_rows = []
        for record in history.load_all():
            row = self._history_row(record)
            if row is not None:
                self.history_group.add(row)
                self.history_rows.append(row)
        self.history_stack.set_visible_child_name('list' if self.history_rows else 'empty')
        self.show_page('history')

    @staticmethod
    def _record_parts(record):
        """the game of a record, and who played it how; None for one that can't be read"""
        try:
            game = rules.Game(record.get('start', rules.START), [str(m) for m in record.get('moves', [])])
        except (ValueError, IndexError, KeyError, TypeError):
            return None
        over = record.get('over')
        over = tuple(over) if isinstance(over, list) and len(over) == 2 else None
        opponent = record.get('opponent') if record.get('opponent') in ('computer', 'human') else 'human'
        side = record.get('side') if record.get('side') in ('w', 'b') else 'w'
        try:
            elo = int(record.get('elo', engine.ELO_DEFAULT))
        except (TypeError, ValueError):
            elo = engine.ELO_DEFAULT
        return game, over, opponent, side, elo

    def _history_row(self, record):
        parts = self._record_parts(record)
        if parts is None:
            return None
        game, over, opponent, side, elo = parts
        result = over or game.result()
        if opponent == 'computer':
            title = _('You ({colour}) against the computer, {elo}').format(
                colour=_('White') if side == 'w' else _('Black'), elo=elo_text(elo))
        else:
            title = _('Two Players')
        words = [date_text(record.get('date'))]
        choice = record.get('clock_choice')
        if isinstance(choice, int) and 0 <= choice < NO_CLOCK:
            words.append(clock_name(choice))
        full = (len(game.moves) + 1) // 2
        words.append(_('1 move') if full == 1 else _('{n} moves').format(n=full))
        words.append(ending_words(result))
        row = Adw.ActionRow(title=title, subtitle=' · '.join(w for w in words if w), activatable=True)
        score, mood = result_badge(result, opponent, side)
        row.add_prefix(Gtk.Label(label=score, css_classes=['chess-result', 'chess-result-' + mood],
                                 valign=Gtk.Align.CENTER))
        accuracy = record.get('accuracy')
        if isinstance(accuracy, dict):
            values = [accuracy.get(side)] if opponent == 'computer' else [accuracy.get('w'), accuracy.get('b')]
            if all(isinstance(v, (int, float)) for v in values):
                row.add_suffix(Gtk.Label(label=' / '.join(f'{v:.0f}' for v in values) + ' %',
                                         css_classes=['dim-label', 'numeric'], tooltip_text=_('Accuracy')))
        delete = Gtk.Button(icon_name='user-trash-symbolic', css_classes=['flat'], valign=Gtk.Align.CENTER,
                            tooltip_text=_('Delete'))
        delete.connect('clicked', lambda _b: self.delete_record(record, row))
        row.add_suffix(delete)
        row.add_suffix(Gtk.Image(icon_name='go-next-symbolic', valign=Gtk.Align.CENTER))
        row.connect('activated', lambda _r: self.open_record(record))
        return row

    def open_record(self, record):
        parts = self._record_parts(record)
        if parts is None:
            return
        game, over, opponent, side, elo = parts
        results = record.get('analysis')
        if not (isinstance(results, list) and len(results) == len(game.moves) + 1):
            results = None
        self.flip_override = None
        self.enter_review(Shown(game, results, opponent, side, elo, over, live=False, record=record))

    def delete_record(self, record, row):
        kept = history.delete(record['id'])
        if row in self.history_rows:
            self.history_group.remove(row)
            self.history_rows.remove(row)
        if not self.history_rows:
            self.history_stack.set_visible_child_name('empty')
        toast = Adw.Toast(title=_('Game deleted'), button_label=_('Undo'))

        def undo(_toast):
            if kept is not None:
                try:
                    history.save(kept)
                except OSError:
                    return
                if self.page == 'history':
                    self.show_history()
        toast.connect('button-clicked', undo)
        self.toasts.add_toast(toast)

    def ask_delete_all(self):
        dialog = Adw.AlertDialog(heading=_('Delete All Earlier Games?'), body=_('They can’t be brought back.'))
        dialog.add_response('cancel', _('Cancel'))
        dialog.add_response('delete', _('Delete All…').rstrip('… '))
        dialog.set_response_appearance('delete', Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response('cancel')

        def answered(_dialog, response):
            if response == 'delete':
                history.delete_all()
                self.show_history()
        dialog.connect('response', answered)
        dialog.present(self)

    # ---------- the preferences ----------

    def show_preferences(self):
        dialog = Adw.PreferencesDialog(title=_('Preferences'))
        page = Adw.PreferencesPage()
        self.previews = []
        for kind, title, choices in (('board', _('Board'), {key: value[0] for key, value in BOARDS.items()}),
                                     ('pieces', _('Pieces'), PIECE_SETS)):
            group = Adw.PreferencesGroup(title=title)
            group.add(self._look_choices(kind, choices))
            page.add(group)
        group = Adw.PreferencesGroup(title=_('Sound'))
        row = Adw.SwitchRow(title=_('Sounds'), active=LOOK['sound'],
                            subtitle=_('When a piece moves, at check, when time runs short and at the end of a game'))
        row.connect('notify::active', lambda r, _p: self._set_look('sound', r.get_active()))
        group.add(row)
        page.add(group)
        dialog.add(page)
        dialog.connect('closed', lambda _d: setattr(self, 'previews', []))
        dialog.present(self)

    def _look_choices(self, kind, choices):
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, min_children_per_line=2,
                           max_children_per_line=4, row_spacing=8, column_spacing=8)
        buttons = {}
        for key, name in choices.items():
            preview = Gtk.DrawingArea(content_width=84, content_height=84, halign=Gtk.Align.CENTER)
            preview.set_draw_func(lambda _a, cr, w, h, k=key: self._draw_preview(cr, w, h, kind, k))
            self.previews.append(preview)
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            inner.append(preview)
            inner.append(Gtk.Label(label=_(name), css_classes=['caption']))
            button = Gtk.ToggleButton(child=inner, css_classes=['chess-look-choice'], tooltip_text=_(name))
            if buttons:
                button.set_group(next(iter(buttons.values())))
            buttons[key] = button
            flow.append(button)
        buttons[LOOK[kind]].set_active(True)
        for key, button in buttons.items():
            button.connect('toggled', lambda b, k=key: b.get_active() and self._set_look(kind, k))
        return flow

    def _draw_preview(self, cr, width, height, kind, key):
        board = key if kind == 'board' else LOOK['board']
        pieces = key if kind == 'pieces' else LOOK['pieces']
        light, dark, _ink = board_colors(board, Adw.StyleManager.get_default().get_dark())
        rounded(cr, 0, 0, width, height, 8)
        cr.clip()
        count = 4 if kind == 'board' else 2
        cell = width / count
        for row in range(count):
            for column in range(count):
                color = light if (row + column) % 2 == 0 else dark
                cr.set_source_rgba(color.red, color.green, color.blue, 1)
                cr.rectangle(column * cell, row * cell, cell, cell)
                cr.fill()
        if kind == 'board':
            placed = (('N', 1, 2), ('p', 2, 1))
        else:
            placed = (('K', 0, 1), ('q', 1, 0), ('n', 0, 0), ('B', 1, 1))
        for piece, column, row in placed:
            size = int(cell * 0.9)
            paint(cr, piece, size, column * cell + (cell - size) / 2, row * cell + (cell - size) / 2, pieces)

    def _set_look(self, kind, value):
        if LOOK.get(kind) == value:
            return
        LOOK[kind] = value
        self.sounds.on = LOOK['sound']
        save_settings(LOOK)
        for preview in self.previews:
            preview.queue_draw()
        self.board.queue_draw()
        for bar in (self.top_bar, self.bottom_bar):
            bar.taken.queue_draw()

    # ---------- the rest ----------

    def about(self):
        about = Adw.AboutDialog(application_name=_('Chess'), application_icon='gnome-chess', version='1.2',
                                comments=_('Chess against the computer or a friend'),
                                license_type=Gtk.License.GPL_3_0, developer_name='Hoeen')
        about.add_credit_section('Stockfish', ['The Stockfish developers https://stockfishchess.org'])
        about.add_credit_section(_('Pieces'), ['Colin M.L. Burnett (cburnett, ice)',
                                               'Armando Hernandez Marroquin (merida)', 'Alexis Luengas (chessnut)',
                                               'Maurizio Monge (celtic, spatial, fantasy)', 'RhosGFX (rhosgfx)',
                                               'neverRare (kiwen-suwi)'])
        about.present(self)

    def _closing(self, _window):
        self.store()
        self.cancel_analysis(quiet=True)
        self._clock_stop()
        self.engine.stop()
        return False


class ChessApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_startup(self):
        Adw.Application.do_startup(self)
        GLib.set_application_name(_('Chess'))
        display = Gdk.Display.get_default()
        Gtk.IconTheme.get_for_display(display).add_search_path(os.path.join(HERE, 'icons'))
        for load_css in (lambda css: css.load_from_path(os.path.join(HERE, 'style.css')),
                         lambda css: css.load_from_string(mark_css())):
            css = Gtk.CssProvider()
            load_css(css)
            Gtk.StyleContext.add_provider_for_display(display, css, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)

    def do_activate(self):
        window = self.get_active_window() or Window(self)
        window.present()


def main(argv):
    return ChessApp().run(argv)
