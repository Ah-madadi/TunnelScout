"""The test scope, the location list summary, and the starred-route state behind the filters.

Takes explicit `(app, host)` arguments instead of a module-level `host` global so stubs,
monkeypatched tests, and frozen `__main__` builds all resolve cleanly.

Everything cross-cutting is read from `host` at call time (`loc_key`, `t`, `num`, `trunc`,
`LocationManager`, `route_from_result`, `route_key`, `i18n`) and every sibling helper is called
through `app` - `app.scope_locations()`, `app.test_count()` and friends - because many test stubs
override or bind those individually, and a direct module call here would quietly bypass them.
"""


def scope_locations(app, host):
    """The locations a run would test, after the selection and the favourites filter."""
    if app.selected_keys:
        locs = [l for l in app.locations if host.loc_key(l) in app.selected_keys]
    else:
        locs = app.locations
    # The sidebar filters live here, the one place the test count and the run both read from, so
    # the header and the queue can never disagree about what is being tested.
    if app.filter_favourites:
        keys = app.starred_keys()
        locs = [l for l in locs if host.loc_key(l) in keys]
    return locs


def servers_in(host, n, countries):
    """'7 servers in 3 countries', singular-aware."""
    if countries == 1:
        return host.t("servers_in_one", n=host.num(n))
    return host.t("servers_in", n=host.num(n), c=host.num(countries))


def scope_summary(app, host):
    """(title, subtitle) describing the selected locations."""
    if not app.selected_keys:
        return (host.t("all_servers"),
                app.servers_in(len(app.locations),
                               len({l["country"] for l in app.locations})))
    chosen = app.scope_locations()
    names, covered = [], set()
    for continent in sorted({l["continent"] for l in app.locations}):
        group = [l for l in app.locations if l["continent"] == continent]
        if all(host.loc_key(l) in app.selected_keys for l in group):
            names.append(host.i18n.region_name(continent))
            covered.update(l["country"] for l in group)
    for country in sorted({l["country"] for l in chosen} - covered):
        group = [l for l in app.locations if l["country"] == country]
        if all(host.loc_key(l) in app.selected_keys for l in group):
            names.append(country)
        else:
            names.extend(sorted({l["city"] for l in chosen if l["country"] == country}))
    sep = "، " if host.i18n.RTL else ", "
    title = sep.join(names[:2]) + (host.t("more", n=len(names) - 2) if len(names) > 2 else "")
    return title, app.servers_in(len(chosen), len({l["country"] for l in chosen}))


def refresh_locations_info(app, host):
    """The missing-list hint and the 'last updated' tooltip in the sidebar."""
    updated = host.LocationManager.last_updated()
    app.tip_update_list.text = host.t("update_tip") + "\n" + (
        host.t("current_list", d=updated.strftime("%Y-%m-%d %H:%M")) if updated
        else host.t("no_list_yet"))
    if app.locations:
        app.lbl_no_locations.pack_forget()
    else:
        app.lbl_no_locations.pack(fill="x", padx=16, pady=(6, 0),
                                  after=app.locations_hint_anchor)


def on_locations_chosen(app, host, keys):
    """Applies the scope picker's result.

    An empty set from the picker means the user unticked everything, and turning that into a
    199-server sweep is the opposite of what they asked for. Checked before the intersect,
    because a set of keys that all fail to match would otherwise arrive here as empty too.
    """
    if not keys or not (set(keys) & app.all_keys):
        app.toast(host.t("picker_needs_one"), "warn", ms=3200)
        return
    keys = set(keys) & app.all_keys
    app.selected_keys = set() if keys == app.all_keys else keys
    app.update_scope_preview(user_change=True)
    app.save_all_config()


def test_count(app):
    """The scope as configured, before "Skip already tested" takes anything out of it."""
    return len(app.scope_locations()) * sum(len(p) for p in app.get_plan().values())


