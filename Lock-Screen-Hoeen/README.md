Lock Screen Hoeen
=================

GNOME Shell 51 extension that gives the lock screen a macOS-like look, matching the MacTahoe theme:

- the wallpaper you set on every monitor; GNOME's own blur and dimming are off (Blur my Shell's lock screen blur, when enabled, still applies)
- on the main monitor only: the date and a large clock at the top, the avatar and a glass password pill at the bottom (no name, like macOS)
- the status icons at the top right as a glass island and the quick settings in the look of the session (the lock screen uses GDM's shell theme, and the session's MacTahoe theme and Glass Panel Hoeen don't run there)
- a playing music player shows as a "Now Playing" glass card under the clock: cover, title, artist and round controls, play/pause as a glass button
- the password field is there right away, no click or key press needed first

It runs only while the screen is locked (`"session-modes": ["unlock-dialog"]`) and only changes layout and looks; authentication stays GNOME's own.
GNOME only has a lock screen when GDM is the display manager. Login Screen Hoeen gives GDM's login screen the same look.

Install from this checkout:

    ./install.sh

(it links this checkout and enables the extension, in place of MacTahoe Lock Screen, its earlier name). Log out and
back in.
