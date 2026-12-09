"""Windows programs that won't work on Hoeen, known before they are installed, and those that have a better version
for Hoeen: told in the install window, which then advises against installing (it can still be done).

What can't work: whatever needs Windows' own kernel. Drivers (a .sys, a driver package beside the installer, a
program for Windows' kernel), anti-cheat systems that watch from the kernel (Riot Vanguard, FACEIT, ESEA) or whose
games shut Linux out, the hardware makers' control centers and drivers (they talk to their drivers), virus scanners,
virtual machines and tools that change Windows itself. Programs for ARM Windows and 16-bit programs from the 90s don't
run on a PC's Wine either. Some have a version for Hoeen (Linux) that runs better: GNOME Software has them.

The lists match the program's name, maker, description and file name (case left aside); the program itself is looked
at with pefile (its machine and subsystem, what it imports)."""

import os
import re

try:
    import pefile
except ImportError:
    pefile = None

# kinds, as the install window words them
KERNEL = 'kernel'          # a driver, or something that needs one
ANTICHEAT = 'anticheat'    # a game whose anti-cheat shuts Linux out
SYSTEM = 'system'          # changes or guards Windows itself
HARDWARE = 'hardware'      # a maker's drivers and control center
PLATFORM = 'platform'      # made for another kind of computer, or a very old one
NATIVE = 'native'          # there is a version for Hoeen
STEAM = 'steam'            # Steam: the Linux one runs Windows games with Proton

# (pattern, kind, what it is: shown in the window)
KNOWN = [
    # anti-cheat in Windows' kernel, or games that shut Wine and Proton out
    (r'vanguard|riot client|valorant|league of legends', ANTICHEAT, 'Riot Vanguard'),
    (r'faceit', ANTICHEAT, 'FACEIT'),
    (r'\besea\b', ANTICHEAT, 'ESEA'),
    (r'fortnite|epic games.*fortnite', ANTICHEAT, 'Fortnite'),
    (r'apex legends', ANTICHEAT, 'Apex Legends'),
    (r'rainbow six|r6 siege', ANTICHEAT, 'Rainbow Six Siege'),
    (r'\bpubg\b|battlegrounds', ANTICHEAT, 'PUBG'),
    (r'roblox', ANTICHEAT, 'Roblox'),
    (r'destiny 2', ANTICHEAT, 'Destiny 2'),
    (r'call of duty|warzone', ANTICHEAT, 'Call of Duty'),
    (r'genshin impact|honkai|zenless zone zero', ANTICHEAT, 'HoYoverse'),
    (r'xigncode|nprotect|gameguard|easyanticheat_eos_setup|battleye.*service', ANTICHEAT, None),
    # hardware: drivers and control centers
    (r'razer synapse|razer central', HARDWARE, 'Razer Synapse'),
    (r'\bicue\b|corsair utility', HARDWARE, 'Corsair iCUE'),
    (r'armou?ry crate|aura sync|ai suite', HARDWARE, 'ASUS Armoury Crate'),
    (r'msi center|dragon center|mystic light|afterburner', HARDWARE, 'MSI'),
    (r'\bg ?hub\b|lghub|logitech gaming software|logi options', HARDWARE, 'Logitech'),
    (r'steelseries gg|steelseries engine', HARDWARE, 'SteelSeries'),
    (r'geforce experience|nvidia app|nvidia.*driver|geforce.*driver', HARDWARE, 'NVIDIA'),
    (r'radeon|adrenalin|amd software|amd chipset|ryzen master', HARDWARE, 'AMD'),
    (r'intel.*(driver|graphics command|arc control)|intel driver', HARDWARE, 'Intel'),
    (r'realtek|nahimic|dolby access|sonic studio', HARDWARE, None),
    (r'\bbios\b|firmware|flash utility', HARDWARE, None),
    (r'(driver|treiber) ?(setup|install|package|paket|software)|(setup|install)\w* (for )?(the )?(driver|treiber)|'
     r'\bchipset\b', HARDWARE, None),
    # Windows itself, guarding or changing it
    (r'norton|mcafee|kaspersky|avast|\bavg\b|bitdefender|\beset\b|malwarebytes|sophos|trend micro|panda dome|'
     r'avira|windows defender|g data', SYSTEM, None),
    (r'virtualbox|vmware|hyper-v|bluestacks|nox ?player|ldplayer', SYSTEM, None),
    (r'ccleaner|iobit|advanced systemcare|driver booster|driver easy|tuneup|wise care|glary', SYSTEM, None),
    (r'media creation tool|windows 1[01] (update|upgrade)|windows update|rufus|windows assistant', SYSTEM, None),
    (r'\bwsl\b|subsystem for linux', SYSTEM, None),
    # Steam: for Linux it runs Windows games with Proton
    (r'^steam(setup|installer)?$|^steam$|valve.*steam', STEAM, 'Steam'),
    # these have a version for Hoeen
    (r'discord', NATIVE, 'Discord'),
    (r'spotify', NATIVE, 'Spotify'),
    (r'visual studio code|vscode|vs ?code', NATIVE, 'Visual Studio Code'),
    (r'google chrome|chromesetup', NATIVE, 'Google Chrome'),
    (r'firefox', NATIVE, 'Firefox'),
    (r'zoom (workplace|meetings|client|installer)|zoominstaller|zoom video communications', NATIVE, 'Zoom'),
    (r'telegram', NATIVE, 'Telegram'),
    (r'^signal$|signal (desktop|messenger)|signal-desktop|signal messenger', NATIVE, 'Signal'),
    (r'\bslack\b', NATIVE, 'Slack'),
    (r'obs[ -]studio', NATIVE, 'OBS Studio'),
    (r'\bvlc\b', NATIVE, 'VLC'),
    (r'\bgimp\b', NATIVE, 'GIMP'),
    (r'blender', NATIVE, 'Blender'),
    (r'libreoffice', NATIVE, 'LibreOffice'),
    (r'minecraft', NATIVE, 'Minecraft'),
    (r'heroic', NATIVE, 'Heroic Games Launcher'),
    (r'thunderbird', NATIVE, 'Thunderbird'),
    (r'brave ?(browser|software)|bravebrowser', NATIVE, 'Brave'),
    (r'teamviewer', NATIVE, 'TeamViewer'),
    (r'anydesk', NATIVE, 'AnyDesk'),
    (r'dropbox', NATIVE, 'Dropbox'),
    (r'nextcloud', NATIVE, 'Nextcloud'),
    (r'keepassxc', NATIVE, 'KeePassXC'),
    (r'\bkrita\b', NATIVE, 'Krita'),
    (r'inkscape', NATIVE, 'Inkscape'),
    (r'audacity', NATIVE, 'Audacity'),
    (r'kdenlive', NATIVE, 'Kdenlive'),
    (r'davinci resolve', NATIVE, 'DaVinci Resolve'),
    (r'bitwarden', NATIVE, 'Bitwarden'),
    (r'protonvpn|proton vpn', NATIVE, 'Proton VPN'),
    (r'mullvad', NATIVE, 'Mullvad VPN'),
    (r'balena ?etcher', NATIVE, 'balenaEtcher'),
]

