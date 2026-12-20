# Home KI

Deutschsprachiger Sprachassistent für den Dauerbetrieb im Wohnraum: FHEM bedienen,
Internetzugang prüfen, allgemeine Fragen über einen separaten Qwen-Rechner beantworten.
Auftrag und Regeln: [init.md](init.md).

**Stand: Schritt 8.** Netzdiagnose echt, FHEM lesend und schaltend für ausdrücklich
freigegebene Geräte und Aktionen (derzeit nur das Highboard, `on`/`off`). Qwen ist simuliert,
Audio gibt es noch nicht.

## Installieren und aktualisieren

Voraussetzung: Python ≥ 3.11 mit `venv` (Ubuntu: `sudo apt install python3-venv`).

```bash
git clone git@github.com:derska/carson.git && cd carson
./install.sh            # oder ./install.sh --test (zusätzlich pytest installieren und ausführen)
```

`install.sh` braucht kein sudo und ändert nichts am System. Es legt an:
- `.venv/` im Projektordner mit Home KI (editierbar installiert, `git pull` wirkt sofort),
- den Befehl `~/.local/bin/homeki` (ab der nächsten Anmeldung im PATH; `--no-link` überspringt das),
- `~/.config/homeki/config.yaml` aus der Vorlage, aber nur, falls noch keine Konfiguration existiert.

Aktualisieren: `git pull && ./install.sh`.
Entfernen: `rm ~/.local/bin/homeki`, dann den Projektordner und ggf. `~/.config/homeki/` löschen.

## Als Systemdienst installieren (/opt/homeki)

Startet beim Booten ohne Anmeldung, läuft als eigener Benutzer `homeki` mit Härtung und wird bei
Fehlern neu gestartet. Die Befehle mit sudo führt der Betreiber selbst aus.

```bash
cd ~/DEV/carson
sudo deploy/install-system.sh config.yaml     # Konfiguration nur beim ersten Mal übernommen
sudo systemctl enable --now homeki
sudo usermod -aG homeki "$USER"               # danach neu anmelden
```

| Was | Wo |
|---|---|
| Programm (gehört root, nur lesbar) | `/opt/homeki/src`, `/opt/homeki/venv` |
| Konfiguration (`root:homeki 0640`) | `/etc/homeki/config.yaml` |
| Unit | `/etc/systemd/system/homeki.service` (Vorlage: [deploy/homeki.service](deploy/homeki.service)) |
| Socket (Gruppe `homeki`) | `/run/homeki/homeki.sock` |
| Protokoll | `journalctl -u homeki` |

- **Update:** `sudo deploy/install-system.sh` erneut ausführen. Ein laufender Dienst wird neu gestartet,
  `/etc/homeki/config.yaml` bleibt unverändert.
- **Konfiguration ändern:** `sudoedit /etc/homeki/config.yaml && sudo systemctl restart homeki`.
- **Stoppen:** `sudo systemctl stop homeki`. **Nicht mehr beim Booten starten:** `sudo systemctl disable homeki`.
- **Entfernen:** `sudo systemctl disable --now homeki && sudo rm /etc/systemd/system/homeki.service &&
  sudo systemctl daemon-reload && sudo rm -r /opt/homeki /etc/homeki && sudo userdel homeki`.
- Der Dienst wartet beim Booten bewusst nicht auf das Netz (`network.target`, nicht
  `network-online.target`), damit er auch ohne Internet startet.

## Konfiguration

Ohne `--config` wird in dieser Reihenfolge gesucht: `$HOMEKI_CONFIG`, `./config.yaml`,
`~/.config/homeki/config.yaml`, `config.yaml` im Projektordner, zuletzt `config.example.yaml`.
**Tipp:** `~/.config/homeki/config.yaml` übersteht ein Neuklonen des Projekts, eine
`config.yaml` im Projektordner nicht (sie ist nicht versioniert).

- Modi je Adapter: `fhem.mode` = `simulation` | `readonly` | `live`, `diagnostics.mode` = `simulation` | `real`.
  Qwen ist immer simuliert, bis die API bekannt ist.
