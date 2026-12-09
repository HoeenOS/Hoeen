"""The computer opponent and the look at a finished game: Stockfish over UCI.

As an opponent it is started when it is asked for a move and ended a few seconds after its answer (it needs about
300 MB while it thinks, and starts again in a fifth of a second): one thread and a small hash, so a move costs little.
Its strength is an Elo number: down to 1320 Stockfish limits itself; below that its weakest skill with a very short
look ahead and, more and more often, a careless move (main.py plays a random one then, without Stockfish). With a
clock it never thinks longer than its time allows.

The analysis (Analysis) looks at every position of a game in turn, two threads for about a fifth of a second each,
and ends Stockfish when it is through. Answers are read without a thread, in GLib's main loop."""

import os
import shutil

from gi.repository import Gio, GLib

IDLE_SECONDS = 5      # after an answer: a hint asked for at once needs no new start
ELO_LOWEST, ELO_HIGHEST = 400, 3000     # at the highest no limit: Stockfish's full strength
ELO_DEFAULT = 1200
ELO_LIMIT_LOWEST = 1320                 # Stockfish's own Elo limit goes no lower
LEVEL_ELO = (600, 1000, 1400, 1800, 2300, 3000)   # the six levels of version 1.0 (a game saved then)
# what every request sets first, so nothing of another one stays
NEUTRAL = {'UCI_LimitStrength': 'false', 'Skill Level': 20}
HINT_LIMIT = 'movetime 700'
ANALYSIS_LIMIT = 'depth 15 movetime 500'
ANALYSIS_THREADS = 2 if (os.cpu_count() or 1) >= 4 else 1


def find():
    return shutil.which('stockfish') or ('/usr/games/stockfish' if shutil.which('/usr/games/stockfish') else None)


def strength(elo):
    """(Stockfish's options, its limit for one move, how often it plays a careless move) for about that Elo"""
    elo = max(ELO_LOWEST, min(ELO_HIGHEST, int(elo)))
    if elo >= ELO_HIGHEST:
        return {}, 'movetime 1500', 0.0
    if elo >= ELO_LIMIT_LOWEST:
        return ({'UCI_LimitStrength': 'true', 'UCI_Elo': elo}, f'movetime {300 + (elo - ELO_LIMIT_LOWEST) // 2}',
                0.0)
    depth = 1 if elo < 900 else 2 if elo < 1100 else 3
    careless = 0.35 * (ELO_LIMIT_LOWEST - elo) / (ELO_LIMIT_LOWEST - ELO_LOWEST)
    return {'Skill Level': 0}, f'depth {depth}', round(careless, 3)


def within(limit, clock):
    """the limit, shortened to what a clock (milliseconds left, increment) allows for one move"""
    if clock is None:
        return limit
    left, increment = clock
    budget = int(max(50, left / 40 + increment * 0.75))
    words = limit.split()
    if words[0] == 'movetime':
        return f'movetime {min(int(words[1]), budget)}'
    return f'{limit} movetime {budget}'


class Stockfish:
    """one Stockfish process: lines to it, its lines back to got() in the main loop; stop() ends it"""

    def __init__(self):
        self.process = None
        self.stdin = None
        self.reader = None
        self.cancel = None

    @property
    def available(self):
        return find() is not None

    def _start(self, threads=1, hash_mb=16):
        path = find()
        if path is None:
            raise FileNotFoundError('stockfish')
        self.process = Gio.Subprocess.new([path], Gio.SubprocessFlags.STDIN_PIPE | Gio.SubprocessFlags.STDOUT_PIPE |
                                          Gio.SubprocessFlags.STDERR_SILENCE)
        self.stdin = self.process.get_stdin_pipe()
        self.reader = Gio.DataInputStream.new(self.process.get_stdout_pipe())
        self.cancel = Gio.Cancellable()
        self._send('uci', f'setoption name Threads value {threads}', f'setoption name Hash value {hash_mb}',
                   'ucinewgame')
        self._read()

    def _send(self, *lines):
        data = ''.join(line + '\n' for line in lines).encode()
        try:
            self.stdin.write_all(data, None)
        except GLib.Error:
            self.stop()

    def _read(self):
        self.reader.read_line_async(GLib.PRIORITY_DEFAULT, self.cancel, self._line, self.reader)

    def _line(self, stream, result, reader):
        try:
            line, _length = stream.read_line_finish_utf8(result)
        except GLib.Error:
            line = None
        if reader is not self.reader:   # a line of a process already stopped
            return
        if line is None:                 # it ended
            self.process = None
            self.ended()
            return
        self.got(line)
        if reader is self.reader:
            self._read()

    def got(self, line):
        pass

    def ended(self):
        pass

    @staticmethod
    def position(start, moves):
        text = 'position startpos' if start is None else f'position fen {start}'
        return text + (' moves ' + ' '.join(moves) if moves else '')

    def stop(self):
        process, self.process = self.process, None
        self.reader = None
        if process is not None:
            try:
                self.stdin.write_all(b'quit\n', None)
                self.stdin.close(None)
            except GLib.Error:
                pass
            if self.cancel is not None:
                self.cancel.cancel()
            process.wait_async(None, None)
            # one that doesn't end by itself (it always has so far) goes after two seconds
            GLib.timeout_add_seconds(2, lambda: process.force_exit() or GLib.SOURCE_REMOVE)


