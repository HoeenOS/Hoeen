Notification test (test VM only)
================================

Thirteen launchers on the desktop, one per kind of desktop notification: a double click sends it, to see how GNOME
Shell 51 shows and handles it in Hoeen's look. Not part of the image; installed into a user's home.

| Launcher             | What it sends                                  | What should happen                                                    |
|----------------------|------------------------------------------------|-----------------------------------------------------------------------|
| Normal               | urgency normal                                 | banner for about 4 s, then in the list (click the clock)              |
| Niedrig              | urgency low                                    | no banner, only in the list                                           |
| Kritisch             | urgency critical                               | stays until closed, expanded; also with Do Not Disturb, over full screen |
| Mit Knöpfen          | actions + default action                       | buttons when expanded; a second notification says what was clicked   |
| Bleibt stehen        | resident + an action                           | stays after "Zählen", counting the presses in place                   |
| Vorübergehend        | transient                                      | not in the list once the banner is gone                               |
| Mit Bild             | image-path (the Hoeen logo)                    | the picture in place of the icon                                      |
| Mit Ton              | sound-name message-new-instant                 | plays the sound when it shows                                         |
| Fortschritt          | replaces_id, 0 → 100 %                         | one notification changing itself, ending as "Fertig kopiert"          |
| Viele auf einmal     | five at once                                   | at most 3 banners queue, the rest go to the list, stacked             |
| Langer Text          | long body with `<b>`, `<i>`, `<u>`             | shortened in the banner, whole when expanded                          |
| App-Benachrichtigung | GNotification (as GTK apps), priority high     | from the app "Benachrichtigungstest", buttons run in the app          |
| Nicht stören         | Do Not Disturb on for 20 s, normal + critical  | the normal one only in the list, the critical one as a banner         |

Things GNOME Shell does that these show (its `messageTray.js` / `notificationDaemon.js`):

- A banner hides only after the user did something while it was shown (an idle screen keeps it), so in a session
  nobody touches, banners stay.
- Notifications that name their app (the `desktop-entry` hint, or a sender whose process belongs to an app) are
  removed the moment that program ends. The test's notifications are therefore sent like `notify-send`'s, tied to no
  app: they stay, each start is its own group in the list. Only "App-Benachrichtigung" comes from an app (a hidden
  launcher `io.github.rettungsreifen.NotificationTest.desktop`); GNotifications stay after the app ended.
- Banners sit below the bar since November 2026 (Glass Panel Hoeen's stylesheet): the floating bar takes no room from
  the screen, so GNOME put them at the very top, over the clock.

Install, in the VM's session (as the user; the folder copied into the VM): `./install.sh`. Remove: `./install.sh
--remove` (the launchers, `~/.local/share/hoeen-notification-test` and the hidden launcher). One kind by hand:
`notification-test.py KIND` (`normal low critical buttons resident transient image sound progress many long app dnd`).
