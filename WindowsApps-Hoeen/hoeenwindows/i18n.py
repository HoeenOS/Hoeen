"""The app's words in German when the session speaks German, else in English (the words are the keys)."""

import os

GERMAN = {
    'Windows Apps': 'Windows-Apps',
    'Install': 'Installieren',
    'Open Without Installing': 'Ohne Installation öffnen',
    'Cancel': 'Abbrechen',
    'Done': 'Fertig',
    'Open': 'Öffnen',
    'Uninstall': 'Deinstallieren',
    'Choose Installer…': 'Installationsprogramm wählen …',
    'Windows Programs': 'Windows-Programme',
    'This app is made for Windows. Hoeen installs it on its Windows drive and starts it like any other app.':
        'Diese App ist für Windows gemacht. Hoeen installiert sie auf seinem Windows-Laufwerk und startet sie wie '
        'jede andere App.',
    'Only install apps from makers you trust: like on Windows, a Windows app can read and change your documents.':
        'Installiere nur Apps von Herstellern, denen du vertraust: Wie unter Windows kann eine Windows-App deine '
        'Dokumente lesen und ändern.',
    'Setting Up Windows Support': 'Windows-Unterstützung wird eingerichtet',
    'The first time takes about a minute.': 'Beim ersten Mal dauert das etwa eine Minute.',
    'Updating Windows Support': 'Windows-Unterstützung wird aktualisiert',
    'This takes a moment.': 'Das dauert einen Moment.',
    'Installing “{name}”': '„{name}“ wird installiert',
    'Follow the steps of its installer.': 'Folge den Schritten des Installationsprogramms.',
    '“{name}” Is Installed': '„{name}“ ist installiert',
    'You find it among your apps.': 'Du findest es bei deinen Apps.',
    'Its installer made no app to start. It is on the Windows drive.':
        'Das Installationsprogramm hat keine App zum Starten angelegt. Es liegt auf dem Windows-Laufwerk.',
    'Nothing Was Installed': 'Nichts wurde installiert',
    'The installer ended without installing anything.':
        'Das Installationsprogramm wurde beendet, ohne etwas zu installieren.',
    'No Windows Apps Yet': 'Noch keine Windows-Apps',
    'Double-click a Windows installer (.exe or .msi) to install it, or choose one here.':
        'Doppelklicke ein Windows-Installationsprogramm (.exe oder .msi), um es zu installieren, oder wähle hier '
        'eines aus.',
    'Installed': 'Installiert',
    'Windows Drive (C:)': 'Windows-Laufwerk (C:)',
    'The files of your Windows apps': 'Die Dateien deiner Windows-Apps',
    'Uninstall “{name}”?': '„{name}“ deinstallieren?',
    'Its own uninstaller removes it from the Windows drive.':
        'Sein eigenes Deinstallationsprogramm entfernt es vom Windows-Laufwerk.',
    'Its apps are removed. It had no uninstaller: its files stay on the Windows drive.':
        'Seine Apps werden entfernt. Es hatte kein Deinstallationsprogramm: Seine Dateien bleiben auf dem '
        'Windows-Laufwerk.',
    '“{name}” Was Not Removed': '„{name}“ wurde nicht entfernt',
    'Its uninstaller ended before removing it.': 'Sein Deinstallationsprogramm wurde vorher beendet.',
    'Installers': 'Installationsprogramme',
    'Install a Windows App': 'Windows-App installieren',
    # what won't work, what is better
    'This Program Needs Windows Itself': 'Dieses Programm braucht Windows selbst',
    "It brings a driver for the heart of Windows, which no app on Hoeen can use. It won't work here.":
        'Es bringt einen Treiber für das Herz von Windows mit, den keine App auf Hoeen nutzen kann. Es wird hier '
        'nicht funktionieren.',
    "{name} Won't Run on Hoeen": '{name} läuft nicht auf Hoeen',
    "This Game Won't Run on Hoeen": 'Dieses Spiel läuft nicht auf Hoeen',
    "Its anti-cheat system only lets Windows in: even Steam's Proton is shut out.":
        'Sein Anti-Cheat-System lässt nur Windows zu: Selbst Steams Proton wird ausgesperrt.',
    'Hoeen Looks After Your Hardware Itself': 'Hoeen kümmert sich selbst um deine Hardware',
    "Drivers and control centers for Windows don't work here: Hoeen brings the drivers, and the lighting of keyboards "
    "and mice is in Settings → RGB Lighting.":
        'Treiber und Steuerzentralen für Windows funktionieren hier nicht: Hoeen bringt die Treiber mit, und die '
        'Beleuchtung von Tastaturen und Mäusen ist in Einstellungen → RGB-Beleuchtung.',
    'Not Needed on Hoeen': 'Auf Hoeen nicht nötig',
    'Virus scanners, cleaners, virtual machines and tools for Windows itself only work on Windows. Hoeen keeps itself '
    'safe and up to date.':
        'Virenscanner, Aufräum-Programme, virtuelle Maschinen und Werkzeuge für Windows selbst funktionieren nur unter '
        'Windows. Hoeen hält sich selbst sicher und aktuell.',
    'Made for Another Kind of Computer': 'Für eine andere Art Computer gemacht',
    'This program is for Windows on ARM computers, not for this one.':
        'Dieses Programm ist für Windows auf ARM-Computern, nicht für diesen.',
    'A Very Old Program': 'Ein sehr altes Programm',
    "Programs from the time of Windows 3.1 don't run on Hoeen.":
        'Programme aus der Zeit von Windows 3.1 laufen nicht auf Hoeen.',
    'Steam for Hoeen Plays Windows Games': 'Steam für Hoeen spielt Windows-Spiele',
    "Steam for Linux runs your Windows games with Proton, Valve's Windows support for games: better than Steam for "
    "Windows here. Software has it.":
        'Steam für Linux startet deine Windows-Spiele mit Proton, Valves Windows-Unterstützung für Spiele: hier besser '
        'als Steam für Windows. Du findest es in „Software“.',
    '{name} Is There for Hoeen': '{name} gibt es für Hoeen',
    'The version for Hoeen runs better than the one for Windows. Software has it.':
        'Die Version für Hoeen läuft besser als die für Windows. Du findest sie in „Software“.',
    'Install Anyway': 'Trotzdem installieren',
    'Install Windows Version': 'Windows-Version installieren',
    'Install Steam': 'Steam installieren',
    'Open Software': 'Software öffnen',
}

_language = os.environ.get('LANGUAGE') or os.environ.get('LC_ALL') or os.environ.get('LC_MESSAGES') \
    or os.environ.get('LANG') or ''
_german = _language.startswith('de')


def _(text):
    return GERMAN.get(text, text) if _german else text
