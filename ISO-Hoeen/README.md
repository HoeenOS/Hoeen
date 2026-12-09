ISO Hoeen
=========

Hoeen's ISO: a live system with the Hoeen desktop, to try it from a USB stick and to install it. **Install Hoeen**
(`../Installer-Hoeen`) opens by itself and is first in the dock.

It is Arch's archiso with its `releng` profile, and on top of it (`build.sh`, `overlay/`):

| | |
|---|---|
| packages | releng's (the live system's tools, firmware, the virtual machines' guest tools) and `packages.hoeen`: `hoeen-desktop`, `hoeen-installer`, graphics drivers for whatever computer it starts on |
| our repository | the one of `../build-repo.sh` (built first), in the build and on the stick in `/opt/hoeen-repo`: the installer takes Hoeen's packages from there, pacman checks their signatures with `hoeen-keyring` |
| the live user | `hoeen`, without a password, logged in straight away (GDM), no screen lock or blanking, `sudo` without a password |
| networking | NetworkManager (Wi-Fi in the top bar) instead of releng's systemd-networkd and iwd |
| language | the language, console and GNOME keyboard and time zone of the computer it is built on (`iso.conf` for others); the installer starts with them |
| updates | `HOEEN_REPO_URL` in `iso.conf`: where installed systems get Hoeen's updates (the repository on a web server). Empty: they keep a copy of the stick's repository, without updates |
| boot | UEFI and BIOS, "Hoeen" in the menus; the live system may write up to 4 GB into RAM (archiso's 256 MB is too little for GNOME). Installing needs UEFI |

Needs, once:

    sudo pacman -S --needed archiso qemu-desktop edk2-ovmf

Use:

    ./build.sh            the ISO in ~/.cache/hoeen-iso/out (asks for your password: mkarchiso runs as root;
                          downloads Arch's packages, several minutes); --no-repo takes the repository as it is,
                          --profile only makes the profile (~/.cache/hoeen-iso/profile)
    ./test.sh             the ISO in a VM (UEFI) with an empty 40 GB disk to install onto
    ./test.sh --disk      the system installed onto that disk
    ./test.sh --fresh     a new empty disk first

Onto a stick: GNOME Disks ("Restore Disk Image"), or `sudo dd if=hoeen-….iso of=/dev/sdX bs=4M status=progress
oflag=sync` (every file on the stick is lost).
