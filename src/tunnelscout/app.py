"""PySide6 application entrypoint supporting `--smoke-test`, `--minimized`, and packaged builds."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from tunnelscout import APP_NAME, APP_VERSION
from tunnelscout.constants import resolve_app_paths
from tunnelscout.core.config import ConfigManager
from tunnelscout.core.database import DatabaseManager
from tunnelscout.core.locations import LocationManager
from tunnelscout.instance import SingleInstanceGuard, notify_existing_instance
from tunnelscout.ui.resources import app_icon, load_bundled_fonts
from tunnelscout.ui.theme import ThemeManager
from tunnelscout.ui.views.main_window import MainWindow


def _redirect_frozen_streams(log_file: str) -> None:
    if not getattr(sys, "frozen", False):
        return
    try:
        stream = open(log_file, "a", encoding="utf-8", errors="replace", buffering=1)
        sys.stdout = stream
        sys.stderr = stream
    except OSError:
        if sys.stdout is None:
            sys.stdout = open(os.devnull, "w")
        if sys.stderr is None:
            sys.stderr = open(os.devnull, "w")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tunnelscout")
    parser.add_argument("--smoke-test", action="store_true", help="Boot into an isolated temp dir and exit cleanly")
    parser.add_argument("--minimized", action="store_true", help="Start minimized to system tray")
    parser.add_argument("--quit-running", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--simulate-update", action="store_true", help=argparse.SUPPRESS)
    args, qt_args = parser.parse_known_args(argv)

    tmp_dir: tempfile.TemporaryDirectory[str] | None = None
    if args.quit_running:
        paths = resolve_app_paths()
        notify_existing_instance(paths.data_dir, "QUIT")
        return 0

    if args.smoke_test:
        tmp_dir = tempfile.TemporaryDirectory(prefix="ts_smoke_")
        paths = resolve_app_paths(data_dir_override=tmp_dir.name)
    else:
        paths = resolve_app_paths()
        if notify_existing_instance(paths.data_dir, "SHOW"):
            return 0
        _redirect_frozen_streams(str(paths.log_file))

    qt_app = QApplication([sys.argv[0], *qt_args])
    qt_app.setQuitOnLastWindowClosed(False)
    qt_app.setApplicationName(APP_NAME)
    qt_app.setApplicationVersion(APP_VERSION)
    qt_app.setDesktopFileName("TunnelScout")
    qt_app.setWindowIcon(app_icon(paths.assets_dir))
    load_bundled_fonts(paths.assets_dir)

    # Start SingleInstanceGuard before constructing MainWindow to prevent double-launch races
    # during slow startups (which caused duplicate session telemetry events).
    guard: SingleInstanceGuard | None = None
    pending_ipc: list[str] = []
    if not args.smoke_test:
        guard = SingleInstanceGuard(paths.data_dir, qt_app)
        guard.start()
        guard.showRequested.connect(lambda: pending_ipc.append("SHOW"))
        guard.quitRequested.connect(lambda: pending_ipc.append("QUIT"))

    try:
        config_mgr = ConfigManager(paths.config_file)
        config_data = config_mgr.load()
        db = DatabaseManager(paths.db_file, paths.reports_dir)
        locations_mgr = LocationManager(paths.locations_file)
        theme_mgr = ThemeManager(str(config_data.get("theme") or "velvet"))

        win = MainWindow(
            paths,
            config_mgr,
            db,
            locations_mgr,
            theme_mgr,
            config_data,
            start_minimized=args.minimized,
            disable_background_io=args.smoke_test,
        )

        if guard is not None:
            guard.showRequested.disconnect()
            guard.quitRequested.disconnect()
            guard.showRequested.connect(win.present_window)
            guard.quitRequested.connect(win._force_quit)
            if "QUIT" in pending_ipc:
                QTimer.singleShot(0, win._force_quit)
            elif "SHOW" in pending_ipc:
                QTimer.singleShot(0, win.present_window)

        if args.smoke_test:
            qt_app.processEvents()
            win.close()
            win._shutdown()
            return 0

        if not args.minimized or not win.tray.is_supported():
            win.show()
        if args.simulate_update:
            QTimer.singleShot(800, win.start_simulated_update)
        return qt_app.exec()
    finally:
        if guard is not None:
            guard.stop()
        if tmp_dir is not None:
            tmp_dir.cleanup()


if __name__ == "__main__":
    sys.exit(main())
