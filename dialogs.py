"""The app's own dialogs: the port picker, the scope picker, naming a profile, the support report.

Lifted out of main.py with the same rule as worker.py, widgets.py and views.py: colours, fonts,
i18n helpers and widget constructors are read through `host` at call time rather than imported.
A from-import of a palette entry would freeze its dark value and high contrast would never reach
these dialogs; and a test patching main.t must affect them too.

Each function takes the App instance first. main.App keeps one-line forwarders with the same names
and signatures, so callers and tests that bind `main.App.open_port_dialog` keep working.
"""

import os
import tkinter as tk
import webbrowser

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


def open_welcome_dialog(app, startup=False):
    """Opens a Plexo-inspired 3-step centered Welcome, Diagnostics & Community wizard."""
    existing = app.__dict__.get("_welcome_dialog")
    if existing is not None:
        try:
            if existing.winfo_exists():
                existing.lift()
                existing.focus_force()
                return existing
        except tk.TclError:
            pass

    d = ctk.CTkToplevel(app)
    app._welcome_dialog = d
    d.title(host.vis(host.t("welcome_title")))
    host.place_dialog(d, app, 600, 445, top=None)
    d.resizable(False, False)

    shell = ctk.CTkFrame(d, fg_color=host.CARD, corner_radius=14, border_width=1, border_color=host.BORDER_2)
    shell.pack(fill="both", expand=True, padx=14, pady=14)
    shell.grid_rowconfigure(0, weight=1)
    shell.grid_columnconfigure(0, weight=1)

    body = host.frame(shell, fg_color=host.CARD)
    body.grid(row=0, column=0, sticky="nsew", padx=24, pady=(20, 10))
    body.grid_rowconfigure(0, weight=1)
    body.grid_columnconfigure(0, weight=1)

    repo_url = getattr(host, "REPO_URL", "https://github.com/Ah-madadi/TunnelScout")
    diag_var = ctk.BooleanVar(value=bool(app.config_data.get("diagnostics_opt_in", True)))
    dont_show = ctk.BooleanVar(value=False)
    d._dont_show_var = dont_show
    d._diag_var = diag_var

    # --- Slide 1: 6-tile feature overview (Plexo style) ---
    s1 = host.frame(body, fg_color=host.CARD)
    head1 = host.frame(s1, fg_color=host.CARD)
    head1.pack(fill="x")
    host.label(head1, host.t("welcome_head", v=host.APP_VERSION), 17, bold=True).pack(anchor=host.a_start())
    host.label(head1, host.t("welcome_subtitle"), 12, host.MUTED).pack(anchor=host.a_start(), pady=(3, 12))

    grid1 = host.frame(s1, fg_color=host.CARD)
    grid1.pack(fill="x")
    grid1.grid_columnconfigure((0, 1), weight=1, uniform="wtile")
    tiles = (
        ("⚡", "welcome_f1_title", "welcome_f1_desc"),
        ("📶", "welcome_f2_title", "welcome_f2_desc"),
        ("✦", "welcome_f3_title", "welcome_f3_desc"),
        ("🛡", "welcome_f4_title", "welcome_f4_desc"),
        ("★", "welcome_f5_title", "welcome_f5_desc"),
        ("⊞", "welcome_f6_title", "welcome_f6_desc"),
    )
    for idx, (glyph, kt, kd) in enumerate(tiles):
        r, c = divmod(idx, 2)
        tile = host.frame(grid1, fg_color=host.CARD)
        tile.grid(row=r, column=host.gcol(c, 2), sticky="nsew",
                  padx=host.pads(0, 14) if c == 0 else host.pads(8, 0), pady=(0, 12))
        badge = ctk.CTkFrame(tile, width=32, height=32, corner_radius=8,
                             fg_color=host.INPUT, border_width=1, border_color=host.BORDER_2)
        badge.pack(side=host.start(), padx=host.pads(0, 10), anchor="n", pady=2)
        badge.pack_propagate(False)
        ctk.CTkLabel(badge, text=glyph, font=host.sans(13), text_color=host.ACCENT).place(
            relx=0.5, rely=0.5, anchor="center")
        tcol = host.frame(tile, fg_color=host.CARD)
        tcol.pack(side=host.start(), fill="x", expand=True)
        host.label(tcol, host.t(kt), 12, bold=True).pack(anchor=host.a_start())
        host.label(tcol, host.t(kd), 11, host.MUTED, wraplength=200).pack(anchor=host.a_start(), pady=(1, 0))

    host.label(s1, host.t("welcome_slide1_note"), 11, host.TEXT_2, wraplength=510).pack(
        anchor=host.a_start(), pady=(6, 0))

    # --- Slide 2: Diagnostics & anonymized support reports ---
    s2 = host.frame(body, fg_color=host.CARD)
    host.label(s2, host.t("welcome_diag_title"), 17, bold=True).pack(anchor=host.a_start(), pady=(0, 14))
    opt_row = host.frame(s2, fg_color=host.CARD)
    opt_row.pack(fill="x")
    host.label(opt_row, host.t("welcome_diag_toggle"), 13, bold=True).pack(side=host.start())
    ctk.CTkSwitch(
        opt_row, text="", variable=diag_var, width=40, switch_width=36, switch_height=20,
        progress_color=host.GOOD, button_color=host.TEXT, fg_color=host.BORDER_2,
    ).pack(side=host.end())
    host.label(s2, host.t("welcome_diag_desc"), 12, host.MUTED, wraplength=510).pack(
        anchor=host.a_start(), pady=(6, 12))

    details_open = [False]
    details_box = ctk.CTkFrame(s2, fg_color=host.INPUT, corner_radius=9, border_width=1, border_color=host.BORDER)
    for key in ("welcome_diag_item1", "welcome_diag_item2", "welcome_diag_item3", "welcome_diag_item4"):
        host.label(details_box, f"•  {host.t(key)}", 11, host.TEXT_2, wraplength=480).pack(
            anchor=host.a_start(), padx=12, pady=2)

    def toggle_details():
        details_open[0] = not details_open[0]
        arrow = "▼" if details_open[0] else "▶"
        btn_details.configure(text=f"{arrow}  {host.t('welcome_diag_whats_sent')}")
        if details_open[0]:
            details_box.pack(fill="x", pady=(6, 8), after=btn_details)
        else:
            details_box.pack_forget()

    btn_details = ctk.CTkButton(
        s2, text=f"▶  {host.t('welcome_diag_whats_sent')}", command=toggle_details,
        height=24, fg_color="transparent", hover_color=host.HOVER, text_color=host.TEXT,
        anchor=host.a_start(), font=host.sans(12, True),
    )
    btn_details.pack(fill="x", anchor=host.a_start())

    diag_actions = host.frame(s2, fg_color=host.CARD)
    diag_actions.pack(fill="x", pady=(12, 6))
    host.ghost_button(
        diag_actions, host.t("welcome_diag_save"), lambda: app.export_support_report(),
        width=max(145, app.text_width(host.t("welcome_diag_save"), host.sans(11)) + 28), height=32,
        font=host.sans(11),
    ).pack(side=host.start(), padx=host.pads(0, 8))
    host.ghost_button(
        diag_actions, host.t("welcome_diag_issue"),
        lambda: webbrowser.open(f"{repo_url}/issues/new"),
        width=max(145, app.text_width(host.t("welcome_diag_issue"), host.sans(11)) + 28), height=32,
        font=host.sans(11),
    ).pack(side=host.start())
    host.label(s2, host.t("welcome_diag_footer"), 11, host.MUTED, wraplength=510).pack(
        anchor=host.a_start(), pady=(8, 0))

    # --- Slide 3: Thank you & links ---
    s3 = host.frame(body, fg_color=host.CARD)
    trow = host.frame(s3, fg_color=host.CARD)
    trow.pack(fill="x", pady=(0, 12))
    host.label(trow, host.t("welcome_thanks_title"), 17, bold=True).pack(side=host.start())
    ctk.CTkLabel(trow, text=" ♥", font=host.sans(16), text_color=host.BAD).pack(side=host.start())
    host.label(s3, host.t("welcome_thanks_body"), 12, host.TEXT_2, wraplength=515).pack(
        anchor=host.a_start(), pady=(0, 16))

    pills = host.frame(s3, fg_color=host.CARD)
    pills.pack(fill="x", pady=(0, 12))

    def on_star():
        try:
            webbrowser.open(repo_url)
        except Exception:
            pass
        btn_star.configure(text=host.t("welcome_starred_thanks"), fg_color=host.GOOD_SOFT,
                           border_color=host.GOOD, text_color=host.GOOD_TEXT)

    def on_copy():
        try:
            app.clipboard_clear()
            app.clipboard_append(repo_url)
        except Exception:
            pass
        app.toast(host.t("welcome_support_copied"), "success", ms=3000)

    btn_star = host.ghost_button(
        pills, f"★  {host.t('welcome_star_btn')}", on_star,
        width=max(126, app.text_width(host.t("welcome_star_btn"), host.sans(11)) + 40), height=32,
        font=host.sans(11, True), fg_color=host.INPUT,
    )
    btn_star.pack(side=host.start(), padx=host.pads(0, 8))
    host.ghost_button(
        pills, f"💬  {host.t('welcome_ideas_btn')}", lambda: webbrowser.open(f"{repo_url}/issues"),
        width=max(115, app.text_width(host.t("welcome_ideas_btn"), host.sans(11)) + 40), height=32,
        font=host.sans(11), fg_color=host.INPUT,
    ).pack(side=host.start(), padx=host.pads(0, 8))
    host.ghost_button(
        pills, f"📋  {host.t('welcome_support_btn')}", on_copy,
        width=max(130, app.text_width(host.t("welcome_support_btn"), host.sans(11)) + 40), height=32,
        font=host.sans(11), fg_color=host.INPUT,
    ).pack(side=host.start())

    # --- Footer: progress dots + opt-out checkbox + Back / Next ---
    host.divider(shell).grid(row=1, column=0, sticky="ew")
    foot = host.frame(shell, fg_color=host.CARD)
    foot.grid(row=2, column=0, sticky="ew", padx=24, pady=12)

    dots_row = host.frame(foot, fg_color=host.CARD)
    dots_row.pack(side=host.start())
    step_dots = []
    for _ in range(3):
        dot = ctk.CTkFrame(dots_row, width=7, height=7, corner_radius=4, fg_color=host.DIM)
        dot.pack(side=host.start(), padx=3)
        step_dots.append(dot)

    ctk.CTkCheckBox(
        foot, text=host.vis(host.t("welcome_dont_show")), variable=dont_show, font=host.sans(11),
        text_color=host.MUTED, checkbox_width=16, checkbox_height=16,
        fg_color=host.ACCENT, hover_color=host.ACCENT_HOVER, border_color=host.DIM,
        checkmark_color=host.ON_ACCENT, border_width=2, corner_radius=4,
    ).pack(side=host.start(), padx=host.pads(14, 0))

    def close_welcome():
        try:
            app.config_data["welcome_seen"] = bool(dont_show.get())
            app.config_data["diagnostics_opt_in"] = bool(diag_var.get())
            if hasattr(app, "save_all_config") and callable(app.save_all_config):
                host.ConfigManager.save_config(app.config_data)
        except Exception:
            pass
        try:
            d.grab_release()
        except Exception:
            pass
        try:
            d.destroy()
        except Exception:
            pass

    btn_primary = host.primary_button(
        foot, host.t("welcome_next"), lambda: None,
        width=max(108, app.text_width(host.t("welcome_start_btn"), host.sans(12, True)) + 30), height=34,
    )
    btn_primary.pack(side=host.end())
    btn_back = host.ghost_button(
        foot, host.t("welcome_back"), lambda: None,
        width=max(76, app.text_width(host.t("welcome_back"), host.sans(12)) + 24), height=34,
        fg_color=host.INPUT,
    )

    slides = (s1, s2, s3)
    idx_box = [0]

    def show_slide(idx):
        idx_box[0] = max(0, min(2, idx))
        for si, frame_w in enumerate(slides):
            if si == idx_box[0]:
                frame_w.grid(row=0, column=0, sticky="nsew")
            else:
                frame_w.grid_remove()
        for di, dot in enumerate(step_dots):
            dot.configure(fg_color=host.TEXT if di == idx_box[0] else host.DIM)
        if idx_box[0] > 0:
            btn_back.pack(side=host.end(), padx=host.pads(0, 8))
        else:
            btn_back.pack_forget()
        if idx_box[0] < 2:
            btn_primary.configure(text=host.t("welcome_next"),
                                  command=lambda: show_slide(idx_box[0] + 1))
        else:
            btn_primary.configure(text=host.t("welcome_start_btn"), command=close_welcome)

    btn_back.configure(command=lambda: show_slide(idx_box[0] - 1))
    show_slide(0)

    d.protocol("WM_DELETE_WINDOW", close_welcome)
    d.bind("<Escape>", lambda _e: close_welcome())
    d._show_slide = show_slide
    d._close_welcome = close_welcome
    return d
