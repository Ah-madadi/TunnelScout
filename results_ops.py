"""Results table state, O(1) index lookup, coalesced sweep rendering, search debounce, and row starring."""

import tkinter as tk


def lookup_result_index(app, city, node, country, proto, port):
    """Returns (index_or_None, key_tuple, index_dict), rebuilding the lookup map when results change."""
    key = (city, node or "", country, proto, port)
    idx_map = app.__dict__.get("_result_index")
    if (
        idx_map is None
        or app.__dict__.get("_result_index_len") != len(app.results)
        or app.__dict__.get("_result_index_lid") != id(app.results)
    ):
        idx_map = {
            (r["city"], r.get("node") or "", r["country"], r["proto"], r["port"]): i
            for i, r in enumerate(app.results)
        }
        app.__dict__["_result_index"] = idx_map
        app.__dict__["_result_index_len"] = len(app.results)
        app.__dict__["_result_index_lid"] = id(app.results)
    return idx_map.get(key), key, idx_map


def schedule_or_render(app):
    """Uses coalesced rendering on real App subclasses and direct render_data on minimal stubs."""
    fn = getattr(type(app), "schedule_render", None)
    if fn is not None:
        fn(app)
    else:
        app.render_data()


def add_result_row(app, host, city, node, country, proto, port, status, duration, ping, loss, reason="", speed_mbps=None):
    """Records a finished test, replacing any earlier row for the same route."""
    node = node or ""
    fp = app.__dict__.get("_current_net_fp", type(app).__dict__.get("_current_net_fp", ""))
    fresh = {
        "city": city,
        "node": node,
        "country": country,
        "proto": proto,
        "port": port,
        "status": status,
        "duration": duration or 0,
        "ping": ping,
        "loss": loss,
        "reason": reason or "",
        "speed_mbps": speed_mbps,
        "net_fp": fp,
        # Without this the row read "never" until the app reloaded it from the
        # database, which is the only place the time was ever written.
        "tested_at": host.now_iso(),
    }
    idx, key, idx_map = lookup_result_index(app, city, node, country, proto, port)
    if idx is not None:
        app.results[idx] = dict(fresh, id=app.results[idx]["id"])
    else:
        idx = len(app.results)
        app.results.append(dict(fresh, id=idx))
        idx_map[key] = idx
        app.__dict__["_result_index_len"] = len(app.results)
    schedule_or_render(app)
    app.apply_live_starred(city, node, country, proto, port, status, ping, speed_mbps, loss)


def set_result_reason(app, city, node, country, proto, port, reason):
    """Attaches a failure reason key to a recorded row and refreshes Results."""
    idx, _key, _map = lookup_result_index(app, city, node, country, proto, port)
    if idx is not None:
        app.results[idx]["reason"] = reason or ""
        app._refresh_view("Results")


def set_result_speed(app, host, city, node, country, proto, port, speed_mbps):
    """Attaches a measured HTTPS throughput (Mbps) to a recorded row and refreshes views."""
    node = node or ""
    idx, _key, _map = lookup_result_index(app, city, node, country, proto, port)
    if idx is not None:
        app.results[idx]["speed_mbps"] = speed_mbps
    if getattr(app, "starred", None):
        key = f"{country}|{city}|{node}|{proto}:{port}"
        for entry in app.starred:
            if host.route_key(entry) == key:
                entry["speed_mbps"] = speed_mbps
                app._starred_dirty = True
                break
    schedule_or_render(app)


def apply_live_starred(app, host, city, node, country, proto, port, status, ping, speed_mbps=None, loss=None):
    """Updates a starred route the moment its test returns so the Starred tab stays live."""
    if not app.starred:
        return
    key = f"{country}|{city}|{node or ''}|{proto}:{port}"
    for entry in app.starred:
        if host.route_key(entry) == key:
            entry["status"] = status
            entry["ping"] = int(round(ping)) if (status == "SUCCESS" and ping is not None) else None
            if status == "SUCCESS" and loss is not None:
                entry["loss"] = loss
            elif status != "SUCCESS":
                entry.pop("loss", None)
            if speed_mbps is not None:
                entry["speed_mbps"] = speed_mbps
            elif status != "SUCCESS":
                entry.pop("speed_mbps", None)
            entry["tested_at"] = host.now_iso()
            app._starred_dirty = True
            if app.view == "Starred":
                app.render_starred()
            return


