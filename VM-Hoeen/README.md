VM Hoeen
========

A virtual machine with the Hoeen desktop as a new computer gets it: Arch Linux and the package `hoeen-desktop` from
our package repository (`../build-repo.sh`, see `../Desktop-Hoeen`), nothing copied from your home folder. What the
VM lacks, a Hoeen system lacks. And it is a safe place to try things.

What is in it:

| | |
|---|---|
| Hoeen (`hoeen-desktop`) | our extensions and forks, the login screen, MacTahoe, Hoeen's default settings, GNOME Settings with our pages, Hardware Hoeen with the RGB server, the terminal, Air Share (there is no Wi-Fi radio for AirDrop in the VM), Clock, Calendar, Weather, Reminders, Notes, Vitals' system monitor, and the apps Hoeen takes from GNOME until it has its own (Files, Text Editor, Loupe, Papers, Showtime, Decibels, Snapshot, Calculator, Disks, Software) and Firefox |
| below it | Arch Linux, GNOME Shell and its services, GDM, NetworkManager, Bluetooth, printing, PipeWire, evolution-data-server, rtkit (GNOME Shell draws its frames with high priority through it: smooth animations) |
| only in the VM | your keyboard, SF Pro from your desktop (`SF_PRO=no` in `vm.conf`: Inter, as Hoeen itself has), fastfetch with your `.bashrc`'s lines, no screen blanking, the guest tools |

Not in Hoeen yet, so not in the VM: a workspace bar and a Finder of our own.

Needs
-----

KVM (this machine has it), about 12 GB of disk (the disk file is 24 GB but sparse), and once:

    sudo pacman -S --needed qemu-desktop arch-install-scripts edk2-ovmf dosfstools e2fsprogs rsync

`build.sh` builds the repository first (`../build-repo.sh`): the parts that take long to compile are taken as their
install.sh built them (GNOME Settings, the terminal, the RGB server, Air Share's radio), and it stops when one was never
built.

Use
---

    ./build.sh          builds the VM (once, a few minutes; asks for your password)
    ./run.sh            starts it, full screen (user hoeen, password hoeen; Ctrl+Alt+F: a window and back)
    ./reset.sh          back to the VM as built (what changed while it ran is thrown away)
    ./build.sh --force  builds it anew (for a new base: GNOME updates, other settings of yours)

While working on our parts:

- **Extensions and apps** (JavaScript, Python): in the VM, `hoeen-sync` takes over the checkout's current state (it is
  shared into the VM at `/mnt/hoeen`, read-only), then log out and back in.
- **Packages** (everything of ours as it would reach an installed system): `./build.sh --packages` here (the
  repository anew), then `sudo pacman -Syu` in the VM (the repository is shared at `/mnt/hoeen-repo`; pacman checks
  its signatures with hoeen-keyring).

`vm.conf` sets memory, processors, 3D (`GL=no` if the window stays black), full screen or a window (`FULLSCREEN`,
`./run.sh --window`), straight into the desktop (`AUTOLOGIN=yes`).

The VM's monitor follows QEMU's window: its size, and the refresh rate of your monitor (165 Hz). Full screen that is
your monitor pixel for pixel. **Don't choose a resolution in the VM's Settings → Displays**: GNOME keeps it (at
60 Hz) instead of following the window, and QEMU then scales a picture of the wrong size into the window, blurred and
choppy. If it happened: `rm ~/.config/monitors.xml` in the VM, then log out and back in. Animations still go through a
virtual graphics card (virgl): a little less smooth than on your desktop even so.

Ctrl+Alt+G frees the mouse from the VM; the clipboard works both ways.

What to look for
----------------

A checklist for going through the VM: what works as it should, what is missing, what we would build ourselves.

| Area | In the VM | To check / to decide |
|---|---|---|
| Logging in | our login screen | looks like on your desktop? |
| Top bar | Glass Panel's islands, Dynamic Island, battery bubble, Vitals, Air Share's switch | |
| Desktop | our widgets in their places (they go to the main monitor: the VM's monitor has another name) | every widget, editing, the gallery |
| Dock | ours (Dock Hoeen) | the gap to the bottom edge, hiding for maximized windows, as on your desktop? |
| Switching windows | ours (Coverflow Hoeen) | |
| Overview (Super) | GNOME's, blurred by Blur Hoeen | |
| Workspaces | GNOME's overview | a workspace bar of our own? |
| Effects | ours: wobbly windows, the magic lamp when minimizing | |
| Lock screen | ours (Super+L) | |
| Settings | GNOME Settings with our pages | Fans and RGB show no hardware in the VM |
| Sensors, batteries | Vitals: processor, memory, network, storage | a VM has no temperatures, fans, voltages, graphics card load or batteries: Vitals leaves those out, the battery bubble and widget have no devices |
| Terminal | ours | |
| Clock, Calendar, Weather, Reminders | ours, with their widgets | alarms ring, reminders notify |
| Files | GNOME's Files in MacTahoe | a Finder of our own? |
| Browser | Firefox | |
| Text editor | GNOME's | |
| Pictures, PDF, video, music, camera | GNOME's (Loupe, Papers, Showtime, Decibels, Snapshot) | |
| Calculator | GNOME's | |
| Activity Monitor | Vitals' system monitor (the Vitals app, behind Vitals' System Monitor button and the Vitals widgets) | |
| Notes | ours, with the Notes widget | |
| Contacts | **missing** | idea: ours (the birthdays come from them) |
| Mail, Maps | **missing** | |
| Software | GNOME Software with Flatpak | an App Store of our own? |
| First start | none | a welcome of our own? |
| Printing, Bluetooth | on (CUPS, BlueZ); no devices in the VM | |

| File | What it does |
|---|---|
| `build.sh` | the repository (`../build-repo.sh`), the disk, installing `hoeen-desktop`, the VM's own settings |
| `run.sh`, `reset.sh` | starting the VM, back to as built |
| `vm.conf` | memory, processors, 3D, full screen, the user, logging in straight away, SF Pro |
| `packages.base` | the VM's system below the desktop: Arch Linux and the guest tools |
| `guest/hoeen-sync` | in the VM: the checkout's current extensions and apps |
