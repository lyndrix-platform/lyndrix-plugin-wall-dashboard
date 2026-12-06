# Changelog

Alle nennenswerten Änderungen an diesem Plugin. Das Format folgt
[Keep a Changelog](https://keepachangelog.com/de/1.1.0/); die Version entspricht der `version` im Manifest.

## [0.4.0] - 2026-12-06

### Hinzugefügt
- Hausmodus aus einem `input_select` (`header.system_mode`): Die Kopfzeile zeigt immer den echten Stand und wählt
  per `select_option`; der Server lässt nur Optionen zu, die die Entity anbietet. Schalter wie „Kind schläft“
  stehen daneben. Die Nachtansicht kann dem Hausmodus folgen (`night.system_modes`), der Hintergrund ebenfalls.
- „Zuhause“-Popup hinter Personen und Schild: wer wo ist und seit wann, Alarmanlage, Rauchmelder, Fenster und
  Türen. Offene Fenster/Türen als Chip in der Kopfzeile.
- Rauchmelder (`safety.smoke`): Flamme auf „Alle Lichter“ in Grün, Gelb (Problem) oder Rot; bei Rauch wird der
  ganze Bildschirm rot, auch über der Nachtansicht.
- Licht-Automatik je Raum (`rooms.auto_light`): „Automatik“ / „Dauerlicht“ im Raum-Popup, Hinweis auf der Kachel.
- Thermostat je Raum (`rooms.climate`, `set_temperature`).
- Rollläden-Popup mit allen Rollläden als kleine Steuerkacheln.
- Kachel „Schnellzugriff“ (`quick`): Szenen nach Raum, Medien (alle Player), Gäste (QR-Codes aus
  `image`-Entities, über den Core geladen) und „Alle weg“ (Schritte laufen im Core, vorher Warnung bei offenen
  Fenstern).
- Admin-Bereich: Online-Prüfung von Servern und Anwendungen per HTTP (Adressen bleiben im Core), Temperaturen,
  Wertegruppen, Jarvis-Pipeline aus Vikunja (Einstellungen `vikunja_url`, `vikunja_token`).
- Hinweis-Chips per Webhook (`POST /notify` mit eigenem `notify_token`, Ersetzen per `key`, Ablaufzeit), auf
  allen Tablets und Core-Instanzen gleich; Ausblenden am Tablet.
- Timer mit eigener Dauer.

### Geändert
- Szenen stehen nicht mehr im Raum-Popup, sondern im Popup „Szenen“. `mode` einer Szene ist jetzt die Option des
  Hausmodus (z. B. `Abend`).
- Die Wetterbeschreibung in der Kopfzeile ist nur noch für Screenreader da (das Symbol zeigt sie).

## [0.3.0] - 2026-12-06

### Hinzugefügt
- Jarvis auf dem Tablet: Die Karte streamt das Mikrofon (16 kHz PCM16 in 20-ms-Frames über `wss://`) an den
  Jarvis-Client des Tablets und spielt die Antworten ab. Zustand, letzter Wortwechsel (nur angezeigt) und
  Stummschalten; Neuverbindung mit Backoff, bei abgelehntem Token oder Übernahme durch ein anderes Gerät
  stattdessen eine Meldung mit „Neu verbinden“.
- Einstellungen `jarvis_url` (Vorlage oder je Tablet) und `jarvis_tokens` (Secret, ein Token je Tablet) sowie
  `POST /jarvis/session`.
- Die Nachtansicht zeigt, ob Jarvis zuhört.
- Vorschau: `dev/serve.py --jarvis` mit nachgebauter Jarvis-Gegenstelle.

## [0.2.0] - 2026-12-06

### Behoben
- Ein Tablet, das beim Speichern einer neuen Konfiguration verbunden blieb, filterte weiter auf die Entities der
  alten Konfiguration: Nur Entities, die in beiden vorkamen, zeigten einen Zustand, alle anderen „nicht
  erreichbar“. Offene Streams übernehmen jetzt die neue Entity-Liste und erhalten einen frischen Snapshot.
- Kalendereinträge, die in zwei Kalendern stehen, erscheinen nur noch einmal.
- Die Uhrzeitspalte im Kalender war für „10:30 AM“ zu schmal; Uhrzeit und Titel überlagerten sich.

### Hinzugefügt
- Farbsteuerung: Lampen mit Farbunterstützung bekommen im Lichtpanel einen Reiter „Farbe“ mit Farbrad
  (`@uiw/react-color-wheel`) und sechs Vorgaben. Jede dimmbare Einzellampe lässt sich über ihr Regler-Symbol ins
  Panel holen. Farbige Lampen färben Regler, Panelrand und Kachel.
- Lebendiger Hintergrund: drei langsam wandernde Lichtfelder, deren Farben dem Hausmodus oder der Tageszeit folgen.
- Demo-Backend: jede zweite Lampe kann Farben, `rgb_color` und `color_temp_kelvin` setzen `color_mode`.

### Geändert
- Der Kalender steht in der Seitenspalte unter den Timern, als Agenda nach Tagen gruppiert. Die Infoleiste zeigt
  Strom, Geräte und Saugroboter.

## [0.1.0] - 2026-12-06

Erster Entwicklungsstand. Noch nicht gegen ein echtes Home Assistant und nicht in einem laufenden Core
betrieben (siehe README, „Stand und Grenzen“).

### Hinzugefügt
- Manifest `lyndrix.plugin.wall_dashboard` (Platzierung `any`, React-Oberfläche, keine Selbstaktivierung),
  Einstellungen `ha_url`, `ha_token` (geheim), `ha_verify_tls`, `demo_mode`; Rollen `admin`, `tablet`, `viewer`.
- Dashboard-Konfiguration als YAML mit strenger Prüfung, Räume mit `readonly` und `confirm`.
- Home-Assistant-Anbindung über WebSocket (`subscribe_entities` mit Entity-Liste, Wiederverbindung, kein
  Wiederholen bei abgelehntem Token) und ein Demo-Backend.
- Positivliste für Dienste, Parameter und Attribute.
- Live-Stream über Server-Sent Events mit Ticket, 150 ms Bündelung, nur geänderte Felder.
- Timer und Tablets in der Datenbank, clusterweit abgeglichen.
- Oberfläche: Startseite ohne Scrollen, Raum-Popup, Nachtmodus, Einrichtungsseite; Texte deutsch und englisch.
- Lokale Vorschau (`dev/serve.py`) ohne Core und ohne Home Assistant.
