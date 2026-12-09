Player Hoeen
============

Videos and music like macOS's QuickTime Player, in the MacTahoe look (GTK 4 / libadwaita). It replaces Video Player
(Showtime) and Music Player (Decibels).

- Video: the picture on black in a window of the video's shape, the controls in a dark glass bar (15 seconds back
  and ahead, play, the time played and left, volume, full screen) that fades out with the pointer while it plays.
- Music: a small window with the cover (or a colored note), title, artist and album from the file's tags.
- Several files, or a folder, play one after the other (N / P); speed 0.5× to 2×, loop (L), Show in Files.
- Keys: Space plays and pauses, ← → 5 seconds, ↑ ↓ volume, M mutes, F or a double click full screen.
- MPRIS: the media keys and GNOME Shell's media controls (clock menu, lock screen, with the cover) steer it.

GStreamer's GstPlay plays and gtk4paintablesink draws (GtkMediaFile's own GStreamer player aborts on MP3s with
GStreamer 1.28). gst-libav brings H.264, AAC and the other common formats.

Install (the package `hoeen-player`; `hoeen-desktop` brings it on new systems):

    ./install.sh
