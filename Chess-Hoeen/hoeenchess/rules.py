"""The rules of chess, small: positions, legal moves (castling, en passant, promotion), check, the end of a game
(checkmate, stalemate, too little material, fifty moves, threefold repetition) and moves written in SAN.

Squares are 0..63, a1 = 0, h1 = 7, a8 = 56; a piece is a letter as in FEN (white upper case); a move is (from, to,
promotion) with promotion '' or one of 'q', 'r', 'b', 'n'. Positions don't change: a move makes a new one."""

START = 'rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1'
KNIGHT = ((1, 2), (2, 1), (2, -1), (1, -2), (-1, -2), (-2, -1), (-2, 1), (-1, 2))
KING = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))
ROOK = ((1, 0), (0, 1), (-1, 0), (0, -1))
BISHOP = ((1, 1), (-1, 1), (-1, -1), (1, -1))
FILES = 'abcdefgh'
# castling: the king's and the rook's way (rights 'K', 'Q', 'k', 'q')
CASTLING = {'K': (4, 6, 7, 5), 'Q': (4, 2, 0, 3), 'k': (60, 62, 63, 61), 'q': (60, 58, 56, 59)}
# a rook or king leaving (or a rook being taken on) its square ends these rights
RIGHTS_LOST = {0: 'Q', 7: 'K', 4: 'KQ', 56: 'q', 63: 'k', 60: 'kq'}


