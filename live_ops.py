"""Live hero card, test-phase indicators, connection chip, and idle connection check."""

import threading
import time


def _resolve_connected_route(app, host):
    """Returns a Hero-ready dict for the active VPN connection, or None when disconnected."""
    conn_text = app.__dict__.get("connected_to", getattr(app, "connected_to", None))
    if not conn_text:
        return None

    active = app.__dict__.get("_active_route", type(app).__dict__.get("_active_route"))
    city, node, proto, port, country = "", "", "", 0, ""
    if isinstance(active, dict) and active.get("city"):
        city = active.get("city", "")
        node = active.get("node", "")
        country = active.get("country", "")
        proto = active.get("proto", "")
        port = int(active.get("port") or 0)
    else:
        raw = str(conn_text).strip()
        head, _, tail = raw.partition("·")
        head = head.strip()
        if " – " in head:
            city, _, node = head.partition(" – ")
        elif " - " in head:
            city, _, node = head.partition(" - ")
        else:
            city = head
        city, node = city.strip(), node.strip()
        if ":" in tail:
            p, _, prt = tail.strip().partition(":")
            proto = p.strip().lower()
            try:
                port = int(prt.strip())
            except ValueError:
                port = 0

    best_match = None
    for src in (getattr(app, "results", ()) or (), getattr(app, "starred", ()) or ()):
        for r in src:
            if (r.get("city") or "").strip().lower() != city.lower():
                continue
            if node and (r.get("node") or "").strip().lower() != node.lower():
                continue
            if proto and r.get("proto") == proto and int(r.get("port") or 0) == port:
                best_match = r
                break
            if best_match is None or (r.get("status") == "SUCCESS" and best_match.get("status") != "SUCCESS"):
                best_match = r
        if best_match is not None and proto and best_match.get("proto") == proto:
            break

    if not country:
        if best_match and best_match.get("country"):
            country = best_match["country"]
        else:
            for loc in app.__dict__.get("locations") or ():
                if (loc.get("city") or "").strip().lower() == city.lower() and (
                    not node or (loc.get("location") or "").strip().lower() == node.lower()
                ):
                    country = loc.get("country", "")
                    break

    merged = dict(best_match) if isinstance(best_match, dict) else {}
    if isinstance(active, dict):
        for k, v in active.items():
            if v is not None and (k not in merged or merged.get(k) is None):
                merged[k] = v
    merged["city"] = city
    merged["node"] = node
    merged["country"] = country
    merged["proto"] = proto or merged.get("proto", "")
    merged["port"] = port or int(merged.get("port") or 0)
    return merged


def render_hero(app, host):
    """Updates the Hero card: active connected VPN > best route > idle live card."""
    if app.worker_running():
        app.show_hero("live")
        return
    connected_route = _resolve_connected_route(app, host)
    route = connected_route or app.best_result()
    is_conn = connected_route is not None
    if route:
        app._hero_route = route
        app._hero_connected = is_conn
        set_mode = getattr(app, "set_hero_mode", None)
        if callable(set_mode):
            set_mode(is_conn)
        app.lbl_rec_name.configure(text=host.loc_name(route.get("city", ""), route.get("node", "")))
        app.lbl_rec_country.configure(text=route.get("country", ""))
        proto, port = route.get("proto"), route.get("port")
        app.lbl_rec_route.configure(text=f" {proto}:{port} " if proto and port else "")
        set_flag = getattr(app, "set_hero_flag", None)
        if callable(set_flag):
            set_flag("rec", route.get("country"))

        ping = route.get("ping")
        loss = route.get("loss")
        dur = route.get("duration")
        spd = route.get("speed_mbps")
        app.rec_stats["ping"].configure(
            text=f"{ping:.0f} {host.t('ms')}" if ping is not None else "–",
            text_color=host.ping_color(ping) if ping is not None else host.TEXT,
        )
        app.rec_stats["loss"].configure(
            text=f"{loss:.0f}%" if loss is not None else "–"
        )
        app.rec_stats["time"].configure(
            text=host.t("secs", v=f"{dur:.1f}") if dur is not None else "–"
        )
        if "speed" in app.rec_stats:
            app.rec_stats["speed"].configure(
                text=f"{spd:.1f} {host.t('mbps')}" if spd is not None else "–",
                text_color=host.speed_color(spd) if spd is not None else host.TEXT,
            )
        app.style_star_button(app.is_starred(route))
        app.show_hero("rec")
    else:
        app._hero_route = None
        app._hero_connected = False
        app.reset_live_idle()
        app.show_hero("live")


def set_target(app, host, caption_key, city, node, country, route):
    """Updates the live card header with the server and route currently being tested/connected."""
    app.lbl_caption.configure(text=host.t(caption_key).upper(), text_color=host.ACCENT)
    app.lbl_target.configure(text=host.loc_name(city, node))
    app.lbl_target_sub.configure(text=country)
    app.lbl_route.configure(text=f" {route} ")
    app.lbl_route.pack(side=host.start(), padx=host.pads(8, 0))
    set_flag = getattr(app, "set_hero_flag", None)
    if callable(set_flag):
        set_flag("live", country)
    app.lbl_ping.configure(text="–", text_color=host.TEXT)
    app.lbl_ping_detail.configure(text=" ")
    app.reset_phases()


