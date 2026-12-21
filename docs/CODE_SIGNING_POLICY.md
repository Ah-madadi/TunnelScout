# Code Signing Policy

Free code signing provided by [SignPath.io](https://about.signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).

## Project Information

- **Project:** TunnelScout (`https://github.com/Ah-madadi/TunnelScout`)
- **License:** GNU Affero General Public License v3.0 or later (`AGPL-3.0-or-later`) — pure OSI-approved open source, with no proprietary components and no commercial dual-licensing. See [LICENSE](../LICENSE).
- **Description:** Cross-platform PySide6 desktop utility that drives the user's installed official `windscribe-cli` binary to benchmark server latency, packet loss, and real HTTPS throughput.

## Team Roles

- **Committers & Authors:** [Amir Hossein Madadi (`Ah-madadi`)](https://github.com/Ah-madadi) and accepted pull-request contributors reviewed by the maintainer.
- **Reviewers:** [Amir Hossein Madadi (`Ah-madadi`)](https://github.com/Ah-madadi).
- **Approvers:** [Amir Hossein Madadi (`Ah-madadi`)](https://github.com/Ah-madadi).

## Artifact & Build Policy

- Only artifacts built exclusively from the public `Ah-madadi/TunnelScout` repository via GitHub Actions (`.github/workflows/build.yml`) are eligible for signing.
- Signed Windows artifacts:
  - `TunnelScout.exe` (application executable inside the `--onedir` bundle)
  - `TunnelScout-Setup-windows-x64.exe` (Inno Setup per-user installer)
- All release downloads are accompanied by `SHA256SUMS.txt` and verified by the in-app updater before applying updates.

## Privacy Policy

- TunnelScout does **not** transfer any information to networked systems unless initiated or opted into by the user.
- Optional diagnostics and anonymized ISP route yields (`POST /telemetry`) are strictly **opt-in**, strip local usernames, filesystem paths, server names, and IP addresses, and never run without user consent.
- Community ISP Advisory (`GET /advisory`) fetches public, k-anonymous aggregate `protocol:port` rankings only.
- Network checks performed during benchmarking operate solely through the user's locally installed `windscribe-cli` client and standard HTTPS reachability/throughput probes.
- No telemetry SDKs, advertising trackers, or hidden background services are bundled.
