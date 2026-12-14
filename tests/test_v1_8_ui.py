"""v1.8.0 / v1.9.0 UI: the watchdog switch, the Docker worker picker, and the new strings.

The backend arrived in the core commit; this covers the wiring - that the option round-trips, that
the picker is pinned to 1 when Docker is unusable, and that the Docker probe never runs on the Tk
thread (which is what froze the window on startup in the first place).
"""
import inspect

import main
import i18n
import docker_pool
# The bare App the persistence tests already maintain; its switches come from SWITCH_SETTINGS,
# so it cannot drift when an option is added.
from test_sidebar_filters_and_star import BareApp


NEW_KEYS = ("opt_watchdog", "opt_watchdog_tip", "opt_parallel_workers", "opt_parallel_tip",
            "docker_status_ready", "docker_status_missing", "watchdog_switched")


# ---------------------------------------------------------------------------
# Translations
# ---------------------------------------------------------------------------

def test_every_new_key_exists_in_all_three_languages():
    missing = [(k, lang) for k in NEW_KEYS for lang in ("en", "fa", "ru")
               if not i18n.STRINGS.get(k, {}).get(lang)]
    assert not missing, f"missing translations: {missing}"


def test_no_entry_anywhere_is_missing_a_language():
    missing = [(k, lang) for k, entry in i18n.STRINGS.items() for lang in ("en", "fa", "ru")
               if not entry.get(lang)]
    assert not missing, f"{len(missing)} translations missing, first few: {missing[:8]}"


def test_the_new_keys_render_in_all_three_languages():
    for key in NEW_KEYS:
        for lang in ("en", "fa", "ru"):
            i18n.set_language(lang)
            text = i18n.t(key, v="24.0.7", route="ikev2:500")
            assert isinstance(text, str) and text.strip()
    i18n.set_language("en")


def test_the_placeholders_are_the_ones_the_code_passes():
    """t() formats with str.format, so a renamed placeholder is a KeyError at runtime."""
    for lang in ("en", "fa", "ru"):
        assert "{v}" in i18n.STRINGS["docker_status_ready"][lang], lang
        assert "{route}" in i18n.STRINGS["watchdog_switched"][lang], lang


def test_the_tips_are_actually_different_from_the_labels():
    """A tip that repeats the label is decoration; these two carry the cost of the option."""
    for key, tip in (("opt_watchdog", "opt_watchdog_tip"),
                     ("opt_parallel_workers", "opt_parallel_tip")):
        assert i18n.STRINGS[tip]["en"] != i18n.STRINGS[key]["en"]


# ---------------------------------------------------------------------------
# The watchdog switch
# ---------------------------------------------------------------------------

def test_the_watchdog_is_in_switch_settings():
    assert ("sw_watchdog", "watchdog_enabled") in main.SWITCH_SETTINGS


def test_the_switch_is_built_in_the_sidebar():
    assert "sw_watchdog" in inspect.getsource(main.App.build_sidebar)


def test_the_switch_sits_under_the_tray_switch():
    src = inspect.getsource(main.App.build_sidebar)
    assert src.index("sw_tray") < src.index("sw_watchdog"), "the option drifted away from its group"


def test_the_watchdog_round_trips():
    app = BareApp()
    app.sw_watchdog.value = True
    assert app.gather_config_data()["watchdog_enabled"] is True
    app.sw_watchdog.value = False
    assert app.gather_config_data()["watchdog_enabled"] is False


# ---------------------------------------------------------------------------
# parallel_workers round-trip
# ---------------------------------------------------------------------------

def test_the_worker_count_is_saved_as_an_int():
    app = BareApp()
    app.parallel_workers = 3
    value = app.gather_config_data()["parallel_workers"]
    assert value == 3 and isinstance(value, int)


def test_a_missing_worker_count_saves_as_one():
    """hasattr-guarded: a stub App with no picker must still produce a valid config."""
    app = BareApp()
    assert "parallel_workers" not in app.__dict__
    assert app.gather_config_data()["parallel_workers"] == 1


def test_a_nonsense_worker_count_is_clamped():
    app = BareApp()
    for bad, expected in ((0, 1), (99, 4), ("x", 1), (None, 1)):
        app.parallel_workers = bad
        assert app.gather_config_data()["parallel_workers"] == expected, bad


def test_loading_restores_the_picker_without_widgets():
    """apply_config_to_ui must not require the segmented button to exist."""
    app = BareApp()
    assert "seg_workers" not in app.__dict__
    src = inspect.getsource(main.App.apply_config_to_ui)
    # the restore is guarded by __dict__, not hasattr, because Tk's __getattr__ recurses
    assert 'self.__dict__.get("seg_workers")' in src
    assert "clamp_workers" in src
    assert main.clamp_workers(3) == 3


