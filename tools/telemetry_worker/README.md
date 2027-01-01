# Telemetry worker

The endpoint `src/tunnelscout/core/telemetry.py` posts to when a user turns on
**Share anonymized session logs & telemetry** in the welcome tour. One request in, one Telegram
message out, plus a `.txt` attachment when the app sent a log excerpt. Every accepted payload is
also kept in KV for 90 days so the weekly digest can be built without reading the chat.

## What it accepts

`POST /telemetry` (or `POST /`), `Content-Type: application/json`, body at most 32 KB:

| field | type | notes |
| --- | --- | --- |
| `app` | string | must mention `TunnelScout`, otherwise 403 |
| `version` | string | trimmed to 40 chars |
| `event` | string | `run_finished`, `quick_find`, `tk_error`, `session`, `feedback`; anything else becomes `session` |
| `os` | string | trimmed to 120 chars |
| `country` | string | country before the VPN |
| `city` | string | coarse city before the VPN; optional, 60 chars |
| `isp` | string | ISP/carrier before the VPN |
| `client_id` | string | anonymous install id from `config.json`; optional, 64 chars |
| `route_yields` | object | up to 12 entries of `{tried, connected, ok}` |
| `log_excerpt` | string | capped at 8000 chars server-side; sent as a document, never in the message |
| `extra` | object | `{ok, fail, kept, mode, free, stop_reason, skipped, qc_err, scope, quality, upd, last_run_orphaned, late_geo}`, `{error}` (tk_error), or `{message, contact}` (feedback); optional fields omitted when empty/zero |

Responses: `200 {ok, message_id, document_id}`, `400` bad JSON, `403` unknown app, `405` GET,
`413` body too large, `415` wrong content type, `500` secrets missing, `502` Telegram rejected.

`GET /advisory` (public, anonymized aggregate, CORS enabled with `Access-Control-Allow-Origin: *` and `OPTIONS` preflight support):

- Without query parameters (default used by desktop v2.0+): returns the full cached snapshot `{ok, generated_at, isps}` containing ranked `protocol:port` yields (`w48h` and `w7d`) per canonical ISP key — never server names, IPs, or client identifiers.
- With optional `?isp=<isp>[&window=48h|7d]`: returns the normalized ISP slice `{ok, generated_at, isp_key, advisory, isps}` (keeping `isps` compatible with the full snapshot format).
- **k-anonymity & dedup:** requires at least `2` unique real clients and `5` attempts per `proto:port` bucket, excludes `ts-livetest*` rows and empty client IDs, and deduplicates cumulative per-client log uploads inside each window (keeping only the latest/largest snapshot per client).
- **Cloudflare Free-plan safety:** cached in KV (`advisory:snapshot:v6`) for 15 minutes (`Cache-Control: public, max-age=900`). Known VPN/CDN datacenter exits (`datacamp`, `tzulo`, `fastly`, `cloudflare`, `gcore`, `akamai`, `cdn77`, `datapacket`, etc.) are filtered out via `isDatacenterIsp()`. New events store a compact `metadata.adv` summary (capped under 950 bytes) so rebuilds read directly from `KV.list()` with zero per-event `KV.get()` calls; older legacy keys without `metadata.adv` fall back to `KV.get()` capped at the 35 newest entries.
- **Telegram-gated Top Connected Servers:** verified connected server hits (`server`, `country`, `proto:port`, `ok`, `avg_ping`) are extracted from `log_excerpt` and stored compactly under `metadata.adv.s` without displacing route stats. Unauthenticated `GET /advisory` strips `s48h`/`s7d` completely; requests carrying a valid HMAC-SHA256 `X-Telegram-Init-Data` header signed by `TELEGRAM_BOT_TOKEN` receive `telegram_verified: true` along with `s48h`/`s7d` and `Cache-Control: private, no-store`.

## Reading events back

`GET /events?days=7[&event=feedback][&limit=500]` with `Authorization: Bearer <DIGEST_TOKEN>`.
Returns `{ok, count, events}` newest first: `ts, event, version, os, country, city, isp, client,
routes, extra` — the log excerpt is not duplicated into KV. No header, a wrong token or an unset
`DIGEST_TOKEN` secret all answer `401`.

`digest.py` is the client (stdlib only):

```bash
python digest.py alerts     # new feedback / tk_error since the last run; empty stdout = silence
python digest.py weekly     # last 7 days -> markdown, appended to .growth/LOG_DIGEST.md
python digest.py active     # DAU/WAU/MAU, latest version, OS & ISP breakdown (--days 30 --exclude id1,id2)
python digest.py selftest   # aggregation checks, no network
```

The token is read from `%LOCALAPPDATA%\hermes\secrets\tunnelscout-digest.env`
(`DIGEST_TOKEN=...`, `TELEMETRY_BASE=...`) — outside the repository, never committed.

The app never sends paths, usernames or IP addresses; the worker does not add any.

### Client names

A known install id can carry a display name. Keep a JSON map in KV under the key `aliases`
(`{"ts-xxxxxxxx": "Name"}`) — it lives in Cloudflare, not in git. `POST /telemetry` reads it and
adds a `Name: ...` line right below `Client: ...`; unknown ids are unchanged, and a missing or
broken map is ignored.

```bash
npx wrangler kv key put aliases --binding TELEMETRY_KV --remote '{"ts-xxxxxxxx":"Name"}'
```

## Deploy

```bash
cd tools/telemetry_worker
npx wrangler login                  # once, opens the browser
npx wrangler deploy                 # prints the https://<name>.<subdomain>.workers.dev URL
npx wrangler secret put TELEGRAM_BOT_TOKEN
npx wrangler secret put TELEGRAM_CHAT_ID
npx wrangler secret put DIGEST_TOKEN       # only GET /events checks it
```

The KV namespace is declared in `wrangler.toml` (`TELEMETRY_KV`); create it once with
`npx wrangler kv namespace create TELEMETRY_KV` and paste the id it prints.

Then put the URLs in `src/tunnelscout/constants.py`:

```python
TELEMETRY_URL = "https://tunnelscout-telemetry.<subdomain>.workers.dev/telemetry"
ADVISORY_URL = "https://tunnelscout-telemetry.<subdomain>.workers.dev/advisory"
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
