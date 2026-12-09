Passwords Hoeen
===============

Passwords like macOS's Passwords app, in the MacTahoe look (GTK 4 / libadwaita, like Notes and Calendar), kept in
**vaults**: each a **KeePass file** (`.kdbx`, KDBX 4) with its own password, which KeePassXC, KeePass and the KeePass
apps on phones (KeePassDX, Strongbox, …) open too, so a vault can go to the phone, or be shared with the family, with
any cloud folder or Syncthing.

- The first start makes a new vault (`Documents/.passwords/Passwords.kdbx`, "Passwörter.kdbx" in German) with a
  password that opens it (its strength shown while typing), or adds one there is. After that the app starts locked.
- New vaults go to `.passwords` in Documents: a hidden folder (only the user may open it), as an app keeps its data;
  Files doesn't move it to the trash, delete, rename or move it (see Files Hoeen), and a vault in it, as anywhere, goes
  only after Passwords asked. A vault from elsewhere (one of KeePassXC's, one made before) moves there with Move to
  Documents/.passwords in the vault menu: the list, its key file and YubiKey, and the vault when unlocked follow it.
- **Several vaults**, as KeePassXC opens several databases: the button with the vault's name on top of the sidebar
  (and on the lock screen) lists them, a lock on the locked ones, and switches between them; there a new vault is
  made (its name, its password, where it is saved), one there is added, the shown one taken off the list (its file
  stays). Each vault is unlocked with its own password and stays unlocked while others are shown; locking locks all.
- Three columns as on macOS: the categories (All Passwords, Codes, Security, Recently Deleted) and the folders (the
  KeePass groups), the passwords of the chosen one, the chosen password: copy its user name, password or verification
  code, show the password, open the website.
- **Codes**: the one-time codes for two-step sign-in, each with a ring showing the time it has left; added as the
  "setup key" a website shows (the key itself or its `otpauth://` address; KeePassXC's own field, so KeePassXC shows
  the same codes).
- **How good a password is**, as KeePassXC shows it: its quality (poor, weak, good, excellent) and its entropy in
  bits, with a bar in red, orange or green; under the password, while editing it, and for each suggested one. Judged
  with KeePassXC's own library, zxcvbn-c, so the numbers are KeePassXC's (common passwords, words, names, dates,
  keyboard rows count little); where it is missing (Arch has no package of it) with zxcvbn for Python, near them.
- **Security**: what KeePassXC's health check calls weak (below 75 bits) and passwords used more than once, with
  "Change", which edits the password with a new one suggested.
- Editing (Ctrl+N new, Edit): "Suggest" is KeePassXC's generator, with its defaults and choices (kept for next
  time): a **password** (20 characters; upper and lower case letters, numbers, special characters, extended ASCII;
  look-alike characters left out; at least one of every group) or a **passphrase** (7 words of the EFF's long list as
  KeePassXC has it, `hoeenpasswords/wordlists`, CC BY 3.0 US; their separator and case). Its quality is counted as
  KeePassXC counts it: a passphrase by its words (12.9 bits each), a password by zxcvbn.
- Deleting moves a password into Recently Deleted (KeePass's recycle bin, as KeePassXC does), where it can be recovered
  or deleted for good.
- Safe by default: it locks all vaults after five minutes without use and when the screen locks (Ctrl+L locks them
  at once); what it copies leaves the clipboard after 30 seconds, and is marked as secret (`x-kde-passwordManagerHint`, as KeePassXC marks it) so clipboard histories (Clipboard Hoeen's Super+V) never keep it. Every change is saved at once, atomically (written
  beside the file, then put in its place, never half written); when another program changed the file meanwhile
  (KeePassXC, a sync), it is loaded anew instead of overwritten.
- Opening a `.kdbx` file (Files, the command line) shows it in Passwords, added to the vaults once it is unlocked.
- **A vault file doesn't go by mistake**: before Files or the desktop move a vault to the Trash or delete it (also
  one inside a folder that goes, or in the Trash), Passwords asks twice in a window of its own ("“X.kdbx” Is a
  Password Vault", then "Really …?", Cancel first). With "Ask for the Password to Delete a Vault" (the sidebar's menu,
  so only someone who unlocked a vault turns it off) it then asks for each vault's password, with its key file or
  YubiKey; only a vault that opens with it goes. `hoeen-passwords --confirm-delete --trash|--delete PATH…` (exit 0:
  go ahead, 10: no, 11: couldn't ask, any other: a Passwords too old to ask, so go ahead; `guard.py` looks through the paths without GTK and is done at once when there is
  no vault: a KeePass file by its first bytes, not links; a folder as far as 50,000 entries or 3 seconds reach).
  What else deletes files (a terminal, other apps) isn't asked.
