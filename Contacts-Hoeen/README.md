Contacts Hoeen
==============

Contacts for the Hoeen desktop, like macOS's Contacts, in the MacTahoe look (GTK 4, libadwaita):

- **Three columns** as on the Mac: the address books (All Contacts first), the contacts of the chosen one (by family
  name, under their letters, with a search over names, phone numbers, e-mail addresses and companies), and the chosen
  contact's card: its photo or initials, phone numbers, e-mail addresses (a click writes a mail), addresses (a click
  shows the map), birthday, websites and note.
- **Edit** changes a contact (and can move it into another address book), **+** makes one, with a photo (cut to a
  square), as many phone numbers, addresses and so on as wanted, each with its kind (Home, Work, Mobile …).
- **.vcf files** open in it (a double click, or Import…) and become contacts; one contact or all of an address book
  are exported as a .vcf file.

The address books are evolution-data-server's, the same as GNOME's own apps use: Personal on this computer, and those
of the accounts in Settings' **Internet Accounts** (Google, Microsoft, Nextcloud, iCloud, CardDAV), which sync both
ways, so a contact made here reaches the phone. The Calendar shows the contacts' birthdays (EDS's Birthdays &
Anniversaries calendar). A contact is kept as its vCard and changed through its attributes, so whatever another app
put into it stays.

Install (as your normal user; asks for your password):

    ./install.sh

Run from this checkout without installing: `./hoeen-contacts` (a .vcf file as argument imports it).

Keys: Ctrl+N a new contact, Ctrl+F search, Ctrl+W close, Ctrl+Q quit.

| File | What it does |
|---|---|
| `hoeen-contacts` | starts the app (from here or from `/usr/share/hoeen-contacts`) |
| `hoeencontacts/main.py` | the application and its window: the columns, the card, editing, import and export |
| `hoeencontacts/store.py` | the address books and contacts from evolution-data-server, read and written as vCards |
| `hoeencontacts/i18n.py` | the German texts |
| `hoeencontacts/style.css` | the card's look |
| `data/io.github.rettungsreifen.Contacts.desktop` | the launcher (opens .vcf files) |
