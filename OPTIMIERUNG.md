# Hoeen schlanker machen – Stand 18. November 2026

Am 17. November haben wir angefangen, Hoeens Verbrauch zu messen und zu senken; am 18. ging es weiter. Hier steht,
was sich dabei geändert hat, um wie viel, und was noch offen ist.

**Gemessen** wurde in der Test-VM (4 Kerne, 5,9 GB RAM, Grafik ohne 3D: GTK und die Shell zeichnen dort in Software)
mit `Image-Hoeen/vm-tests/measure`: einmal vorher, einmal nachher, mit denselben Schritten. Speicherangaben sind PSS
(der Anteil, den ein Prozess wirklich belegt; geteilte Bibliotheken anteilig gerechnet).

> „nachher“ ist die Messung vom 17. abends; die Spalte „18.11.“ die neue Messung mit allem vom 18. (Lüfter und RGB in
> C, ModemManager-Regel, Anmeldebildschirm, das Startabbild), gleiche VM, gleiche Schritte
> (`vm-tests/measure/results-2026-11-18`).

## Auf einen Blick

| | vorher | nachher | Änderung |
|---|---:|---:|---:|
| **RAM belegt in Ruhe, Stand 18.11.** | **1965 MB** | **1263 MB** | **−702 MB (−36 %)** |
| RAM belegt in Ruhe (17.11. abends) | 1965 MB | 1475 MB | −489 MB (−25 %) |
| alle Prozesse zusammen (PSS) | 1524 MB | 945 MB | **−579 MB (−38 %)** |
| davon Hoeens eigene Dienste + Terminal | 355 MB | 63 MB | **−292 MB (−82 %)** |
| davon GNOMEs Dienste | 371 MB | 244 MB | −127 MB (−34 %) |
| davon System (systemd, Netz, Treiber …) | 369 MB | 205 MB | −164 MB (−44 %) |
| davon GNOME Shell | 429 MB | 433 MB | unverändert |
| Prozesse | 135 | 113 | −22 |
| eine geöffnete App | 146–277 MB | 40–70 MB | **meist −100 bis −215 MB je App** |
| Plattenschreiben in Ruhe (5 min, kein Terminal) | 13,9 MB | 5,7 MB | **−59 %** (≈ 4 → 1,6 GB am Tag) |
| Journal-Zeilen in Ruhe (5 min) | 114 | 17 | −85 % |
| laufende Dienste (System / Benutzer) | 37 / 60 | 33 / 51 | −4 / −9 |
| Kontextwechsel pro Sekunde | 418 | 308 | −26 % |
| CPU in Ruhe (alle Kerne) | 0,57 % | 0,54 % (18.11.: 0,47 %) | leicht weniger (war schon niedrig) |
| Start bis zum Desktop | 8,8 s | 8,9 s (18.11.: 8,5 s) | kaum verändert |
| **seit 18.11.:** Startabbild nach dem Start im RAM | 305 MB | 101 MB | **−204 MB** |
| **seit 18.11.:** Initramfs (Datei) | 234 MB | 88 MB | −146 MB |
| **seit 18.11.:** Firefox mit leerem Tab | 754 MB, 14 Prozesse | 533 MB, 8 Prozesse | **−221 MB (−29 %)** |
| **seit 18.11.:** Firefox mit 8 Seiten, 7 davon schlafend | 1958 MB | ≈ 920 MB | **≈ −1 GB** |

## Wohin die restlichen MB gehen (Stand 17.11.; am 18.11. gemessen: 1263 MB, das Startabbild 101 statt 305)

„Belegt“ heißt hier: was der Kernel nicht als verfügbar zählt (MemTotal − MemAvailable). Die PSS-Summe der Prozesse
(945 MB) steckt nur zum Teil darin: Rund 300 MB davon sind Programmdateien und Bibliotheken, die der Kernel jederzeit
verwerfen und neu laden kann; er zählt sie als verfügbar.

