Hardware Hoeen
==============

GNOME Settings the Hoeen way (GNOME 51, Arch Linux): pages of its own, a sidebar grouped like macOS's System
Settings (network | notifications, sound, wellbeing | appearance, widgets, displays, power | keyboard & mouse,
printers | Vitals, Fans, RGB Lighting | apps, search, sharing | accessibility, privacy, system | Parental Controls,
Help), and pages that belong together merged:

- **Displays** has **Color Management** (the former Color page) and **Multitasking** below Night Light
  (`gnome-control-center multitasking` opens it there).
- **Internet Accounts** in place of GNOME's Online Accounts (not built; the Fedora image has no Online Accounts at
  all): only calendars, contacts and reminders, from Google, Microsoft (Outlook.com, Microsoft 365), Nextcloud, iCloud
  or any CalDAV/CardDAV server, in Calendar, Contacts and Reminders and synced both ways. An account is an
  evolution-data-server collection, made as Evolution's own account assistant makes it, by
  `/usr/lib/hardware-hoeen/hoeen-accounts` (`--add google|microsoft|nextcloud|icloud|caldav`, `--sign-in UID`): Google
  and Microsoft sign in on their own page in EDS's window (its OAuth2 sign-in with its own app ids: Google's consent
  page names "GNOME Evolution"), the others with a user name and an app password kept in the keyring; a wrong password
  is said beside the fields. The page lists the accounts with what each has, Sign In… for one that wants its password
  or sign-in again, and removes one with its password (what was synced stays in the account itself).
- **Parental Controls** and **Help** come last, instead of apps of their own (Hoeen hides malcontent's and GNOME's Help
  app from the app grid): Parental Controls lists the children's accounts (malcontent's standard accounts), each
  opening malcontent's controls for that child (apps, web pages, screen time), or leads to Users when there is none
  yet (only with malcontent); Help lists GNOME's guide by topic, named as the guide names them in the user's language,
  each opening in the Help window.
- **Keyboard & Mouse** is one page with the tabs Keyboard, Mouse and, where there is one, Touchpad.
- `gnome-control-center color` and `gnome-control-center keyboard` (used by other apps) open them there; search still
  finds them.