def pending_test_count(app):
    """What a run would actually execute right now.

    With "Skip already tested" on, the number on the Start button has to be the number of
    tests that will run, not the size of the selection - otherwise the button promises 7,128
    tests and the run does 40. The already-tested set comes back in one query; the loop is
    over the scope, not over the database.
    """
    if not app.sw_resume.get():
        return app.test_count()
    db = getattr(app, "db", None) or getattr(getattr(app, "worker", None), "db", None)
    tested_keys = getattr(db, "tested_route_keys", None)
    if tested_keys is None:
        return app.test_count()        # a stub, or a database older than this method
    try:
        # Same rule as the run itself: what was tested on another network is not tested here.
        tested = tested_keys(net_fp=app.__dict__.get("_current_net_fp") or None)
    except Exception:
        return app.test_count()
    plan = app.get_plan()
    remaining = 0
    for loc in app.scope_locations():
        for proto, ports in plan.items():
            for port in ports:
                if (loc.get("location", ""), loc["city"], loc["country"],
                        proto, int(port)) not in tested:
                    remaining += 1
    return remaining


def on_resume_toggle(app):
    """Toggling "Skip already tested" changes what Start will run, so say so at once."""
    app.update_scope_preview(user_change=True)
    app.save_all_config()


def set_sidebar_filters(app, host):
    """Applies the two sidebar switches to the test scope and saves them."""
    app.filter_favourites = bool(app.sw_sidebar_fav.get())
    if app.filter_favourites and not app.starred:
        # Turning it on with nothing starred hides every server and the count reads zero with no
        # explanation. Say where the favourites come from instead.
        app.toast(host.t("favourites_empty_tip"), "warn", ms=3200)
    app.update_scope_preview(user_change=True)
    app.save_all_config()


def is_starred(app, host, result):
    """True when this result's server and route are in the starred list."""
    route = host.route_from_result(result)
    return bool(route) and any(host.route_key(r) == host.route_key(route) for r in app.starred)


def sync_starred_pings(app):
    """Persists any Starred updates recorded during a sweep or single route connection."""
    testing = app.__dict__.get("_testing_starred", False)
    dirty = app.__dict__.get("_starred_dirty", False)
    if not (testing or dirty):
        return
    app._testing_starred = False
    app._starred_dirty = False
    if app.starred:
        app.save_all_config()
        app._refresh_view("Starred")


def starred_keys(app):
    """The loc_keys the "favourites only" filter accepts: client favourites AND starred routes.

    A starred route proves the server works, so it belongs in the location filter too; the client
    favourites are servers the user marked without this app ever testing them.
    """
    keys = set(app.client_favs)
    keys |= {f"{r['country']}|{r['city']}|{r['node']}" for r in app.starred}
    return keys


def valid_starred(app):
    """The starred entries that can actually be tested: a server and a protocol:port."""
    return [r for r in app.starred if r.get("proto") and r.get("port")]


def update_scope_preview(app, host, user_change=False):
    """Redraws the scope card and the Start button's test count."""
    if not hasattr(app, "btn_start") or not hasattr(app, "lbl_scope_tests"):
        return
    title, sub = app.scope_summary()
    servers = len(app.scope_locations())
    routes = sum(len(p) for p in app.get_plan().values())
    tests = servers * routes
    app.lbl_scope_title.configure(text=host.trunc(title, 30))
    app.lbl_scope_sub.configure(text=sub)
    app.lbl_scope_math.configure(text=host.t("scope_math", s=host.num(servers),
                                            r=host.num(routes)))
    # The headline number follows "Skip already tested": it is what Start will run.
    tests = app.pending_test_count()
    app.lbl_scope_tests.configure(text=host.t("tests_n", n=host.num(tests)))
    if app.worker_running():
        return
    if user_change:
        app.run = None
    app.btn_start.configure(text=host.t("start_n", n=host.num(tests)) if tests
                            else host.t("start"))
    app.render_header()
    if app.live_card.winfo_ismapped() or not app.best_result():
        app.render_hero()
