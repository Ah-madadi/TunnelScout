"""Icon assets, sidebar brand mark, and isolated --smoke-test entrypoint checks."""
import os
import struct
import tempfile

import pytest

import main
import updater


def test_icon_assets_ship_in_all_formats():
    folder = main._icon_dir()
    assert os.path.isdir(folder), f"icon folder missing: {folder}"
    for name, magic in (
        ("tunnelscout.png", b"\x89PNG\r\n\x1a\n"),
        ("tunnelscout.ico", b"\x00\x00\x01\x00"),
        ("tunnelscout.icns", b"icns"),
        ("logo_34.png", b"\x89PNG\r\n\x1a\n"),
        ("logo_44.png", b"\x89PNG\r\n\x1a\n"),
        ("logo_52.png", b"\x89PNG\r\n\x1a\n"),
        ("logo_68.png", b"\x89PNG\r\n\x1a\n"),
    ):
        path = main._icon_path(name)
        assert os.path.isfile(path), f"missing bundled icon: {path}"
        with open(path, "rb") as fh:
            header = fh.read(len(magic))
        assert header == magic, f"{name} has unexpected header: {header!r}"


def test_windows_ico_uses_bmp_dib_for_small_sizes():
    with open(main._icon_path("tunnelscout.ico"), "rb") as fh:
        data = fh.read()
    count = struct.unpack("<HHH", data[:6])[2]
    assert count >= 6
    by_size = {}
    for i in range(count):
        w, h, _, _, planes, bpp, _, off = struct.unpack("<BBBBHHII", data[6 + 16 * i:6 + 16 * (i + 1)])
        assert planes == 1
        assert bpp == 32
        by_size[w or 256] = (data[off:off + 4] == b"\x89PNG")
    for small in (16, 24, 32, 48, 64):
        assert small in by_size and by_size[small] is False, f"{small}x{small} ICO entry must be uncompressed BMP DIB"
    assert by_size.get(256) is True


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
    labels = []

    class FakeBox:
        def __init__(self, *args, **kwargs):
            self.propagated = None

        def grid_propagate(self, flag):
            self.propagated = flag

    class FakeLabel:
        def __init__(self, *args, **kwargs):
            labels.append(kwargs.get("image"))

        def place(self, **kwargs):
            pass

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
        scale = 1.25
        _sidebar_logo_path = main.App._sidebar_logo_path

    class FakePhoto:
        def __init__(self, file=None):
            self.file = file

    monkeypatch.setattr(main.ctk, "CTkFrame", FakeBox, raising=False)
    monkeypatch.setattr(main.tk, "PhotoImage", lambda master=None, file=None: FakePhoto(file), raising=False)
    monkeypatch.setattr(main.tk, "Label", FakeLabel, raising=False)
    monkeypatch.setattr(main.tk, "Canvas", FakeCanvas, raising=False)

    import gc
    import weakref

    app = FakeApp()
    box = main.App.draw_logo(app, None)
    rail_box = main.App.draw_logo(app, None)
    ref1 = weakref.ref(box._photo)
    ref2 = weakref.ref(rail_box._photo)
    gc.collect()
    assert ref1() is not None and ref2() is not None and ref1() is not ref2()
    assert isinstance(box, FakeBox)
    assert box.propagated is False
    assert labels and labels[0].file.endswith("logo_44.png")

    # Vector fallback still works when PhotoImage fails.
    monkeypatch.setattr(main.tk, "PhotoImage", lambda **kw: (_ for _ in ()).throw(RuntimeError("no png")), raising=False)
    box2 = main.App.draw_logo(app, None)
    assert isinstance(box2, FakeBox)
    assert shapes.count("arc") == 2
    assert shapes.count("line") == 4
    assert shapes.count("oval") == 1
    assert shapes.count("polygon") == 1


