Installer Hoeen
===============

**Install Hoeen**, the installer of Hoeen's live system (the ISO, `../ISO-Hoeen`): it puts Arch Linux with the Hoeen
desktop onto a whole disk. A GTK 4 / libadwaita app like Clock and Calendar, in German when the live system speaks
German:

1. welcome,
2. language, keyboard and time zone (a language brings its keyboard and time zone along),
3. the disk (whole disks of at least 20 GB, not the stick Hoeen started from; it is erased),
4. the account (full name; the user and computer names follow it until typed in themselves; password twice): its user
   is the computer's administrator,
5. a summary, and once more "erase and install?",
6. the progress (pacman's packages move the bar along; the details show everything),
7. done: restart, or what went wrong and try again.

`hoeen-install` does the work, as root (the app runs it through pkexec and hands it the settings with the password
through a pipe, never through a file):

- GPT: 1 GiB EFI system partition, the rest ext4,
- `pacstrap`: base, linux, firmware, the processor's microcode, the graphics card's drivers (NVIDIA: `nvidia-open`,
  AMD and Intel: Vulkan), `hoeen-desktop`. Arch's packages come from its mirrors (an internet connection is needed:
  the top bar connects), Hoeen's from the repository on the stick (`/opt/hoeen-repo`),
- language, time zone, keyboard (also for GNOME), the computer's name, the user in `wheel`, root locked,
- Hoeen's repository before Arch's in `/etc/pacman.conf`: on the web when `/etc/hoeen-installer.conf` names it
  (`HOEEN_REPO_URL`, set when the ISO is built), else a copy of the stick's in `/var/lib/hoeen/repo`,
- the Wi-Fi networks joined in the live system, fastfetch in new users' `.bashrc`,
- systemd-boot (with a fallback entry), GDM, NetworkManager, Bluetooth, printing, time sync, TRIM.

    hoeen-install --disks                 the disks it can install onto (JSON)
    hoeen-install --config install.json   install (- reads the settings from stdin)

The package is only for the live system: its polkit rule lets the live user run `hoeen-install` without a password.
Built by `../build-repo.sh`, put on the ISO by `../ISO-Hoeen/build.sh`.
