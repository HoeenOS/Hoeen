Epic Games Hoeen
================

Epic's games on Hoeen with Epic's own launcher for Linux (in preview since October 2026), installed and started like
one of Hoeen's apps, without a terminal.

- **Installed from Epic, at the first start:** "Epic Games Launcher" (in the Games folder) fetches Epic's AppImage
  (`launcher.epicgames.com`, the build Epic names for Fedora 43 and newer, about 190 MB) into
  `~/.local/share/hoeen-epic` and starts it. It isn't in the system image: the launcher updates itself (it replaces its
  own AppImage), which needs a place it can write. The download has to come from an epicgames.com address and be an
  AppImage, else nothing is installed. After that the entry starts the launcher at once; its window belongs to the
  entry in the dock (`StartupWMClass=EpicGamesLauncher`).
- **The sign-in works:** the browser hands the sign-in back with a `com.epicgames.launcher://` link, which an AppImage
  can't register for itself (Epic's support page has people run it once with `sudo` for that, which on Hoeen's
  read-only `/usr` goes nowhere). The entry takes these links (hoeen-defaults makes it their default app) and passes
  them on to the launcher.
- **Its own icon:** until it is installed the entry shows a game controller; then Epic's icon, read out of the
  AppImage, takes its place in the user's icons (as SVG, so it comes before the system's).
- **Windows games** run with Proton, which the launcher fetches itself before the first one (GE-Proton, about 500 MB,
  in `~/.local/share/com.epicgames.eglv2`). What it needs of the system is in the image: FUSE 3 for the AppImage,
  Vulkan, a tray (Tray Hoeen shows the launcher's StatusNotifier icon), a keyring for the sign-in.
- **Fortnite and Anti-Cheat** (the entry's menu, also from the first page): games with Easy Anti-Cheat for Linux (v2)
  check the computer when they start. The page shows each of Epic's requirements, ready or not, with what to do in
  plain words: UEFI with Secure Boot and TPM 2.0 (only in the computer's setup; Hoeen's kernel and boot loader are
  Fedora's, signed with keys on Epic's list), signed drivers, the IOMMU on without passthrough, kernel lockdown in
  integrity mode, kexec off, the BPF security module. "Set Up for Anti-Cheat" adds Epic's kernel arguments for Fedora
  (`lockdown=integrity iommu.passthrough=0 intel_iommu=on sysctl.kernel.kexec_load_disabled=1`) with
  `rpm-ostree kargs` (it asks for the password), then a restart; "Undo" takes them away. Not set for everyone: they
  cost hibernation, and lockdown holds back programs that reach the hardware directly (some RGB and fan tools), also
  without Secure Boot, where it gains nothing. Epic's anti-cheat service itself the launcher installs when a protected
  game first starts (it asks for the password); it is no kernel module.
- **Remove the Launcher** (the entry's menu): deletes the AppImage and its icon; the games and the launcher's settings
  stay, a new installation finds them again.

Not tested: a game with an Epic account, Fortnite with Secure Boot and a TPM (the test VM has neither).

Install (the package `hoeen-epic`; `hoeen-desktop` brings it on new systems):

    ./install.sh
