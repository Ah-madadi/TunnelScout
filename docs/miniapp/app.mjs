import {
  ADVISORY_FALLBACK_URL,
  ADVISORY_LIVE_URL,
  PROTO_LABELS,
  RELEASES_PAGE_URL,
  formatClientsLabel,
  formatRelativeTime,
  formatShareSummary,
  isDatacenterIsp,
  normalizeIspKey,
  parseAdvisorySnapshot,
  parseLaunchParams,
  resolveIspLabel,
  selectWindowRoutes,
  selectWindowServers,
  serverSearchCopyText,
  tr,
} from "./advisory_core.mjs";

const CACHE_KEY = "ts_advisory_cache_v1";
const PREF_LANG_KEY = "ts_miniapp_lang";
const PREF_THEME_KEY = "ts_miniapp_theme";
const PREF_ISP_KEY = "ts_miniapp_isp";
const PREF_WIN_KEY = "ts_miniapp_win";

const tg = globalThis.Telegram?.WebApp || null;

const el = {
  root: document.documentElement,
  themeMeta: document.querySelector('meta[name="theme-color"]'),
  statusBadge: document.getElementById("status-badge"),
  statusText: document.getElementById("status-text"),
  subtitle: document.getElementById("subtitle"),
  langBtns: [...document.querySelectorAll(".lang-btn")],
  themeToggle: document.getElementById("theme-toggle"),
  refreshBtn: document.getElementById("refresh-btn"),
  searchInput: document.getElementById("isp-search"),
  detectBtn: document.getElementById("detect-isp-btn"),
  detectNotice: document.getElementById("detect-notice"),
  chipsRow: document.getElementById("isp-chips"),
  segBtns: [...document.querySelectorAll(".seg-btn")],
  routeCount: document.getElementById("route-count"),
  updatedAt: document.getElementById("updated-at"),
  windowNotice: document.getElementById("window-notice"),
  serversSection: document.getElementById("servers-section"),
  routesSection: document.getElementById("routes-section"),
  copySummaryBtn: document.getElementById("copy-summary-btn"),
  privacyNote: document.getElementById("privacy-note"),
  desktopLink: document.getElementById("desktop-link"),
  toast: document.getElementById("toast"),
};

const launch = parseLaunchParams({
  startParam: tg?.initDataUnsafe?.start_param || "",
  search: globalThis.location?.search || "",
  navLang: tg?.initDataUnsafe?.user?.language_code || globalThis.navigator?.language || "",
});

const state = {
  lang: readStorage(PREF_LANG_KEY) || launch.lang || "fa",
  theme: launch.theme || readStorage(PREF_THEME_KEY) || "velvet",
  selectedIsp: launch.ispKey || readStorage(PREF_ISP_KEY) || "",
  preferredWindow: launch.window || readStorage(PREF_WIN_KEY) || "48h",
  search: "",
  source: "loading",
  snapshot: parseAdvisorySnapshot(null),
  detectBanner: null,
  copiedRoute: "",
  toastTimer: null,
};

function readStorage(key) {
  try {
    return globalThis.localStorage?.getItem(key) || "";
  } catch {
    return "";
  }
}

function writeStorage(key, value) {
  try {
    globalThis.localStorage?.setItem(key, value);
  } catch {
    // ignore private-mode quota failures
  }
}

function hapticSelect() {
  try {
    tg?.HapticFeedback?.selectionChanged?.();
  } catch {
    // ignore outside Telegram
  }
}

function hapticSuccess() {
  try {
    tg?.HapticFeedback?.notificationOccurred?.("success");
  } catch {
    // ignore outside Telegram
  }
}

function showToast(message) {
  el.toast.textContent = message;
  el.toast.hidden = false;
  if (state.toastTimer) clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => {
    el.toast.hidden = true;
  }, 2600);
}

async function copyText(text) {
  try {
    if (globalThis.navigator?.clipboard?.writeText) {
      await globalThis.navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // fall through to textarea fallback for older Android WebViews
  }
  try {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "readonly");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(area);
    return ok;
  } catch {
    return false;
  }
}

async function fetchJsonWithTimeout(url, timeoutMs, extraHeaders = {}) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const resp = await fetch(url, {
      method: "GET",
      signal: ctrl.signal,
      headers: { Accept: "application/json", ...extraHeaders },
      cache: "no-store",
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    return await resp.json();
  } finally {
    clearTimeout(timer);
  }
}

