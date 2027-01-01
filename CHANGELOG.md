# Changelog

All notable changes to TunnelScout, newest first. Versions follow
[Semantic Versioning](https://semver.org/): a patch release fixes behaviour without changing how the
app is used, a minor release adds features, a major release changes or removes something existing
setups rely on.

## 2.0.13

### Fixed

- **Linux SSL CA bundle support across HTTPS requests.** Shared `build_ssl_context()` in
  `tunnelscout.core.network` (checking standard system CA bundles on Debian/Ubuntu, Fedora/RHEL,
  and Arch/CachyOS) and applied it to `probe_https()`, `measure_tunnel_quality()`,
  `fetch_coarse_isp_info()`, server list fetches (`locations.py`), and update checks (`updater.py`),
  in addition to telemetry.
- **Keep ping-healthy tunnels on SSL certificate errors.** `measure_tunnel_quality()` now reports
  SSL verify failures as `ssl_error: True` (`"SSL certificate error"`), and `TestRunner` no longer
  rejects a connected, ping-verified route when only the HTTPS speed probe hits a CA error (shown as
  `"SSL N/A"` / `skip` and tracked separately under `qc_err.ssl`).
- **Telemetry worker.** Added `"ssl"` to `QC_ERROR_KINDS` in `tools/telemetry_worker/worker.mjs`.

## 2.0.12

### Changed

- **Improved `Smart Probe` & `Quick Find` hit rates.**
  - Raised both `Smart Probe` (`12s` → `18s`) and `Quick Find` (`15s` → `18s`) connect timeouts so
    slower DPI handshakes (`12–17s`) succeed instead of timing out prematurely.
  - Randomized `Smart Probe` hub order within preferred European tiers (`randomize=True` in
    `pick_probe_locations()`) so users stop hammering the exact same `Frankfurt` node first.
  - Capped `Smart Probe` to the 16 high-yield advisory-boosted combos for all users (including
    first-run Free and Pro accounts) instead of running 36 tests on a single server.
  - Scoped `Quick Find` to Free locations when a Free account is already known so it covers a full
    48 diverse Free server+protocol pairs instead of half the queue.

### Fixed

- **Live protocol/port sync on the same server.** `_apply_polled_status()` now detects
  `proto_changed` (not just `srv_changed`) and `_resolve_external_route()` matches the live CLI
  protocol/port so switching e.g. `ikev2:500` → `TCP:8080` on the same server updates the UI,
  Hero card, tray, and Watchdog immediately.
- **Prevent double-launch `session` race.** Moved `SingleInstanceGuard.start()` before
  `MainWindow(...)` construction (with `try ... finally` cleanup) and raised telemetry POST timeout
  from `10s` to `20s`.
- **ISP normalization & Telegram summary formatting.** Switched `normalizeIspKey()` to word-boundary
  matching across `worker.mjs`, `advisory_core.mjs`, and `telemetry.py` (fixing `Pasargad Arian`
  substring collision with `fanava`), added `"constant company"` (Vultr) to
  `VPN_DATACENTER_PATTERNS`, removed duplicate `.txt` caption headers, formatted nested `scope` /
  `quality` / `qc_err` objects cleanly in `summarise()`, and added `digest.py active` for
  DAU/WAU/MAU reporting.

## 2.0.11

### Added

- **Round-2 non-interactive telemetry fields.** Added optional, omitted-when-empty metadata (with
  strict `950`-byte cap and `adv` preservation in Worker `metadata.d.x`):
  - `extra.upd` on `session` (`"<version>"` when newer, `"fail"` when unreachable; zero extra calls)
  - `extra.scope` (`{loc, tests}`) on `run_finished` / `quick_find`
  - `extra.last_run_orphaned: true` on the next `session` if `run_in_progress` stayed set in `config.json`
  - `extra.quality` (`{mbps, ttfb_ms}`) when `kept=true` and measured.

### Fixed

- **Accurate Free-account `Queued` log counts.** Prints the filtered Free location/test counts
  (`Queued X free locations, Y tests (filtered from ...)`) once account detection completes.
- **macOS DMG packaging resilience.** Added a 4-attempt backoff retry loop around `hdiutil create`
  in `packaging/macos/build_dmg.sh` to absorb transient `Resource busy` CI runner flakes.

## 2.0.10

### Added

- **Compact telemetry schema diagnostics.** Added optional, omitted-when-empty fields to `extra`
  (and Worker fast-path `metadata.d.x`, guarded under `950` bytes):
  - `stop_reason` (`done | user_stop | disconnect_failed | engine_hung | free_no_servers`)
  - `skipped` (disconnect-skipped route count)
  - `qc_err` (categorical quality-check counter map: `dns | timeout | http | speed_low`)
  - cached `free` on `session` events (no extra startup CLI call)
  - one-time `late_geo: true` follow-up when ISP resolves after an empty initial `session`.

### Fixed

- **Clear connected green bar even while Watchdog is active.** Dispatched `_on_watchdog_event()`
  onto the Qt UI thread and cleared `_connected_label` immediately on `manual_disconnect`
  (disarming Watchdog) as well as after 2 consecutive `explicit_disconnected` / `connection_error`
  polls while leaving Watchdog active for background failover.
- **Retry DNS failures during tunnel quality checks without rejecting healthy routes.**
  `measure_tunnel_quality()` now detects DNS lookup failures, retries once after `0.8s`, reports
  clean `"DNS lookup failed"` (`dns_error: True`), and `TestRunner` keeps ping-verified routes as
  `DNS N/A` instead of failing them on raw `<urlopen error ...>` text.
- **Filter additional CDN/VPN proxy ASNs from `/advisory` & Mini-App.** Added `fastly`,
  `cloudflare`, `g core`, `gcore`, `akamai`, `cdn77`, and `datapacket` to
  `VPN_DATACENTER_PATTERNS` in both `worker.mjs` and `docs/miniapp/advisory_core.mjs`.

## 2.0.9

### Fixed

- **Prevent stuck-disconnect runaway loops.** When `ensure_disconnected()` fails repeatedly while
  the CLI is still responsive (`engine_is_hung() == False`), `TestRunner` now tracks consecutive
  disconnect failures, escalates once to `recover_engine()` on the second consecutive failure,
  records failures accurately, and aborts cleanly with a clear message on the third consecutive
  failure instead of skipping through the entire queue.
- **Keep first healthy Smart Probe route on Free accounts & honor `Stop on first success`.**
  `start_smart_probe()` now passes `force_stop_on_success=None` instead of forcing `False`, and
  Free-account Smart Probes stop and stay connected on the first healthy route (still narrowing
  saved protocols via `_apply_probe_results(stopped=False)`) instead of running remaining combos
  and disconnecting.

### Documentation & Packaging

- **Public `PRIVACY.md` & Winget schema `1.28.0`.** Added `PRIVACY.md` documenting local storage,
  read-only checks, optional telemetry/feedback, Telegram Mini-App, and deletion steps, and
  upgraded Winget manifest generation (`tools/render_manifests.py`) from schema `1.10.0` to
  `1.28.0` with `PrivacyUrl`.
- **Refreshed `README*.md`, `CODE_SIGNING_POLICY.md`, and `DISTRIBUTION_AND_SIGNING.md`** to
  reflect `v2.0.x` features, Homebrew Tap availability, and current unsigned/SignPath status.

## 2.0.8

### Added

- **Live telemetry strip in `HeroStatusCard` during connect, sweep, and disconnect.** Uses the
  existing `HeroMetricsStrip` Velvet design with a calm neutral border to display:
  - Single connect: `Elapsed` (`Xs / Ts`) plus `Last ping` and `Last speed` when prior history
    exists (with proper Persian RTL BiDi formatting).
  - Batch sweep: 2-column `Elapsed` + `Est. left` (computed after 2 completed tests, with an
    average-time hover tooltip).
  - Disconnect: compact `Elapsed` timer.

### Fixed

- **Clean full-width 4px sweep progress track.** Replaced the bordered 3px `QProgressBar` above
  the phase pipeline with a flat 4px full-width track so test `1 / N` renders crisply in both LTR
  and RTL layouts.

## 2.0.7

### Changed

- **Faster disconnect & cleaner connect pipeline.** `WindscribeCliBackend.ensure_disconnected()`
  now skips redundant `firewall off` calls when the firewall is already off, polls `status` every
  `0.3s` instead of sleeping a blind `2.0s`, and waits cleanly while Windscribe reports
  `Disconnecting`. `connect_and_wait()` now reuses its initial `status` read, avoids a redundant
  trailing `status` call, and uses faster confirmation polling (`stable_reads=2`, `0.4s` confirm
  interval while keeping full `(checking the connection)` / `(network interference detected)`
  protection). Inter-test disconnect wait in `TestRunner` was trimmed from `2.0s` to `0.5s`.

### Fixed

- **Single `Stop` button while running.** Removed the duplicate `_btn_stop_hero` button from
  `HeroStatusCard` so only the top-bar `Stop` button appears during tests and connections (while
  keeping the `Stopping…` caption feedback inside the Hero card).

## 2.0.6

### Fixed

- **External Windscribe disconnect detection & status poll resilience.** Serialized
  `WindscribeCliBackend.probe_status_raw()` with `_cli_lock`, switched it from pipes to file-backed
  temp output with `stdin=subprocess.DEVNULL` (matching `run_cli`), and retried once on
  `Windscribe CLI is already running` collisions.
- **Instant manual-disconnect clearing & stale-poll recovery.** Added `_poll_seq` + 10s
  stale-`_poll_in_flight` recovery and `_ensure_poll_timer_active()` guards in `MainWindow`, parsed
  `Disconnecting` and `Connection: Error` in `parse_cli_status()`, and checked Windscribe's
  `client.log` for fresh `clickDisconnect()` events so disconnecting inside Windscribe clears the
  connected green bar promptly instead of leaving it stuck.

## 2.0.5

### Changed

- **Field-calibrated `QUICK_PROBE_COMBOS` & `PROBE_ORDER`.** Updated the default 16-combo quick probe
  order using real-user Iranian network telemetry (`wireguard:80`, `tcp:123`, `wireguard:123`,
  `stealth:123`, `stealth:8080`, `stealth:80`, `udp:80`), moving 0%-yield `1194` ports out of Quick
  Find and to the end of `PROBE_ORDER`.
- **Europe-first Smart Probe server selection.** `pick_probe_locations()` now prioritizes lower-latency
  European hubs (`Germany`, `United Kingdom`, `Switzerland`, `Netherlands`, `Austria`, `Turkey`,
  `France`, etc.) over alphabetical North American entries when selecting candidate probe servers.
- **Free-account Smart Probe cap & zero-hit guidance.** Smart Probe now runs `detect_free_account()`,
  filters candidates to free servers, prioritizes live ISP advisory combos, and caps Free-account
  probes to `quick_probe_combos()` (16 routes per server instead of 36). Zero-hit runs and empty
  Smart Probes now suggest Quick Find in their toast notifications (`finished_zero_try_qf` /
  updated `probe_none`).

### Fixed

- **Scoped telemetry logs & clean `session` events.** `build_telemetry_payload()` no longer re-uploads
  historical `tunnelscout.log` runs on `event="session"` pings (preventing stale/cross-ISP pollution),
  and accepts `log_start_offset` so `run_finished`, `quick_find`, and single `Connect` events only
  report lines appended during that run (falling back safely on log rotation).
- **Accurate `quick_find`, `mode`, `free`, and single-`Connect` telemetry.** Restored
  `event="quick_find"` reporting in v2, added `extra.mode` (`quick_find`, `smart_probe`, `manual`,
  `connect`) and `extra.free`, and parsed single-connect `Connecting to ... via ...` headers in
  `summarise_log_text()`.
- **Cloudflare Worker `GET /events` fast-path completeness.** Stored compact `d.x` (`ok`, `fail`,
  `kept`, `mode`, `free`) in KV metadata and returned `servers` from `meta.adv.s` in `readEvents()`
  with zero extra `KV.get()` subrequests.

## 2.0.4

### Added

- **Telegram Mini-App for live ISP advisories & Telegram-gated Top Connected Servers.** Added a
  zero-dependency Velvet/Light Mini-App (`docs/miniapp/`) packaged for Cloudflare Pages (via
  `docs/miniapp/build_dist.mjs`, completely separate from personal domains), complete with
  15-carrier normalization, `48h / 7d` smart fallback, keyboard-safe mobile viewport
  (`interactive-widget=resizes-content`), 1-tap Windscribe-searchable node copy, color-coded ping
  pills, and HMAC-SHA256 `X-Telegram-Init-Data` verification in `worker.mjs`.
- **Unified per-user `install_id`.** Added `shared_install_id_path()` and
  `get_or_create_install_id()` to `core/config.py` (stdlib-only, `0o600` on POSIX) so installed,
  portable, source, and reinstalled copies on the same OS user share one random anonymous ID
  instead of counting one person multiple times.
- **Worker client aliases support & city-to-country enrichment.** Committed KV-backed `aliases`
  display-name lookup for `POST /telemetry` Telegram notifications and added an offline
  124-city `CITY_COUNTRY` lookup map in `worker.mjs` so existing desktop clients automatically show
  country/region badges alongside server names.

### Fixed

- **Exact server node names in single-connect logs & Worker log parsing.** Updated
  `runner.py` single-connect logs to include `City — Node (Country)` and updated `worker.mjs`
  regexes + `cleanServerLabel()` to normalize em-dashes (`—`) so distinct nodes (e.g.
  `Vienna — Couch of Freud` vs `Vienna — Hofburg`) are preserved separately.
- **Balanced server ranking & refresh feedback.** Ranked `Top Connected Servers` by distinct users
  first, then a ping/repeat-success balance (`ping - (min(ok, 5) - 1) * 25`) with speed-colored
  ping pills, singular `1 user` phrasing, and synchronized loading skeletons on refresh.

## 2.0.3

### Fixed

- **System tray auto-update & silent Windows relaunch.** Added `setQuitOnLastWindowClosed(False)`
  so hiding to tray never exits early, periodic background update checks (every 4 hours, retrying
  in 15 minutes when unreachable), a tray menu update action with clickable native tray
  notifications when hidden, and silent Inno Setup relaunch via `/LAUNCHAFTERUPDATE` (also
  supporting `/RESTARTAPPLICATIONS` from `v2.0.2` installers without affecting quiet `winget`
  installs).
- **Full GitHub compare links in update release notes.** Added `format_release_markdown()` to
  `core/updater.py` so bare `.../compare/vX...vY` URLs are wrapped as explicit Markdown links
  instead of being truncated on `...` by Qt6's MD4C parser, and pointed the update dialog's
  release-page button at the release's `html_url`.
- **Persian RTL network selector layout & combo-box elision.** Removed double-mirrored QSS combo
  padding/drop-down overrides in `theme.py`, upgraded `VelvetComboBox.paintEvent()` to draw
  elided text strictly within `SC_ComboBoxEditField`, isolated network names with `ltr()`, widened
  `NetworkScopeWidget` to `AdjustToContents` (136–250 px) with full-label tooltips, and widened
  action/status columns in `ResultsView` and `StarredView`.
- **Cloudflare Worker fast-path `asn` & VPN datacenter filtering.** Stored `asn` inside compact
  `d` KV metadata so `GET /events` returns it without extra `KV.get()` calls, filtered known VPN
  datacenter ASNs (such as `datacamp limited` and `tzulo`) out of `buildAdvisorySnapshot()`, and
  bumped the advisory cache key to `advisory:snapshot:v2`.

### Changed

- **Opt-in SignPath signing step in CI.** Added a conditional `SignPath` submission step to
  `.github/workflows/build.yml` gated on `vars.ENABLE_SIGNPATH == 'true'` and documented current
  SignPath Foundation re-application status in `docs/DISTRIBUTION_AND_SIGNING.md`.

## 2.0.2

### Security

- **Fail-closed SHA-256 updater & path-hardening.** Added `download_and_verify_release_asset()`
  (fails closed if `SHA256SUMS.txt` or entry is missing/mismatched and cleans up temp staging),
  fixed sibling-prefix zip-slip check using `Path.is_relative_to()`, shell-quoted macOS DMG swap
  script paths via `shlex.quote()`, restricted `Authorization: Bearer 1234` strictly to
  `https://api.windscribe.com`, validated `ping_host` in `ParallelDockerPool`, and hardened
  `packaging/docker/probe_entrypoint.sh` against shell/expect injection.
- **Single-instance & process-matching hardening.** Switched IPC token check to
  `hmac.compare_digest()`, wrote `.instance.json` with `0o600` on POSIX, and changed non-Windows
  Windscribe detection/recovery from `pgrep -f`/`pkill -f` to exact `pgrep -x`/`pkill -x`.

### Fixed

- **Real ISP / ASN detection & VPN-poisoning prevention.** Added `fetch_isp_if_vpn_disconnected()`
  checking explicit `Disconnected` state before and after lookup, switched lookup priority to HTTPS
  `ipwho.is` before HTTP `ip-api.com`, migrated SQLite `networks` with `asn` + `PRAGMA busy_timeout=5000`,
  and localized the `"Unknown (VPN active)"` scope label (`en` / `fa` / `ru`).
- **Thread safety, Windows metadata, and installer art.** Marshaled `FeedbackDialog` background
  callbacks onto the Qt GUI thread via a signal, added guarded `_AsyncSignalHelper.close()`, fixed
  non-Windows Windscribe GUI path resolution in `recover_engine()`, embedded Windows
  `VSVersionInfo` metadata into `TunnelScout.exe`, and refreshed the installer banner footer to
  `AGPL-3.0-or-later`.
- **Worker Free-plan `GET /events` & `asn` support.** Added compact digest metadata (`d`) and
  `connected` route counts to `worker.mjs` keeping `GET /events` under Cloudflare's 50-subrequest
  cap (`EVENTS_MAX_GETS=40`), accepted and stored sanitized `asn`, and removed hardcoded local
  paths from `digest.py`.

## 2.0.1

### Changed

- **Smaller cross-platform release bundles (-27.5% total across all 8 release assets).** Switched to
  `PySide6-Essentials`, bundled only OS-relevant icons (`tunnelscout.icns` macOS-only, `.ico`
  Windows-only), pruned unused Qt6 frameworks/plugins/headers (macOS and Linux/Windows naming),
  thinned macOS `universal2` binaries with `lipo -thin` + ad-hoc re-signing + `ULMO` (LZMA) DMG
  compression, stripped Linux `.so` debug symbols with `dpkg-deb -Zxz -z9`, and used `7z -mx=9` for
  the Windows portable ZIP.
- **License transition to `AGPL-3.0-or-later` + trademark policy.** Replaced MIT with pure GNU
  Affero General Public License v3.0 (OSI-approved & SignPath Foundation eligible) and added
  [TRADEMARK.md](TRADEMARK.md) protecting the TunnelScout name and icons under Section 7(e).

### Added

- **Hardened `GET /advisory` Cloudflare Worker.** Compact KV `metadata.adv` fast-path keeps
  rebuilds within Cloudflare Free-plan subrequest limits (0 per-event `KV.get()` calls, capped legacy
  fallback at 35), prevents per-client double-counting, adds CORS/`OPTIONS` and optional
  `?isp=&window=` filtering, and aligns Iranian ISP aliases (`mci`, `mokhaberat`, `shatel_mobile`,
  etc.) across `worker.mjs` and `src/tunnelscout/core/telemetry.py`.
- **Distribution manifests & SignPath Foundation policy.** Added `tools/render_manifests.py`,
  manifests for **Winget** (Schema 1.10.0), **Homebrew Cask**, and **AUR (`tunnelscout-bin`)**,
  [docs/CODE_SIGNING_POLICY.md](docs/CODE_SIGNING_POLICY.md), and
  [docs/DISTRIBUTION_AND_SIGNING.md](docs/DISTRIBUTION_AND_SIGNING.md).

## 2.0.0

### Changed

- **Complete PySide6 (Qt6) ground-up rewrite (`src/tunnelscout/`).** Removed CustomTkinter/Tkinter
  and separated the codebase cleanly into `core/`, `backends/` (`VpnBackend` abstraction with
  `WindscribeCliBackend` + `ParallelDockerPool`), and `ui/` (Model/View tables, QSS theme engine,
  native `QSystemTrayIcon`, and `RunnerSignalBridge`).
- **Native Arabic/Persian shaping, full RTL tables & live switching.** Qt6 + HarfBuzz renders
  `Vazirmatn` natively across Windows, Linux, and macOS without `vis()` hacks; `StatusDotDelegate`
  places health dots on the right in RTL; all 7 themes (**Velvet** default) and all 3 languages
  (**EN / FA / RU**) switch live in-place without restarting.
- **License transition to pure MIT.** Clean v2.0 rewrite licensed under the standard MIT License
  attributed to Amir Hossein Madadi.
- **Dual-mode data directory.** Uses OS standard data directories (`%LOCALAPPDATA%\TunnelScout`,
  `~/.local/share/TunnelScout`, `~/Library/Application Support/TunnelScout`) for system installs
  with automatic v1.8 import, while keeping portable mode when `.portable` or adjacent
  `config.json` is present.

### Added

- **Zero-permission, zero-CMD physical network identification.** Uses Win32 `iphlpapi.dll`
  (`GetIpForwardTable` + `GetIfEntry` + `SendARP`) on Windows and `/proc/net/*` + `/sys/class/net`
  on Linux (filtering out virtual VPN adapters) to identify physical networks without Location
  Permissions or console popups, backed by a `networks` SQLite table with user-friendly renaming and
  a **Network Scope** selector (`All networks` vs `This network`).
- **Dynamic Community ISP Protocol+Port Advisory (48h & 7d).** Added anonymized `GET /advisory`
  aggregation to `tools/telemetry_worker/worker.mjs` with k-anonymity thresholds (`tried >= 5`,
  `unique_clients >= 2`), Wilson-score ranking, and strict `ISP + proto:port` whitelisting (never
  exposing server names or IPs). Integrated `IspAdvisoryClient` with SQLite caching, Insights card
  with `48h / 7d` toggle, one-click priority apply, and Quick Find boosting.
- **Modern cross-platform packaging & SHA-256 verified auto-updater.** Added Windows Inno Setup
  (`--onedir`), Windows Portable ZIP, Linux **AppImage** & **`.deb`**, and macOS **`.dmg`**, with
  `SHA256SUMS.txt` checksum verification in `core/updater.py`.
- **Qt6 Accessibility & Reduced Motion.** Native `QAccessible` roles, `accessibleName`/`Description`,
  OS High Contrast auto-detection on first run, and **Reduce animations** toggle.

## 1.8.2

### Fixed

- **Self-update across Linux and macOS frozen builds.** `updater.can_self_update()` now enables
  in-app binary replacement on writable Linux and macOS installations (not only Windows) via
  `updater.apply_posix_update()`, with clean executable permissions (`0o755`), atomic
  `os.replace()`, and sanitized PyInstaller child environment relaunch.
- **Linux X11 right-click row menu safety.** Deferred tree context menus in `Results`, `Best routes`,
  `★ Starred`, and `Choose locations` to `<ButtonRelease-3>` with a small `+6 px` cursor offset on
  Linux so right-clicking to star one or multiple routes never accidentally fires item 0
  (`Connect`) on button release.
- **Safe search on routeless starred servers.** `views.search_haystack()` safely handles starred
  entries without an initial `status`, `proto`, or `port`.

### Added

- **Search bar in `★ Starred`.** Filters saved routes live by city, server, country, protocol:port,
  or status; `Ctrl+F` focuses the active view's search bar cleanly when already on `★ Starred`.

## 1.8.1

### Added

- **Shareable sanitized presets (`Share` / `Load` in the sidebar Profile header).** Lets users
  and communities share ISP/operator presets (protocol order, ports, selected servers, timing,
  scan options, and optionally `★ Starred` routes) as JSON files while automatically stripping
  personal data (`client_favourites`, `cli_path`, `client_id`, `minimize_to_tray`, and
  `diagnostics_opt_in`). Cross-format smart loading handles both preset bundles and
  `starred-routes.json` lists gracefully in either loader, deduplicates conflicting names, and
  applies the preset immediately.
- **Transparent Windscribe referral link & eye-catching CTA card.** Shown when Windscribe
  CLI is missing, as a prominent accent card on Slide 3 of the Welcome dialog, and under
  Requirements in all three READMEs.
- **In-app direct Feedback dialog (`Feedback` in Log tab & `Share ideas` in Welcome).** Sends
  suggestions or bug reports straight to the maintainer on Telegram via the Cloudflare worker
  without requiring a GitHub account, alongside a quick GitHub Issues link.
- **Windows Inno Setup installer (`installer/TunnelScout.iss`) & Linux desktop polish.** Adds a
  per-user modern Windows setup wizard checking for Windscribe CLI, sets `WM_CLASS=TunnelScout`
  and bundles `TunnelScout.desktop` + icon on Linux, and binds X11 `<Button-4>` / `<Button-5>`
  sidebar mouse-wheel scrolling on Linux.
- **Integer ping rounding & telemetry reliability.** Rounds ping values to whole integers across
  `★ Starred` and clipboard exports as well as `Results`/`Best routes`; logs telemetry errors,
  adds Linux CA cert fallback, and retries pending session telemetry after VPN connects.
- **Table of Contents** added to `README.md`, `README.fa.md`, and `README.ru.md`.
- **Portable Windows build & `SHA256SUMS.txt` release artifacts.** `.github/workflows/build.yml`
  now packages a `--onedir` `TunnelScout-windows-x64-portable.zip` alongside the single-file build
  for faster cold start and fewer antivirus false positives, plus `SHA256SUMS.txt` checksums for
  every release archive.

## 1.8.0

### Added

- **Seven curated themes with Velvet as default, switched live without restarting.** The sidebar
  replaces the old `High contrast` switch with a `Theme` menu featuring dual-tone colour swatches:
  Velvet (default), Dark, Light, Ocean, Emerald, Rose, and High contrast. Switching theme or
  language rebuilds the window atomically in-place via Win32 redraw locking and DWM titlebar tinting.
- **Frameless onboarding wizard & 30-second interactive tour.** First-run setup opens a centered
  modal with a dimmed backdrop, live Windscribe CLI readiness check, inline `EN / فا / RU` language
  switcher, opt-in stripped session telemetry (with anonymous `client_id`, pre-VPN country/city/ISP,
  and local path redaction), and an anchored 3-step live UI tour.
- **Modernized `Choose locations` server picker.** Displays bundled country flag badges, crisp
  `◉ / ◐ / ○` selection marks, alternating server row tinting, custom chevron indicators, and an
  `Expand all / Collapse all` toggle.
- **Adaptive inline toolbars on all four main tabs.** Results, Best routes, ★ Starred, and Log
  toolbars sit inline beside the view switcher on wide windows and wrap cleanly to row 1 on
  narrow viewports so action buttons never clip.
- **New champagne-gold Velvet (`v2`) icon set.** Updated `assets/icons/*` (`png`, multi-size
  `ico`, and `icns`) with transparent antialiased squircle corners.
- **One-time `defaults_version: 2` upgrade migration.** Auto-updating installs cleanly adopt
  `Velvet` (unless High contrast was enabled) and the 1.8 general-use defaults once while keeping
  saved profiles, starred routes, selected servers, timing values, and any subsequent choices intact.

### Changed

- **The hero flags keep their real proportions.** They are fitted cleanly inside the Hero canvas with
  leftover width transparent and bright washes softened so route names stay legible.
- **The connected hero & `What works here` tips are smarter.** Connected routes glow softly in the
  active theme, and protocol tips only warn about genuinely dead (`0%`) protocols instead of flagging
  the best working routes on filtered networks.
- **Consistent speed-aware Smart Rank & Watchdog fallback.** `diagnostics`, `views`, `db`, and
  `watchdog` agree on throughput tiers (`≥ 0.5 Mbps` healthy, untested next, `< 0.5 Mbps` throttled
  slow tier) so slow zombie tunnels never outrank healthy cross-region routes; Watchdog checks live
  HTTPS traffic (`min(3.0s, timeout)`), and manual connects minimize the Windscribe window too.

### Fixed

- **Watchdog failover loop resilience.** A failed Watchdog reconnect now steps forward through
  remaining candidates instead of disarming the watchdog mid-outage, while manual disconnects still
  disarm immediately.
- **Best routes dot & auto-best ranking alignment.** Kept degraded (`16–35%` loss) fast routes ahead
  of untested and crawling (`< 0.5 Mbps`) rows so yellow dots never land inside red rows, required
  `≥ 1.0 Mbps` and `≤ 15%` loss for green Best-route dots, and unified `Best routes`, `Results`,
  `★ Starred`, `Connect Best`, and `Switch faster` on one latency/loss/throughput Smart Rank.
- **Header, Starred toolbar, and pre-VPN telemetry edge cases.** Fixed `Ready to test` badge overlap,
  prevented pre-VPN ISP probing while already connected, and guarded delayed focus timers on closed
  dialogs.
- **`fetch_extras` ordering.** Database queries order by `id`, so refreshed tests always show the
  newest status and failure reason.

## 1.7.8

### Fixed

- **A row finished in the session said `never`, and after a restart said the time.** The result
  was written without its timestamp; the date was only filled in when the app reloaded the table
  from the database. `add_result_row` now stamps the row as soon as it is added, so Results and
  Starred show the time live.
- **Locked switches looked live.** Disabling a CTkSwitch greys its knob but keeps the accent
  track and leaves its caption at full brightness, so a frozen option looked exactly like one
  you could still flip. The lock now takes the accent away and dims the caption, and hands both
  back when the run ends.
- **The Results table listed a route once per connection.** Rows are stored per network, so a
  server tested on three connections filled three rows. The table now lists each route once, the
  newest test of it.
- **The hero flag read as a pasted rectangle.** With the flag whole again the box showed its own
  edges: a hard 360x114 panel behind the route name. The backdrop is now flattened and dimmed
  the way the Windscribe header is, and every edge - both sides, top and bottom - eases to
  zero alpha, so it sits in the card instead of on it. Symmetric on purpose: the RTL layout
  anchors the same image from the other side. The recipe is `tools/build_hero_flags.py`, with
  the peak alpha and the two fade widths as constants, so the look can be tuned and rebuilt
  rather than hand-edited.
- **Most wide country flags were missing their lower half.** The bundled backdrop PNGs held two
  bands instead of the flag - Russia and Thailand were the ones you noticed - and Iran had no
  file at all. All 73 are regenerated from one source with the fade-in and fade-out the hero
  expects, so they sit in the card instead of on top of it.

### Removed

- **This network is gone, in both tabs and in the sidebar.** It never earned its keep: it needed
  a fingerprint that was hard to get right, it flashed a console window while probing, it wanted
  a column in Results, and the list it filtered was one row per route anyway. `Skip already
  tested` is per route again, like every other verdict.

### Changed

- **Rows still remember the connection that produced them**, so a later version can bring the
  idea back without re-testing everything; nothing reads or filters on it now.

## 1.7.7

### Fixed

- **Frozen options looked clickable.** Disabling a CTkSwitch greys its track but leaves the label
  at full brightness. The lock now dims the label and the port buttons with it, and hands the
  original colours back when the run ends.

### Changed

- In **Best routes**, Switch faster now sits beside the per-country switch and This network
  moved to the right edge, so the network control is in the same place in both tabs.

## 1.7.6

### Fixed

- **Results are kept per network, not overwritten.** The table held one row per route, so
  testing the same route on another connection replaced the previous result - including its
  fingerprint - and `This network` then showed nothing for it. The unique key now includes the
  network: one row per route per connection, and an existing database is rebuilt once on open
  with a copy kept beside it. `Skip already tested` is scoped the same way, so changing ISP no
  longer makes every route look tested.
- **Options are frozen while a run is going.** Every option is a snapshot taken at Start, so
  flipping Quality check mid-sweep changed the picture and nothing else - the phase bar even
  redrew five slots into four. The scope and option controls are disabled until the run ends;
  minimize-to-tray and the watchdog stay live, because they act immediately.

### Added

- **Tested column in Results**, sortable like the one in Starred, so a row carries when it was
  last checked once results from more than one network share the table.
- **This network in Best routes.** The filter was only reachable from Results while it also
  shortens the Best routes list; both tabs now show the same control and the same state.

## 1.7.5

### Fixed

- **A Free account's run no longer hides the routes it dropped.** Once one paid server proved
  the account cannot use them, the rest were skipped with a bare `continue`: the step counter
  jumped by two, a 48-test batch finished having attempted about 24, and no line accounted for
  the difference. Each skipped batch now reports how many servers it passed over.

## 1.7.4

Undoes the damage in 1.7.3: the app could not read its own status or connect to anything.

### Fixed

- **The worker never created the lock its CLI runner takes.** `run_cli` wrapped itself in
  `self._cli_lock`, but the line that was supposed to create it in `__init__` never landed, so
  every call raised `AttributeError` and was swallowed as an empty result. That is why the
  sidebar read `Status unavailable` and why no route could be tested or connected: the CLI was
  never actually run.

### Tests

- The 1.7.3 tests built the worker with `__new__` and set the lock by hand, so they passed while
  the real object was broken. There is now a test that constructs the worker and runs a command
  through it; it fails if `__init__` stops creating the lock.

## 1.7.3

Three defects found by reading the code, plus the duplication that let one of them hide.

### Fixed

- **Two Windscribe CLI calls at once corrupted each other.** The worker keeps one output file,
  and the firewall, rotate-IP and favourites paths each call it from their own thread, so a
  firewall toggle fired during an IP rotation parsed the rotation's text and could report the
  wrong state. `run_cli` now serializes itself.
- **Closing the window during a run tore the worker down before asking.** `cleanup()` drops the
  CLI output file and force-removes the run's Docker containers, and it ran before the "quit?"
  question: answering No left a live run with no pool.
- **In the packaged build every error went nowhere.** `--noconsole` has no streams, so the
  import-time guard pointed them at `os.devnull` and everything reported through `print()`
  disappeared - the UI queue's errors, config load/save/backup failures, and Tk's own callback
  tracebacks. They now go to `tunnelscout.log`.

### Changed

- **One status parser.** `is_connected_output` and `connected_server` re-implemented a rule the
  diagnostics parser already owned. Collapsing them fixed two things: a `Status:` line (printed
  by some client builds instead of `Connection:`) was not recognised, and a later `Disconnected`
  line never cleared the flag - the last connection line now decides.
- `App.starred_sort_key` repeated the views branch table and now delegates; `widgets.SCALE` was
  a second copy of a value main owns and nothing read it.

## 1.7.2

Fixes found while watching the `What works here` panel and starting runs on a fresh profile.

### Fixed

- **`What works here` bar colours and success rate.** `Bar._fill` now carries the tier colour, so
  the bar and the percentage beside it agree again. Thresholds are `>= 35%` green, `>= 10%` amber,
  below that red - the previous cut-offs painted working protocols red.
- **`Start` refused to run with `Skip already tested` off.** `ask_yes_no` reached for
  `messagebox` through the widget helper, but the name was never imported on `main`, so the call
  raised before the run could begin. Imported it alongside `filedialog`.
- **`Quality check` was read once, not live.** `Quick Find` now reads the toggle at click time
  instead of trusting the saved config, and the `Speed` column is hidden from the header while
  the option is off, so the table stops advertising a column that will stay empty.
- **Hero connection state flickered off.** Brief `reconnecting` and unreadable `spdlog` lines no
  longer count as a dropped tunnel, and the network fingerprint probes the physical gateway
  (falling back to `1.1.1.1`) so an active VPN route cannot replace the local address and split
  `This network` into pieces.

## 1.7.1

Quality-of-life fixes from live testing plus foundational system-tray and multi-container core.

### Fixed

- **Best routes health dots & ping scale.** Tuned ping thresholds (`< 250 ms` green, `< 450 ms` amber)
  so healthy working VPN routes no longer look broken with red circles.
- **Startup connection pill.** Opening TunnelScout while Windscribe is already connected now shows
  the green `Connected` pill with the active server and protocol in the top bar.
- **Quality check wiring & Speed visibility.** Fixed `start_job` reading the `Quality check` toggle,
  allowed speed checks without requiring `Stop on first success`, and added live `Speed` columns to
  `Results`, `Best routes`, `Starred`, and the Best route hero card.
- **Starred tab polish.** Added status dots, dimmed failed (`Timed out`) rows, widened the `Route`
  column so longer protocol ports stay unclipped, and aligned toolbar heights.
- **Removed passive AmneziaWG UI clutter.** Dropped the read-only button/modal from the sidebar and
  recorded any active AmneziaWG preset cleanly inside the diagnostic support report instead.

### Added (Core Foundations)

- **Native Windows system tray (`tray.py`)** and **"Minimize to tray on close"** option.
- **Parallel Docker worker core (`docker_pool.py`, `docker/`)** wired into `worker.py` with automatic
  sequential fallback when Docker is unavailable.
- **Auto-failover watchdog & network ranking (`watchdog.py`, `db.fetch_best_for_network`)** for the
  upcoming `1.8` / `1.9` releases.

## 1.7.0

The Windscribe client grew controls, and the app now uses them instead of guessing.

### Added

- **AmneziaWG preset viewer.** A link in the Protocols header lists the anti-censorship presets the
  installed client offers, read from the CLI. The tip about enabling Protocol Tweaks in Windscribe
  Preferences is in the window, because the presets do nothing until that switch is on.
- **Firewall toggle.** A pill showing Firewall On/Off that flips the Windscribe firewall, read from
  the client rather than remembered: a state this app cannot see is a state it must not claim.
- **Rotate IP.** Enabled only while connected, because rotating an IP on a dead tunnel is a no-op
  that looks like a success.
- **VPN IP and data usage readout** in the sidebar, refreshed when the connection changes.
- **Quality check** option: after a tunnel works, measure HTTPS speed and keep only the routes that
  are actually fast.
- **Per-network Quick Find ranking** and an **HTTPS speed/quality gate** in the backend.

### Changed

- Every Windscribe CLI call runs on a worker thread and paints its result through the UI queue. The
  status read happens once at startup, delayed past the first paint, and again whenever the
  connection changes. Reading it inline is what froze the window on a cold engine.

## 1.6.3

Fixes the missing sidebar logo caused by PhotoImage garbage collection.

### Fixed

- **Sidebar logo visibility:** `build_sidebar` and `build_rail` both call `draw_logo()`,
  which previously overwrote `self._logo_photo` and allowed Python to garbage-collect the
  expanded sidebar's `PhotoImage`. Each logo widget now retains its own reference.

## 1.6.2

Automatically closes duplicate TunnelScout windows before applying an update.

### Fixed

- **Automatic duplicate-instance shutdown during updates:** When clicking *Restart to
  Update*, any other open `TunnelScout.exe` running from the same folder is closed
  cleanly first (`WM_CLOSE` with force-kill fallback) before launching the swap script,
  instead of letting a forgotten background window silently block the `.exe` replacement.

## 1.6.1

Fixes Windows Explorer small-icon fallback, sharpens the sidebar logo, and surfaces swap locks.

### Fixed

- **Windows `.ico` compatibility for Explorer `16×16` Details view:** Small icon entries
  (`16×16` through `64×64`) are now stored as standard uncompressed 32-bit BMP/DIB bitmaps
  with `planes=1` (keeping PNG compression for `128×128` and `256×256`), preventing Windows
  Explorer from falling back to the generic executable icon.
- **Sharp anti-aliased sidebar brand logo:** Replaced the low-res `tk.Canvas` drawing with
  pre-rendered DPI-matched RGBA PNG assets (`logo_34/44/52/68.png`).
- **Visible update-lock feedback:** If the Windows updater cannot overwrite a locked
  executable after 15 tries (such as when a second TunnelScout window is still open), the
  relaunch now displays a clear warning toast instead of silently staying on the old build.

## 1.6.0

First step of the TunnelScout rebrand paired with lower CPU/UI overhead during long runs.

### Added

- **Custom Portal & Scout app icon** bundled across PNG, ICO, and ICNS (`assets/icons/`), applied
  to the window titlebar, Windows taskbar, packaged binaries, and mirrored in the sidebar brand mark.
- **Cross-platform `--smoke-test` flag** wired into release builds so Windows, Linux, and macOS
  binaries boot cleanly into an isolated temporary directory before packaging.

### Changed

- **Only the visible table is redrawn.** A finished route used to rebuild all three Treeviews -
  Results, Best routes and Starred - every time. Hidden tabs are now marked stale and rendered on
  demand when switched to.
- **The protocol insight rows update in place.** Rows in "What works here" are created once per
  protocol and update text, colour, and bar width in place instead of recreating widgets each tick.

### Fixed

- Clicking a Starred action or toggling Best-per-country still redraws the active table immediately.

## 1.5.6

Moves the update pill right under the logo/version in the sidebar and matches the app palette.

### Changed

- **Update pill under the sidebar logo:** Instead of sitting at the top-right in purple, the update
  pill now appears directly beneath the logo and version label in the sidebar header and uses the
  theme's primary accent palette (`#7CC4FF` / `#0B0D10`, AAA contrast).

## 1.5.5

A maintenance release: it exists so the in-app updater has somewhere to go, and carries the
`1.5.4` fixes to anyone still on an older build.

### Changed

- No behavioural change. Version bump so a build can tell itself apart from `1.5.4`, which is the
  one thing an updater cannot work without.

## 1.5.4

Fixes a startup crash and a theme that did nothing, both from the same misidentification.

### Fixed

- **`AttributeError: module '__main__' has no attribute 'CHIP'` on launch.** Started as a script or
  as the frozen exe, the app's own module is `__main__`, not `main` - and the widgets read the
  palette through a handle that pointed at `main`. The two chips were simply absent, so building the
  sidebar raised before the window appeared.
- **High contrast did nothing in a built exe.** `apply_theme` wrote the new palette to the module
  named `main` only, so under the exe it recoloured a namespace nothing reads. It now writes to
  every namespace that has the palette: `theme.host` (the entrypoint, whatever it is called) and
  `main` for the tests.
- `CHIP` and `CHIP_TEXT` are imported again, so `main.CHIP` exists for anything reading it directly.

## 1.5.3

Three small corrections to the update pill.

### Fixed

- **Clicking the pill while it says "Downloading..." re-started the download.** The pill carried the
  retry state throughout, so one click could duplicate 14 MB of traffic. While a download is in
  flight the click is now inert - the pill already says what is happening.
- The Farsi "Update {v}" label began with a stray right-to-left mark and ended with a trailing
  arrow, unlike its "Restart to Update" sibling. Both now lead with the arrow.

## 1.5.2

The update stops asking and starts working.

### Added

- **An update pill in the top-right corner.** It only exists while there is something to do, so it
  costs no space for the 99% of runs where there is not, and it cannot collide with the header -
  it sits in its own strip above it. While a release downloads it says so; once staged it reads
  "Restart to Update" and that click is the only one the user has to make; if a source run finds
  one it offers the release page instead of downloading a binary it cannot swap.
- The download now starts by itself. The decision point is the restart, not the byte count, and an
  automatic staging needs no click - nor a toast, which would interrupt a test run to announce
  itself.
- `UPDATE_BG` / `UPDATE_HOVER` / `UPDATE_TEXT` in both palettes: indigo on the dark theme (4.7:1),
  and on the high-contrast palette the accent blue with black text (10.8:1).

### Fixed

- A download that fails quietly leaves a retryable pill rather than an unsolicited error toast. A
  user who clicked still gets told why.

## 1.5.1

Makes the updater's download survivable on a busy machine, and moves the UI chrome out of main.py.

### Fixed

- **The update download no longer holds the whole archive in memory.** It streams in 64 KB chunks and
  aborts the moment the size stops looking like ours, instead of reading 14 MB into RAM first and
  checking afterwards. A failed or oversized download removes its own `.part` file.
- **A half-finished update no longer stays on disk for ever.** An interrupted update left a staged
  `.new` binary and a `tunnelscout_update_*.cmd` in the temp folder; both are cleared at startup,
  for PIDs that are no longer running. Only these two: config.json, windscribe_results.db,
  tunnelscout.log and locations.json are never candidates.

### Changed

- The window chrome - layout mirrors, `frame`/`label`/`card`/buttons, the text hooks and the dialog
  placement - moved to `widgets.py`, with main.py re-exporting every name. The two defaults that
  used to resolve at import (`label(color=TEXT)`, `caps(color=MUTED)`) now resolve when the widget
  is built, which is what lets the high-contrast palette reach them at all.

## 1.5.0

Adds an in-app updater, and fixes three things that had been quietly wrong.

### Added

- **Updates without leaving the app.** The version in the sidebar is now a button: it checks
  GitHub, and when there is a newer release it offers to download it in the background and then
  restart into it. The check also runs silently a few seconds after launch and - this is the part
  that matters on a filtered network - once more after the first successful connection, because
  api.github.com is usually unreachable until a tunnel is up. A failed quiet check shows nothing;
  a failed manual check says so.
- The archive is verified before it is trusted: it must be a readable zip, and every member must
  stay inside the archive. The swap itself happens in a detached script after the app has exited,
  because Windows will not let a running executable be replaced.

### Fixed

- **The `Connected` pill could stay up for hours after the tunnel died.** It was set once and
  believed for ever, so a tunnel killed by the client or a laptop sleep still read as connected.
  It is now re-checked against the client every ~15 s while nothing else is running.
- **`Stop` during a single `Connect` recorded a `FAILURE`.** Nothing was tested - the user left -
  but the run wrote a red row and an error toast. It now logs that the test was not recorded and
  disconnects cleanly, which is what actually happened.
- **A quiet server-list refresh left the key set stale.** The list was swapped but `all_keys`, the
  selection and the scope count still described the old one, so a server the download had just
  added could not be ticked until the next restart.

### Changed

- The colour palettes and `apply_theme` moved to `theme.py`. `main.BG` and the rest stay live -
  `apply_theme` writes to both namespaces - so nothing that reads the palette had to change.

## 1.4.0

Splits the file into three modules, makes the Start button tell the truth, and closes two of the
accessibility gaps the project had written down.

### Added

- **High contrast theme**, next to the language switch: a black background with a bright foreground
  where body and secondary text clear WCAG AAA. It is saved with your settings and applied by
  relaunching, so it cannot interrupt a run in progress.
- **Tooltips appear on keyboard focus**, not only on hover, and Escape or leaving the control
  dismisses them. A hint nobody can reach with a keyboard is not a hint.
- `DatabaseManager.tested_route_keys()` returns every route that already has a verdict in one query.

### Changed

- **The Start button now says how many tests it will actually run.** With "Skip already tested" on,
  it used to promise the whole scope (7,128) and then do 40 - the switch looked broken from the
  outside. It now uses the same rule the run does, and toggling the switch updates it immediately.
- `main.py` is split into `worker.py` (the test loop) and `widgets.py` (the phase bar, the hover
  hint, the location picker), roughly halving the file. Both read main's globals through `host`,
  so the existing tests - and the high-contrast palette - keep working unchanged.
## 1.3.0

Adds a history-guided Quick Find, a one-click connect to the best starred route, and splits the
file-plumbing classes out of `main.py`.

### Added

- **Quick Find starts from what has worked before.** Routes that carried traffic in earlier runs,
  plus starred routes, are tried first - country-diverse, best-first - and the diagonal sweep of
  the whole server list fills the rest of the budget. Servers that no longer exist in the current
  list are skipped, and `is_free` is read from that list, so a Free account still filters out any
  paid entries that history might contain. History only reorders the attempts; it never changes
  your protocol settings.
- **Connect Best** in the ★ Starred tab: connect straight to the best starred route instead of
  testing the list. Proven routes lead, untested ones follow as fallbacks, and the first healthy
  tunnel is kept.

### Changed

- `ConfigManager`, `LocationManager` and `PingRunner` now live in `network.py`. `main.py` keeps
  thin subclasses bound to its own paths, so `main.LOCATIONS_FILE`, `main.CONFIG_FILE` and the
  ping helpers behave exactly as before - including for the tests that redirect them.

### Fixed

- The word "Shuffle every test" switch, a CLI timeout that could hang on a cold start, and a
  temp-file leak are all in 1.2.1; this release also removes the worker's CLI output file on close.
- Two test modules patched `LocationManager.load_locations` directly and never restored it,
  leaking a fake server list into later tests.
## 1.2.1

Fixes a cold-start hang, a Stop button that could not respond, and a switch that forgot itself.

### Fixed

- **Connecting could hang for ever on a cold start, stuck in "Disconnecting".** The CLI runner
  captured output through a pipe, and a process the CLI starts (the Windscribe GUI) inherits that
  pipe and holds it open. The runner then waits for the pipe to close rather than for the command to
  finish, so `timeout` had no effect and the worker thread blocked inside a call that could not
  return. Output now goes to a file, which has no such coupling. On the first cold start after the
  change the disconnect step completed in 5 seconds.
- **Stop did nothing while that call was blocked.** Since the thread was stuck inside a call that
  never returned, pressing Stop could not be noticed. Stop is now checked between CLI calls rather
  than after a group of them, and `ensure_disconnected` gives up after three short attempts instead
  of five long ones — about a minute in the worst case, down from over eight.
- **"Shuffle every test" turned itself off on every restart.** The switch was drawn and restored,
  but its value was never written when the app saved its settings, so closing the app dropped it
  while every other switch remembered itself. Saving and restoring now share one list of switches,
  so a control cannot be half-wired again.

### Added

- The disconnect step now records what it did — each attempt with a timestamp, and which of the
  three reasons ended it (Stop pressed, the client stopped answering, or still connected). A stuck
  run can now be read from the log instead of guessed at.
- `tests/test_cli_timeout.py` and `tests/test_settings_round_trip.py` cover both fixes. The timeout
  test reproduces the inherited-pipe case specifically; it hangs the previous implementation for its
  full 20-second join window and passes in 0.3 seconds with the fix.

## 1.2.0

Adds Quick Find, automatic Free/Pro handling, and a bundled Persian font.

### Added

- **Quick Find** — one click tests server and protocol together, walking country-diverse servers
  across all six protocol families, and stops on the first tunnel that actually works. It searches
  the whole server pool regardless of the sidebar's picked locations, so it always answers "is there
  any way out of this network".
- Automatic Free vs Pro account detection, so a free account is not spent on paid-only servers.
- Vazirmatn is bundled and registered privately for the process, so Persian text renders in the app's
  own font without installing anything system-wide.
- `Stop` keeps a working tunnel: stopping after a successful test leaves the connection up instead of
  dropping it.

### Fixed

- Quick Find no longer leaves the user's protocol settings rewritten after a run.
- The Starred tab lays itself out once instead of twice, and its scrollbar sits on the correct edge
  in Persian.
- A tunnel that drops most packets is refused rather than kept as a success.

## 1.1.0

Adds Smart Probe and turns the log into a source of diagnosis.

### Added

- **Smart Probe** — a quick pass over protocol families to find which ones survive on the current
  network, then a narrowed sweep of only those.
- Failure diagnosis from the Windscribe client log, restricted to the tunnel's own modules so
  background noise cannot invent a reason.
- `Best per country` view, and a Support report the user can attach to a bug report.
- Route ranking by measured health.

### Fixed

- The server list refreshes daily without ever being downgraded by a slower mirror.
- Single-port protocols are no longer dropped from the plan.
- The server list can be fetched past a network that blocks the primary source.

## 1.0.0

First release under the TunnelScout name.

### Added

- Battery of tunnel tests across servers, protocols and ports, with ping, packet loss, and
  connection time recorded per route.
- Results table with sorting, filtering and starred routes.
- Persian, English and Russian interfaces, with full right-to-left layout.
- Single `Connect` that runs through the same phases as a batch test, and reports why it failed.
- Scoped runs: test only the locations, favourites or starred routes you pick.
