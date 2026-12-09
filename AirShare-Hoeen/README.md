Air Share Hoeen
===============

Receive files from nearby devices, from an **Air Share** switch in the quick settings (next to Bluetooth):

- **iPhones, iPads and Macs** send with AirDrop. They list this computer while their AirDrop is set to "Everyone for
  10 Minutes"; it accepts what they send.
- **Android phones** send with Quick Share (Nearby Share) when they are on the same network (Wi-Fi or cable, the same
  router). A notification asks first, with the PIN the phone shows too: *Accept* or *Decline* (no answer in a minute is
  a no). The Dynamic Island of Widgets Hoeen asks the same.
- The switch makes this computer visible for 10 minutes, an hour or until turned off (its menu); both kinds of devices
  see the name set in Settings → System → About. The menu turns Apple devices and Android phones on and off one by one.
- Files land in Downloads and are announced in a notification (a photo with its preview): clicking it opens the file,
  "Show in Files" shows it. A shared link opens in the browser (http and https only); text from Android becomes a text
  file. The Dynamic Island shows what is coming in and how far it got.
- While visible, the Air Share icon is in the top bar.

Built on open-source projects:

- [omdrop-owl](https://github.com/t4t5/omdrop-owl) (GPL): AirDrop's radio part. Apple's Wi-Fi link (AWDL) runs in
  userspace through [OWL](https://github.com/seemoo-lab/owl) on a monitor interface; a root helper
  (`/usr/lib/omdrop/omdrop-discoverable`, through pkexec) sets it up and announces this computer
- [omdrop](https://github.com/brentkearney/omdrop-plugin) (MIT): the AirDrop receiver, `airdrop-serve.py`, which speaks
  AirDrop's HTTPS protocol on `awdl0`
- Quick Share is our own receiver (`daemon/quickshare.py`), written from the protocol description of
  [NearDrop](https://github.com/grishka/NearDrop) (PROTOCOL.md and the protocol buffer definitions it collected from
  Chromium)

Wi-Fi pauses while AirDrop is visible
-------------------------------------

Intel Wi-Fi cards can't send AirDrop's frames while connected to a network, so omdrop-owl runs them in its
"exclusive" mode: Wi-Fi is off while this computer is visible to Apple devices and reconnects by itself afterwards
(about 5 seconds). With a LAN cable the internet keeps running; without one the switch's menu says that the computer is
offline meanwhile. Quick Share needs no such thing: with Apple devices turned off in the menu, Wi-Fi stays on. Cards
that can do both (some MediaTek and Realtek ones) keep Wi-Fi on for AirDrop too; their access point then has to be on
channel 6, 44 or 149 (see omdrop-owl's README).

Tested on an Intel AX210 (kernel 7.2.9) with an iPhone: visible on channel 6, the phone found it within a minute, a
photo of 900 KB arrived in about 4 seconds, and Wi-Fi came back 5 seconds after the window. Quick Share was tested
against a client that plays the phone (handshake, PIN, encryption, consent, a file in chunks, a link); with a real
Android phone it is still to be tried.

Our patch (`patches/omdrop-owl-01-channel-6-first.patch`): omdrop-owl tries channels 44 and 149 first in exclusive
mode; an AX200 starts on 149 but never hears the phone's data there (omdrop-owl issue #1), so channel 6 comes first.
`/etc/omdrop/channels` (frequencies in MHz, in order) overrides the order to try others.

Install
-------

    ./install.sh

builds and installs omdrop-owl (`build-radio.sh`, only when its pinned commit or the patches changed), the
`airshare-hoeen` package (the service, the Quick Share receiver, omdrop's AirDrop receiver, units, icon) and links the
extension. Log out and back in once for the switch. Running it again updates everything; it also replaces MacTahoe
AirDrop, this project's earlier name (its settings carry over). `./uninstall.sh` removes it all but keeps `~/.omdrop`
(the AirDrop receiver's self-signed identity) and the received files.

`./test-airdrop.sh` is the manual AirDrop test without the desktop parts: visible for 10 minutes with the receiver in
the terminal, every log kept in `~/.cache/airshare-hoeen/logs/`.

How it fits together
--------------------

- `daemon/hoeen-airshared`: user service on the session bus (`io.github.rettungsreifen.AirShare1`: `GetState` as
  JSON, `Start`, `Stop`, `SetWindow` in minutes, `SetProtocol("apple"|"android", enabled)`, `Accept(id)`,
  `Decline(id)`, signals `Changed` and `Transfer(JSON)`), D-Bus activated by the extension. For AirDrop, `Start` runs
  the helper through pkexec (omdrop-owl's polkit action lets the active session do it without a password), then starts
  the receiver unit and follows its journal for what it was asked and what it stored. Quick Share runs in the service
  itself. When the helper ends AirDrop's window itself (time is up, its radio program quit, the card was reset) `awdl0`
  goes and AirDrop turns off, reporting why unless the time was up. Stopping the service (logout) gives Wi-Fi back
  first.
- `daemon/quickshare.py`: announced over mDNS (`_FC9F5ED42C8A._tcp`, python-zeroconf) with TCP port 45721 (any other
  when it is taken; Hoeen OS's firewall opens 45721 and AirDrop's 8771: firewalld service `hoeen-airshare`); UKEY2 key
  exchange (P-256, HKDF-SHA256), AES-256-CBC with HMAC-SHA256, Nearby Connections' and Nearby Share's frames encoded by
  hand (the few protocol buffer fields used), keep-alives, files written in their chunks.
- `data/hoeen-airshare-receiver.service`: the AirDrop receiver as the user, never enabled, hardened like omdrop's own
  unit: it may write only `~/Downloads` (another download folder gets a drop-in) and `~/.omdrop`. Its name and folder
  come from `~/.config/hoeen-airshare/receiver.toml`, which the service writes before each start.
- `extension/`: the switch (`airshare-hoeen@rettungsreifen`), hidden when the service is not installed.
- `daemon/hoeen-airshare-send`, `daemon/quickshare_send.py`: sending (below).

**Sending** (since 2026-11-19): `hoeen-airshare-send FILE…`, a window like macOS's AirDrop sheet, opened by Share in
Files (a file's menu), Photos (a picture, or several chosen) and Preview.

- Android phones and tablets show up as they are found on the network (mDNS, `_FC9F5ED42C8A._tcp`): they must be
  visible (Quick Share set to "Everyone", or its share screen open); a phone that hides its name shows as "Android
  Phone". `daemon/quickshare_send.py` is the sending half of our Quick Share (NearDrop's protocol): UKEY2 as the
  client, the files introduced, the phone's user accepts (the PIN shows on both), the files go in 512 KB chunks, keep-
  alives answered on the way.
- iPhones, iPads and Macs: "Look for Apple Devices" turns on AirDrop's radio window through the service (on Wi-Fi
  cards that can't do both, Wi-Fi pauses meanwhile, as when receiving); omdrop-owl's `send-to-peer --list --names`
  asks each peer for its name, `send-to-peer --mac … --wait 30` sends. They must have AirDrop receiving set to
  "Everyone for 10 Minutes".
- A tile shows the PIN, waiting, the progress and Sent / Declined / Not sent; a click on a tile that is sending stops it.
- Tested: the sender against our own receiver over mDNS on this computer (3 MB and a photo, both arrived identical),
  and the window finding it and a phone on the network and sending. AirDrop sending needs a real iPhone: not tested
  here.

Not yet: showing up on iPhones set to "Contacts Only" (needs an Apple-issued identity, see omdrop's README).
