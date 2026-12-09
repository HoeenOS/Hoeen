Photos Hoeen
============

The pictures and videos of the Pictures folder like macOS's Photos, in the MacTahoe look (GTK 4 / libadwaita).

- **The library is the Pictures folder as it is:** nothing is copied, moved or indexed in the background. Pictures
  (JPEG, PNG, HEIC, WebP, AVIF, JPEG XL, GIF, TIFF) and videos (MP4, MOV, WebM, MKV…) in it and its folders (not
  hidden ones), in the order they were taken (their EXIF date, else the file's), the newest at the bottom as in macOS.
- **The sidebar:** All Photos, Favorites, Videos, Screenshots, your albums (+ makes one; right-click: rename,
  delete), and phones, cameras and memory cards while connected.
- **The grid:** GNOME's thumbnails (shared with Files, made by GNOME's thumbnailers in two threads, the ones on screen
  first), in three sizes (Ctrl + / −); the month and year of what is shown appear at its top while scrolling; a
  heart on favourites, a play sign on videos. Select (or Ctrl+A) chooses several: add to an album, favourite, remove
  from the album, move to the trash.
- **One picture:** fitted to the window on black, ← → step, the heart (F) makes it a favourite, the details (I): when
  taken, the name, dimensions, size, camera, folder; add to an album, Mark Up and Open in Preview (Preview Hoeen),
  Delete moves it to the trash; a video plays in Player.
- **Share** (a picture, or several chosen): Air Share sends them to nearby phones, tablets and Macs.
- **Import** from what GNOME mounts with a DCIM folder (Android phones over MTP, iPhones and cameras over PTP, memory
  cards): the pictures and videos with thumbnails, a tick on those imported already; Import All New Items or Import
  Selected copies them into `Pictures/Imports/<day taken>` (atomically, keeping their time). What was imported is
  remembered (also when moved or deleted afterwards), so only new ones come again.

Where it keeps things: favourites, albums and what was imported in `~/.local/share/hoeen-photos/library.json` (paths);
when each picture was taken in `~/.cache/hoeen-photos/dates.json` (read once per file with GExiv2).

Lean: nothing runs while it is closed; the library is looked at again when the window comes back after 30 seconds
away; at most 240 thumbnails are kept in memory; drawn with GTK's cairo renderer.

Tested in the headless test shell: 10 pictures with EXIF dates, a video, a screenshot in the right order with their
thumbnails; a favourite, an album, the picture large with its details (the camera from EXIF), importing three
pictures from a folder with a DCIM folder and nothing new the second time.

Install (the package `hoeen-photos`; `hoeen-desktop` brings it on new systems):

    ./install.sh
