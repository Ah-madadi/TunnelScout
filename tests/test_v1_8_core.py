"""Tests for v1.8.0 core: native system tray (`tray.py`) and Docker parallel probing (`docker_pool.py`)."""

import inspect
import subprocess
import threading

import docker_pool
import i18n
import main
import tray


def test_tray_defaults_and_translations():
    defaults = main.ConfigManager.default_settings()
    assert defaults["minimize_to_tray"] is False
    assert defaults["parallel_workers"] == 1
    assert ("sw_tray", "minimize_to_tray") in main.SWITCH_SETTINGS
    for key in ("opt_tray", "opt_tray_tip", "tray_show", "tray_quick_find", "tray_disconnect", "tray_exit"):
        for lang in ("en", "fa", "ru"):
            i18n.set_language(lang)
            assert i18n.t(key)
    i18n.set_language("en")


def test_tray_controller_dispatches_callbacks_and_handles_unsupported(monkeypatch):
    monkeypatch.setattr(tray, "is_supported", lambda: False)
    posted = []
    ctrl = tray.TrayController(
        dispatch=lambda fn: (posted.append(fn), fn()),
        callbacks={"show": lambda: posted.append("showed")},
    )
    assert ctrl.start() is False
    ctrl.trigger("show")
    assert "showed" in posted
    assert ctrl.update_tooltip("Connected") is False
    ctrl.stop()


def test_on_close_minimizes_when_sw_tray_on_and_destroys_on_force_or_relaunch(monkeypatch):
    class FakeTray:
        started = 0
        stopped = 0
        tooltips = []

        def start(self):
            FakeTray.started += 1
            return True

        def stop(self):
            FakeTray.stopped += 1

        def update_tooltip(self, tip):
            FakeTray.tooltips.append(tip)

    class FakeSw:
        def __init__(self, v):
            self._v = v

        def get(self):
            return self._v

    class DummyWorker:
        running = False

        def cleanup(self):
            pass

    class DummyApp:
        on_close = main.App.on_close
        _update_tray_tooltip = main.App._update_tray_tooltip

        def __init__(self, tray_on=True):
            self.sw_tray = FakeSw(tray_on)
            self._tray = FakeTray()
            self.worker = DummyWorker()
            self.withdrawn = 0
            self.destroyed = 0
            self.config_data = {}

        def _get_tray(self):
            return self._tray

        def _end_quick_find(self):
            pass

        def state(self):
            return "normal"

        def geometry(self):
            return "100x100+0+0"

        def save_all_config(self):
            pass

        def withdraw(self):
            self.withdrawn += 1

        def destroy(self):
            self.destroyed += 1

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(tray, "is_supported", lambda: True)

    app = DummyApp(tray_on=True)
    app.on_close()
    assert app.withdrawn == 1
    assert app.destroyed == 0
    assert FakeTray.started == 1

    # Language relaunch bypasses minimize-to-tray and exits cleanly.
    app.relaunch = True
    app.on_close()
    assert app.destroyed == 1
    assert FakeTray.stopped == 1

    # Force quit always exits even when sw_tray is True.
    app2 = DummyApp(tray_on=True)
    app2.on_close(force=True)
    assert app2.destroyed == 1
    assert FakeTray.stopped == 2


def test_docker_available_reports_version_or_missing():
    ok_res = subprocess.CompletedProcess(["docker"], 0, stdout="27.3.1\n", stderr="")
    assert docker_pool.docker_available(runner=lambda *a, **k: ok_res) == (True, "27.3.1")

    def raise_missing(*a, **k):
        raise FileNotFoundError("no docker")

    ok, msg = docker_pool.docker_available(runner=raise_missing)
    assert ok is False and "not installed" in msg


def test_shard_tasks_balances_round_robin():
    tasks = [({"city": f"C{i}"}, "udp", 443 + i) for i in range(7)]
    shards = docker_pool.shard_tasks(tasks, 3)
    assert len(shards) == 3
    assert [len(s) for s in shards] == [3, 2, 2]
    flattened = [item for s in shards for item in s]
    assert len(flattened) == 7


def test_build_probe_command_never_embeds_credentials_in_argv():
    cmd = docker_pool.build_probe_command("c1", None, "Detroit - Coney Dog", "udp", 54783, timeout=20)
    joined = " ".join(cmd)
    assert "--cap-add=NET_ADMIN" in cmd
    assert "/dev/net/tun:/dev/net/tun" in cmd
    assert "WINDSCRIBE_USERNAME" in cmd
    assert "WINDSCRIBE_PASSWORD" in cmd
    assert "secret" not in joined


def test_parallel_docker_pool_runs_concurrently_and_cleans_up():
    lock = threading.Lock()
    recorded = []
    live_rows = []
    rm_calls = []

    class FakeDB:
        def record_result(self, node, city, country, proto, port, status, dur, ping, loss, prof, reason=""):
            with lock:
                recorded.append((city, proto, port, status, ping))

    class FakeApp:
        def post(self, fn, *a):
            fn(*a)

        def add_result_row(self, city, node, country, proto, port, status, dur, ping, loss):
            with lock:
                live_rows.append((city, status, ping))

    def fake_runner(cmd, **kw):
        if len(cmd) >= 3 and cmd[1] == "rm":
            rm_calls.append(cmd[-1])
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        assert kw["env"]["WINDSCRIBE_USERNAME"] == "user1"
        assert kw["env"]["WINDSCRIBE_PASSWORD"] == "pass1"
        return subprocess.CompletedProcess(
            cmd, 0, stdout="STATUS=SUCCESS\nPING=185.0\nLOSS=0\nDURATION=7.5\n", stderr="",
        )

    pool = docker_pool.ParallelDockerPool(
        FakeApp(), FakeDB(), runner=fake_runner, workers=2,
        credentials={"username": "user1", "password": "pass1"},
    )
    tasks = [
        ({"city": "Detroit", "location": "Coney Dog", "country": "US East"}, "udp", 54783),
        ({"city": "Phoenix", "location": "Cactus", "country": "US West"}, "stealth", 443),
        ({"city": "Dallas", "location": "Knoll", "country": "US Central"}, "wireguard", 1194),
    ]
    summary = pool.run(tasks, {"stop_on_success": False, "timeout": 15})
    assert summary["ran"] == 3
    assert summary["ok"] == 3
    assert len(recorded) == 3
    assert len(live_rows) == 3

    # Active containers cleanup issues `docker rm -f`.
    pool._active_containers.add("tunnelscout-w0-test")
    pool.cleanup()
    assert rm_calls == ["tunnelscout-w0-test"]


def test_parallel_docker_pool_respects_stop_on_success():
    class FakeDB:
        def record_result(self, *a, **k):
            pass

    def slow_success(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 0, stdout="STATUS=SUCCESS\nPING=120\nLOSS=0\n", stderr="")

    pool = docker_pool.ParallelDockerPool(None, FakeDB(), runner=slow_success, workers=2)
    tasks = [({"city": f"C{i}", "location": "n", "country": "X"}, "udp", 53) for i in range(10)]
    summary = pool.run(tasks, {"stop_on_success": True})
    assert summary["ok"] >= 1
    assert summary["ran"] < 10


def test_tray_has_no_from_theme_import():
    assert "from theme import" not in inspect.getsource(tray)