def name(square):
    return FILES[square % 8] + str(square // 8 + 1)


def square(text):
    return FILES.index(text[0]) + 8 * (int(text[1]) - 1)


def white(piece):
    return piece.isupper()


def _step(square, df, dr):
    """the square df files and dr ranks away, None off the board"""
    f, r = square % 8 + df, square // 8 + dr
    return r * 8 + f if 0 <= f < 8 and 0 <= r < 8 else None


class Position:
    __slots__ = ('board', 'turn', 'castling', 'ep', 'halfmove', 'fullmove')

    def __init__(self, board, turn, castling, ep, halfmove, fullmove):
        self.board = board          # 64 pieces ('' empty)
        self.turn = turn            # 'w' or 'b'
        self.castling = castling    # the rights left, e.g. 'KQkq' or ''
        self.ep = ep                # the square a pawn may take en passant on, else None
        self.halfmove = halfmove    # moves since a pawn moved or a piece was taken
        self.fullmove = fullmove

    # ---------- FEN ----------

    @classmethod
    def from_fen(cls, fen=START):
        parts = fen.split()
        board = [''] * 64
        for rank, row in enumerate(parts[0].split('/')):
            f = 0
            for char in row:
                if char.isdigit():
                    f += int(char)
                else:
                    board[(7 - rank) * 8 + f] = char
                    f += 1
        castling = '' if parts[2] == '-' else parts[2]
        ep = None if parts[3] == '-' else square(parts[3])
        return cls(board, parts[1], castling, ep, int(parts[4]) if len(parts) > 4 else 0,
                   int(parts[5]) if len(parts) > 5 else 1)

    def fen(self):
        rows = []
        for rank in range(7, -1, -1):
            row, empty = '', 0
            for f in range(8):
                piece = self.board[rank * 8 + f]
                if piece:
                    row += (str(empty) if empty else '') + piece
                    empty = 0
                else:
                    empty += 1
            rows.append(row + (str(empty) if empty else ''))
        return ' '.join(('/'.join(rows), self.turn, self.castling or '-', name(self.ep) if self.ep is not None else '-',
                         str(self.halfmove), str(self.fullmove)))

    def key(self):
        """what makes positions the same for repetition: pieces, side to move, castling, a possible en passant"""
        ep = self.ep if self.ep is not None and any(m[1] == self.ep and self.board[m[0]].upper() == 'P'
                                                    for m in self.legal_moves()) else None
        return (tuple(self.board), self.turn, self.castling, ep)

    # ---------- attacks ----------

    def king(self, side):
        return self.board.index('K' if side == 'w' else 'k')

    def attacked(self, target, by):
        """whether side `by` ('w' or 'b') attacks the square"""
        board = self.board
        upper = by == 'w'
        pawn = 'P' if upper else 'p'
        for df in (-1, 1):  # a pawn of `by` stands one rank behind, as seen from `by`
            s = _step(target, df, -1 if upper else 1)
            if s is not None and board[s] == pawn:
                return True
        knight, king = ('N', 'K') if upper else ('n', 'k')
        for df, dr in KNIGHT:
            s = _step(target, df, dr)
            if s is not None and board[s] == knight:
                return True
        for df, dr in KING:
            s = _step(target, df, dr)
            if s is not None and board[s] == king:
                return True
        for directions, pieces in ((ROOK, 'RQ' if upper else 'rq'), (BISHOP, 'BQ' if upper else 'bq')):
            for df, dr in directions:
                s = _step(target, df, dr)
                while s is not None:
                    if board[s]:
                        if board[s] in pieces:
                            return True
                        break
                    s = _step(s, df, dr)
        return False

    def attackers(self, target, by):
        """the squares of the pieces of side `by` that attack the square (as attacked(), all of them)"""
        board = self.board
        upper = by == 'w'
        found = []
        for df in (-1, 1):
            s = _step(target, df, -1 if upper else 1)
            if s is not None and board[s] == ('P' if upper else 'p'):
                found.append(s)
        for steps, piece in ((KNIGHT, 'N'), (KING, 'K')):
            piece = piece if upper else piece.lower()
            for df, dr in steps:
                s = _step(target, df, dr)
                if s is not None and board[s] == piece:
                    found.append(s)
        for directions, pieces in ((ROOK, 'RQ' if upper else 'rq'), (BISHOP, 'BQ' if upper else 'bq')):
            for df, dr in directions:
                s = _step(target, df, dr)
                while s is not None:
                    if board[s]:
                        if board[s] in pieces:
                            found.append(s)
                        break
                    s = _step(s, df, dr)
        return found

    def in_check(self, side=None):
        side = side or self.turn
        return self.attacked(self.king(side), 'b' if side == 'w' else 'w')

    # ---------- moves ----------

    def _pseudo(self):
        board, us = self.board, self.turn
        mine = str.isupper if us == 'w' else str.islower
        for s, piece in enumerate(board):
            if not piece or not mine(piece):
                continue
            kind = piece.upper()
            if kind == 'P':
                forward = 1 if us == 'w' else -1
                last = 7 if us == 'w' else 0
                start = 1 if us == 'w' else 6
                one = _step(s, 0, forward)
                if one is not None and not board[one]:
                    yield from self._pawn_moves(s, one, last)
                    two = _step(one, 0, forward)
                    if s // 8 == start and not board[two]:
                        yield (s, two, '')
                for df in (-1, 1):
                    t = _step(s, df, forward)
                    if t is None:
                        continue
                    if board[t] and not mine(board[t]):
                        yield from self._pawn_moves(s, t, last)
                    elif t == self.ep:
                        yield (s, t, '')
            elif kind in 'NK':
                for df, dr in (KNIGHT if kind == 'N' else KING):
                    t = _step(s, df, dr)
                    if t is not None and (not board[t] or not mine(board[t])):
                        yield (s, t, '')
            else:
                directions = ROOK if kind == 'R' else BISHOP if kind == 'B' else ROOK + BISHOP
                for df, dr in directions:
                    t = _step(s, df, dr)
                    while t is not None:
                        if board[t]:
                            if not mine(board[t]):
                                yield (s, t, '')
                            break
                        yield (s, t, '')
                        t = _step(t, df, dr)
        # castling: rights, the way empty, the king not in check nor passing or landing on an attacked square
        them = 'b' if us == 'w' else 'w'
        for right in (('K', 'Q') if us == 'w' else ('k', 'q')):
            if right not in self.castling:
                continue
            king_from, king_to, rook_from, rook_to = CASTLING[right]
            between = range(min(king_from, rook_from) + 1, max(king_from, rook_from))
            if board[rook_from] != ('R' if us == 'w' else 'r') or any(board[b] for b in between):
                continue
            path = range(min(king_from, king_to), max(king_from, king_to) + 1)
            if not any(self.attacked(p, them) for p in path):
                yield (king_from, king_to, '')

    @staticmethod
    def _pawn_moves(s, t, last):
        if t // 8 == last:
            for promotion in 'qrbn':
                yield (s, t, promotion)
        else:
            yield (s, t, '')

    def legal_moves(self):
        moves = []
        for move in self._pseudo():
            after = self.play(move)
            if not after.in_check(self.turn):
                moves.append(move)
        return moves

    def play(self, move):
        """the position after a move (legal or not: legal_moves() says which are)"""
        s, t, promotion = move
        board = self.board[:]
        piece = board[s]
        taken = board[t]
        board[t], board[s] = piece, ''
        kind = piece.upper()
        ep = None
        if kind == 'P':
            if t == self.ep and not taken:  # en passant: the pawn taken stands beside
                board[t + (-8 if piece == 'P' else 8)] = ''
                taken = 'p'
            if abs(t - s) == 16:
                ep = (s + t) // 2
            if promotion:
                board[t] = promotion.upper() if piece == 'P' else promotion
        elif kind == 'K' and abs(t - s) == 2:
            for right, (king_from, king_to, rook_from, rook_to) in CASTLING.items():
                if (king_from, king_to) == (s, t):
                    board[rook_to], board[rook_from] = board[rook_from], ''
        castling = self.castling
        for sq in (s, t):
            for right in RIGHTS_LOST.get(sq, ''):
                castling = castling.replace(right, '')
        halfmove = 0 if kind == 'P' or taken else self.halfmove + 1
        fullmove = self.fullmove + (1 if self.turn == 'b' else 0)
        return Position(board, 'b' if self.turn == 'w' else 'w', castling, ep, halfmove, fullmove)

    # ---------- writing moves ----------

    def uci(self, move):
        return name(move[0]) + name(move[1]) + move[2]

    def from_uci(self, text):
        move = (square(text[:2]), square(text[2:4]), text[4:5])
        return move if move in self.legal_moves() else None

    def san(self, move, figurines=False):
        """the move as written in a game (Nf3, exd5, O-O, e8=Q+); with figurines ♘f3 (the same in every language)"""
        s, t, promotion = move
        piece = self.board[s].upper()
        if piece == 'K' and abs(t - s) == 2:
            text = 'O-O' if t > s else 'O-O-O'
        else:
            taking = bool(self.board[t]) or (piece == 'P' and t == self.ep)
            if piece == 'P':
                text = (FILES[s % 8] + 'x' if taking else '') + name(t)
                if promotion:
                    text += '=' + (FIGURINES[promotion.upper()] if figurines else promotion.upper())
            else:
                others = [m[0] for m in self.legal_moves()
                          if m[1] == t and m[0] != s and self.board[m[0]].upper() == piece]
                hint = ''
                if others:
                    if all(o % 8 != s % 8 for o in others):
                        hint = FILES[s % 8]
                    elif all(o // 8 != s // 8 for o in others):
                        hint = str(s // 8 + 1)
                    else:
                        hint = name(s)
                text = (FIGURINES[piece] if figurines else piece) + hint + ('x' if taking else '') + name(t)
        after = self.play(move)
        if after.in_check():
            text += '#' if not after.legal_moves() else '+'
        return text

    # ---------- the end ----------

    def too_little_material(self):
        """no checkmate possible: kings alone, with one knight or bishop, or bishops all on squares of one colour"""
        pieces = [(s, p) for s, p in enumerate(self.board) if p and p.upper() != 'K']
        if any(p.upper() in 'PRQ' for _s, p in pieces):
            return False
        if len(pieces) <= 1:
            return True
        if all(p.upper() == 'B' for _s, p in pieces):
            return len({(s % 8 + s // 8) % 2 for s, _p in pieces}) == 1
        return False

    def can_checkmate(self, side):
        """whether `side` has more than a king, or a king with one knight or bishop (when the other side's time runs
        out, a side without that only draws)"""
        pieces = [p.upper() for p in self.board if p and p.isupper() == (side == 'w') and p.upper() != 'K']
        return not (len(pieces) == 0 or (len(pieces) == 1 and pieces[0] in 'NB'))


FIGURINES = {'K': '♔', 'Q': '♕', 'R': '♖', 'B': '♗', 'N': '♘', 'P': ''}


class Game:
    """a game from a start position: the moves played (UCI), and what came of it"""

    def __init__(self, start=START, moves=()):
        self.start = start
        self.positions = [Position.from_fen(start)]
        self.moves = []
        for text in moves:
            move = self.position.from_uci(text)
            if move is None:
                break
            self.push(move)

    @property
    def position(self):
        return self.positions[-1]

    def push(self, move):
        self.positions.append(self.position.play(move))
        self.moves.append(move)

    def pop(self):
        if self.moves:
            self.positions.pop()
            return self.moves.pop()
        return None

    def result(self):
        """None while it goes on, else (how, winner): how one of checkmate, stalemate, material, fifty, repetition;
        winner 'w', 'b' or None for a draw"""
        position = self.position
        if not position.legal_moves():
            if position.in_check():
                return 'checkmate', 'b' if position.turn == 'w' else 'w'
            return 'stalemate', None
        if position.too_little_material():
            return 'material', None
        if position.halfmove >= 100:
            return 'fifty', None
        key = position.key()
        if sum(1 for p in self.positions[-1::-2] if p.key() == key) >= 3:
            return 'repetition', None
        return None

    def uci_moves(self):
        return [self.positions[i].uci(move) for i, move in enumerate(self.moves)]

    def san_moves(self, figurines=True):
        return [self.positions[i].san(move, figurines) for i, move in enumerate(self.moves)]


def perft(position, depth):
    """the number of move sequences of that length (to check the rules against known counts)"""
    if depth == 0:
        return 1
    moves = position.legal_moves()
    if depth == 1:
        return len(moves)
    return sum(perft(position.play(m), depth - 1) for m in moves)
