"""Protocol list ordering, the sidebar drawer, and the ping/timing summary line.

Takes explicit `(app, host)` arguments instead of a module-level `host` global so stubs,
monkeypatched tests, and frozen `__main__` builds all resolve cleanly.

Palette, fonts, widget constructors and i18n are read from `host` at call time. A `from theme
import ...` here would freeze the dark values, and high contrast would never reach these widgets.
"""

import customtkinter as ctk


def refresh_protocol_list(app, host):
    """Rebuilds the protocol rows: checkbox, reorder arrows, and the port-count button."""
    for w in app.protocol_container.winfo_children():
        w.destroy()
    app.port_buttons = {}
    app.proto_checks = {}      # kept so the run lock can grey them out
    last = len(app.priority_order) - 1
    for i, proto in enumerate(app.priority_order):
        row = ctk.CTkFrame(app.protocol_container, fg_color=host.ROW,
                            corner_radius=9 if i in (0, last) else 0)
        row.pack(fill="x", padx=1, pady=(1 if i == 0 else 0, 1))
        chk = ctk.CTkCheckBox(row, text=host.PROTO_NAMES[proto], variable=app.protocol_vars[proto],
                             font=host.sans(12, True), text_color=host.TEXT, checkbox_width=17,
                             checkbox_height=17, border_width=2, corner_radius=4,
                             fg_color=host.ACCENT, hover_color=host.ACCENT_HOVER,
                             border_color=host.DIM, checkmark_color=host.ON_ACCENT,
                             width=100)
        chk.pack(side=host.start(), padx=host.pads(10, 4), pady=8)
        app.proto_checks[proto] = chk
        down = host.icon_button(row, "down", lambda p=proto: app.move(p, 1), size=24, icon_size=10,
                                fg_color="transparent", border_color=host.ROW, text_color=host.MUTED,
                                state="normal" if i < last else "disabled")
        down.pack(side=host.end(), padx=host.pads(0, 6))
        up = host.icon_button(row, "up", lambda p=proto: app.move(p, -1), size=24, icon_size=10,
                              fg_color="transparent", border_color=host.ROW, text_color=host.MUTED,
                              state="normal" if i > 0 else "disabled")
        up.pack(side=host.end())
        btn = host.ghost_button(row, "", lambda p=proto: app.open_port_dialog(p), width=60,
                                height=24, font=host.mono(10), fg_color="transparent",
                                corner_radius=6)
        btn.pack(side=host.end(), padx=host.pads(0, 4))
        host.Tooltip(btn, host.t("ports_tip"))
        app.port_buttons[proto] = btn
        app.update_summary(proto)
    app.update_scope_preview()
    if app.worker_running():
        app.set_settings_locked(True)     # the rows are new; the run lock is not

def move(app, proto, delta):
    """Moves one protocol up or down the priority list, ignoring a move off either end."""
    idx = app.priority_order.index(proto)
    new = idx + delta
    if 0 <= new < len(app.priority_order):
        app.priority_order[idx], app.priority_order[new] = \
            app.priority_order[new], app.priority_order[idx]
        app.refresh_protocol_list()


def update_summary(app, host, proto):
    """Labels that protocol's port button with how many of its ports are ticked."""
    active = [p for p, v in app.port_vars[proto].items() if v.get()]
    total = len(app.port_vars[proto])
    if not active:
        txt = host.t("ports_none")
    elif len(active) == total and total > 2:
        txt = host.t("ports_all", n=total)
    elif len(active) <= 2:
        txt = ", ".join(str(p) for p in active)
    else:
        txt = host.t("ports_some", a=len(active), b=total)
    btn = app.port_buttons.get(proto)
    if btn is not None:
        btn.configure(text=txt, text_color=host.TEXT_2 if active else host.WARN)


def toggle_sidebar(app):
    """Opens or closes the sidebar drawer."""
    app.sidebar_open = not app.sidebar_open
    app.apply_sidebar_state()


def apply_sidebar_state(app):
    """Shows the drawer or the rail, whichever `sidebar_open` asks for.

    grid()/grid_remove() rather than pack: the drawer and the rail share one grid cell, and the
    first-run bug was the rail being drawn over a sidebar that had never been hidden.
    Suspending Win32 redraw around the swap prevents intermediate layout frames while the panel resizes.
    """
    redraw = getattr(app, "_set_redraw", None)
    mapped = bool(getattr(app, "winfo_ismapped", lambda: False)())
    if redraw is not None and mapped:
        redraw(False)
    try:
        if app.sidebar_open:
            app.rail.grid_remove()
            app.sidebar.grid()
        else:
            app.sidebar.grid_remove()
            app.rail.grid()
        if mapped and hasattr(app, "update_idletasks"):
            app.update_idletasks()
    finally:
        if redraw is not None and mapped:
            redraw(True)


def toggle_timing(app, force_open=None):
    """Expands or collapses the ping/timing block, and re-labels the button either way."""
    app.timing_open = (not app.timing_open) if force_open is None else force_open
    if app.timing_open:
        app.timing_frame.pack(fill="x", after=app.btn_timing)
    else:
        app.timing_frame.pack_forget()
    app.update_timing_summary()


def update_timing_summary(app, host):
    """The one-line ping/timing summary on the drawer button, with a direction arrow."""
    arrow = "▾" if app.timing_open else ("◂" if host.i18n.RTL else "▸")
    summary = host.t("timing_summary", host=app.entry_ping_host.get().strip() or "?",
                     count=app.entry_ping_count.get().strip(),
                     timeout=app.entry_timeout.get().strip())
    app.btn_timing.configure(text=f"{arrow}   {summary}")