| Posten | MB | |
|---|---:|---|
| eigener Speicher der Programme (Heap, Stacks) | 641 | aufgeschlüsselt in der nächsten Tabelle |
| **das Startabbild (Initramfs), nach dem Start nicht freigegeben** | **305** | seit 18.11. nur noch 101, siehe unten |
| Kernel selbst (nicht freigebbare Caches 111, vmalloc 47, Seitentabellen 17, Stacks 9, pro CPU 4) | 188 | |
| gemeinsamer Speicher / tmpfs (davon 32 MB Bildpuffer der Shell in der VM) | 38 | |
| Treiber, ohne eigene Zeile in /proc/meminfo | ≈ 50 | |
| Reserve, die der Kernel bewusst nicht als verfügbar zählt | ≈ 250 | wächst mit dem RAM, ist aber nicht benutzt |

Der eigene Speicher der Programme (641 MB):

| Programme | MB |
|---|---:|
| GNOME Shell (zeichnet in der VM in Software) | 309 |
| ≈ 70 kleine Prozesse (gsd-*, gvfs, NetworkManager, udisks, polkit, cups …) | 77 |
| die Messung selbst und Kurzläufer (Terminal, Messskript, rpm-ostree, Update-Dienst) | 59 |
| nur in der VM: X11 wegen des SPICE-Agenten | 45 |
| systemd und D-Bus | 44 |
| firewalld (Python) | 31 |
| Portale | 28 |
| Evolution-Datendienste (Kalender, Kontakte, Erinnerungen) | 23 |
| Helfer der Shell (Benachrichtigungen, Sperrbildschirm, Kalender) | 17 |
| Audio (PipeWire, WirePlumber) | 11 |
| Hoeens Dienste | 3 |

Gemessen am 17.11. (Programme) und am 18.11. (das Startabbild: jede nicht freigebbare Seite als root einer
Speichergruppe zugeordnet, `vm-tests/measure/unevictable.py`).

### Das Startabbild (18.11.)

Der Kernel entpackt das Initramfs beim Start in ein ramfs. Seit Linux 7.0 (nullfs unter allem) hängt systemd es beim
Wechsel ins System nur aus und leert es nicht mehr; ein Leerlauf-Thread je CPU hält es aber fest, sodass es die
ganze Laufzeit im RAM bleibt. Ein bekannter Kernel-Fehler (systemd-Issue #43911, Christian Brauners Korrektur zielt
auf 7.3+); Fedora 45 läuft auf 7.2. Auf deinem Arch-Host liegt dort nichts. Was Hoeen jetzt dagegen tut
(`Image-Hoeen/image/files/usr/lib/dracut/`):

- Das Initramfs ohne die Grafiktreiber amdgpu, radeon, nouveau, i915 und xe samt Firmware: **234 → 88 MB**. Bis das
  System den Treiber lädt, zeigen Startbildschirm und eine Festplatten-Passwortabfrage über den Framebuffer der
  Firmware (simpledrm). Kleiner heißt auch: schneller geladen, weniger Platz in /boot.
- Direkt vor dem Wechsel löscht ein eigenes dracut-Modul Firmware, Kernel-Module und Microcode aus dem Initramfs; da
  braucht sie niemand mehr. (/usr ist dort schreibgeschützt eingehängt; das Modul hängt es kurz beschreibbar ein.)

| | vorher | jetzt |
|---|---:|---:|
| Initramfs (Datei) | 234 MB | 88 MB |
| nach dem Start im RAM zurückgeblieben | 305 MB | **101 MB (−204 MB)** |

Die 101 MB sind systemd, Bibliotheken und Werkzeuge des Initramfs, verteilt auf Hunderte Dateien; sie werden frei,
sobald Fedora einen Kernel mit der Korrektur ausliefert. Geprüft in der VM: startet, keine fehlgeschlagenen Dienste,
Module und Firmware kommen danach aus dem System.

### Die GNOME Shell (18.11.)

In der VM, jeweils frisch angemeldet und 90 s gewartet: mit unseren 12 Erweiterungen 400 MB (PSS), ohne 314 MB.
**Unsere Erweiterungen kosten also ≈ 86 MB**, GNOME selbst ≈ 314 MB; beides zeichnet die VM in Software, auf echter
Hardware liegt vor allem der Anteil der Shell niedriger.

## Hoeens eigene Dienste

Vorher liefen neun Python-Dienste die ganze Sitzung, mit 17–24 MB je Stück, auch ohne die passende Hardware. Jetzt
sind die, die lange laufen, in C (GLib, die jeder GNOME-Prozess ohnehin geladen hat), und die anderen laufen nur, wenn
sie gebraucht werden.

