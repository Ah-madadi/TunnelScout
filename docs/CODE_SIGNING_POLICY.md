# Code Signing Policy

> **Status:** Release binaries are currently **unsigned** (verify downloads with `SHA256SUMS.txt`). This policy defines our signing standards ahead of re-applying to [SignPath Foundation](https://signpath.org/) / [SignPath.io](https://about.signpath.io/) once the project meets public visibility criteria. See [DISTRIBUTION_AND_SIGNING.md](DISTRIBUTION_AND_SIGNING.md) for current status.

## Project Information

- **Project:** TunnelScout (`https://github.com/Ah-madadi/TunnelScout`)
- **License:** GNU Affero General Public License v3.0 or later (`AGPL-3.0-or-later`) — pure OSI-approved open source, with no proprietary components and no commercial dual-licensing. See [LICENSE](../LICENSE).
- **Description:** Cross-platform PySide6 desktop utility that drives the user's installed official `windscribe-cli` binary to benchmark server latency, packet loss, and real HTTPS throughput.

## Team Roles & Security

- **Committers & Authors:** [Amir Hossein Madadi (`Ah-madadi`)](https://github.com/Ah-madadi) and accepted pull-request contributors reviewed by the maintainer.
- **Reviewers:** [Amir Hossein Madadi (`Ah-madadi`)](https://github.com/Ah-madadi).
- **Approvers:** [Amir Hossein Madadi (`Ah-madadi`)](https://github.com/Ah-madadi).
- **Multi-Factor Authentication (MFA/2FA):** MFA/2FA is mandatory and enforced for all team members holding Author, Reviewer, or Approver roles on both GitHub and SignPath (enabled on `Ah-madadi`).

## Artifact & Build Policy

- Only artifacts built exclusively from the public `Ah-madadi/TunnelScout` repository via GitHub Actions (`.github/workflows/build.yml`) are eligible for signing.
- Signed Windows artifacts:
  - `TunnelScout.exe` (application executable inside the `--onedir` bundle, built with embedded Windows `VSVersionInfo` metadata matching `APP_VERSION`)
  - `TunnelScout-Setup-windows-x64.exe` (Inno Setup per-user installer)
- All release downloads are accompanied by `SHA256SUMS.txt` and verified by the in-app updater before applying updates.

## Privacy Policy

See the full public privacy policy at [PRIVACY.md](../PRIVACY.md).

- TunnelScout sends **no personal data** or Windscribe credentials automatically. On launch, it performs two **read-only, non-identifying** background requests that fail gracefully offline:
  1. Checking `https://api.github.com/repos/Ah-madadi/TunnelScout/releases/latest` for newer releases (and downloading SHA-256 verified updates only when available/initiated).
  2. Fetching public, k-anonymous aggregate `protocol:port` rankings from `GET /advisory` (never sending server names, local paths, or user identifiers).
- Optional diagnostics, error reports, feedback, and anonymized ISP route yields (`POST /telemetry`) are controlled by the `diagnostics_opt_in` setting (prompted on first setup and toggleable anytime in **Settings**), strip sensitive tokens/paths/IPs via `sanitize_report_text`, and never collect Windscribe credentials.
- Network checks performed during benchmarking operate solely through the user's locally installed `windscribe-cli` client and standard HTTPS reachability/throughput probes.
- **Third-party prerequisite (`windscribe-cli`):** TunnelScout requires the user's own installation of the official Windscribe desktop app/CLI, which is not bundled with TunnelScout and is governed by Windscribe Limited's own terms and privacy policy.
- No telemetry SDKs, advertising trackers, or hidden background services are bundled.
