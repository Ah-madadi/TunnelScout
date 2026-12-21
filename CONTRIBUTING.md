# Contributing to TunnelScout

Thanks for taking the time to contribute. This is a small project, so the rules are short.

## Development setup

```bash
git clone https://github.com/Ah-madadi/TunnelScout.git
cd TunnelScout
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
python -m tunnelscout
```

`requirements.txt` has the GUI dependency (`PySide6`). `requirements-dev.txt` has only the test
and lint tools, so the headless CI job never needs a display (`QT_QPA_PLATFORM=offscreen`).

## Before you open a PR

```bash
python -m pytest tests/unit -q
QT_QPA_PLATFORM=offscreen python -m pytest tests/ui -q
node tools/telemetry_worker/selftest.mjs
ruff check --select E4,E7,E9,F --ignore E741 src tests
```

Both must be clean. The suite runs the real UI tests on Windows too, so run it locally on Windows if
your change touches widgets, focus, or bindings - on Linux a few UI modules skip themselves.

## House rules

**Three languages, always.** Any user-visible string goes through `src/tunnelscout/core/i18n.py` and needs `en`, `fa` and
`ru` entries. Farsi is fully right-to-left: never hardcode a label, and check that the layout still
reads correctly in Farsi before submitting. A bare English string in a widget is a bug.

**Comment the reason, not the code.** A comment that restates the line is noise. A comment that says
why the obvious approach fails is what stops the next person from "simplifying" the fix away.

**Tests come with the fix.** A bug fix gets a test that fails without it. If the bug only shows up
with a real window, use the `real_app` fixture in `tests/conftest.py` rather than a copy of the logic -
a copy proves nothing about the widget.

**Never write to the user's data.** Tests must not touch `config.json`, `windscribe_results.db` or
`locations.json`. The autouse fixture in `conftest.py` redirects those paths to a temp dir; do not
undo it for a test.

## Pull requests

- One topic per PR. A fix and a refactor in one diff is two reviews in one.
- Say what was broken and how you verified the fix, in the description.
- Keep the diff small. If it is growing, the change probably wants splitting.
- Do not bump `APP_VERSION`; releases are tagged by the maintainer.

## Reporting bugs

Open an issue with the bug report template. The log file matters most: `tunnelscout.log` next to the
app, plus the output of

```bash
python contrib/route_yield.py
```

which summarises which `protocol:port` combinations actually carried traffic.

## Security

Please do not open a public issue for a vulnerability. See [SECURITY.md](SECURITY.md).
