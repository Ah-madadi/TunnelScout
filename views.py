"""Table and insight rendering, and the row context menu.

Lifted out of main.py with the same mechanical change as worker.py and widgets.py: theme colours,
i18n helpers and widget constructors are read through `host` at call time instead of being bare
globals, so a test that patches main.t or main.BG still affects these functions and the
high-contrast palette still reaches them.

Every function takes the App instance as its first argument. main.App keeps one-line forwarding
methods with the same names and signatures, so `app.render_results()` and code that binds
`main.App.render_results` onto a stub keep working unchanged.
"""

import datetime
import tkinter as tk

import i18n


host = None     # set by main.py to the main module itself


def _has_sort_value(col, r):
    """True when *r* has a real sortable value for *col* (missing rows stay at the bottom)."""
    if col == "time":
        return r.get("status") == "SUCCESS" and r.get("duration") is not None
    if col == "ping":
        return r.get("ping") is not None
    if col == "loss":
        return r.get("loss") is not None
    if col == "speed":
        return r.get("speed_mbps") is not None
    if col == "tested":
        return bool(r.get("tested_at"))
    return True


def _sort_missing_last(rows, col, key_fn, reverse):
    """Sorts *rows* by *key_fn* while keeping rows with missing numeric/time values at the bottom."""
    present = [r for r in rows if _has_sort_value(col, r)]
    missing = [r for r in rows if not _has_sort_value(col, r)]
    present.sort(key=key_fn, reverse=reverse)
    return present + missing


def _format_tested_display(ts):
    """Formats a stored ISO timestamp cleanly for the Starred table without losing precision on disk."""
    if not ts:
        return host.t("never_tested")
    text = str(ts).strip()
    if len(text) >= 16 and text[4] == "-" and text[7] == "-":
        today = datetime.date.today().strftime("%Y-%m-%d")
        hm = text[11:16]
        if text[:10] == today:
            return host.t("today_at", hm=hm)
        return f"{text[5:10]} {hm}"
    return text


def _cycle_sort_state(current_col, current_desc, clicked_col):
    """Cycles 3-state sorting; Speed opens descending (highest Mbps first), others ascending."""
    default_desc = clicked_col == "speed"
    if current_col == clicked_col:
        if current_desc != default_desc:
            return None, False
        return clicked_col, (not default_desc)
    return clicked_col, default_desc


def _cycle_multi_sort(specs, clicked_col, add=False):
    """Updates an ordered list of *(col, desc)* sort specs.

    Plain click replaces with a 3-state single-column cycle; Shift+Click (*add=True*) appends a
    secondary tie-breaker, flips it on the second Shift+Click, and removes it on the third.
    """
    specs = list(specs or ())
    default_desc = clicked_col == "speed"
    if not add:
        if len(specs) > 1:
            return [(clicked_col, default_desc)]
        cur_col, cur_desc = specs[0] if specs else (None, False)
        nc, nd = _cycle_sort_state(cur_col, cur_desc, clicked_col)
        return [(nc, nd)] if nc else []
    for idx, (col, desc) in enumerate(specs):
        if col == clicked_col:
            if desc == default_desc:
                specs[idx] = (col, not default_desc)
            else:
                specs.pop(idx)
            return specs
    specs.append((clicked_col, default_desc))
    return specs


def _resolve_sort_specs(app, specs_attr, col_attr, desc_attr):
    """Resolves active *(col, desc)* sort list while staying compatible with single-column attributes."""
    d = app.__dict__
    cls_d = type(app).__dict__
    col = d.get(col_attr, cls_d.get(col_attr))
    if not col:
        return []
    desc = bool(d.get(desc_attr, cls_d.get(desc_attr, False)))
    specs = d.get(specs_attr)
    if specs and specs[0][0] == col:
        return [(col, desc)] + list(specs[1:])
    return [(col, desc)]


def _apply_sort_specs(app, specs_attr, col_attr, desc_attr, specs):
    """Persists multi-column specs alongside legacy single-column *(col, desc)* attributes."""
    clean = list(specs)
    setattr(app, specs_attr, clean)
    setattr(app, col_attr, clean[0][0] if clean else None)
    setattr(app, desc_attr, clean[0][1] if clean else False)


