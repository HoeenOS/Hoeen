Preview Hoeen
=============

Pictures, PDF documents and fonts like macOS's Preview, in the MacTahoe look (GTK 4 / libadwaita). It replaces Image Viewer
(Loupe) and Document Viewer (Papers).

- Pictures (everything glycin reads: JPEG, PNG, WebP, HEIC, AVIF, JPEG XL, SVG, TIFF, GIF…): fitted to the window,
  zoom with Ctrl+wheel, pinch or the buttons, ← and → step through the folder ("47 of 50"), rotate, move to the trash,
  the details (dimensions, size, kind, dates, where) in a sidebar.
- **Mark Up** (the button, Shift+Ctrl+A, or "Mark Up" on a screenshot's notification): pen, highlighter, arrow,
  rectangle, ellipse, text (outlined, readable on any picture), redact (a black bar: nothing under it is kept in the
  saved picture) and crop, in seven colours and three widths that follow the picture's size; undo and redo (Ctrl+Z,
  Shift+Ctrl+Z). Done (Ctrl+S) saves into the file (PNG and JPEG, atomically; other formats: Save As, as PNG), Save
  As… beside it, Copy puts the marked-up picture into the clipboard; leaving with marks unsaved asks first.
  `hoeen-preview --markup FILE` opens a picture this way. The tools' icons are Preview's own (`hoeenpreview/icons`).
- **Share** (pictures and PDFs): Air Share sends the file to nearby phones, tablets and Macs.
- **Live Text** (the button, or T): the text in the picture is read (Tesseract, in the system's languages and
  English; it runs only when asked, in the background, about a second for a screenshot) and can then be selected by
  dragging over it, Ctrl+C copies it, Ctrl+A selects all of it, Copy Text copies all of it; lines and paragraphs are
  kept. The words found are faintly marked. Without Tesseract the button isn't there.
- PDFs (Poppler): the pages one below the other as wide as the window or zoomed, the thumbnails at the side to jump,
  "Page 1 of 42", find in the text (Ctrl+F, the matches marked), print, locked PDFs ask for their password.
- Fonts (TrueType, OpenType, collections) like Font Book: the font's name, the alphabet and a sample from 12 to 72
  points, set in the font itself; Install puts it into `~/.local/share/fonts` for every app (fontconfig's cache made
  anew there).
- Import from Scanner (the scanner button, or on the empty window): the scanners SANE finds, USB ones and network ones
  without drivers (sane-airscan), colour or grey, the resolution, the flatbed or every page in the document feeder;
  saved as one PDF (Documents) or as JPEG or PNG pictures (Pictures), or in another folder, and opened. The choices are
  kept for next time (`~/.config/hoeen-preview/scan.json`).
- One window per file; files can be dropped onto it. Files' Quick Look (Space) opens pictures and PDFs here.

Install (the package `hoeen-preview`; `hoeen-desktop` brings it on new systems):

    ./install.sh
