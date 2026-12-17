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


def open_feedback_dialog(app):
    """Send bug reports or suggestions straight to the maintainer via Telegram without needing GitHub."""
    d = ctk.CTkToplevel(app)
    d.title(host.vis(host.t("feedback_title")))
    host.place_dialog(d, app, 480, 456, top=80)
    d.resizable(False, False)
    d.configure(fg_color=host.CARD)
    d.transient(app)
    d.grab_set()
    host.tint_titlebar(d, host.CARD, host.TEXT)

    d.grid_columnconfigure(0, weight=1)
    d.grid_rowconfigure(0, weight=1)

    wrap = host.frame(d, fg_color=host.CARD)
    wrap.grid(row=0, column=0, sticky="nsew", padx=22, pady=(18, 12))

    # Header with accent icon badge
    head = host.frame(wrap, fg_color=host.CARD)
    head.pack(fill="x", pady=(0, 12))
    badge = ctk.CTkFrame(head, width=38, height=38, corner_radius=10,
                         fg_color=host.ACCENT_SOFT, border_width=1, border_color=host.ACCENT_LINE)
    badge.pack(side=host.start(), padx=host.pads(0, 12))
    badge.pack_propagate(False)
    ctk.CTkLabel(badge, text="💬", font=host.sans(15), text_color=host.ACCENT).place(
        relx=0.5, rely=0.5, anchor="center")
    htext = host.frame(head, fg_color=host.CARD)
    htext.pack(side=host.start(), fill="x", expand=True)
    host.label(htext, host.t("feedback_title"), 16, bold=True).pack(anchor=host.a_start())
    host.label(htext, host.t("feedback_hint"), 11, host.MUTED, wraplength=378).pack(
        anchor=host.a_start(), pady=(2, 0))

    # Category selector pills
    type_keys = ["feedback_type_idea", "feedback_type_bug", "feedback_type_other"]
    type_map = {host.vis(host.t(k)): k.replace("feedback_type_", "") for k in type_keys}
    type_vals = [host.vis(host.t(k)) for k in (type_keys[::-1] if host.i18n.RTL else type_keys)]
    seg_type = ctk.CTkSegmentedButton(
        wrap, values=type_vals, height=30, font=host.sans(11, True),
        fg_color=host.DEEP, selected_color=host.SEG_SELECTED, selected_hover_color=host.SEG_HOVER,
        unselected_color=host.DEEP, unselected_hover_color=host.HOVER,
        text_color=host.TEXT, corner_radius=8,
    )
    seg_type.set(host.vis(host.t("feedback_type_idea")))
    seg_type.pack(fill="x", pady=(0, 12))

    host.label(wrap, host.t("feedback_msg_label"), 11, host.TEXT_2, bold=True).pack(anchor=host.a_start())
    msg_box = ctk.CTkTextbox(
        wrap, height=130, corner_radius=9, border_width=1, border_color=host.BORDER_2,
        fg_color=host.DEEP, text_color=host.TEXT, font=host.sans(12), wrap="word",
    )
    msg_box.pack(fill="x", pady=(5, 12))

    host.label(wrap, host.t("feedback_contact_label"), 11, host.TEXT_2, bold=True).pack(anchor=host.a_start())
    contact_entry = host.entry(wrap, height=34, size=11, rtl_text=False, fg_color=host.DEEP,
                               placeholder_text="@username / name@example.com")
    contact_entry.pack(fill="x", pady=(5, 2))

    host.divider(d).grid(row=1, column=0, sticky="ew")
    foot = host.frame(d, fg_color=host.CARD)
    foot.grid(row=2, column=0, sticky="ew", padx=22, pady=12)

    repo_url = getattr(host, "REPO_URL", "https://github.com/Ah-madadi/TunnelScout")
    host.ghost_button(
        foot, "GitHub Issues", lambda: webbrowser.open(f"{repo_url}/issues"),
        width=118, height=36, font=host.sans(11), fg_color=host.INPUT,
    ).pack(side=host.start())

    def send():
        text = msg_box.get("1.0", "end").strip()
        if not text:
            app.toast(host.t("feedback_empty"), "warn", ms=2600)
            msg_box.focus_set()
            return
        contact = contact_entry.get().strip()
        category = type_map.get(seg_type.get(), "idea")
        btn_send.configure(state="disabled", text=host.t("feedback_sending"))

        def done(ok, _err):
            try:
                if d.winfo_exists():
                    if ok:
                        d.destroy()
                    else:
                        btn_send.configure(state="normal", text=host.t("feedback_send"))
            except Exception:
                pass
            app.toast(host.t("feedback_sent" if ok else "feedback_failed"),
                      "success" if ok else "warn", ms=4200)

        extra = {"category": category, "message": text[:1900]}
        if contact:
            extra["contact"] = contact[:120]
        sent = False
        if callable(getattr(type(app), "send_telemetry_async", None)):
            sent = bool(app.send_telemetry_async("feedback", extra=extra, force=True, on_done=done))
        if not sent:
            btn_send.configure(state="normal", text=host.t("feedback_send"))
            app.toast(host.t("feedback_failed"), "warn", ms=4200)

    btn_send = host.primary_button(
        foot, host.t("feedback_send"), send,
        width=max(96, app.text_width(host.t("feedback_send"), host.sans(12, True)) + 28), height=36,
    )
    btn_send.pack(side=host.end())
    host.ghost_button(
        foot, host.t("cancel"), d.destroy,
        width=82, height=36, fg_color=host.INPUT,
    ).pack(side=host.end(), padx=host.pads(0, 8))
    d.bind("<Escape>", lambda _e: d.destroy())
    msg_box.focus_set()
    return d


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
    tinter = getattr(host, "tint_titlebar", None)
    if callable(tinter):
        tinter(dialog)
        dialog.after(240, lambda: dialog.winfo_exists() and tinter(dialog))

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
    tinter = getattr(host, "tint_titlebar", None)
    if callable(tinter):
        tinter(d)
        d.after(240, lambda: d.winfo_exists() and tinter(d))
    d.after(200, lambda: d.winfo_exists() and e.winfo_exists() and e.focus_set())


