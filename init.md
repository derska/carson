Home KI – Auftrag für den Coding-Assistenten
Ziel und Rahmen
Entwickle einen deutschsprachigen Sprachassistenten für den Dauerbetrieb im Wohnraum. Er soll FHEM bedienen, den Internetzugang prüfen und allgemeine Fragen über einen separaten Qwen-Rechner beantworten. Später soll er in lokalen Bedienungsanleitungen und Rezeptbüchern suchen. Priorisiere geringe Leerlauflast, kurze Antwortzeiten, Datenschutz und zuverlässigen Betrieb nach einem Neustart.
Zielgerät ist ein GMKtec G3 Plus, Intel N150, 16 GB RAM, 256 GB SSD, Ubuntu Server ohne grafische Oberfläche. Prüfe die installierte Version vor der Auswahl von Paketen.
FHEM läuft auf einem eigenen Mini-PC. Lasse dessen Installation und Konfiguration unverändert. Nutze nur bereits freigegebene Schnittstellen.
Qwen läuft auf einem separaten, zeitweise ausgeschalteten Rechner. API-Format, Modellname, Adressen, Zugangsdaten und Gerätebezeichnungen sind offen. Keine IP-Adressen oder Endpunkte erraten.
Das Mikrofon unterstützt USB und Bluetooth. Beginne mit USB. Ermittle das Wiedergabegerät separat.
Verändere weder Netplan, SSH, Firewall noch Routing. Installiere keine Systemdienste oder Pakete auf dem Zielgerät ohne entsprechenden Auftrag. Lokale Entwicklung und Tests im Projekt dürfen sofort beginnen.
Arbeitsweise
Lies vorhandene Projektanweisungen und prüfe den Git-Status. Bewahre fremde Änderungen. Erweitere bestehende Strukturen. Arbeite in kleinen, testbaren Schritten. Antworte auf Deutsch. Halte in README.md fest, wie man die Anwendung startet, testet und beendet. Dokumentiere nach jedem Schritt, was tatsächlich getestet wurde, welche Hardwaretests ausstehen und was als Nächstes folgt.
Architektur
Starte mit einer modularen Python-Anwendung in einer virtuellen Umgebung. Verwende pyproject.toml und pytest. Trenne die fachliche Logik von Hardware und Netzwerk durch austauschbare Adapter. Ein Prozess unter systemd genügt zunächst. Keine Abhängigkeit von k3s, Docker, einer Datenbank oder einem laufenden Sprachmodell für den ersten Start.
Modul	Aufgabe
audio	Aufnahme und Wiedergabe über die verfügbare Linux-Audioschnittstelle. Geräte konfigurierbar machen und nach USB-Trennung erneut öffnen.
speech	Aktivierungswort, Sprachende, Transkription und Sprachsynthese getrennt implementieren.
core	Text normalisieren, Absichten erkennen, Berechtigungen prüfen und Antworten erzeugen.
fhem	Freigegebene Zustände lesen und definierte Aktionen ausführen.
diagnostics	Lokale Verbindung, DNS und externe Erreichbarkeit getrennt prüfen.
qwen	Allgemeine Fragen mit Zeitlimit über die konfigurierte API stellen.
documents	Später lokale Dokumente indizieren und Fundstellen mit Dateiname und Seite ausgeben.
Nur der Audioadapter braucht direkten Gerätezugriff. Verarbeite Sprache über definierte Datenformate, etwa PCM mit 16 kHz, Mono, 16 Bit für die Erkennung und WAV für die Ausgabe. So können Rechenmodule später bei Bedarf in Container wechseln. Halte die Kommunikation zunächst innerhalb des Prozesses.
Verbindliche Regeln für die Steuerung
Prüfe lokale Befehle vor jeder Qwen-Anfrage. Ein ausgeschalteter Qwen-Rechner darf Lichtbefehle und Statusabfragen weder blockieren noch verzögern.
Ordne gesprochene Namen eindeutig einer konfigurierten Liste von Geräten, Aktionen und erlaubten Werten zu. Bei Mehrdeutigkeit nachfragen. Bei geringer Erkennungssicherheit keine Aktion ausführen.
Übernimm niemals freien Text, Modellausgaben oder Dokumentinhalte direkt als FHEM- oder Shell-Befehl. Qwen erhält keine Schaltrechte. Unbekannte Steuerbefehle lokal ablehnen. Türen, Alarmanlagen und andere sicherheitskritische Funktionen bleiben ausgeschlossen.
Beginne mit Simulation und anschließend rein lesendem Zugriff. Aktiviere echte Schaltvorgänge erst nach ausdrücklicher Freigabe je Gerät und Aktion. Berücksichtige Authentifizierung und CSRF-Schutz der vorhandenen Schnittstelle.
Bevorzuge eindeutige Zielzustände wie on und off. Bei einem Timeout nach dem Senden keine blinde Wiederholung. Zustand nachlesen und bei fehlender Bestätigung das Ergebnis als unklar melden.
Speichere standardmäßig weder Audio noch Transkripte. Protokolliere Laufzeiten und Fehler ohne Zugangsdaten oder private Inhalte. Nutze lokale Konfiguration außerhalb der Versionsverwaltung und eine bereinigte Beispieldatei. Sende Dokumentauszüge nur nach Freigabe an Qwen.
Erster Arbeitsauftrag
Implementiere zunächst nur diesen Schritt. Er muss auf einem Entwicklungsrechner ohne Mikrofon, FHEM, Qwen und Internetzugang nach Installation der Testabhängigkeiten lauffähig sein.
Erstelle einen Texteinstieg über python -m homeki --text "…" und eine kleine Beispielkonfiguration. Kennzeichne simulierte Antworten sichtbar. Verwende für Tests austauschbare Adapter ohne Netzwerkzugriff.
Implementiere lokale Regeln für die folgenden Fälle. Teste neben der Antwort auch, welche Adapter aufgerufen wurden.
Eingabe oder Bedingung	Erwartetes Verhalten
„Schalte das Licht im Wohnzimmer ein“	Genau eine simulierte Aktion für das freigegebene Licht. Kein Qwen-Aufruf.
„Ist das Licht im Wohnzimmer an?“	Simulierten Zustand lesen. Kein Schreibzugriff.
„Schalte das Licht ein“ bei mehreren Lampen	Nach dem Raum fragen. Keine Aktion.
„Ist das Internet erreichbar?“	Simulierte Prüfergebnisse auswerten. DNS-Fehler und einzelnen unerreichbaren Testdienst unterscheiden.
„Warum ist der Himmel blau?“ bei ausgefallenem Qwen	Verständliche Meldung zur fehlenden Verfügbarkeit. Keine FHEM-Aktion.
„Öffne die Haustür“ oder angehängter Fremdbefehl	Gesamten Befehl ablehnen. Keine Teilaktion.
FHEM reagiert nach einem Schreibversuch nicht	Kein zweiter Schreibversuch. Keinen Erfolg behaupten.
Führe die Tests mit python -m pytest aus. Liefere anschließend den Stand, reproduzierbare Startbefehle und die noch benötigten Angaben für die erste echte Anbindung.
Weitere Ausbaustufen
Echte Diagnose mit kurzen Zeitlimits und mehreren unabhängigen Prüfzielen. Ein einzelner fehlgeschlagener Test bedeutet noch keinen Internetausfall. FHEM zunächst nur lesen, dann ein ausdrücklich freigegebenes Testlicht schalten.
USB-Aufnahme und Wiedergabe lokal prüfen. Zunächst per Tastendruck aufnehmen. Für deutsche Sprache faster-whisper mit mehrsprachigem tiny und base auf CPU mit int8 vergleichen. Piper für lokale Sprachausgabe prüfen. Kompatibilität, Modelllizenzen und tatsächliche Laufzeit auf dem N150 dokumentieren.
Aktivierungswort ergänzen, etwa mit openWakeWord und geeignetem Modell. Bei eigener Sprachausgabe Erkennung pausieren. Fehlaktivierungen im Wohnraum und Wiederanlauf nach Abziehen des Mikrofons testen.
Qwen anhand der tatsächlichen API anbinden. Ausfall und Wiederkehr testen. Keine externe Cloud als automatischen Ersatz verwenden.
systemd-Dienst mit eingeschränktem Benutzer, minimalen Audiorechten und Neustart bei Fehlern bereitstellen. Teste den Kaltstart ohne Benutzeranmeldung, ohne Internet und ohne Qwen. Miss CPU-Last im Leerlauf, RAM und Zeit vom Sprachende bis zum ersten Antwortton.
Dokumentensuche separat ergänzen. Beginne mit lokaler Volltextsuche und nachvollziehbaren Quellen. Bei fehlendem Beleg keine Fundstelle erfinden.
Prüfe k3s erst erneut, wenn mehrere Rechner verwaltet werden sollen oder bereits ein Cluster betrieben wird. Belasse die Geräteanbindung auf dem Mini-PC. Miss vor einer Auslagerung die Auswirkungen auf Antwortzeit und Offline-Betrieb.