function applyTheme() {
  const mode = state.theme === "light" ? "light" : "velvet";
  state.theme = mode;
  el.root.dataset.theme = mode;
  const bgHex = mode === "light" ? "#f4f6f9" : "#101013";
  if (el.themeMeta) el.themeMeta.setAttribute("content", bgHex);
  try {
    tg?.setHeaderColor?.(bgHex);
    tg?.setBackgroundColor?.(bgHex);
  } catch {
    // ignore older Telegram clients
  }
  el.themeToggle.textContent = mode === "light" ? "\u263E" : "\u2600";
  const label = tr(state.lang, mode === "light" ? "themeDark" : "themeLight");
  el.themeToggle.setAttribute("title", label);
  el.themeToggle.setAttribute("aria-label", label);
}

function applyLanguage() {
  const lang = state.lang === "en" || state.lang === "ru" ? state.lang : "fa";
  state.lang = lang;
  el.root.lang = lang;
  el.root.dir = tr(lang, "dir");
  el.subtitle.textContent = tr(lang, "subtitle");
  el.searchInput.placeholder = tr(lang, "searchPlaceholder");
  el.detectBtn.textContent = tr(lang, "detectIsp");
  el.refreshBtn.textContent = "\u21BB";
  el.refreshBtn.setAttribute("title", tr(lang, "refreshLabel"));
  el.refreshBtn.setAttribute("aria-label", tr(lang, "refreshLabel"));
  el.copySummaryBtn.textContent = tr(lang, "copySummaryBtn");
  el.privacyNote.textContent = tr(lang, "privacyNote");
  el.desktopLink.textContent = tr(lang, "desktopCta");
  el.desktopLink.href = RELEASES_PAGE_URL;

  for (const btn of el.langBtns) {
    btn.classList.toggle("active", btn.dataset.lang === lang);
  }
  for (const btn of el.segBtns) {
    btn.textContent = tr(lang, btn.dataset.window === "7d" ? "win7d" : "win48h");
    btn.classList.toggle("active", btn.dataset.window === state.preferredWindow);
  }
  applyTheme();
}

function renderStatus() {
  el.statusBadge.className = "status-pill";
  if (state.source === "live") {
    el.statusBadge.classList.add("status-live");
    el.statusText.textContent = tr(state.lang, "statusLive");
  } else if (state.source === "fallback") {
    el.statusBadge.classList.add("status-fallback");
    el.statusText.textContent = tr(state.lang, "statusFallback");
  } else if (state.source === "cached") {
    el.statusBadge.classList.add("status-fallback");
    el.statusText.textContent = tr(state.lang, "statusCached");
  } else if (state.source === "offline") {
    el.statusBadge.classList.add("status-offline");
    el.statusText.textContent = tr(state.lang, "statusCached");
  } else {
    el.statusBadge.classList.add("status-loading");
    el.statusText.textContent = tr(state.lang, "statusLoading");
  }
}

function renderDetectBanner() {
  if (!state.detectBanner) {
    el.detectNotice.hidden = true;
    el.detectNotice.textContent = "";
    return;
  }
  el.detectNotice.className = `notice-banner notice-${state.detectBanner.kind}`;
  el.detectNotice.textContent = state.detectBanner.text;
  el.detectNotice.hidden = false;
}

function clearNode(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
}

function renderChips() {
  clearNode(el.chipsRow);
  const keys = state.snapshot.orderedKeys;
  if (!keys.length) return;

  const q = state.search.trim().toLowerCase();
  const filtered = q
    ? keys.filter((k) => {
        const entry = state.snapshot.isps.get(k);
        const label = resolveIspLabel(k, entry?.displayName, state.lang).toLowerCase();
        return (
          k.includes(q) ||
          label.includes(q) ||
          String(entry?.displayName || "").toLowerCase().includes(q) ||
          String(entry?.country || "").toLowerCase().includes(q)
        );
      })
    : keys;

  if (!filtered.length) {
    const empty = document.createElement("span");
    empty.className = "meta-time";
    empty.textContent = tr(state.lang, "noSearchMatch");
    el.chipsRow.appendChild(empty);
    return;
  }

  for (const key of filtered) {
    const entry = state.snapshot.isps.get(key);
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = key === state.selectedIsp ? "chip active" : "chip";
    chip.setAttribute("role", "tab");
    chip.setAttribute("aria-selected", key === state.selectedIsp ? "true" : "false");

    const nameSpan = document.createElement("span");
    nameSpan.textContent = resolveIspLabel(key, entry?.displayName, state.lang);
    chip.appendChild(nameSpan);

    const bestCount = Math.max(entry?.w48h.length || 0, entry?.w7d.length || 0);
    if (bestCount > 0) {
      const cnt = document.createElement("span");
      cnt.className = "chip-count ltr-mono";
      cnt.textContent = String(bestCount);
      chip.appendChild(cnt);
    }

    chip.addEventListener("click", () => {
      state.selectedIsp = key;
      writeStorage(PREF_ISP_KEY, key);
      hapticSelect();
      renderAll();
    });
    el.chipsRow.appendChild(chip);
  }
}

