"""The bundled Persian font must actually reach Tk, in source and in a frozen build.

Vazirmatn ships with the app because Tk splices in a fallback font at a missing glyph - which is
what reorders Persian text mid-line. The failure this guards against is silent: if the files are
missing from the bundle, init_fonts() quietly falls back to Segoe UI and everything still "works",
just with the RTL bug back.
"""
import os

import pytest

import main


def test_the_fonts_ship_with_the_app():
    folder = main._font_dir()
    assert os.path.isdir(folder), f"font folder missing: {folder}"
    names = {n.lower() for n in os.listdir(folder)}
    for face in ("vazirmatn-regular.ttf", "vazirmatn-medium.ttf", "vazirmatn-bold.ttf"):
        assert face in names, f"{face} must ship; found {sorted(names)}"


def test_registering_the_font_returns_every_file():
    loaded = main._register_bundled_fonts()
    assert len(loaded) == 3, f"expected three faces, registered {loaded}"
    assert all(p.lower().endswith(".ttf") for p in loaded)


def test_init_fonts_picks_vazirmatn_for_farsi():
    if _no_real_tk():
        pytest.skip("needs a real Tk")
    import tkinter as tk

    prev_lang, prev_sans = main.i18n.LANG, main.SANS
    root = None
    try:
        root = tk.Tk()
    except Exception as e:            # Tk allows one root per process, and a UI module owns it
        pytest.skip(f"no Tk root available in this process: {type(e).__name__}")
    try:
        root.withdraw()
        main.i18n.LANG = "fa"
        main.init_fonts(root)
        assert main.SANS.startswith("Vazirmatn"), \
            f"Farsi must resolve to the bundled font, got {main.SANS!r}"
    finally:
        main.i18n.LANG = prev_lang
        main.SANS = prev_sans
        if root is not None:
            root.destroy()


def test_english_keeps_its_own_font():
    if _no_real_tk():
        pytest.skip("needs a real Tk")
    import tkinter as tk

    prev_lang, prev_sans = main.i18n.LANG, main.SANS
    root = None
    try:
        root = tk.Tk()
    except Exception as e:            # Tk allows one root per process, and a UI module owns it
        pytest.skip(f"no Tk root available in this process: {type(e).__name__}")
    try:
        root.withdraw()
        main.i18n.LANG = "en"
        main.init_fonts(root)
        assert not main.SANS.startswith("Vazirmatn"), \
            "the Persian face is for Farsi; English keeps the platform UI font"
    finally:
        main.i18n.LANG = prev_lang
        main.SANS = prev_sans
        if root is not None:
            root.destroy()


def _no_real_tk():
    """True when this process cannot build a Tk root.

    tests/conftest.py replaces tkinter with a stub whenever the real one is unusable (and the
    headless CI run forces it), so a bare Tk() here would fail for a reason that has nothing to
    do with fonts. The file-level assertions above still run everywhere.
    """
    import sys
    tk = sys.modules.get("tkinter")
    if tk is None or getattr(tk, "__file__", None) is None:
        return True
    return sys.platform.startswith("linux") and not os.environ.get("DISPLAY")