def reset_phases(app, host):
    """Resets all five phase progress bars and timing labels to idle."""
    for bar, name_lbl, time_lbl in app.phase_widgets:
        bar.show(0, host.BORDER_2)
        name_lbl.configure(text_color=host.MUTED, font=host.sans(12))
        time_lbl.configure(text="")


def set_phase(app, host, idx, state, secs=None, label_text=None):
    """Updates a single phase indicator on the live card."""
    bar, name_lbl, time_lbl = app.phase_widgets[idx]
    if state == "active":
        bar.busy(host.ACCENT)
        name_lbl.configure(text_color=host.TEXT, font=host.sans(12, True))
        time_lbl.configure(text="…", text_color=host.ACCENT)
        return
    bar.show(1, {"done": host.GOOD, "fail": host.BAD, "warn": host.WARN}.get(state, host.BORDER_2))
    name_lbl.configure(text_color=host.TEXT_2, font=host.sans(12))
    if state == "skip":
        time_lbl.configure(text=host.t("skipped"), text_color=host.MUTED)
    elif label_text is not None:
        time_lbl.configure(
            text=label_text,
            text_color=host.BAD if state == "fail" else host.WARN if state == "warn" else host.GOOD,
        )
    elif state == "fail" and secs is None:
        time_lbl.configure(text=host.t("failed_lc"), text_color=host.BAD)
    else:
        time_lbl.configure(
            text=host.t("secs", v=f"{secs:.1f}") if secs is not None else "",
            text_color=host.BAD if state == "fail" else host.MUTED,
        )


def begin_test(app, host, i, total, executed, city, node, country, route):
    """Starts displaying a queued route test on the live progress card."""
    app.step = (i, total, executed, time.time())
    if app.run:
        app.run.update(current=i, total=total)
    app.set_target("cap_testing", city, node, country, route)
    app.progress_bar.show((i - 1) / total)
    app.lbl_prog_left.configure(
        text=host.t("test_progress", i=host.num(i), total=host.num(total), pct=int((i - 1) / total * 100))
    )
    app.title(f"{host.APP_NAME}  ·  {i}/{total}")


def set_ping(app, host, result):
    """Updates the live ping metric and min/max/loss summary."""
    if result:
        app.lbl_ping.configure(text=f"{result['avg']:.0f}", text_color=host.ping_color(result["avg"]))
        app.lbl_ping_detail.configure(
            text=host.t("ping_detail", a=f"{result['min']:.0f}", b=f"{result['max']:.0f}", c=f"{result['loss']:.0f}")
        )
    else:
        app.lbl_ping.configure(text="–", text_color=host.BAD)
        app.lbl_ping_detail.configure(text=host.t("no_reply"))


def set_connected(app, host, text):
    """Shows or hides the top Connected pill, updates Hero card, and refreshes Windscribe state."""
    app.connected_to = text
    if not text and not app.worker_running():
        app._active_route = None
    if text:
        app.lbl_conn.configure(text=f"   ●  {host.t('connected_chip', x=text)}   ")
        app.lbl_conn.grid()
        bound = app.__dict__.get("_layout_header")
        if callable(bound):
            bound()
        else:
            cls_fn = getattr(type(app), "_layout_header", None)
            if callable(cls_fn):
                cls_fn(app)
    else:
        app.lbl_conn.grid_remove()
    if "rec_card" in app.__dict__ and not app.worker_running():
        render_hero(app, host)
    app.refresh_windscribe_state()


def maybe_verify_connection(app, host):
    """Clears the Connected pill when Windscribe dropped the tunnel behind our back."""
    if not app.connected_to or app.worker_running():
        return
    if app.__dict__.get("_conn_check_busy"):
        return
    now = time.time()
    last = app.__dict__.get("_conn_check_at", 0)
    if now - last < app.CONNECTION_CHECK_SECONDS:
        return
    app._conn_check_at = now
    app._conn_check_busy = True

    def probe():
        probe_fn = getattr(app.worker, "probe_status", None)
        if probe_fn is not None:
            out = probe_fn(timeout=6)
        else:
            out = ""
            try:
                _, out = app.worker.run_cli(["status"], timeout=8)
            except Exception:
                out = ""
        app.post(app._connection_check_done, out)

    threading.Thread(target=probe, daemon=True).start()


def connection_check_done(app, host, out):
    """Handles a background connection-verification read on the UI thread."""
    app._conn_check_busy = False
    if app.worker_running():
        return
    if not out or not app.connected_to:
        return
    if host.WindscribeWorker.is_disconnected_output(out):
        app.set_connected(None)
        app.log_message("Windscribe reports the tunnel is down; clearing the indicator.", "WARN")
