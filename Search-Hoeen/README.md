Search Hoeen
============

A search window like macOS's Spotlight: **Super+Space**, type, Enter. A glass bar over whatever is in front; the
results come below it as they are found, in sections:

- **Calculator:** arithmetic is worked out as it is typed (`+ - * / ^ %`, parentheses, `×` `÷`, a decimal comma or
  point: `(12+8)*1,5` → `= 30`); Enter copies the result.
- **Applications**, and what the other apps' **search providers** find, as the overview's search finds it (GNOME
  Settings' pages, …), each with its own icon.
- **Files:** the names of the files and folders in the home folder, the nearest first (not hidden ones, not into
  `node_modules`); Enter opens one with its app, **Ctrl+Enter shows it in its folder** in Files.
- **Web:** the last row searches the web: in Firefox with its own search engine, in another browser with DuckDuckGo
  (or the address in `web-search-url`).

Up and Down choose a row (the first is chosen), Enter opens it, Escape empties the field and then closes the window, a
click beside it closes it too.

Lean: nothing runs and nothing is indexed while the window is closed. The files are looked for when asked, as Files'
Search Everywhere does, one folder level after the other, at most 30 000 names per search, stopped by the next key
typed. Nautilus' search provider is left out (it would start Nautilus); so are those Hoeen switches off for the
overview (Firefox, Software).

Settings (`org.gnome.shell.extensions.search-hoeen`): `show-search` (the keys, `['<Super>space']`), `search-files`,
`web-search-url` (`%s` the words searched for).

GNOME switches keyboard layouts with Super+Space: Hoeen's defaults (and `install.sh`) move that to Ctrl+Super+Space
(and the keyboard's own layout key).

Tested in the headless test shell: apps, Settings' pages and files found, `(12+8)*1,5`, Enter copying `7*6`, an app
opened with Enter, a file shown in its folder with Ctrl+Enter.

Install for this user (`hoeen-shell` brings it on new systems):

    ./install.sh
