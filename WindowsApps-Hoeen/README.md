Windows Apps Hoeen
==================

Apps made for Windows on Hoeen, installed and started like any other app, without Wine showing itself:

- **Double-click an installer** (`.exe` or `.msi`): a window shows the program's name, maker, version and icon (read
  from the file with pefile) and offers **Install** or **Open Without Installing** (a portable program), with a word
  on trust: like on Windows, a Windows app can read and change your documents.
- **One Windows drive** for all apps, like on Windows (`~/.local/share/hoeen-windows`, a Wine prefix): made quietly
  ahead while the first start's setup goes on, as soon as it made the account (it starts
  `hoeen-windows-prepare@USER.service`, which makes the drive as that user without a display or session, after the
  user's folders, in their language; if it isn't done when the setup is, the setup's last page asks to wait a moment),
  else at the first login (`hoeen-windows-prepare.service`, only for people's accounts, not GDM's), so the first
  installation doesn't wait for it; one process at a time makes it (the drive's lock: an installer opened meanwhile
  waits for it); Wine's .NET and web views come from the system's wine-mono and wine-gecko, so Wine never asks to
  download them; no debugger windows when a program crashes. Only C: is mapped: Windows apps reach the user's
  Documents, Downloads, Desktop, Pictures, Music and Videos through it (Wine links them into `C:\users`), not the
  whole file system (Wine's usual Z:). An installer gets its own folder as a drive of its own (I: …) while it runs, so
  it finds the files beside it.
- **Apps among the others**: what an installer puts in the Start menu is taken over as apps
  (`~/.local/share/applications/hoeen-windows`, desktop ids `hoeen-windows-<name>.desktop`, category
  `X-Hoeen-Windows`) with their names and icons; uninstallers, read-me files and web links are left out. Wine's own
  menus and file types go into the drive's folder, never among the user's apps. A launcher runs its program through
  `hoeen-windows-apps --run <launcher>`; what a program adds to the Start menu later is taken over when it ends.
- **Done when the installer is**: an installation counts as finished once the installer ended and its launchers and
  uninstall entry stay the same for a look more (every two seconds), also when it started the app it installed (Steam
  does), which keeps Wine busy until it is closed. Wine's output goes into the drive's log
  (`hoeen/logs/wine.log`, errors only), never through a pipe a started app could keep open.
- **The dock's icon**: Wine names a window after its program (`steam.exe`, `steamwebhelper.exe`), and the dock finds
  the app by that name; hidden launchers (`hoeen-windows-<app>--<program>.desktop`, NoDisplay) give every other
  program in the app's folder the app's name and icon, also programs that come later (looked for every 15 seconds
  while a Windows app or this app runs: Steam fetches its `steamwebhelper.exe` when it first starts).
- **The desktop**: a launcher an installer puts there (Wine writes it into the desktop folder itself) is turned into
  one of ours, with its real icon and marked trusted, so the first double-click doesn't ask whether to trust it; it
  goes with the app when it is uninstalled. A shortcut on the user's own desktop (Spotify's; Steam's is on the
  desktop of all users) is in the desktop folder too, as `Spotify.lnk` (`C:\users\<name>\Desktop` is that folder):
  the launcher runs it, as Windows would, with its arguments and working folder (Wine's own launcher for it runs the
  program alone), and it is hidden (the folder's `.hidden`, which Files and the desktop follow), so the app shows
  once.
- **Hoeen's look**: Windows programs (installers, dialogs, the classic ones' controls) look like the desktop's apps,
  light or dark as it is: Hoeen's Windows theme (`../Image-Hoeen/wine/hoeen-theme.py`, made from Wine's own Light
  theme: MacTahoe's colours, round buttons) with Windows' colours, Inter for Windows' fonts and 125 % text (Windows'
  8-point dialog text beside the desktop's 11 points; times the desktop's text scaling) imported into the drive before
  a program starts, when the desktop's style changed. Newer apps (Spotify, Steam) draw themselves; they are told light
  or dark (`AppsUseLightTheme`).
- **The app itself** (without a file) lists the installed Windows apps: open one, or uninstall it with its own
  uninstaller (the uninstall entries an installation brought are known by comparing Windows' "Apps & Features" list
  before and after it; `apps.json` in the drive's folder keeps them). An app without an uninstaller only loses its
  launchers; its files stay on the drive. Also the way to the drive in Files.

Wine is Fedora's 64-bit build in the Hoeen image (WoW64: 32-bit Windows programs run without 32-bit Linux
libraries), without `wine-desktop`; the image adds an SELinux rule Wine's 32-bit part needs on a composefs `/usr`
(`../Image-Hoeen/image/selinux/hoeen-wine.cil`: without it every 32-bit program ends at once), Wine's media controls
with what apps that use them need and the text colours a dark theme needs (`../Image-Hoeen/wine/hoeen-wine.patch`:
Spotify ends at once without; static texts and tabs stayed black), and the themes. On Arch the package depends on
`wine`, `wine-mono` and `wine-gecko`, and Windows programs keep Wine's look.

**The drive keeps up with Wine**: it runs the copies of Wine's DLLs it got when it was made, and Wine brings it up to a
new version only when its `wine.inf` has another date, which on an atomic system never happens (all of `/usr` has the
same date), nor when the image patches a DLL. So the drive notes which Wine it was brought up to (`wine-stamp`:
`wine.inf` and the image's Wine build, `/usr/share/hoeen-windows/wine-build`) and is updated (`wineboot --update`,
quietly, half a minute) before a program starts when that changed and no Windows program runs. Only `wineboot` runs
without the display (so Wine shows no window while it works), and it is waited for until the drive is quiet: Wine's
desktop process started with it would leave the programs started right after without a display.

**Games run as with Proton**: Proton makes Windows games fast with DXVK (Direct3D 8 to 11) and VKD3D-Proton (Direct3D
12), which turn Direct3D into Vulkan; the image brings their releases (`../Image-Hoeen/Containerfile`, stage `games`,
checked against their digests), and the drive gets them when the computer has a graphics card with Vulkan (AMD,
Intel, NVIDIA; a virtual machine's or none: Wine's own Direct3D): their DLLs in `C:\windows\system32` and `syswow64`,
preferred to Wine's, again after Wine brought the drive up to a new version. Wine waits through the kernel (ntsync:
the image loads the module and lets users open it). Steam's installer for Windows is answered with Steam for Linux
(Software, from Flathub), which runs Windows games with Proton itself.

**Before installing, what won't work** (`hoeenwindows/compat.py`): drivers (a program for Windows' kernel, a driver
package beside the installer), games whose anti-cheat shuts Linux out (Riot Vanguard, FACEIT, Fortnite, …), the
hardware makers' drivers and control centers (Hoeen brings the drivers; RGB lighting is in Settings), virus scanners,
cleaners and virtual machines, programs for ARM Windows and 16-bit ones: the install window says why and offers
"Install Anyway". Programs with a version for Hoeen (Discord, Spotify, VS Code, OBS, …) are pointed to Software.

**Elsewhere on the desktop**: "Windows (C:)" in Files' sidebar (the drive), "Uninstall" in a Windows app's menu in the
app grid and the dock (`hoeen-windows-apps --uninstall <desktop id>`: asked and done as in the list of apps; Widgets
Hoeen adds the item), and the tray icons Windows apps make in the top bar (Tray Hoeen).

Run from the checkout: `./hoeen-windows-apps [installer.exe]`.
