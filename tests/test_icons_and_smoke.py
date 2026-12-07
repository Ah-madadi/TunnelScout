"""Icon assets, sidebar brand mark, and isolated --smoke-test entrypoint checks."""
import os
import tempfile

import pytest

import main


def test_icon_assets_ship_in_all_formats():
    folder = main._icon_dir()
    assert os.path.isdir(folder), f"icon folder missing: {folder}"
    for name, magic in (
        ("tunnelscout.png", b"\x89PNG\r\n\x1a\n"),
        ("tunnelscout.ico", b"\x00\x00\x01\x00"),
        ("tunnelscout.icns", b"icns"),
    ):
        path = main._icon_path(name)
        assert os.path.isfile(path), f"missing bundled icon: {path}"
        with open(path, "rb") as fh:
            header = fh.read(len(magic))
        assert header == magic, f"{name} has unexpected header: {header!r}"


def test_asset_dirs_resolve_meipass_when_frozen(monkeypatch):
    with tempfile.TemporaryDirectory() as tmp:
        monkeypatch.setattr(main.sys, "frozen", True, raising=False)
        monkeypatch.setattr(main.sys, "_MEIPASS", tmp, raising=False)
        assert main._font_dir() == os.path.join(tmp, "assets", "fonts")
        assert main._icon_dir() == os.path.join(tmp, "assets", "icons")
        assert main._icon_path("tunnelscout.ico") == os.path.join(tmp, "assets", "icons", "tunnelscout.ico")


def test_apply_window_icon_sets_icon_and_ignores_errors(monkeypatch):
    calls = []

    class FakeApp:
        def iconbitmap(self, path):
            calls.append(("ico", path))

        def wm_iconphoto(self, default, photo):
            calls.append(("png", default, photo))

    monkeypatch.setattr(main, "IS_WINDOWS", True)
    monkeypatch.setattr(main.tk, "PhotoImage", lambda master=None, file=None: ("photo", master, file), raising=False)
    app = FakeApp()
    main.App.apply_window_icon(app)
    assert app._icon_applied is True
    assert any(c[0] == "ico" and c[1].endswith("tunnelscout.ico") for c in calls)
    assert any(c[0] == "png" and c[1] is True and c[2][2].endswith("tunnelscout.png") for c in calls)

    # Headless / stripped Tk fallback must never crash startup.
    class BrokenApp:
        def iconbitmap(self, path):
            raise RuntimeError("no display")

        def wm_iconphoto(self, default, photo):
            raise RuntimeError("no display")

    broken = BrokenApp()
    main.App.apply_window_icon(broken)
    assert broken._icon_applied is False


def test_draw_logo_builds_portal_and_scout_mark(monkeypatch):
    shapes = []

    class FakeBox:
        def __init__(self, *args, **kwargs):
            self.propagated = None

        def grid_propagate(self, flag):
            self.propagated = flag

    class FakeCanvas:
        def __init__(self, *args, **kwargs):
            pass

        def place(self, **kwargs):
            pass

        def create_arc(self, *args, **kwargs):
            shapes.append("arc")

        def create_line(self, *args, **kwargs):
            shapes.append("line")

        def create_oval(self, *args, **kwargs):
            shapes.append("oval")

        def create_polygon(self, *args, **kwargs):
            shapes.append("polygon")

    class FakeApp:
        scale = 1.0

    monkeypatch.setattr(main.ctk, "CTkFrame", FakeBox, raising=False)
    monkeypatch.setattr(main.tk, "Canvas", FakeCanvas, raising=False)
    box = main.App.draw_logo(FakeApp(), None)
    assert isinstance(box, FakeBox)
    assert box.propagated is False
    assert shapes.count("arc") == 2
    assert shapes.count("line") == 4
    assert shapes.count("oval") == 1
    assert shapes.count("polygon") == 1


def test_smoke_test_flag_isolates_paths_and_restores_globals(monkeypatch):
    seen = {}
    orig_app_path = main.APP_PATH
    orig_db = main.DB_FILE
    orig_cfg = main.CONFIG_FILE
    orig_log = main.LOG_FILE

    class FakeDB:
        def __init__(self):
            self.conn = self
            self.closed = False

        def close(self):
            self.closed = True

    class FakeWorker:
        def __init__(self):
            self.db = FakeDB()

    fake_app_holder = {}

    class StubApp:
        def __init__(self):
            seen["app_path"] = main.APP_PATH
            seen["db_file"] = main.DB_FILE
            seen["config_file"] = main.CONFIG_FILE
            seen["log_file_path"] = main.LOG_FILE
            self.log_file = open(main.LOG_FILE, "w", encoding="utf-8")
            self.worker = FakeWorker()
            self._icon_applied = True
            self.destroyed = False
            self.updated = []
            fake_app_holder["app"] = self

        def update_idletasks(self):
            self.updated.append("idletasks")

        def update(self):
            self.updated.append("update")

        def title(self):
            return main.APP_NAME

        def destroy(self):
            self.destroyed = True

    monkeypatch.setattr(main, "App", StubApp)
    rc = main.main(["--smoke-test"])

    assert rc == 0
    assert seen["app_path"] != orig_app_path
    assert os.path.dirname(seen["db_file"]) == seen["app_path"]
    assert os.path.dirname(seen["config_file"]) == seen["app_path"]
    assert os.path.dirname(seen["log_file_path"]) == seen["app_path"]
    assert not os.path.exists(seen["app_path"])
    assert fake_app_holder["app"].destroyed is True
    assert fake_app_holder["app"].log_file.closed is True
    assert fake_app_holder["app"].worker.db.closed is True
    assert main.APP_PATH == orig_app_path
    assert main.DB_FILE == orig_db
    assert main.CONFIG_FILE == orig_cfg
    assert main.LOG_FILE == orig_log


def test_smoke_test_fails_in_frozen_build_without_icon(monkeypatch):
    class StubApp:
        _icon_applied = False

        def update_idletasks(self):
            pass

        def update(self):
            pass

        def title(self):
            return main.APP_NAME

        def destroy(self):
            pass

    monkeypatch.setattr(main.sys, "frozen", True, raising=False)
    monkeypatch.setattr(main, "App", StubApp)
    with pytest.raises(RuntimeError, match="icon"):
        main.main(["--smoke-test"])
