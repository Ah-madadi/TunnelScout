"""The app's own dialogs: the port picker, the scope picker, naming a profile, the support report.

Lifted out of main.py with the same rule as worker.py, widgets.py and views.py: colours, fonts,
i18n helpers and widget constructors are read through `host` at call time rather than imported.
A from-import of a palette entry would freeze its dark value and high contrast would never reach
these dialogs; and a test patching main.t must affect them too.

Each function takes the App instance first. main.App keeps one-line forwarders with the same names
and signatures, so callers and tests that bind `main.App.open_port_dialog` keep working.
"""

import os
import threading

import customtkinter as ctk
from tkinter import filedialog

import diagnostics as diag


host = None     # set by main.py to the main module itself


def export_support_report(app):
    """Writes a single diagnostic bundle (route yield summary + recent log) to disk."""
    path = filedialog.asksaveasfilename(
        parent=app, title=host.t("support_report"), defaultextension=".txt",
        initialfile="tunnelscout-support.txt",
        filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
    if not path:
        return
    try:
        report = diag.build_support_report(host.APP_NAME, host.APP_VERSION, host.LOG_FILE)
        with open(path, "w", encoding="utf-8") as f:
            f.write(report)
    except OSError as e:
        app.toast(host.t("support_failed", e=str(e)), "error", ms=3600)
        return
    app.toast(host.t("support_saved", f=os.path.basename(path)), "success", ms=3000)


def open_location_picker(app):
    """Opens the scope picker, or raises the one already open."""
    if app._picker is not None and app._picker.winfo_exists():
        app._picker.focus()
        return
    if not app.locations:
        app.toast(host.t("no_list_toast"), "warn", action=app.update_locations,
                  action_text=host.t("download"), ms=7000)
        return
    app._picker = host.LocationPicker(app, app.locations, app.selected_keys,
                                      app.on_locations_chosen)


def open_port_dialog(app, proto):
    """Per-protocol port list, with select-all/select-none and one Done button."""
    dialog = ctk.CTkToplevel(app)
    dialog.title(host.vis(host.t("ports_title", p=host.PROTO_NAMES[proto])))
    host.place_dialog(dialog, app, 320, 480, top=120)
    dialog.resizable(False, True)

    def set_all(value):
        for v in app.port_vars[proto].values():
            v.set(value)

    host.label(dialog, host.t("ports_title", p=host.PROTO_NAMES[proto]), 16,
               bold=True).pack(fill="x", padx=18, pady=(16, 0))
    host.label(dialog, host.t("ports_hint"), 11, host.MUTED,
               wraplength=280).pack(fill="x", padx=18)
    top = host.frame(dialog)
    top.pack(fill="x", padx=18, pady=(10, 0))
    host.ghost_button(top, host.t("select_all"), lambda: set_all(True),
                      width=app.text_width(host.t("select_all"), host.sans(12)) + 28,
                      height=28).pack(side=host.start())
    host.ghost_button(top, host.t("select_none"), lambda: set_all(False),
                      width=app.text_width(host.t("select_none"), host.sans(12)) + 28,
                      height=28).pack(side=host.start(), padx=6)

    scroll = ctk.CTkScrollableFrame(dialog, fg_color=host.CARD, corner_radius=10,
                                    border_width=1, border_color=host.BORDER)
    scroll.pack(fill="both", expand=True, padx=18, pady=10)
    for port, var in app.port_vars[proto].items():
        ctk.CTkCheckBox(scroll, text=str(port), variable=var, font=host.mono(12),
                        checkbox_width=18, checkbox_height=18, fg_color=host.ACCENT,
                        hover_color=host.ACCENT_HOVER, border_color=host.DIM,
                        checkmark_color=host.ON_ACCENT, border_width=2,
                        corner_radius=4).pack(anchor=host.a_start(), pady=5, padx=10)

    def done():
        app.update_summary(proto)
        app.update_scope_preview(user_change=True)
        dialog.grab_release()
        dialog.destroy()

    dialog.protocol("WM_DELETE_WINDOW", done)
    dialog.bind("<Escape>", lambda _e: done())
    dialog.bind("<Return>", lambda _e: done())
    host.primary_button(dialog, host.t("done"), done, height=36).pack(fill="x", padx=18, pady=(0, 16))


def ask_profile_name(app):
    """Asks for a profile name, prefilled with the current one unless it is Manual."""
    d = ctk.CTkToplevel(app)
    d.title(host.vis(host.t("save_profile")))
    host.place_dialog(d, app, 380, 210, top=140)
    d.resizable(False, False)
    host.label(d, host.t("save_profile"), 16, bold=True).pack(fill="x", padx=18, pady=(16, 0))
    host.label(d, host.t("save_profile_hint"), 11, host.MUTED,
               wraplength=340).pack(fill="x", padx=18)
    e = host.entry(d, height=38, size=13, placeholder_text=host.t("profile_name"))
    e.pack(fill="x", padx=18, pady=(12, 0))
    if app.current_profile_name != "Manual":
        e.insert(0, app.current_profile_name)

    def ok():
        name = e.get().strip()
        if not name:
            e.configure(border_color=host.BAD)
            return
        d.grab_release()
        d.destroy()
        app.save_profile(name)

    row = host.frame(d)
    row.pack(fill="x", padx=18, pady=14)
    host.primary_button(row, host.t("save"), ok,
                        width=max(90, app.text_width(host.t("save"), host.sans(13, True)) + 32),
                        height=34).pack(side=host.end())
    host.ghost_button(row, host.t("cancel"), d.destroy,
                      width=max(80, app.text_width(host.t("cancel"), host.sans(12)) + 28),
                      height=34).pack(side=host.end(), padx=host.pads(0, 8))
    e.bind("<Return>", lambda _e: ok())
    d.bind("<Escape>", lambda _e: d.destroy())
    d.after(200, e.focus_set)

def open_amneziawg_dialog(app):
    """Shows the anti-censorship presets the client reports, read off the UI thread.

    The CLI call can take seconds on a cold engine, so the window opens first with a placeholder
    and the list is filled in when the read comes back. Building it the other way round froze the
    window before it was ever drawn.
    """
    dialog = ctk.CTkToplevel(app)
    dialog.title(host.vis(host.t("awg_title")))
    host.place_dialog(dialog, app, 420, 440, top=120)
    dialog.resizable(False, True)

    host.label(dialog, host.t("awg_title"), 16, bold=True).pack(fill="x", padx=18, pady=(16, 0))
    host.label(dialog, host.t("awg_tip"), 11, host.MUTED,
               wraplength=380).pack(fill="x", padx=18, pady=(4, 0))

    body = ctk.CTkScrollableFrame(dialog, fg_color=host.CARD, corner_radius=10,
                                  border_width=1, border_color=host.BORDER)
    body.pack(fill="both", expand=True, padx=18, pady=10)
    placeholder = host.label(body, host.t("awg_loading"), 11, host.MUTED)
    placeholder.pack(anchor=host.a_start(), padx=10, pady=8)

    def show(presets):
        """Runs on the Tk thread, via app.post, once the CLI has answered."""
        if not dialog.winfo_exists():
            return
        placeholder.destroy()
        if not presets:
            host.label(body, host.t("awg_empty"), 11, host.MUTED,
                       wraplength=340).pack(anchor=host.a_start(), padx=10, pady=8)
            return
        for line in presets:
            row = host.frame(body, fg_color=host.CARD)
            row.pack(fill="x", padx=6, pady=2)
            host.label(row, line, 12).pack(anchor=host.a_start(), padx=4)

    def work():
        try:
            presets = app.worker.read_amneziawg_presets()
        except Exception:
            presets = []
        app.post(show, presets)

    threading.Thread(target=work, daemon=True).start()

    def close():
        dialog.grab_release()
        dialog.destroy()

    dialog.protocol("WM_DELETE_WINDOW", close)
    dialog.bind("<Escape>", lambda _e: close())
    host.primary_button(dialog, host.t("close"), close, height=36).pack(fill="x", padx=18, pady=(0, 16))
