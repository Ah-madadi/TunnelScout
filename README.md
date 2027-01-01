<div align="center">

# TunnelScout

**Find the Windscribe servers and protocols that actually work on your network.**

**English** · [فارسی](README.fa.md) · [Русский](README.ru.md)


[![CI](https://github.com/Ah-madadi/TunnelScout/actions/workflows/ci.yml/badge.svg)](https://github.com/Ah-madadi/TunnelScout/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Ah-madadi/TunnelScout)](https://github.com/Ah-madadi/TunnelScout/releases)
[![Downloads](https://img.shields.io/github/downloads/Ah-madadi/TunnelScout/total)](https://github.com/Ah-madadi/TunnelScout/releases)
[![License: AGPL v3](https://img.shields.io/badge/license-AGPLv3-blue)](LICENSE)
</div>

---

TunnelScout **v2.0.13** is a **PySide6 (Qt6)** desktop app that drives the official **Windscribe CLI** for you. It works through every server, protocol and port you pick, connects to each one, measures ping, packet loss and real HTTPS throughput through the tunnel, and ranks the combinations that work best. It is built for networks where VPNs are filtered or throttled and you would otherwise have to test routes by hand.

<p align="center">
  <img src="docs/screenshots/overview-velvet.png" alt="TunnelScout 2.0 in the Velvet theme" width="880">
</p>

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/best-routes-velvet.jpg" alt="Best routes leaderboard in Velvet theme">
      <br><sub><b>Best routes</b> — throughput-aware Smart Rank &amp; instant multi-sort</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/sidebar-velvet.png" alt="Servers & Protocols setup page in Velvet theme">
      <br><sub><b>Servers &amp; Protocols</b> — priority order, yield badges &amp; Community ISP Advisory</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/locations-picker.png" alt="Choose locations server picker">
      <br><sub><b>Choose locations</b> — bundled country flags, tri-state checkboxes &amp; region filters</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/welcome-wizard.png" alt="Welcome wizard and 30-second interactive tour">
      <br><sub><b>Onboarding wizard</b> — live CLI readiness &amp; 30-second interactive spotlight tour</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/best-routes-light.jpg" alt="TunnelScout 2.0 in the Light theme">
      <br><sub><b>Light theme</b> — live theme switching without restarting</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/best-routes-persian.jpg" alt="TunnelScout 2.0 in Persian RTL layout">
      <br><sub><b>English · فارسی (RTL) · Русский</b> — native Qt6 HarfBuzz shaping &amp; RTL tables</sub>
    </td>
  </tr>
</table>

## Contents

[Features](#features) · [Requirements](#requirements) · [Installation](#installation) · [Usage](#usage) · [Files](#files) · [Building a standalone .exe](#building-a-standalone-exe) · [Contributing & Feedback](#contributing) · [License](#license)

## Features

**New in 2.0.1 – 2.0.13:**

- **Linux CA bundle SSL fix & non-fatal SSL quality checks (`v2.0.13`)** – shares
  `build_ssl_context()` across `network.py`, `telemetry.py`, `locations.py`, and `updater.py` so
  HTTPS quality probes, ISP lookup, server list refreshes, and update checks find system CA
  bundles on Debian/Ubuntu, Fedora/RHEL, and Arch/CachyOS. Keeps ping-healthy routes on SSL verify
  errors (`SSL N/A`, tracked as `qc_err.ssl`).

- **`Smart Probe` & `Quick Find` tuning, live proto sync & startup guard (`v2.0.12`)** – raises
  `Smart Probe`/`Quick Find` connect timeouts to `18s`, rotates preferred European probe hubs, caps
  `Smart Probe` to 16 high-yield combos for all users, gives known Free accounts 48 full Free
  `Quick Find` routes, updates the UI immediately when protocol/port changes on the same server,
  prevents double-launch `session` races, fixes ISP word-boundary matching, filters `Constant
  Company` (Vultr), and formats nested telemetry objects cleanly in Telegram.

- **Round-2 telemetry, accurate Free queue log & macOS DMG retry (`v2.0.11`)** – adds optional
  `upd`, `scope`, `last_run_orphaned`, and kept-route `quality` fields inside the 950-byte metadata
  budget, prints filtered Free location/test counts once detected, and adds a 4-attempt backoff
  retry around `hdiutil create`.

- **Watchdog green-bar fix, DNS retry & telemetry schema (`v2.0.10`)** – clears the connected
  bar promptly even while Watchdog is active, retries tunnel DNS lookup errors without rejecting
  ping-healthy routes, filters `fastly`/`cloudflare`/`gcore`/`akamai`/`cdn77`/`datapacket` from
  `/advisory`, and adds compact `stop_reason`, `skipped`, `qc_err`, cached `free`, and one-time
  `late_geo` telemetry fields.

- **Stuck-disconnect guard & Smart Probe Free keep (`v2.0.9`)** – escalates and aborts after 3
  consecutive disconnect failures instead of skipping the whole queue, keeps the first healthy
  route on Free-account Smart Probes, respects *Stop on first success*, and adds `PRIVACY.md` +
  Winget schema `1.28.0`.

- **Live Hero telemetry strip & clean 4px progress track (`v2.0.8`)** – shows elapsed time during
  connect, sweep, and disconnect, `Est. left` on sweeps (after 2 tests, with avg-time tooltip),
  and last ping/speed history on single connects — with crisp RTL BiDi formatting and a flat 4px
  progress track.
- **Single `Stop` button & faster disconnect/connect (`v2.0.7`)** – removed the duplicate Hero stop
  button, skipped redundant `firewall off`, polled `status` every `0.3s`, and trimmed inter-test
  waits while keeping full handshake/interference detection intact.
- **Reliable external disconnect detection (`v2.0.6`)** – serialized `probe_status_raw()` calls
  and checked Windscribe's `client.log` so disconnecting directly inside Windscribe clears the
  connected green bar promptly instead of leaving it stuck.
- **Field-calibrated `Quick Find` & Free-account `Smart Probe` (`v2.0.5`)** – Europe-first probe
  selection, real-telemetry-tuned probe order (`wireguard:80`, `tcp:123`, `stealth:8080/80/123`),
  16-route/server cap for Free accounts, zero-hit Quick Find tips, and scoped telemetry logs.
- **Telegram Mini-App & unified `install_id` (`v2.0.4`)** – browse live `48h / 7d` ISP rankings
  and Telegram-gated Top Connected Servers in **`@TunnelScoutTelemetryBot`** (`docs/miniapp/`),
  with exact node names copied in 1 tap and one consistent anonymous ID per OS user.
- **Package-manager manifests & ~27.5% smaller builds (`v2.0.1 – v2.0.3`)** – automated Winget,
  Homebrew Cask, and AUR manifests generated from `SHA256SUMS.txt` plus embedded Windows
  `VSVersionInfo` metadata.

**New in 2.0.0:**

- **Ground-up PySide6 (Qt6) rewrite** – native Arabic/Persian shaping (`Vazirmatn` + HarfBuzz),
  full RTL tables with right-edge status dots, responsive narrow-window layout, and clean
  `src/tunnelscout/` layering (`core/`, `backends/`, `ui/`).
- **Velvet multi-page UI & 7 live themes** – collapsible navigation rail (`Dashboard`,
  `Servers & Protocols`, `Settings`), frosted in-window modal sheets, optical icon alignment,
  30-second spotlight tour, and live theme/language switching without restarting.
- **Instant Timsort & `Shift+Click` multi-column sort** – zero-lag sorting across `Results`,
  `Best routes`, and `★ Starred` with numbered priority badges (`1`, `2`) and missing values kept
  strictly at the bottom.
- **Zero-permission Network Scope & Community ISP Advisory (48h / 7d)** – identifies physical
  networks without Location Permission or CMD popups, and surfaces anonymized `ISP + proto:port`
  rankings (never exposing server names or IPs).
- **Silent SHA-256 auto-update capsule** – background release download with an inline sidebar
  progress capsule, checksum verification, and one-click **Restart to update**.
- **Single-instance tray restore & instant Stop cancellation** – reopening the app wakes the
  existing window/tray icon instead of spawning duplicates, and pressing **Stop** immediately
  cancels blocking connects, pings, and HTTPS quality checks.
- **GNU AGPL-3.0-or-later & Trademark Policy** – strong copyleft open-source licensing with explicit brand protection ([TRADEMARK.md](TRADEMARK.md)).

**Also included:**

- **Measured throughput, not just ping** – every run ends with a speed phase that measures the
  tunnel over HTTPS. The reading appears as its own column in **Results**, **Best routes** and
  **★ Starred**, and on the hero card, so a route that answers ping but crawls is visible as one.
- **Switch faster** – in **Best routes**, move to the next-best working route in one click.
  **Connect Best** no longer offers the route you are already on, so the button always means
  "somewhere else".
- **Auto-failover watchdog** – a safe 4-stage ladder: wait out Windscribe's own handshake, pause
  while the base internet is down (so a dead ISP never marks healthy servers dead), retry the
  same route once, then move to another protocol/port on the same server and another server in
  the same country. It disarms itself the moment you disconnect by hand.
- **Minimize to tray** – closing the window can leave TunnelScout running in the system tray.
- **Optional Docker workers** – spread a sweep across 1–4 parallel Docker containers. Off by
  default: at **1** everything runs locally, exactly as before.
- **Quick Find (one click)** – tries the server+protocol pairs that have carried traffic
  before first, then sweeps the rest with the protocols that survive on your network, and
  stays connected on the first that works. It searches **every**
  server, ignoring your location selection and filters, and never changes your protocol
  settings. **Start** is the button that tests exactly what you picked.
- **Connect Best (Starred)** – connect straight to the best starred route that has worked
  before, instead of testing the whole list. Falls back through the remaining starred
  routes if today's network disagrees.
- **Smart Probe** – tests every client protocol and port on up to three servers and keeps only
  the combinations that actually carried traffic. One bad server no longer disables a protocol
  that has a single port (IKEv2, WStunnel); it is only moved down the list.
- **Automatic testing** – city × protocol × port, with WireGuard, IKEv2, UDP, TCP, Stealth and WStunnel.
- **Ping & real traffic verification** – measures ping and packet loss through the active tunnel, distinguishing genuine working tunnels from routes that connect and immediately drop (`Dropped`).
- **Smarter connection verdict** – tracks Windscribe's own tunnel-check progress instead of cutting off slow-but-working handshakes at an arbitrary timeout.
- **Best routes & ★ Starred tab** – live leaderboard of fastest working routes plus a dedicated **★ Starred** tab to save routes (`server + proto:port`), re-check them with **Test Starred**, or **Export / Import** JSON backups. Every column in all three tables sorts on click (ascending → descending → original order), with missing readings kept at the bottom rather than floating to the top, and the ★ Starred tab also carries packet loss and a compact *tested* time.
- **Automatic Free/Pro handling** – the client reports which servers the signed-in account can use, so a Free account skips paid-only nodes instead of recording them as unavailable. Nothing to toggle. Favourites can still be filtered, and synced from the client with **Sync with Windscribe**.
- **Multi-select & dynamic context menu** – `Shift`/`Ctrl`-click or `Ctrl+A` (layout-independent, works on Persian/Russian keyboards too) to test, star/unstar, or copy multiple routes at once.

- **In-app updates** – the version in the sidebar checks GitHub, downloads a newer release
  in the background, and offers to restart into it. The check also retries once a tunnel is
  up, because GitHub is usually unreachable until then.
- **Up-to-date server list** – one click on **Update list** downloads the current server list from windscribe.com.
- **Protocol priority, Resume & Stop on first success** – reorder protocols, choose ports, skip already tested routes, or stay connected on the first working route.
- **Profiles & live insights** – save/load settings, see per-protocol success rates, and export CSV reports to `reports/`.
- **Three languages** – English, Farsi (fully right-to-left) and Russian. Switch at the bottom of the sidebar; the first launch follows your Windows display language.

## Requirements

- **Windows 10/11** (Linux and macOS binaries are also published on [Releases](https://github.com/Ah-madadi/TunnelScout/releases) if `windscribe-cli` is on your `PATH`)
- **Windscribe desktop app**, signed in. It ships the CLI at `C:\Program Files\Windscribe\windscribe-cli.exe`.
  - Don't have an account yet? Signing up through this [Windscribe referral link](https://windscribe.com/yo/dblis5jh) gives both you and the maintainer a **+1 GB/month** free data bonus.
- **Python 3.10+** with PySide6 *(only required if running from source rather than an installer or AppImage/DMG)*

## Installation

### Option 1 — Prebuilt releases (recommended)

Download from [GitHub Releases](https://github.com/Ah-madadi/TunnelScout/releases):

- **Windows 1-click Installer (`TunnelScout-Setup-windows-x64.exe`)** — per-user setup (no admin UAC needed), checks for Windscribe CLI and offers automatic Windscribe download if missing.
- **Windows Portable ZIP (`TunnelScout-windows-x64-portable.zip`)** — self-contained portable folder (`.portable` mode).
- **Linux (`TunnelScout-linux-x64.AppImage` / `.deb`, `arm64`)** — AppImage with native self-update or Debian/Ubuntu `.deb` package.
- **macOS (`TunnelScout-macos-arm64.dmg` / `x64.dmg`)** — ad-hoc signed `TunnelScout.app` bundle, verified with `SHA256SUMS.txt`.

### Option 2 — Package managers

- **macOS (Homebrew Tap — live):**
  ```bash
  brew install --cask Ah-madadi/tap/tunnelscout
  ```
- **Windows (Winget) & Arch Linux (AUR):** up-to-date manifests for `v2.0.13` are maintained in `packaging/winget/` and `packaging/aur/` (Winget submission PR is under review; AUR upload awaits new-account registration reopening).

### Option 3 — Run from source

```bash
git clone https://github.com/Ah-madadi/TunnelScout.git
cd TunnelScout
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
pip install -e . --no-deps
python -m tunnelscout
```

## Usage

1. Check that the badge at the bottom-left reads **Windscribe CLI ready**. If it doesn't, click it and set the path to `windscribe-cli`.
2. Under **Locations**, click **Change** (or press `Ctrl+L`). Filter by region or **Favourites only**, click **Sync with Windscribe** to import your client favourites, or search and tick servers. Nothing ticked means every server (after sidebar filters). Click **Update list** to get the newest servers from windscribe.com.
3. Under **Protocols**, turn protocols on or off, use **▲ / ▼** to set the order, and click the ports button to choose ports.
4. Press **Start** (or `Ctrl+Enter`). Results appear as they come in.
5. Star useful routes via the top hero button or right-click menu to keep them in the **★ Starred** tab. Use **Test Starred** to quickly re-verify your saved routes, or right-click selected rows to **Test selected** / **Connect**.
6. Press **Export CSV** (`Ctrl+E`) to save a CSV report, use **Share / Load** in the sidebar **Profile** header to exchange sanitized ISP presets (personal data stripped, optional `★ Starred` routes included), or use **Export / Import** in **★ Starred**.
7. Click the **`💬`** icon on the left rail / sidebar header (or **Log → Feedback**) anytime to send bug reports or suggestions straight to the maintainer without needing a GitHub account.
8. On mobile or before opening the app, check live community `48h / 7d` ISP rankings and Top Connected Servers via the **Telegram Mini-App** (**`@TunnelScoutTelemetryBot`**).

**Pressing `Stop` on a working tunnel keeps it.** If a test has already connected and is
carrying traffic, stopping the run leaves you connected to that server - the same as
`stop_on_success`, except that an explicit Stop is honoured even when the route is lossy.
A Stop while a connection is still being attempted disconnects cleanly, as before.

### Keyboard shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+Enter` / `F5` | Start |
| `Esc` | Stop after the current step |
| `Ctrl+A` | Select all rows in the active table or location picker |
| `Delete` | Unstar selected rows in the **★ Starred** tab |
| `Space` | Toggle checked state for selected rows in the location picker |
| `Ctrl+F` | Search results |
| `Ctrl+L` | Choose locations |
| `Ctrl+B` | Show or hide the setup panel |
| `Ctrl+S` | Save profile |
| `Ctrl+E` | Export CSV |

### Settings

| Setting | Default | Meaning |
|---|---|---|
| Ping host | `1.1.1.1` | Host to ping through the tunnel |
| Pings per test | `5` | Number of pings per successful connection (1–20) |
| Connect timeout | `25` s | How long to wait for a connection, in seconds (3–300) |
| Settle delay | `1` s | Pause after connecting, before pinging (0–60 s) |
| Skip already tested | Off | Keep stored results and test only what is missing |
| Shuffle cities | On | Test cities in mixed order so distant/blocked regions don't stall early results |
| Shuffle every test | Off | Randomise the whole server × protocol × port queue, not just the cities |
| Stop on first success | Off | End the run as soon as one route works, and stay connected |
| Quality check | On | Measure real HTTPS download throughput (`Mbps`) after ping |
| Minimize to tray on close | Off | Keep TunnelScout running in the system tray when closing the window |
| Auto-failover watchdog | Off | Monitor the active tunnel and step through proven backups if it drops |
| Minimize Windscribe window | On | Automatically minimize Windscribe's window during tests and connects |
| Docker workers | `1` | Local run (`1`) or parallel sweep across `2–4` Docker containers |

All of these are remembered between runs, along with your locations, protocols, favourites and
profiles, in `config.json`. **Stop** is how you end a run: if a tunnel is already up when you press
it, the tunnel is kept rather than dropped.

### Automatic recovery & logging

Windscribe's client can stop responding after an aborted connection — its status line then reads
`Connection:  Error: A required VPN process is not responding`, and no `connect`, `disconnect` or
`firewall` call changes that. When TunnelScout sees this state, **it closes and restarts your
Windscribe window** (the background service is left alone, and you stay signed in), then retries the
route it was on. It does this at most three times per run; past that it stops and tells you to restart
the client yourself.

Every attempt is written to `tunnelscout.log` in the app's data directory (`%LOCALAPPDATA%\TunnelScout` on Windows, `~/.local/share/tunnelscout` on Linux, `~/Library/Application Support/TunnelScout` on macOS, or the app folder in portable mode; rotated past 2 MB). To summarise which
`protocol:port` combinations actually carried traffic in a log, run:

```bash
python tools/route_yield.py
```

## Files

| File | Purpose |
|---|---|
| `src/tunnelscout/` | Clean modular PySide6 application (`core/`, `backends/`, `ui/`, `instance.py`) |
| `src/tunnelscout/core/i18n.py` | Translations (EN/FA/RU) and bidi-safe helpers |
| `packaging/pyinstaller/TunnelScout.spec` | Cross-platform PyInstaller `--onedir` spec |
| `packaging/windows/TunnelScout.iss` | Windows Inno Setup v2 Velvet installer |
| `packaging/linux/` & `packaging/macos/` | Linux `.deb`/AppImage & macOS `.dmg` build scripts |
| `packaging/docker/` | Optional parallel Docker probe container image & entrypoint |
| `packaging/winget/`, `packaging/homebrew/`, `packaging/aur/` | Package-manager manifests synced to the latest release |
| `docs/miniapp/` | Zero-dependency Telegram Mini-App for live ISP advisories |
| `tools/` | Developer utilities (`route_yield.py`, `watch_client_log.py`, `gen_installer_art.py`, `render_manifests.py`, `telemetry_worker/`) |
| `locations.json` | Windscribe server list used by the location picker. Click **Update list** in the app to download the latest one |
| `config.json` | Your settings, profiles and starred routes (created automatically) |
| `windscribe_results.db` | SQLite database of results (created automatically) |
| `reports/` | Exported CSV files |
| `tests/` | Automated unit & UI tests (`tests/unit`, `tests/ui`) |

## Building a standalone .exe

```bash
pip install -r requirements.txt pyinstaller
pyinstaller --noconfirm --clean packaging/pyinstaller/TunnelScout.spec
```

The standalone bundle is created in `dist\TunnelScout\TunnelScout.exe` with `locations.json` bundled automatically.

### Antivirus false positives on the unsigned binary

Release binaries are unsigned PySide6 `--onedir` PyInstaller builds. Unsigned executables can
occasionally trigger false positives in Windows Defender or SmartScreen warnings. Download
**`TunnelScout-Setup-windows-x64.exe`** or **`TunnelScout-windows-x64-portable.zip`** and verify
against the release's **`SHA256SUMS.txt`** (the in-app updater checks SHA-256 automatically). Nothing
in TunnelScout writes outside its own data directory, network calls go only through the Windscribe
CLI / official update and optional telemetry checks, and the local single-instance socket binds
exclusively to `127.0.0.1` with a random per-launch token.

If you would rather not trust a binary, build it yourself (two commands, about a minute) or run
`python -m tunnelscout` from a clone.

## When `locations.json` cannot be downloaded

**Update list** tries `api.windscribe.com` first and automatically falls back to the daily GitHub mirrors
(`raw.githubusercontent.com` and `cdn.jsdelivr.net`) when Windscribe's API is blocked. Only if all
mirrors are unreachable offline, get `locations.json` on another machine and drop it into the app's
data directory (or next to `TunnelScout.exe` in portable mode), replacing the old file. The app reads
it on start, so nothing else is needed.

## Contributing

Issues and pull requests are welcome. Fork the repository, make your change, and open a PR — or send suggestions directly from inside the app via **Log → Feedback** (or the Welcome window) without needing a GitHub account.

To work on the code:

```bash
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest -p no:pytest-qt tests/unit -q
QT_QPA_PLATFORM=offscreen python -m pytest tests/ui -q
node tools/telemetry_worker/selftest.mjs
node docs/miniapp/selftest.mjs
python tools/telemetry_worker/digest.py selftest
python tools/render_manifests.py --check
ruff check --select E4,E7,E9,F --ignore E741 src tests tools/route_yield.py tools/watch_client_log.py tools/gen_installer_art.py tools/render_manifests.py
```

Translations live in `src/tunnelscout/core/i18n.py`. Every string needs an `en`, `fa` and `ru` entry, and the `{placeholders}` must be the same in all three (a test checks this).

## Code Signing Policy

Release binaries are currently **unsigned** (always verify downloads with `SHA256SUMS.txt`). Once the project reaches broader community adoption, we plan to re-apply for free Windows code signing through the [SignPath Foundation](https://signpath.org/) (via [SignPath.io](https://about.signpath.io/)); the opt-in workflow step is already staged behind `ENABLE_SIGNPATH`. See [docs/CODE_SIGNING_POLICY.md](docs/CODE_SIGNING_POLICY.md) and the package-manager distribution guide in [docs/DISTRIBUTION_AND_SIGNING.md](docs/DISTRIBUTION_AND_SIGNING.md).

## License

Released under the **GNU Affero General Public License v3.0 or later (`AGPL-3.0-or-later`)**. See [LICENSE](LICENSE) for full license terms, [TRADEMARK.md](TRADEMARK.md) for name and logo usage rules, and [PRIVACY.md](PRIVACY.md) for our privacy policy.

## Disclaimer

TunnelScout is an independent, unofficial project. It is **not affiliated with, endorsed by, or
supported by Windscribe Limited**. "Windscribe" is a trademark of its owner. You need your own
Windscribe account, and you are responsible for following Windscribe's terms of service and the
laws where you live.