- **Vitals**: the settings of the Vitals Hoeen extension (sensors in the top bar, the gaming overlay) instead of its
  own window: the sensor groups with their options and warning colors (`gnome-control-center vitals temperature` opens
  one), the top bar (also whether Vitals is there at all: off by default in Hoeen, the first start's setup asks),
  readings, the gaming overlay, quitting games completely when closed and the system monitor
  command. Only there while the extension is installed; warning colors of single sensors are kept but not shown.
- **Widgets**: the settings of the Widgets Hoeen extension instead of its own window: which widgets are on the
  desktop (a new one goes to free cells; Vitals widgets can be added more than once), restoring the default widgets,
  the weather's place (searched at Open-Meteo) and unit, the Dynamic Island and the battery bubble. Only there while
  the extension is installed.

- **Fans**: tiles with the processor, graphics card and mainboard temperatures and their last two minutes, a profile for all fans (Automatic, Silent, Balanced, Performance, Full Speed), every mainboard fan header and the graphics card fans with speed and power, and the other temperatures (chipset, CPU socket, PCIe slot, voltage regulators, memory, SSD). Each fan opens a page with its speed over time and its mode: automatic (BIOS or graphics driver), a fixed speed, or a curve over a chosen temperature with presets; points are dragged, added with a double-click and removed with a right-click. On the graphics card the range below its minimum, where the driver stops the fans while cool, is marked.
- **RGB Lighting**: lighting on and off, a color (the macOS system colors or any other), an effect (Static, Breathing, Color Cycle, Rainbow, each mapped to what the device calls it) and brightness for all devices at once, every lit device the RGB server finds with its color, and a page per device with its color, effects, brightness and speed; profiles below (OpenRGB profiles in `~/.config/OpenRGB`, when there are some). Devices that connect later (a Bluetooth keyboard) show up by themselves and get the saved lighting, or what was last chosen for all devices.
- **Power**: under Connected Devices, how long each wireless device's battery still lasts ("About 2 days left"), estimated from how fast its level has dropped since it was last charged; "Estimating time left…" until it has dropped a little. For earbuds also the left, right and case batteries ("Left 80 % · Right 75 % · Case 40 %").

- **Software Update** (System, first, as on macOS; only on Hoeen OS, booted from an image): whether Hoeen OS is up to
  date, an update to fetch (Update Now) or one waiting for a restart (Restart Now), the driver for an NVIDIA graphics
  card (Hoeen with NVIDIA's driver, switched to as an update; with Secure Boot what to do at the next start),
  automatic updates on or off, when updates were last looked for (Look Now), the version before (Go Back…, after a
  password: the computer starts with it after a restart, what was saved stays), and the packages added from .rpm
  files (Remove). Plain words for the usual failures (no connection, no space). A notification says when an update is
  ready, with Restart Now.
- **Storage** (System): how full the disk is and what fills it, a bar in the colours of the apps (app store and
  Windows apps), documents, pictures, music, videos, downloads, the trash and the system; Empty the Trash, Remove
  Unused App Parts (Flatpak runtimes no app needs), and the largest files in your folders (from 100 MB), to show in
  Files or move to the trash.
- **System Report** (System): everything that helps someone find a problem (the system and its version, hardware,
  drives, what failed, the errors since this start and the one before, crashed programs, the apps) in one text file
  on the desktop, shown in Files; nothing is sent anywhere.
- **Apps** as Windows' list of installed apps: each app with what kind it is (part of the system, Flatpak, Windows
  program, Steam game, AppImage, a launcher of your own), its size and, where it can be, an Uninstall button (a
  Flatpak through Flatpak, a Windows program and a Steam game by Windows Apps and Steam, which ask first, an AppImage
  to the trash with its launcher); the system's own apps stay. Files' Apps shows the same apps and their folders.
- **Apps → Folders** (apps from the app store): the folders an app may open besides its own, given (Add Folder…, e.g.
  Steam's games on a second drive) and taken back; Flatpak's overrides of the user, read when the app opens again.
- **Drives** inside the computer are there after login as on Windows (GNOME mounts their partitions for data as it
  mounts USB sticks, without a password; not the EFI, recovery or encrypted ones), in Files without an eject button.
  Tested in the Hoeen image's VM (15 and 17 November 2026) with a second disk holding one partition of each: ext4,
  btrfs, XFS, NTFS (through ntfs-3g), exFAT, FAT32, F2FS and HFS+ are all mounted at login. exFAT, FAT32 and NTFS
  belong to the user; a Linux file system made on another computer keeps its owner there (Disk Utility's Take
  Ownership makes it the user's). HFS+ is mounted read-only when it wasn't cleanly unmounted or has a journal (as
  macOS formats it): Linux doesn't write those. Not readable: APFS, ZFS, ReFS. The test disk is out of the VM again;
  `~/.cache/hoeen-dev/drives-test/use.sh` puts it back (VM off; `use.sh back` the empty one).
- **Package installer**: an .rpm file opened with a double click (a printer driver, a VPN client) shows what it is and
  who made it and is added to Hoeen OS after an administrator's password, ready at once where it can be, else after a
  restart; it is listed under Software Update's Added Packages. The maker is "not confirmed" unless the package is
  signed with a key the system trusts (`rpm --checksig`): any package can name any maker.
- **Network profiles and the firewall**, as Windows asks "public or private network?": firewalld zones
  `hoeen-public` (Hoeen OS's default: nobody may connect in, but for DHCPv6, mDNS and Air Share) and `hoeen-home` (open
  as Fedora Workstation's zone: file and media sharing, remote desktop, games and Steam on the network). When the
  computer joins a Wi-Fi or cable network nobody said anything about, `hoeen-network-profile` (`native/network-profile.c`, in the user's
  session, `hoeen-network-profile.service`) asks in a notification, Private or Public; the answer is kept with the network
  (NetworkManager's `connection.zone`, handed to the firewall at once; no password for the computer's administrators).
  A dismissed question means public. Changed later in Settings, the network's gear → Details → Private network
  (shown only where Hoeen's zones are the firewall's default); by hand: `hoeen-network-profile --list | --private
  NAME | --public NAME`. Air
  Share's ports are firewalld's service `hoeen-airshare` (AirDrop 8771, Quick Share 45721). The program does nothing
  where the firewall's default zone isn't Hoeen's (an Arch desktop with these packages).

Fans, RGB Lighting, Software Update, Storage, Folders, Internet Accounts (and its account window) and the merged
pages' names (Keyboard & Mouse, Color Management, Multitasking) are English with German translations, like the rest of
GNOME Settings; Vitals is English only for now.

How it works
------------

- Kept light (measured in Hoeen's VM, `../Image-Hoeen/vm-tests/measure`): the services that run long are in C
  (`native/`: the memory guard, the batteries, the network question, the update notification, the fans, the RGB
  settings; GLib and GIO, which every GNOME process has loaded, so each takes about a megabyte where the Python ones
  took 17–24 MB). `make -C native check` tests them, against the Python ones still in `daemons/` (no longer
  installed, kept as the reference): the fan service on a fake `/sys/class/hwmon`, the RGB service against a fake
  OpenRGB server, where every packet, answer and kept setting of the two must be the same. The rest runs only while
  needed: the fan service while it drives a fan, the RGB services where something glows, the earbuds' helper while a
  Bluetooth audio device is connected, the update service a minute after its last call.

- `native/fand.c` (`hoeen-fand`): a small service running as root (`hoeen-fand.service`, D-Bus `io.github.hoeenos.Fans` on the system bus). It drives the fans set to a fixed speed or a curve once a second and leaves the others to the BIOS; with no fan to drive it ends two minutes after the last call (GNOME Settings' fan page starts it again and keeps it while open). Changes need the polkit action `io.github.hoeenos.fans.configure`, which the logged-in user has without a password. Safety: a sensor that cannot be read means 100 %, a processor at 90 °C or a graphics card at 88 °C runs every controlled fan at 100 %, fans slow down by at most 2 % per second, and every fan goes back to the BIOS / driver when the service stops (also after a crash). Settings: `/var/lib/hoeen-fand/config.json`.
- Which fans it can drive: those of the mainboard's fan chip (Super I/O: ITE `it87`, Nuvoton `nct6775` / `nct6687`, Fintek `f71882fg`, Winbond `w83627ehf` / `w83627hf`, SMSC `sch5627` / `sch5636`), of laptops' embedded controllers (Dell `dell_smm_hwmon`, ThinkPad `thinkpad_acpi`), of AMD graphics cards (`amdgpu`) and of NVIDIA ones (the driver's NVML). Chips whose driver only reads (the kernel's `nct6683` on most boards) show their temperatures and fan speeds without a control. The processor's temperature, which curves start from, comes from Intel's `coretemp` or AMD's `k10temp` / `zenpower`.
- The fan chip's driver is found once, when the package is installed: `hoeen-fand --detect` (handing over to
  `daemons/hoeen-fan-detect`, Python, which runs only then) loads the Super I/O drivers one after the other (each probes for its own chips and loads only where it finds one) and keeps the one that found a chip in `/etc/modules-load.d/hoeen-fans.conf`, its options in `/etc/modprobe.d/hoeen-fans.conf`. Gigabyte's BIOS reserves the fan chip for itself (Windows tools ignore that as well), so `it87` gets `ignore_resource_conflict=1` there. `./setup-fan-driver.sh` runs the search again, installs a better driver where the kernel's cannot set the fans and checks that a fan follows: on Gigabyte boards with an IT8686E, IT8688E or IT8689E (like the B760M DS3H DDR4) the kernel's `it87` reads the fans, but they keep following the chip's own curves; Frank Crawford's driver (github.com/frankcrawford/it87, AUR `it87-dkms-git`) switches those off. MSI boards with an NCT6687D get `nct6687d-dkms-git` (the kernel's `nct6683` only reads them). ThinkPads need `fan_control=1`, which the search sets (from the next start on). For the B760M DS3H DDR4 the service names the headers (CPU_FAN, SYS_FAN1–3) and temperature sensors as on the board and hides the unwired fifth header; on other boards the sensors keep the names their chip gives them (SYSTIN → Motherboard, CPUTIN → CPU Socket). Graphics card fans of NVIDIA cards go through the driver (NVML); below its minimum (30 % on the RTX 3060) the driver's own control takes over, which stops the fans while the card is cool.
- RGB over Bluetooth: OpenRGB itself only reaches devices on USB (cable or 2.4 GHz receiver). Razer devices take their lighting over Bluetooth through a vendor GATT service (the USB protocol's effects in a small frame, not encrypted); `../OpenRGB-Hoeen`, our fork of OpenRGB 1.0 (the package `hoeen-rgb`), talks to them through BlueZ, so the DeathStalker V2 Pro is on the RGB Lighting page in its Bluetooth mode as well ("… (Bluetooth)"). Its cable / 2.4 GHz mode stays the device OpenRGB already knew. Logitech devices with RGB speak the same HID++ over Bluetooth as over their receiver; the fork asks every Logitech Bluetooth device and keeps those with RGB effects.
- `native/rgbd.c` (`hoeen-rgbd`): a user service (`hoeen-rgbd.service`, D-Bus `io.github.hoeenos.Rgb` on the session bus). It talks to the RGB server (`hoeen-rgb-server.service` of the package `hoeen-rgb`: OpenRGB's SDK server without OpenRGB's app, local only; OpenRGB itself need not be installed) and applies the saved settings at login, to devices OpenRGB reports later (OpenRGB-Hoeen adds and removes Bluetooth devices as they connect and disconnect; signal `DevicesChanged` for the page) and after OpenRGB was restarted. Settings: `~/.config/hoeen-rgb/state.json`. Where nothing glows (no device 90 seconds after login and RGB never set up), it stops the RGB server and itself; the RGB Lighting page starts both again.
- `native/batteryd.c` (`hoeen-batteryd`): a user service (`hoeen-batteryd.service`, D-Bus `io.github.hoeenos.Batteries` on the session bus, also started on demand). UPower knows the levels of wireless devices but no times, and keeps a usable history only for some (the Logitech mouse, not the keyboard over Bluetooth), so the service records the levels (and takes UPower's history where there is one) and estimates the time left from the fall since the last charge: a calendar time, the hours the computer is off included. `GetEstimates` (UPower path → seconds, −1 while estimating) for the Power page, `GetDevices` (JSON) and the signal `Changed`; Vitals Hoeen shows the same times. History: `~/.local/state/hoeen-batteries/history.json`. It watches BlueZ (without starting it, so a computer without Bluetooth isn't asked to start it) and starts the earbuds' helper while a Bluetooth audio device is connected.
- `native/guardd.c` (`hoeen-guardd`): a user service (`hoeen-guardd.service`, in session.slice) that keeps the
  desktop when memory runs out. Fedora's systemd-oomd watches every slice of the session and ends what suffers most in
  one that stays pressed; in session.slice that is GNOME Shell, so everything closed and the login screen came. It
  sleeps until the kernel says memory is short (a pressure trigger on `/proc/pressure/memory`: 100 ms of 2 s in which
  every task waited), then every two seconds reads the pressure and what is left; when it stays an emergency
  (all tasks stalled 20 % of the time while less than 15 % is available, or memory and swap nearly full) for two looks,
  the app using the most memory is asked to quit (SIGTERM to its group: `app-…scope` from the app grid, the dock or
  Windows Apps, `vte-spawn-…scope` from the terminal), killed five seconds later if it stays, and a notification says
  which and why; then it waits ten seconds. GNOME Shell, Xwayland and the session's services are never chosen. The
  apps' processes are also marked first for the kernel's OOM killer (`oom_score_adj` 600: each app when systemd starts
  its group, all again when memory gets short); half a minute without an emergency it sleeps again. `hoeen-guardd --status`
  shows what it sees, `--dry-run` closes nothing. With it, `data/50-hoeen-session.conf` (session.slice's drop-in):
  ten times the apps' share of the processor and disk for the desktop when they are short (it stays smooth while an
  app keeps all cores busy), and no systemd-oomd in session.slice (oomd still watches the apps as the last resort).
  A hung or overloaded graphics card is beyond it: that is the driver's and mutter's to recover from.
- `data/60-hoeen-vm-cursor` (a generator of the user services' environment): in a virtual machine
  (`systemd-detect-virt --vm`) GNOME Shell draws the pointer itself (`MUTTER_DEBUG_DISABLE_HW_CURSORS=1`), in every
  session, the login screen's and the first start's setup's too. With 3D acceleration (a virtio GPU with GL) QEMU shows
  the hardware cursor the guest sets only once its image changes: until the first app started, the pointer was
  invisible while clicks worked. On a real computer nothing changes.
- Earbuds (`daemons/earbuds.py` in `daemons/hoeen-earbuds`, a user service with D-Bus `io.github.hoeenos.Earbuds`, started by the battery service while a Bluetooth audio device is connected and ending a minute after the last one went): Bluetooth tells one battery level at most, so the service asks the earbuds themselves. Soundcore (protocol from OpenSCQ30; the Liberty 4 NC with its case), Samsung Galaxy Buds (GalaxyBudsClient) and Sony WF/WH (Gadgetbridge) answer over a serial channel of their maker (RFCOMM, through a BlueZ profile) while connected; AirPods and Beats say it in their Bluetooth LE advertisements (in 10 % steps), and earbuds with Google Fast Pair in its battery notification. Those are seen in a short LE scan when such earbuds connect and every ten minutes. `GetEarbuds` (JSON) and `GetParts` (UPower path → left, right, case) for Vitals, the Power page and the Dynamic Island.
- `daemons/hoeen-updated`: Hoeen OS's software update service (as root, D-Bus `io.github.hoeenos.Updates` on the
  system bus, started when asked and ending after an idle minute; only where `/run/ostree-booted` is). It drives
  rpm-ostree (the image's updates: `upgrade --check`, `upgrade`, `rollback`, `install`/`uninstall` of .rpm files with
  `apply-live`, `rebase` to the NVIDIA image) and keeps automatic updates in `/etc/rpm-ostreed.conf`
  (`AutomaticUpdatePolicy=stage`; rpm-ostreed-automatic.timer fetches them at night, not on metered networks). Its
  status is JSON (`GetStatus`, signal `Changed`). polkit: `io.github.hoeenos.updates.update` (look for and
  fetch updates, automatic updates: the user at the computer, no password) and `…administer` (go back, add or remove
  packages: an administrator's password). An NVIDIA graphics card (PCI vendor 10de, device 1e00 and up: Turing and
  newer, which NVIDIA's open driver serves) without NVIDIA's driver: when the image `…/hoeen-nvidia` beside the running
  one exists (`skopeo inspect`), the update switches to it; with Secure Boot
  the driver's key (Universal Blue's, from the new image) is enrolled with `mokutil` (password "hoeen", asked at the
  next start by the computer's own blue screen). `hoeen-updated --status` shows what it sees. The session's notifier
  is `native/update-notify.c` (`hoeen-update-notify.service`, once per version; it asks two minutes after login and
  hourly, and hears `Changed`). `daemons/hoeen-package-installer` is the
  .rpm installer's window (`application/x-rpm`, not in the app grid).
- `daemons/hoeen-storage` (the Storage page's measuring: sizes below the folders, hard links counted once, only the
  disk of `/var`; the last result kept in `~/.cache/hoeen-storage.json` for the page to show at once), and
  `daemons/hoeen-system-report` (the report), `daemons/hoeen-apps` (the apps as the Apps page and Files' Apps know
  them: kind, size, their program's, settings', data and cache folders, uninstalling; JSON, `HOEEN_APPS_HELPER` for
  another in tests).
- `data/90-hoeen-internal-drives.rules` (udev: `UDISKS_AUTO=1` for internal partitions with a file system udisks
  doesn't leave out) and `data/50-hoeen-internal-drives.rules` (polkit: mounting them without a password for the
  user at the computer).
- `gnome-control-center/`: our pages (C, GTK 4, libadwaita: Fans, RGB Lighting, Vitals, Widgets, Parental Controls, Help, the acknowledgements, Software Update, Storage, the System Report, the Apps panel's Folders), German translations and a patch that registers them, orders the sidebar and merges Color into Displays and Keyboard into Mouse (the merged pages stay visible in search; `cc_panel_loader_get_merged_parent()` sends their names to the page they are part of). GNOME Settings has no way to add pages from outside, so `build-settings.sh` builds Arch's package with them added (pkgrel `.1`).

Install
-------

    ./install.sh

It builds and installs the `hardware-hoeen` package (services, D-Bus, polkit, a pacman hook), finds the fan chip's driver (and offers a better one where it helps), starts the fan service, replaces an OpenRGB autostart entry with the RGB server (its profile becomes the starting point; the RGB server, `hoeen-rgb` from `../OpenRGB-Hoeen`, is built first when it is missing) and builds GNOME Settings with the pages (a few minutes, the build tools are removed again afterwards).

Update
------

After changing files here (or getting a newer version):

    ./update.sh

It rebuilds GNOME Settings only when its pages or the patch changed since the last build (or Arch updated it);
`./build-settings.sh` alone always rebuilds it. It also moves an install of MacTahoe Hardware, this project's earlier
name, over: the package is replaced, the fan curves, RGB settings and battery history carry over.

After an update of GNOME Settings
---------------------------------

An update of `gnome-control-center` replaces the build with Arch's own, without the pages; pacman says so after the update. Then run

    ./build-settings.sh

Remove
------

    ./uninstall.sh

stops the services (the fans go back to the BIOS), removes the package and reinstalls Arch's GNOME Settings.