def _starred_fallback_key(col, r):
    """Default per-column key for Starred entries when sorting multiple columns."""
    if col == "#0":
        return (r["city"].lower(), r["node"].lower())
    if col == "country":
        return r["country"].lower()
    if col == "route":
        return (r["proto"] or "", int(r["port"] or 0))
    if col == "status":
        return r.get("status") or ""
    if col == "loss":
        return r["loss"] if r.get("loss") is not None else float("inf")
    if col == "speed":
        return r["speed_mbps"] if r.get("speed_mbps") is not None else -1.0
    return r["ping"] if r.get("ping") is not None else float("inf")


def _paint_sort_headers(app, tree, columns, active_specs, active_desc=False):
    """Updates column header sort arrows (plus priority rank when multi-sorting) across RTL/LTR."""
    if isinstance(active_specs, (list, tuple)):
        specs = list(active_specs)
    elif active_specs:
        specs = [(active_specs, bool(active_desc))]
    else:
        specs = []
    multi = len(specs) > 1
    by_col = {col: (rank, desc) for rank, (col, desc) in enumerate(specs, 1)}
    for key, text, _, _ in columns:
        arrow = ""
        if key in by_col:
            rank, desc = by_col[key]
            sym = "↓" if desc else "↑"
            arrow = f"  {sym}{rank}" if multi else f"  {sym}"
        title = host.vis(host.t(text))
        tree.heading(
            app.tree_key(key),
            text=(arrow.strip() + "  " + title) if arrow and i18n.RTL else title + arrow,
        )

# Colours are NOT imported from theme: the palette is swapped at runtime by apply_theme(), so a
# from-import here would freeze the dark values and high contrast would never reach the tables.
# Every one of these is read as `host.<NAME>` at call time, the same rule widgets.py follows.


def _smart_sort_tuple(r):
    """Comparable Smart Rank tuple matching diagnostics.rank_best_routes."""
    loss = r.get("loss")
    ping = r.get("ping")
    return (
        host.diag.route_health(loss),
        host.diag.route_score(ping, loss),
        loss or 0,
        ping,
        r.get("duration") or 0,
    )


def _smart_rank_results(rows):
    """Orders Results rows with Smart Rank first, then DROPPED/FAILURE newest-first."""
    ok = [r for r in rows if r.get("status") == "SUCCESS" and r.get("ping") is not None]
    other = [r for r in rows if not (r.get("status") == "SUCCESS" and r.get("ping") is not None)]
    ok.sort(key=_smart_sort_tuple)
    other.reverse()
    other.sort(key=lambda r: 0 if r.get("status") == "DROPPED" else 1)
    return ok + other


def _smart_rank_starred(entries):
    """Orders Starred entries by Smart Rank on tested successes, keeping failed/untested below."""
    ok = [p for p in entries if p[1].get("status") == "SUCCESS" and p[1].get("ping") is not None]
    failed = [p for p in entries if not (p[1].get("status") == "SUCCESS" and p[1].get("ping") is not None) and p[1].get("status")]
    untested = [p for p in entries if not p[1].get("status")]
    ok.sort(key=lambda p: _smart_sort_tuple(p[1]))
    return ok + failed + untested


def _sync_smart_pills(app):
    """Keeps the Smart Rank toolbar pill states synced with each table's active sort mode."""
    d = app.__dict__
    pairs = (
        (d.get("btn_results_smart"), bool(d.get("results_smart")) and not _resolve_sort_specs(app, "sort_specs", "sort_col", "sort_desc")),
        (d.get("btn_best_smart"), not _resolve_sort_specs(app, "best_sort_specs", "best_sort_col", "best_sort_desc")),
        (d.get("btn_starred_smart"), bool(d.get("starred_smart")) and not _resolve_sort_specs(app, "starred_sort_specs", "starred_sort_col", "starred_sort_desc")),
    )
    for btn, active in pairs:
        if btn is None:
            continue
        try:
            btn.configure(
                fg_color=host.ACCENT_SOFT if active else "transparent",
                border_color=host.ACCENT_LINE if active else host.BORDER_2,
                text_color=host.TEXT if active else host.TEXT_2,
            )
        except (tk.TclError, AttributeError):
            pass


