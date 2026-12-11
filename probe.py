"""Quick Find and the smart probe: the two "find me a working tunnel" paths.

Same rule as the other extracted modules: palette, fonts and i18n are read through `host` at call
time. Both entry points call `app.start_job`, which stays on App - this module only decides which
routes to hand it.

Each function takes the App instance first. main.App keeps one-line forwarders with the same names
and signatures.
"""

import diagnostics as diag


host = None     # set by main.py to the main module itself


def end_quick_find(app):
    """Kept for the manual-run cancellation paths; the diagonal search holds no state."""
    app._quick_find = None


def start_quick_find(app):
    """One click: try changing server AND protocol together, keep the first good tunnel.

    One phase on purpose. The old version probed one server through every port, then swept
    servers with the survivors - two long passes that both re-learned what the diagonal
    finds in a few attempts. It also never touched the user's protocol plan, and this one
    does not either: no _probing_routes, so apply_probe_results never runs.
    """
    if app.worker.running:
        return
    cli = app.refresh_cli_status()
    if not cli:
        app.focus_cli_entry()
        return
    available = diag.discover_client_combos(cli, host.DEFAULT_PROTOCOLS)
    combos = diag.quick_probe_combos(available) or available[:12]
    if not combos:
        app.toast(host.t("nothing_to_test"), "warn", ms=3600)
        return
    # The whole pool, not the sidebar scope: Quick Find is the rescue button, and someone
    # pressing it wants a working server anywhere. Start is the one that honours the exact
    # selection and the filters. mix_tiers keeps Pro and Free alternating in the opening.
    # Routes that have carried traffic before are tried first - on a network that has been
    # used before, yesterday's working tunnel beats a diagonal guess. History only reorders
    # the budget; it never bypasses the account check, because is_free comes from the
    # current server list.
    net_fp = ""
    net_mod = getattr(host, "_net", None)
    if net_mod is not None and hasattr(net_mod, "network_fingerprint"):
        try:
            net_fp, _ = net_mod.network_fingerprint()
        except Exception:
            net_fp = ""
    try:
        history = diag.rank_history_for_quick_find(
            app.results, app.starred, app.locations, current_net_fp=net_fp)
    except TypeError:
        history = diag.rank_history_for_quick_find(app.results, app.starred, app.locations)
    routes = diag.build_diagonal_quick_routes(app.locations, app.locations, combos,
                                              mix_tiers=True, history_routes=history)
    if not routes:
        app.toast(host.t("nothing_to_test"), "warn", ms=3600)
        return
    app._probing_routes = None
    app._quick_find = {"routes": routes}
    sw_q = getattr(app, "sw_quality_check", None)
    if sw_q is not None and callable(getattr(sw_q, "get", None)):
        quality_on = bool(sw_q.get())
    else:
        last_cfg = getattr(app, "last_settings", None)
        quality_on = bool(last_cfg.get("quality_check", True)) if isinstance(last_cfg, dict) else True
    app.start_job(
        routes=routes,
        force_stop_on_success=True,
        overrides={"timeout": 15, "settle": 1, "ping_count": 4, "chaos_mode": False,
                   "keep_quick_find": True, "quick_find": True, "quality_check": quality_on},
    )


def start_smart_probe(app):
    """Probes client protocol:port combinations on up to 3 free/fallback servers."""
    if app.worker.running:
        return
    end_quick_find(app)
    cli = app.refresh_cli_status()
    if not cli:
        app.focus_cli_entry()
        return
    candidates = diag.pick_probe_locations(app.scope_locations(), app.locations, max_candidates=3)
    if not candidates:
        app.toast(host.t("nothing_to_test"), "warn", ms=3600)
        return
    combos = diag.discover_client_combos(cli, host.DEFAULT_PROTOCOLS)
    all_routes = [
        {"city": loc["city"], "node": loc.get("location", ""), "country": loc["country"],
         "proto": proto, "port": int(port)}
        for loc in candidates for proto, port in combos
    ]
    initial_routes = [
        {"city": candidates[0]["city"], "node": candidates[0].get("location", ""),
         "country": candidates[0]["country"], "proto": proto, "port": int(port)}
        for proto, port in combos
    ]
    app._probing_routes = all_routes
    app.start_job(
        routes=initial_routes,
        force_stop_on_success=False,
        timeout_override=12,
        ping_count_override=4,
        settle_override=0,
        probe_candidates=candidates,
    )
    if not app.worker.running:
        app._probing_routes = None


def apply_probe_results(app, probe_routes, stopped=False):
    """Narrows enabled protocols and ports to the combinations that actually carried traffic."""
    if not probe_routes:
        return
    probed_keys = {
        (r["city"], r.get("node", ""), r["country"], r["proto"], int(r["port"]))
        for r in probe_routes
    }
    winning_rows = [
        r for r in app.results
        if r.get("status") == "SUCCESS"
        and (r["city"], r.get("node", ""), r["country"], r["proto"], int(r["port"])) in probed_keys
    ]
    # Order the survivors by measured quality, not by the order the probe happened to reach them.
    # narrow_plan_from_probe keeps the order it is given, so this decides which protocol the next
    # run tries first. A winner with no ping reading still counts - it carried traffic, which is
    # all that was asked - so those follow the ranked ones.
    ranked_rows = diag.rank_best_routes(winning_rows)
    winners = []
    seen_winners = set()
    for r in ranked_rows + winning_rows:
        pair = (r["proto"], int(r["port"]))
        if pair not in seen_winners:
            seen_winners.add(pair)
            winners.append(pair)
    if stopped:
        # Stop is not a verdict about the network. Narrowing from a half-finished probe would
        # disable the protocols it never got to test, and silently rewrite the user's settings
        # on a run they just cancelled. The rows already recorded stay in Results/DB.
        app.toast(host.t("probe_stopped"), "info", ms=5000)
        return
    if not winners:
        # Nothing worked, so there is nothing to prefer. Narrowing here would switch off every
        # protocol on the strength of one server, which is the mistake this whole path exists
        # to avoid - leaving the settings alone is the only honest outcome.
        app.toast(host.t("probe_none"), "warn", ms=5000)
        return
    # A protocol with one port cannot survive being switched off because one probe server failed
    # it; ikev2:500 working elsewhere ten minutes ago is proof the protocol itself is fine.
    single_port = {p for p, ports in host.DEFAULT_PROTOCOLS.items() if len(ports) <= 1}
    narrowed = diag.narrow_plan_from_probe(winners, app.priority_order, host.DEFAULT_PROTOCOLS,
                                          preserve_protos=single_port)
    if not narrowed:
        app.toast(host.t("probe_none"), "warn", ms=5000)
        return
    new_order, enabled_protos, enabled_ports = narrowed
    app.priority_order = new_order
    for proto, on in enabled_protos.items():
        if proto in app.protocol_vars:
            app.protocol_vars[proto].set(on)
        for port, p_on in enabled_ports.get(proto, {}).items():
            if proto in app.port_vars and port in app.port_vars[proto]:
                app.port_vars[proto][port].set(p_on)
    app.refresh_protocol_list()
    app.save_all_config()
    app.toast(host.t("probe_done", n=host.num(len(winners))), "success", ms=6000)
