## What this changes

<!-- One or two sentences. If it fixes a bug, say what was broken. -->

## How it was verified

<!-- Commands you ran, tests you added, or the manual steps. -->

- [ ] `python -m pytest -p no:pytest-qt tests/unit -q` passes
- [ ] `QT_QPA_PLATFORM=offscreen python -m pytest tests/ui -q` passes
- [ ] `node tools/telemetry_worker/selftest.mjs` passes
- [ ] `ruff check --select E4,E7,E9,F --ignore E741 src tests tools/route_yield.py tools/watch_client_log.py tools/gen_installer_art.py` is clean
- [ ] A test was added or updated for this change (or: not needed, and why)

## Checklist

- [ ] Any new user-visible string is in `src/tunnelscout/core/i18n.py` with `en`, `fa` and `ru` entries
- [ ] Farsi layout still reads correctly (right-to-left) with this change
- [ ] No `PySide6` imports added to `src/tunnelscout/core/`, `src/tunnelscout/backends/`, or `tests/unit/`
- [ ] No test writes to `config.json`, `locations.json` or `windscribe_results.db`
- [ ] One topic in this PR — no unrelated refactors or formatting churn
- [ ] `APP_VERSION` was not bumped
