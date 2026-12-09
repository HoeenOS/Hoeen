Chess Hoeen
===========

Chess for the Hoeen desktop (GTK 4 / libadwaita, in the MacTahoe look): against the computer or against someone at
the same computer.

- It opens on a start menu: the opponent (the computer or two at the same computer), your colour (White, Black or
  random; playing Black turns the board), the computer's strength and the time.
- The computer is Stockfish (GPL-3.0-or-later, `/usr/bin/stockfish`; Hoeen OS has it, on Arch it is in the AUR), at a
  strength from about 400 Elo to its full strength, in steps of 100: from 1320 Stockfish's own Elo limit, below that
  its weakest skill with a very short look ahead and, the lower the more often, a careless move (a random one, played
  without asking Stockfish). The Elo numbers are about: Stockfish calibrates its limit on fast games between
  engines, and the levels below are estimates. Without Stockfish the game is between two at the computer.
- Time: Bullet (1 + 0, 2 + 1), Blitz (3 + 0, 3 + 2, 5 + 0), Rapid (10 + 0, 15 + 10), Classical (30 + 0) or no
  clock; minutes + seconds added per move. Both clocks start after each side's first move; the clock on the move
  shows in the accent colour, tenths and red in the last 20 seconds. The computer thinks within its time. Time up:
  the other side wins, unless it has too little left to checkmate (then a draw). The clocks stop while the start
  menu or the analysis is open.
- Above and below the board: who plays that side, the pieces it has taken, its lead in material, its clock.
- A piece moves by a click on it and on where it goes, or by dragging it there; the squares it may go to are marked
  (dots, rings around what it may take), the last move is in the accent colour, a king in check glows red, a pawn on
  the last rank asks which piece it becomes.
- Undo (Ctrl+Z; against the computer back to your own move), a hint (Ctrl+H, the light bulb: Stockfish's best move
  marked), the main menu (the house, Ctrl+N; Continue Game goes back; also offered when a game ends), Flip Board,
  Resign (asks first). The
  moves are written down beside the board with figurines (♘f3, the same in every language); a narrow window leaves
  that column out.
- The end of a game: checkmate, stalemate, too little material to checkmate, fifty moves without a pawn move or a
  piece taken, the same position three times, time, resigning. Then (or from the menu during a game): Analyse Game.
- The analysis (`review.py`): Stockfish looks at every position (depth 15, two threads, at most half a second each;
  about 15–25 s for a game of 40 moves, with a progress bar), and each move gets its kind by how much it lowered
  what its side could expect (the win chance curve Lichess publishes): best move, excellent, good, inaccuracy,
  mistake, blunder; brilliant (a best move that gives up a piece), great (the one good move), missed chance (not
  using the other side's mistake), only move. Each side gets an accuracy in % (Lichess' formula). You go through
  the moves with ← → Home End or by a click on a move or on the curve of the game: the evaluation bar beside the
  board, the move's sign on the board, the better move as a green arrow, a sentence on what the move was. The
  analysis is kept with the game. (No opening book: moves from the opening are judged like all others.)
- The game is kept (`~/.local/share/hoeen-chess/game.json`, also the choices of the start menu and the analysis)
  and goes on at the next start (Continue Game).
- Earlier games (start menu, or the menu): every game that ends, and every one left unfinished for a new one, is
  kept in `~/.local/share/hoeen-chess/games/` (a small JSON file each: moves, players, time, how it ended, the
  analysis and accuracy once there is one). The list shows the result (green when you won, red when you lost), the
  date, time control, length, how it ended and your accuracy. A game opens to go through its moves, and is analysed
  (again) from there. The bin deletes one (Undo in the message brings it back), Delete All… all of them (asks first).
- Preferences (the menu, Ctrl+,): seven boards (Slate, Wood, Green, Ocean, Graphite, Lavender, Coral; Slate darker
  in the dark style) and nine piece sets (Classic, Tournament, Modern, Celtic, Spatial, Fantasy, Warm, Playful, Ice),
  each shown as a small preview; sounds on or off. Kept in `~/.config/hoeen-chess/settings.json`.
- Sounds (on by default): a move, taking, castling, check, promoting, a new game, the end (won, lost, a draw), and a
  tick when your clock goes under 10 seconds; going forward through an analysed game sounds its moves too. They are
  our own, made by `tools/make-sounds.py` from decaying tones and a burst of noise (wood on wood; marimba-like
  chimes), 84 KB of Ogg Vorbis together, and played through GSound (libcanberra, straight to PipeWire or
  PulseAudio; far lighter than GStreamer, connected at the first sound). Without GSound or a sound server the game
  is quiet.

The rules are its own (`hoeenchess/rules.py`, checked against the known move counts of perft positions, castling,
en passant and promotion among them); `engine.py` talks UCI to Stockfish.

Kept light, as asked: the board is drawn only when something changes (a move slides for 160 ms), nothing runs while
you think without a clock, a running clock wakes only when the time it shows changes (once a second, ten times in the
last 20 seconds), it draws with GTK's cairo renderer (no graphics driver loaded; `GSK_RENDERER` overrides), and
Stockfish runs only while the computer looks for a move (one thread, 16 MB hash; about 300 MB for that moment, it
starts in a fifth of a second) and ends 5 seconds after its answer; the analysis ends it when it is through. Measured
in the test session: 86 MB for the app at the start menu, 94 MB in a game; 0 CPU ticks in 5 s waiting on the start
menu, 0–1 with a clock running.

The piece sets are from Lichess' source, only those free for any use (GPL-2.0-or-later, Apache-2.0, MIT, CC0-1.0,
CC-BY-4.0; none of the non-commercial ones): authors and licenses in `hoeenchess/pieces/LICENSES.md`. Ice is
ours: Classic's pieces coloured like ice (frosted white, deep sea blue) by `tools/make-ice-pieces.py`.

Install (the package `hoeen-chess`; `hoeen-desktop` brings it on new systems; again after a change):

    ./install.sh

Run from the checkout: `./hoeen-chess`.
