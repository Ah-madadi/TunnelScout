"""Connection, Windscribe failover watchdog, CSV export, and background location refresh helpers."""

import datetime
import os
import threading
import time

import diagnostics as _diag
import network as _net
import watchdog as _watchdog


def connect_selected(app, tree):
    """Connect to the row the user right-clicked or double-clicked."""
    app.connect_result(app.selected_result(tree))


def connect_result(app, host, r):
    """Starts a single-route VPN connection attempt on the worker."""
    if not r:
        return
    if not r.get("proto") or not r.get("port"):
        app.toast(host.t("favourite_no_route"), "warn", ms=3200)
        return
    if app.worker.running:
        app.toast(host.t("wait_run"), "warn")
        return
    app._end_quick_find()
    if not app.__dict__.pop("_wd_connecting", False):
        app._wd_handoff = None
    if callable(getattr(type(app), "_disarm_watchdog", None)):
        app._disarm_watchdog()
    else:
        disarm_watchdog(app)
    cli = app.refresh_cli_status()
    if not cli:
        app.focus_cli_entry()
        return
    settings = app.read_run_settings()
    if settings is None:
        return
    timeout, settle, ping_count = settings
    ping_host = app.entry_ping_host.get().strip() or "1.1.1.1"
    sw_q = app.__dict__.get("sw_quality_check")
    quality_check = bool(sw_q is not None and sw_q.get())
    try:
        started = app.worker.connect_to(
            r, timeout, ping_host, settle, ping_count, quality_check=quality_check
        )
    except TypeError:
        started = app.worker.connect_to(r, timeout, ping_host, settle, ping_count)
    if not started:
        return
    min_ws = getattr(type(app), "_maybe_minimize_windscribe", None)
    if callable(min_ws):
        min_ws(app)
    app.set_connected(None)
    app.set_running_ui(True)
    app.show_hero("live")
    app.set_target("cap_connecting", r["city"], r["node"], r["country"], f"{r['proto']}:{r['port']}")
    app.progress_bar.show(0)
    app.lbl_prog_left.configure(text=host.t("manual_connection"))
    app.lbl_prog_right.configure(text="")


def on_watchdog_toggle(app):
    """Arms or disarms the failover watchdog when the sidebar switch changes."""
    sw = app.__dict__.get("sw_watchdog")
    if sw is None or not sw.get():
        app._disarm_watchdog()
    elif app.__dict__.get("connected_to") and app.__dict__.get("_active_route"):
        app._arm_watchdog(app._active_route)


