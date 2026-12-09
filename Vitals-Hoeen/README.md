Vitals Hoeen
=================================

Fork of [Vitals](https://github.com/corecoding/Vitals) whose dropdown is built from GNOME Shell's own quick settings widgets, so the [MacTahoe](https://github.com/vinceliuice/MacTahoe-gtk-theme) shell theme draws it exactly like its quick settings (accent color and light/dark variant included):

- one glass tile per sensor group, with the live group value as subtitle; the tile or its arrow slides open the sensor list
- a tile's icon lights up while one of its sensors is pinned to the top bar
- processor and memory load as slider style meters
- refresh, system monitor and preferences as round buttons in the top row
- fans by the names Hardware Hoeen's fan service gives them in GNOME Settings ("CPU Fan", "System Fan 1" …, also when renamed
  there), else named by the same rules instead of the chip's name ("it8689_90040607 fan2"); the sensor keys stay the hardware
  names, so pinned fans and widgets keep working. The fans that turn come first, the ones not connected (0 RPM) last, dimmed,
  under a "Not Connected" heading
- a **gaming overlay** like MSI Afterburner's: while a game is in front, a small glass card in its top left corner
  (of the monitor in full screen, of the picture in a window) shows the frame rate with the frame time, the graphics
  card (load, temperature, power, video memory), the processor (load, temperature) and the memory, each group in its
  Widgets Hoeen color and values in Vitals' warning colors. Games started from Steam or Lutris are recognized by the
  variables those give their games (SteamAppId/SteamGameId, LUTRIS_GAME_UUID) and Proton's `steam_app_<id>` windows;
  optionally every full screen window counts. On/off on the Gaming Overlay page of the preferences.
  The frame rate counts the frames that reach the screen, so it is at most the monitor's refresh rate. While the card
  is shown the sensors are read every second (nvidia-smi too) and the game is composited instead of scanned out
  directly, so that the card can be on top of it

- **quit games completely when closed** (off by default, on the Gaming Overlay page / in GNOME Settings under Games):
  some games, Proton and Wine ones in particular, keep running in the background after their window was closed and
  Steam still shows them as running. With it on, 20 seconds after the last window of a game from Steam or Lutris closed
  (a launcher handing over to the game opens a new one before), every process of that game (those with its
  SteamGameId / SteamAppId / LUTRIS_GAME_UUID: the game, Proton, Wine's server, Steam's launch wrapper; never the Steam
  client) is asked to end, and killed 5 seconds later if still there (`games.js`)
- the **battery** group also lists wireless devices (mouse, keyboard, headphones, game controllers ...) with their
  level as UPower knows them, and how long they still last where Hardware Hoeen's battery service estimates it
  ("Estimating" until the level has dropped a little); earbuds also with their **Left**, **Right** and **Case**
  batteries where the battery service reads them (Soundcore, Galaxy Buds, Sony, AirPods, Fast Pair). Without a battery
  of its own the computer's group value is the lowest level. A device that went away keeps its last reading, grayed out

