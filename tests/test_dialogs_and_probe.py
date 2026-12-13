"""dialogs.py and probe.py: the split has to be invisible to callers and to the palette.

Every test here is about the seam rather than about the dialogs themselves - the behaviour tests
for Quick Find and the probe already exist and must keep passing untouched.
"""
import inspect

import main
import dialogs
import probe


DIALOG_METHODS = ("export_support_report", "open_location_picker", "open_port_dialog",
                  "ask_profile_name")
PROBE_METHODS = ("_end_quick_find", "start_quick_find", "start_smart_probe", "apply_probe_results")


# ---------------------------------------------------------------------------
# The forwarders
# ---------------------------------------------------------------------------

def test_the_methods_are_still_on_the_app():
    for name in DIALOG_METHODS + PROBE_METHODS:
        assert hasattr(main.App, name), f"App lost {name}"


def test_each_forwarder_is_one_call():
    for name in DIALOG_METHODS + PROBE_METHODS:
        body = inspect.getsource(getattr(main.App, name))
        assert len(body.strip().splitlines()) <= 3, f"{name} still holds real logic:\n{body}"


def test_dialogs_forward_to_dialogs_and_probe_to_probe():
    for name in DIALOG_METHODS:
        assert "_dialogs." in inspect.getsource(getattr(main.App, name)), name
    for name in PROBE_METHODS:
        assert "_probe." in inspect.getsource(getattr(main.App, name)), name


def test_the_signatures_did_not_change():
    """Callers pass these by keyword; a renamed parameter is a silent runtime break."""
    assert list(inspect.signature(main.App.open_port_dialog).parameters) == ["self", "proto"]
    assert list(inspect.signature(probe.apply_probe_results).parameters) == \
        ["app", "probe_routes", "stopped"]
    assert inspect.signature(main.App.apply_probe_results).parameters["stopped"].default is False


def test_the_kept_pieces_did_not_move():
    """build_sidebar/build_main are read by getsource, and the picker is a widget class, not a dialog."""
    assert len(inspect.getsource(main.App.build_sidebar).splitlines()) > 20
    assert len(inspect.getsource(main.App.build_main).splitlines()) > 20
    assert main.LocationPicker.__module__ == "widgets"


# ---------------------------------------------------------------------------
# The host wiring
# ---------------------------------------------------------------------------

def test_both_modules_point_at_main():
    assert dialogs.host is main
    assert probe.host is main


def test_dialogs_read_the_palette_through_the_host(monkeypatch):
    """A from-import of CARD would freeze its dark value and high contrast would miss the dialog."""
    monkeypatch.setattr(main, "CARD", "#135790")
    monkeypatch.setattr(main, "MUTED", "#246813")
    assert dialogs.host.CARD == "#135790"
    assert dialogs.host.MUTED == "#246813"


def test_probe_reads_i18n_through_the_host(monkeypatch):
    monkeypatch.setattr(main, "t", lambda key, **kw: f"T:{key}")
    assert probe.host.t("nothing_to_test") == "T:nothing_to_test"


def test_no_palette_value_is_frozen_at_import():
    """The check that would have caught the first attempt: no theme name bound by from-import.

    Every module that draws reads its colours through `host` and picks up a theme change with it;
    a from-import would freeze whichever palette was active when the file was first loaded.
    """
    import protocol_ops
    import views
    import widgets
    for module in (dialogs, probe, views, widgets, protocol_ops):
        src = inspect.getsource(module)
        assert "from theme import" not in src, f"{module.__name__} froze the palette"


def test_the_entrypoint_probe_restores_the_new_hosts():
    """_run_as_main re-points every host; a module missing from that list breaks the file after it."""
    src = inspect.getsource(__import__("test_v1_5_features"))
    assert '"_dialogs"' in src and '"_probe"' in src


# ---------------------------------------------------------------------------
# The probe logic still behaves (the parts that are pure decisions)
# ---------------------------------------------------------------------------

class ProbeApp:
    apply_probe_results = main.App.apply_probe_results

    def __init__(self, results, priority_order=("ikev2", "tcp", "udp", "stealth")):
        self.results = results
        self.priority_order = list(priority_order)
        self.toasts = []
        self.protocol_vars = {}
        self.port_vars = {}
        self.saved = 0
        self.refreshed = 0

    def toast(self, text, kind=None, ms=None):
        self.toasts.append((kind, text))

    def refresh_protocol_list(self):
        self.refreshed += 1

    def save_all_config(self):
        self.saved += 1


def _row(proto, port, status="SUCCESS"):
    return {"city": "Bucharest", "node": "No Vampires", "country": "Romania",
            "proto": proto, "port": port, "status": status, "ping": 120, "duration": 3.0, "loss": 0}


def test_a_stopped_probe_never_rewrites_the_settings():
    app = ProbeApp([_row("tcp", 443)])
    main.App.apply_probe_results(app, [_row("tcp", 443)], stopped=True)
    assert app.saved == 0, "a cancelled probe must not save a narrowed plan"
    assert app.priority_order == ["ikev2", "tcp", "udp", "stealth"]
    assert app.toasts and app.toasts[0][0] == "info"


def test_a_probe_that_found_nothing_leaves_the_settings_alone():
    app = ProbeApp([_row("tcp", 443, status="FAILURE")])
    main.App.apply_probe_results(app, [_row("tcp", 443, status="FAILURE")])
    assert app.saved == 0
    assert app.toasts and app.toasts[0][0] == "warn"


def test_an_empty_probe_list_does_nothing():
    app = ProbeApp([])
    main.App.apply_probe_results(app, [])
    assert app.saved == 0 and app.toasts == []


def test_a_winning_probe_narrows_and_saves():
    app = ProbeApp([_row("tcp", 443)])
    main.App.apply_probe_results(app, [_row("tcp", 443)])
    assert app.saved == 1
    assert app.refreshed == 1
    assert app.toasts and app.toasts[0][0] == "success"


def test_quick_find_declines_while_a_run_is_going():
    """The guard is the cheapest test of the forwarding path: no CLI call, no job."""
    class Running:
        start_quick_find = main.App.start_quick_find

        class worker:
            running = True

        def start_job(self, **kw):
            raise AssertionError("must not start a job during a run")

    main.App.start_quick_find(Running())      # returns quietly