def reload_results_table(app):
    """Reloads stored results and extras from SQLite and refreshes the visible views."""
    app.results = []
    idx_map = {}
    db_mgr = app.worker.db
    if hasattr(db_mgr, "fetch_extras"):
        extras = db_mgr.fetch_extras()
        reasons = {k: v.get("reason", "") for k, v in extras.items()}
    else:
        extras = {}
        reasons = db_mgr.fetch_reasons() if hasattr(db_mgr, "fetch_reasons") else {}
    for city, node, country, proto, port, status, duration, ping, loss in db_mgr.fetch_results():
        node_s = node or ""
        key = (city, node_s, country, proto, port)
        extra = extras.get(key, {})
        idx = len(app.results)
        idx_map[key] = idx
        app.results.append({
            "id": idx,
            "city": city,
            "node": node_s,
            "country": country,
            "proto": proto,
            "port": port,
            "status": status,
            "duration": duration or 0,
            "ping": ping,
            "loss": loss,
            "reason": reasons.get(key, ""),
            "net_fp": extra.get("net_fp", ""),
            "speed_mbps": extra.get("speed_mbps"),
            "tested_at": extra.get("timestamp") or "",
        })
    app.__dict__["_result_index"] = idx_map
    app.__dict__["_result_index_len"] = len(app.results)
    app.render_data()


def refresh_view(app, name):
    """Draws *name* if visible, otherwise marks it dirty for the next tab switch."""
    view = app.__dict__.get("view")
    if name == view:
        getattr(app, app.VIEW_RENDERERS[name])()
        app.__dict__.setdefault("_dirty_views", set()).discard(name)
    else:
        app.__dict__.setdefault("_dirty_views", set()).add(name)


def schedule_render(app, host):
    """Coalesces Treeview redraws during active sweeps (>25 rows) to protect weak CPUs."""
    if not app.worker_running() or len(app.results) <= 25 or not hasattr(app, "after"):
        app.render_data()
        return
    if app.__dict__.get("_render_after") is not None:
        return
    try:
        app._render_after = app.after(host.App.RENDER_COALESCE_MS, app._flush_render)
    except Exception:
        app._render_after = None
        app.render_data()


def flush_render(app):
    """Runs a queued coalesced render callback."""
    app._render_after = None
    app.render_data()


def render_data(app):
    """Refreshes shared panels and the visible table while marking hidden tables dirty."""
    view = app.__dict__.get("view")
    dirty = app.__dict__.setdefault("_dirty_views", set())
    for name, method in app.VIEW_RENDERERS.items():
        if name == view:
            getattr(app, method)()
            dirty.discard(name)
        else:
            dirty.add(name)
    app.render_stats()
    app.render_insights()
    if not app.worker_running():
        app.render_hero()


def star_selected(app, host, tree):
    """Stars every selected row, or unstars all of them when every selection is already starred."""
    sel = tree.selection()
    if tree is getattr(app, "starred_tree", None):
        picked = [app.starred[int(i)] for i in sel if i.isdigit() and int(i) < len(app.starred)]
    else:
        picked = [app.results[int(i)] for i in sel if i.isdigit() and int(i) < len(app.results)]
    if not picked:
        return
    routes = [r for r in (host.route_from_result(item) for item in picked) if r]
    if not routes:
        return
    existing_keys = {host.route_key(s) for s in app.starred}
    selected_keys = {host.route_key(r) for r in routes}
    if selected_keys <= existing_keys:
        app.starred = [s for s in app.starred if host.route_key(s) not in selected_keys]
    else:
        for route in routes:
            key = host.route_key(route)
            if key not in existing_keys:
                existing_keys.add(key)
                app.starred.append(route)
    app.forget_client_favourites()
    app.save_all_config()
    if not app.worker_running():
        app.update_scope_preview()
    app.render_hero()
    app.render_results()
    app.render_starred()


def unstar_selected(app, host, tree):
    """Unstars every selected row (Delete in Starred tab or row menu)."""
    if tree is getattr(app, "starred_tree", None):
        picked = [app.starred[int(iid)] for iid in tree.selection()
                  if iid.isdigit() and int(iid) < len(app.starred)]
    else:
        picked = []
        for iid in tree.selection():
            r = app.results[int(iid)] if iid.isdigit() and int(iid) < len(app.results) else None
            route = host.route_from_result(r) if r else None
            if route:
                key = host.route_key(route)
                picked.extend(s for s in app.starred if host.route_key(s) == key)
    if not picked:
        return
    gone = {host.route_key(r) for r in picked}
    app.starred = [s for s in app.starred if host.route_key(s) not in gone]
    app.forget_client_favourites()
    app.save_all_config()
    if not app.worker_running():
        app.update_scope_preview()
    app.render_hero()
    app._refresh_view("Results")
    app._refresh_view("Starred")


