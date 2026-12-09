"""Fusion's rules: a square board of tiles; a move pushes every tile as far as it goes in one direction, two tiles of
the same number that meet become one with their sum (each tile once per move), and a new tile (2, now and then 4)
comes on a free square. The score grows by every sum made. No move left: the game is over.

Tiles keep an id and where they were, so a move can be shown sliding."""

import random

DIRECTIONS = {'left': (0, -1), 'right': (0, 1), 'up': (-1, 0), 'down': (1, 0)}


class Tile:
    __slots__ = ('id', 'value', 'row', 'col', 'before', 'merged', 'new', 'gone')

    def __init__(self, ident, value, row, col):
        self.id, self.value, self.row, self.col = ident, value, row, col
        self.before = (row, col)   # where it was before the move
        self.merged = False         # made by this move from two
        self.new = True             # came this move
        self.gone = False           # went into another tile this move (shown sliding there, then not)

    def state(self):
        return [self.value, self.row, self.col]


class Game:
    def __init__(self, size=4, state=None, rng=None):
        self.rng = rng or random.Random()
        self.size = size
        self.tiles = []
        self.vanished = []          # the tiles that went into others in the last move (for showing it)
        self.score = 0
        self.next_id = 0
        self.previous = None        # (tiles, score) before the last move: one step back
        if state:
            self.size = state.get('size', size)
            self.score = state.get('score', 0)
            for value, row, col in state.get('tiles', []):
                self._add(value, row, col).new = False
            self.previous = state.get('previous')
        else:
            self._spawn()
            self._spawn()

    def _add(self, value, row, col):
        tile = Tile(self.next_id, value, row, col)
        self.next_id += 1
        self.tiles.append(tile)
        return tile

    def at(self):
        return {(t.row, t.col): t for t in self.tiles}

    def free(self):
        taken = self.at()
        return [(r, c) for r in range(self.size) for c in range(self.size) if (r, c) not in taken]

    def _spawn(self):
        free = self.free()
        if free:
            row, col = self.rng.choice(free)
            return self._add(4 if self.rng.random() < 0.1 else 2, row, col)
        return None

    def highest(self):
        return max((t.value for t in self.tiles), default=0)

    def state(self):
        return {'size': self.size, 'score': self.score, 'tiles': [t.state() for t in self.tiles],
                'previous': self.previous}

    def move(self, direction):
        """push the tiles; False when nothing would move (then nothing changes)"""
        dr, dc = DIRECTIONS[direction]
        before = ([t.state() for t in self.tiles], self.score)
        for tile in self.tiles:
            tile.before, tile.merged, tile.new = (tile.row, tile.col), False, False
        self.vanished = []
        grid = self.at()
        n = self.size
        moved = False
        gained = 0
        for line in range(n):
            # the squares of this row or column, from the side the tiles go to
            if dr == 0:
                cells = [(line, c) for c in (range(n) if dc < 0 else range(n - 1, -1, -1))]
            else:
                cells = [(r, line) for r in (range(n) if dr < 0 else range(n - 1, -1, -1))]
            placed = []   # the tiles of this line in their new order
            for cell in cells:
                tile = grid.get(cell)
                if tile is None:
                    continue
                last = placed[-1] if placed else None
                if last is not None and last.value == tile.value and not last.merged:
                    last.value *= 2
                    last.merged = True
                    gained += last.value
                    tile.row, tile.col = last.row, last.col
                    tile.gone = True
                    self.vanished.append(tile)
                    moved = True
                    continue
                target = cells[len(placed)]
                if (tile.row, tile.col) != target:
                    tile.row, tile.col = target
                    moved = True
                placed.append(tile)
        if not moved:
            for tile in self.tiles:
                tile.before = (tile.row, tile.col)
            return False
        self.tiles = [t for t in self.tiles if not t.gone]
        self.score += gained
        self.previous = before
        self._spawn()
        return True

    def undo(self):
        if not self.previous:
            return False
        tiles, score = self.previous
        self.tiles, self.vanished = [], []
        for value, row, col in tiles:
            self._add(value, row, col).new = False
        self.score = score
        self.previous = None
        return True

    def can_move(self):
        if self.free():
            return True
        grid = {(t.row, t.col): t.value for t in self.tiles}
        n = self.size
        return any(grid[(r, c)] == grid.get((r, c + 1)) or grid[(r, c)] == grid.get((r + 1, c))
                   for r in range(n) for c in range(n))