function rateTone(rate) {
  if (rate >= 0.7) return "good";
  if (rate >= 0.4) return "warn";
  return "muted";
}

function renderRoutes() {
  clearNode(el.routesSection);
  for (const btn of el.segBtns) {
    btn.classList.toggle("active", btn.dataset.window === state.preferredWindow);
  }

  el.updatedAt.textContent = state.snapshot.generatedAt
    ? tr(state.lang, "updatedAt", { time: formatRelativeTime(state.snapshot.generatedAt, state.lang) })
    : "";

  if (state.source === "loading") {
    el.routeCount.textContent = "";
    el.windowNotice.hidden = true;
    el.copySummaryBtn.disabled = true;
    for (let i = 0; i < 4; i++) {
      const sk = document.createElement("div");
      sk.className = "skeleton-card";
      el.routesSection.appendChild(sk);
    }
    return;
  }

  if (state.source === "offline" && !state.snapshot.orderedKeys.length) {
    el.routeCount.textContent = "";
    el.windowNotice.hidden = true;
    el.copySummaryBtn.disabled = true;
    const card = buildStateCard(tr(state.lang, "errorTitle"), tr(state.lang, "errorBody"), true);
    el.routesSection.appendChild(card);
    return;
  }

  if (!state.snapshot.orderedKeys.length) {
    el.routeCount.textContent = "";
    el.windowNotice.hidden = true;
    el.copySummaryBtn.disabled = true;
    el.routesSection.appendChild(buildStateCard(tr(state.lang, "emptyTitle"), tr(state.lang, "emptyBody"), false));
    return;
  }

  if (!state.snapshot.isps.has(state.selectedIsp)) {
    state.selectedIsp = state.snapshot.orderedKeys[0];
  }

  const ispEntry = state.snapshot.isps.get(state.selectedIsp);
  const sel = selectWindowRoutes(ispEntry, state.preferredWindow);
  el.routeCount.textContent = sel.routes.length ? tr(state.lang, "routeCount", { n: sel.routes.length }) : "";

  if (sel.fellBack) {
    el.windowNotice.textContent = tr(state.lang, sel.requestedWindow === "48h" ? "fallbackWin48To7" : "fallbackWin7To48");
    el.windowNotice.hidden = false;
  } else {
    el.windowNotice.hidden = true;
  }

  el.copySummaryBtn.disabled = sel.routes.length === 0;
  if (!sel.routes.length) {
    el.routesSection.appendChild(buildStateCard(tr(state.lang, "emptyTitle"), tr(state.lang, "emptyBody"), false));
    return;
  }

  sel.routes.forEach((row, idx) => {
    const tone = rateTone(row.rate);
    const pct = Math.round(row.rate * 100);
    const card = document.createElement("article");
    card.className = idx === 0 ? "route-card top-rank" : "route-card";

    const head = document.createElement("div");
    head.className = "route-head";

    const left = document.createElement("div");
    left.className = "route-title-wrap";

    const rank = document.createElement("span");
    rank.className = "rank-badge ltr-mono";
    rank.textContent = `#${idx + 1}`;
    left.appendChild(rank);

    const names = document.createElement("div");
    names.className = "route-names";

    const protoName = document.createElement("span");
    protoName.className = "proto-name";
    protoName.textContent = PROTO_LABELS[row.proto] || row.proto;
    names.appendChild(protoName);

    const pill = document.createElement("span");
    pill.className = "route-pill ltr-mono";
    pill.textContent = row.route;
    names.appendChild(pill);

    left.appendChild(names);
    head.appendChild(left);

    const right = document.createElement("div");
    right.className = "route-right";

    const rate = document.createElement("span");
    rate.className = `rate-text rate-${tone} ltr-mono`;
    rate.textContent = `${pct}%`;
    right.appendChild(rate);

    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    const isCopied = state.copiedRoute === row.route;
    copyBtn.className = isCopied ? "copy-btn copied" : "copy-btn";
    copyBtn.textContent = tr(state.lang, isCopied ? "copiedBtn" : "copyBtn");
    copyBtn.addEventListener("click", async () => {
      const ok = await copyText(row.route);
      if (ok) {
        state.copiedRoute = row.route;
        hapticSuccess();
        showToast(tr(state.lang, "copyRouteToast", { route: row.route }));
        renderRoutes();
        setTimeout(() => {
          if (state.copiedRoute === row.route) {
            state.copiedRoute = "";
            renderRoutes();
          }
        }, 1600);
      }
    });
    right.appendChild(copyBtn);
    head.appendChild(right);
    card.appendChild(head);

    const track = document.createElement("div");
    track.className = "bar-track";
    const fill = document.createElement("div");
    fill.className = `bar-fill bar-${tone}`;
    fill.style.width = `${Math.max(4, pct)}%`;
    track.appendChild(fill);
    card.appendChild(track);

    const stats = document.createElement("div");
    stats.className = "route-stats";

    const s1 = document.createElement("span");
    s1.className = "stat-pair";
    const s1k = document.createElement("span");
    s1k.textContent = `${tr(state.lang, "metricSamples")}:`;
    const s1v = document.createElement("span");
    s1v.className = "stat-val ltr-mono";
    s1v.textContent = `${row.ok}/${row.tried}`;
    s1.appendChild(s1k);
    s1.appendChild(s1v);

    const s2 = document.createElement("span");
    s2.className = "stat-pair";
    const s2k = document.createElement("span");
    s2k.textContent = `${tr(state.lang, "metricScore")}:`;
    const s2v = document.createElement("span");
    s2v.className = "stat-val ltr-mono";
    s2v.textContent = `${Math.round(row.score * 100)}%`;
    s2.appendChild(s2k);
    s2.appendChild(s2v);

    stats.appendChild(s1);
    stats.appendChild(s2);
    card.appendChild(stats);

    el.routesSection.appendChild(card);
  });
}