| Dienst | vorher | jetzt | wann er läuft |
|---|---|---|---|
| Wächter (schließt bei Speichermangel die größte App statt der ganzen Sitzung) | Python, 17 MB | **C, 0,6 MB** | immer; schläft jetzt auf einem Kernel-Signal für Speicherdruck statt nachzusehen |
| Akkus (Restlaufzeit kabelloser Geräte) | Python, 19 MB | **C, 0,7 MB** | immer; der Ohrhörer-Teil (Python) nur, solange ein Bluetooth-Audiogerät verbunden ist |
| Netzwerkfrage (privat oder öffentlich) | Python, 19 MB | **C, 2,0 MB** | immer |
| Update-Hinweis | Python, 19 MB | **C, 0,6 MB** | immer |
| Lüfter | Python, 19 MB | **C, ≈ 1,5 MB** | nur solange er einen Lüfter steuert; 2 min nach dem letzten Aufruf weg (seit 18.11. in C) |
| RGB-Einstellungen | Python, 19 MB | **C, 0,7 MB** | wo etwas leuchtet; ohne Geräte nach 90 s weg (seit 18.11. in C) |
| RGB-Server (OpenRGB) | 20 MB | 20 MB | nur wo etwas leuchtet; sonst beendet ihn der RGB-Dienst |
| Air Share | Python, 24 MB | Python, 24 MB | nur solange Air Share eingeschaltet ist |
| Update-Dienst (Systemdienst) | Python, 19 MB | Python, ≈ 20 MB | nur kurz: eine Minute nach dem letzten Aufruf weg |
| Terminal (geöffnet) | 175 MB | **38 MB** | zeichnet mit cairo statt mit dem Grafiktreiber |

Die Python-Fassungen der sechs C-Dienste liegen noch in `Hardware-Hoeen/daemons/`. Sie werden nicht mehr
installiert, die Tests vergleichen die C-Dienste aber mit ihnen.

## GNOME und System

| Was | vorher | jetzt |
|---|---|---|
| GNOME Softwares Hintergrunddienst | 102 MB, immer | startet erst, wenn man Software öffnet (Updates macht Hoeens Update-Dienst) |
| ibus-typing-booster (Wortvorschläge) | 72 MB | entfernt |
| ibus-Emoji-Fenster | 20 MB | aus (GTKs eigenes Emoji-Fenster bleibt) |
| Energieprofile: tuned + tuned-ppd (Python) | 50 MB | power-profiles-daemon (C), 0,9 MB |
| fwupd (Firmware-Updates) | 30 MB, immer | eine Minute nach der letzten Nutzung weg |
| Firefox als Suchanbieter der Übersicht | 16 MB, blieb nach der ersten Suche | die Übersicht fragt weder Firefox noch Software |
| Datei-Indexer (localsearch) | 12 MB | aus |
| systemd-nsresourced | 6 MB | aus |
| ModemManager | 7 MB | nur wo ein Modem ist (eine udev-Regel; seit der Messung, siehe „Offen“) |
| Smartcard-, USB-Schutz- und Mobilfunk-Dienste von GNOME | 6 MB | starten nicht mehr |
| Mozc (japanische Eingabe) startete bei jeder Anmeldung X11 | | X11 kommt erst mit dem ersten X11-Programm |

## Apps

Der größte Hebel: GTKs GPU-Renderer lädt in jede App den Grafiktreiber, rund 115 MB je geöffnetem Fenster. Für
unsere Apps reicht der cairo-Renderer; sie sehen gleich aus. Gemessen auch auf deiner RTX 3060: Text Editor 159 → 42
MB, Files 164 → 50 MB. Das gilt jetzt auch für GNOME Settings, den Dateiauswahldialog (Nautilus), die Portale und GNOME
Software. Player und Kamera behalten die GPU (Video).

| App | vorher | nachher |
|---|---:|---:|
| Files | 249 MB | 50 MB |
| Passwords | 277 MB | 63 MB |
| Backup | 251 MB | 43 MB |
| Weather | 265 MB | 70 MB |
| Calendar | 226 MB | 48 MB |
| Settings | 190 MB | 40 MB |
| Reminders | 187 MB | 46 MB |
| Disk Utility | 176 MB | 43 MB |
| Calculator | 173 MB | 40 MB |
| Player (behält die GPU) | 169 MB | 109 MB |
| Contacts | 159 MB | 49 MB |
| Clock | 158 MB | 45 MB |
| Notes | 157 MB | 42 MB |
| Text Editor | 156 MB | 44 MB |
| Preview | 146 MB | 43 MB |
| Vitals | 60 MB | 60 MB |
| Chess / Fusion (schon vorher cairo) | 40 / 38 MB | 44 / 41 MB |

