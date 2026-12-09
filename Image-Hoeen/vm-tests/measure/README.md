What Hoeen uses (test VM)
=========================

`measure.py` measures a running session (run as the user right after logging in; sudo only to read the memory of
other users' processes and the system's disk): every process's memory (PSS) at rest, CPU, wake-ups, disk writes and
network over 3 minutes of nobody touching anything, the services and timers that run, the boot, the disk, then each
of our apps alone (started, measured after 10 s, 15 s untouched, closed), and GNOME Shell's CPU with and without
the extensions. `report.py result.json` prints it as tables. Not part of the image.

Getting it into the VM and the results out: a small server on the host (127.0.0.1, the VM reaches it as 10.0.2.2)
that serves the script and takes the JSON back with PUT; in the VM's terminal
`curl -s http://10.0.2.2:PORT/m.sh | bash`. Close the terminal for idle measurements (see below). The same way:
`check.sh` (which of the lean services run), `fr.sh` (the fan and RGB services: left where nothing needs them, started
again by Settings' pages), `gdm.sh` (which of our services the login screen's own session started), `unevictable.py`, `rootmount.py`,
`trim.sh` (the initramfs left in memory), `shellmem.sh` (GNOME Shell with and without extensions), `ffmeasure.py` and
`ffvariants.sh` (Firefox: an empty tab and 8 everyday pages, with variants of Hoeen's Firefox policy; `ffcfg.sh`: with and without Hoeen's Firefox start script, without the theme, with tabs asleep after a minute; results in
`results-2026-11-18/firefox`).

First results, 17 November 2026
-------------------------------

The VM: 4 cores, 5.9 GB, virtio graphics **without 3D** (so GTK and the shell draw with llvmpipe, Mesa's software
renderer: apps and the shell use more memory and CPU than on a computer with a graphics card).

- **Memory at rest** (after login, a terminal open): 1.97 GB in use (MemTotal − MemAvailable), 2.1 GB cache.
  PSS of all processes 1.52 GB: GNOME Shell 429 MB (the shell 388), GNOME's services 371 MB (gnome-software's
  background service alone 102 MB), the system 369 MB (firewalld 33, fwupd 30, tuned 26 + tuned-ppd 24 …), Hoeen
  355 MB: the terminal 175, and nine services of ours at 17–24 MB each, about 195 MB (Air Share 24, RGB server 20,
  RGB settings 19, fans 19, network profile 19, batteries 19, updates 19 + notifications 19, guard 17), all running
  whether the computer has the hardware or not.
- **CPU at rest**: 0.57 % of all cores over 3 minutes. GNOME Shell with our extensions 0.23 % of one core, without any
  0.17 %. About 420 context switches/s in all (dbus-broker 26/s, logind 12/s, the guest agent 10/s).
- **Network at rest**: 3 KB each way in 3 minutes.
- **Boot**: 8.8 s to the desktop (kernel 0.6, initrd 1.3, userspace 6.9).
- **Services**: 37 of the system and 60 of the user running; timers: Fedora's (countme, tmpfiles, logrotate,
  fstrim, raid-check), Universal Blue's flatpak updates, rpm-ostree's automatic, Hoeen's backup (hourly).
- **Disk**: the image 10.8 GB (Universal Blue's base 7.55 GB; ours adds 2.4 GB of packages: Wine 2.1 GB of it —
  wine-core 1.5, wine-mono 0.3, Gecko and MinGW 0.3 —, Stockfish 0.1; our apps, extensions and theme 119 MB, GNOME
  Settings with our pages 119 MB). In the VM: ostree's store 9.9 GB (with the deployment to go back to), /var 0.5 GB,
  the journal 200 MB.
- **Apps** (PSS, open and untouched): 146–277 MB each with GTK's GPU renderer in the VM; on the host's RTX 3060 (an
  isolated test shell, GTK's Vulkan renderer) Text Editor 159 MB and Files 164 MB; with `GSK_RENDERER=cairo` 42 and
  50 MB (in the VM 42 and 46). Chess and Fusion, already on cairo, 40 MB; Vitals 60 MB. At rest they use no CPU,
  except Clock (2.3 % of a core: its second hands) and Settings (1 %).
- **Disk writes at rest**: 13.9 MB in 5 minutes (about 4 GB a day), nearly all journald (each journal line costs
  tens of KB on btrfs): 100 of 117 lines were systemd failing to start `bluetooth.service` every 3 s (the VM has no
  Bluetooth), asked for by the RGB server's Razer Bluetooth watcher. With a terminal open on a pipe
  (`curl … | bash`) it wrote 2 lines a second more ("Failed to open file /proc/N/cmdline").

Fixed after this (in the sources, then the image): the RGB server asks BlueZ without starting it
(OpenRGB-Hoeen, RazerBLEController_Linux.cpp), the terminal no longer warns about a process that ended
(BlackBox-Hoeen, src/utils/Terminal.vala). Measure the disk writes again after the next image.

After making it lean, 17 November 2026 (evening)
------------------------------------------------

`compare.py results-2026-11-17/measure.json results-2026-11-17-lean/measure.json` (same VM, same steps):

| | before | after |
|---|---|---|
| memory in use at rest (MemTotal − MemAvailable) | 1965 MB | 1475 MB (−489) |
| PSS of all processes | 1524 MB | 945 MB (−579) |
| processes | 135 | 113 |
| Hoeen's own (services and the open terminal) | 355 MB | 63 MB |
| GNOME's services / the system | 371 / 369 MB | 244 / 205 MB |
| an app open (Files, Settings, Passwords …) | 146–277 MB | 40–70 MB (Player 109: video, GPU kept) |
| disk written in 5 minutes at rest, no terminal | 13.9 MB, 114 journal lines | 5.7 MB, 17 lines |
| services running (system / user) | 37 / 60 | 33 / 51 |

What made it (Image-Hoeen README, "Kept lean"; Hardware-Hoeen README): GNOME Software's background service, ibus'
typing booster and emoji panel, tuned, fwupd at rest, the file indexer, the SIM/smart card/USBGuard services,
ModemManager and nsresourced gone or on demand; our apps and GNOME's GTK programs on GTK's cairo renderer; our services
that run all session in C (0.6–2 MB each: guard, batteries, network question, update notification), the others only
while needed (Air Share while on, RGB where something glows, fans while driven, earbuds while connected, updates a
minute after use); the BlueZ and terminal log spam fixed. `check.sh` shows which run.

Left in the VM only: Xwayland with its frames, ibus-x11 and xsettings (about 85 MB) start at login because the SPICE
agent (the VM's shared clipboard, only where QEMU gives a SPICE channel) is an X11 program; on a computer X11 starts
with the first X11 program. GNOME Shell (430 MB) draws with llvmpipe here, more than with a graphics card.

Fans and RGB in C, the login screen, 18 November 2026
-----------------------------------------------------

The fan and RGB services in C too (`fr.sh`): the RGB service 0.7 MB (PSS; the Python one 18 MB on the host), the fan
service's cgroup 1.4 MB; both answer Settings' pages and leave where nothing needs them. Found in the VM: the C RGB
service ended so quickly that systemd, which ends what is left in a service's cgroup with it, ended the `systemctl
stop` of the RGB server before it asked (the server stayed); it now waits for it (`--no-block`). And GNOME 51's login
screen runs as a user of its own (uid 60578) whose user manager reaches graphical-session.target: it started our
guard, batteries, RGB server and RGB service (its RGB server held port 6742, so the user's failed its first start at
login) and our look's setup. Those units now run only in people's sessions (uid 1000–59999, as the network question,
update notification and backup already did).
