Mail Hoeen
==========

E-mail like macOS's Mail, in the MacTahoe look (GTK 4 / libadwaita).

- **Accounts:** any provider with IMAP and SMTP. The address and password are enough for the known ones (GMX, web.de,
  T-Online, iCloud, Yahoo, Posteo, mailbox.org, AOL, Gmail); for others Thunderbird's provider database is asked,
  else `imap.`/`smtp.` of the domain is tried, and the servers can be set by hand. Signing in is tried before the
  account is added. Passwords are kept in the keyring (libsecret), never in a file. Gmail, iCloud and Yahoo need an
  app password (Mail says where to make one). **Google accounts of Settings → Internet Accounts** sign in with that
  account (OAuth2, XOAUTH2; the token is Evolution Data Server's, refreshed by it): no password at all. Microsoft
  (Outlook.com, Hotmail, 365) lets mail programs in only with its own sign-in, which Mail doesn't have yet.
- **The window:** the mailboxes at the side (All Inboxes with several accounts, then each account's folders with their
  unread counts: Inbox, Drafts, Sent, Archive, Junk, Trash by their roles, then the others), the messages of the one
  chosen (unread dot, flag, paper clip, two lines of preview), the message: who, to whom, when, the attachments
  (a click saves one to Downloads and opens it), the text.
- **Private by default:** HTML mail is shown in WebKit without JavaScript, and nothing is loaded from the internet
  (pictures, styles, fonts: they tell senders that and when the mail was read) until "Load" is clicked: WebKit's
  content filter blocks it, and before WebKit sees the mail those addresses are taken out of it as well. Links open in
  the browser. Plain text mail is shown without WebKit (no web process at all).
- **Reply** (Ctrl+R), **Reply All** (Shift+Ctrl+R), **Forward** (Shift+Ctrl+F, with the attachments), **Archive**,
  **Delete** (into the Trash; in the Trash: for good, asked first), **flag** (Shift+Ctrl+L), **unread**
  (Shift+Ctrl+U), **move** to another folder; a message is marked read a moment after it was opened. Search (Ctrl+F)
  looks through sender, subject and preview of what is kept.
- **Writing:** From (with several accounts), To, Cc, Bcc, Subject, the text; files attached with the paper clip or
  dropped onto the window; Ctrl+Enter sends. Sent mail goes into the account's Sent folder (Gmail keeps it itself).
  Replies keep the thread (In-Reply-To, References) and mark the original answered. `mailto:` links open a new message
  (Mail is the default app for them).
- **Fetching:** while Mail is open, every three minutes (and F5); new mail in an inbox is announced when the window
  isn't in front.

Where it keeps things: the accounts in `~/.config/hoeen-mail/accounts.json`, the folders and the messages' headers in
`~/.local/share/hoeen-mail/cache.db` (the newest 1000 of a folder), whole messages as they are opened (and the newest
40 of a folder) in `~/.cache/hoeen-mail/messages` (at most 300 MB, the oldest go first). The servers keep the mail:
all of this can go and comes again.

Lean: one thread per account talks to its server, nothing runs while Mail is closed; WebKit is loaded only for the
first HTML message shown; drawn with GTK's cairo renderer.

Tested against a Dovecot (IMAP) and an SMTP server in a container: the folders and their roles, a sync with
previews, an HTML message (the remote picture blocked, its script not run), an attachment, marking read, moving to
the archive, sending, a reply in the right folder and the Sent folder. Not tested: a real Google account, real
providers.

Install (the package `hoeen-mail`; `hoeen-desktop` brings it on new systems):

    ./install.sh
