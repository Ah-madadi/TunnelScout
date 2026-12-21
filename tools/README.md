# Tools & Utilities

Helper scripts and backend tooling maintained alongside TunnelScout v2.

| Path | Purpose |
|---|---|
| `route_yield.py` | Summarises per-`protocol:port` real traffic yield from `tunnelscout.log` (`python tools/route_yield.py`) |
| `watch_client_log.py` | Tails Windscribe's `client.log` & `openvpn.log` live and decodes failure signals (`python tools/watch_client_log.py`) |
| `gen_installer_art.py` | Generates HiDPI Velvet-themed Inno Setup artwork into `packaging/windows/` |
| `build_hero_flags.py` | Rebuilds smoky hero-card country backdrops in `assets/flags/` from `hero_flag_sources/` |
| `telemetry_worker/` | Cloudflare Worker + KV backend powering telemetry, feedback alerts, weekly digest, and `GET /advisory` |
