# Changelog

Alle nennenswerten Änderungen an diesem Plugin. Das Format folgt
[Keep a Changelog](https://keepachangelog.com/de/1.1.0/); die Version entspricht der `version` im Manifest.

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