def render_results(app):
    """The Results table: filter buttons, the search query, then the rows."""
    if not hasattr(app, "tree"):
        return
    query = app.entry_search.get().strip().lower()
    source_rows = app.visible_results() if hasattr(app, "visible_results") else app.results
    ok = sum(1 for r in source_rows if r["status"] == "SUCCESS")
    counts = {"All": len(source_rows), "Connected": ok, "Failed": len(source_rows) - ok}
    filter_sig = (app.result_filter, len(source_rows), ok, host.i18n.LANG)
    if app.__dict__.get("_last_filter_sig") != filter_sig:
        app.__dict__["_last_filter_sig"] = filter_sig
        for name, b in app.filter_buttons.items():
            active = name == app.result_filter
            b.configure(text=f"{host.t(app.FILTER_KEYS[name])}  {host.num(counts[name])}",
                        fg_color=host.ACCENT_SOFT if active else "transparent",
                        border_color=host.ACCENT_LINE if active else host.BORDER_2,
                        text_color=host.TEXT if active else host.TEXT_2)

    rows = []
    for r in source_rows:
        if app.result_filter == "Connected" and r["status"] != "SUCCESS":
            continue
        if app.result_filter == "Failed" and r["status"] == "SUCCESS":
            continue
        if query and not search_matches(app, r, query):
            continue
        rows.append(r)
    sort_specs = _resolve_sort_specs(app, "sort_specs", "sort_col", "sort_desc")
    use_smart = bool(app.__dict__.get("results_smart")) and not sort_specs
    if sort_specs:
        for col, desc in reversed(sort_specs):
            rows = _sort_missing_last(rows, col, app.SORT_KEYS[col], desc)
    elif use_smart:
        rows = _smart_rank_results(rows)
    else:
        rows.reverse()  # newest first
    _sync_smart_pills(app)

    app.tree.delete(*app.tree.get_children())
    # One key set for the whole render. is_starred() rebuilds the row key and scans every starred
    # entry per call, so a full table was rows x stars key builds on every render - including each
    # keystroke in the search box. Measured 6.6 ms against 0.4 ms on 1091 rows.
    starred_keys = {host.route_key(s) for s in app.starred}
    for n, r in enumerate(rows):
        tags = ["odd" if n % 2 else "even"]
        if r["status"] != "SUCCESS":
            tags.append("muted")
        name = host.loc_name(r["city"], r["node"])
        row_route = host.route_from_result(r)
        if row_route and host.route_key(row_route) in starred_keys:
            name = f"★  {name}"
        app.tree_insert(app.tree, str(r["id"]), name,
                        app.dots.get(r["status"], app.dots["FAILURE"]),
                        app.result_values(r), tags)

    if not app.results:
        app.lbl_empty.configure(text=host.t("empty_results"))
        app.lbl_empty.place(relx=0.5, rely=0.5, anchor="center")
    elif not rows:
        app.lbl_empty.configure(text=host.t("empty_filter"))
        app.lbl_empty.place(relx=0.5, rely=0.5, anchor="center")
    else:
        app.lbl_empty.place_forget()


def search_haystack(app, r):
    """The lowercase string a row is searched by, built once and kept next to it.

    Cached on the row dict itself, not in a side table: the cache then lives exactly as long as the
    row it describes, and a cleared run cannot leave stale entries behind under a reused id.
    Rebuilt only when the status text it was built from changed, because that text is part of what
    the query is matched against.
    """
    status = app.status_text(r)
    cached = r.get("_search_haystack")
    if cached is not None and cached[0] == status:
        return cached[1]
    hay = " ".join((host.loc_name(r["city"], r["node"]), r["country"],
                    f"{r['proto']}:{r['port']}", status)).lower()
    r["_search_haystack"] = (status, hay)
    return hay


def search_matches(app, r, query):
    """Every whitespace-separated token has to appear, in any order."""
    hay = search_haystack(app, r)
    return all(tok in hay for tok in query.split())