- Echtes Schalten nur mit `fhem.mode: live` **und** `live_actions` am Gerät. Alles andere wird
  abgelehnt, bevor eine Anfrage an FHEM geht.
- Antworten, die auf simulierten Adaptern beruhen, beginnen mit `[SIMULATION]`.
- Die Ausgangslage der Simulation (Lampenzustände, Netzergebnisse, Qwen an oder aus, FHEM-Timeout)
  steht im Abschnitt `simulation:` der Konfiguration.

## Starten

```bash
homeki                                                  # interaktiv
homeki --text "Schalte das Highboard ein"               # eine Eingabe, dann Ende
homeki --text "Ist das Internet erreichbar?" -v         # mit Laufzeitprotokoll (ohne Inhalte)
homeki --text "Schalte das Licht ein" --confidence 0.5  # geringe Erkennungssicherheit simulieren
```

Ohne Link geht es auch mit `.venv/bin/homeki` oder `.venv/bin/python -m homeki`.
Eingaben und Antworten werden nicht gespeichert, auch nicht im interaktiven Modus.

### Aufnahmetest (noch ohne Spracherkennung)

```bash
homeki listen            # Enter, nach dem Ton sprechen; Ende automatisch bei Stille
homeki listen --echo     # Aufnahme danach über den Lautsprecher abspielen
```

Signaltöne: aufsteigend = ich höre zu, absteigend = Aufnahme beendet, tief doppelt = nichts gehört.
Es wird nichts gespeichert. Nur zum Testen und ausdrücklich: `--save-wav ORDNER`.
Einstellungen im Abschnitt `audio:` der Konfiguration (Gerät, Sprachschwelle, Stillezeit, Höchstdauer,
Vorlauf, Stille vor der Wiedergabe).

### Als Dienst

```bash
homeki serve                 # läuft im Vordergrund, Ende mit Strg+C oder SIGTERM
homeki --text "…"            # geht automatisch an den laufenden Dienst
homeki --local --text "…"    # Dienst umgehen
```

- Läuft `homeki serve`, schickt `homeki` Eingaben über einen Unix-Socket an den Dienst. Sonst
  verarbeitet es sie lokal wie bisher. Mit `--config` wird immer lokal gearbeitet.
- Socket: `$HOMEKI_SOCKET`, sonst `$RUNTIME_DIRECTORY/homeki.sock` (systemd), `/run/homeki/homeki.sock`,
  `$XDG_RUNTIME_DIR/homeki/homeki.sock`. Rechte `0660`: Wer Besitzer oder Gruppe ist, darf Befehle
  senden. Ein verwaister Socket wird beim Start ersetzt, ein zweiter Dienst startet nicht.
- Rückfragen: „Schalte das Licht ein“ → „In welchem Raum?“ → „Wohnzimmer“. Das funktioniert im
  interaktiven Modus und über den Dienst, je Verbindung, 30 s lang. Die Antwort darf nur Raum-,
  Geräte- und Zustandswörter enthalten, sonst gilt sie als neue Eingabe. „Nein“ oder „abbrechen“
  verwirft die Rückfrage.
- Meldet sich bei systemd mit `READY=1` und `STOPPING=1` (für `Type=notify`).

## Testen

```bash
.venv/bin/python -m pytest      # vorher einmal ./install.sh --test
```

Die Tests blockieren jeden Netzwerkzugriff (`tests/conftest.py`).

## Beenden

- `homeki --text …` beendet sich nach der Antwort selbst.
- Interaktiv: `ende`, Strg+D oder Strg+C.
- Dienst: Strg+C oder `kill -TERM <pid>`; der Socket wird aufgeräumt. Eine systemd-Unit folgt.

## Aufbau

