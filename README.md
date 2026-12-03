# lametric-bridge

A small self-hosted service that collects alerts from email, calendars, Discord,
Home Assistant, your Android phone and any webhook, and shows them on a
**LaMetric Time** through the clock's own local API. No custom firmware: the stock
firmware already accepts notifications over your network, so this runs beside it
in a Docker container.

```
 Gmail / Proton (IMAP) ─┐
 Calendars (ICS) ───────┤
 Discord bot ───────────┤                ┌─ rules: filter, rename, priority, quiet hours
 Home Assistant ────────┼──► bridge ─────┼─► LaMetric Time (local API v2)
 Android phone ─────────┤   :8787        └─► optional: read aloud via Home Assistant TTS
 Any webhook ───────────┘
```

## Quick start

1. Get the clock's **IP address** (LaMetric app → your device → Wi-Fi) and its
   **API key** (sign in at developer.lametric.com → *Devices*).
2. Copy the examples and fill them in:
   ```bash
   cp .env.example .env
   ```
   ```bash
   cp config/config.example.yaml config/config.yaml
   ```
   Put a long random string in `BRIDGE_TOKEN` (for example from `openssl rand -hex 24`).
3. Start it:
   ```bash
   docker compose up -d --build
   ```
4. Send a test:
   ```bash
   curl -X POST http://localhost:8787/api/notify -H "Authorization: Bearer YOUR_TOKEN" -H "Content-Type: application/json" -d '{"title":"Hello","message":"It works","sound":"notifications:positive1"}'
   ```

The container reads `config/config.yaml` on start. After editing it, run
`docker compose restart`.

## How an alert is shown

Each notification has a `title` and `message`, shown as two frames, plus:

| Field | Values | Meaning |
|---|---|---|
| `priority` | `info`, `warning`, `critical` | `critical` interrupts anything and shows even in night mode |
| `sticky` | `true` / `false` | `true` keeps it on screen until you **press the clock's button** |
| `sound` | `notifications:<id>`, `alarms:<id>`, `""` | Built-in sounds, e.g. `letter_email`, `cash`, `knock-knock`, `open_door`, `positive1`, `alarm1` |
| `icon` | `i1234` / `a1234` | Pick from developer.lametric.com/icons |
| `speak` | `true` / `false` | Read it aloud (see [Read aloud](#read-aloud)) |
| `lifetime_s` | seconds | How long the clock keeps it queued if you don't see it |

Fields not given come from `sources.<source>` in the config, then `sources.default`.
`rules` then run in order on every alert and can drop it, move it to another
source, rewrite its text, or change any field. Quiet hours hold back low-priority
alerts and silence the rest, except `critical`.

**Dismissing:** press the clock's button to dismiss the alert on screen. To clear
everything queued on the clock, call `POST /api/dismiss` (from a Home Assistant
button, a phone shortcut, etc.). The clock doesn't report button presses back over
its local API, so the bridge can't react to them.

## API

Every `/api` call needs the token, given in any of these ways:
`Authorization: Bearer <token>`, `X-Bridge-Token: <token>`, or `?token=<token>` for
services that can't set headers.

| Method & path | What it does |
|---|---|
| `POST /api/notify` | Show a notification: `{"title","message","priority","sticky","sound","icon","speak","source"}`. Extra fields may also sit under `data` |
| `POST /api/android` | A forwarded phone notification (see [Android](#android-phone-notifications)) |
| `POST /api/webhooks/<name>` | A service's webhook, turned into an alert by the templates in `webhooks.<name>` |
| `GET /api/webhooks/<name>/last` | The last 10 raw payloads received there, even for names not configured yet |
| `GET /api/notifications` | What's queued on the clock now |
| `DELETE /api/notifications/<id>` | Dismiss one |
| `POST /api/dismiss` or `DELETE /api/notifications` | Dismiss all |
| `GET /api/history?limit=50` | Recent alerts, including dropped ones and why |
| `GET /api/device` | The clock's own device info |
| `GET /health` | No token needed; used by the Docker healthcheck |

Interactive docs are at `http://<host>:8787/docs`.

## Sources

### Gmail

Turn on 2-step verification, then create an **App Password** (Google Account →
Security → App passwords) and put it in `GMAIL_APP_PASSWORD`. The example config
already has a `gmail` entry. Only mail that arrives after the bridge starts is
announced, and messages are read without being marked as read.

`preview: subject | body | both` chooses what is shown under the sender's name.

### Proton Mail

Proton has no plain IMAP; it needs **Proton Mail Bridge**, which requires a paid
plan. `docker-compose.yml` has a commented-out `protonmail-bridge` service:

1. Uncomment it.
2. Log in once: `docker compose run --rm protonmail-bridge init`, then `login`, then
   `info` to see the IMAP username and password it generated.
3. Put that password in `PROTON_BRIDGE_PASSWORD` and uncomment the `proton` entry
   under `imap:` in the config.
4. Check that image's documentation for the IMAP port it exposes (the example uses `143`).

### Calendar

Any calendar with an ICS link works. For Google Calendar: Settings → your
calendar → *Integrate calendar* → **Secret address in iCal format**. `lead_minutes:
[10, 0]` alerts 10 minutes before and at the start. Calendar alerts default to
sticky so you have to acknowledge them.

### Discord

1. discord.com/developers → *New Application* → *Bot*: copy the token into
   `DISCORD_BOT_TOKEN` and switch on **Message Content Intent**.
2. Invite the bot to your server (OAuth2 → URL generator → scope `bot`,
   permission *Read Messages/View Channels*).
3. Set `discord.enabled: true`. Narrow it with `channels` or `mentions_only`.

A bot sees only servers it's in and DMs sent to the bot. **Your own personal DMs**
can't be read through Discord's API without breaking its terms, so forward those
from your phone instead (next section).

### Android phone notifications

This covers Instagram, Discord DMs, Ring, ADP, and any other app with phone
notifications. Only apps listed under `android.apps` get through. To learn an
app's package name, forward one of its notifications, then open
`GET /api/webhooks/android/last`.

**Option A: Home Assistant Companion app.** In the app: Settings → Companion app →
Manage sensors → **Last notification**, enable it and allow notification access.
Then in Home Assistant:

```yaml
# configuration.yaml
rest_command:
  lametric_android:
    url: http://BRIDGE_HOST:8787/api/android
    method: post
    headers:
      Authorization: !secret lametric_bridge_auth   # "Bearer <your token>"
    content_type: application/json
    payload: "{{ attrs | tojson }}"

# automations.yaml
- alias: Phone notifications to LaMetric
  triggers:
    - trigger: state
      entity_id: sensor.YOUR_PHONE_last_notification
  actions:
    - action: rest_command.lametric_android
      data:
        attrs: "{{ trigger.to_state.attributes }}"
```

**Option B: MacroDroid (or Tasker), without Home Assistant.** Trigger:
*Notification Received* for the apps you want. Action: *HTTP Request*, POST to
`http://BRIDGE_HOST:8787/api/android?token=YOUR_TOKEN` with a JSON body built from
MacroDroid's notification fields:
`{"app": "<package name>", "title": "<notification title>", "text": "<notification text>"}`.

### Home Assistant

Send anything from automations through a `rest_command`:

```yaml
rest_command:
  lametric:
    url: http://BRIDGE_HOST:8787/api/notify
    method: post
    headers:
      Authorization: !secret lametric_bridge_auth
    content_type: application/json
    payload: >
      {{ {"source": "homeassistant", "title": title | default(""), "message": message,
          "priority": priority | default("info"), "sticky": sticky | default(false),
          "speak": speak | default(false)} | tojson }}
  lametric_dismiss:
    url: http://BRIDGE_HOST:8787/api/dismiss
    method: post
    headers:
      Authorization: !secret lametric_bridge_auth
```

Then call `rest_command.lametric` with `title`, `message`, `priority`, and so on.
If you want a `notify.*` service instead, the `rest` notify platform pointed at
`/api/notify` with `method: POST_JSON` also works.

### Read aloud

The clock can only play its built-in sounds, so speech goes through Home
Assistant: set up a TTS engine there (e.g. Piper), create a long-lived access
token (your profile → Security), and fill in the `tts:` section. Any alert with
`speak: true` is then spoken on `media_player`. Quiet hours turn speech off for
everything below `critical`.

### Any other webhook

Point a service at `http://BRIDGE_HOST:8787/api/webhooks/<name>?token=YOUR_TOKEN`.
Until `webhooks.<name>` exists in the config, payloads are only captured. Read one
at `/api/webhooks/<name>/last`, then write `title` and `message` templates (Jinja2,
over `body`, `query` and `headers`). `when` can skip calls you don't care about,
e.g. `when: "{{ body.type == 'created' }}"`.

## Services without a public API

| Service | Route |
|---|---|
| **Bookeo** | Bookeo offers webhooks through its API. Point one at `/api/webhooks/bookeo`, then adjust the `bookeo` templates in the config to the real payload (the example's field names are placeholders). Or forward its booking emails / app notifications |
| **Elavon / talech** | Turn on payment email notifications; the `talech / Elavon` rule in the example config moves matching emails to the `payments` source. Or forward the app's notifications |
| **ADP Workforce Now** | Turn on email notifications for time-off requests and punches, and forward the ADP Mobile app's notifications. The example rules make time-off requests sticky |
| **Ring** (armed / disarmed) | Forward the Ring app's notifications (`com.ringapp`), or use the `ring-mqtt` add-on in Home Assistant and send alarm state changes through `rest_command.lametric` |

## Clock time zone (Vancouver)

The bridge doesn't change the clock's own time. If your clock's time-zone list
doesn't have BC's new rule yet, choose a zone with the same offset all year,
e.g. **America/Dawson_Creek** (UTC−7 year-round). Use the same name in the bridge's
`timezone` if its time-zone data is also behind.

## Development

```bash
python3 -m venv .venv
```
```bash
.venv/bin/pip install -r requirements-dev.txt
```
```bash
.venv/bin/pytest
```

Run without Docker: `BRIDGE_CONFIG=config/config.yaml .venv/bin/python -m bridge.main`.