def render_starred(app):
    """Fills the Starred view: server, country, route, result, ping, loss, speed, and tested time."""
    if not hasattr(app, "starred_tree"):
        return
    app.starred_tree.delete(*app.starred_tree.get_children())
    if not app.starred:
        app.lbl_starred_empty.configure(text=host.t("starred_empty"))
        app.lbl_starred_empty.place(relx=0.5, rely=0.5, anchor="center")
        return
    app.lbl_starred_empty.place_forget()

    live_by_key = {}
    for row in getattr(app, "results", ()) or ():
        rk = host.route_from_result(row)
        if rk:
            live_by_key[host.route_key(rk)] = row

    entries = []
    for orig in app.starred:
        rk = host.route_from_result(orig)
        live = live_by_key.get(host.route_key(rk)) if rk else None
        if live is not None and orig.get("loss") is None and live.get("loss") is not None:
            merged = dict(orig, loss=live.get("loss"))
        else:
            merged = orig
        entries.append((orig, merged))

    starred_specs = _resolve_sort_specs(app, "starred_sort_specs", "starred_sort_col", "starred_sort_desc")
    use_smart = bool(app.__dict__.get("starred_smart")) and not starred_specs
    use_custom_key = len(starred_specs) == 1 and hasattr(app, "starred_sort_key")
    if starred_specs:
        for col, desc in reversed(starred_specs):
            if col == "tested":
                tested_items = [pair for pair in entries if pair[1].get("tested_at")]
                untested_items = [pair for pair in entries if not pair[1].get("tested_at")]
                tested_items.sort(key=lambda pair: pair[1]["tested_at"], reverse=desc)
                entries = tested_items + untested_items
            else:
                present = [pair for pair in entries if _has_sort_value(col, pair[1])]
                missing = [pair for pair in entries if not _has_sort_value(col, pair[1])]
                if use_custom_key and col == app.__dict__.get("starred_sort_col"):
                    present.sort(key=lambda pair: app.starred_sort_key(pair[1]), reverse=desc)
                else:
                    present.sort(key=lambda pair, c=col: _starred_fallback_key(c, pair[1]), reverse=desc)
                entries = present + missing
    elif use_smart:
        entries = _smart_rank_starred(entries)
    _sync_smart_pills(app)

    # Sorted order is not the list order, and equal dicts are indistinguishable by value.
    true_index = {id(r): i for i, r in enumerate(app.starred)}
    dots = getattr(app, "dots", {})
    for n, (orig, r) in enumerate(entries):
        route = f"{r['proto']}:{r['port']}" if r["proto"] else "–"
        ping = f"{r['ping']} {host.t('ms')}" if r.get("ping") is not None else "–"
        loss_val = r.get("loss")
        loss_txt = f"{loss_val:.0f}%" if loss_val is not None else "–"
        spd = r.get("speed_mbps")
        speed = f"{spd:.1f} {host.t('mbps')}" if spd is not None else "–"
        raw_status = r.get("status")
        status = app.status_label(raw_status) if raw_status else "–"
        tested = _format_tested_display(r.get("tested_at"))
        tags = ["odd" if n % 2 else "even"]
        if raw_status and raw_status != "SUCCESS":
            tags.append("muted")
        dot = dots.get(raw_status, dots.get("UNTESTED"))
        app.tree_insert(app.starred_tree, str(true_index.get(id(orig), 0)),
                        host.loc_name(r["city"], r["node"]),
                        dot, (r["country"], route, status, ping, loss_txt, speed, tested),
                        tuple(tags))


def render_best(app):
    rows = app.best_routes()[:100]
    best_specs = _resolve_sort_specs(app, "best_sort_specs", "best_sort_col", "best_sort_desc")
    if best_specs and hasattr(app, "SORT_KEYS"):
        for col, desc in reversed(best_specs):
            if col in app.SORT_KEYS:
                rows = _sort_missing_last(rows, col, app.SORT_KEYS[col], desc)
    _sync_smart_pills(app)
    app.best_tree.delete(*app.best_tree.get_children())
    for n, r in enumerate(rows, 1):
        health = host.diag.route_health(r.get("loss"))
        dot_key = "slow" if health > 1 else host.ping_quality(r["ping"])
        spd = r.get("speed_mbps")
        app.tree_insert(app.best_tree, str(r["id"]), f"{n}.  {host.loc_name(r['city'], r['node'])}",
                        app.dots[dot_key],
                        (r["country"], f"{r['proto']}:{r['port']}",
                         f"{r['ping']:.0f} {host.t('ms')}",
                         f"{r['loss']:.0f}%" if r["loss"] is not None else "–",
                         host.t("secs", v=f"{r['duration']:.1f}"),
                         f"{spd:.1f} {host.t('mbps')}" if spd is not None else "–"),
                        ("odd" if n % 2 == 0 else "even",))


