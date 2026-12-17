"""Configuration persistence, saved profiles, and Windscribe CLI path management.

Takes explicit `(app, host)` arguments instead of a module-level `host` global so stubs,
monkeypatched tests, and frozen `__main__` builds all resolve cleanly.
"""

import json
import os
import re


_SHARED_BOOL_KEYS = frozenset({
    "best_per_country", "resume", "random_cities", "chaos_mode",
    "stop_on_success", "quality_check", "watchdog_enabled", "minimize_windscribe",
})
_SHARED_STR_KEYS = frozenset({"timeout", "settle", "ping_host", "ping_count"})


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


def sanitize_profile_data(raw, host):
    """Keep only shareable routing/protocol/timing fields and strip personal data."""
    if not isinstance(raw, dict):
        return {}
    clean = {}
    for key in _SHARED_STR_KEYS:
        if key in raw and raw[key] is not None:
            clean[key] = str(raw[key]).strip()
    for key in _SHARED_BOOL_KEYS:
        if key in raw:
            clean[key] = bool(raw[key])
    if isinstance(raw.get("selected"), list):
        clean["selected"] = [s for s in raw["selected"] if isinstance(s, str)]
    if "parallel_workers" in raw:
        clean["parallel_workers"] = host.clamp_workers(raw["parallel_workers"])
    if isinstance(raw.get("priority_order"), list):
        clean["priority_order"] = [p for p in raw["priority_order"] if isinstance(p, str)]
    if isinstance(raw.get("protocols"), dict):
        protos = {}
        for proto, cfg in raw["protocols"].items():
            if not isinstance(proto, str) or not isinstance(cfg, dict):
                continue
            ports = cfg.get("ports") if isinstance(cfg.get("ports"), dict) else {}
            protos[proto] = {
                "enabled": bool(cfg.get("enabled", True)),
                "ports": {str(port): bool(on) for port, on in ports.items()},
            }
        clean["protocols"] = protos
    return clean


def _unique_profile_name(existing, raw_name):
    """Return a non-empty profile name that does not overwrite an existing entry."""
    base = str(raw_name or "").strip() or "Imported"
    if base not in existing:
        return base
    n = 2
    while f"{base} ({n})" in existing:
        n += 1
    return f"{base} ({n})"


def merge_starred_routes(app, host, raw_routes):
    """Merge non-duplicate routes into app.starred when the host supports it. Returns added count."""
    starred = getattr(app, "starred", None)
    if not isinstance(starred, list) or not isinstance(raw_routes, list) or not raw_routes:
        return 0
    incoming = host.normalise_starred(raw_routes)
    have = {host.route_key(r) for r in starred}
    added = [r for r in incoming if host.route_key(r) not in have]
    if added:
        starred.extend(added)
        app.update_scope_preview()
        app._refresh_view("Starred")
        app._refresh_view("Results")
    return len(added)


def apply_imported_profile_payload(app, host, payload, fallback_name="Imported"):
    """Validate and apply a decoded preset dict (with optional starred_routes). Returns True on success."""
    if not isinstance(payload, dict):
        return False
    if isinstance(payload.get("settings"), dict):
        raw_settings = payload["settings"]
        raw_name = payload.get("name")
    else:
        raw_settings = payload
        raw_name = payload.get("name")
    clean = sanitize_profile_data(raw_settings, host)
    raw_routes = payload.get("starred_routes") if isinstance(payload.get("starred_routes"), list) else []

    if not clean:
        if raw_routes and host.normalise_starred(raw_routes):
            added = merge_starred_routes(app, host, raw_routes)
            app.save_all_config()
            app.toast(host.t("starred_imported", n=host.num(added)), "success", ms=3000)
            return True
        return False

    name = _unique_profile_name(app.saved_profiles, raw_name or fallback_name)
    app.saved_profiles[name] = clean
    app.config_data["saved_profiles"] = app.saved_profiles
    app.apply_config_to_ui(clean)
    app.current_profile_name = name
    added_stars = merge_starred_routes(app, host, raw_routes)
    app.save_all_config()
    app.combo_profiles.configure(values=list(app.saved_profiles.keys()))
    app.combo_profiles.set(name)
    app.log_message(f"Imported profile: {name}", "INFO")
    if added_stars:
        app.toast(host.t("profile_imported_with_starred", n=name, s=host.num(added_stars)),
                  "success", ms=3400)
    else:
        app.toast(host.t("profile_imported", n=name), "success", ms=3200)
    return True


def export_profile(app, host):
    """Export the selected profile (or current setup) to JSON with personal data stripped."""
    selected = app.combo_profiles.get() if hasattr(app, "combo_profiles") else ""
    if selected in app.saved_profiles:
        name = selected
        raw = app.saved_profiles[selected]
    else:
        name = "TunnelScout Preset"
        raw = app.gather_config_data()
    clean = sanitize_profile_data(raw, host)

    starred_routes = []
    starred = getattr(app, "starred", None)
    if isinstance(starred, list) and starred:
        if host.ask_yes_no(app, host.t("export_profile"),
                           host.t("export_profile_include_starred_q", n=host.num(len(starred)))):
            starred_routes = host.normalise_starred(starred)

    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-") or "tunnelscout-profile"
    path = host.filedialog.asksaveasfilename(
        parent=app, title=host.t("export_profile"), defaultextension=".json",
        initialfile=f"{slug}.json", filetypes=[("JSON", "*.json"), ("All files", "*.*")])
    if not path:
        return
    payload = {"tunnelscout_profile": 1, "name": name, "settings": clean}
    if starred_routes:
        payload["starred_routes"] = starred_routes
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
    except OSError as e:
        app.toast(host.t("profile_import_failed", e=str(e)), "error", ms=3600)
        return
    app.log_message(f"Exported shared profile: {name}", "INFO")
    app.toast(host.t("profile_exported", n=name, f=os.path.basename(path)), "success", ms=3200)


def import_profile(app, host):
    """Import a shared preset (or fallback starred-routes JSON), strip unsafe keys, and apply it."""
    path = host.filedialog.askopenfilename(
        parent=app, title=host.t("import_profile"),
        filetypes=[("JSON", "*.json"), ("All files", "*.*")])
    if not path:
        return
    try:
        with open(path, "r", encoding="utf-8") as f:
            payload = json.load(f)
    except (OSError, ValueError) as e:
        app.toast(host.t("profile_import_failed", e=str(e)), "error", ms=3600)
        return
    if isinstance(payload, list):
        if host.normalise_starred(payload):
            added = merge_starred_routes(app, host, payload)
            app.save_all_config()
            app.toast(host.t("starred_imported", n=host.num(added)), "success", ms=3000)
            return
        app.toast(host.t("profile_import_failed", e="no profile settings found"), "error", ms=3600)
        return
    fallback = os.path.splitext(os.path.basename(path))[0]
    if not apply_imported_profile_payload(app, host, payload, fallback_name=fallback):
        app.toast(host.t("profile_import_failed", e="no profile settings found"), "error", ms=3600)
