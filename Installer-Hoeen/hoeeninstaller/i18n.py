"""The installer's words in German when the live system speaks German, else in English (the words are the keys)."""

import os

GERMAN = {
    'Install Hoeen': 'Hoeen installieren',
    'Hoeen, the desktop you are trying, goes onto this computer: Arch Linux with GNOME Shell in the MacTahoe look, '
    'Hoeen\'s apps and widgets.':
        'Hoeen, der Desktop, den du gerade ausprobierst, kommt auf diesen Computer: Arch Linux mit GNOME Shell im '
        'MacTahoe-Look, Hoeens Apps und Widgets.',
    'Get Started': 'Los geht\'s',
    'Continue': 'Weiter',
    'Back': 'Zurück',
    'Language & Region': 'Sprache & Region',
    'Language': 'Sprache',
    'Keyboard': 'Tastatur',
    'Time Zone': 'Zeitzone',
    'The language of the system and its apps, and how dates and numbers look.':
        'Die Sprache des Systems und seiner Apps, und wie Daten und Zahlen aussehen.',
    'Disk': 'Festplatte',
    'Choose the disk for Hoeen': 'Wähle die Festplatte für Hoeen',
    'Everything on it is erased.': 'Alles darauf wird gelöscht.',
    'No disk found that Hoeen can go onto (at least 20 GB, not the stick Hoeen started from).':
        'Keine Festplatte gefunden, auf die Hoeen passt (mindestens 20 GB, nicht der Stick, von dem Hoeen gestartet ist).',
    'Your Account': 'Dein Benutzerkonto',
    'Full Name': 'Vollständiger Name',
    'User Name': 'Benutzername',
    'Password': 'Passwort',
    'Repeat Password': 'Passwort wiederholen',
    'Computer Name': 'Computername',
    'You are the computer\'s administrator: your password also allows changes to the system.':
        'Du bist der Administrator des Computers: dein Passwort erlaubt auch Änderungen am System.',
    'Small letters, digits, - and _ only, beginning with a letter': 'Nur Kleinbuchstaben, Ziffern, - und _, am Anfang ein Buchstabe',
    'The passwords are not the same': 'Die Passwörter sind nicht gleich',
    'Letters, digits and - only': 'Nur Buchstaben, Ziffern und -',
    'Ready to Install': 'Bereit zur Installation',
    'Install': 'Installieren',
    'Erase {disk} and install Hoeen?': '{disk} löschen und Hoeen installieren?',
    'Everything on the disk is lost. This cannot be undone.':
        'Alles auf der Festplatte geht verloren. Das lässt sich nicht rückgängig machen.',
    'Cancel': 'Abbrechen',
    'Erase and Install': 'Löschen und installieren',
    'Installing Hoeen': 'Hoeen wird installiert',
    'Details': 'Details',
    'Hoeen is installed': 'Hoeen ist installiert',
    'Restart the computer and take out the stick: Hoeen starts from the disk.':
        'Starte den Computer neu und zieh den Stick ab: Hoeen startet dann von der Festplatte.',
    'Restart': 'Neu starten',
    'The installation stopped': 'Die Installation wurde abgebrochen',
    'Try Again': 'Erneut versuchen',
    'Checking the computer': 'Computer wird geprüft',
    'Preparing {disk}': '{disk} wird vorbereitet',
    'Creating the file systems': 'Dateisysteme werden angelegt',
    'Installing Arch Linux and the Hoeen desktop (this takes a while)':
        'Arch Linux und der Hoeen-Desktop werden installiert (das dauert eine Weile)',
    'Setting up the system': 'System wird eingerichtet',
    'Installing the boot loader': 'Bootloader wird installiert',
    'Making the start image': 'Startabbild wird erstellt',
    'Finishing': 'Abschluss',
    'Not allowed to install (the administrator\'s permission was not given).':
        'Installieren nicht erlaubt (die Erlaubnis des Administrators fehlt).',
    'Connect to the internet in the top bar first: Arch Linux\'s packages are downloaded.':
        'Verbinde dich zuerst oben in der Leiste mit dem Internet: Arch Linux\' Pakete werden heruntergeladen.',
}

_german = os.environ.get('LANG', '').startswith('de') or os.environ.get('LANGUAGE', '').startswith('de')


def _(text, **values):
    if _german:
        text = GERMAN.get(text, text)
    return text.format(**values) if values else text


def german():
    return _german