def arm_watchdog(app, host, route):
    """Arms the safe recovery watchdog after a manual connection when enabled."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return
    sw = app.__dict__.get("sw_watchdog")
    if sw is None or not sw.get():
        return
    app._disarm_watchdog()

    net_mod = getattr(host, "_net", _net)
    diag_mod = getattr(host, "diag", _diag)
    wd_mod = getattr(host, "_watchdog", _watchdog)
    log_offset = diag_mod.client_log_offset() if hasattr(diag_mod, "client_log_offset") else (0, 0)

    def _route_label(route_obj):
        if not isinstance(route_obj, dict):
            return ""
        return (
            f"{host.loc_name(route_obj.get('city', ''), route_obj.get('node', ''))}"
            f" · {route_obj.get('proto', '')}:{route_obj.get('port', '')}"
        ).strip(" ·:")

    last_event = {"kind": None}

    def check_fn():
        if app.worker_running():
            return True
        info = app.worker.read_full_status(retries=1)
        unreadable = ("raw" in info and not (info.get("raw") or "").strip())
        if not unreadable and not info.get("connected"):
            return False
        host_name = app.entry_ping_host.get().strip() or "1.1.1.1"
        res, _err = app.worker.pinger.run(host_name, 2, reply_timeout_ms=2000)
        https_ok = bool(net_mod.probe_https(timeout=3.0).get("ok")) if hasattr(net_mod, "probe_https") else True
        if isinstance(res, dict) and (res.get("loss") or 0.0) < 67.0:
            # A tunnel that answers ICMP while HTTPS fails is a fake-connected zombie route.
            return https_ok
        # High ping loss or blocked ICMP: require live HTTPS reachability to stay healthy.
        if hasattr(net_mod, "probe_https"):
            return https_ok
        return bool(res)

    def status_fn():
        if app.worker_running():
            return "grace"
        st = app.worker.read_full_status(retries=0)
        if (
            not st.get("connected")
            and hasattr(diag_mod, "read_client_log_since")
            and hasattr(diag_mod, "saw_manual_disconnect")
        ):
            tail = diag_mod.read_client_log_since(log_offset)
            if diag_mod.saw_manual_disconnect(tail):
                return "manual_disconnect"
        conn_low = (st.get("connection") or "").lower()
        if "connecting" in conn_low or "checking the connection" in conn_low:
            return "grace"
        return "ok"

    def net_check_fn():
        info = {}
        try:
            info = app.worker.read_full_status(retries=0)
            if "no internet" in (info.get("connection") or "").lower():
                return False
            if (info.get("internet") or "").strip().lower() in ("no", "offline", "disconnected"):
                return False
        except Exception:
            info = {}
        try:
            fp, _ = net_mod.network_fingerprint()
            if not fp:
                return False
        except Exception:
            pass
        # If the tunnel is down and Windscribe's firewall isn't blocking external traffic,
        # confirm real upstream reachability rather than trusting a local Wi-Fi router MAC alone.
        if (info.get("internet") or "").strip().lower() == "yes":
            return True
        fw_on = (info.get("firewall") or "").strip().lower() == "on"
        if info and not info.get("connected") and not fw_on and hasattr(app.worker, "pinger"):
            host_name = app.entry_ping_host.get().strip() or "1.1.1.1"
            targets = [host_name] if host_name == "8.8.8.8" else [host_name, "8.8.8.8"]
            for target in targets:
                res, _ = app.worker.pinger.run(target, 1, reply_timeout_ms=1500)
                if res:
                    return True
            if hasattr(net_mod, "probe_https"):
                return bool(net_mod.probe_https(timeout=2.5).get("ok"))
            return False
        return True

    def candidates_fn():
        fp = ""
        try:
            fp, _ = net_mod.network_fingerprint()
        except Exception:
            fp = ""
        rows = app.worker.db.fetch_best_for_network(fp, limit=100) if hasattr(app.worker.db, "fetch_best_for_network") else []
        ranked = diag_mod.rank_best_routes(app.results, per_country=False)
        merged = []
        seen = set()
        for row in list(rows or []) + list(ranked or []):
            rid = wd_mod.route_id(row)
            if rid is None or rid in seen:
                continue
            seen.add(rid)
            merged.append(row)
        return merged

    def on_failover(next_route):
        fail_kind = last_event["kind"]

        def _switch():
            label = _route_label(next_route)
            # Carry retried/failed route and original server memory across watchdog reconnects.
            app._wd_handoff = {
                "retried": set(getattr(wd, "_retried_same", ())),
                "failed": set(getattr(wd, "_failed_keys", ())),
                "original": dict(getattr(wd, "_original", None) or route),
                "at": time.monotonic(),
            }
            app._wd_connecting = True
            if fail_kind == "reconnect_same":
                if hasattr(app, "log_message"):
                    app.log_message(f"Auto-failover watchdog: retrying {label} once before switching.", "WARN")
                app.toast(host.t("watchdog_retrying_same", route=label), "warn", ms=3800)
            elif fail_kind == "net_restored":
                if hasattr(app, "log_message"):
                    app.log_message(f"Auto-failover watchdog: internet restored; reconnecting to {label}.", "INFO")
                app.toast(host.t("watchdog_net_restored", route=label), "info", ms=4000)
            else:
                if hasattr(app, "log_message"):
                    app.log_message(f"Auto-failover watchdog: tunnel stalled; switching to {label}.", "WARN")
                app.toast(host.t("watchdog_switched", route=label), "warn", ms=4500)
            app.connect_result(next_route)

        app.post(_switch)

    def on_event(kind, payload):
        last_event["kind"] = kind
        if kind == "manual_disconnect":
            def _disarm_ui():
                app._disarm_watchdog()
                app._active_route = None
                app.set_connected(None)
                if hasattr(app, "log_message"):
                    app.log_message("Windscribe disconnected manually; auto-failover watchdog disarmed.", "INFO")
                app.toast(host.t("watchdog_manual_disarmed"), "info", ms=3500)

            app.post(_disarm_ui)
        elif kind == "waiting_for_net":
            def _wait_ui():
                if hasattr(app, "log_message"):
                    app.log_message("Auto-failover watchdog: base internet offline; waiting for recovery.", "WARN")
                app.toast(host.t("watchdog_waiting_net"), "warn", ms=4000)

            app.post(_wait_ui)
        elif kind == "no_fallback":
            def _exhaust_ui():
                if hasattr(app, "log_message"):
                    app.log_message("Auto-failover watchdog: no healthy backup route left in this country.", "WARN")
                app.toast(host.t("watchdog_exhausted"), "warn", ms=4500)

            app.post(_exhaust_ui)

    wd = wd_mod.TunnelWatchdog(
        check_fn=check_fn,
        candidates_fn=candidates_fn,
        on_failover=on_failover,
        on_event=on_event,
        status_fn=status_fn,
        net_check_fn=net_check_fn,
        allow_country_switch=False,
    )
    handoff = app.__dict__.pop("_wd_handoff", None)
    handoff_orig = None
    if isinstance(handoff, dict) and (time.monotonic() - float(handoff.get("at", 0))) < 600:
        if hasattr(wd, "_retried_same"):
            wd._retried_same.update(handoff.get("retried") or ())
        if hasattr(wd, "_failed_keys"):
            wd._failed_keys.update(handoff.get("failed") or ())
        handoff_orig = handoff.get("original")
    app._watchdog = wd
    try:
        wd.start(current_route=dict(route), original_route=handoff_orig)
    except TypeError:
        wd.start(current_route=dict(route))


def switch_faster_route(app, host):
    """Tests and connects to the next fastest proven route, skipping the current active route."""
    if app.worker.running:
        app.toast(host.t("wait_run"), "warn")
        return
    diag_mod = getattr(host, "diag", _diag)
    pool = app.visible_results() if hasattr(app, "visible_results") else app.results
    ranked = diag_mod.rank_best_routes(pool, per_country=False)

    # Prefer verified fast routes (>=0.5 Mbps) over unmeasured (None) over crawling (<0.5 Mbps).
    speed_tier_fn = getattr(diag_mod, "_speed_tier", lambda s: 1 if s is None else (2 if s < 0.5 else 0))
    ranked.sort(
        key=lambda r: (
            diag_mod.route_health(r.get("loss")),
            speed_tier_fn(r.get("speed_mbps")),
            -(r.get("speed_mbps") or 0.0),
            diag_mod.route_score(r["ping"], r.get("loss")),
        )
    )

    active = app.__dict__.get("_active_route", type(app).__dict__.get("_active_route"))
    active_key = (
        (active.get("city", ""), active.get("node", ""), active.get("proto", ""), int(active.get("port") or 0))
        if isinstance(active, dict) and active.get("proto") and active.get("port")
        else None
    )
    routes = []
    seen = set()
    for r in ranked:
        if not r.get("proto") or not r.get("port"):
            continue
        k = (r.get("city", ""), r.get("node", ""), r["proto"], int(r["port"]))
        if k == active_key or k in seen:
            continue
        seen.add(k)
        routes.append({
            "city": r.get("city", ""),
            "node": r.get("node", ""),
            "country": r.get("country", ""),
            "proto": r["proto"],
            "port": int(r["port"]),
        })

    if not routes:
        app.start_quick_find()
        return

    app.start_job(routes=routes, force_stop_on_success=True, overrides={"chaos_mode": False})


def resume_watchdog_after_failed_failover(app, host, failed_route, cancelled=False):
    """If a watchdog-initiated reconnect fails, blacklist that route and keep watchdog scanning."""
    if cancelled:
        app._wd_handoff = None
        return False
    handoff = app.__dict__.get("_wd_handoff")
    if not isinstance(handoff, dict):
        return False
    sw = app.__dict__.get("sw_watchdog")
    if sw is None or not sw.get():
        app._wd_handoff = None
        return False
    wd_mod = getattr(host, "_watchdog", _watchdog)
    rid = wd_mod.route_id(failed_route) if hasattr(wd_mod, "route_id") else None
    if rid is not None:
        handoff.setdefault("retried", set()).add(rid)
        handoff.setdefault("failed", set()).add(rid)
    orig = handoff.get("original") or failed_route
    app._arm_watchdog(orig)
    wd = app.__dict__.get("_watchdog")
    if wd is not None and hasattr(wd, "_failures") and hasattr(wd, "max_failures"):
        # Trigger the next fallback on the very next poll instead of waiting multiple intervals.
        wd._failures = max(0, int(wd.max_failures) - 1)
    return True


def disarm_watchdog(app):
    """Stops any running failover watchdog instance."""
    wd = app.__dict__.get("_watchdog")
    if wd is not None:
        app._watchdog = None
        try:
            wd.stop()
        except Exception:
            pass


def disconnect_vpn(app, host):
    """Disarms the watchdog and triggers an async Windscribe disconnect."""
    app._disarm_watchdog()
    if app.worker.running:
        return
    cli = app.refresh_cli_status()
    if not cli:
        app.focus_cli_entry()
        return
    app.worker.cli_cmd = cli
    if not app.worker.disconnect():
        return
    app.set_running_ui(True, stoppable=False)
    app.btn_stop.configure(text=host.t("disconnecting"))


def disconnect_finished(app, host, done):
    """Handles completion of an async disconnect."""
    app.set_running_ui(False)
    if done:
        app._active_route = None
        app.set_connected(None)
        if callable(getattr(app, "refresh_windscribe_state", None)):
            app.refresh_windscribe_state(delay_ms=400)
    app.toast(
        host.t("disconnected") if done else host.t("could_not_disconnect"),
        "info" if done else "error",
        ms=2200,
    )


def refresh_locations_quietly(app, host):
    """Re-downloads the server list in the background if missing or at least a day old."""
    stamp = host.LocationManager.last_updated()
    if stamp is not None and (datetime.datetime.now() - stamp) < datetime.timedelta(days=1):
        return

    def work():
        try:
            host.LocationManager.download()
        except Exception:
            return
        app.post(app.reload_locations)

    threading.Thread(target=work, daemon=True).start()


def reload_locations(app, host):
    """Re-reads locations.json after a background download on the UI thread."""
    try:
        fresh = host.LocationManager.load_locations()
    except Exception:
        return
    if not fresh:
        return
    app.locations = fresh
    old_keys = app.all_keys
    app.all_keys = {host.loc_key(l) for l in fresh}
    app.selected_keys &= app.all_keys
    app.refresh_locations_info()
    app.render_header()
    app.update_scope_preview()
    app.log_message(host.t("locations_refreshed", n=host.num(len(fresh))), "INFO")
    if old_keys != app.all_keys:
        app.save_all_config()


def export_csv(app, host):
    """Exports the active profile's stored test results to a CSV report."""
    count, path = app.worker.db.export_to_csv(app.current_profile_name)
    if count == -1:
        app.toast(host.t("csv_failed", e=path), "error", ms=6000)
    else:
        app.toast(
            host.t("exported", n=host.num(count), f=os.path.basename(path)),
            "success",
            action=lambda: host.open_path(host.REPORTS_DIR),
            action_text=host.t("open_folder"),
            ms=7000,
        )