- **Moving** a password to another vault: "Vault" while editing it (the unlocked ones are offered); it goes with
  everything it has (its code, passkey, attachments) and leaves the first vault once the other one has saved it.
- **Key file and YubiKey**, as in KeePassXC, besides the password: a vault can be made with them ("More Keys"), get or
  lose them later (the vault button → "Change Password and Keys…"), and is unlocked with them ("Key File and YubiKey"
  on the lock screen, open when that vault needs them; remembered for each vault as KeePassXC remembers them). Key
  files are KeePassXC's (XML 2.0, `.keyx`, made here or chosen). A YubiKey answers in a slot set up for HMAC-SHA1
  challenge-response (`ykman otp chalresp --generate 2`); its answer goes into the key exactly as in KeePassXC, so the
  same vault opens in both: checked with KeePassXC's own test database (`tests/data/YubiKeyProtectedPasswords.kdbx`,
  its test key's secret) and against `keepassxc-cli` (key files, a YubiKey added and taken away again). Untested with
  a real YubiKey. pykeepass doesn't know YubiKeys: such a vault is saved with the derived key made here, its KDF seed
  stays then (the master seed and the IVs still change each time); when another program saved it meanwhile, it is
  locked and unlocked again with the key.
- **Passkeys** (category Passkeys): made and used on websites through the browser (below), kept as KeePassXC keeps
  them (its `KPEX_PASSKEY_*` fields), so KeePassXC and the phone apps that know them use the same; a new passkey goes
  into the password of the same site and user when there is one, as Apple keeps both together.
- **In the browser**: Firefox fills in user names, passwords and codes from the unlocked vaults, offers to save new
  and changed ones, suggests passwords (the generator's settings) and makes and uses passkeys, through the extension
  **KeePassXC-Browser** speaking KeePassXC's protocol with this app (`hoeenpasswords/browser.py`, after KeePassXC
  2.7's browser code: NaCl encryption, its error codes, its URL matching with the public suffix list via libpsl, its
  passkey responses). The extension comes into Firefox by hoeen-look's Firefox policies
  (Desktop-Hoeen, `/etc/firefox/policies/policies.json`: Firefox reads one policy file only); the package brings the
  native messaging host, `hoeen-passwords-proxy` (Firefox's manifest
  in `/usr/lib/mozilla`, Chromium's, Chrome's and Edge's in `/etc`), which the browser starts: it relays to the app's
  socket (`$XDG_RUNTIME_DIR/hoeen-passwords/browser.socket`) and starts the app without a window
  (`hoeen-passwords --background`) when it doesn't run; while a browser uses it, closing the window only hides it.
  Clicking Connect in the extension asks here (a notification with buttons, or a dialog when the window is in front)
  and lets the browser into the shown vault, kept in the vault as KeePassXC keeps it (`KPXC_BROWSER_<name>`); "Browsers…"
  in the sidebar's menu lists and removes them. Saving and using a passkey are asked the same way; a locked vault asks
  to be unlocked. Passkeys have to be switched on in the extension's settings. Tested with a stand-in for the
  extension (its messages, its encryption) through the proxy; not yet with Firefox itself.

Needs `python-pykeepass`, `python-pyotp` (the codes), `zxcvbn-c` (Fedora) or `python-zxcvbn` (Arch) to judge
passwords, `python-pynacl` and `python-cryptography` for the browser, `yubikey-manager` for YubiKeys.

Install (the package `hoeen-passwords`; `hoeen-desktop` brings it on new systems):

    ./install.sh
