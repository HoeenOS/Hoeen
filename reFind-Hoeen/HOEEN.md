reFind-Hoeen
============

Hoeen's boot menu in the look of EvenBetter rEFInd (this folder: MorgenWebDigital's fork of refind-theme-regular, its
dark theme), for GRUB.

Hoeen keeps GRUB as its boot loader, not rEFInd: Fedora signs GRUB (Secure Boot, and so the anti-cheat of games like
Fortnite, keep working), and GRUB reads ostree's boot entries itself, so every update and rollback appears in the menu
without help (rEFInd can't read those entries, Boot Loader Specification type 1). What the theme looks like is made
for GRUB instead:

- What GRUB shows:
  - **Hoeen alone on the computer:** only Hoeen's logo (the plain white one,
    `../Desktop-Hoeen/branding/hoeen-logo-white.svg`) on black for a second, where and as big as the boot splash shows
    it next, then Hoeen starts: no menu, no text. A key in that second shows the menu under the logo, with the previous
    version of the system (ostree's rollback). It is GRUB's menu with a black box over the entries that GRUB hides when
    a key stops its countdown (Fedora's signed GRUB draws pictures only in its menu: it has no background picture
    command and loads no modules with Secure Boot). GRUB clears the screen when it starts the system: black until the
    boot splash.
  - **Other systems on the computer** (Windows, other Linux systems): the menu for five seconds, every entry with its
    system's icon from this theme (`icons/256-96/os_*.png`; Hoeen's is its logo), the chosen one white in the theme's
    thin white frame. GRUB hands an other system over to its own boot loader (Windows Boot Manager, the other
    system's shim or GRUB or systemd-boot), as the firmware's boot menu would.
  - Both in Source Code Pro ExtraLight (the theme's font), grey, on pitch black, the keys at the bottom as rEFInd shows
    them. GRUB lists the entries one under the other (rEFInd in a row).
- `hoeen/make-grub-theme.py` makes it (the boot logo, both menus, the icons at the size the menu shows them, the
  frame, the fonts). The image builds it (`../Image-Hoeen/Containerfile.parts`, stage `grubtheme`, cached like the
  other compiled parts) into `/usr/share/hoeen-grub-theme`.
- `hoeen-grub-theme.service` (`../Image-Hoeen/image/files/usr/libexec/hoeen-grub-theme`) at every start: looks for
  other systems on the computer's EFI system partitions (read-only; another Linux system is named by its os-release
  when its GRUB says where its root is, else by its folder), puts the theme and the icons needed into
  `/boot/grub2/themes/hoeen`, switches the graphics on in `/boot/grub2/console.cfg` and writes what GRUB shows into
  `/boot/grub2/hoeen.cfg` (read by `/usr/lib/bootupd/grub2-static/configs.d/12_hoeen.cfg` right after Hoeen's
  entries; on a system installed before that file it goes into `custom.cfg`). It writes only what changed, and leaves
  a console.cfg or custom.cfg of someone else's alone. Fedora's signed GRUB has the graphics menu, PNG and fonts built
  in, so it works with Secure Boot.
- ostree's boot entries carry no class, and GRUB picks an entry's icon by its class: with other systems, the service
  adds `grub_class hoeen` to them; ostree keeps it in the entries it writes for updates (it takes a new entry's from
  the one before).
- A new other system shows up in the menu from the second start after it was installed (Hoeen finds it at the first).

The rest of this folder is EvenBetter rEFInd as it came (GPL-3.0, LICENSE), for rEFInd itself.
