Clipboard Hoeen
===============

The clipboard's history, as Windows has it with Win+V: **Super+V** shows what was copied, newest first, in a glass
card like Glass Panel Hoeen's menus.

- Text and pictures (PNG, e.g. screenshots and pictures copied in Firefox); a picture shows as a preview with its size.
- Click an entry (or Enter on it): it goes back into the clipboard and is pasted into the window in front (Ctrl+V;
  Ctrl+Shift+V in a terminal). In the overview it is only put into the clipboard.
- Typing searches the text entries; Enter takes the first one found. Up and Down go through the entries, Delete removes
  one, Escape or a click beside the card closes it.
- Pin an entry and it stays at the top, also through a restart; "Clear All" keeps pinned ones, as on Windows.
- **Private:** the history is kept in memory only and is gone when the session ends. Only pinned entries are written,
  to `~/.local/share/clipboard-hoeen/` (only you can read them). Nothing is recorded while the screen is locked.
- **Passwords are never kept:** apps mark what they copy as secret with the clipboard type `x-kde-passwordManagerHint`
  (Passwords Hoeen and KeePassXC do). GNOME itself puts a quitting app's last copy back into the clipboard, without
  that mark: such a copy right after a secret's app quit counts as secret too.
- Lean: it runs in GNOME Shell (no process of its own) and only reads the clipboard when something is copied. At most
  30 entries (`history-size`), of them at most 5 pictures (16 MB each at most); text longer than 512 KB isn't kept.

Settings (`org.gnome.shell.extensions.clipboard-hoeen`): `show-history` (the keys, `['<Super>v']`), `history-size`,
`paste` (false: only put into the clipboard, not pasted).

GNOME has Super+V for its notifications besides Super+M: Hoeen's defaults (and `install.sh`) leave them Super+M.

Tested in the headless test shell: text, a picture and a secret copied by a GTK app (also the secret again after its
app quit), the card, searching and Enter, pasting into a text field, pinning and the pinned entries after a restart.

Install for this user (`hoeen-shell` brings it on new systems):

    ./install.sh