function buildStateCard(title, body, showRetry) {
  const card = document.createElement("div");
  card.className = "state-card";
  const h = document.createElement("p");
  h.className = "state-title";
  h.textContent = title;
  const p = document.createElement("p");
  p.className = "state-body";
  p.textContent = body;
  card.appendChild(h);
  card.appendChild(p);
  if (showRetry) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "ghost-btn";
    btn.textContent = tr(state.lang, "retryBtn");
    btn.addEventListener("click", () => loadAdvisory());
    card.appendChild(btn);
  }
  return card;
}

function pingTone(ms) {
  if (ms > 400) return "bad";
  if (ms > 250) return "warn";
  return "good";
}

function renderServers() {
  clearNode(el.serversSection);
  if (state.source === "loading") {
    if (!state.snapshot.telegramVerified) {
      el.serversSection.hidden = true;
      return;
    }
    el.serversSection.hidden = false;
    const header = document.createElement("div");
    header.className = "servers-header";
    const title = document.createElement("h2");
    title.className = "servers-title";
    title.textContent = tr(state.lang, "serversTitle");
    header.appendChild(title);
    el.serversSection.appendChild(header);
    const list = document.createElement("div");
    list.className = "servers-list";
    for (let i = 0; i < 3; i++) {
      const sk = document.createElement("div");
      sk.className = "skeleton-row";
      list.appendChild(sk);
    }
    el.serversSection.appendChild(list);
    return;
  }

  const ispEntry = state.snapshot.isps.get(state.selectedIsp);
  const hasAnyServerRows = Boolean(ispEntry && (ispEntry.s48h.length || ispEntry.s7d.length));
  if (!ispEntry || (!state.snapshot.telegramVerified && !hasAnyServerRows)) {
    el.serversSection.hidden = true;
    return;
  }

  const sel = selectWindowServers(ispEntry, state.preferredWindow);
  el.serversSection.hidden = false;

  const header = document.createElement("div");
  header.className = "servers-header";
  const title = document.createElement("h2");
  title.className = "servers-title";
  title.textContent = tr(state.lang, "serversTitle");
  header.appendChild(title);

  if (sel.servers.length) {
    const badge = document.createElement("span");
    badge.className = "servers-count";
    badge.textContent = tr(state.lang, "serversBadge", { n: sel.servers.length });
    header.appendChild(badge);
  }
  el.serversSection.appendChild(header);

  if (!sel.servers.length) {
    const empty = document.createElement("p");
    empty.className = "servers-empty";
    empty.textContent = tr(state.lang, "serversPending");
    el.serversSection.appendChild(empty);
    return;
  }

  const list = document.createElement("div");
  list.className = "servers-list";
  sel.servers.forEach((sv, idx) => {
    const row = document.createElement("div");
    row.className = idx === 0 ? "server-row top-server" : "server-row";

    const main = document.createElement("div");
    main.className = "server-main";

    const rank = document.createElement("span");
    rank.className = "rank-badge ltr-mono";
    rank.textContent = `#${idx + 1}`;
    main.appendChild(rank);

    const info = document.createElement("div");
    info.className = "server-info";

    const nameRow = document.createElement("div");
    nameRow.className = "server-name-row";
    const sName = document.createElement("span");
    sName.className = "server-name";
    sName.textContent = sv.server.replace(" - ", " — ");
    nameRow.appendChild(sName);
    if (sv.country) {
      const cSpan = document.createElement("span");
      cSpan.className = "server-country";
      cSpan.textContent = sv.country;
      nameRow.appendChild(cSpan);
    }
    info.appendChild(nameRow);

    const meta = document.createElement("div");
    meta.className = "server-meta";
    const routePill = document.createElement("span");
    routePill.className = "route-pill ltr-mono";
    routePill.textContent = sv.route;
    meta.appendChild(routePill);

    if (sv.avgPing > 0) {
      const ping = document.createElement("span");
      ping.className = `ping-pill ping-${pingTone(sv.avgPing)} ltr-mono`;
      ping.textContent = tr(state.lang, "pingMs", { n: sv.avgPing });
      meta.appendChild(ping);
    }

    const okSpan = document.createElement("span");
    okSpan.textContent = tr(state.lang, "connsLabel", { ok: sv.ok });
    meta.appendChild(okSpan);

    const cliSpan = document.createElement("span");
    cliSpan.textContent = formatClientsLabel(state.lang, sv.clients);
    meta.appendChild(cliSpan);

    info.appendChild(meta);
    main.appendChild(info);
    row.appendChild(main);

    const copyVal = serverSearchCopyText(sv.server);
    const copyKey = `srv:${sv.server}|${sv.route}`;
    const isCopied = state.copiedRoute === copyKey;
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = isCopied ? "copy-btn copied" : "copy-btn";
    copyBtn.textContent = tr(state.lang, isCopied ? "copiedBtn" : "copyBtn");
    copyBtn.setAttribute("title", copyVal);
    copyBtn.addEventListener("click", async () => {
      if (await copyText(copyVal)) {
        state.copiedRoute = copyKey;
        hapticSuccess();
        showToast(tr(state.lang, "copyRouteToast", { route: copyVal }));
        renderServers();
        setTimeout(() => {
          if (state.copiedRoute === copyKey) {
            state.copiedRoute = "";
            renderServers();
          }
        }, 1600);
      }
    });
    row.appendChild(copyBtn);
    list.appendChild(row);
  });
  el.serversSection.appendChild(list);
}

