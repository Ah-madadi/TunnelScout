# Privacy Policy — TunnelScout

**Effective date:** January 1, 2027  
**Project:** TunnelScout (`https://github.com/Ah-madadi/TunnelScout`)  
**Maintainer:** Amir Hossein Madadi (`Ah-madadi`)  
**Contact:** [GitHub Issues](https://github.com/Ah-madadi/TunnelScout/issues) or in-app **Log → Feedback**

TunnelScout is an open-source (`AGPL-3.0-or-later`) desktop application that runs the user's locally installed official `windscribe-cli` binary to benchmark server latency, packet loss, and HTTPS throughput. This policy explains what data TunnelScout stores locally, what it transmits over the network, how you can opt out, and how to delete your data.

## 1. Data Stored Locally on Your Device

TunnelScout stores its configuration, results, and logs locally inside its own data directory:

- **Windows:** `%LOCALAPPDATA%\TunnelScout`
- **Linux:** `~/.local/share/tunnelscout`
- **macOS:** `~/Library/Application Support/TunnelScout`
- **Portable mode:** the folder containing the executable (when `.portable` or a writable `config.json` is present)

Files stored locally include:

- `config.json` — your settings, protocol/port priorities, profiles, starred routes, and preferences.
- `windscribe_results.db` — SQLite database of connection test results (server, protocol, port, ping, packet loss, speed, timestamps) and cached ISP advisories.
- `tunnelscout.log` — rotated diagnostic log (capped at 2 MB).
- `reports/` — CSV reports exported manually by you.
- `.install_id` — a single random, anonymous identifier (`ts-<hex>`) generated locally per OS user (outside the repo/portable folder) to keep deduplicated statistics consistent across installs/portable runs of the same user. It is **not** derived from your hardware serial, MAC address, email, or Windscribe account.

On Windows, macOS, and Linux, TunnelScout also reads Windscribe's local `client.log` file (read-only) solely to detect manual disconnects or active AmneziaWG preset status.

## 2. Automatic Read-Only Network Requests

To keep the app functional and up to date, TunnelScout makes lightweight read-only requests that fail gracefully offline:

1. **Release update checks:** `https://api.github.com/repos/Ah-madadi/TunnelScout/releases/latest` (and downloading SHA-256 verified release installers from GitHub Releases when an update is available/applied).
2. **Server list updates (when you click *Update list*):** `https://api.windscribe.com/WebsiteStatus`, with automatic fallback to daily mirrors on `raw.githubusercontent.com` and `cdn.jsdelivr.net`.
3. **Community ISP advisory snapshot:** `GET https://tunnelscout-telemetry.aleoh1381.workers.dev/advisory` to retrieve aggregated `protocol:port` success rankings. This request sends no user identifiers, local paths, or server histories.
4. **Network probes during tests:** pings (e.g. `1.1.1.1` or your configured ping host) and HTTPS reachability/throughput checks run directly through the active tunnel when you start a test or connect.

## 3. Diagnostics, Telemetry & Feedback

TunnelScout includes optional diagnostics and anonymous telemetry (`POST https://tunnelscout-telemetry.aleoh1381.workers.dev/telemetry`), hosted on a Cloudflare Worker:

- **Control & opt-out:** The preference `diagnostics_opt_in` is stored in `config.json`. TunnelScout prompts you about diagnostics on initial setup (`diagnostics_prompted`) and lets you disable diagnostic/telemetry uploads at any time in **Settings**. When disabled, no `session`, `run_finished`, or `quick_find` telemetry is sent.
- **Fields sent when enabled:**
  - App name (`TunnelScout`), version, event type (`session`, `run_finished`, `quick_find`, `connect`, or user-initiated `feedback`), and OS platform string (`platform.platform()`).
  - The random anonymous `client_id` (`.install_id`).
  - Approximate network metadata detected for ISP grouping (`country`, `city`, `isp`, `asn`).
  - Aggregate `route_yields` (per `protocol:port` attempt/success counts) and a sanitized excerpt of recent `tunnelscout.log` lines (stripped of sensitive tokens/paths/IPs via `sanitize_report_text`).
  - Optional metadata (`extra`: run summary counters `ok`/`fail`/`kept`/`skipped`, `scope` `{loc, tests}`, kept-route `quality` `{mbps, ttfb_ms}`, `mode`, `stop_reason`, categorical quality-check error counts `qc_err`, Free/Pro flag `free`, update check status `upd`, `last_run_orphaned` crash/interruption flag, one-time `late_geo` marker when ISP resolves after launch, or message text you explicitly type in the Feedback dialog).
- **No Windscribe credentials collected:** TunnelScout never reads, stores, or transmits your Windscribe username, password, or session cookies.
- **Public advisory aggregation:** The public `GET /advisory` endpoint publishes only k-anonymous, aggregated `ISP + protocol:port` rankings. It never publishes your `client_id`, OS username, local paths, or feedback text. (The optional Telegram Mini-App view shows server node names, ping, and distinct-user counts only inside authenticated Telegram sessions verified via `X-Telegram-Init-Data`.)

## 4. Optional Telegram Mini-App

If you choose to open the companion Telegram Mini-App (`@TunnelScoutTelemetryBot`):

- It fetches the public advisory snapshot from `https://tunnelscout-telemetry.aleoh1381.workers.dev/advisory`.
- It calls `https://ipwho.is` **only** when you explicitly press **Detect my ISP**.
- Telegram's own handling of Mini-App sessions is governed by Telegram's privacy policy.

## 5. Third-Party Services & Software

- **Windscribe (`windscribe-cli`):** TunnelScout is unofficial and not affiliated with Windscribe Limited. It requires your own installation and account of the official Windscribe client, which is governed by Windscribe's own terms and privacy policy.
- **Infrastructure:** Telemetry and advisory endpoints run on Cloudflare Workers and KV; releases and source code are hosted on GitHub.
- **No ads or trackers:** TunnelScout contains no advertising SDKs, analytics trackers, or data-broker integrations. We do not sell or rent any data.

## 6. Data Retention, Deletion & Your Rights

- **Delete local data:** Close TunnelScout and delete its data directory listed in Section 1 (and `.install_id` if present).
- **Stop telemetry:** Disable diagnostics sharing in **Settings** (`diagnostics_opt_in: false` in `config.json`).
- **Delete submitted telemetry/feedback:** Raw telemetry events and feedback are retained strictly for debugging, reliability analysis, and rolling `48h` / `7d` advisory aggregation. You may request deletion of records associated with your anonymous `client_id` (found in `config.json` as `install_id`) by opening a [GitHub Issue](https://github.com/Ah-madadi/TunnelScout/issues) or sending a message via in-app **Log → Feedback**.

## 7. Changes to This Policy

Updates to this policy are committed to this public repository file (`PRIVACY.md`) with an updated effective date.