class Engine(Stockfish):
    """the opponent (and the hints)"""

    def __init__(self):
        super().__init__()
        self.waiting = None        # callback for the last search's 'bestmove'
        self.searches = 0          # searches whose 'bestmove' hasn't come yet (a stopped one still answers)
        self.idle = 0

    def got(self, line):
        if line.startswith('bestmove'):
            self.searches = max(0, self.searches - 1)
            if self.searches == 0 and self.waiting is not None:
                callback, self.waiting = self.waiting, None
                words = line.split()
                self._keep()
                callback(None if len(words) < 2 or words[1] == '(none)' else words[1])

    def ended(self):
        """Stockfish ended by itself: the question waiting gets no move"""
        self.searches = 0
        callback, self.waiting = self.waiting, None
        if callback is not None:
            callback(None)

    def best_move(self, start, moves, elo, callback, clock=None):
        """callback(UCI move) for the position after `moves` from `start` (a FEN, None for the usual start), at about
        that Elo or, for None, at full strength (hints); clock (milliseconds left, increment) shortens the time it
        thinks. A newer request or stop() drops this one's answer."""
        if self.process is None:
            self._start()
            self.searches = 0
        options, limit, _careless = strength(elo) if elo is not None else ({}, HINT_LIMIT, 0.0)
        lines = [f'setoption name {key} value {value}' for key, value in {**NEUTRAL, **options}.items()]
        if self.searches:
            lines.insert(0, 'stop')
        self.waiting = callback
        self.searches += 1
        self._send(*lines, self.position(start, moves), 'go ' + within(limit, clock))
        self._keep()

    def forget(self):
        """a new game, a move taken back: the answer still coming isn't wanted"""
        self.waiting = None
        if self.process is not None:
            self._send(*(['stop'] if self.searches else []), 'ucinewgame')

    def _keep(self):
        """end Stockfish after a while without being asked"""
        if self.idle:
            GLib.source_remove(self.idle)
        self.idle = GLib.timeout_add_seconds(IDLE_SECONDS, self._idle)

    def _idle(self):
        self.idle = 0
        if self.waiting is None:
            self.stop()
        else:
            self._keep()
        return GLib.SOURCE_REMOVE

    def stop(self):
        if self.idle:
            GLib.source_remove(self.idle)
            self.idle = 0
        self.waiting = None
        self.searches = 0
        super().stop()


class Analysis(Stockfish):
    """Stockfish's look at each position of a game, one after the other: its best two moves and their scores for the
    side to move. progress(done, total) after each position, finished(results) at the end: results[i] for the
    position after i moves, a list of (score, move) with score ['cp', centipawns] or ['mate', moves] (negative: the
    side to move is mated), or None for a position in `skip` (where the game ended: nothing to look at)."""

    def __init__(self, start, moves, skip, progress, finished):
        super().__init__()
        self.start, self.moves, self.skip = start, list(moves), set(skip)
        self.progress, self.finished = progress, finished
        self.results = []
        self.lines = {}

    def begin(self):
        self._start(threads=ANALYSIS_THREADS, hash_mb=32)
        self._send('setoption name MultiPV value 2')
        self._next()

    def _next(self):
        while len(self.results) in self.skip:
            self.results.append(None)
        if len(self.results) > len(self.moves):
            results = self.results
            self.stop()
            self.finished(results)
            return
        self.lines = {}
        self._send(self.position(self.start, self.moves[:len(self.results)]), 'go ' + ANALYSIS_LIMIT)

    def got(self, line):
        if line.startswith('info ') and ' score ' in line and ' pv ' in line:
            words = line.split()
            at = words.index('score')
            if words[at + 3:at + 4] in (['lowerbound'], ['upperbound']):
                return
            rank = int(words[words.index('multipv') + 1]) if 'multipv' in words else 1
            self.lines[rank] = ([words[at + 1], int(words[at + 2])], words[words.index('pv') + 1])
        elif line.startswith('bestmove'):
            self.results.append([self.lines[rank] for rank in sorted(self.lines)])
            self.progress(len(self.results), len(self.moves) + 1)
            self._next()

    def ended(self):
        """Stockfish ended before the end of the game: no results"""
        self.finished(None)

    def cancel_all(self):
        self.progress = self.finished = lambda *_args: None
        self.stop()
