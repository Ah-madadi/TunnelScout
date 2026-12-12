"""Run control: the plan, the sidebar settings, and the running/idle UI state.

Takes explicit `(app, host)` arguments instead of a module-level `host` global so stubs,
monkeypatched tests, and frozen `__main__` builds all resolve cleanly.

`read_run_settings` calls `app.read_number(...)` and `read_number` calls `app.flag_invalid(...)`
rather than this module's functions, because test stubs override those individually and a direct
module call here would quietly bypass the override.
"""


def get_plan(app):
    """The protocols and ports a run would use, as {proto: [ports]}.

    Disabled protocols are left out, and so is a protocol with no ports ticked: it contributes
    nothing to a run, and an empty list here made the test count read zero for a plan that had
    other protocols in it.
    """
    plan = {}
    for proto in app.priority_order:
        if app.protocol_vars[proto].get():
            ports = [p for p, v in app.port_vars[proto].items() if v.get()]
            if ports:
                plan[proto] = ports
    return plan


def read_run_settings(app):
    """timeout / settle / ping_count from the sidebar, clamped, or None when a field is invalid.

    One reader for every run entry point: start_job and connect_result each carried their own
    copies of these three reads, with different fallbacks for the same field.
    """
    timeout = app.read_number(app.entry_timeout, "name_timeout", 3, 300)
    if timeout is None:
        return None
    settle = app.read_number(app.entry_settle, "name_settle", 0, 60)
    if settle is None:
        return None
    ping_count = app.read_number(app.entry_ping_count, "name_pings", 1, 20)
    if ping_count is None:
        return None
    return timeout, settle, ping_count


def read_number(app, host, widget, name_key, minimum, maximum):
    """A clamped integer from one entry, or None after flagging the field."""
    try:
        value = int(widget.get().strip())
        if not minimum <= value <= maximum:
            raise ValueError
        return value
    except ValueError:
        app.flag_invalid(widget, host.t("must_be_number", name=host.t(name_key),
                                         a=minimum, b=maximum))
        return None


def flag_invalid(app, host, widget, msg):
    """Points the user at the field that would not read: open the drawer and the timing block."""
    if not app.sidebar_open:
        app.toggle_sidebar()
    app.toggle_timing(True)
    widget.configure(border_color=host.BAD)
    widget.focus_set()
    app.toast(msg, "error")


#: Switches that only decide what the *next* run does. Tray and the watchdog are not here:
#: they act immediately, so freezing them during a run would be a lie. They are excluded on
#: purpose, not by omission.
LOCKED_SWITCHES = ("sw_quality_check", "sw_random_cities", "sw_chaos", "sw_resume",
                   "sw_stop_success")


def _set_state(widget, state, **extra):
    """configure(state=...) on whichever widget, ignoring the ones a stub may not model."""
    try:
        widget.configure(state=state, **extra)
    except Exception:
        pass          # a stub or a destroyed widget: the lock is cosmetic, not correctness


def set_settings_locked(app, host, locked):
    """Greys out the controls that would silently do nothing mid-run.

    Every option is snapshotted when the run starts, so flipping Quality check or Shuffle
    while a sweep is going changed the picture on screen and nothing else - the phases bar
    even redrew 5 slots into 4. Rather than explain that in a tooltip, the controls stop
    accepting input until the run ends.
    """
    state = "disabled" if locked else "normal"
    # Dim the label too. A CTkSwitch greys its own track when disabled, but the text beside it
    # stayed full brightness, so a frozen option still looked clickable.
    label_colour = host.MUTED if locked else host.TEXT_2
    # CTkSwitch keeps its track colour when disabled, so a locked-and-on switch still looked
    # exactly like a live one; the accent has to be taken away explicitly.
    track = host.MUTED if locked else host.ACCENT
    knob = host.MUTED if locked else host.TEXT
    for name in LOCKED_SWITCHES:
        sw = app.__dict__.get(name)
        if sw is not None:
            _set_state(sw, state, progress_color=track, button_color=knob)
            caption = getattr(sw, "caption", None)
            if caption is not None:
                _set_state(caption, state, text_color=label_colour)
    for btn in (app.__dict__.get("port_buttons") or {}).values():
        _set_state(btn, state, text_color=label_colour)
    for chk in (app.__dict__.get("proto_checks") or {}).values():
        _set_state(chk, state, text_color=host.MUTED if locked else host.TEXT)

def set_running_ui(app, host, running, stoppable=True):
    """Swaps Start for Stop, and greys out everything that would start a second run."""
    if running:
        app.btn_start.grid_remove()
        app.btn_stop.grid()
        app.btn_stop.configure(state="normal" if stoppable else "disabled", text=host.t("stop"))
    else:
        app.btn_stop.grid_remove()
        app.btn_start.grid()
        app.update_scope_preview()
    app.btn_disconnect.configure(state="disabled" if running else "normal")
    # The scope/option controls only describe the next run; freeze them while this one goes.
    set_settings_locked(app, host, running)
    if hasattr(app, "btn_smart_probe"):
        app.btn_smart_probe.configure(state="disabled" if running else "normal")
    if hasattr(app, "btn_quick"):
        app.btn_quick.configure(state="disabled" if running else "normal")
    if hasattr(app, "btn_connect_best"):
        app.btn_connect_best.configure(state="disabled" if running else "normal")
    if hasattr(app, "btn_next_faster"):
        app.btn_next_faster.configure(state="disabled" if running else "normal")


def view_after_start(app):
    """The tab to show when a run begins: the Starred tab if the user is watching it."""
    return "Starred" if app.view == "Starred" else "Results"


def stop_job(app, host):
    """Asks the worker to stop and says so on the button and the caption."""
    if not app.worker.running:
        return
    app.worker.stop()
    app.btn_stop.configure(state="disabled", text=host.t("stopping"))
    app.lbl_caption.configure(text=host.t("cap_stopping").upper(), text_color=host.WARN)