def test_loading_a_bad_value_falls_back_to_one():
    for bad in ("nope", 0, -5, None):
        assert main.clamp_workers(bad) == 1, bad
    for good, expected in ((2, 2), ("3", 3), (4, 4), (99, 4)):
        assert main.clamp_workers(good) == expected, good


# ---------------------------------------------------------------------------
# The picker and its Docker state
# ---------------------------------------------------------------------------

def test_the_picker_offers_exactly_one_to_four():
    src = inspect.getsource(main.App.build_sidebar)
    assert '["1", "2", "3", "4"]' in src, "the segmented picker lost its range"
    assert "seg_workers" in src


class DockerApp:
    probe_docker_async = main.App.probe_docker_async
    _apply_docker_state = main.App._apply_docker_state
    on_workers_changed = main.App.on_workers_changed

    def __init__(self):
        self.parallel_workers = 4
        self._docker_probing = False
        self.posted = []
        self.config = {}

    def post(self, fn, *args):
        self.posted.append((fn, args))

    # stand-ins for the widgets
    class Seg:
        def __init__(self):
            self.state = "normal"
            self.value = None

        def configure(self, **kw):
            if "state" in kw:
                self.state = kw["state"]

        def set(self, v):
            self.value = v

    class Lbl:
        def __init__(self):
            self.text = ""

        def configure(self, **kw):
            self.text = kw.get("text", self.text)


def test_the_docker_probe_runs_on_a_thread_and_posts_back(monkeypatch):
    """`docker info` blocks for seconds when the daemon is down; on the Tk thread that is a freeze."""
    src = inspect.getsource(main.App.probe_docker_async)
    assert "docker_available" in src
    assert "Thread(" in src, "the probe must not run inline"
    assert "self.post(" in src, "the result must come back through the UI queue"

    app = DockerApp()
    spawned = []
    monkeypatch.setattr(main.threading, "Thread",
                        lambda **kw: type("T", (), {"start": lambda self: spawned.append(kw),
                                                    "daemon": True})())
    monkeypatch.setattr(main.docker_pool, "docker_available", lambda: (True, "24.0.7"))
    app.probe_docker_async()
    assert spawned, "no thread was started"
    assert app._docker_probing is True, "a second probe would queue behind the first"


def test_only_one_probe_is_in_flight(monkeypatch):
    app = DockerApp()
    spawned = []
    monkeypatch.setattr(main.threading, "Thread",
                        lambda **kw: type("T", (), {"start": lambda self: spawned.append(1),
                                                    "daemon": True})())
    app._docker_probing = True
    app.probe_docker_async()
    assert spawned == []


def test_docker_ready_leaves_the_picker_enabled(monkeypatch):
    i18n.set_language("en")
    app = DockerApp()
    app.seg_workers = DockerApp.Seg()
    app.lbl_docker_status = DockerApp.Lbl()
    app._docker_probing = True
    app._apply_docker_state(True, "24.0.7")
    assert app.docker_ready is True
    assert app.seg_workers.state == "normal"
    assert app.parallel_workers == 4, "a ready Docker must not disturb the chosen count"
    assert "24.0.7" in app.lbl_docker_status.text


def test_docker_missing_pins_the_picker_to_one(monkeypatch):
    i18n.set_language("en")
    app = DockerApp()
    app.seg_workers = DockerApp.Seg()
    app.lbl_docker_status = DockerApp.Lbl()
    app._docker_probing = True
    app._apply_docker_state(False, "daemon not running")
    assert app.docker_ready is False
    assert app.seg_workers.value == "1", "nothing to shard across, so 1 is the only honest value"
    assert app.seg_workers.state == "disabled"
    assert app.parallel_workers == 1
    assert app.lbl_docker_status.text == i18n.t("docker_status_missing")


def test_the_state_survives_missing_widgets():
    """set_workers is called before the sidebar exists on some paths; it must not raise."""
    app = DockerApp()
    app._apply_docker_state(False, "no docker")
    assert app.parallel_workers == 1


# ---------------------------------------------------------------------------
# The backend contract this UI leans on
# ---------------------------------------------------------------------------

def test_docker_available_returns_a_pair():
    ok, detail = docker_pool.docker_available(runner=lambda *a, **k: type(
        "R", (), {"returncode": 1, "stdout": "", "stderr": "Cannot connect to the Docker daemon"})())
    assert ok is False and "daemon" in detail


def test_the_default_is_local_execution():
    """Docker is an opt-in accelerator; 1 worker means the old local path and must stay the default."""
    defaults = main.ConfigManager.default_settings()
    assert defaults["parallel_workers"] == 1
    assert defaults["watchdog_enabled"] is False
