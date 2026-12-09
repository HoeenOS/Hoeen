"""The app's words in German when the session speaks German, else in English (the words are the keys)."""

import os

GERMAN = {
    # guarding vault files (guard.py, guardwindow.py)
    'Password Vault': 'Passwort-Tresor',
    'Move to Trash': 'In den Papierkorb',
    'Continue': 'Weiter',
    '“{name}” Is a Password Vault': '„{name}“ ist ein Passwort-Tresor',
    'Moving it to the Trash takes the passwords in it with it.':
        'Wenn er in den Papierkorb kommt, gehen die Passwörter darin mit.',
    'Deleting it deletes the passwords in it for good.':
        'Wenn er gelöscht wird, sind die Passwörter darin für immer weg.',
    '{count} Password Vaults': '{count} Passwort-Tresore',
    'Moving them to the Trash takes the passwords in them with them.':
        'Wenn sie in den Papierkorb kommen, gehen die Passwörter darin mit.',
    'Deleting them deletes the passwords in them for good.':
        'Wenn sie gelöscht werden, sind die Passwörter darin für immer weg.',
    'in “{folder}”, which goes too': 'in „{folder}“, der mitgeht',
    'Really Move “{name}” to the Trash?': '„{name}“ wirklich in den Papierkorb?',
    'Really Delete “{name}”?': '„{name}“ wirklich löschen?',
    'Really Move the {count} Vaults to the Trash?': 'Die {count} Tresore wirklich in den Papierkorb?',
    'Really Delete the {count} Vaults?': 'Die {count} Tresore wirklich löschen?',
    'Asked a second time, so that no vault goes by mistake. From the Trash it can still be put back.':
        'Ein zweites Mal gefragt, damit kein Tresor aus Versehen verschwindet. Aus dem Papierkorb lässt er sich '
        'noch zurücklegen.',
    'Asked a second time, so that no vault goes by mistake. This cannot be undone.':
        'Ein zweites Mal gefragt, damit kein Tresor aus Versehen verschwindet. Das lässt sich nicht rückgängig '
        'machen.',
    'The Password of “{name}”': 'Das Passwort von „{name}“',
    "Passwords asks for a vault's password before it goes (its setting).":
        'Passwörter fragt nach dem Passwort eines Tresors, bevor er gelöscht wird (so eingestellt).',
    'Vault {number} of {count}': 'Tresor {number} von {count}',
    'in the Trash': 'im Papierkorb',
    'Ask for the Password to Delete a Vault': 'Zum Löschen eines Tresors nach dem Passwort fragen',
    'A vault file goes only with its password now':
        'Eine Tresor-Datei lässt sich jetzt nur mit ihrem Passwort löschen',
    'A vault file goes after two questions, without its password':
        'Eine Tresor-Datei lässt sich nach zwei Rückfragen löschen, ohne ihr Passwort',
    'Passwords': 'Passwörter',
    'Your passwords in one safe place: a KeePass file, which KeePassXC and the KeePass apps on your phone open too.':
        'Deine Passwörter sicher an einem Ort: in einer KeePass-Datei, die auch KeePassXC und die KeePass-Apps auf '
        'deinem Handy öffnen.',
    'New Vault': 'Neuer Tresor',
    'New Vault…': 'Neuer Tresor …',
    'Add a Vault': 'Tresor hinzufügen',
    'Add a Vault…': 'Tresor hinzufügen …',
    'Vaults': 'Tresore',
    'Name': 'Name',
    "Choose its password: it opens the passwords in it. It can't be recovered if forgotten.":
        'Wähle sein Passwort: Es öffnet die Passwörter darin. Vergessen kann es niemand wiederherstellen.',
    'Save the Vault As': 'Tresor speichern unter',
    "The vault couldn't be made: {error}": 'Der Tresor konnte nicht erstellt werden: {error}',
    '“{name}” Is Locked': '„{name}“ ist gesperrt',
    "The vault couldn't be opened: {error}": 'Der Tresor konnte nicht geöffnet werden: {error}',
    'Remove “{name}” from the List': '„{name}“ aus der Liste entfernen',
    'Move “{name}” to {folder}': '„{name}“ nach {folder} verschieben',
    'There is a “{name}” in {folder} already': 'In {folder} gibt es schon „{name}“',
    '“{name}” couldn’t be moved: {error}': '„{name}“ ließ sich nicht verschieben: {error}',
    '“{name}” is in {folder} now': '„{name}“ liegt jetzt in {folder}',
    '“{name}” is off the list: its file stays': '„{name}“ ist aus der Liste: Die Datei bleibt',
    'Lock All (Ctrl+L)': 'Alle sperren (Strg+L)',
    "The vault couldn't be read again: {error}": 'Der Tresor konnte nicht neu gelesen werden: {error}',
    'Another program changed the vault: it was loaded anew. Please do it again.':
        'Ein anderes Programm hat den Tresor geändert: Er wurde neu geladen. Bitte mach es noch einmal.',
    'Password': 'Passwort',
    'Repeat Password': 'Passwort wiederholen',
    'Saved as': 'Gespeichert als',
    'Change…': 'Ändern …',
    'Create': 'Erstellen',
    'Back': 'Zurück',
    'The passwords differ.': 'Die Passwörter sind verschieden.',
    'Poor': 'Schlecht',
    'Weak': 'Schwach',
    'Good': 'Gut',
    'Excellent': 'Ausgezeichnet',
    '{quality} · Entropy: {bits} bits': '{quality} · Entropie: {bits} Bit',
    'Password Quality': 'Passwortqualität',
    '{name} is there already: unlock it': '{name} gibt es schon: entsperre sie',
    'KeePass Databases': 'KeePass-Datenbanken',
    'Unlock': 'Entsperren',
    'Wrong password': 'Falsches Passwort',
    'New Folder': 'Neuer Ordner',
    'Rename Folder': 'Ordner umbenennen',
    'Delete Folder': 'Ordner löschen',
    'Search': 'Suchen',
    'Categories': 'Kategorien',
    'New Password (Ctrl+N)': 'Neues Passwort (Strg+N)',
    'Search (Ctrl+F)': 'Suchen (Strg+F)',
    'Empty': 'Leeren',
    'Edit': 'Bearbeiten',
    'Done': 'Fertig',
    'Cancel': 'Abbrechen',
    'Delete': 'Löschen',
    'No Password': 'Kein Passwort',
    'Choose one, or add a new one (Ctrl+N)': 'Wähle eines aus, oder füge ein neues hinzu (Strg+N)',
    'All Passwords': 'Alle Passwörter',
    'Codes': 'Codes',
    'Security': 'Sicherheit',
    'Recently Deleted': 'Zuletzt gelöscht',
    'Folders': 'Ordner',
    'Untitled': 'Ohne Titel',
    'Very weak password': 'Sehr schwaches Passwort',
    'Weak password': 'Schwaches Passwort',
    'Reused password': 'Mehrfach verwendet',
    '{count} items': '{count} Einträge',
    'Nothing Found': 'Nichts gefunden',
    'No Codes': 'Keine Codes',
    'No Issues': 'Alles sicher',
    'Nothing Deleted': 'Nichts gelöscht',
    'No Passwords': 'Keine Passwörter',
    "One-time codes for two-step sign-in show here: add a website's setup key to a password.":
        'Einmal-Codes für die Anmeldung in zwei Schritten erscheinen hier: Füge einem Passwort den '
        'Einrichtungsschlüssel einer Website hinzu.',
    'None of your passwords is weak or used twice.': 'Keines deiner Passwörter ist schwach oder doppelt verwendet.',
    'User Name': 'Benutzername',
    'Copy': 'Kopieren',
    'User name copied': 'Benutzername kopiert',
    'Show': 'Anzeigen',
    'Password copied': 'Passwort kopiert',
    'Verification Code': 'Bestätigungscode',
    'Code copied': 'Code kopiert',
    'Website': 'Website',
    'Open Website': 'Website öffnen',
    'Notes': 'Notizen',
    'This password is very weak: it is easy to guess.': 'Dieses Passwort ist sehr schwach: Es ist leicht zu erraten.',
    'This password is weak: it could be guessed.': 'Dieses Passwort ist schwach: Es könnte erraten werden.',
    'Also used for {titles}.': 'Auch verwendet für {titles}.',
    'Change this password': 'Ändere dieses Passwort',
    'Change': 'Ändern',
    'Recover': 'Wiederherstellen',
    'Delete for Good': 'Endgültig löschen',
    '%x, %H:%M': '%d.%m.%Y, %H:%M',
    'Changed {when}': 'Geändert am {when}',
    'New Password': 'Neues Passwort',
    'Title': 'Titel',
    'Generate a Password': 'Passwort erzeugen',
    'Suggest': 'Vorschlag',
    'Setup Key for Verification Codes': 'Einrichtungsschlüssel für Bestätigungscodes',
    'No Folder': 'Kein Ordner',
    'Folder': 'Ordner',
    'Passphrase': 'Passphrase',
    'Length': 'Länge',
    'Upper Case Letters': 'Großbuchstaben',
    'Lower Case Letters': 'Kleinbuchstaben',
    'Numbers': 'Zahlen',
    'Special Characters': 'Sonderzeichen',
    'Extended ASCII': 'Erweitertes ASCII',
    'Exclude look-alike characters': 'Gleich aussehende Zeichen ausschließen',
    'Pick characters from every group': 'Zeichen aus allen Gruppen verwenden',
    'Word Count': 'Wortanzahl',
    'Word Separator': 'Worttrenner',
    'Word Case': 'Groß-/Kleinschreibung',
    'lower case': 'Kleinbuchstaben',
    'UPPER CASE': 'GROẞBUCHSTABEN',
    'Title Case': 'Anfangsbuchstaben groß',
    'MIXED case': 'Ein Wort in Großbuchstaben',
    'Choose at least one kind of characters': 'Wähle mindestens eine Zeichenart',
    'New': 'Neu',
    'Use': 'Verwenden',
    "The setup key isn't one": 'Das ist kein Einrichtungsschlüssel',
    'Delete “{title}” for Good?': '„{title}“ endgültig löschen?',
    "It can't be recovered afterwards.": 'Danach lässt es sich nicht wiederherstellen.',
    'Moved to Recently Deleted': 'In „Zuletzt gelöscht“ verschoben',
    '“{title}” is back': '„{title}“ ist zurück',
    'Delete All for Good?': 'Alle endgültig löschen?',
    "The passwords in Recently Deleted can't be recovered afterwards.":
        'Die Passwörter in „Zuletzt gelöscht“ lassen sich danach nicht wiederherstellen.',
    'Delete All': 'Alle löschen',
    'OK': 'OK',
    'Choose a folder first': 'Wähle zuerst einen Ordner',
    'Delete the Folder “{name}”?': 'Ordner „{name}“ löschen?',
    'Its passwords move to Recently Deleted.': 'Seine Passwörter kommen in „Zuletzt gelöscht“.',
    'Not saved: {error}': 'Nicht gespeichert: {error}',
    '{what}: it leaves the clipboard in {seconds} seconds': '{what}: in {seconds} Sekunden aus der Zwischenablage',
    # key files, YubiKeys, the vault's keys
    'Key File': 'Schlüsseldatei',
    'No Key File': 'Keine Schlüsseldatei',
    'Key Files': 'Schlüsseldateien',
    'All Files': 'Alle Dateien',
    'New Key File…': 'Neue Schlüsseldatei …',
    'Choose a Key File…': 'Schlüsseldatei wählen …',
    'Choose a Key File': 'Schlüsseldatei wählen',
    'Save the New Key File': 'Neue Schlüsseldatei speichern',
    "Keep the key file safe and apart from the vault: without it the vault doesn't open":
        'Bewahre die Schlüsseldatei sicher und getrennt vom Tresor auf: Ohne sie öffnet er sich nicht',
    "The key file couldn't be made: {error}": 'Die Schlüsseldatei konnte nicht erstellt werden: {error}',
    'YubiKey': 'YubiKey',
    'Look for YubiKeys': 'Nach YubiKeys suchen',
    'None': 'Keine',
    '(not plugged in)': '(nicht eingesteckt)',
    'More Keys': 'Weitere Schlüssel',
    'Optional: the vault then opens only with these too.': 'Optional: Der Tresor öffnet sich dann nur zusammen mit ihnen.',
    'Key File and YubiKey': 'Schlüsseldatei und YubiKey',
    'Wrong password, key file or YubiKey': 'Falsches Passwort, falsche Schlüsseldatei oder falscher YubiKey',
    'Touch your YubiKey': 'Berühre deinen YubiKey',
    "The YubiKey didn't answer: {error}": 'Der YubiKey hat nicht geantwortet: {error}',
    'Change Password and Keys…': 'Passwort und Schlüssel ändern …',
    '“{name}”': '„{name}“',
    'A new password, a key file, a YubiKey. Leave the password empty to keep it.':
        'Ein neues Passwort, eine Schlüsseldatei, ein YubiKey. Lass das Passwort leer, um es zu behalten.',
    'Save': 'Speichern',
    'A vault needs a password, a key file or a YubiKey': 'Ein Tresor braucht ein Passwort, eine Schlüsseldatei oder einen YubiKey',
    'The vault opens with its new keys from now on': 'Der Tresor öffnet sich ab jetzt mit seinen neuen Schlüsseln',
    'Another program changed the vault: lock it and unlock it again first':
        'Ein anderes Programm hat den Tresor geändert: Sperre ihn und entsperre ihn zuerst neu',
    'Another program changed a vault: lock it and unlock it again first':
        'Ein anderes Programm hat einen Tresor geändert: Sperre ihn und entsperre ihn zuerst neu',
    'Another program changed the vault: unlock it again with your YubiKey':
        'Ein anderes Programm hat den Tresor geändert: Entsperre ihn neu mit deinem YubiKey',
    # moving between vaults
    'Vault': 'Tresor',
    'Saved in “{name}”': 'In „{name}“ gespeichert',
    'Moved to “{name}”': 'Nach „{name}“ verschoben',
    # passkeys
    'Passkeys': 'Passkeys',
    'Passkey': 'Passkey',
    'No Passkeys': 'Keine Passkeys',
    'Passkeys you make on websites in your browser show here: you sign in with them instead of a password.':
        'Passkeys, die du im Browser auf Websites erstellst, erscheinen hier: Mit ihnen meldest du dich ohne '
        'Passwort an.',
    'Save a Passkey for {site}?': 'Passkey für {site} sichern?',
    'Save Passkey': 'Passkey sichern',
    'You sign in to {site} as “{user}” with it, without a password. It is kept in your vault.':
        'Damit meldest du dich bei {site} als „{user}“ an, ohne Passwort. Er wird in deinem Tresor aufbewahrt.',
    'You sign in to {site} with it, without a password. It is kept in your vault.':
        'Damit meldest du dich bei {site} an, ohne Passwort. Er wird in deinem Tresor aufbewahrt.',
    'Sign In to {site} with Your Passkey?': 'Mit deinem Passkey bei {site} anmelden?',
    'Choose the account.': 'Wähle das Konto.',
    'As “{user}”.': 'Als „{user}“.',
    'Sign In': 'Anmelden',
    # the browser
    'Browsers…': 'Browser …',
    'Browsers': 'Browser',
    'Browser': 'Browser',
    'Firefox fills in the passwords of your unlocked vaults with the KeePassXC-Browser extension (Hoeen installs it): '
    'click its icon in the toolbar and then Connect, and allow it here. Passkeys: switch them on in its settings.':
        'Firefox füllt die Passwörter deiner entsperrten Tresore mit der Erweiterung KeePassXC-Browser aus (Hoeen '
        'installiert sie): Klicke ihr Symbol in der Symbolleiste, dann „Verbinden“, und erlaube es hier. Passkeys: '
        'schalte sie in ihren Einstellungen ein.',
    'Allowed in “{name}”': 'In „{name}“ erlaubt',
    'Allowed {when}': 'Erlaubt am {when}',
    'No browser yet': 'Noch kein Browser',
    'No Longer Allow': 'Nicht mehr erlauben',
    'Unlock Passwords to Fill In': 'Passwörter zum Ausfüllen entsperren',
    'Your browser wants a password from a locked vault.': 'Dein Browser möchte ein Passwort aus einem gesperrten Tresor.',
    'Let Your Browser Fill In Passwords?': 'Deinen Browser Passwörter ausfüllen lassen?',
    'KeePassXC-Browser asks for the passwords in “{vault}”. Allow it only if you just clicked Connect in your browser.':
        'KeePassXC-Browser fragt nach den Passwörtern in „{vault}“. Erlaube es nur, wenn du gerade in deinem Browser '
        '„Verbinden“ geklickt hast.',
    'Allow': 'Erlauben',
    'Delete “{title}”?': '„{title}“ löschen?',
    'Your browser asks to delete it. It moves to Recently Deleted.':
        'Dein Browser möchte es löschen. Es kommt in „Zuletzt gelöscht“.',
}

_language = os.environ.get('LANGUAGE') or os.environ.get('LC_ALL') or os.environ.get('LC_MESSAGES') \
    or os.environ.get('LANG') or ''
_german = _language.startswith('de')


def _(text):
    return GERMAN.get(text, text) if _german else text