def test_swap_lock_warning_roundtrip(tmp_path):
    staged = tmp_path / "TunnelScout.exe.new"
    staged.write_bytes(b"new-bin")
    script = updater.stage_windows_swap(str(staged), app_dir=str(tmp_path), pid=999999, relaunch=False)
    try:
        with open(script, "r", encoding="utf-8") as fh:
            body = fh.read()
        assert ".swap_locked" in body
        assert ":giveup" in body
    finally:
        if script and os.path.exists(script):
            os.remove(script)

    assert updater.consume_swap_lock_warning(str(tmp_path)) is False
    flag = tmp_path / (updater.binary_name() + ".swap_locked")
    flag.write_text("locked", encoding="utf-8")
    assert updater.consume_swap_lock_warning(str(tmp_path)) is True
    assert not flag.exists()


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


def test_close_other_instances_fast_path_skips_powershell(monkeypatch, tmp_path):
    calls = []

    class Res:
        def __init__(self, stdout=""):
            self.stdout = stdout

    def fake_run(cmd, **kw):
        calls.append(cmd)
        # Only current PID + PPID present in tasklist output.
        return Res(f'"TunnelScout.exe","{updater.os.getpid()}","Console","1","10 K"\n')

    monkeypatch.setattr(updater.os, "name", "nt")
    monkeypatch.setattr(updater, "binary_name", lambda system=None: "TunnelScout.exe")
    monkeypatch.setattr(updater.subprocess, "run", fake_run)

    closed = updater.close_other_instances(app_dir=str(tmp_path), exclude_pids={updater.os.getpid()})
    assert closed == 0
    assert len(calls) == 1 and calls[0][0] == "tasklist"


def test_close_other_instances_targets_same_path_only(monkeypatch, tmp_path):
    target_exe = os.path.join(str(tmp_path), "TunnelScout.exe")
    other_exe = os.path.join(str(tmp_path), "sub", "TunnelScout.exe")
    taskkill_cmds = []
    probes = [0]

    class Res:
        def __init__(self, stdout=""):
            self.stdout = stdout

    def fake_run(cmd, **kw):
        if cmd[0] == "tasklist":
            return Res(
                '"TunnelScout.exe","100","Console","1","10 K"\n'
                '"TunnelScout.exe","200","Console","1","10 K"\n'
                '"TunnelScout.exe","300","Console","1","10 K"\n'
            )
        if cmd[0] == "powershell":
            probes[0] += 1
            if probes[0] == 1:
                return Res(f"100|{target_exe}\n200|{target_exe}\n300|{other_exe}\n")
            return Res(f"200|{target_exe}\n")
        if cmd[0] == "taskkill":
            taskkill_cmds.append(cmd)
            return Res("")
        raise AssertionError(f"Unexpected cmd: {cmd}")

    monkeypatch.setattr(updater.os, "name", "nt")
    monkeypatch.setattr(updater, "binary_name", lambda system=None: "TunnelScout.exe")
    monkeypatch.setattr(updater.subprocess, "run", fake_run)
    monkeypatch.setattr(updater.time, "sleep", lambda _s: None)

    closed = updater.close_other_instances(app_dir=str(tmp_path), exclude_pids={100}, timeout=0.05)
    assert closed == 1
    assert ["taskkill", "/PID", "200"] in taskkill_cmds
    assert ["taskkill", "/PID", "200", "/T", "/F"] in taskkill_cmds
    assert all("100" not in c and "300" not in c for c in taskkill_cmds)


def test_restart_to_update_closes_other_instances_before_staging(monkeypatch):
    order = []

    class FakeApp:
        restart_to_update = main.App.restart_to_update

        def __init__(self):
            self._staged_update = "staged.exe.new"

        def worker_running(self):
            return False

        def on_close(self):
            order.append("on_close")

    monkeypatch.setattr(main, "IS_WINDOWS", True)
    monkeypatch.setattr(main._updater, "close_other_instances", lambda: order.append("close_others") or 1)
    monkeypatch.setattr(main._updater, "stage_windows_swap", lambda s: order.append("stage") or "swap.cmd")
    monkeypatch.setattr(main._updater, "launch_swap", lambda s: order.append("launch") or True)

    FakeApp().restart_to_update()
    assert order == ["close_others", "stage", "launch", "on_close"]