def _close_tour(app):
    tour = app.__dict__.pop("_tour_dialog", None)
    if tour is not None:
        try:
            tour.destroy()
        except Exception:
            pass
    if app.__dict__.pop("_tour_opened_sidebar", False) and app.__dict__.get("sidebar_open"):
        toggle = getattr(type(app), "toggle_sidebar", None)
        if callable(toggle):
            try:
                toggle(app)
            except Exception:
                pass


def start_interactive_tour(app):
    """Launches a 3-step anchored UI callout tour over the live main window."""
    pending_welcome = app.__dict__.pop("_welcome_after", None)
    if pending_welcome is not None:
        try:
            app.after_cancel(pending_welcome)
        except Exception:
            pass
    _close_tour(app)
    d = ctk.CTkToplevel(app)
    app._tour_dialog = d
    d.title("TunnelScout Tour")
    d.overrideredirect(True)
    d.transient(app)
    d.resizable(False, False)

    shell = ctk.CTkFrame(d, fg_color=host.CARD, corner_radius=12, border_width=2, border_color=host.ACCENT)
    shell.pack(fill="both", expand=True)

    head = host.frame(shell, fg_color=host.CARD)
    head.pack(fill="x", padx=16, pady=(12, 4))
    lbl_step = ctk.CTkLabel(
        head, text="", font=host.sans(10, True), text_color=host.ACCENT,
        fg_color=host.ACCENT_SOFT, corner_radius=6, padx=8, pady=2,
    )
    lbl_step.pack(side=host.start())
    ctk.CTkButton(
        head, text="✕", width=26, height=24, corner_radius=6,
        fg_color="transparent", hover_color=host.HOVER, text_color=host.MUTED,
        font=host.sans(11, True), command=lambda: _close_tour(app),
    ).pack(side=host.end())

    lbl_title = host.label(shell, "", 14, bold=True, wraplength=300)
    lbl_title.pack(anchor=host.a_start(), padx=16, pady=(2, 4))
    lbl_body = host.label(shell, "", 11, host.TEXT_2, wraplength=300)
    lbl_body.pack(anchor=host.a_start(), padx=16, pady=(0, 10))

    host.divider(shell).pack(fill="x")
    foot = host.frame(shell, fg_color=host.CARD)
    foot.pack(fill="x", padx=16, pady=10)

    steps = (
        ("btn_quick", "tour_1_title", "tour_1_body"),
        ("works_card", "tour_2_title", "tour_2_body"),
        ("sw_watchdog", "tour_3_title", "tour_3_body"),
    )
    idx_box = [0]

    btn_skip = host.ghost_button(
        foot, host.t("tour_skip"), lambda: _close_tour(app),
        width=max(70, app.text_width(host.t("tour_skip"), host.sans(11)) + 20), height=30,
        font=host.sans(11),
    )
    btn_skip.pack(side=host.start())

    btn_next = host.primary_button(
        foot, host.t("welcome_next"), lambda: None,
        width=max(82, app.text_width(host.t("welcome_next"), host.sans(12, True)) + 24), height=30,
    )
    btn_next.pack(side=host.end())

    btn_back = host.ghost_button(
        foot, host.t("welcome_back"), lambda: None,
        width=max(68, app.text_width(host.t("welcome_back"), host.sans(11)) + 20), height=30,
        font=host.sans(11), fg_color=host.INPUT,
    )

    def place_near(widget):
        d.update_idletasks()
        cw, ch = 340, 198
        ax = app.winfo_rootx()
        ay = app.winfo_rooty()
        aw = max(600, app.winfo_width())
        ah = max(420, app.winfo_height())
        x = ax + (aw - cw) // 2
        y = ay + (ah - ch) // 2
        if widget is not None:
            try:
                if widget.winfo_exists() and widget.winfo_width() > 4:
                    wx = widget.winfo_rootx()
                    wy = widget.winfo_rooty()
                    ww = widget.winfo_width()
                    wh = widget.winfo_height()
                    if wx - cw - 16 >= ax:
                        x = wx - cw - 14
                        y = wy + max(-20, (wh - ch) // 2)
                    elif wx + ww + cw + 16 <= ax + aw:
                        x = wx + ww + 14
                        y = wy + max(-20, (wh - ch) // 2)
                    else:
                        x = wx + max(0, (ww - cw) // 2)
                        below = wy + wh + 12
                        x = min(max(ax + 12, x), ax + aw - cw - 12)
                        y = below if below + ch <= ay + ah - 12 else max(ay + 12, wy - ch - 12)
            except Exception:
                pass
        x = min(max(ax + 10, x), ax + aw - cw - 10)
        y = min(max(ay + 10, y), ay + ah - ch - 10)
        d.geometry(f"{cw}x{ch}+{x}+{y}")

    def show_step(i):
        idx_box[0] = max(0, min(len(steps) - 1, i))
        attr, kt, kb = steps[idx_box[0]]
        if attr == "sw_watchdog":
            if not app.__dict__.get("sidebar_open", True) and callable(getattr(type(app), "toggle_sidebar", None)):
                try:
                    app._tour_opened_sidebar = True
                    app.toggle_sidebar()
                except Exception:
                    pass
            sb = app.__dict__.get("sidebar_scroll")
            canvas = getattr(sb, "_parent_canvas", None)
            if canvas is not None:
                try:
                    canvas.yview_moveto(0.78)
                    app.update_idletasks()
                except Exception:
                    pass
        lbl_step.configure(text=host.vis(host.t("tour_step_fmt", i=host.num(idx_box[0] + 1), n=host.num(len(steps)))))
        lbl_title.configure(text=host.t(kt))
        lbl_body.configure(text=host.t(kb))
        if idx_box[0] > 0:
            btn_back.pack(side=host.end(), padx=host.pads(0, 6))
        else:
            btn_back.pack_forget()
        if idx_box[0] < len(steps) - 1:
            btn_next.configure(text=host.t("welcome_next"), command=lambda: show_step(idx_box[0] + 1))
        else:
            btn_next.configure(text=host.t("tour_done"), command=lambda: _close_tour(app))
        target_w = app.__dict__.get(attr)
        place_near(target_w)
        d.lift()
        try:
            d.after(20, lambda w=target_w: d.winfo_exists() and (place_near(w), d.lift()))
        except Exception:
            pass

    btn_back.configure(command=lambda: show_step(idx_box[0] - 1))
    d.bind("<Escape>", lambda _e: _close_tour(app))
    d.protocol("WM_DELETE_WINDOW", lambda: _close_tour(app))
    d._steps = steps
    d._show_step = show_step
    d._step_index = idx_box
    d._close_tour = lambda: _close_tour(app)
    show_step(0)
    return d


def open_welcome_dialog(app, startup=False, _reuse_overlay=None):
    """Opens a frameless centered 3-step Welcome, Telemetry & Community modal with dim backdrop."""
    pending_welcome = app.__dict__.pop("_welcome_after", None)
    if pending_welcome is not None:
        try:
            app.after_cancel(pending_welcome)
        except Exception:
            pass
    if startup and app.__dict__.get("_tour_dialog") is not None:
        return app.__dict__.get("_welcome_dialog")
    existing = app.__dict__.get("_welcome_dialog")
    if existing is not None:
        try:
            if existing.winfo_exists():
                existing.lift()
                existing.focus_force()
                return existing
        except tk.TclError:
            pass

    _close_tour(app)
    modal_w, modal_h = 620, 480
    overlay = None
    if _reuse_overlay is not None:
        try:
            if _reuse_overlay.winfo_exists():
                overlay = _reuse_overlay
        except tk.TclError:
            overlay = None
    if overlay is None:
        try:
            if app.winfo_viewable() and app.winfo_width() > 80:
                overlay = tk.Toplevel(app)
                overlay.overrideredirect(True)
                overlay.transient(app)
                overlay.configure(bg="#06080C")
                try:
                    overlay.attributes("-alpha", 0.56)
                except tk.TclError:
                    pass
                overlay.geometry(
                    f"{app.winfo_width()}x{app.winfo_height()}+{app.winfo_rootx()}+{app.winfo_rooty()}"
                )
        except Exception:
            overlay = None

    d = ctk.CTkToplevel(app)
    app._welcome_dialog = d
    app._welcome_overlay = overlay
    d._overlay = overlay
    d.title(host.vis(host.t("welcome_title")))
    d.overrideredirect(True)
    d.transient(app)
    host.place_dialog(d, app, modal_w, modal_h, top=None, grab=False)
    d.resizable(False, False)

    cfg_after = [None]

    def _reposition_now():
        cfg_after[0] = None
        if not app.winfo_viewable():
            return
        try:
            w = max(1, app.winfo_width())
            h = max(1, app.winfo_height())
            rx = app.winfo_rootx()
            ry = app.winfo_rooty()
            if overlay is not None and overlay.winfo_exists():
                overlay.geometry(f"{w}x{h}+{rx}+{ry}")
            if d.winfo_exists():
                x = rx + max(0, (w - modal_w) // 2)
                y = ry + max(24, (h - modal_h) // 2)
                d.geometry(f"{modal_w}x{modal_h}+{x}+{y}")
        except tk.TclError:
            pass

    def sync_overlay(_event=None):
        if cfg_after[0] is not None:
            try:
                app.after_cancel(cfg_after[0])
            except Exception:
                pass
        try:
            cfg_after[0] = app.after(20, _reposition_now)
        except Exception:
            cfg_after[0] = None

    def keep_above(_event=None):
        if not app.winfo_viewable():
            return
        if overlay is not None:
            try:
                if overlay.winfo_exists():
                    overlay.lift()
            except tk.TclError:
                pass
        try:
            if d.winfo_exists():
                d.lift()
        except tk.TclError:
            pass

    cfg_bind_id = app.bind("<Configure>", sync_overlay, add="+")
    if overlay is not None:
        overlay.bind("<Button-1>", lambda _e: (keep_above(), d.winfo_exists() and d.focus_set()))

    shell = ctk.CTkFrame(d, fg_color=host.CARD, corner_radius=14, border_width=1, border_color=host.BORDER_2)
    shell.pack(fill="both", expand=True)
    shell.grid_rowconfigure(0, weight=1)
    shell.grid_columnconfigure(0, weight=1)

    body = host.frame(shell, fg_color=host.CARD)
    body.grid(row=0, column=0, sticky="nsew", padx=24, pady=(18, 10))
    body.grid_rowconfigure(0, weight=1)
    body.grid_columnconfigure(0, weight=1)

    repo_url = getattr(host, "REPO_URL", "https://github.com/Ah-madadi/TunnelScout")
    referral_url = getattr(host, "WINDSCRIBE_REFERRAL_URL", "")
    diag_var = ctk.BooleanVar(value=bool(app.config_data.get("diagnostics_opt_in", True)))
    dont_show = ctk.BooleanVar(value=False)
    d._dont_show_var = dont_show
    d._diag_var = diag_var

    # --- Slide 1: Tailored welcome + inline language switch + live CLI check + interactive tour trigger ---
    s1 = host.frame(body, fg_color=host.CARD)
    head1 = host.frame(s1, fg_color=host.CARD)
    head1.pack(fill="x")
    title_bar = host.frame(head1, fg_color=host.CARD)
    title_bar.pack(fill="x")
    host.label(title_bar, host.t("welcome_head", v=host.APP_VERSION), 17, bold=True).pack(side=host.start())
    ctk.CTkButton(
        title_bar, text="✕", width=28, height=26, corner_radius=7,
        fg_color="transparent", hover_color=host.HOVER, text_color=host.MUTED,
        font=host.sans(12, True), command=lambda: close_welcome(),
    ).pack(side=host.end())

    lang_pill = ctk.CTkFrame(title_bar, fg_color=host.INPUT, corner_radius=7, border_width=1, border_color=host.BORDER)
    lang_pill.pack(side=host.end(), padx=host.pads(0, 8))

    def switch_welcome_lang(code):
        if code == host.i18n.LANG:
            return
        cur_slide = idx_box[0]
        cur_diag = bool(diag_var.get())
        cur_seen = bool(dont_show.get())
        app.config_data["diagnostics_opt_in"] = cur_diag
        app.config_data["welcome_seen"] = cur_seen
        app._reopen_welcome = {"slide": cur_slide, "dont_show": cur_seen, "startup": startup}
        unbind_parent()
        try:
            d.grab_release()
        except Exception:
            pass
        app.change_language(host.i18n.LANGUAGES[code])

    for lcode, lshort in (("en", "EN"), ("fa", "فا"), ("ru", "RU")):
        active = host.i18n.LANG == lcode
        ctk.CTkButton(
            lang_pill, text=lshort, width=28, height=22, corner_radius=5,
            fg_color=host.SEG_SELECTED if active else "transparent",
            hover_color=host.HOVER,
            text_color=host.TEXT if active else host.MUTED,
            font=host.sans(10, active),
            command=lambda c=lcode: switch_welcome_lang(c),
        ).pack(side="left", padx=2, pady=2)
    host.label(head1, host.t("welcome_subtitle"), 12, host.MUTED, wraplength=540).pack(
        anchor=host.a_start(), pady=(2, 8))

    cli_path = app.entry_cli.get() if hasattr(app, "entry_cli") else ""
    cli_ok = bool(host.resolve_cli(cli_path))
    cli_pill = ctk.CTkFrame(
        s1, fg_color=host.GOOD_SOFT if cli_ok else host.WARN_SOFT,
        corner_radius=8, border_width=1, border_color=host.GOOD_LINE if cli_ok else host.BORDER_2,
    )
    cli_pill.pack(fill="x", pady=(0, 10))
    ctk.CTkLabel(
        cli_pill,
        text=f"●  {host.vis(host.t('welcome_cli_ok' if cli_ok else 'welcome_cli_missing'))}",
        font=host.sans(11, True),
        text_color=host.GOOD_TEXT if cli_ok else host.WARN_TEXT,
    ).pack(side=host.start(), padx=12, pady=5)
    if not cli_ok and referral_url:
        ref_btn = ctk.CTkButton(
            cli_pill,
            text=host.t("welcome_referral_btn"),
            command=lambda: webbrowser.open(referral_url),
            height=22,
            width=max(120, app.text_width(host.t("welcome_referral_btn"), host.sans(10, True)) + 20),
            corner_radius=6,
            fg_color="transparent",
            hover_color=host.HOVER,
            text_color=host.ACCENT,
            font=host.sans(10, True),
        )
        ref_btn.pack(side=host.end(), padx=8, pady=4)
    if not cli_ok:
        guide = ctk.CTkFrame(
            s1, fg_color=host.INPUT, corner_radius=8, border_width=1, border_color=host.BORDER,
        )
        guide.pack(fill="x", pady=(0, 10))
        host.label(guide, host.t("welcome_ws_steps"), 10, host.TEXT_2, wraplength=520).pack(
            anchor=host.a_start(), padx=12, pady=(6, 4))
        g_btns = host.frame(guide, fg_color=host.INPUT)
        g_btns.pack(fill="x", padx=10, pady=(0, 6))
        if referral_url:
            host.ghost_button(
                g_btns, f"🎁  {host.t('welcome_referral_btn')}", lambda: webbrowser.open(referral_url),
                width=max(140, app.text_width(host.t("welcome_referral_btn"), host.sans(10, True)) + 34), height=26,
                font=host.sans(10, True), fg_color=host.ACCENT_SOFT, border_color=host.ACCENT_LINE,
                text_color=host.ACCENT,
            ).pack(side=host.start(), padx=host.pads(0, 6))
        host.ghost_button(
            g_btns, f"⬇  {host.t('welcome_ws_download')}",
            lambda: webbrowser.open("https://windscribe.com/download"),
            width=max(130, app.text_width(host.t("welcome_ws_download"), host.sans(10)) + 34), height=26,
            font=host.sans(10), fg_color=host.CARD,
        ).pack(side=host.start())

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
                  padx=host.pads(0, 14) if c == 0 else host.pads(8, 0), pady=(0, 10))
        badge = ctk.CTkFrame(tile, width=30, height=30, corner_radius=8,
                             fg_color=host.INPUT, border_width=1, border_color=host.BORDER_2)
        badge.pack(side=host.start(), padx=host.pads(0, 10), anchor="n", pady=2)
        badge.pack_propagate(False)
        ctk.CTkLabel(badge, text=glyph, font=host.sans(12), text_color=host.ACCENT).place(
            relx=0.5, rely=0.5, anchor="center")
        tcol = host.frame(tile, fg_color=host.CARD)
        tcol.pack(side=host.start(), fill="x", expand=True)
        host.label(tcol, host.t(kt), 12, bold=True).pack(anchor=host.a_start())
        host.label(tcol, host.t(kd), 11, host.MUTED, wraplength=205).pack(anchor=host.a_start(), pady=(1, 0))

    tour_row = host.frame(s1, fg_color=host.CARD)
    tour_row.pack(fill="x", pady=(6, 0))
    host.label(tour_row, host.t("welcome_slide1_note"), 11, host.TEXT_2, wraplength=340).pack(
        side=host.start(), anchor=host.a_start())

    def launch_tour_from_welcome():
        close_welcome()
        app.after(60, lambda: start_interactive_tour(app))

    host.ghost_button(
        tour_row, f"🎯  {host.t('welcome_tour_btn')}", launch_tour_from_welcome,
        width=max(170, app.text_width(host.t("welcome_tour_btn"), host.sans(11, True)) + 48), height=32,
        font=host.sans(11, True), fg_color=host.ACCENT_SOFT, border_color=host.ACCENT_LINE,
        text_color=host.ACCENT,
    ).pack(side=host.end())

    # --- Slide 2: Opt-in session log telemetry (clean, honest, zero clutter) ---
    s2 = host.frame(body, fg_color=host.CARD)
    tbar2 = host.frame(s2, fg_color=host.CARD)
    tbar2.pack(fill="x", pady=(0, 14))
    host.label(tbar2, host.t("welcome_diag_title"), 17, bold=True).pack(side=host.start())
    ctk.CTkButton(
        tbar2, text="✕", width=28, height=26, corner_radius=7,
        fg_color="transparent", hover_color=host.HOVER, text_color=host.MUTED,
        font=host.sans(12, True), command=lambda: close_welcome(),
    ).pack(side=host.end())

    opt_card = ctk.CTkFrame(s2, fg_color=host.INPUT, corner_radius=10, border_width=1, border_color=host.BORDER)
    opt_card.pack(fill="x", pady=(0, 12))
    opt_row = host.frame(opt_card, fg_color=host.INPUT)
    opt_row.pack(fill="x", padx=14, pady=12)
    host.label(opt_row, host.t("welcome_diag_toggle"), 13, bold=True).pack(side=host.start())
    ctk.CTkSwitch(
        opt_row, text="", variable=diag_var, width=42, switch_width=36, switch_height=20,
        progress_color=host.GOOD, button_color=host.TEXT, fg_color=host.BORDER_2,
    ).pack(side=host.end())
    host.label(opt_card, host.t("welcome_diag_desc"), 11, host.MUTED, wraplength=520).pack(
        anchor=host.a_start(), padx=14, pady=(0, 12))

    details_open = [False]
    details_box = ctk.CTkFrame(s2, fg_color=host.INPUT, corner_radius=9, border_width=1, border_color=host.BORDER)
    for key in ("welcome_diag_item1", "welcome_diag_item2", "welcome_diag_item3", "welcome_diag_item4"):
        host.label(details_box, f"•  {host.t(key)}", 11, host.TEXT_2, wraplength=505).pack(
            anchor=host.a_start(), padx=12, pady=3)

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
        height=26, fg_color="transparent", hover_color=host.HOVER, text_color=host.TEXT,
        anchor=host.a_start(), font=host.sans(12, True),
    )
    btn_details.pack(fill="x", anchor=host.a_start())
    host.label(s2, host.t("welcome_diag_footer"), 11, host.MUTED, wraplength=540).pack(
        anchor=host.a_start(), pady=(12, 0))

    # --- Slide 3: Thank you & GitHub links only ---
    s3 = host.frame(body, fg_color=host.CARD)
    tbar3 = host.frame(s3, fg_color=host.CARD)
    tbar3.pack(fill="x", pady=(0, 12))
    host.label(tbar3, host.t("welcome_thanks_title"), 17, bold=True).pack(side=host.start())
    ctk.CTkLabel(tbar3, text=" ♥", font=host.sans(16), text_color=host.BAD).pack(side=host.start())
    ctk.CTkButton(
        tbar3, text="✕", width=28, height=26, corner_radius=7,
        fg_color="transparent", hover_color=host.HOVER, text_color=host.MUTED,
        font=host.sans(12, True), command=lambda: close_welcome(),
    ).pack(side=host.end())

    host.label(s3, host.t("welcome_thanks_body"), 12, host.TEXT_2, wraplength=545).pack(
        anchor=host.a_start(), pady=(0, 18))

    pills = host.frame(s3, fg_color=host.CARD)
    pills.pack(fill="x", pady=(0, 12))

    def on_star():
        try:
            webbrowser.open(repo_url)
        except Exception:
            pass
        btn_star.configure(text=host.t("welcome_starred_thanks"), fg_color=host.GOOD_SOFT,
                           border_color=host.GOOD, text_color=host.GOOD_TEXT)

    btn_star = host.ghost_button(
        pills, f"★  {host.t('welcome_star_btn')}", on_star,
        width=max(134, app.text_width(host.t("welcome_star_btn"), host.sans(11)) + 44), height=34,
        font=host.sans(11, True), fg_color=host.INPUT,
    )
    btn_star.pack(side=host.start(), padx=host.pads(0, 10))
    def launch_feedback_from_welcome():
        close_welcome()
        app.after(50, lambda: open_feedback_dialog(app))

    host.ghost_button(
        pills, f"💬  {host.t('welcome_ideas_btn')}", launch_feedback_from_welcome,
        width=max(124, app.text_width(host.t("welcome_ideas_btn"), host.sans(11)) + 44), height=34,
        font=host.sans(11), fg_color=host.INPUT,
    ).pack(side=host.start())

    if referral_url:
        ref_card = ctk.CTkFrame(
            s3, fg_color=host.ACCENT_SOFT, corner_radius=9,
            border_width=1, border_color=host.ACCENT_LINE, cursor="hand2",
        )
        ref_card.pack(fill="x", pady=(6, 0))
        ref_inner = host.frame(ref_card, fg_color=host.ACCENT_SOFT, cursor="hand2")
        ref_inner.pack(fill="x", padx=12, pady=9)
        ref_top = host.frame(ref_inner, fg_color=host.ACCENT_SOFT, cursor="hand2")
        ref_top.pack(fill="x")
        t_lbl = host.label(ref_top, host.t("welcome_referral_title"), 12,
                           host.ACCENT, bold=True, cursor="hand2")
        t_lbl.pack(side=host.start())
        a_lbl = ctk.CTkLabel(
            ref_top, text=host.vis(host.t("welcome_referral_action")),
            font=host.sans(10, True), text_color=host.ACCENT,
            fg_color=host.CARD, corner_radius=6, width=74, height=22, cursor="hand2",
        )
        a_lbl.pack(side=host.end())
        s_lbl = host.label(ref_inner, host.t("welcome_referral_note"), 11,
                           host.TEXT_2, wraplength=500, cursor="hand2")
        s_lbl.pack(anchor=host.a_start(), pady=(3, 0))
        host.bind_click([ref_card, ref_inner, ref_top, t_lbl, a_lbl, s_lbl],
                        lambda: webbrowser.open(referral_url))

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

    def unbind_parent():
        if cfg_after[0] is not None:
            try:
                app.after_cancel(cfg_after[0])
            except Exception:
                pass
            cfg_after[0] = None
        if cfg_bind_id:
            try:
                app.unbind("<Configure>", cfg_bind_id)
            except Exception:
                pass

    def close_welcome():
        opted_in = bool(diag_var.get())
        try:
            app.config_data["welcome_seen"] = bool(dont_show.get())
            app.config_data["diagnostics_opt_in"] = opted_in
            app.config_data["diagnostics_prompted"] = True
            if hasattr(app, "save_all_config") and callable(app.save_all_config):
                host.ConfigManager.save_config(app.config_data)
            if opted_in and callable(getattr(type(app), "refresh_coarse_isp_async", None)):
                app.refresh_coarse_isp_async()
            if (
                opted_in
                and not app.__dict__.get("_telemetry_sent_session")
                and callable(getattr(type(app), "send_telemetry_async", None))
            ):
                app.send_telemetry_async("session")
        except Exception:
            pass
        unbind_parent()
        try:
            d.grab_release()
        except Exception:
            pass
        if overlay is not None:
            try:
                overlay.destroy()
            except Exception:
                pass
        app._welcome_overlay = None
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

    if overlay is not None:
        try:
            overlay.lift()
            d.lift()
            d.after(15, keep_above)
        except tk.TclError:
            pass
    try:
        if d.winfo_exists():
            d.focus_set()
    except tk.TclError:
        pass
    d.protocol("WM_DELETE_WINDOW", close_welcome)
    d.bind("<Escape>", lambda _e: close_welcome())
    d._unbind_parent = unbind_parent
    d._show_slide = show_slide
    d._close_welcome = close_welcome
    return d
