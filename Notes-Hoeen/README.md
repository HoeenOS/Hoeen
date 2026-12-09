Notes Hoeen
===========

Notes like macOS's Notes, in the MacTahoe look (GTK 4 / libadwaita, like Clock and Calendar), and the **Notes
widget** of Widgets Hoeen.

- Three columns as on macOS: the folders (Notes, your own, Recently Deleted), the notes of the chosen one (the pinned
  ones first, then the newest, each with its date and first words), the note. Narrow windows fold the columns away.
- A note's first line is its title. The checklist button (Ctrl+L) makes a line a checklist item with a yellow circle:
  a click on the circle ticks it off (filled, the text struck through). The **B** button (Ctrl+Shift+H) makes a heading.
- Everything is saved as you type; an empty note isn't kept. Pin a note, move it to another folder, delete it: it
  stays in Recently Deleted for 30 days, where it can be recovered.
- New note: Ctrl+N (also "New Note" on the app's icon), search: Ctrl+F; new, renamed and deleted folders in the
  folders' ⋯ menu.
- The notes are one file, `~/.local/share/hoeen-notes/notes.json` (plain text: a checklist item begins with ○ or ●),
  which the widget reads as well: small and medium show the newest note (a pinned one first) with its checklist, large
  lists the notes; a click opens the note in Notes (`hoeen-notes --note ID`).

Install (the package `hoeen-notes`; `hoeen-desktop` brings it on new systems):

    ./install.sh
