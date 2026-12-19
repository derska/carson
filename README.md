# Home KI

Deutschsprachiger Sprachassistent für den Dauerbetrieb im Wohnraum: FHEM bedienen,
Internetzugang prüfen, allgemeine Fragen über einen separaten Qwen-Rechner beantworten.
Auftrag und Regeln: [init.md](init.md).

**Stand: Schritt 3.** Netzdiagnose echt, FHEM lesend und schaltend für ausdrücklich
freigegebene Geräte und Aktionen (derzeit nur das Highboard, `on`/`off`). Qwen ist simuliert,
Audio gibt es noch nicht.

## Einrichten

Voraussetzung: Python ≥ 3.11 mit `venv` (Ubuntu: Paket `python3.X-venv`).

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[test]'
cp config.example.yaml config.yaml   # optional, lokale Konfiguration (nicht versioniert)
```

## Starten

```bash
.venv/bin/python -m homeki --text "Schalte das Licht im Wohnzimmer ein"
.venv/bin/python -m homeki --text "Ist das Internet erreichbar?" -v        # mit Laufzeitprotokoll
.venv/bin/python -m homeki --text "Schalte das Licht ein" --confidence 0.5  # geringe Erkennungssicherheit
```

- Konfiguration: `--config pfad`, sonst `config.yaml`, sonst `config.example.yaml`.
- Modi je Adapter: `fhem.mode` = `simulation` | `readonly` | `live`, `diagnostics.mode` = `simulation` | `real`.
- Echtes Schalten nur mit `fhem.mode: live` **und** `live_actions` am Gerät. Alles andere wird
  abgelehnt, bevor eine Anfrage an FHEM geht.
  Qwen ist immer simuliert, bis die API bekannt ist.
- Antworten, die auf simulierten Adaptern beruhen, beginnen mit `[SIMULATION]`.
- Die Ausgangslage der Simulation (Lampenzustände, Netzergebnisse, Qwen an oder aus, FHEM-Timeout)
  steht im Abschnitt `simulation:` der Konfiguration.

## Testen

```bash
.venv/bin/python -m pytest
```

Die Tests blockieren jeden Netzwerkzugriff (`tests/conftest.py`).

## Beenden

Der Texteinstieg verarbeitet eine Eingabe und beendet sich dann selbst. Einen Dauerprozess oder
systemd-Dienst gibt es noch nicht.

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
| `homeki/cli.py` | Texteinstieg `python -m homeki` |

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

**Tatsächlich getestet** (Entwicklungsrechner Linux, Python 3.14.4, pytest 9, venv):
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

**Tatsächlich getestet** (Entwicklungsrechner im Heimnetz, nicht das Zielgerät):
- `python -m pytest`: 75 Tests bestanden (FHEMWEB- und Netzprüfung mit simuliertem Transport).
- Gegen das echte FHEM (FHEMWEB, CSRF aktiv): „Ist das Highboard
  an?“ → „ausgeschaltet“ (übereinstimmend mit FHEM), etwa 25 ms. „Schalte das Highboard ein“
  wird abgelehnt, es wurde keine Anfrage gesendet.
- Echte Diagnose: Router, google.de, suse.de erreichbar, etwa 25 ms.
- Fehlerfälle echt: falscher FHEM-Port → verständliche Meldung nach 0,1 s; nicht vorhandener
  Router → „Internet erreichbar, Router antwortet nicht“ nach etwa 3 s; nicht auflösbares Ziel →
  wird einzeln genannt.

**Offen / zu klären:**
- Das Standard-Gateway des Entwicklungsrechners unterscheidet sich vom konfigurierten Router.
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

**Tatsächlich getestet** (Entwicklungsrechner, echtes FHEM):
- `python -m pytest`: 88 Tests bestanden.
- Highboard: aus → „Schalte das Highboard ein“ → „ist jetzt eingeschaltet“ (0,4 s inklusive
  Programmstart) → Abfrage „eingeschaltet“ → „Schalte das Highboard aus“ → „ausgeschaltet“.
  Endzustand wie Ausgangszustand (aus). Ob die Lampe physisch geschaltet hat, ist noch zu bestätigen.
- Diagnose echt: Gateway, Internet-Router, google.de, suse.de erreichbar, 33 ms.

**Offen:**
- Die Google-IP kann sich ändern. Antwortet sie nicht mehr, erscheint google.de trotzdem als
  erreichbar, solange DNS funktioniert. Bei Bedarf ein stabileres IP-Ziel wählen.
- Der Timeout-Fall gegen das echte FHEM wurde nicht provoziert, nur in den Tests.

**Nächster Schritt:** USB-Audio auf dem Zielgerät (Aufnahme per Tastendruck, Wiedergabegerät
ermitteln). Dafür werden SSH-Zugang und die Freigabe für eine venv im Benutzerverzeichnis gebraucht.
