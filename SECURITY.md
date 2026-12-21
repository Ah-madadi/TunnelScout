# Security Policy

## Reporting a vulnerability

Please report security issues privately, not in a public issue:

- **Email:** ah.madadi@zohomail.com
- Or use GitHub's [private vulnerability reporting](https://github.com/Ah-madadi/TunnelScout/security/advisories/new)

Include what you did, what happened, and what you expected. A proof of concept helps but is not
required. You can expect an acknowledgement within a few days; this is a volunteer project, so please
allow reasonable time before disclosing publicly.

## What is in scope

TunnelScout is a local desktop tool. It drives the official `windscribe-cli` as a subprocess and
writes only inside its own data directory (`%LOCALAPPDATA%\TunnelScout` on Windows,
`~/.local/share/tunnelscout` on Linux, `~/Library/Application Support/TunnelScout` on macOS, or the
app folder itself in `.portable` mode). In scope:

- Anything that makes it run a command it was not asked to run, or write outside its data directory
- Leaking credentials or account data (it does not handle your Windscribe password — the client does)
- A crafted `locations.json`, `config.json`, or shared preset causing code execution rather than a clean error
- Command injection through server names, profile names, or CLI paths
- Tampering bypass in the in-app updater's `SHA256SUMS.txt` verification or zip extraction

## Out of scope

- The Windscribe client, its CLI, or the Windscribe service. Report those to Windscribe.
- Anything requiring an attacker who already has your user account or physical access.
- Antivirus false positives on the unsigned binary (see below) — those are not a vulnerability, but
  the report is still welcome if it points at something in the code.

## About the unsigned binaries

Release bundles are unsigned PySide6 (Qt6) `--onedir` PyInstaller builds (packaged as an Inno Setup
installer and portable ZIP on Windows, AppImage/`.deb` on Linux, and `.dmg` on macOS). Unsigned
binaries can occasionally trigger false positives in Windows Defender or SmartScreen warnings, and
they are not Authenticode/notarisation-signed.

Every GitHub Release ships a `SHA256SUMS.txt` manifest, and the in-app updater verifies downloaded
artifacts against `SHA256SUMS.txt` before staging an update. If you need full certainty about what
you are running, build from source:

```bash
pip install -r requirements.txt pyinstaller
pyinstaller --noconfirm --clean packaging/pyinstaller/TunnelScout.spec
```

or run directly from a clone:

```bash
pip install -r requirements.txt
pip install -e . --no-deps
python -m tunnelscout
```

Nothing is downloaded at build time beyond the dependencies in `requirements.txt`.

## Supported versions

Fixes land on `main` and go into the next tagged release. Only the latest release is supported.
