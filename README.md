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
2. Start the container:
   ```bash
   docker compose up -d --build
   ```
3. Open `http://<docker-host>:8787` in a browser. The first visit asks for the
   clock's IP address and API key and generates an **access token**. Keep the token:
   you need it to sign in to the web UI and to call the API.
4. Everything else is set up in the web UI, and changes apply as soon as you save,
   with no restart.

## Web UI

| Page | What you set there |
|---|---|
| Dashboard | Clock connection, which sources are running, send a test alert, dismiss all, recent alerts and why any were dropped |
| Clock & general | Clock IP/API key (with a connection test), time zone, access token, quiet hours |
| Email | Gmail / Proton / other IMAP mailboxes, with a login test |
| Calendars | iCal links and how many minutes before events to alert, with a feed test |
| Discord | Bot token, channels, mentions |
| Android phone | Which apps' notifications get through; quick-add for common apps; recently received notifications with one-click “Add”; forwarding instructions |
| Webhooks | Named webhook URLs and their templates; payloads received on any URL, with a “Set up” button |
| Home Assistant & speech | Read-aloud through Home Assistant (with a test), and ready-to-paste `rest_command` snippets |
| Alert styles | Per-source label, priority, sound, icon, stay-until-pressed, read aloud |
| Rules | Ordered filter/rewrite rules |
| Advanced (YAML) | The whole configuration as YAML |

The configuration is saved in the `bridge-config` Docker volume as
`/config/config.yaml`, readable only by the container's user. Before anything is
saved, it's checked: unknown time zones, bad patterns, broken templates and
missing logins are reported in the save bar, and the running setup stays as it was.

**Secrets** (API key, passwords, tokens, calendar links) are never sent back to the
browser. They show as `********`; leave them alone to keep the stored value.

**Environment variables are optional.** To keep a secret out of the config file, put
it in `.env`, uncomment `env_file: .env` in `docker-compose.yml`, and type
`${NAME}` into the field in the UI (e.g. `${GMAIL_APP_PASSWORD}`).
`config/config.example.yaml` is a full example you can paste into the YAML page.

**Access:** with no config yet, whoever opens the page first sets it up, so do the
setup right after starting the container. Don't expose port 8787 to the internet.
Use a VPN, or a reverse proxy with HTTPS, if you need it from outside your network.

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

Fields not given come from the alert's style (**Alert styles** page), then the `default` style.
**Rules** then run in order on every alert and can drop it, move it to another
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
Security → App passwords). In the web UI: **Email → + Gmail**, enter your address
and the App Password, then **Test login**. Only mail that arrives after the bridge
starts is announced, and messages are read without being marked as read.

“Show” chooses what appears under the sender's name: subject, the start of the
message, or both.

### Proton Mail

Proton has no plain IMAP; it needs **Proton Mail Bridge**, which requires a paid
plan. `docker-compose.yml` has a commented-out `protonmail-bridge` service:

1. Uncomment it.
2. Log in once: `docker compose run --rm protonmail-bridge init`, then `login`, then
   `info` to see the IMAP username and password it generated.
3. In the web UI: **Email → + Proton (via Proton Mail Bridge)**, and enter that
   username and password.
4. Check that image's documentation for the IMAP port it exposes (the preset uses `143`).

### Calendar

Any calendar with an ICS link works. For Google Calendar: Settings → your
calendar → *Integrate calendar* → **Secret address in iCal format**. Paste it in
**Calendars → + Add calendar**. “10, 0” alerts 10 minutes before and at the start.
To make calendar alerts stay until you press the button, add a `calendar` entry in
**Alert styles** with “Stay until button pressed” set to Yes.

### Discord

1. discord.com/developers → *New Application* → *Bot*: copy the token and switch on
   **Message Content Intent**.
2. Invite the bot to your server (OAuth2 → URL generator → scope `bot`,
   permission *Read Messages/View Channels*).
3. In the web UI's **Discord** page, paste the token and turn the bot on. Narrow it
   to certain channels, or to messages that mention you.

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
token (your profile → Security), and fill in **Home Assistant & speech → Read
alerts aloud**, then **Test speech**. Any alert with “Read aloud” on (from its
style, a rule, or `speak: true` in an API call) is spoken on that speaker. Quiet
hours turn speech off for everything below `critical`.

### Any other webhook

Point a service at `http://BRIDGE_HOST:8787/api/webhooks/<name>?token=YOUR_TOKEN`.
Until that name is set up, payloads are only recorded. They're listed on the
**Webhooks** page under *Received payloads*: click **View** to see one, then
**Set up**, and write the title and message templates (Jinja2, over `body`, `query`
and `headers`). “Only when” can skip calls you don't care about, e.g.
`{{ body.type == 'created' }}`.

## Services without a public API

| Service | Route |
|---|---|
| **Bookeo** | Bookeo offers webhooks through its API. Point one at `/api/webhooks/bookeo`, then set it up from the payload it sends (Webhooks → Received payloads). Or forward its booking emails / app notifications |
| **Elavon / talech** | Turn on payment email notifications; a rule (sender matches `talech|elavon`, then set source `payments`) turns those emails into payment alerts. `config/config.example.yaml` has this and the rules below. Or forward the app's notifications |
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

Run without Docker (the web UI is then at http://localhost:8787):

```bash
BRIDGE_CONFIG=./data/config.yaml .venv/bin/python -m bridge.main
```

The web UI is plain HTML/CSS/JavaScript in `bridge/static/`, with no build step.
