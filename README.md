# Lyndrix Wall Dashboard

Ein Wand-Tablet-Dashboard für Home Assistant als Lyndrix-Plugin: eine Startseite ohne Scrollen, Räume als
Popup, ein Nachtmodus. Das Tablet spricht ausschließlich mit Lyndrix. Den Zugang zu Home Assistant hält der
Core, und geschaltet wird nur, was in der Konfiguration steht.

| | |
|---|---|
| Plugin-ID | `lyndrix.plugin.wall_dashboard` |
| Version | 0.4.0 (Entwicklungsstand, siehe [Stand und Grenzen](#stand-und-grenzen)) |
| Seite | `/apps/lyndrix-plugin-wall_dashboard/wall` |
| API | `/api/plugins/lyndrix.plugin.wall_dashboard/…` |
| Core | ab 1.7.0, Platzierung `any` |

## Stand und Grenzen

Version 0.4.0 ist ein Entwicklungsstand. Was geprüft ist und was nicht:

- **Im Betrieb:** Seit 0.1.0 läuft das Plugin in einem Lyndrix-Core mit mehreren Instanzen gegen ein echtes
  Home Assistant; Verbindung, Zustände und Schalten funktionieren dort.
- **Geprüft:** 197 automatische Tests (Konfiguration, Positivliste, Zustands-Diff, SSE-Bündelung, Tickets,
  Timer auf SQLite mit Fremdschlüsseln, HA-Protokoll gegen eine nachgebaute Gegenstelle, jede API-Route mit
  Berechtigung). Die Oberfläche wurde im Browser gegen die echte Plugin-API mit Demo-Daten durchgespielt
  (Schalten, Nur-Anzeige-Raum, Nachfrage, Timer, Regler, Popup, Nachtansicht, vier Bildschirmgrößen).
- **Nicht geprüft:** die Anzeige auf den Tablets selbst (Fully-Anbindung, Ladezeit, Bildrate) und Jarvis mit
  echtem Mikrofon und Lautsprecher am Gerät. Die Jarvis-Karte ist bisher nur in Chrome gegen eine nachgebaute
  Gegenstelle durchgespielt (siehe „Jarvis“).
- **Noch nicht enthalten:** Aufgaben kommen nur aus `todo`-Entities von Home Assistant, nicht aus Vikunja. Ein abgelaufener Timer wird
  angezeigt, aber nicht angesagt und nicht mit Ton gemeldet. Der Strompreis-Verlauf fehlt. Die Kachel-Reihenfolge
  je Tablet lässt sich nur über die API setzen.

## Einrichtung

1. **Plugin installieren und aktivieren.** Es aktiviert sich nicht selbst (`auto_enable_on_install=False`),
   weil es ohne Zugangsdaten und Konfiguration nichts anzeigen kann.
2. **Einstellungen** (Plugin-Einstellungen im Core, Kategorie „Home Assistant“):

   | Schlüssel | Bedeutung |
   |---|---|
   | `ha_url` | Adresse von Home Assistant, wie der Core sie erreicht, z. B. `https://homeassistant.example:8123` |
   | `ha_token` | Long-Lived Access Token eines **eigenen** Home-Assistant-Benutzers für dieses Plugin. Liegt in Vault, verlässt den Core nie. |
   | `ha_verify_tls` | TLS-Zertifikat prüfen (Standard: an). Nur für ein selbstsigniertes Zertifikat im eigenen Netz abschalten. |
   | `demo_mode` | Erfindet Zustände für alle konfigurierten Entities und baut keine Verbindung auf. Zum Ansehen; es wird nichts geschaltet. |
   | `vikunja_url`, `vikunja_token` | Nur für die Jarvis-Pipeline im Admin-Bereich: Vikunja-Adresse und ein Token mit Leserecht (Vault). |
   | `notify_token` | Schlüssel für den Hinweis-Webhook (siehe [Hinweise](#hinweise-per-webhook)). Leer = Webhook aus. Vault. |

3. **Konfiguration hinterlegen.** Die Seite zeigt beim ersten Aufruf „Dashboard einrichten“: YAML einfügen,
   „Prüfen“, „Speichern“. Vorlage: [`examples/dashboard.example.yaml`](examples/dashboard.example.yaml)
   (alle Räume, Namen und Entity-IDs darin sind erfunden). Später erreicht man die Seite über das Zahnrad in
   der Kopfzeile; es erscheint nur für Konten mit der Berechtigung `config:manage`.
4. **Rollen zuweisen** (siehe [Berechtigungen](#berechtigungen)).
5. **Tablet aufrufen:** `…/apps/lyndrix-plugin-wall_dashboard/wall?kiosk=1&client=tablet-wohnzimmer`.

Ein abgelehnter Token wird nicht erneut versucht: Home Assistant sperrt nach mehreren Fehlversuchen die
Adresse des Absenders. Das Plugin wartet dann, bis die Einstellungen geändert werden, und zeigt den Zustand
auf dem Tablet und in `GET /status` an.

## Konfiguration

Die Konfiguration ist ein YAML-Dokument in der Datenbank (ein Dokument für alle Tablets). Unbekannte Schlüssel
werden abgelehnt, damit ein Tippfehler als Fehlermeldung erscheint und nicht als tote Kachel. Entity-IDs werden
nur auf ihre Domain geprüft; ob es die Entity gibt, zeigt sich auf dem Tablet („nicht erreichbar“).

| Abschnitt | Inhalt |
|---|---|
| `header` | Wetter, Hausmodus (`system_mode`: ein `input_select` mit seinen Optionen), Schalter daneben (`modes`, z. B. „Kind schläft“), Personen, Alarmanlage (nur Anzeige) |
| `house` | Gruppe aller Lichter, Gruppe aller Rollläden, bis zu vier Lichtgruppen |
| `rooms` | je Raum: Gruppenlicht, Licht-Automatik (`auto_light`), Thermostat (`climate`), Anwesenheit, Temperatur, Feuchte, Einzellichter, Steckdosen, Szenen, Rollläden, Lautsprecher, Sensoren |
| `tiles` | Reihenfolge der höchstens 12 Kacheln (Raum-ID, `all_lights`, `covers` oder `quick`) |
| `strip` | Kalender mit Müll (angezeigt in der Seitenspalte), Strom, Geräte, Saugroboter |
| `tasks` | `todo`-Listen |
| `night` | Hausmodus-Optionen (`system_modes`), Helfer und/oder Zeitfenster, Helligkeit, Weckdauer, bis zu drei Werte |
| `safety` | Rauchmelder mit ihren Problem-Sensoren (Batterie, Störung, Lebensdauer, online), Fenster- und Türkontakte |
| `media` | Player für das Popup „Medien“ |
| `admin` | Server und Anwendungen (Online-Prüfung per HTTP, Temperatur), Wertegruppen (NAS, Strom), Jarvis-Pipeline aus Vikunja |
| `guests` | QR-Codes aus `image`-Entities (WLAN, PairDrop) und ein Satz für Gäste |
| `away` | Schritte des Knopfs „Alle weg“ und ob vorher offene Fenster genannt werden |

Zwei Schalter je Raum regeln, was ein Tablet darf:

- `readonly: true` – der Raum wird angezeigt, aber nichts darin lässt sich schalten.
- `confirm: true` – jedes Schalten fragt vorher nach („In Schlafzimmer schalten?“).

Gehört eine Entity zu mehreren Räumen, gilt die strengste Regel.

### Tablets

Ein Tablet meldet sich mit `?client=<kennung>` (Kleinbuchstaben, Ziffern, `-`, `_`). Die Kennung wird im
Browser gemerkt. Raum und eigene Kachel-Reihenfolge eines Tablets setzt man über die API:

```bash
curl -X PUT "$LYNDRIX/api/plugins/lyndrix.plugin.wall_dashboard/tablets/tablet-wohnzimmer" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"name": "Wohnzimmer", "room": "livingroom", "tile_order": ["all_lights", "livingroom", "kitchen"]}'
```

## Bedienung

- **Kopfzeile:** Der Hausmodus zeigt die aktive Option mit Namen, die anderen als Symbol; ein Tipp wählt sie im
  `input_select`. Ein Modus, den das Tablet nicht anbietet (etwa „Wartung“), erscheint trotzdem. Daneben stehen
  Schalter wie „Kind schläft“ (Name sichtbar, solange er an ist). Die Personen-Kreise (grün = zu Hause) und das
  Schild öffnen „Zuhause“: wer wo ist und seit wann, Alarmanlage, Rauchmelder, Fenster und Türen. Das Schild wird
  gelb, wenn ein Rauchmelder ein Problem meldet, und rot bei Rauch oder Alarm. Das Server-Symbol öffnet den
  Admin-Bereich. Offene Fenster/Türen und der neueste Hinweis erscheinen als Chips.
- **Kachel:** Das runde Symbol schaltet das Licht des Raums, die übrige Fläche öffnet den Raum. „Dauerlicht“ im
  Fuß heißt: Die Licht-Automatik des Raums ist aus. Auf „Alle Lichter“ zeigt eine kleine Flamme die Rauchmelder:
  grün, gelb (Problem) oder rot (Rauch).
- **Raum-Popup:** Lichtpanel, Einzellichter, Steckdosen, Thermostat, Lautsprecher, Sensorwerte, Rollläden je
  Fenster. Oben „Automatik“ / „Dauerlicht“: Dauerlicht schaltet erst den `auto_light`-Helfer aus und dann das
  Licht an, so geht es nicht mehr von selbst aus. Automatik schaltet den Helfer wieder an.
- **Rollläden:** Die Kachel fährt alle Rollläden; ein Tipp auf die Fläche öffnet alle einzeln.
- **Schnellzugriff** (Kachel `quick`): Szenen (nach Raum, die Szene des aktuellen Hausmodus ist markiert),
  Medien (Wiedergabe, Lautstärke, Ein/Aus je Player), Gäste (QR-Codes) und „Alle weg“ (fragt nach, nennt offene
  Fenster und Türen, dann laufen die Schritte aus `away` im Core).
- **Rauchalarm:** Meldet ein Rauchmelder Rauch, wird der ganze Bildschirm rot, auch über der Nachtansicht, mit
  dem Raum. „Gesehen“ blendet ihn aus, bis ein Melder erneut auslöst.
- **Admin:** Server und Anwendungen mit online/nicht erreichbar (alle 20 s geprüft) und CPU-Temperatur, die
  Wertegruppen und die Jarvis-Pipeline: offene Aufgaben aus den Jarvis-Buckets mit Status „offen“, „in Arbeit“,
  „wartet auf Rückmeldung“ (Label `jarvis:wartet`) oder „zur Abnahme“. Die Spalte fehlt, wenn nichts ansteht.
- **Lichtpanel:** steuert die Lichtgruppe des Raums. Helligkeit (ziehen, beim Loslassen wird geschaltet) und
  drei Weißtöne; kann die Lampe Farben, gibt es den Reiter „Farbe“ mit Farbrad und sechs Vorgaben. Das Regler-Symbol
  an einer Einzellampe holt diese Lampe ins Panel, „Alle“ führt zurück. Eine farbige Lampe färbt Regler, Rand
  und Kachel in ihrer Farbe.
- **Kalender:** in der Seitenspalte unter den Timern, nach Tagen gruppiert (Heute, Morgen, Wochentag),
  ganztägige Termine zuerst. Ein Termin, der in zwei Kalendern steht, erscheint einmal.
- **Hintergrund:** drei weiche Lichtfelder, die langsam wandern. Ihre Farben folgen dem Hausmodus (beim
  `input_select` über das Symbol der Option, sonst Modi mit den IDs `day`, `evening`, `night`, `sleeping`),
  ohne Hausmodus der Uhrzeit. Bei „Bewegung reduzieren“ stehen sie still.
- **Anzeige folgt Home Assistant:** Eine Kachel wechselt erst, wenn Home Assistant den neuen Zustand meldet.
  Bis dahin ist sie abgedunkelt. Schlägt das Schalten fehl, sagt eine Meldung, dass nichts geschaltet wurde.
- **Verbindung weg:** Eine Zeile in der Kopfzeile nennt, welche Verbindung fehlt (Lyndrix oder Home Assistant);
  die Werte werden abgedunkelt und bleiben stehen.
- **Timer:** vier Vorgaben (5, 10, 15, 30 Minuten) und „+“ für eine eigene Dauer (1 Minute bis 24 Stunden). Timer liegen in der Datenbank und laufen auf allen
  Tablets synchron; die Restzeit rechnet das Tablet mit der Serverzeit, eine falsch gehende Tablet-Uhr stört nicht.
- **Nachtmodus:** schwarz mit Bernstein, große Uhr, bis zu drei Werte. Aktiv, solange der Hausmodus eine der
  Optionen in `night.system_modes` ist, der Helfer `night.mode_entity` an ist oder die Uhrzeit im Fenster
  `night.start`–`night.end` liegt. Tippen weckt das
  Dashboard für `night.wake_seconds`. Die Uhr wandert jede Minute um wenige Pixel (Einbrennschutz).

## Hinweise per Webhook

Automationen und andere Dienste können auf allen Tablets einen Hinweis-Chip öffnen („Waschmaschine fertig“).
Dafür `notify_token` in den Einstellungen setzen und dann:

```bash
curl -X POST "$LYNDRIX/api/plugins/lyndrix.plugin.wall_dashboard/notify" \
  -H "Authorization: Bearer $NOTIFY_TOKEN" -H "Content-Type: application/json" \
  -d '{"text": "Waschmaschine fertig", "key": "washer", "icon": "local_laundry_service", "level": "ok", "minutes": 120}'
```

| Feld | Bedeutung |
|---|---|
| `text` | 1–160 Zeichen |
| `key` | optional; derselbe Schlüssel ersetzt den alten Chip, statt einen zweiten anzulegen |
| `icon` | optional, ein Symbolname wie in der Konfiguration |
| `level` | `info` (Standard), `ok`, `warn` oder `alert` |
| `room` | optional, eine Raum-ID |
| `minutes` | optional; danach verschwindet der Chip von selbst (höchstens 7 Tage) |

`DELETE /notify/{key}` mit demselben Token nimmt den Chip wieder weg (z. B. wenn die Tür der Waschmaschine
aufgeht). Auf dem Tablet blendet ein Tipp auf „×“ im Popup „Hinweise“ ihn für alle Tablets aus. Höchstens
20 Chips gleichzeitig. Aus Home Assistant geht das mit einem `rest_command`:

```yaml
rest_command:
  wall_notice:
    url: "https://lyndrix.example/api/plugins/lyndrix.plugin.wall_dashboard/notify"
    method: post
    headers:
      Authorization: !secret wall_dashboard_notify_token   # "Bearer …"
    content_type: application/json
    payload: '{"text": "{{ text }}", "key": "{{ key }}", "icon": "{{ icon | default("info") }}", "level": "{{ level | default("info") }}"}'
```

## Jarvis

Die Jarvis-Karte macht das Tablet zum Mikrofon und Lautsprecher eines Jarvis-Clients, der für dieses Tablet auf
einem Server läuft. Das Tablet erkennt selbst nichts: Wake-Wort, Spracherkennung, Antwort und Sprachausgabe
passieren dort. Die Karte zeigt den Zustand (bereit, hört zu, denkt nach, spricht, Mikrofon aus), den letzten
Wortwechsel als Text und hat einen Knopf zum Stummschalten. Ist nichts eingerichtet oder die Verbindung weg,
steht dort „Jarvis offline“ mit dem Grund.

**Einrichtung** in den Plugin-Einstellungen, Bereich „Jarvis“ – nie im Repository und nicht in der YAML:

| Einstellung | Inhalt |
|---|---|
| `jarvis_url` | WebSocket-Adresse. Eine Vorlage für alle Tablets, `{client}` wird zur Tablet-Kennung: `wss://voice.example/jarvis/{client}`. Oder je Tablet: `tablet-a=wss://…, tablet-b=wss://…`. Nur `wss://`, ohne Query. |
| `jarvis_tokens` (Secret, Vault) | ein Token je Tablet: `tablet-a=token-a, tablet-b=token-b` |

Die Tablet-Kennung ist `?client=` aus der Kiosk-URL. Ein Tablet holt Adresse und Token über
`POST /jarvis/session` (Berechtigung `api:write`; ein reines Anzeige-Konto bekommt keinen Token, die Antwort wird
nicht zwischengespeichert). Der Token steht danach **nur** in der ersten Nachricht auf dem Socket, nie in einer
URL, damit er nicht in Proxy-Logs landet. Ändern sich nur die Jarvis-Einstellungen, bleibt die Verbindung zu
Home Assistant bestehen.

**Protokoll v0** (abgestimmt mit der Jarvis-Seite):

- Tablet → Server: zuerst `{"type":"hello","proto":0,"client":…,"token":…,"sample_rate":16000}`, danach
  Mikrofon-Audio als Binärframes, PCM16 little-endian, mono, 16 kHz, 20 ms (640 Byte) je Frame – auch während
  der Wiedergabe, der Server braucht es für die Echo-Sperre und das Stoppwort. Außerdem
  `{"type":"playback_done","id":…}`, `{"type":"mute","on":…}`, `{"type":"pong"}`.
- Server → Tablet: `state`, `turn` (Frage und Antwort, nur angezeigt, nirgends gespeichert), `play_start` mit
  eigener `sample_rate` je Ausgabe, Binär-Audio, `play_end`, `stop`, `ping` alle 15 s.
- `playback_done` geht erst, wenn der letzte Puffer im Lautsprecher zu Ende gespielt ist (auch für den Wake-Ton
  `cue-…`); bei `stop` sofort.
- Nach 45 s ohne Nachricht gilt die Verbindung als tot. Neu verbunden wird nach 1, 2, 5, 10, 30 s. **Nicht**
  automatisch nach 4400 (Protokoll), 4401 (Token abgelehnt) und 4409 (ein anderes Gerät mit derselben Kennung
  hat übernommen) – dann zeigt die Karte den Fehler und „Neu verbinden“. Ein Mikrofon ohne Freigabe ebenso.

**Im Browser:** `getUserMedia` mit `echoCancellation`, `noiseSuppression` und `autoGainControl`. Ein
AudioWorklet mittelt das Mikrofon auf dem Audio-Thread auf 16 kHz herunter und gibt 20-ms-Frames ab; der
Haupt-Thread reicht sie nur weiter. Wiedergabe und Aufnahme teilen sich einen `AudioContext`. Jarvis läuft so
lange wie das Dashboard, auch hinter Nachtansicht und Raum-Popup; die Nachtansicht zeigt den Zustand in der
Fußzeile. Stummschalten gilt je Tablet und übersteht ein Neuladen.

**Fully Kiosk:** Mikrofon-Freigabe (Web Content Settings → „Enable Microphone Access“) und „Autoplay Videos“
einschalten. Ohne Autoplay startet der Browser Audio erst nach einer Berührung; bis dahin hört Jarvis auch
nichts, und die Karte bittet um einen Tipp.

## Berechtigungen

| Berechtigung | erlaubt |
|---|---|
| `plugin:lyndrix.plugin.wall_dashboard:api:read` | Dashboard sehen, Zustände und Stream lesen |
| `plugin:lyndrix.plugin.wall_dashboard:api:write` | schalten, Timer starten und beenden |
| `plugin:lyndrix.plugin.wall_dashboard:config:manage` | Konfiguration und Tablets verwalten |

Rollen des Plugins: `admin` (alles), `tablet` (lesen und schalten), `viewer` (nur lesen). Jede Route prüft ihre
Berechtigung selbst; ein Test schlägt fehl, sobald eine Route ohne Prüfung dazukommt. Einzige Ausnahme ist der
Stream: `EventSource` kann keinen `Authorization`-Header senden, deshalb holt die Oberfläche mit
`POST /stream/ticket` ein signiertes Ticket (60 Sekunden gültig) und öffnet damit `GET /stream`.

## Kiosk-Betrieb

`?kiosk=1` legt das Dashboard über die gesamte Seite (über Navigation und Kopfzeile der Shell) und blendet
Zahnrad und Vollbild-Knopf aus. Das ist eine Lösung **im Plugin** und ändert nichts an lyndrix-ui: Die Shell
wird weiterhin geladen und nur überdeckt.

Zwei Dinge gehören eigentlich in Core und Shell und sind hier **nur beschrieben, nicht umgesetzt** – beide
brauchen eine eigene Freigabe:

1. **Kiosk-Modus der Shell** (`?kiosk=1` in lyndrix-ui): Die Shell lässt Navigation und Kopfzeile ganz weg
   und lädt nur das Plugin. Das spart auf den Tablets Ladezeit und Speicher.
2. **Tablet-Anmeldung über einen API-Schlüssel mit begrenztem Umfang:** Heute meldet sich ein Tablet einmalig
   mit einem normalen Lyndrix-Konto an, das nur die Rolle `tablet` hat. Sauberer ist ein Schlüssel je Tablet,
   der nur die beiden Berechtigungen `api:read` und `api:write` dieses Plugins trägt und einzeln widerrufen
   werden kann.

### Fully Kiosk Browser

Die Nachtansicht nutzt, wenn vorhanden, die JavaScript-Schnittstelle von Fully (`fully.setScreenBrightness`,
`fully.bind('onMotion', …)`): Helligkeit auf `night.brightness`, Bewegung weckt das Dashboard. Dafür in Fully
„Enable JavaScript Interface“ und die Bewegungserkennung einschalten. Ohne Fully passiert nichts davon, das
Dashboard läuft trotzdem. **Auf einem Gerät ist das noch nicht ausprobiert.**

## Wie es gebaut ist

```
entrypoint.py            Manifest, setup(), teardown(), health()
app/model/               catalog.py (Positivlisten), config.py (YAML → Pydantic), models.py, database.py
app/logic/               ha_client.py, state.py, stream.py, tickets.py, actions.py, repository.py, demo.py, service.py
app/api/router.py        alle Routen, je Route eine Berechtigung
app/ui/react/            Oberfläche; Build nach app/ui/static/ui_bundle.js
locales/                 wall_dashboard.en.json (Quelle), wall_dashboard.de.json
examples/                dashboard.example.yaml (erfunden)
dev/                     lokale Vorschau ohne Core und ohne Home Assistant
tests/                   pytest
```

- **Verbindung zu Home Assistant:** eine WebSocket-Verbindung je Core-Instanz, nur solange mindestens ein
  Tablet verbunden ist (und 60 Sekunden danach). Abonniert wird mit `subscribe_entities` und der Liste genau
  der Entities aus der Konfiguration, nie die ganze Instanz. Ein offenes Raum-Popup abonniert die Entities
  dieses Raums dazu und gibt sie beim Schließen wieder ab. Wiederverbindung mit wachsender Wartezeit.
- **Positivlisten:** `app/model/catalog.py` legt fest, welche Dienste je Domain überhaupt existieren (Licht,
  Schalter, Rollladen, Szene, Lautsprecher, Saugroboter), welche Parameter sie annehmen und welche Attribute
  den Core verlassen. Die Konfiguration kann das je Entity einschränken, nie erweitern. Alarmanlage, Schlösser
  und Klima werden angezeigt und nie geschaltet. Bild-URLs und Tokens aus Attributen werden nie weitergegeben.
- **Stream:** Server-Sent Events mit den Ereignissen `snapshot`, `delta`, `status`, `timers`, `notices`, `config`,
  `ping`. Ein Popup (Rollläden, Medien, Admin) öffnet einen eigenen Stream `?room=panel:<name>`, der seine
  Entities nur so lange abonniert, wie es offen ist.
  Änderungen werden 150 ms gesammelt und enthalten nur geänderte Felder.
- **Cluster:** Konfiguration, Tablets, Timer und Hinweise liegen in der gemeinsamen Datenbank (Tabellen
  `wall_dashboard_config`, `wall_dashboard_tablets`, `wall_dashboard_timers`, `wall_dashboard_notices`);
  Änderungen gehen als Bus-Ereignis an die anderen Instanzen.

### API

| Methode und Pfad | Berechtigung | Zweck |
|---|---|---|
| `GET /status` | read | Zustand des Plugins und der Verbindung |
| `GET /config` | read | Konfiguration, wie ein Tablet sie braucht (`?client=`, ETag) |
| `GET /config/raw`, `POST /config/validate`, `PUT /config` | manage | YAML lesen, prüfen, speichern |
| `GET /state` | read | ein Schnappschuss ohne Stream (`?room=`) |
| `POST /stream/ticket`, `GET /stream` | read / Ticket | Live-Stream |
| `POST /action` | write | einen erlaubten Dienst auf einer konfigurierten Entity ausführen |
| `GET /tasks`, `GET /calendar` | read | Aufgabenlisten, Termine |
| `GET /timers`, `POST /timers`, `DELETE /timers/{id}` | read / write | Timer |
| `GET /tablets`, `PUT /tablets/{id}`, `DELETE /tablets/{id}` | read / manage | Tablets |
| `POST /jarvis/session` | write | Jarvis-Adresse und Token dieses Tablets (`?client=`, `no-store`) |
| `POST /away` | write | die Schritte aus `away` ausführen |
| `GET /image/{entity}` | read | Bild einer `image`-Entity aus `guests` (der Core holt es, das Tablet spricht nie mit HA) |
| `GET /admin/status`, `GET /admin/pipeline` | read | Online-Prüfungen (Adressen bleiben im Core), Jarvis-Aufgaben aus Vikunja |
| `GET /notices`, `DELETE /notices/{id}` | read / write | Hinweise lesen, ausblenden |
| `POST /notify`, `DELETE /notify/{key}` | `notify_token` | Hinweis-Webhook für Automationen und Dienste |

### Performance

Die Zielgeräte sind zwei ältere 10-Zoll-Tablets. Daraus folgen Regeln, die beim Weiterbauen gelten:

- Kein `backdrop-filter`, kein Blur, keine Hintergrundfotos. Der Glas-Look ist eine halbtransparente Fläche
  mit Verlauf.
- Übergänge und Animationen nur über `transform` und `opacity`. Auch der Hintergrund: Seine Lichtfelder werden
  einmal gezeichnet und danach nur verschoben.
- Der Zustand liegt in einem kleinen externen Store. Jede Kachel liest mit `useSyncExternalStore` nur ihre
  eigenen Entities: Eine Lichtänderung rendert eine Kachel neu, nicht die Seite. Die Uhr rendert einmal je Minute.
- Keine Chart- und keine Animationsbibliothek. Icons sind eine feste Teilmenge von lucide im Bundle, es wird
  keine Icon-Schrift geladen. Das Farbrad ist `@uiw/react-color-wheel` (Version fest gepinnt); es nutzt das React
  der Shell über einen kleinen Ersatz für `react/jsx-runtime` (`lib/jsx-runtime.ts`), es kommt keine zweite
  React-Kopie ins Bundle.
- Feste Bühne von 1280 × 800, die als Ganzes skaliert wird; lange Texte werden mit „…“ gekürzt, nichts bricht um.
- **Bundle-Budget: 150 KB gzip.** Aktuell rund 48 KB. `npm run size` bricht ab, wenn das Budget überschritten ist.

Zeit bis zur ersten Anzeige, Bildrate beim Öffnen des Popups und CPU-Last von Fully im Leerlauf sind noch am
Gerät zu messen.

## Entwicklung

```bash
# Backend
pip install -r requirements-dev.txt
pytest                      # im Core-Container: PYTHONPATH=/app pytest
ruff check . && black --check . && mypy

# Oberfläche
npm install
npm run typecheck
npm run build               # schreibt app/ui/static/ui_bundle.js (wird mit eingecheckt)
npm run size

# Vorschau ohne Core und ohne Home Assistant (nur auf dem eigenen Rechner erreichbar)
pip install uvicorn
npm run preview:build
python dev/serve.py         # http://127.0.0.1:8765/?lang=de&kiosk=1
python dev/serve.py --empty         # Einrichtungsseite
python dev/serve.py --role viewer   # Konto, das nur lesen darf
python dev/serve.py --jarvis        # mit nachgebauter Jarvis-Gegenstelle (dev/fake_jarvis.py), ?client=tablet-preview
```

Die Vorschau startet die echte Plugin-API mit dem Demo-Backend auf einer SQLite-Datenbank im Speicher;
`core.api` ersetzt dabei derselbe schmale Stellvertreter wie in den Tests (`tests/core_stub.py`). Die Zustände
im Demo-Modus sind je Entity erfunden und passen nicht zueinander (eine Gruppe kann „aus“ zeigen, während eine
ihrer Lampen an ist).

Texte: `locales/wall_dashboard.en.json` ist die Quelle, `…de.json` die Übersetzung; Platzhalter als `{{name}}`.
Code und Kommentare sind englisch, diese Dokumentation deutsch.