| Pfad | Aufgabe |
|---|---|
| `homeki/core/normalize.py` | Text normalisieren (Kleinschreibung, Umlaute, Satzzeichen) |
| `homeki/core/intents.py` | Regelbasierte Absichtserkennung mit Sperrliste und strikter Wortliste |
| `homeki/core/assistant.py` | Geräteauswahl, Berechtigung, Adapteraufrufe, Antworten |
| `homeki/fhem/` | Schnittstelle `FhemAdapter`, Simulation, `http.py` (FHEMWEB, nur lesen, CSRF) |
| `homeki/diagnostics/` | Schnittstelle, Simulation, `network.py` (echte Prüfung), Auswertung |
| `homeki/qwen/` | Schnittstelle `QwenAdapter` und Simulation |
| `homeki/config.py` | Laden und Prüfen der Konfiguration |
| `homeki/cli.py` | Befehl `homeki`: einzelne Eingabe oder interaktiv, Konfigurationssuche |
| `homeki/service.py` | Dienst `homeki serve`: Unix-Socket, JSON-Zeilen, systemd-Notify, Client |
| `homeki/audio/` | Audio: `alsa.py` (arecord/aplay, auch BlueALSA), `capture.py` (Sprechende-Erkennung), `tones.py` |
| `homeki/core/dialog.py` | Gesprächszustand für Rückfragen (nur im Speicher, 30 s) |
| `install.sh` | Installation ohne sudo (venv, Befehl, Konfiguration) |

Die Module `audio`, `speech` und `documents` folgen in späteren Schritten.

### Verarbeitungsreihenfolge