def render_stats(app):
    rows = app.visible_results() if hasattr(app, "visible_results") else app.results
    total = len(rows)
    ok_rows = [r for r in rows if r["status"] == "SUCCESS"]
    s = app.stat_labels
    s["ok"].configure(text=host.num(len(ok_rows)))
    s["fail"].configure(text=host.num(total - len(ok_rows)))
    s["rate"].configure(text=f"{len(ok_rows) / total:.0%}" if total else "–")
    best = app.best_result()
    s["best"].configure(text=f"{best['ping']:.0f} {host.t('ms')}" if best else "–",
                        text_color=host.ping_color(best["ping"]) if best else host.TEXT)
    s["avg"].configure(text=host.t("secs", v=f"{sum(r['duration'] for r in ok_rows) / len(ok_rows):.1f}")
                       if ok_rows else "–")


def render_insights(app):
    """Per-protocol success rates, updating the rows in place.

    This used to destroy and recreate every row on each finished test. During a sweep that is
    thousands of widget creations, all to change one percentage - so the rows are built once per
    protocol and only their text, colour and bar width move afterwards.
    """
    stats = {}
    for r in (app.visible_results() if hasattr(app, "visible_results") else app.results):
        s = stats.setdefault(r["proto"], [0, 0])
        s[1] += 1
        if r["status"] == "SUCCESS":
            s[0] += 1

    rows = app.__dict__.setdefault("_insight_rows", {})
    empty = rows.get(None)

    if not stats:
        for key, widgets in list(rows.items()):
            if key is not None:
                widgets["row"].pack_forget()
        if empty is None:
            empty = host.label(app.works_rows, host.t("works_empty"), 11, host.MUTED, wraplength=250)
            rows[None] = empty
        empty.pack(anchor=host.a_start(), fill="x")
        _render_tip(app, stats)
        return

    if empty is not None:
        empty.pack_forget()

    ordered = sorted(stats.items(), key=lambda kv: -kv[1][0] / kv[1][1])
    for proto, (ok, total) in ordered:
        rate = ok / total
        entry = rows.get(proto)
        if entry is None:
            row = host.frame(app.works_rows, fg_color=host.CARD)
            top = host.frame(row, fg_color=host.CARD)
            top.pack(fill="x")
            name_lbl = host.label(top, host.PROTO_NAMES.get(proto, proto), 12)
            name_lbl.pack(side=host.start())
            rate_lbl = host.label(top, "", font=host.mono(11))
            rate_lbl.pack(side=host.end())
            count_lbl = host.label(top, "", font=host.mono(11), text_color=host.MUTED)
            count_lbl.pack(side=host.end(), padx=host.pads(0, 10))
            bar = host.Bar(row, host.BORDER, host.rate_color(rate), height=6, corner_radius=3)
            bar.show(rate)
            bar.pack(fill="x", pady=(4, 0))
            entry = {"row": row, "rate": rate_lbl, "count": count_lbl, "bar": bar}
            rows[proto] = entry

        entry["rate"].configure(text=f"{rate:.0%}")
        entry["count"].configure(text=f"{ok}/{total}")
        # The colour is the tier, and the bar carries it; only touch it when the tier moves.
        colour = host.rate_color(rate)
        if entry.get("colour") != colour:
            entry["colour"] = colour
            try:
                entry["bar"].configure(fg_color=colour)
            except (tk.TclError, AttributeError):
                pass
        try:
            entry["bar"].show(rate)
        except (tk.TclError, AttributeError):
            pass

    # Anything no longer in the data (a cleared run) is parked, not rebuilt later.
    for proto, entry in list(rows.items()):
        if proto is not None and proto not in stats:
            entry["row"].pack_forget()
            del rows[proto]

    # Keep the visible order matching the ranking without churning unchanged slots.
    desired = [rows[p]["row"] for p, _ in ordered]
    try:
        current = list(app.works_rows.pack_slaves())
    except Exception:
        current = None
    if current != desired:
        if current is not None:
            for w in current:
                w.pack_forget()
        for w in desired:
            w.pack(fill="x", pady=(0, 10))

    _render_tip(app, stats)


def _render_tip(app, stats):
    """The "these protocols are struggling" hint, shown only when it has something to say."""
    weak = [p for p, (ok, total) in stats.items() if total >= 4 and ok / total < 0.4]
    if weak and len(weak) < len(stats) and not app.worker_running():
        names = host.t("and").join(host.PROTO_NAMES.get(p, p) for p in weak)
        app.lbl_tip.configure(text=host.t("tip_one" if len(weak) == 1 else "tip_many", names=names))
        app.lbl_tip.pack(fill="x", padx=16, pady=(2, 0), before=app.works_pad)
    else:
        app.lbl_tip.pack_forget()