MACHINE_ARM64 = 0xAA64
MACHINE_ARM = 0x01C4
SUBSYSTEM_NATIVE = 1


class Verdict:
    def __init__(self, kind, name=None):
        self.kind = kind
        self.name = name

    @property
    def blocks(self):
        """it won't work (as opposed to: there is something better)"""
        return self.kind not in (NATIVE, STEAM)

    def __repr__(self):
        return f'Verdict({self.kind!r}, {self.name!r})'


def _texts(program):
    stem = os.path.splitext(os.path.basename(program.path))[0]
    return [t for t in (program.name, program.description, program.publisher, stem) if t]


def _from_file(path):
    """what the program itself says: a driver, an ARM or a 16-bit program"""
    try:
        with open(path, 'rb') as f:
            head = f.read(64)
            if head[:2] != b'MZ':
                return None
            offset = int.from_bytes(head[60:64], 'little')
            f.seek(offset)
            signature = f.read(2)
    except OSError:
        return None
    if signature in (b'NE', b'LE'):
        return Verdict(PLATFORM, '16-bit')
    if signature != b'PE' or pefile is None:
        return None
    try:
        pe = pefile.PE(path, fast_load=True)
    except Exception:
        return None
    try:
        if pe.FILE_HEADER.Machine in (MACHINE_ARM64, MACHINE_ARM):
            return Verdict(PLATFORM, 'ARM')
        if pe.OPTIONAL_HEADER.Subsystem == SUBSYSTEM_NATIVE:
            return Verdict(KERNEL, None)
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_IMPORT']])
        for entry in getattr(pe, 'DIRECTORY_ENTRY_IMPORT', []):
            if entry.dll and entry.dll.lower() in (b'ntoskrnl.exe', b'hal.dll', b'fltmgr.sys'):
                return Verdict(KERNEL, None)
    finally:
        pe.close()
    return None


def _beside(path):
    """a driver package beside the installer (.sys files, a driver's .inf and .cat)"""
    folder = os.path.dirname(os.path.abspath(path))
    try:
        names = [n.lower() for n in os.listdir(folder)]
    except OSError:
        return None
    if any(n.endswith('.sys') for n in names) or (any(n.endswith('.inf') for n in names)
                                                   and any(n.endswith('.cat') for n in names)):
        return Verdict(KERNEL, None)
    return None


def check(program):
    """a Verdict for a program (exe.Program) that won't work, or has something better; None when nothing is known"""
    found = _from_file(program.path) if not program.is_msi else None
    if found:
        return found
    texts = ' | '.join(_texts(program)).lower()
    for pattern, kind, name in KNOWN:
        if any(re.search(pattern, text, re.I) for text in _texts(program)) or re.search(pattern, texts, re.I):
            return Verdict(kind, name)
    # a driver package only counts for an installer that doesn't sit among other files (Downloads)
    stem = os.path.splitext(os.path.basename(program.path))[0].lower()
    if re.search(r'setup|install|driver', stem):
        return _beside(program.path)
    return None