- the settings are a page of GNOME Settings (Vitals, from Hardware Hoeen's build of it): the Preferences button in
  the menu and the extension's settings open it there; without that page the extension's own window opens as before
- `show-in-panel`: off, the sensors stay out of the top bar while Vitals keeps measuring for the widgets that show
  them (Hoeen's default; the first start's setup asks)

![Vitals Hoeen](vitals-hoeen.png)

Sensors, preferences and the top bar work as in upstream Vitals. The fork has its own UUID (`Vitals-Hoeen@rettungsreifen`) but keeps the `org.gnome.shell.extensions.vitals` settings schema, so an existing Vitals configuration carries over. Disable the original Vitals while using this one.


The system monitor: the Vitals app
----------------------------------

`app/` is Vitals' own system monitor, in place of GNOME's (package `hoeen-vitals`, `app/install.sh`): Vitals' "System
Monitor" button opens it, and a click on a Vitals widget opens it on that widget's group (`hoeen-vitals GROUP`).

- On the left Vitals' groups in the order of its menu, with its icons in the colors of the Vitals widgets and each
  one's value now: processor, memory, graphics, temperature, fans, voltage, system, network, storage, battery. A
  group without anything to show (no fans, a VM's sensors) is left out, as in Vitals' menu.
- On the right the chosen group: its value, its graph of the last minutes in its color, its numbers, and
  - for the processor, memory, storage and network: the processes (% CPU and CPU time, memory, bytes written and
    read, connections), an app's together as one row with their values added up and their number, opened with its
    arrow or a double click (an app is what GNOME started it as: systemd's unit of the app, which everything the app
    starts stays in, as Firefox's, VS Code's or a terminal's many processes; or a program of an installed app started
    elsewhere; a service's processes are one row too, the kernel's threads another), sorted by the clicked column
    (an app's processes among themselves), searchable (Ctrl+F: an app shows when one of its processes matches), all
    or only yours; quit one or all of an app's (✕ or Delete) or inspect it (ⓘ, or a double click on a process; an
    app's ⓘ shows its main process),
  - for temperatures, fans and voltages: every sensor of the kernel's hwmon chips, under what the chip is
    (Processor, Mainboard, NVMe SSD, Memory Module …); fans and temperatures by the names they have on GNOME
    Settings' Fans page (Hardware Hoeen's fan service), else named as Vitals names them,
  - the graphics card (NVIDIA through nvidia-smi, AMD through its driver): load, temperature, memory, power, fan,
    clock; the batteries UPower knows (mice, keyboards, headphones); disks and network interfaces; load, uptime.

Install from this checkout:

    ./install.sh

(it compiles the settings schema, links this checkout and enables the extension, in place of Vitals MacTahoe, its
earlier name). Log out and back in (Wayland cannot reload the shell in place), then:

    gnome-extensions disable Vitals@CoreCoding.com

The rest of this README is upstream's.

Vitals
====================================

Vitals is a GNOME Shell extension for displaying your computer's temperature, voltage, fan speed, memory usage, processor load, system resources, network speed and storage stats in your GNOME Shell's top menu bar. This is a one stop shop to monitor all of your vital sensors. Vitals uses asynchronous polling to provide a smooth user experience.

![How it works](https://raw.githubusercontent.com/corecoding/Vitals/main/howtouse.gif)

## Installation

### 1) Install support packages

#### Ubuntu/Debian

    sudo apt install gnome-shell-extension-manager gir1.2-gtop-2.0 lm-sensors

#### Fedora

    sudo dnf install libgtop2-devel lm_sensors

#### Arch/Manjaro

    sudo pacman -Syu libgtop lm_sensors gnome-icon-theme-symbolic gnome-icon-theme git

#### openSUSE

    sudo zypper install libgtop-devel

### 2) Install extension

#### Ubuntu/Debian

#### &nbsp;&nbsp;&nbsp;&nbsp;Open the Extension Manager (installed above), search for Vitals and click Install.

#### Fedora

##### &nbsp;&nbsp;&nbsp;&nbsp;Visit [Gnome Extensions website](https://extensions.gnome.org/extension/1460/vitals/), search for Vitals and click switch (power on) icon.
##### &nbsp;&nbsp;&nbsp;&nbsp; [<img src="https://raw.githubusercontent.com/andyholmes/gnome-shell-extensions-badge/master/get-it-on-ego.svg?sanitize=true" alt="Get it on GNOME Extensions" height="100" align="middle">][gextension]

#### Arch/Manjaro

    git clone https://aur.archlinux.org/gnome-shell-extension-vitals-git.git/
    cd gnome-shell-extension-vitals-git

    # always verify content before installing
    less PKGBUILD
    makepkg

    # example filename, different each release
    pacman -U gnome-shell-extension-vitals-git-v52.0.4.r0.gb446cfc-1-any.pkg.tar.zst

### 3) Activate after installation

#### Ubuntu/Debian/Fedora

##### &nbsp;&nbsp;&nbsp;&nbsp;At this point, Vitals should be running. If you reversed steps 1 and 2 above, you will need to restart your session by logging out and then back in.

#### Arch/Manjaro

##### &nbsp;&nbsp;&nbsp;&nbsp;Open the Extensions application and toggle on Vitals

## Beta testing

##### Advanced users requesting bug fixes or asking for new features may occasionally be asked to help QA.

### 1) Remove existing copy of Vitals

##### &nbsp;&nbsp;&nbsp;&nbsp;Remove existing copy of vitals - expert users only!

    rm -rI ~/.local/share/gnome-shell/extensions/Vitals@CoreCoding.com

### 2) Clone from GitHub

    mkdir -p ~/.local/share/gnome-shell/extensions
    git clone https://github.com/corecoding/Vitals.git ~/.local/share/gnome-shell/extensions/Vitals@CoreCoding.com -b develop

### 3) Compile Schemas

    glib-compile-schemas --strict ~/.local/share/gnome-shell/extensions/Vitals\@CoreCoding.com/schemas/

### 4) Activate develop version

#### Ubuntu/Debian/Fedora

##### &nbsp;&nbsp;&nbsp;&nbsp;You will need to restart your session by logging out and then back in.

#### Arch/Manjaro

##### &nbsp;&nbsp;&nbsp;&nbsp;Open the Extensions application and toggle on Vitals

## Sensors for other extensions

Other GNOME Shell extensions can show Vitals' sensors without reading them again (Widgets Hoeen's Vitals widget does):

```js
const vitals = Main.extensionManager.lookup('Vitals-Hoeen@rettungsreifen')?.stateObj;
if (vitals?.sensorApiReady()) {
    const id = vitals.watchSensors(['_processor_usage_', '__temperature_max__'], readings => {
        // the readings that changed: {key, label, value (text as in the menu), number, format, type, style}
    });
    vitals.readings(['_processor_usage_']);  // the latest readings
    vitals.sensorList();                     // every sensor: {key, label, type}
    vitals.sensorIcon('temperature');        // the group's icon
    vitals.unwatchSensors(id);
}
```

Watched sensors are read with the panel's, also while the menu is closed. Watching ends when Vitals is disabled; watch again
when it is enabled (`Main.extensionManager`'s `extension-state-changed`).

## Credits
Vitals was originally forked from [gnome-shell-extension-freon](https://github.com/UshakovVasilii/gnome-shell-extension-freon). I was having trouble finding an up to date, resource friendly and fully featured system monitoring tool. My biggest pet peeve was random system delays because of I/O blocking polls, and thus, the idea for Vitals was born! It has been refactored several times over, so most of the code is new or different.

## Icons

### Original Theme
* (voltage|fan)-symbolic.svg - inherited from Freon project.
* (system|storage)-symbolic.svg - from Pop! OS theme.
* temperature-symbolic.svg - [iconnice studio](https://www.iconfinder.com/iconnice).
* (cpu|memory)-symbolic.svg - [DinosoftLabs](https://www.iconfinder.com/dinosoftlabs).
* network\*.svg - [Yannick Lung](https://www.iconfinder.com/yanlu).
* Health icon - [Dod Cosmin](https://www.iconfinder.com/icons/458267/cross_doctor_drug_health_healthcare_hospital_icon).

### GNOME Theme
* (battery | storage)-symbolic.svg - from [Adwaita Icon Theme](https://gitlab.gnome.org/GNOME/adwaita-icon-theme).
* (memory | network* | system | voltage)-symbolic.svg - from [Icon Development Kit](https://gitlab.gnome.org/Teams/Design/icon-development-kit).
* fan-symbolic.svg - inherited from [Freon](https://github.com/UshakovVasilii/gnome-shell-extension-freon) project, with mild modifications.
* (temperature | cpu)-symbolic.svg - designed by [daudix](https://github.com/daudix).

## Disclaimer
Sensor data is obtained from the system using hwmon and GTop. Core Coding and the Vitals authors are not responsible for improperly represented data. No warranty expressed or implied.

## Development Commands

| Description | Command |
| --- | --- |
| Launch preferences | `gnome-shell-extension-prefs Vitals@CoreCoding.com` |
| View logs | ``journalctl --since="`date '+%Y-%m-%d %H:%M'`" -f \| grep Vitals`` |
| Compile schemas | `glib-compile-schemas --strict schemas/` |
| Compile translation file | `msgfmt vitals.po -o vitals.mo` |
| Launch Wayland virtual window | `dbus-run-session -- gnome-shell --nested --wayland` |
| Read hot-sensors value | `dconf read /org/gnome/shell/extensions/vitals/hot-sensors` |
| Write hot-sensors value | `dconf write /org/gnome/shell/extensions/vitals/hot-sensors "['_memory_usage_', '_system_load_1m_']"`<br/>This value configures the list of sensors that show up in the panel. To specify a sensor name, click on the extension to show the drop-down menu, then take the category label and the label of the individual sensor, convert them to `snake_case`, and format them like this: `_category_sensor_`.|

## Donations
[Please consider donating if you find this extension useful.](https://corecoding.com/donate.php)

[gextension]: https://extensions.gnome.org/extension/1460/vitals/
