"""The app's words in German when the session speaks German, else in English (the words are the keys)."""

import os

GERMAN = {
    'Backup': 'Backup',
    'Your files, backed up every hour to a disk of your own: each backup can be looked into and restored, as with '
    'Time Machine.':
        'Deine Dateien, jede Stunde auf eine eigene Festplatte gesichert: In jedes Backup kannst du hineinsehen und '
        'daraus wiederherstellen, wie mit Time Machine.',
    'Backup Disk': 'Backup-Festplatte',
    'No backup disk chosen': 'Keine Backup-Festplatte gewählt',
    'Choose Disk…': 'Festplatte wählen …',
    'Change…': 'Ändern …',
    '{free} free': '{free} frei',
    'Not connected': 'Nicht angeschlossen',
    'Last Backup': 'Letztes Backup',
    'Never': 'Noch nie',
    'Next Backup': 'Nächstes Backup',
    'When the backup disk is connected': 'Sobald die Backup-Festplatte angeschlossen ist',
    'Off': 'Aus',
    'In {minutes} minutes': 'In {minutes} Minuten',
    'Soon': 'Gleich',
    'Back Up Automatically': 'Automatisch sichern',
    'Every hour, while the backup disk is connected': 'Jede Stunde, solange die Backup-Festplatte angeschlossen ist',
    'Back Up Now': 'Jetzt sichern',
    'Stop': 'Stoppen',
    'Backing Up… {percent} %': 'Wird gesichert … {percent} %',
    'Restore': 'Wiederherstellen',
    'Restore Files…': 'Dateien wiederherstellen …',
    'Look into a backup and bring files back': 'In ein Backup sehen und Dateien zurückholen',
    'Left Out': 'Ausgelassen',
    'Caches, the trash, apps from the app store and games from Steam are always left out: they can be had again.':
        'Zwischenspeicher, der Papierkorb, Apps aus dem App-Store und Spiele aus Steam werden immer ausgelassen: '
        'Sie lassen sich wiederbeschaffen.',
    'Add Folder…': 'Ordner hinzufügen …',
    'Nothing left out': 'Nichts ausgelassen',
    'Back In': 'Wieder sichern',
    'Leave Out a Folder': 'Einen Ordner auslassen',
    'Leave Out': 'Auslassen',
    'Today, {time}': 'Heute, {time}',
    'Yesterday, {time}': 'Gestern, {time}',
    '%d.%m.%Y, %H:%M': '%d.%m.%Y, %H:%M',
    'The last backup failed: {error}': 'Das letzte Backup ist fehlgeschlagen: {error}',
    'Some files could not be read and are missing in the last backup.':
        'Einige Dateien ließen sich nicht lesen und fehlen im letzten Backup.',
    'Choose a Backup Disk': 'Backup-Festplatte wählen',
    'A disk only for backups is best: an external one, connected now and then or always.':
        'Am besten eine Festplatte nur für Backups: eine externe, ab und zu oder immer angeschlossen.',
    'No disk found. Connect one.': 'Keine Festplatte gefunden. Schließe eine an.',
    'Use': 'Verwenden',
    'Cancel': 'Abbrechen',
    'Erase “{name}” for Backups?': '„{name}“ für Backups löschen?',
    '“{name}” has a file system backups can\'t be kept on ({kind}). Erasing it makes it a backup disk: '
    'everything on it is deleted for good.':
        '„{name}“ hat ein Dateisystem, auf dem keine Backups liegen können ({kind}). Löschen macht daraus eine '
        'Backup-Festplatte: Alles darauf wird endgültig gelöscht.',
    'Erase': 'Löschen',
    'Erasing…': 'Wird gelöscht …',
    'The disk could not be erased: {error}': 'Die Festplatte konnte nicht gelöscht werden: {error}',
    'The disk could not be used: {error}': 'Die Festplatte kann nicht verwendet werden: {error}',
    'Backups': 'Backups',
    'No Backups Yet': 'Noch keine Backups',
    'The backup disk is not connected': 'Die Backup-Festplatte ist nicht angeschlossen',
    'Show in Files': 'In Dateien zeigen',
    'Up': 'Nach oben',
    'Home': 'Persönlicher Ordner',
    'Empty folder': 'Leerer Ordner',
    'Restored to {where}': 'Wiederhergestellt nach {where}',
    '{count} items restored': '{count} Objekte wiederhergestellt',
    'Not restored: {error}': 'Nicht wiederhergestellt: {error}',
    'A backup is running already': 'Ein Backup läuft schon',
    'Backup Failed': 'Backup fehlgeschlagen',
    'Backup Disk Missing': 'Backup-Festplatte fehlt',
    'There was no backup for {days} days. Connect the backup disk.':
        'Seit {days} Tagen gab es kein Backup. Schließe die Backup-Festplatte an.',
}

_language = os.environ.get('LANGUAGE') or os.environ.get('LC_ALL') or os.environ.get('LC_MESSAGES') \
    or os.environ.get('LANG') or ''
_german = _language.startswith('de')


def _(text):
    return GERMAN.get(text, text) if _german else text
