"""Test setup.

main.py imports tkinter and customtkinter at module level. The tests only exercise the non-GUI logic and never
create a window, so on machines without Tk or a display (CI runners, containers) those two modules are replaced
by tiny stand-ins before main.py is imported.
"""
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _stub_gui():
    for name in ("tkinter", "tkinter.filedialog", "tkinter.messagebox", "tkinter.ttk", "tkinter.font",
                 "customtkinter"):
        sys.modules[name] = types.ModuleType(name)
    tk = sys.modules["tkinter"]
    for sub in ("filedialog", "messagebox", "ttk", "font"):
        setattr(tk, sub, sys.modules[f"tkinter.{sub}"])

    class Widget:
        def __init__(self, *args, **kwargs):
            pass

        def configure(self, *args, **kwargs):
            pass

        def after(self, *args, **kwargs):
            return None

        def after_cancel(self, *args, **kwargs):
            pass

        def state(self, *args, **kwargs):
            return "normal"

    # Code that guards a destroyed widget catches this; a stub without it turns a handled
    # TclError into an AttributeError on the stub module itself.
    class TclError(Exception):
        pass

    tk.TclError = TclError

    for cls in ("Entry", "Text"):
        setattr(tk, cls, type(cls, (Widget,), {}))
    sys.modules["tkinter.ttk"].Entry = type("Entry", (Widget,), {})
    sys.modules["tkinter.filedialog"].asksaveasfilename = lambda **k: ""
    sys.modules["tkinter.filedialog"].askopenfilename = lambda **k: ""
    sys.modules["tkinter.messagebox"].askyesno = lambda *a, **k: False
    sys.modules["tkinter.font"].families = lambda root=None: ()

    ctk = sys.modules["customtkinter"]
    for cls in ("CTk", "CTkToplevel", "CTkLabel", "CTkButton", "CTkEntry", "CTkTextbox",
                "CTkFrame", "CTkProgressBar", "CTkScrollableFrame", "CTkCheckBox", "CTkSwitch",
                "CTkSegmentedButton", "CTkComboBox"):
        setattr(ctk, cls, type(cls, (Widget,), {}))
    ctk.set_appearance_mode = ctk.set_default_color_theme = lambda *args, **kwargs: None


try:
    import customtkinter  # noqa: F401
    import tkinter  # noqa: F401
except ImportError:
    _stub_gui()


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _never_touch_the_users_files(tmp_path, monkeypatch):
    """Every test runs against temp paths for the app's data files.

    A test once opened the real windscribe_results.db and called clear_db(), deleting a user's
    recorded results. Redirecting these for ALL tests makes that class of mistake impossible instead
    of relying on each test remembering to do it.
    """
    import main
    monkeypatch.setattr(main, "DB_FILE", str(tmp_path / "windscribe_results.db"))
    monkeypatch.setattr(main, "CONFIG_FILE", str(tmp_path / "config.json"))
    monkeypatch.setattr(main, "LOG_FILE", str(tmp_path / "tunnelscout.log"))
    monkeypatch.setattr(main, "REPORTS_DIR", str(tmp_path / "reports"))


@pytest.fixture(scope="session")
def real_app():
    """One real App for the whole session, for the UI tests.

    Tk does not survive its root being destroyed and rebuilt inside one process: the second App()
    raises TclError, and it only shows when two UI modules run together. One window, reused.
    """
    import os
    import sys
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        pytest.skip("building a real Tk window needs a display")
    import main as m
    original_load = m.ConfigManager.load_config
    m.ConfigManager.load_config = staticmethod(lambda: {
        "saved_profiles": {}, "last_settings": m.ConfigManager.default_settings(),
        "cli_path": "", "window": "", "sidebar_open": True, "language": "en"})
    try:
        window = m.App()
    finally:
        # Restore immediately: the stub is only there so App() starts from a clean slate. Leaving it in
        # place for the whole session made an unrelated save/load round-trip test read the stub and fail -
        # it passed alone and failed in a full run, which is how this was found.
        m.ConfigManager.load_config = original_load
    window.geometry("1280x860+-4000+-4000")
    window.update()
    yield window
    try:
        window.destroy()
    except Exception:
        pass