## Firefox (18.11.)

Firefox ab Werk schlank (`Desktop-Hoeen/data/firefox/policies.json` → `/etc/firefox/policies`, alles Voreinstellungen,
die man ändern kann): kein vorgeladener „Neuer Tab“ und kein Inhaltsprozess auf Vorrat, als neuer Tab und Startseite nur
Firefox' Suchfeld und Verknüpfungen (seit dem Abend; vorher leer), keine Telemetrie, Studien, Empfehlungen, gesponserten Vorschläge oder KI-Funktionen, strikter
Tracking-Schutz, kein Vorabladen oder spekulatives Verbinden, Hardware-Videodekodierung, kein Autoplay, die Sitzung
einmal pro Minute statt alle 15 s gesichert; dazu **uBlock Origin Lite im Basis-Modus** (blockiert Werbung und
Tracker in Firefox' eigenem Anfragefilter, ohne Skripte in den Seiten) und wie bisher KeePassXC-Browser für Passwords.

Gemessen in der VM (`vm-tests/measure/ffmeasure.py`, `ffvariants.sh`): Firefox mit einem leeren Tab, und mit 8
Alltagsseiten (Spiegel, Bild, Chefkoch, t-online, YouTube, Wikipedia, GitHub, Amazon), je zweimal; alle Prozesse:

| | leerer Tab | 8 Seiten | Prozesse | Erweiterungs­prozess | CPU beim Laden | CPU danach in Ruhe |
|---|---:|---:|---:|---:|---:|---:|
| vorher (Fedora-Standard) | 754 MB | 1958 MB | 21–22 | 42 MB | 36 CPU-s | 18 % eines Kerns |
| schlank, ohne Blocker | 606 MB | 1802 MB | 18 | 43 MB | 28 CPU-s | 11 % |
| schlank + uBlock Origin | 1000 MB | 1960 MB | 18 | 152 MB | 32 CPU-s | 11 % |
| schlank + uBlock Origin Lite | 656 MB | 2053 MB | 18 | 56 MB | 35 CPU-s | 13 % |
| **schlank + uBlock Origin Lite, Basis (ausgeliefert)** | **658 MB** | 1967 MB | 18 | 56 MB | 31 CPU-s | 12 % |

- Die schlanken Einstellungen: −150 MB beim Start (−20 %), 3–4 Prozesse weniger, ein Fünftel weniger CPU beim Laden,
  40 % weniger in Ruhe.
- Ein Blocker kostet hier mehr, als er spart: Die Testseiten zeigen beim ersten Besuch ein Zustimmungsfenster und
  laden Werbung erst danach, also gibt es nichts zu blockieren. Im Alltag (Zustimmung gegeben) lädt Werbung, und dann
  spart der Blocker; das ist nicht gemessen. Von den Blockern kostet uBlock Origin Lite im Basis-Modus am wenigsten
  (eigener Prozess +13 MB), das volle uBlock Origin dauerhaft ≈ 110 MB mehr, kurz nach dem Start fast 400 MB.
- Die Werte der 8 Seiten schwanken von Lauf zu Lauf um bis zu ±130 MB (die Seiten ändern sich laufend);
  belastbar sind vor allem leerer Tab, Prozesszahl und Erweiterungsprozess.

### Firefox' Startskript (18.11., nachmittags)

Statt eines eigenen Firefox-Forks (geschätzt 100–150 MB weniger beim Start, aber alle 4 Wochen neu bauen, eigener
Name, Sicherheitsupdates selbst nachziehen): ein Startskript für Fedoras normalen Firefox (Autoconfig,
`Desktop-Hoeen/data/firefox/hoeen.cfg`; `hoeen.js` daneben schaltet es ein; das Image kopiert beide in Fedoras
Firefox-Ordner). Es kann, was die Richtlinie nicht kann, und alles als Voreinstellung, die man in about:config ändern
kann:

- **Schlafende Tabs:** Ein Tab, der 30 Minuten nicht angesehen wurde, wird entladen wie mit Firefox' eigenem „Tab
  entladen“. Sein Speicher wird frei, der Tab bleibt stehen und lädt beim Anklicken wieder, an derselben Stelle und mit
  dem, was in Formulare getippt war. Nie: der vordere Tab, angeheftete Tabs, private Fenster, Tabs mit Ton, im
  Bild-im-Bild, mit Kamera, Mikrofon oder Bildschirmfreigabe, Seiten mit Benachrichtigungs-Erlaubnis (Chats, Mail),
  Seiten, die vor dem Verlassen fragen (ungesicherte Eingaben). Einstellbar: `hoeen.tabs.sleepAfterMinutes` (0 = nie).
- **Ein Prozess pro Website** statt bis zu vier: Mehrere Tabs derselben Seite teilen sich einen.
- **Aus:** die Hintergrund-Feeds der Neuer-Tab-Seite bis auf Suchfeld und Verknüpfungen (Geschichten, Wetter,
  Widgets, Werbung, gesponserte Verknüpfungen), Vorschaubilder besuchter Seiten dafür, der Hängen-Wächter in jedem Webseitenprozess (sammelt nur für
  die Telemetrie), was hinter Telemetrie und Studien noch läuft, Firefox Suggest' Datenbank, Trend-Suchen in der
  Adressleiste, der Hinweis „Vorherige Tabs öffnen?“.
- In der Richtlinie dazu: Firefox' eigener KI-Schalter auf „gesperrt“, nur die Übersetzung bleibt (läuft auf dem
  Rechner).