def toggle_results_smart_rank(app):
    """Toggles Smart Rank ordering on the Results tab."""
    cur_specs = _resolve_sort_specs(app, "sort_specs", "sort_col", "sort_desc")
    want = True if cur_specs else not bool(app.__dict__.get("results_smart"))
    app.results_smart = want
    _apply_sort_specs(app, "sort_specs", "sort_col", "sort_desc", [])
    if "tree" in app.__dict__ and "RESULT_COLUMNS" in type(app).__dict__:
        _paint_sort_headers(app, app.tree, app.RESULT_COLUMNS, [])
    render_results(app)


def reset_best_smart_rank(app):
    """Restores Smart Rank ordering on the Best routes tab (clears column sorts)."""
    _apply_sort_specs(app, "best_sort_specs", "best_sort_col", "best_sort_desc", [])
    if "best_tree" in app.__dict__ and "BEST_COLUMNS" in type(app).__dict__:
        _paint_sort_headers(app, app.best_tree, app.BEST_COLUMNS, [])
    render_best(app)


def toggle_starred_smart_rank(app):
    """Toggles Smart Rank ordering on the Starred tab."""
    cur_specs = _resolve_sort_specs(app, "starred_sort_specs", "starred_sort_col", "starred_sort_desc")
    want = True if cur_specs else not bool(app.__dict__.get("starred_smart"))
    app.starred_smart = want
    _apply_sort_specs(app, "starred_sort_specs", "starred_sort_col", "starred_sort_desc", [])
    if "starred_tree" in app.__dict__ and "STARRED_COLUMNS" in type(app).__dict__:
        _paint_sort_headers(app, app.starred_tree, app.STARRED_COLUMNS, [])
    render_starred(app)


def on_sort(app, col, add=False):
    app.results_smart = False
    cur = _resolve_sort_specs(app, "sort_specs", "sort_col", "sort_desc")
    specs = _cycle_multi_sort(cur, col, add=add)
    _apply_sort_specs(app, "sort_specs", "sort_col", "sort_desc", specs)
    _paint_sort_headers(app, app.tree, app.RESULT_COLUMNS, specs)
    render_results(app)


def on_best_sort(app, col, add=False):
    """Three-state column sorting for Best routes; Shift+Click appends secondary tie-breakers."""
    cur = _resolve_sort_specs(app, "best_sort_specs", "best_sort_col", "best_sort_desc")
    specs = _cycle_multi_sort(cur, col, add=add)
    _apply_sort_specs(app, "best_sort_specs", "best_sort_col", "best_sort_desc", specs)
    _paint_sort_headers(app, app.best_tree, app.BEST_COLUMNS, specs)
    render_best(app)


def on_starred_sort(app, col, add=False):
    """Three-state column sorting for Starred; Shift+Click appends secondary tie-breakers."""
    app.starred_smart = False
    cur = _resolve_sort_specs(app, "starred_sort_specs", "starred_sort_col", "starred_sort_desc")
    specs = _cycle_multi_sort(cur, col, add=add)
    _apply_sort_specs(app, "starred_sort_specs", "starred_sort_col", "starred_sort_desc", specs)
    _paint_sort_headers(app, app.starred_tree, app.STARRED_COLUMNS, specs)
    render_starred(app)


def build_row_menu(app, connect_label, connect_ok, test_label, star_label):
    """Rebuild the row menu so it contains exactly the entries that apply to this selection.

    Windows Tk accepts entryconfigure(hide=True) and then draws the entry anyway, so "absent" can
    only be achieved by not adding it. Rebuilding rather than delete()-ing an entry keeps the
    indices stable - Connect is always 0, Star is 2 with a Test entry between them and 1 without,
    and tests that address entries by index have a fixed thing to assert.
    """
    menu = app.row_menu
    menu.delete(0, "end")
    menu.add_command(label=connect_label,
                     state="normal" if connect_ok else "disabled",
                     command=lambda: app.connect_selected(app._menu_tree))
    if test_label:
        menu.add_command(label=test_label,
                         command=lambda: app.test_selected_routes(app._menu_tree))
    menu.add_command(label=star_label, command=lambda: app.star_selected(app._menu_tree))
    menu.add_separator()
    menu.add_command(label=host.vis(host.t("menu_copy_route")),
                     command=lambda: app.copy_selected("route"))
    menu.add_command(label=host.vis(host.t("menu_copy_row")),
                     command=lambda: app.copy_selected("row"))