function renderAll() {
  renderStatus();
  renderDetectBanner();
  renderChips();
  renderServers();
  renderRoutes();
}

async function loadAdvisory() {
  state.source = "loading";
  el.refreshBtn.classList.add("spinning");
  renderAll();

  const initData = String(tg?.initData || "").trim();
  const authHeaders = initData ? { "X-Telegram-Init-Data": initData } : {};

  try {
    const live = await fetchJsonWithTimeout(ADVISORY_LIVE_URL, 5500, authHeaders);
    const parsed = parseAdvisorySnapshot(live);
    if (!parsed.orderedKeys.length && !live?.ok) throw new Error("invalid live snapshot");
    state.snapshot = parsed;
    state.source = "live";
    writeStorage(CACHE_KEY, JSON.stringify(live));
  } catch {
    try {
      const fb = await fetchJsonWithTimeout(ADVISORY_FALLBACK_URL, 3500);
      const parsed = parseAdvisorySnapshot(fb);
      if (fb?.ok) {
        state.snapshot = parsed;
        state.source = "fallback";
      } else {
        throw new Error("invalid fallback");
      }
    } catch {
      const cachedRaw = readStorage(CACHE_KEY);
      if (cachedRaw) {
        try {
          state.snapshot = parseAdvisorySnapshot(JSON.parse(cachedRaw));
          state.source = "cached";
        } catch {
          state.source = "offline";
        }
      } else {
        state.source = "offline";
      }
    }
  } finally {
    el.refreshBtn.classList.remove("spinning");
  }

  if (!state.snapshot.isps.has(state.selectedIsp)) {
    state.selectedIsp = state.snapshot.orderedKeys[0] || "";
  }
  renderAll();
}