1. Shell-Zeichen (`; | & $ \` < > { } \`) oder gesperrte Begriffe (Tür, Tor, Schloss, Alarm,
   öffnen, verriegeln …): **gesamte Eingabe ablehnen**.
2. Steuerbefehl (schalte/mach …, einschalten …): Jedes Wort muss bekannt sein. Ein fremdes Wort,
   ein zweites Verb oder „und“/„dann“ führt zur Ablehnung des gesamten Befehls.
3. Geräteauswahl nur über die konfigurierte Liste. Bei Mehrdeutigkeit wird nachgefragt.
4. Nach dem Schreiben wird genau einmal nachgelesen. Ohne Bestätigung ist das Ergebnis „unklar“,
   es gibt **nie** einen zweiten Schreibversuch.
5. Abfragen (Licht, Internet) lesen nur.
6. Andere Steuerverben (stelle, dimme, öffne …): lokal ablehnen.
7. Alles Übrige ist eine allgemeine Frage an Qwen. Die Antwort ist reiner Ausgabetext.

Bei einer Erkennungssicherheit unter `min_confidence` wird kein Adapter aufgerufen.
Protokolliert werden nur Art der Absicht, Ergebnis und Laufzeit, ohne Eingabetext oder Antwort.

### Bekannte Einschränkungen (bewusst konservativ)

- Fragen, die gesperrte Wörter enthalten, z. B. „Warum quietscht die Tür?“, werden ebenfalls
  abgelehnt und nicht an Qwen gegeben.
- Keine Rückfrage-Dialoge: Auf „In welchem Raum?“ muss der ganze Befehl neu gesprochen werden.
- Nur ein Befehl pro Eingabe.

## Protokoll

### Schritt 1: Texteinstieg mit Simulation (2026-12-18)

**Tatsächlich getestet** (Zielgerät G3 Plus, Ubuntu 26.04.1, Python 3.14.4, pytest 9, venv):
- `python -m pytest`: 51 Tests bestanden. Abgedeckt sind die sieben Pflichtfälle einschließlich
  der aufgerufenen Adapter, Varianten der Formulierung, Erkennungssicherheit, Freigaben,
  Konfigurationsprüfung, CLI-Kennzeichnung und Protokolle ohne Inhalte.
- CLI manuell für alle Pflichtfälle ausgeführt, Ausgaben wie erwartet.

**Ausstehende Hardwaretests:** alle (Mikrofon, Lautsprecher, N150-Laufzeiten, FHEM, Qwen,
echtes Netz).

**Benötigte Angaben für die erste echte Anbindung:**
- FHEM: URL der freigegebenen Schnittstelle (FHEMWEB?), Authentifizierung (Basic Auth?),
  CSRF-Token-Verfahren (`csrfToken`), echte Gerätenamen und Readings für die Testlampe.
- Ob zunächst ein eigener, nur lesender FHEM-Benutzer bzw. eine eigene Instanz genutzt werden kann.
- Netzdiagnose: Router-Adresse sowie zwei bis drei unabhängige Testziele (IP und Name).
- Qwen: API-Format (z. B. OpenAI-kompatibel), Adresse, Modellname, Zugangsdaten.

### Schritt 2: Echte Diagnose, FHEM nur lesend (2026-12-19)

**Umgesetzt:**
- Diagnose (`diagnostics.mode: real`): Router per TCP (Ports 53, 80, 443; eine Abweisung zählt
  als erreichbar), DNS über den System-Resolver, Testziele per TCP 443, alles parallel mit
  Zeitlimit 2 s pro Prüfung. Keine Shell-Befehle. Ein einzelnes ausgefallenes Ziel gilt nicht
  als Internetausfall.
- FHEM (`fhem.mode: readonly`): FHEMWEB per HTTP, nur `jsonlist2 <Name>`, CSRF-Token aus
  `X-FHEM-csrfToken` (wird bei Ablehnung einmal erneuert), optional Basic Auth. Schaltbefehle
  lehnt der Assistent ab, bevor eine Anfrage gesendet wird, und der Adapter verweigert sie zusätzlich.

**Tatsächlich getestet** (auf dem Zielgerät G3 Plus):
- `python -m pytest`: 75 Tests bestanden (FHEMWEB- und Netzprüfung mit simuliertem Transport).
- Gegen das echte FHEM (FHEMWEB, CSRF aktiv): „Ist das Highboard
  an?“ → „ausgeschaltet“ (übereinstimmend mit FHEM), etwa 25 ms. „Schalte das Highboard ein“
  wird abgelehnt, es wurde keine Anfrage gesendet.
- Echte Diagnose: Router, google.de, suse.de erreichbar, etwa 25 ms.
- Fehlerfälle echt: falscher FHEM-Port → verständliche Meldung nach 0,1 s; nicht vorhandener
  Router → „Internet erreichbar, Router antwortet nicht“ nach etwa 3 s; nicht auflösbares Ziel →
  wird einzeln genannt.

**Offen / zu klären:**
- Das Standard-Gateway des Zielgeräts unterscheidet sich vom ursprünglich genannten Router (in Schritt 3 gelöst).
  Auf dem Zielgerät prüfen, welcher Router gemeint ist.
- DNS-Ausfall und Internetausfall lassen sich nur mit einem Testziel mit fester IP-Adresse
  unterscheiden (`ip:` in `diagnostics.targets`). Bisher ist keines konfiguriert.
- Ein Router-Ausfall wird erst nach etwa 3 s gemeldet (drei Ports nacheinander je 1 s).

**Ausstehende Hardwaretests:** Mikrofon, Lautsprecher, Laufzeiten auf dem N150, Kaltstart.

### Schritt 3: Highboard schalten, zweiter Router, IP-Testziel (2026-12-19)

**Freigabe:** Highboard (`MQTT2_DEVICE`), Aktionen `on` und `off`, erteilt am 2026-12-19.

**Umgesetzt:**
- `fhem.mode: live` mit `live_actions` je Gerät. Der Adapter kennt nur die freigegebenen Paare
  (Gerät, Zustand) und sendet ausschließlich `set <Name> on|off`, genau einmal. Keine
  Wiederholung bei Timeout, CSRF-Ablehnung oder Fehlermeldung.
- Nach dem Schalten wird bis zu `confirm_timeout_s` (2 s) alle 0,25 s nachgelesen. Ohne
  Bestätigung lautet das Ergebnis „unklar“.
- Diagnose: `router` (lokales Gateway) und `upstream` (Internet-Router)
  werden getrennt geprüft. google.de hat in der lokalen Konfiguration zusätzlich eine feste IP (aufgelöst am
  2026-12-19), damit sich DNS-Ausfall und Internetausfall unterscheiden lassen.

**Tatsächlich getestet** (Zielgerät G3 Plus, echtes FHEM):
- `python -m pytest`: 88 Tests bestanden.
- Highboard: aus → „Schalte das Highboard ein“ → „ist jetzt eingeschaltet“ (0,4 s inklusive
  Programmstart) → Abfrage „eingeschaltet“ → „Schalte das Highboard aus“ → „ausgeschaltet“.
  Endzustand wie Ausgangszustand (aus). Ob die Lampe physisch geschaltet hat, ist noch zu bestätigen.
- Diagnose echt: Gateway, Internet-Router, google.de, suse.de erreichbar, 33 ms.

**Offen:**
- Die Google-IP kann sich ändern. Antwortet sie nicht mehr, erscheint google.de trotzdem als
  erreichbar, solange DNS funktioniert. Bei Bedarf ein stabileres IP-Ziel wählen.
- Der Timeout-Fall gegen das echte FHEM wurde nicht provoziert, nur in den Tests.

### Schritt 4: Befehl `homeki`, interaktiver Modus, install.sh (2026-12-19)

Hinweis: Alle bisherigen Tests liefen bereits auf dem Zielgerät (G3 Plus, Hostname `carson`).
Die früheren Angaben „Entwicklungsrechner“ wurden korrigiert.

**Umgesetzt:** Befehl `homeki` (Einstiegspunkt in `pyproject.toml`), interaktiver Modus ohne
`--text`, Konfigurationssuche inklusive `~/.config/homeki/config.yaml`, `install.sh` ohne sudo.

**Tatsächlich getestet** (Zielgerät):
- `./install.sh --test`: 92 Tests bestanden. Verknüpfung `~/.local/bin/homeki` angelegt.
- `~/.local/bin/homeki` aus `/tmp` heraus: findet `config.yaml` im Projektordner, liest das
  Highboard; interaktiv per Pipe: Internetprüfung, Ablehnung eines Befehls mit „Tür“, Ende mit `ende`.

**Ausstehend:** USB-Mikrofon und Wiedergabe, Spracherkennung und -ausgabe, Aktivierungswort,
systemd-Dienst, Kaltstart.

**Nächster Schritt:** USB-Audio (Geräte ermitteln, Aufnahme per Tastendruck, Wiedergabe testen).

### Schritt 5: Dienstgerüst `homeki serve` (2026-12-19)

**Umgesetzt:** Dienst mit Unix-Socket (JSON-Zeilen, max. 4 KB je Eingabe, Anfragen
nacheinander), `homeki` als Client mit lokalem Rückfall, Rückfrage-Dialoge, Beenden bei
SIGTERM/SIGINT mit Aufräumen des Sockets, `sd_notify`. Noch ohne systemd-Unit und ohne Audio.

**Tatsächlich getestet** (Zielgerät):
- `python -m pytest`: 116 Tests bestanden, darunter echter Dienstprozess mit SIGTERM,
  Rückfragen je Verbindung, ungültige und zu lange Anfragen, Socket-Rechte, verwaister Socket.
- Echter Dienst mit echter Konfiguration: Start < 1 ms nach dem Laden, Highboard-Abfrage per Client
  0,14 s inklusive Clientstart, Internetprüfung 34 ms, Schalten 285 ms bis zur Bestätigung.
- Leerlauf: 0 CPU-Ticks in 10 s (< 0,1 %), 27 MB RAM, 1 Thread.
- Vorfall beim Test: „Schalte das Licht ein“ sollte eine Rückfrage auslösen. Weil in der echten
  Konfiguration nur das Highboard eingetragen ist, war der Befehl aber eindeutig, und das
  Highboard wurde eingeschaltet. Es wurde sofort wieder ausgeschaltet; Endzustand: aus.

**Nächster Schritt:** systemd-Unit mit eigenem Benutzer `homeki` (Befehle führt der Nutzer
selbst mit sudo aus), danach USB-Audio als zweiter Eingang im Dienst.

### Schritt 6: systemd-Unit und Installation nach /opt/homeki (2026-12-19)

**Umgesetzt:** [deploy/homeki.service](deploy/homeki.service) (`Type=notify`, Benutzer `homeki`, Gruppe
`audio` für später, Socket über `RuntimeDirectory`, Neustart bei Fehlern mit Begrenzung, Härtung:
`ProtectSystem=strict`, `ProtectHome`, keine Capabilities, Systemaufruf-Filter, nur ALSA-Geräte,
nur Unix-/IP-Sockets) und [deploy/install-system.sh](deploy/install-system.sh) (sudo).

**Tatsächlich getestet** (ohne sudo):
- `systemd-analyze verify` der Unit: ohne Beanstandung.
- `bash -n` des Installationsskripts. **Das Skript selbst wurde noch nicht ausgeführt.**
- Transiente Benutzer-Unit mit 17 der Härtungsoptionen (Systemaufruf-Filter, `ProtectSystem=strict`,
  Adressfamilien, `NoNewPrivileges` …), Simulation: Start mit `READY=1`, Socket `0660`, Befehl
  beantwortet, SIGTERM sauber, Laufzeitverzeichnis entfernt. Nicht prüfbar ohne root:
  `User=`, `CapabilityBoundingSet=`, `ProtectKernel*`, `ProtectClock`, `DeviceAllow`.

**Installation mit sudo** (vom Betreiber ausgeführt, 2026-12-19): `install-system.sh config.yaml`,
`systemctl enable --now homeki`, Benutzer in Gruppe `homeki`. Ergebnis:
- Dienst `active (running)`, Start mit `READY=1`, 14,5 MB Speicher (cgroup), 126 ms CPU für den Start.
- Läuft als `homeki` (Gruppen `audio`, `homeki`), `CapEff: 0`, `NoNewPrivs: 1`, `Seccomp: 2`.
  `/run/homeki` ist `homeki:homeki 0750`, `/etc/homeki` ist für andere Benutzer nicht lesbar.
- Über den Socket (Gruppe `homeki`): Highboard-Abfrage aus FHEM und echte Internetprüfung
  funktionieren trotz Härtung.

**Ausstehend:** Kaltstart nach Neustart ohne Anmeldung, ohne Internet und ohne Qwen.

### Schritt 7: Audiogerät ermitteln, NewPie per Bluetooth (2026-12-19)

**Irrtum aufgeklärt:** Die Karte „CSCTEK USB Audio and HID“ (USB 0573:1573, ALSA-Name `HID`) ist
**nicht** das NewPie, sondern die eingebaute 3,5-mm-Kopfhörerbuchse des G3 Plus. Sie hängt intern an
einem USB-Audiochip; ihre „Tasten“ sind die Headset-Fernbedienungstasten. Alle Tests mit dieser
Karte (nur Nullen, keine Tasten) waren daher gegenstandslos. Der Intel-Audioteil (`PCH`) bedient nur HDMI.
Das NewPie 32 (Konferenzlautsprecher) überträgt über USB keine Daten (mit zwei Kabeln geprüft),
sondern lädt dort nur; Audio geht ausschließlich per Bluetooth.

**Einrichtung** (vom Betreiber mit sudo ausgeführt):
- `apt install bluez bluez-alsa-utils libasound2-plugin-bluez` (BlueALSA statt PipeWire/PulseAudio:
  schlank, kein Sound-Server, das Gerät erscheint als ALSA-PCM).
- `/etc/systemd/system/bluealsa.service.d/homeki.conf`: `ExecStart=/usr/bin/bluealsa -S -p hfp-ag -p hsp-ag`
  (Freisprechprofil; Ubuntu-Standard sind nur A2DP-Profile ohne Mikrofon).
- Gekoppelt, vertraut und verbunden per `bluetoothctl` (`pair`, `trust`, `connect`; während
  `scan on` läuft, da `scan off` ungekoppelte Geräte aus der Liste löscht).
- Zugriff auf BlueALSA: D-Bus-Gruppe `audio` (Betreiber und Dienstbenutzer `homeki`).

**Tatsächlich getestet** (Zielgerät, ALSA-Gerät `bluealsa:DEV=<MAC>,PROFILE=sco`):
- HFP-AG mit Codec **mSBC, 16 kHz, mono, S16_LE**: exakt das Erkennungsformat, keine Umrechnung.
- Wiedergabe: Piepton auf dem NewPie hörbar.
- Echounterdrückung des NewPie: Der eigene Piepton kommt im Mikrofon nicht an.
- Sprache (Zählen in normaler Lautstärke, Fernseher lief nebenbei): RMS bis ca. 1800, Spitzen bis
  ca. 10 000 (von 32 767); ausreichend Pegel, keine Übersteuerung.
- Das NewPie hat ein hartes Noise-Gate: In Sprechpausen liefert es exakt 0. Das erleichtert die
  Erkennung des Sprechendes, kann aber Wortanfänge abschneiden (bei der Spracherkennung prüfen).
- Fernsehton kommt teilweise durch (für das Aktivierungswort relevant).
- Es wurde kein Audio gespeichert; ausgewertet wurde nur der Pegel.

**Neustart des G3 Plus** (2026-12-19, ohne Anmeldung, mit Internet, ohne Qwen):
- NewPie verbindet sich selbstständig wieder, BlueALSA-PCMs (Mikrofon und Lautsprecher) vorhanden.
- `homeki.service` 6 s nach dem Booten bereit, 0 Neustarts; Abfragen über den Socket funktionieren.
- Wiedergabe von 1 s Ton dauert 1,34 s (etwa 0,3 s Aufbau der SCO-Verbindung, beim Antwortton beachten).

**Offen:** Kaltstart ohne Internet; Wiederverbinden nach Aus-/Einschalten nur des NewPie;
Verhalten der NewPie-Tasten über Bluetooth; Audioadapter in Home KI.

### Schritt 8: Audioeingang, `homeki listen` (2026-12-19)

**Umgesetzt:** Modul `homeki/audio`: ALSA-Adapter über `arecord`/`aplay` (Unterprozesse, keine Shell,
Gerätename geprüft; Verbindungsabbruch oder 2 s ohne Daten → `AudioDeviceLost`, beim nächsten Versuch
wird neu geöffnet). Sprechende-Erkennung per Energie (RMS je 30-ms-Block) mit Vorlauf, Stillezeit,
Wartezeit und Höchstdauer. Signaltöne im Speicher. Befehl `homeki listen [--echo] [--save-wav ORDNER]`.
Audio bleibt im Speicher.

**Tatsächlich getestet** (Zielgerät, NewPie per Bluetooth, mSBC 16 kHz):
- `python -m pytest`: 143 Tests bestanden (Erkennung mit künstlichen Signalen, ALSA-Adapter mit
  Ersatzprogrammen statt arecord/aplay, Abbruch, Zeitlimit, Gerätenamen, Konfiguration).
- Gerät offen nach 170 bis 200 ms.
- **Reichweite:** Aus ca. 4 m kommt keine Sprache an, auch lauter und mit Schwelle 150 nicht; das
  NewPie liefert dann exakt 0 (sein Noise-Gate öffnet nicht). Aus der Nähe Spitzenpegel 7 000 bis 11 000.
- **Bluetooth-Anlauf:** Kurze Töne (0,18 s) gingen ohne Vorlauf komplett verloren; mit
  `playback_lead_in_ms: 400` hörbar.
- **Signalton und Sprechbeginn:** Wer schon während des Tons spricht, wurde abgeschnitten, solange
  die Blöcke während des Tons verworfen wurden. Jetzt wird nichts verworfen (die Echounterdrückung
  des NewPie entfernt den Ton); Ergebnis aus der Nähe: Satz während des Tons 3,1 s, Satz nach dem
  Ton 2,8 s, langer Satz mit Pause 8,5 s, jeweils mit vollem Vorlauf, keine Abbrüche in Pausen.
- Lokale Einstellung: `speech_threshold: 150`, `end_silence_ms: 1000`, `playback_lead_in_ms: 400`.

**Offen:** Aufstellung bzw. Mikrofon für größere Entfernung (Entscheidung des Betreibers);
Aufnahme im Dienst (mit Aktivierungswort); NewPie-Tasten über Bluetooth.

**Nächster Schritt:** Spracherkennung mit faster-whisper (`tiny` und `base`, CPU, int8): Lizenz,
Speicherbedarf und Laufzeit auf dem N150 messen.
