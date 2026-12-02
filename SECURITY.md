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
writes only inside its own folder. In scope:

- Anything that makes it run a command it was not asked to run, or write outside its own directory
- Leaking credentials or account data (it does not handle your Windscribe password - the client does)
- A crafted `locations.json` or `config.json` causing code execution rather than a clean error
- Command injection through server names, profile names, or CLI paths

## Out of scope

- The Windscribe client, its CLI, or the Windscribe service. Report those to Windscribe.
- Anything requiring an attacker who already has your user account or physical access.
- Antivirus false positives on the unsigned binary (see below) - those are not a vulnerability, but
  the report is still welcome if it points at something in the code.

## About the unsigned binaries

Release binaries are unsigned `--onefile` PyInstaller executables. That shape triggers false
positives in Windows Defender and other engines, and it also means **you cannot verify a download by
signature**. If you need certainty about what you are running, build from source:

```bash
pip install -r requirements.txt pyinstaller
pyinstaller --noconsole --onefile --name TunnelScout --collect-data customtkinter main.py
```

or run `python main.py` directly from a clone. Nothing is downloaded at build time beyond the
dependencies in `requirements.txt`.

## Supported versions

Fixes land on `main` and go into the next tagged release. Only the latest release is supported.
