Login Screen Hoeen
==================

GNOME Shell 51 extension for GDM's login screen (the one after booting or logging out), with the same look as Lock Screen Hoeen:

- your wallpaper on every monitor, blurred and dimmed like Blur my Shell does on the lock screen (`BLUR` / `BRIGHTNESS` in `install.sh`; 0 and 1 keep it sharp). `install.sh` does this once with ImageMagick: GNOME's blur effect leaves monitors left of the main one empty (gray) in the greeter
- on the main monitor only: the date and a large clock at the top (the top bar's clock is hidden), the avatar, name and a glass password pill at the bottom
- the status icons at the top right as a glass island and the quick settings in the look of the session (MacTahoe theme with Glass Panel Hoeen's tint), since the greeter uses GDM's shell theme
- with a single account its password is asked for right away; Escape still shows the user list ("Not listed?" included)
- glass user list, back button and corner buttons (login options, accessibility); no distribution logo

It runs only in GDM's greeter (`"session-modes": ["gdm"]`) and only changes layout and looks; authentication stays GNOME's own.

The greeter runs as GDM's own user, with its own settings, and cannot read your home folder, so it is installed system-wide. From this checkout, as your normal user:

    ./install.sh

It asks for your password (sudo) and

- copies the extension to `/usr/share/gnome-shell/extensions/login-screen-hoeen@rettungsreifen`
- puts a blurred and dimmed copy of your current wallpaper next to the extension (needs ImageMagick), and uses your clock format and, when your interface font is installed only for you (SF Pro Display), a copy of it in `/usr/local/share/fonts/hoeen-login-screen`
- adds `/etc/dconf/profile/gdm` (GDM's profile plus `system-db:gdm`) and `/etc/dconf/db/gdm.d/90-hoeen-login-screen` with these settings, then runs `dconf update`

Run it again after changing the wallpaper. `./uninstall.sh` removes all of it. If the login screen ever misbehaves, press Ctrl+Alt+F3, log in there and run `uninstall.sh`.

Installing replaces MacTahoe Login Screen, the earlier name (its extension, settings file and fonts go).
