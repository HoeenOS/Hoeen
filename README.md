Hoeen
=====

Hoeen OS: a GNOME 51 desktop on Fedora Atomic in the look of vinceliuice's
[MacTahoe](https://github.com/vinceliuice/MacTahoe-gtk-theme) theme, with apps, widgets and a dock of its own. It comes as
one system image (bootc, on [Universal Blue](https://universal-blue.org)'s `silverblue-main`, which brings the codecs
Fedora leaves out), built and signed here, and is updated as a whole: the new image is downloaded in the background and
takes over at the next start; the one before stays in the boot menu.

Getting Hoeen OS
----------------

The installer is on the [releases page](https://github.com/HoeenOS/Hoeen/releases/latest):
`hoeen-os-<version>-x86_64.iso`, 1.3 GB, for a USB stick (Fedora Media Writer, GNOME Disks → Restore Disk Image, or
`dd`). It is Fedora's installer: choose the language, the keyboard, the time zone and the disk (with or without
encryption), and it fetches the newest Hoeen OS from its registry, so it needs the internet (a cable, or Wi-Fi under
Network & Host Name). The first start then asks for the user, as a new Mac does. Installation Destination's Automatic
takes the disk's free space: to replace what is on it, or to make room beside Windows, tick "Free up space by removing
or shrinking existing partitions".

From a Fedora Atomic desktop (Silverblue, Kinoite, Bluefin, Bazzite …) instead:

    rpm-ostree rebase ostree-unverified-registry:ghcr.io/hoeenos/hoeen:latest
    systemctl reboot

and once it has started, so that from then on it takes only images signed with Hoeen's key:

    rpm-ostree rebase ostree-image-signed:docker://ghcr.io/hoeenos/hoeen:latest
    systemctl reboot

The image is big (about 5 GB to download, 11 GB on the disk), the first start asks for the desktop's widgets and
Vitals in the top bar. Computers with an NVIDIA graphics card (GeForce GTX 16, RTX 20 and newer) are switched to
`ghcr.io/hoeenos/hoeen-nvidia`, the same with NVIDIA's driver, by Hoeen's update service.

Updates
-------

GNOME Settings → System → Software Update (Hardware Hoeen's `hoeen-updated`) looks for a new image at
`ghcr.io/hoeenos/hoeen:latest`, downloads it and asks for the restart. A computer takes an image from there only with
the signature of Hoeen's key (sigstore, as Universal Blue signs its images): its public key is in the image
(`Image-Hoeen/image/files/etc/pki/containers/hoeen.pub`, named in `/etc/containers/policy.json`), its private key only
in this repository's secrets.

GitHub builds the image (`.github/workflows/image.yml`): after each push to `main` that changes what goes into it, every
Tuesday (so that Fedora's and Universal Blue's fixes come also when Hoeen didn't change), and by hand (Actions → Image →
Run workflow). `Image-Hoeen/publish.sh` signs it and puts it up as `:<version>` (Fedora's version and the build's time,
e.g. `45.20261209.0156`) and, once all of it is up, as `:latest`. Unchanged steps of the build keep their layers, so an
update of Hoeen's own apps is a few hundred MB, not the whole image. For a release, GitHub puts the installer ISO on
its page (`.github/workflows/iso.yml`, `Image-Hoeen/iso/build-iso.sh`).

The parts
---------

Each folder is one part with its own README; most also run on another GNOME desktop with their `install.sh`.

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
| `Tray-Hoeen` | the tray: apps in the background (Windows apps, Discord, Steam …) show their icon and menu in the top bar's glass (extension, a fork of AppIndicator Support) |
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
| `Contacts-Hoeen` | the Contacts app, like macOS's: address books, cards with photo, phone numbers, e-mail and addresses, from the accounts of Internet Accounts |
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
| `Chess-Hoeen`, `Fusion-Hoeen` | games: chess against the computer (Stockfish) or someone at the same computer, and a number puzzle |
| `Epic-Hoeen` | Epic's games with Epic's own launcher for Linux, installed and started like one of Hoeen's apps |
| `Desktop-Hoeen` | the desktop as packages: `hoeen-shell` (the extensions, the login screen), `hoeen-look` (MacTahoe built from its sources), `hoeen-defaults` (the default settings), `hoeen-keyring`, and `hoeen-desktop`, which brings all of Hoeen; the logos in `branding/` |
| `Installer-Hoeen`, `ISO-Hoeen`, `VM-Hoeen` | the Arch Linux system Hoeen was before (installer, live ISO, VM): kept until the installer of Hoeen OS is done |
| `Image-Hoeen` | Hoeen OS: the system image (Fedora Atomic, bootc) on Universal Blue's GNOME image, its publishing as the update, and a VM of it |
| `reFind-Hoeen` | the boot menu: only the logo when Hoeen is alone on the computer, an icon menu when it shares it with Windows or macOS |

The forks
---------

The dock, the blur, Alt+Tab and the two window effects are forks of other people's extensions (all GPL-3.0, their
licenses and authors kept), renamed so they can take the originals' places, with the settings of the desktop they were
made on as their defaults. To move from the originals to them:

    for part in Dock-Hoeen Blur-Hoeen Coverflow-Hoeen Wobbly-Windows-Hoeen Magic-Lamp-Hoeen; do ./$part/install.sh; done

then log out and back in. Each install.sh turns its original off (it stays installed) and carries your settings of it
over. `./update-forks.sh` makes the forks anew from newer originals (`fork-extension.py` does the renaming).

Building it yourself
--------------------

    ./build-repo.sh             every part as a package (Arch's pacman format: the image takes its files from them;
                                ~/.local/share/hoeen-repo, signed with a key made once, Desktop-Hoeen/keyring)
    Image-Hoeen/build.sh        Hoeen OS as a system image with podman, as your user (localhost/hoeen:latest)
    Image-Hoeen/vm.sh disk      a VM disk of it; Image-Hoeen/vm.sh starts the VM, vm.sh update brings the image built
                                last into it, vm.sh online lets it follow ghcr.io/hoeenos/hoeen like an installed system
    Image-Hoeen/publish.sh      the image built last as the update of every Hoeen (needs Hoeen's signing key)

`Image-Hoeen/README.md` says what goes into the image and how; `Image-Hoeen/ci/payload-packages.sh` builds the packages
where there is no Arch Linux (GitHub's runners: in an Arch container). The parts that compile for long (GNOME Settings,
the terminal, the RGB server, Air Share's radio, Wine) are built for Fedora in the image's own stages.

License
-------

Hoeen's own parts are free software under the GNU General Public License, version 3 or any later version (`LICENSE`).
The forks keep their authors' licenses, in their folders: the dock, the blur, Alt+Tab, the window effects, the tray and
the terminal GPL-3.0, Vitals and OpenRGB GPL-2.0-or-later, the boot menu's theme its own (`reFind-Hoeen/LICENSE`);
MacTahoe, which `hoeen-look` builds from its sources, is vinceliuice's (GPL-3.0). Fonts, sounds, piece sets and word
lists that come with a part are named with their licenses in that part's README and PKGBUILD.