async function detectMyIsp() {
  el.detectBtn.disabled = true;
  el.detectBtn.textContent = tr(state.lang, "detecting");
  try {
    const data = await fetchJsonWithTimeout("https://ipwho.is/", 5000);
    const rawIsp = String(data?.connection?.isp || data?.connection?.org || "").trim();
    const key = normalizeIspKey(rawIsp);
    if (!key) throw new Error("empty isp");
    if (isDatacenterIsp(key)) {
      state.detectBanner = { kind: "warn", text: tr(state.lang, "detectVpnWarn") };
    } else if (state.snapshot.isps.has(key)) {
      state.selectedIsp = key;
      writeStorage(PREF_ISP_KEY, key);
      const entry = state.snapshot.isps.get(key);
      state.detectBanner = {
        kind: "good",
        text: tr(state.lang, "detectMatched", { isp: resolveIspLabel(key, entry?.displayName, state.lang) }),
      };
      hapticSuccess();
    } else {
      state.detectBanner = {
        kind: "warn",
        text: tr(state.lang, "detectNoData", { isp: resolveIspLabel(key, rawIsp, state.lang) }),
      };
    }
  } catch {
    state.detectBanner = { kind: "bad", text: tr(state.lang, "detectFailed") };
  } finally {
    el.detectBtn.disabled = false;
    el.detectBtn.textContent = tr(state.lang, "detectIsp");
    renderAll();
  }
}

function wireEvents() {
  for (const btn of el.langBtns) {
    btn.addEventListener("click", () => {
      state.lang = btn.dataset.lang;
      writeStorage(PREF_LANG_KEY, state.lang);
      hapticSelect();
      applyLanguage();
      renderAll();
    });
  }

  el.themeToggle.addEventListener("click", () => {
    state.theme = state.theme === "light" ? "velvet" : "light";
    writeStorage(PREF_THEME_KEY, state.theme);
    hapticSelect();
    applyTheme();
  });

  el.refreshBtn.addEventListener("click", () => {
    hapticSelect();
    loadAdvisory();
  });

  el.searchInput.addEventListener("input", () => {
    state.search = el.searchInput.value;
    renderChips();
  });

  el.detectBtn.addEventListener("click", () => {
    hapticSelect();
    detectMyIsp();
  });

  for (const btn of el.segBtns) {
    btn.addEventListener("click", () => {
      state.preferredWindow = btn.dataset.window === "7d" ? "7d" : "48h";
      writeStorage(PREF_WIN_KEY, state.preferredWindow);
      hapticSelect();
      renderServers();
      renderRoutes();
    });
  }

  el.copySummaryBtn.addEventListener("click", async () => {
    const entry = state.snapshot.isps.get(state.selectedIsp);
    if (!entry) return;
    const sel = selectWindowRoutes(entry, state.preferredWindow);
    const srvSel = selectWindowServers(entry, state.preferredWindow);
    const text = formatShareSummary(
      entry,
      state.selectedIsp,
      sel.activeWindow,
      sel.routes,
      state.lang,
      state.snapshot.generatedAt,
      Date.now(),
      srvSel.servers,
    );
    if (await copyText(text)) {
      hapticSuccess();
      showToast(tr(state.lang, "summaryCopied"));
    }
  });
}

try {
  tg?.ready?.();
  tg?.expand?.();
} catch {
  // running outside Telegram
}

applyLanguage();
wireEvents();
loadAdvisory();
