"""App update-check, background release staging, and swap launch helpers.

Takes explicit `(app, host)` arguments instead of a mutable module-level `host` global, so
tests monkeypatching `main` and frozen `__main__` builds both resolve live attributes cleanly.
"""

import os
import tempfile
import threading


def check_updates(app, host, manual=False, retry_after_connect=True):
    """Asks GitHub for the newest release. Silent unless `manual`."""
    if app.__dict__.get("_update_check_busy"):
        return
    app._update_check_busy = True
    if manual:
        app.toast(host.t("update_checking"), "info", ms=2500)

    def work():
        release, reason = host._updater.check(host.APP_VERSION)
        app.post(app._update_checked, release, reason, manual, retry_after_connect)

    threading.Thread(target=work, daemon=True).start()


def update_checked(app, host, release, reason, manual, retry_after_connect):
    """Runs on the Tk thread once update check returns."""
    app._update_check_busy = False
    if release is None:
        if reason == "unreachable" and retry_after_connect:
            app.__dict__["_update_retry_pending"] = True
        app._set_version_indicator()
        app.hide_update_pill()
        if manual:
            app.toast(host.t("update_uptodate", v=host.APP_VERSION) if reason in ("same", "older")
                      else host.t("update_unreachable"),
                      "success" if reason in ("same", "older") else "warn", ms=4200)
        return
    app.__dict__["_update_retry_pending"] = False
    app._pending_release = release
    version = release.get("tag_name", "")
    app._set_version_indicator(f"v{host.APP_VERSION} → {version}", host.ACCENT)

    if not host._updater.can_self_update():
        app.show_update_pill(host.t("update_pill_version", v=version), "release")
        return

    app.show_update_pill(host.t("update_pill_downloading", v=version), "downloading")
    app.download_update(quiet=True)


def download_update(app, host, quiet=False):
    """Stages the archive in the background; the pill becomes 'restart to update'."""
    release = app.__dict__.get("_pending_release")
    if not release:
        return
    if app.__dict__.get("_update_downloading"):
        return
    app._update_downloading = True
    if not quiet:
        app.toast(host.t("update_downloading"), "info", ms=4000)

    def work():
        ok = app._stage_release(release)
        app.post(app._update_staged, ok, release, quiet)

    threading.Thread(target=work, daemon=True).start()


def stage_release(app, host, release):
    """Downloads and unpacks on a worker thread. Never touches user data."""
    name = host._updater.asset_name()
    if not name:
        return False
    asset = next((a for a in release.get("assets") or [] if a.get("name") == name), None)
    if not asset:
        return False
    blob_url = asset.get("browser_download_url")
    if not blob_url:
        return False
    fd, path = tempfile.mkstemp(prefix="ts_release_", suffix=".zip")
    os.close(fd)
    try:
        if not host._updater.download_asset(blob_url, path):
            return False
        staged, got = host._updater.stage(zip_path=path)
        app.__dict__["_staged_update"] = staged
        app.__dict__["_staged_names"] = got
        return bool(staged)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def update_staged(app, host, ok, release, quiet=False):
    """Runs on the Tk thread once staging has finished."""
    app._update_downloading = False
    version = release.get("tag_name", "")
    if not ok:
        app.show_update_pill(host.t("update_pill_version", v=version), "retry")
        if not quiet:
            app.toast(host.t("update_download_failed"), "error", ms=6000)
        return
    if not host._updater.can_self_update():
        app.show_update_pill(host.t("update_pill_version", v=version), "release")
        return
    app._set_version_indicator(f"v{host.APP_VERSION} → {version}", host.GOOD)
    app.show_update_pill(host.t("restart_to_update_pill"), "ready")
    app.toast(host.t("update_ready", v=version), "success",
              action=app.restart_to_update, action_text=host.t("restart_to_update"), ms=0)


def restart_to_update(app, host):
    """Saves settings and swaps/relaunches the staged update binary on Windows, Linux, or macOS."""
    staged = app.__dict__.get("_staged_update")
    if not staged:
        return
    if app.worker_running():
        app.toast(host.t("update_busy"), "warn", ms=5000)
        return
    if getattr(host, "IS_WINDOWS", False):
        try:
            host._updater.close_other_instances()
        except Exception:
            pass
        script = host._updater.stage_windows_swap(staged)
        if not script or not host._updater.launch_swap(script):
            app.toast(host.t("update_download_failed"), "error", ms=6000)
            return
    else:
        if not host._updater.apply_posix_update(staged):
            app.toast(host.t("update_download_failed"), "error", ms=6000)
            return
    app._updating = True
    app.on_close()
