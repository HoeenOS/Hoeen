Fusion Hoeen
============

A number puzzle for the Hoeen desktop (GTK 4 / libadwaita): push all tiles with the arrow keys (or W A S D, H J K L,
or a swipe with the mouse or a finger); two tiles of the same number that meet become one with their sum, and a new
tile comes. How far can you go before the board is full?

- Boards of 4 × 4, 5 × 5 or 6 × 6 (the menu), endless: a toast for each new highest tile from 256 on and for a new best
  score; when no move is left, Take Back or New Game.
- The tiles in the macOS system colours one after another (grey, brown, blue, indigo, purple, pink, red, orange,
  yellow, green, mint, teal, cyan, then a ring), with a glass shine as the dock's, in the light and the dark look.
- One move back (Ctrl+Z or Backspace), New Game (Ctrl+N). The game and the best score of each size are kept
  (`~/.local/share/hoeen-fusion/state.json`).

Kept light, as asked: drawn only when something changes (a move slides and grows in for 190 ms), nothing runs between
moves, drawn with GTK's cairo renderer (no graphics driver loaded; `GSK_RENDERER` overrides). Measured in the test
session: about 80 MB, 0 CPU while waiting.

Install (the package `hoeen-fusion`; `hoeen-desktop` brings it on new systems):

    ./install.sh

Run from the checkout: `./hoeen-fusion`.