def forget_client_favourites(app):
    """Drops from client_favs any server with no starred route left."""
    still = {f"{s['country']}|{s['city']}|{s['node']}" for s in app.starred
             if s.get("country") and s.get("node")}
    app.client_favs = {k for k in app.client_favs if k in still}


def schedule_search(app):
    """Debounces typing in the Results search box."""
    pending = app.__dict__.get("_search_after")
    if pending is not None:
        try:
            app.after_cancel(pending)
        except (tk.TclError, AttributeError):
            pass
    app._search_after = app.after(app.SEARCH_DELAY_MS, app._run_scheduled_search)


def run_scheduled_search(app):
    """Executes a pending debounced Results search render."""
    app._search_after = None
    app.render_results()


def visible_results(app):
    """The rows the tables show: one per route, not one per route per network.

    Storing a row per network is what makes `This network` filterable, but it also meant a route
    tested on ten connections appeared ten times in Results. The table now shows one row per
    route - the one from the device in use when there is one - and the Network column says which.
    """
    rows = app.results
    fp = app.__dict__.get("_current_net_fp", type(app).__dict__.get("_current_net_fp", ""))
    try:
        from network import same_network as same
    except Exception:
        same = None

    def on_this(row):
        return bool(same and fp and same(row.get("net_fp"), fp))

    only = app.__dict__.get("network_only", type(app).__dict__.get("network_only", False))
    if only and fp and same is not None:
        return [r for r in rows if on_this(r)]

    picked = {}
    for row in rows:
        key = (row.get("city"), row.get("node"), row.get("proto"), row.get("port"))
        held = picked.get(key)
        if held is None or (on_this(row) and not on_this(held)):
            picked[key] = row
    # keep the order the table would have had: one pass over the original list
    seen, out = set(), []
    for row in rows:
        key = (row.get("city"), row.get("node"), row.get("proto"), row.get("port"))
        if key in seen or picked.get(key) is not row:
            continue
        seen.add(key)
        out.append(row)
    return out


#: Every control that shows the This network state. Results and Best routes both read the
#: same filter, so a button in only one of them left the other looking mysteriously short.
NETWORK_BUTTONS = ("btn_net_filter", "btn_net_best")


def paint_network_buttons(app, host):
    """Repaints every This network control to match the filter."""
    active = bool(app.__dict__.get("network_only"))
    for name in NETWORK_BUTTONS:
        btn = app.__dict__.get(name)
        if btn is None:
            continue
        try:
            btn.configure(
                fg_color=host.ACCENT_SOFT if active else "transparent",
                border_color=host.ACCENT_LINE if active else host.BORDER_2,
                text_color=host.TEXT if active else host.TEXT_2,
            )
        except Exception:
            pass

def toggle_network_filter(app, host):
    """Toggles filtering Results/Best routes to the active physical network fingerprint."""
    app.network_only = not bool(app.__dict__.get("network_only"))
    paint_network_buttons(app, host)
    if app.network_only and hasattr(app, "refresh_network_fingerprint_async"):
        app.refresh_network_fingerprint_async(re_render=True)
    app.render_data()


def best_routes(app, host):
    """Returns ranked best routes from the currently visible result set."""
    return host.diag.rank_best_routes(app.visible_results(), per_country=app.__dict__.get("best_per_country", False))


def toggle_best_per_country(app):
    """Toggles one-route-per-country filtering on Best routes and saves settings."""
    app.best_per_country = bool(app.sw_best_country.get())
    app.save_all_config()
    app.render_best()


def best_result(app, host):
    """Returns the top-ranked working route from the visible result set, or None."""
    rows = host.diag.rank_best_routes(app.visible_results(), per_country=False)
    return rows[0] if rows else None


def status_label(host, status):
    """Translates a stored status code like SUCCESS into the active language label."""
    key = f"status_{status}"
    return host.t(key) if key in host.i18n.STRINGS else status


def status_text(cls, r):
    """Returns the single-word verdict label shown in the Status column."""
    return cls.status_label(r["status"])


def result_values(app, host, r):
    """Formats the cell tuple for one row in the Results Treeview."""
    spd = r.get("speed_mbps")
    return (
        r["country"],
        f"{r['proto']}:{r['port']}",
        app.status_text(r),
        host.t("secs", v=f"{r['duration']:.1f}") if r["status"] == "SUCCESS" else "–",
        f"{r['ping']:.0f} {host.t('ms')}" if r["ping"] is not None else "–",
        f"{r['loss']:.0f}%" if r["loss"] is not None else "–",
        f"{spd:.1f} {host.t('mbps')}" if spd is not None else "–",
        host._views._format_tested_display(r.get("tested_at")),
        host._net.network_label(r.get("net_fp")) if getattr(host, "_net", None) else "",
    )