- Firefox beendet sich, wenn so ein Startskript einen Fehler hat; darum ist jeder Teil abgesichert. Getestet auf dem
  Host in einer privaten Firefox-Kopie ohne Fenster: Einstellungen greifen, Tabs schlafen nach der eingestellten Zeit
  ein, angeheftete Tabs und Seiten mit Benachrichtigungs-Erlaubnis bleiben wach.
- Das Design war schon da: MacTahoes Firefox-Theme (rot-gelb-grüne Fensterknöpfe, Leiste wie macOS) richtet
  `hoeen-look-setup` in jedem Profil ein.
- Gemessen in der VM (`vm-tests/measure/ffcfg.sh`, alle Varianten in einer Sitzung, die VM mit 4 GB; je zwei Läufe
  mit 8 Seiten):

| | ohne Startskript | **mit Startskript** |
|---|---:|---:|
| leerer Tab | 659 MB, 10 Prozesse | **533 MB, 8 Prozesse (−126 MB, −19 %)** |
| davon im Hintergrund geladen, ohne dass man etwas tut | 3,5 MB | 0,1 MB |
| 8 Seiten offen | 2131 / 1966 MB | 1874 / 2055 MB (im Rauschen) |
| CPU beim Laden | 40 / 32 CPU-s | 32 / 33 CPU-s |
| CPU danach in Ruhe | 15 / 12 % eines Kerns | **9 / 10 %** |
| 8 Seiten, 7 davon eingeschlafen (Test: nach 1 statt 30 Minuten) | – | **932 / 911 MB, 8 statt 18 Prozesse** |

- Beim leeren Tab fällt ein ganzer Webseitenprozess (≈ 100 MB) weg: Ohne das Skript lud Firefox im Hintergrund für
  die Neuer-Tab-Seite (Feeds, Vorschaubilder), obwohl sie leer ist.
- Schlafende Tabs halbieren Firefox mit vielen offenen Tabs: Was man 30 Minuten nicht angesehen hat, kostet fast
  nichts mehr, bis man es anklickt.
- Das MacTahoe-Design kostet ≈ 24 MB (ohne Theme 509 statt 533 MB beim leeren Tab).

### Startseite statt leerer Seite (18.11., abends)

Beim Testen in der VM: „man sieht nichts, ein Tab ist offen, aber da ist nichts“. Gemeint war die leere Start- und
Neuer-Tab-Seite (`about:blank`). Das war Absicht, sah aber kaputt aus. Jetzt zeigen beide Firefox' eigene Seite,
aber nur Suchfeld und Verknüpfungen (die meistbesuchten Seiten, eigene anheftbar). Keine Geschichten, keine
gesponserten Verknüpfungen (ohne Startskript zeigte sie Otto, Temu, adidas), kein Wetter, keine Widgets, keine
Hintergrundbilder. Ihr Prozess endet, sobald keine solche Seite mehr offen ist (Firefox hält ihn sonst für immer).

