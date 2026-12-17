"""Location list updates, favourites/starred management, and starred JSON import/export.

Uses explicit `(app, host)` passing instead of a mutable module global `host = None` so there is
no shared cross-module state to restore across tests or `__main__` entrypoints.
"""

import json
import os
import threading


def update_locations(app, host):
    """Starts a background server-list refresh if one is not already running."""
    if getattr(app, "_updating_locations", False):
        return
    app._updating_locations = True
    buttons = [app.btn_update_list]
    if app._picker is not None and app._picker.winfo_exists():
        buttons.append(app._picker.btn_update)
    for b in buttons:
        b.configure(state="disabled", text=host.t("updating"))

    def work():
        try:
            host.LocationManager.download()
            app.post(app.locations_updated, None)
        except Exception as e:
            app.post(app.locations_updated, str(e) or e.__class__.__name__)

    threading.Thread(target=work, daemon=True).start()


def locations_updated(app, host, error):
    """Applies a finished location download on the UI thread."""
    app._updating_locations = False
    app.btn_update_list.configure(state="normal", text=host.t("update_list"))
    picker = app._picker if app._picker is not None and app._picker.winfo_exists() else None
    if picker:
        picker.btn_update.configure(state="normal", text=host.t("update_list"))
    if error:
        app.log_message(f"Server list update failed: {error}", "FAILURE")
        app.toast(host.t("update_failed", e=error), "error", ms=7000)
        return

    old_keys = app.all_keys
    app.locations = host.LocationManager.load_locations()
    app.all_keys = {host.loc_key(l) for l in app.locations}
    added, removed = len(app.all_keys - old_keys), len(old_keys - app.all_keys)
    had_selection = bool(app.selected_keys)
    app.selected_keys &= app.all_keys
    if picker:
        picker.set_locations(app.locations)
    app.refresh_locations_info()
    app.update_scope_preview(user_change=True)
    app.save_all_config()

    countries = len({l["country"] for l in app.locations})
    msg = host.t("list_updated", n=host.num(len(app.locations)), c=host.num(countries))
    changes = [x for x in (host.t("changes_new", n=added) if added else "",
                           host.t("changes_removed", n=removed) if removed else "") if x]
    sep = "، " if host.i18n.RTL else ", "
    msg += f" ({sep.join(changes)})." if changes and old_keys else "."
    if had_selection and not app.selected_keys:
        msg += host.t("selection_gone")
    app.log_message(f"Server list updated: {len(app.locations)} servers, {added} new, {removed} removed.",
                    "SUCCESS")
    app.toast(msg, "success", ms=6000)


def toggle_favourite(app, host, result):
    """Stars or unstars a route (server + proto:port) and saves it."""
    route = host.route_from_result(result)
    if not route:
        return
    key = host.route_key(route)
    starred_now = any(host.route_key(r) == key for r in app.starred)
    name = f"{host.loc_name(route['city'], route['node'])} · {route['proto']}:{route['port']}"
    if starred_now:
        app.starred = [r for r in app.starred if host.route_key(r) != key]
        app.toast(host.t("favourite_removed", name=name), "info", ms=2400)
    else:
        app.starred.append(route)
        app.toast(host.t("favourite_added", name=name), "success", ms=2400)
    app.forget_client_favourites()
    app.save_all_config()
    if not app.worker_running():
        app.update_scope_preview()
    app.render_hero()
    app.render_results()
    app.render_starred()


def test_selected_routes(app, host, tree):
    """Run exactly the routes the user selected in Results or Starred."""
    rows = []
    for iid in tree.selection():
        row = app.result_at(tree, iid)
        if row and row.get("proto") and row.get("port"):
            rows.append(row)
    if not rows:
        app.toast(host.t("nothing_to_test"), "warn", ms=3600)
        return
    if app.worker.running:
        app.toast(host.t("wait_run"), "warn")
        return
    app.start_job(routes=[{"city": r["city"], "node": r.get("node", ""), "country": r["country"],
                           "proto": r["proto"], "port": int(r["port"])} for r in rows])


