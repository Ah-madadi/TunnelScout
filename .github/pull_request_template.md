## What this changes

<!-- One or two sentences. If it fixes a bug, say what was broken. -->

## How it was verified

<!-- Commands you ran, tests you added, or the manual steps. "Tests pass" is fine if that is
     genuinely all you did; say so rather than padding it. -->

- [ ] `python -m pytest -q` passes
- [ ] `ruff check --select E4,E7,E9,F --ignore E741 .` is clean
- [ ] A test was added or updated for this change (or: not needed, and why)

## Checklist

- [ ] Any new user-visible string is in `i18n.py` with `en`, `fa` and `ru` entries
- [ ] Farsi layout still reads correctly (right-to-left) with this change
- [ ] No test writes to `config.json`, `locations.json` or `windscribe_results.db`
- [ ] One topic in this PR - no unrelated refactors or formatting churn
- [ ] `APP_VERSION` was not bumped