- Die Seite braucht von den Feeds nur `places`, `favicon`, `system.topsites` (Verknüpfungen) und
  `externalcomponentsfeed` (das Suchfeld; ohne ihn fehlt es). Ohne diese vier bleibt sie ganz leer.
- Gemessen auf dem Host in der Test-Shell (Firefox-Kopie mit Richtlinie, Startskript, Theme; frische Profile, je der
  zweite Start, zwei Läufe): leere Seite 506 / 503 MB, Startseite **538 / 536 MB, also ≈ +32 MB, solange sie offen
  ist**. Nach dem Aufrufen einer Seite ist ihr Prozess weg; ein neuer Tab startet ihn wieder.

## Plattenschreiben im Leerlauf

Jede Journal-Zeile kostet auf btrfs zig Kilobyte Schreiben, das nutzt die SSD ab. Von 117 Zeilen in 5 Minuten
waren 100 derselbe Fehlversuch: Der Bluetooth-Wächter des RGB-Servers fragte alle 3 s nach BlueZ und startete es
dabei (auf einem Rechner ohne Bluetooth scheitert das jedes Mal). Er fragt jetzt, ohne zu starten. Dazu warnte das
Terminal zweimal pro Sekunde über einen beendeten Prozess. Ergebnis: 114 → 17 Zeilen, 13,9 → 5,7 MB in 5 Minuten.

## Fehler, die dabei gefunden und behoben wurden

- **Schnelleinstellungen und Vitals im grauen GNOME-Stil bis zum Neustart** (der Fehler, den du schon länger hattest):
  Glass Panel lud sein Stylesheet in einer Schleife dutzende Male, ausgelöst durch Sperren/Entsperren, Hell/Dunkel,
  hohen Kontrast oder das Neuladen der Erweiterung. Behoben in `Glass-Panel-Hoeen/folders.js`.
- **Bluetooth-Spam** des RGB-Servers und **Terminal-Warnungen** (siehe oben).
- **ModemManager-Regel**: Die erste Fassung sprang auch bei Ethernet und seriellen Ports an; jetzt nur bei echten
  Modems.
- **RGB-Server blieb laufen** (C-Fassung, 18.11.): Der RGB-Dienst beendete sich so schnell, dass systemd seinen
  `systemctl stop` für den Server mit abräumte. Er wartet jetzt darauf; der Test erkennt das künftig.
- **Der Anmeldebildschirm startete unsere Dienste** (älter, 18.11. gefunden): GNOME 51 lässt ihn als eigenen Benutzer
  laufen, und der startete Wächter, Akkus, RGB-Server, RGB-Dienst und die Look-Einrichtung. Sein RGB-Server belegte den
  Port, sodass deiner beim Anmelden zuerst scheiterte. Sie laufen jetzt nur noch in echten Sitzungen (wie
  Netzwerkfrage, Update-Hinweis und Backup schon vorher).
- **Härtung**: Fedora baute die C-Dienste ohne PIE (keine zufälligen Adressen fürs Programm selbst); jetzt mit.
- **Startabbild im RAM** (18.11.): Linux 7.x gibt das ausgehängte Initramfs nicht frei (Kernel-Fehler, siehe „Das
  Startabbild“); Hoeen hält es jetzt klein und löscht vor dem Wechsel, was nicht mehr gebraucht wird.

## Wie getestet

- Speicher, CPU, Platte und Dienste: Messung in der VM vorher/nachher (`Image-Hoeen/vm-tests/measure`, `compare.py`).
- Die C-Dienste: 61 Prüfungen in `Hardware-Hoeen/native/tests` (`make -C native check`), jeweils mit nachgebauten
  Gegenstellen auf einem eigenen D-Bus. Lüfter auf einem nachgebauten `/sys/class/hwmon`, dazu ein reiner
  Lesevergleich auf deinem PC (gleiches Ergebnis wie Python). RGB gegen einen nachgebauten OpenRGB-Server: Python und C
  senden dieselben Pakete, Byte für Byte, und geben dieselben Antworten. AddressSanitizer: keine Speicherfehler, keine
  Lecks. Deine echten Lüfter, LEDs und Einstellungen wurden dabei nicht angefasst.
