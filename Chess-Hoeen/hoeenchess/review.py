"""How good each move of a game was, from Stockfish's look at every position (engine.Analysis).

A score becomes the points the side to move can expect (1 a win, ½ a draw, 0 a loss) along a common curve (the one
Lichess publishes): a pawn more in an even position is about 0.59. A move's loss is what the mover could expect
before it (with the best move) less what it can expect after it. By that loss a move is excellent (up to 0.02),
good (0.05), an inaccuracy (0.10), a mistake (0.20) or a blunder (more), and the best move is the best. Besides:
- brilliant: a best or nearly best move that leaves a piece to be taken (two pawns' worth or more, not counting what
  it took), when the game wasn't won anyway and isn't bad after it;
- great: the best move when the second best is worse by 0.15 or more and wins no more clearly (the one good
  move), unless it only takes back;
- miss: after the other side's mistake, a move that gives that chance away again (a loss of 0.10 or more);
- forced: the only legal move.
Accuracy per move: 103.17 · e^(−4.354 · loss) − 3.17 (Lichess' formula, in %); per side the mean of the arithmetic
and the harmonic mean of its moves (so a blunder weighs)."""

import math

KINDS = ('brilliant', 'great', 'best', 'excellent', 'good', 'forced', 'inaccuracy', 'mistake', 'miss', 'blunder')
VALUES = {'P': 1, 'N': 3, 'B': 3, 'R': 5, 'Q': 9, 'K': 0}


def expected(score):
    """the points the side to move can expect, for a score ('cp', centipawns) or ('mate', moves)"""
    kind, value = score
    if kind == 'mate':
        return 1.0 if value > 0 else 0.0
    return 1 / (1 + math.exp(-0.00368208 * value))


def move_accuracy(loss):
    return max(0.0, min(100.0, 103.1668 * math.exp(-4.354 * loss) - 3.1669))


def side_accuracy(values):
    if not values:
        return None
    arithmetic = sum(values) / len(values)
    harmonic = len(values) / sum(1 / max(v, 1.0) for v in values)
    return (arithmetic + harmonic) / 2


def exposed(position, square, them):
    """what the piece on the square loses when side `them` takes it: all of it when nothing defends it, its value less
    the cheapest attacker's when that one is cheaper, else nothing"""
    attackers = position.attackers(square, them)
    if not attackers:
        return 0
    value = VALUES[position.board[square].upper()]
    us = 'w' if them == 'b' else 'b'
    if not position.attacked(square, us):
        return value
    cheapest = min(VALUES[position.board[a].upper()] or 100 for a in attackers)   # a king takes nothing defended
    return max(0, value - cheapest)


def sacrifice(position, move):
    """whether the move leaves a piece (not a pawn) to be taken, worth two pawns more than what it took"""
    us = position.turn
    them = 'b' if us == 'w' else 'w'
    after = position.play(move)
    taken = position.board[move[1]]
    gained = VALUES[taken.upper()] if taken else 0
    given = 0
    for square, piece in enumerate(after.board):
        if not piece or piece.isupper() != (us == 'w') or piece.upper() in 'PK':
            continue
        lost = exposed(after, square, them)
        # a piece that stood there just as open before isn't given by this move
        if lost and (square == move[1] or exposed(position, square, them) < lost):
            given = max(given, lost)
    return given - gained >= 2


def taking_back(game, index):
    """whether move `index` takes on the square where the move before it took"""
    if index == 0:
        return False
    before, previous = game.positions[index - 1], game.moves[index - 1]
    took = before.board[previous[1]] or (before.board[previous[0]].upper() == 'P' and previous[1] == before.ep)
    return bool(took) and game.moves[index][1] == previous[1]


def ending_points(game):
    """what the side to move can expect in the game's last position when the game ended there (else None)"""
    result = game.result()
    if result is None:
        return None
    return 0.0 if result[0] == 'checkmate' else 0.5


def review(game, results):
    """{'points': for White in each position, 'plies': per move {'kind', 'loss', 'best' (UCI), 'accuracy'},
    'accuracy': {'w': %, 'b': %}} from engine.Analysis' results for this game (len(game.moves) + 1 of them)"""
    positions, moves = game.positions, game.moves
    points = []                       # for the side to move
    for i, position in enumerate(positions):
        lines = results[i]
        if lines:
            points.append(expected(lines[0][0]))
        else:
            end = ending_points(game) if i == len(moves) else None
            points.append(0.5 if end is None else end)
    plies = []
    for i, move in enumerate(moves):
        lines = results[i] or []
        uci = positions[i].uci(move)
        before = points[i]
        best = lines[0][1] if lines else None
        if uci == best:
            after = before
        elif len(lines) > 1 and uci == lines[1][1]:
            after = expected(lines[1][0])
        else:
            after = 1 - points[i + 1]
        loss = max(0.0, before - after)
        plies.append({'before': before, 'after': after, 'loss': loss, 'best': best, 'uci': uci,
                      'accuracy': move_accuracy(loss)})
    for i, ply in enumerate(plies):
        ply['kind'] = _kind(game, i, plies, results[i] or [])
    accuracy = {side: side_accuracy([p['accuracy'] for i, p in enumerate(plies) if positions[i].turn == side])
                for side in 'wb'}
    white = [p if positions[i].turn == 'w' else 1 - p for i, p in enumerate(points)]
    return {'points': white, 'plies': plies, 'accuracy': accuracy}


def _kind(game, i, plies, lines):
    ply = plies[i]
    position, move = game.positions[i], game.moves[i]
    if len(position.legal_moves()) == 1:
        return 'forced'
    loss = ply['loss']
    if loss <= 0.02:
        if ply['before'] <= 0.9 and ply['after'] >= 0.5 and sacrifice(position, move):
            return 'brilliant'
        # (when the second best still wins clearly, the best isn't the one good move)
        if (ply['uci'] == ply['best'] and len(lines) > 1 and expected(lines[1][0]) < 0.8 and
                expected(lines[0][0]) - expected(lines[1][0]) >= 0.15 and not taking_back(game, i)):
            return 'great'
        return 'best' if ply['uci'] == ply['best'] else 'excellent'
    if loss <= 0.05:
        return 'good'
    previous = plies[i - 1] if i else None
    if (loss >= 0.10 and previous is not None and previous['loss'] >= 0.10 and
            ply['after'] >= 1 - previous['before'] - 0.05):
        return 'miss'
    if loss <= 0.10:
        return 'inaccuracy'
    return 'mistake' if loss <= 0.20 else 'blunder'


def counts(result, game):
    """per kind, how many moves of each side"""
    table = {kind: {'w': 0, 'b': 0} for kind in KINDS}
    for i, ply in enumerate(result['plies']):
        table[ply['kind']][game.positions[i].turn] += 1
    return table


def score_text(lines, position, game_end=None, decimal='.'):
    """the score for White, as written: +0.4, −1.3, #3 (White mates in 3), #−2; 1–0, 0–1, ½–½ where the game ended"""
    if not lines:
        if game_end is None:
            return ''
        how, winner = game_end
        return '½–½' if winner is None else ('1–0' if winner == 'w' else '0–1')
    kind, value = lines[0][0]
    if position.turn == 'b':
        value = -value
    if kind == 'mate':
        return f'#{value}' if value > 0 else f'#−{-value}'
    text = f'{value / 100:+.1f}'.replace('-', '−')
    return text.replace('.', decimal)