def show_row_menu(app, event, tree):
    row = tree.identify_row(event.y)
    if not row:
        return
    # Right-clicking a row that is already part of a selection must keep that selection: Shift or
    # Ctrl built it, and a plain selection_set() would throw it away and act on one row.
    if row not in tree.selection():
        tree.selection_set(row)
    tree.focus(row)
    app._menu_tree = tree
    picked = len(tree.selection())
    # The entry always names the server a click will use - the one under the cursor. On a single
    # row that confirms the target; with five rows selected it is the only thing that says which
    # of them the click means, and Tk on Windows cannot grey a menu entry to say "disabled", so
    # the wording has to carry it. While a run is going the same wording stays and the click is
    # refused in connect_result, which already reports that a run is in progress.
    under = app.result_at(tree, row)
    place = host.loc_name(under["city"], under.get("node", "")) if under else host.t("this_route")
    # The label must describe what the click will do: star unless every selected row is starred.
    if tree is getattr(app, "starred_tree", None):
        picked_rows = [app.starred[int(i)] for i in tree.selection()
                       if i.isdigit() and int(i) < len(app.starred)]
    else:
        picked_rows = [app.results[int(i)] for i in tree.selection()
                       if i.isdigit() and int(i) < len(app.results)]
    # "Test" runs the selected routes, so it is a scope action: on one row it is a slower synonym
    # for Connect and is left out entirely. Routeless favourites (a synced server with no protocol
    # yet) cannot be tested, so only the rows that name a route count.
    runnable = sum(1 for r in picked_rows if r.get("proto") and r.get("port"))
    # A routeless favourite has no route_key, so it cannot answer "is every row starred?". Drop the
    # empty ones instead of passing {}: route_key({}) raises KeyError and opening the menu on such a
    # row closed the whole app.
    keys = {host.route_key(route) for route in (host.route_from_result(r) for r in picked_rows) if route}
    all_starred = bool(keys) and all(
        any(host.route_key(s) == k for s in app.starred) for k in keys)
    star_key = ("menu_unstar_n" if all_starred else "menu_star_n") if picked > 1 \
        else ("menu_unstar" if all_starred else "menu_star")
    # Through the app, not this module: tests replace App.build_row_menu with a recorder, and a
    # direct call here would quietly build the real menu on top of their stub.
    app.build_row_menu(
        connect_label=host.vis(host.t("menu_connect", place=place)),
        connect_ok=not app.worker.running,
        test_label=host.vis(host.t("menu_test_n", n=host.num(runnable))) if runnable > 1 else None,
        star_label=host.vis(host.t(star_key, n=host.num(picked))))
    try:
        app.row_menu.tk_popup(event.x_root, event.y_root)
    finally:
        app.row_menu.grab_release()


def copy_selected(app, what):
    """Copies one row, or every selected row when several are picked."""
    tree = app._menu_tree
    sel = tree.selection()
    if tree is getattr(app, "starred_tree", None):
        rows = [app.starred[int(i)] for i in sel if i.isdigit() and int(i) < len(app.starred)]
    else:
        rows = [app.results[int(i)] for i in sel if i.isdigit() and int(i) < len(app.results)]
    if not rows:
        return
    if what == "route":
        # One route per line: this is what the user pastes into a message or a note.
        text = "\n".join(
            f"{r['city']}  {r['proto']}:{r['port']}" if r.get("proto")
            else f"{r['city']}  (no route)" for r in rows)
    else:
        lines = []
        for r in rows:
            if tree is getattr(app, "starred_tree", None):
                route = f"{r['proto']}:{r['port']}" if r.get("proto") else "–"
                ping = f"{r['ping']} {host.t('ms')}" if r.get("ping") is not None else "–"
                lines.append("\t".join((host.loc_name(r["city"], r["node"]), r["country"], route,
                                        app.status_label(r["status"]) if r.get("status") else "–",
                                        ping)))
            else:
                lines.append("\t".join((host.loc_name(r["city"], r["node"]),) + app.result_values(r)))
        text = "\n".join(lines)
    app.clipboard_clear()
    app.clipboard_append(text)
    app.toast(host.t("copied"), "success", ms=1800)