- In der VM: `check.sh` (welche Dienste laufen), `fr.sh` (Lüfter und RGB), `gdm.sh` (was der Anmeldebildschirm
  startet), `unevictable.py` (wem der nicht freigebbare Speicher gehört), `rootmount.py` (was unter dem
  System-Mount liegt), `trim.sh` (ob das Initramfs vor dem Wechsel aufgeräumt wurde), `shellmem.sh` (die Shell mit
  und ohne Erweiterungen).

## Offen

1. **Das Startabbild**: 101 MB bleiben bis zum Kernel mit Brauners Korrektur (siehe oben). Auf echter Hardware noch
   ansehen: Startbildschirm und Passwortabfrage ohne die Grafiktreiber im Initramfs.
2. **Neue Gesamtmessung.** Die Zahlen oben sind vom 17. abends. Seitdem: Lüfter und RGB in C, ModemManager nur noch mit
   Modem (≈ 7 MB), Anmeldebildschirm ohne unsere Dienste, das Startabbild 204 MB kleiner im RAM. Eine neue Messung
   würde das bestätigen.
3. **Echte Hardware.** Lüfter- und RGB-Dienst in C liefen bisher gegen nachgebaute Hardware und in der VM, die keine
   Lüfter und LEDs hat. Auf deinem PC lief nur der Lesevergleich der Lüfter. Lüfter wirklich steuern und LEDs schalten
   steht noch aus. Dafür muss das neue Paket auf deinen Rechner oder das Image auf echte Hardware; das entscheidest du.
4. **Arch-Paket `hoeen-rgb`** hat die Korrektur für den Anmeldebildschirm noch nicht (das Image schon). Sie kommt hinein,
   wenn `OpenRGB-Hoeen/arch/install.sh` wieder baut.
5. **Clock** braucht in Ruhe 2,3 % eines Kerns (die Sekundenzeiger). Noch nicht angegangen.
6. **Noch in Python**, aber nur zeitweise aktiv: Update-Dienst (≈ 20 MB, solange er läuft), Air Share (24 MB, solange
   eingeschaltet), Ohrhörer-Helfer, die Helfer der Einstellungsseiten (Speicher, Apps, Systembericht, Internetkonten)
   und die einmalige Lüftertreiber-Suche. Kandidaten für C, falls sie stören.
7. **GNOME Shell** belegt in der VM 400 MB, davon ≈ 86 MB unsere Erweiterungen (siehe oben). Welche Erweiterung wie
   viel kostet, ist noch nicht einzeln gemessen. Eine eigene Shell statt GNOME Shell: geprüft und verworfen (eigener
   Compositor plus die ganze Oberfläche, Jahre Arbeit, alle Erweiterungen neu, realistisch 100–150 MB gespart);
   sinnvoller ist, die teuren Erweiterungen einzeln zu messen und zu verbessern. Die Shell zeichnet in der VM ohne Grafikkarte; auf echter Hardware
   anders.
8. **firewalld** (Python, 31 MB, läuft immer): Die Firewall braucht ihn, wenn Netze wechseln. Ein Ersatz wäre ein
   größerer, sicherheitsrelevanter Umbau. Noch nicht angegangen.
9. **Nur in der VM**: Xwayland und zwei Helfer (≈ 85 MB) starten beim Anmelden, weil der SPICE-Agent (geteilte
   Zwischenablage) ein X11-Programm ist. Auf einem echten Rechner nicht.
10. **Shell mit Erweiterungen** in Ruhe: 0,14 → 0,24 CPU-Sekunden pro Minute (0,2 → 0,4 % eines Kerns). Klein,
   wahrscheinlich Messrauschen, nicht untersucht.
11. **RGB-Seite nach einer Pause**: Sie startet die Dienste wieder; die erste Antwort heißt dann etwa 2 s lang „nicht
   verbunden“. Das war mit Python genauso.
12. **Größe des Images**: 10,9 GB, davon Wine 2,1 GB (nur Platte, kein RAM). Nicht angegangen.
13. **Firefox im Alltag** (mit gegebener Zustimmung, viele Tabs) ist noch nicht gemessen; erst dort zeigt sich, was
   der Blocker spart.
14. **Nichts committet.**
