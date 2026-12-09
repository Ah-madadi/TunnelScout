"""Configuration persistence, saved profiles, and Windscribe CLI path management.

Takes explicit `(app, host)` arguments instead of a module-level `host` global so stubs,
monkeypatched tests, and frozen `__main__` builds all resolve cleanly.
"""

import os


def refresh_cli_status(app, host):
    """Verify windscribe-cli availability and update the sidebar/rail status indicator."""
    path = host.resolve_cli(app.entry_cli.get())
    if path:
        app.cli_pill.configure(fg_color=host.GOOD_SOFT, border_color=host.GOOD_LINE)
        app.cli_dot.configure(text_color=host.GOOD)
        app.cli_text.configure(text=host.t("cli_ready"), text_color=host.GOOD_TEXT)
        app.rail_dot.configure(text_color=host.GOOD)
        if hasattr(app, "worker") and not app.worker.running:
            app.worker.cli_cmd = path
    else:
        app.cli_pill.configure(fg_color=host.BAD_SOFT, border_color=host.BAD_LINE)
        app.cli_dot.configure(text_color=host.BAD)
        app.cli_text.configure(text=host.t("cli_missing"), text_color=host.BAD_TEXT)
        app.rail_dot.configure(text_color=host.BAD)
    return path


def focus_cli_entry(app, host):
    """Expand the sidebar/advanced drawer and highlight the missing CLI entry."""
    if host.resolve_cli(app.entry_cli.get()):
        return
    if not app.sidebar_open:
        app.toggle_sidebar()
    app.toggle_timing(True)
    try:
        app.sidebar_scroll._parent_canvas.yview_moveto(1.0)
    except Exception:
        pass
    app.entry_cli.focus_set()
    app.entry_cli.configure(border_color=host.BAD)
    app.toast(host.t("set_cli_path"), "warn")


def browse_cli(app, host):
    """Prompt for a windscribe-cli binary path and verify it immediately."""
    types = ([("windscribe-cli", "windscribe-cli.exe"), (host.vis(host.t("all_files")), "*.*")]
             if host.IS_WINDOWS else [(host.vis(host.t("all_files")), "*")])
    path = host.filedialog.askopenfilename(title=host.vis(host.t("locate_cli")), filetypes=types)
    if path:
        app.set_entry(app.entry_cli, os.path.normpath(path))
        app.entry_cli.configure(border_color=host.BORDER_2)
        if app.refresh_cli_status():
            app.toast(host.t("cli_found"), "success", ms=2200)


def picker_flag(app, key):
    """Read a filter flag from the open LocationPicker, or fall back to last_settings."""
    picker = app._picker
    if picker is not None and picker.winfo_exists():
        return bool(picker.var_fav.get())
    return bool(app.last_settings.get(key, False))


def gather_config_data(app, host):
    """Collect current UI settings into a serialisable config dictionary."""
    data = {
        "timeout": app.entry_timeout.get().strip(),
        "settle": app.entry_settle.get().strip(),
        "ping_host": app.entry_ping_host.get().strip(),
        "ping_count": app.entry_ping_count.get().strip(),
        "selected": sorted(app.selected_keys),
        "show_favourites": app._picker_flag("show_favourites"),
        "starred_routes": app.starred,
        "client_favourites": sorted(app.client_favs),
        "filter_favourites": app.filter_favourites,
        "best_per_country": app.__dict__.get("best_per_country", False),
        "parallel_workers": host.clamp_workers(app.__dict__.get("parallel_workers", 1)),
        "priority_order": list(app.priority_order),
        "protocols": {},
    }
    for proto, p_var in app.protocol_vars.items():
        data["protocols"][proto] = {
            "enabled": bool(p_var.get()),
            "ports": {str(p): bool(v.get()) for p, v in app.port_vars[proto].items()},
        }
    for attr, key in host.SWITCH_SETTINGS:
        data[key] = bool(getattr(app, attr).get())
    return data


def save_all_config(app, host):
    """Persist current settings, CLI path, and sidebar state via ConfigManager."""
    app.config_data["last_settings"] = app.gather_config_data()
    app.last_settings = app.config_data["last_settings"]
    app.config_data["cli_path"] = app.entry_cli.get().strip()
    app.config_data["sidebar_open"] = app.sidebar_open
    host.ConfigManager.save_config(app.config_data)


def save_profile(app, host, name):
    """Save the active settings as a named profile and select it in the UI."""
    app.saved_profiles[name] = app.gather_config_data()
    app.config_data["saved_profiles"] = app.saved_profiles
    app.save_all_config()
    app.combo_profiles.configure(values=list(app.saved_profiles.keys()))
    app.combo_profiles.set(name)
    app.current_profile_name = name
    app.log_message(f"Saved profile: {name}", "INFO")
    app.toast(host.t("profile_saved", n=name), "success")


def load_profile(app, host, choice=None):
    """Apply a saved profile by name to the UI."""
    name = choice or app.combo_profiles.get()
    if name in app.saved_profiles:
        app.apply_config_to_ui(app.saved_profiles[name])
        app.current_profile_name = name
        app.log_message(f"Loaded profile: {name}", "INFO")
        app.toast(host.t("profile_loaded", n=name), "info", ms=2200)


def delete_profile(app, host):
    """Prompt and delete the selected profile."""
    name = app.combo_profiles.get()
    if name not in app.saved_profiles:
        app.toast(host.t("choose_to_delete"), "warn")
        return
    if not host.ask_yes_no(app, host.t("delete_profile"), host.t("delete_profile_q", n=name)):
        return
    del app.saved_profiles[name]
    app.config_data["saved_profiles"] = app.saved_profiles
    host.ConfigManager.save_config(app.config_data)
    app.combo_profiles.configure(values=list(app.saved_profiles.keys()))
    app.set_profile_placeholder()
    app.current_profile_name = "Manual"
    app.log_message(f"Deleted profile: {name}", "WARN")
    app.toast(host.t("profile_deleted", n=name), "info")
