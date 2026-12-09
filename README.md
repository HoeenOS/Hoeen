Hoeen
=====

A GNOME 51 desktop (Arch Linux) in the look of vinceliuice's [MacTahoe](https://github.com/vinceliuice/MacTahoe-gtk-theme)
theme, with parts of its own. Each folder is one part with its own README and `install.sh`:

| Folder | What it is |
|---|---|
| `Glass-Panel-Hoeen` | the top bar as glass islands, glass menus, cards and dialogs, the app grid as the collection of every app with folders in the dock's glass (GNOME Shell extension) |
| `Widgets-Hoeen` | desktop widgets (also batteries), the desktop folder's files, folders and app launchers on the desktop, the Dynamic Island (music, timer, Air Share transfers, charging, low batteries, headphones) and a battery bubble in the top bar (extension) |
| `Dock-Hoeen` | a dock like macOS's: pinned and running apps, magnification, Launchpad, Trash; makes way for windows (extension, a fork of Dash2Dock Animated) |
| `Blur-Hoeen` | the blur of the overview (Super key), app folders, the dock and Alt+Tab (extension, a fork of Blur my Shell) |
| `Coverflow-Hoeen` | Alt+Tab as a cover flow (extension, a fork of Coverflow Alt-Tab) |
| `Wobbly-Windows-Hoeen`, `Magic-Lamp-Hoeen` | windows that wobble while moved, and go into the dock like a genie into its lamp when minimized (extensions, forks of hermes83's Compiz effects) |
| `Clipboard-Hoeen` | the clipboard's history (Super+V, like Windows' Win+V): text and pictures, pasted with a click, pinned entries; in memory only, passwords never kept (extension) |
| `Search-Hoeen` | a search window like Spotlight (Super+Space): apps, settings, files in the home folder, a calculator, the web; nothing indexed or running while closed (extension) |
| `Vitals-Hoeen` | sensors in the top bar, the gaming overlay, games quit completely, device batteries (extension, a fork of Vitals), and Vitals' system monitor in place of GNOME's (`app/`, the Vitals app) |
| `Lock-Screen-Hoeen`, `Login-Screen-Hoeen` | macOS-like lock and login screens (extensions; the login screen's goes to GDM) |
| `AirShare-Hoeen` | send and receive files with iPhones, iPads and Macs (AirDrop) and Android phones (Quick Share): the switch, the service, Share in Files, Photos and Preview |
| `Hardware-Hoeen` | GNOME Settings with the Fans, RGB Lighting, Vitals and Widgets pages, a sidebar like macOS's, battery times; fan, RGB and battery services (earbuds' left, right and case batteries) |
| `OpenRGB-Hoeen` | the RGB server behind the RGB Lighting page: OpenRGB's server without its app (no launcher, OpenRGB need not be installed), with Razer and Logitech devices over Bluetooth (package `hoeen-rgb`) |
| `Clock-Hoeen` | the Clock app: world clocks, alarms, stopwatch, timer (the Clock, Timer, Alarms and World Clock widgets belong to it) |
| `Calendar-Hoeen` | the Calendar app: day, week, month, year, reminders (the Calendar widget belongs to it) |
| `Weather-Hoeen` | the Weather app: places, the next hours, ten days, air quality, UV, wind, the moon (the Weather widget opens it) |
| `Mail-Hoeen` | the Mail app, like macOS's: IMAP and SMTP accounts (Google through Internet Accounts), HTML mail without JavaScript or remote pictures until asked, replies, forwards, attachments |
| `Notes-Hoeen` | the Notes app: folders, checklists, pinned notes (the Notes widget belongs to it) |
| `Reminders-Hoeen` | the Reminders app: to-do lists with dates, priorities, flags, notifications (the Reminders widget belongs to it) |
| `BlackBox-Hoeen` | the terminal (a fork of Black Box) |
| `Files-Hoeen` | the Files app, like the Finder: sidebar, icons with thumbnails or a list, tabs, search, copy and paste, the trash with Undo, Quick Look; "Show in Folder" of other apps comes to it (Nautilus stays only for GNOME's file chooser) |
| `TextEditor-Hoeen` | the Text Editor app, like TextEdit: tabs, code colored, find and replace |
| `Calculator-Hoeen` | the Calculator app, like macOS's: basic and scientific |
| `Photos-Hoeen` | the Photos app, like macOS's: the Pictures folder in the order taken, favourites, albums, screenshots, videos, import from phones, cameras and memory cards |
| `Preview-Hoeen` | the Preview app: pictures (all of glycin's formats) and PDFs, with thumbnails, search and printing |
| `Player-Hoeen` | the Player app, like QuickTime Player: videos and music, the media keys and the shell's media controls |
| `Camera-Hoeen` | the Camera app, like Photo Booth: photos and videos, effects, a timer |
| `DiskUtility-Hoeen` | the Disk Utility app: drives and volumes, health, First Aid, erase, mount, disk images onto USB sticks |
| `WindowsApps-Hoeen` | Windows programs: installed with a double click on their .exe, in the app grid like ours, Wine hidden behind it, in Hoeen's look |
| `Backup-Hoeen` | the Backup app, like Time Machine: the home folder backed up every hour to a disk of your own, each backup a browsable folder, restoring |
| `Passwords-Hoeen` | the Passwords app, like macOS's: passwords, verification codes, the security check, in a KeePass file (KeePassXC and phone apps open it too) |
| `Desktop-Hoeen` | the desktop as packages: `hoeen-shell` (the extensions, the login screen), `hoeen-look` (MacTahoe built from its sources), `hoeen-defaults` (the default settings), `hoeen-keyring`, and `hoeen-desktop`, which brings all of Hoeen |
| `Installer-Hoeen` | Install Hoeen: the installer of the live system (Arch Linux with the Hoeen desktop onto a disk) |
| `ISO-Hoeen` | the ISO: a live system with the Hoeen desktop and the installer, for a USB stick |
| `VM-Hoeen` | a virtual machine with Hoeen as a new computer gets it: for trying things and seeing what is still missing |
| `Image-Hoeen` | Hoeen OS on Fedora (the move from Arch, proof of concept): a bootable system image (Fedora Atomic, bootc) on Universal Blue's GNOME image, and a VM of it |

Coming from the MacTahoe names (MacTahoe Glass Panel, MacTahoe Widgets, Vitals MacTahoe, MacTahoe Hardware, MacTahoe
AirDrop, OpenRGB MacTahoe, mactahoe-terminal …): run

    ./migrate-to-hoeen.sh

once, then log out and back in. It installs every part under its new name in the right order (the extensions last, so
the desktop keeps its look until then) and carries the settings over: the widgets and their places, Vitals, the fan
curves, the RGB lighting, the battery history, Air Share's window, the terminal's color schemes.

The forks
---------

The dock, the blur, Alt+Tab and the two window effects are forks of other people's extensions (all GPL-3.0, their
licenses and authors kept), renamed so they can take the originals' places, with the settings of the desktop they were
made on as their defaults. To move from the originals to them:

    for part in Dock-Hoeen Blur-Hoeen Coverflow-Hoeen Wobbly-Windows-Hoeen Magic-Lamp-Hoeen; do ./$part/install.sh; done

then log out and back in. Each install.sh turns its original off (it stays installed) and carries your settings of it
over. `./update-forks.sh` makes the forks anew from newer originals (`fork-extension.py` does the renaming).

The Hoeen system
----------------

From the checkout to a computer with Hoeen:

    ./build-repo.sh             every package of Hoeen as the signed pacman repository "hoeen"
                                (~/.local/share/hoeen-repo; the signing key is made once, its public part is
                                Desktop-Hoeen/keyring, the package hoeen-keyring)
    VM-Hoeen/build.sh --force   a VM with it (Arch Linux and hoeen-desktop from the repository)
    ISO-Hoeen/build.sh          the ISO with the live system and the installer
    Image-Hoeen/build.sh        Hoeen OS on Fedora as a system image (podman); Image-Hoeen/vm.sh disk, vm.sh: a VM of it

The parts that compile for long (GNOME Settings, the terminal, the RGB server, Air Share's radio) come into the
repository as their install.sh built them last. Our packages' versions are the time of their newest file, so systems
update when something changed; put on a web server (and named in `ISO-Hoeen/iso.conf`), the repository brings the
updates to installed systems.