def test_starred_routes(app, host):
    """Quick health check: test only the saved routes, and refresh their pings from the results."""
    plan = app.get_plan()
    routeless = [r for r in app.starred if not (r.get("proto") and r.get("port"))]
    if routeless and plan:
        proto = next(iter(plan))
        port = plan[proto][0]
        for r in routeless:
            r["proto"], r["port"] = proto, port
        app.save_all_config()
    routes = app.valid_starred()
    if not routes:
        app.toast(host.t("nothing_to_test"), "warn", ms=3600)
        return
    app.reload_results_table()
    app._testing_starred = True
    app.start_job(routes=routes)
    app._testing_starred = app.worker.running


def connect_best_starred(app, host):
    """Connect to the best starred route instead of testing them all."""
    if app.worker.running:
        return
    starred = app.valid_starred()
    if not starred:
        app.toast(host.t("favourite_no_route"), "warn", ms=4200)
        return

    def rkey(row):
        return (row.get("city", ""), row.get("node", ""), row.get("proto", ""),
                int(row.get("port") or 0))

    by_route = {rkey(r): r for r in starred}
    ordered, used = [], set()

    def take(row):
        key = rkey(row)
        if key in by_route and key not in used:
            used.add(key)
            ordered.append(by_route[key])

    for row in host.diag.rank_best_routes(app.results):
        take(row)
    for row in host.diag.rank_best_routes(starred):
        take(row)
    for r in starred:
        take(r)

    routes = [{"city": r.get("city", ""), "node": r.get("node", ""),
               "country": r.get("country", ""), "proto": r["proto"], "port": int(r["port"]),
               "is_free": bool(r.get("is_free"))} for r in ordered]
    active = app.__dict__.get("_active_route", type(app).__dict__.get("_active_route"))
    if isinstance(active, dict) and len(routes) > 1:
        active_key = (active.get("city", ""), active.get("node", ""),
                      active.get("proto", ""), int(active.get("port") or 0))
        others = [r for r in routes if (r["city"], r["node"], r["proto"], r["port"]) != active_key]
        if others:
            routes = others
    if not routes:
        app.toast(host.t("nothing_to_test"), "warn", ms=3600)
        return

    app.reload_results_table()
    app._testing_starred = True
    app.start_job(routes=routes, force_stop_on_success=True,
                  overrides={"chaos_mode": False})
    app._testing_starred = app.worker.running


def export_starred(app, host):
    """Writes the starred routes to a JSON file the user picks."""
    if not app.starred:
        app.toast(host.t("nothing_to_test"), "warn", ms=3000)
        return
    path = host.filedialog.asksaveasfilename(
        parent=app, title=host.t("export_starred"), defaultextension=".json",
        initialfile="starred-routes.json", filetypes=[("JSON", "*.json"), ("All files", "*.*")])
    if not path:
        return
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"starred_routes": app.starred}, f, ensure_ascii=False, indent=2)
    except OSError as e:
        app.toast(host.t("import_failed", e=str(e)), "error", ms=3600)
        return
    app.toast(host.t("starred_exported", n=host.num(len(app.starred)), f=os.path.basename(path)),
              "success", ms=3000)


def import_starred(app, host):
    """Adds routes from a JSON file, ignoring ones already starred."""
    path = host.filedialog.askopenfilename(
        parent=app, title=host.t("import_starred"),
        filetypes=[("JSON", "*.json"), ("All files", "*.*")])
    if not path:
        return
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError) as e:
        app.toast(host.t("import_failed", e=str(e)), "error", ms=3600)
        return
    raw_dict = raw if isinstance(raw, dict) else None
    if raw_dict is not None:
        raw = raw_dict.get("starred_routes") or []
    incoming = host.normalise_starred(raw)
    if (
        not incoming
        and raw_dict is not None
        and isinstance(raw_dict.get("settings"), dict)
        and hasattr(app, "saved_profiles")
        and hasattr(host, "_config_ops")
    ):
        fallback = os.path.splitext(os.path.basename(path))[0]
        if host._config_ops.apply_imported_profile_payload(app, host, raw_dict, fallback_name=fallback):
            return
    have = {host.route_key(r) for r in app.starred}
    added = [r for r in incoming if host.route_key(r) not in have]
    if added:
        app.starred.extend(added)
        app.save_all_config()
        app.update_scope_preview()
        app._refresh_view("Starred")
        app._refresh_view("Results")
    app.toast(host.t("starred_imported", n=host.num(len(added))), "success", ms=3000)
