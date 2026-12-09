Image Hoeen
===========

Hoeen OS on Fedora: a bootable system image (Fedora Atomic with bootc) on Universal Blue's GNOME image
(`ghcr.io/ublue-os/silverblue-main`), which brings the video and audio codecs Fedora itself leaves out. Updates of
such a system come as a whole image, made before and tested; the one before stays in the boot menu.

This is the proof of concept of Hoeen's move from Arch to Fedora: the image is built from what the Arch packages
already are, and shows what works on Fedora and what needs work.

- `build.sh` builds the image `localhost/hoeen:latest` with podman, as your user (no root), gently: compiling with
  half the cores (`JOBS=…` to change) and at most half the RAM per build step (`BUILD_MEMORY=…`), after a build
  with all cores and no limit froze the computer:
  - our apps, extensions, theme and defaults come from the packages `../build-repo.sh` made (only files, they run on
    Fedora as they are: `work/payload`);
  - what has to be compiled for Fedora is built in the Containerfile's stages from its sources: GNOME Settings
    (Fedora's own recipe with our pages, `build/settings-spec.py`), the first start's setup (Fedora's recipe with
    `gnome-initial-setup/`: a page that asks for the desktop's widgets and Vitals in the top bar, both off until then,
    the time zone map as continents on the glass, `make-map.py`, the account early, so that the user's Windows drive
    is made while the pages after it are gone through (its last page waits for it if needed), and its top bar in
    MacTahoe's look; `build/setup-spec.py`; the source from Fedora's build system Koji when the repositories have only
    a newer one), the terminal, the RGB server, Air Share's radio, and Wine as Hoeen needs it, from Fedora's source of the Wine the image gets: the
    DLLs `wine/hoeen-wine.patch` changes (the media controls Spotify needs, the text colours a dark Windows theme
    needs) and Hoeen's look for Windows programs, light and dark, made from Wine's own Light theme
    (`wine/hoeen-theme.py`); `image/setup.sh` puts them in place of Fedora's, Windows Apps brings drives up to them.
    When Fedora's Wine got newer than the one that stage was built for, the build stops and says so:
    `./build.sh --fresh-wine` builds it anew;
  - `image/setup.sh` makes it Hoeen: the packages our parts need (`image/packages.add`, GNOME's User Themes for the
    shell's MacTahoe theme among them), GNOME's apps we have our own of, GNOME Tour and GNOME Classic out
    (`image/packages.remove`; GNOME Online Accounts goes only after our GNOME Settings is in, as Fedora's needs it and
    GNOME Shell needs Settings: taken out before, it took the shell and User Themes with it; the build stops when
    something of the desktop is missing or GNOME Tour is back), what pacman's hooks do on Arch done once (dconf,
    schemas, icon caches, file types and which apps open them, the hidden apps), the services switched on, an SELinux rule for Wine's 32-bit part
    (`image/selinux/hoeen-wine.cil`: composefs makes the kernel check its execmod as kernel_t too);
  - and makes it Hoeen OS, not Fedora: Fedora's logos swapped for Fedora's neutral `generic-logos` (what Fedora asks
    of systems made from it), the name and logo in `os-release` (the first start's welcome and the boot menu take
    them from there), Hoeen's logo on Settings' About page (`build/settings-spec.py`), Hoeen's boot splash (its logo
    with a spinner like the Mac's, "Wird neu gestartet…" or "Wird heruntergefahren…" when the computer restarts or
    shuts down: `image/files/usr/share/plymouth/themes/hoeen`, its images from `image/plymouth-theme.py`, the texts
    added to Plymouth's German catalog; the initramfs is made anew with it), no logo under GDM's user list, the host
    name `hoeen`, the kernel's command line for the splash, without systemd's lines at shutdown
    (`image/files/usr/lib/bootc/kargs.d`); the first start's setup in Hoeen's look (it runs as a user GDM makes anew
    each time: MacTahoe's libadwaita theme is linked in right before it starts, with a glass window on top like the
    dock's, `image/files/usr/lib/systemd/user/gnome-initial-setup.service.d` and
    `image/files/usr/share/hoeen-initial-setup/gtk.css`, its top bar's quick settings in MacTahoe's shell theme with
    the same glass, `image/files/usr/share/gnome-shell/theme/hoeen-initial-setup.css`, and a polkit rule that lets
    it start the making of the new user's Windows drive, `image/files/usr/share/polkit-1/rules.d`; its dconf
    profile, `image/files/etc/dconf/profile`, adds Hoeen's settings (dark) and the database `hoeen-setup`: the login
    screen's blurred wallpaper behind the glass), Fedora's `background-logo` extension out.
  - `--pull` takes the newest base image, `--base IMAGE` another one. The base is `silverblue-main:45` (Fedora 45,
    GNOME 51 like ours; Universal Blue makes it anew every day): the next Fedora by its number in `Containerfile` and
    `Containerfile.parts` (its `beta` tag is the next Fedora's while that is being made, and stands still after).
- `./build.sh --nvidia` also builds the image for computers with an NVIDIA graphics card
  (`localhost/hoeen-nvidia:latest`, `Containerfile.nvidia`): the image with NVIDIA's open driver on top, in one layer
  of its own (all others are the normal image's, so switching and updates bring only what changed). The driver is
  Universal Blue's build for the image's exact kernel (`ghcr.io/ublue-os/akmods-nvidia-open:main-45-<kernel>`,
  signed with its key), put in by its own installer, as Universal Blue's image template does since it retired its
  NVIDIA images (November 2026). It serves the cards from Turing on (GeForce GTX 16, RTX 20 and newer); older ones
  keep Fedora's own driver. Hoeen's software update service (Hardware Hoeen's `hoeen-updated`, GNOME Settings → System
  → Software Update) switches a computer with such a card to it by itself, as an update; with Secure Boot it asks for
  the driver's key at the next start. `./publish.sh --nvidia` publishes it; GitHub's workflow builds and publishes
  both.
- The image's last stage is layered by how often things change: the base (`image/setup-base.sh`: packages, Wine,
  the name, the boot splash and its initramfs, about 2.5 GB) first, then GNOME Settings and the first start's setup,
  then our parts (the payload) and the quick rest (`image/setup.sh`). A change of our apps rebuilds and sends only
  the last layers (a few hundred MB), not the base.
- `vm.sh disk` makes a VM disk of it with bootc-image-builder (asks for your password: that needs root), `./vm.sh`
  starts it (user and password from `../VM-Hoeen/vm.conf`), `./vm.sh fresh` from the disk as it was made,
  `--no-gl` without 3D acceleration (then `qmp.sock` takes screenshots). `./vm.sh update` brings the image built last
  into the running VM without a new disk: through a local registry (podman's container `hoeen-registry`,
  127.0.0.1:5000; the VM reaches it as 10.0.2.2:5000) only the changed layers go over, the VM switches to them and
  restarts, and its Software Update page finds the next pushes as updates. The VM does that with the image's
  `/usr/libexec/hoeen-vm-update`, the one program SELinux lets QEMU's guest agent run unconfined (it may not run
  rpm-ostree itself); a VM made from an older image lacks it and needs a new disk once. `vm.sh disk`
  fetches through it too (root's podman keeps the layers it has). The VM has a second, empty disk (`data.qcow2`) for
  the drives inside a computer (the file systems tested on it: Hardware Hoeen's README, Drives).
- `iso/`: the installer. `iso/build-iso.sh VERSION` makes `work/iso/hoeen-os-VERSION-x86_64.iso` (1.3 GB) from
  Fedora's network install image (Everything netinst, pinned by its checksum) with `iso/hoeen.ks` (Anaconda fetches
  `ghcr.io/hoeenos/hoeen:latest`, `ostreecontainer`; then `bootc switch --enforce-container-sigpolicy`, so updates
  need Hoeen's signature) and `iso/updates/` (Anaconda's updates image: no user or root page, since the first start
  makes the user; Hoeen's name, logo and wallpaper). Without root: mkksiso's mkefiboot needs loop devices, so the
  changed boot menu goes into Fedora's UEFI boot image with mtools instead. A release gets it from
  `.github/workflows/iso.yml`. An offline ISO with the image in it would be about 6 GB, more than a release file may be.
- `vm-tests/`: things for testing in the VM that are not part of the image. `vm-tests/notifications`: a launcher on
  the desktop for each kind of desktop notification (normal, low, critical, buttons, resident, transient, image,
  sound, progress, many at once, long text, an app's own, Do Not Disturb), installed into the VM user's home with its
  `install.sh`; what each should do in its README.
- Publishing: `./publish.sh` puts the image built last up as the update of every Hoeen, signed with Hoeen's key
  (sigstore, as Universal Blue signs its images), at `ghcr.io/hoeenos/hoeen:<version>` and then `:latest`;
  `--nvidia` the NVIDIA image as `ghcr.io/hoeenos/hoeen-nvidia`. The version is Fedora's and the build's time
  (`45.20261209.0156`; `HOEEN_VERSION=…` for another), in the image's label `org.opencontainers.image.version` with
  its other labels (the Containerfile's end: Universal Blue's are overwritten, its `quay.expires-after` too). GitHub
  does the same after each push to `main` that changes the image, every Tuesday and by hand
  (`../.github/workflows/image.yml`: `ci/payload-packages.sh` builds the payload's packages in an Arch container,
  `HOEEN_LAYER_CACHE` keeps the layers of unchanged steps in `ghcr.io/hoeenos/hoeen-cache`, so they stay the same
  and updates small). Installed systems take an image from there only with that signature: its public key is
  `image/files/etc/pki/containers/hoeen.pub`, setup.sh adds a `sigstoreSigned` entry for `ghcr.io/hoeenos` to
  `/etc/containers/policy.json`, `image/files/etc/containers/registries.d/hoeen.yaml` says where the signatures are.
  The private key is `~/.local/share/hoeen-signing/hoeen.private` with its passphrase beside it (`HOEEN_SIGNING` for
  another folder), and the repository's secrets `SIGNING_KEY` and `SIGNING_PASSPHRASE`: keep a copy of it somewhere
  safe, without it no installed Hoeen takes an update any more.
- Signed updates in the VM: `vm.sh` signs every push to the local registry with a key of its own, made once
  (`~/.local/share/hoeen-signing/hoeen-vm.*`, never Hoeen's), and hands the VM its public key: from then on the VM
  follows `ostree-image-signed:docker://10.0.2.2:5000/hoeen:latest` and refuses an image without that signature ("A
  signature was required, but no signature exists"). `./vm.sh online` lets the VM follow `ghcr.io/hoeenos/hoeen`
  instead, as an installed Hoeen does (the image's `hoeen-vm-update --online`: it adds the policy entry itself, as a
  VM whose `/etc/containers/policy.json` was changed keeps its own in ostree's merge of `/etc`), and restarts it: from
  then on its Software Update page finds what GitHub publishes.
- Kept lean (measured in the VM: `vm-tests/measure`; setup.sh, setup-base.sh, `image/files`, Desktop-Hoeen's
  `defaults/10-hoeen-lean`): GNOME's session no longer starts GNOME Software's background service (102 MB; Hoeen's
  update service and Universal Blue's timers do the updates, Software starts when opened), the file indexer, the SIM
  card, smart card and USBGuard services; Mozc doesn't start X11 at every login (Xwayland comes when an X11 program
  does); no ibus emoji panel (GTK's own stays) and no ibus-typing-booster; power profiles from power-profiles-daemon
  (C) instead of tuned and tuned-ppd (Python, 50 MB); ModemManager only where a modem is (a udev rule), no systemd-
  nsresourced; fwupd ends a minute after its last use; the overview's search asks neither Firefox nor GNOME Software
  (they would start and stay); GNOME Settings, Nautilus (the file chooser), the portals and GNOME Software draw with
  GTK's cairo renderer, as our apps do (no graphics driver in each: about 115 MB less per open app). The initramfs
  (`image/files/usr/lib/dracut`, built in setup-base.sh) leaves out the graphics drivers whose firmware is big (234 →
  88 MB; until the system loads the driver, the boot screen uses the firmware's framebuffer), and its firmware,
  modules and microcode are deleted right before the switch to the system: Linux 7.x keeps the initramfs in memory
  after systemd detached it (idle threads pin it, systemd issue 43911), 305 → 101 MB until a kernel with the fix. Hardware Hoeen's
  services that run all session are in C (built in the stage `native`, over the payload's Arch-built ones).
- The firewall: Hardware Hoeen's zones, `hoeen-public` as firewalld's default (setup.sh); a new network is asked
  about (Hardware Hoeen's `hoeen-network-profile`). systemd's GPT auto-mounter is off
  (`/etc/systemd/system-generators/systemd-gpt-auto-generator` → /dev/null): where /boot is part of the system's
  partition (`bootc install`), its automount of the EFI partition took /boot away at shutdown before a staged update
  was put in place, and the update was lost.

Needs: `sudo pacman -S podman`, and about 25 GB free for building (the base image alone is about 9 GB) plus the VM
disk.

The proof of concept passed (October 2026): the image boots in the VM with GNOME 51, our extensions, apps and
GNOME Settings. What it showed: Universal Blue's image brings Firefox as a package (`org.mozilla.firefox.desktop`:
our defaults are renamed to it; its profile hash is asked from Firefox while the image is built) and no Flatpaks;
Fedora 45 has libical 3 (Calendar and Reminders take 3 or 4) and Python 3.15; bootc-image-builder didn't take the
Fedora 45 beta, the image installed itself onto the disk instead (then the first start asks for the user). Not
testable in a VM: AirDrop, RGB devices, fans, NVIDIA.
