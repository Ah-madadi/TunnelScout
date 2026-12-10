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
    """Opens a compact Plexo-inspired Welcome, GitHub Star & Support modal."""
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
    host.place_dialog(d, app, 540, 520, top=60)
    d.resizable(False, False)

    hero = ctk.CTkFrame(d, fg_color=host.REC_BG, corner_radius=12, border_width=1, border_color=host.REC_LINE)
    hero.pack(fill="x", padx=20, pady=(18, 12))
    hero_row = host.frame(hero, fg_color=host.REC_BG)
    hero_row.pack(fill="x", padx=16, pady=14)

    logo_path = host._icon_path("logo_52.png")
    if os.path.isfile(logo_path):
        try:
            d._logo_img = tk.PhotoImage(file=logo_path)
            tk.Label(hero_row, image=d._logo_img, bg=host.REC_BG, bd=0, highlightthickness=0).pack(
                side=host.start(), padx=host.pads(0, 14)
            )
        except tk.TclError:
            pass

    head_txt = host.frame(hero_row, fg_color=host.REC_BG)
    head_txt.pack(side=host.start(), fill="x", expand=True)
    title_line = host.frame(head_txt, fg_color=host.REC_BG)
    title_line.pack(fill="x")
    host.label(title_line, host.t("welcome_title"), 17, bold=True).pack(side=host.start())
    badge = ctk.CTkLabel(
        title_line, text=f"  v{host.APP_VERSION}  ", font=host.mono(10, True),
        fg_color=host.CHIP, text_color=host.CHIP_TEXT, corner_radius=8, height=20,
    )
    badge.pack(side=host.start(), padx=host.pads(8, 0))
    host.label(head_txt, host.t("welcome_subtitle"), 12, host.TEXT_2, wraplength=390).pack(
        anchor=host.a_start(), pady=(4, 0)
    )

    # Three crisp value highlights instead of a wall of text.
    features = ctk.CTkFrame(d, fg_color=host.CARD, corner_radius=12, border_width=1, border_color=host.BORDER)
    features.pack(fill="x", padx=20, pady=(0, 12))
    for i, (tk_title, tk_desc) in enumerate((
        ("welcome_f1_title", "welcome_f1_desc"),
        ("welcome_f2_title", "welcome_f2_desc"),
        ("welcome_f3_title", "welcome_f3_desc"),
    )):
        row = host.frame(features, fg_color=host.CARD)
        row.pack(fill="x", padx=14, pady=(10 if i == 0 else 4, 10 if i == 2 else 4))
        dot = ctk.CTkFrame(row, fg_color=host.ACCENT, width=8, height=8, corner_radius=4)
        dot.pack(side=host.start(), padx=host.pads(0, 10), pady=(5, 0), anchor="n")
        col = host.frame(row, fg_color=host.CARD)
        col.pack(side=host.start(), fill="x", expand=True)
        host.label(col, host.t(tk_title), 12, bold=True).pack(anchor=host.a_start())
        host.label(col, host.t(tk_desc), 11, host.MUTED, wraplength=445).pack(anchor=host.a_start())

    # Dual open-source call-to-action cards (Star + Support/Share).
    cards = host.frame(d)
    cards.pack(fill="x", padx=20, pady=(0, 14))
    cards.grid_columnconfigure((0, 1), weight=1, uniform="wcard")

    star_card = ctk.CTkFrame(cards, fg_color=host.ICON_BOX, corner_radius=12,
                             border_width=1, border_color=host.ACCENT_LINE)
    star_card.grid(row=0, column=host.gcol(0, 2), sticky="nsew", padx=host.pads(0, 6))
    host.label(star_card, host.t("welcome_star_title"), 13, bold=True).pack(anchor=host.a_start(), padx=14, pady=(12, 2))
    host.label(star_card, host.t("welcome_star_desc"), 11, host.TEXT_2, wraplength=215).pack(
        anchor=host.a_start(), padx=14
    )

    sup_card = ctk.CTkFrame(cards, fg_color=host.INPUT, corner_radius=12,
                            border_width=1, border_color=host.BORDER_2)
    sup_card.grid(row=0, column=host.gcol(1, 2), sticky="nsew", padx=host.pads(6, 0))
    host.label(sup_card, host.t("welcome_support_title"), 13, bold=True).pack(anchor=host.a_start(), padx=14, pady=(12, 2))
    host.label(sup_card, host.t("welcome_support_desc"), 11, host.TEXT_2, wraplength=215).pack(
        anchor=host.a_start(), padx=14
    )

    repo_url = getattr(host, "REPO_URL", "https://github.com/Ah-madadi/TunnelScout")
    support_url = getattr(host, "SUPPORT_URL", "")

    def on_star():
        try:
            webbrowser.open(repo_url)
        except Exception:
            pass
        btn_star.configure(text=host.vis(host.t("welcome_starred_thanks")), fg_color=host.GOOD_SOFT,
                           border_color=host.GOOD, text_color=host.GOOD_TEXT)

    def on_support():
        if support_url:
            try:
                webbrowser.open(support_url)
            except Exception:
                pass
        else:
            try:
                app.clipboard_clear()
                app.clipboard_append(repo_url)
            except Exception:
                pass
            app.toast(host.t("welcome_support_copied"), "success", ms=3200)

    btn_star = ctk.CTkButton(
        star_card, text=host.vis(host.t("welcome_star_btn")), command=on_star, height=32, corner_radius=8,
        fg_color=host.ACCENT_SOFT, hover_color=host.HOVER, border_width=1,
        border_color=host.ACCENT_LINE, text_color=host.TEXT, font=host.sans(12, True),
    )
    btn_star.pack(fill="x", padx=14, pady=(10, 12))

    btn_support = ctk.CTkButton(
        sup_card, text=host.vis(host.t("welcome_support_btn")), command=on_support, height=32, corner_radius=8,
        fg_color=host.WARN_SOFT, hover_color="#332B15", border_width=1,
        border_color=host.WARN, text_color=host.WARN_TEXT, font=host.sans(12, True),
    )
    btn_support.pack(fill="x", padx=14, pady=(10, 12))

    # Footer: don't-show toggle (always starts unchecked unless explicitly ticked by user).
    foot = host.frame(d)
    foot.pack(fill="x", padx=20, pady=(0, 16))
    dont_show = ctk.BooleanVar(value=False)
    d._dont_show_var = dont_show
    ctk.CTkCheckBox(
        foot, text=host.vis(host.t("welcome_dont_show")), variable=dont_show, font=host.sans(11),
        text_color=host.TEXT_2, checkbox_width=18, checkbox_height=18,
        fg_color=host.ACCENT, hover_color=host.ACCENT_HOVER, border_color=host.DIM,
        checkmark_color=host.ON_ACCENT, border_width=2, corner_radius=4,
    ).pack(side=host.start())

    def close_welcome():
        try:
            app.config_data["welcome_seen"] = bool(dont_show.get())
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

    host.primary_button(
        foot, host.t("welcome_start_btn"), close_welcome,
        width=max(115, app.text_width(host.t("welcome_start_btn"), host.sans(12, True)) + 34), height=36,
    ).pack(side=host.end())

    d.protocol("WM_DELETE_WINDOW", close_welcome)
    d.bind("<Escape>", lambda _e: close_welcome())
    d.bind("<Return>", lambda _e: close_welcome())
    d._close_welcome = close_welcome
    return d
