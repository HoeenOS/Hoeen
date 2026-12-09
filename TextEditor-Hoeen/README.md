Text Editor Hoeen
=================

Plain text and code like macOS's TextEdit, in the MacTahoe look (GTK 4 / libadwaita with GtkSourceView). It replaces
GNOME Text Editor.

- Tabs; a dot in the tab while there are unsaved changes, and a question before they would be lost (closing a tab or
  the window).
- The language of a file is recognized and colored; line numbers and wrapping can be switched; zoom with Ctrl+plus /
  Ctrl+minus / Ctrl+0.
- Find and replace (Ctrl+F, Ctrl+H), go to a line (Ctrl+L), open (Ctrl+O), save (Ctrl+S), save as (Ctrl+Shift+S), new
  tab (Ctrl+N or Ctrl+T), close it (Ctrl+W). Files can be dropped onto the window; the status line shows line,
  column and language.

Install (the package `hoeen-text-editor`; `hoeen-desktop` brings it on new systems):

    ./install.sh

Run from the checkout: `./hoeen-text-editor [FILE…]`.
