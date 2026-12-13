# Telemetry worker

The endpoint `main.py` posts to when a user turns on
**Share anonymized session logs & telemetry** in the welcome tour. One request in, one Telegram
message out, plus a `.txt` attachment when the app sent a log excerpt.

## What it accepts

`POST /telemetry` (or `POST /`), `Content-Type: application/json`, body at most 32 KB:

| field | type | notes |
| --- | --- | --- |
| `app` | string | must mention `TunnelScout`, otherwise 403 |
| `version` | string | trimmed to 40 chars |
| `event` | string | `run_finished`, `quick_find`, `tk_error`, `session`; anything else becomes `session` |
| `os` | string | trimmed to 120 chars |
| `country` | string | country before the VPN |
| `city` | string | coarse city before the VPN; optional, 60 chars |
| `isp` | string | ISP/carrier before the VPN |
| `client_id` | string | anonymous install id from `config.json`; optional, 64 chars |
| `route_yields` | object | up to 12 entries of `{tried, connected, ok}` |
| `log_excerpt` | string | capped at 8000 chars server-side; sent as a document, never in the message |
| `extra` | object | `{ok, fail, kept}` or `{error}`; other keys are flattened |

Responses: `200 {ok, message_id, document_id}`, `400` bad JSON, `403` unknown app, `405` GET,
`413` body too large, `415` wrong content type, `500` secrets missing, `502` Telegram rejected.

The app never sends paths, usernames or IP addresses; the worker does not add any.

## Deploy

```bash
cd tools/telemetry_worker
npx wrangler login                  # once, opens the browser
npx wrangler deploy                 # prints the https://<name>.<subdomain>.workers.dev URL
npx wrangler secret put TELEGRAM_BOT_TOKEN
npx wrangler secret put TELEGRAM_CHAT_ID
```

Then put the URL in `main.py`:

```python
TELEMETRY_URL = "https://tunnelscout-telemetry.<subdomain>.workers.dev/telemetry"
```

Secrets live only in Cloudflare. Nothing in this folder may contain a token or a chat id.

## Check it

```bash
node selftest.mjs                   # no network, no account: validation, truncation, multipart
curl -s -X POST "$URL" -H 'content-type: application/json' \
  -d '{"app":"TunnelScout","version":"1.8.0","event":"session","log_excerpt":"hello"}'
```

A `200` with a `message_id` means Telegram accepted the message; open the chat to confirm.

## Limits worth knowing

- The app check is a name match, so it stops scanners and nothing more. Real abuse control needs a
  counter in KV or a Durable Object; add one if the chat actually gets spam.
- Telegram allows roughly 30 messages a second to one chat. A run posts once, so that is far away.
- `wrangler deploy` and `wrangler secret put` each create a version and deploy immediately.
