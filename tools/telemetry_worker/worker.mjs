// TunnelScout telemetry endpoint.
//
// One POST from the app becomes one Telegram message, plus a .txt document when the app attached a
// log excerpt. The payload is validated and truncated here rather than trusted: the URL is public,
// so anyone can post to it.
//
// Every accepted payload is also kept for 90 days in the TELEMETRY_KV namespace so the weekly
// digest does not depend on reading the bot's own chat. The read side is
//   GET /events?days=7[&event=feedback]   with  Authorization: Bearer <DIGEST_TOKEN>
//
// Secrets, set with `wrangler secret put`, never in this file:
//   TELEGRAM_BOT_TOKEN
//   TELEGRAM_CHAT_ID
//   DIGEST_TOKEN      (only the read route checks it)

const MAX_BODY = 32 * 1024;
const MAX_LOG = 8000;
const MAX_ROUTES = 12;
const MAX_SUMMARY = 3900; // Telegram's cap is 4096; leave room for the header
const EVENTS = new Set(["run_finished", "quick_find", "tk_error", "session", "feedback"]);
const ALLOWED_PROTOS = new Set(["wireguard", "ikev2", "udp", "tcp", "stealth", "wstunnel"]);
const RETENTION_SECONDS = 90 * 24 * 3600;
const MAX_READ = 500;
const EVENTS_MAX_LIST_PAGES = 5;
const EVENTS_MAX_GETS = 40; // stay under Cloudflare Free-plan 50-subrequest cap (list + get)
const ADVISORY_CACHE_KEY = "advisory:snapshot:v2";
const ADVISORY_TTL_MS = 15 * 60 * 1000;
const ADVISORY_MIN_TRIED = 5;
const ADVISORY_MIN_CLIENTS = 2;
const ADVISORY_MAX_LEGACY_GETS = 35;
const ADVISORY_META_MAX_BYTES = 950;
const ADVISORY_HEADERS = {
  "content-type": "application/json",
  "cache-control": "public, max-age=900",
  "access-control-allow-origin": "*",
  "x-content-type-options": "nosniff",
};
const ADVISORY_CORS_HEADERS = {
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET, OPTIONS",
  "access-control-max-age": "86400",
};

const ISP_ALIASES = new Map([
  ["shatel_mobile", ["shatel mobile"]],
  ["irancell", ["irancell", "mtn irancell", "iran cell"]],
  ["mci", ["mci", "mobile communication company of iran", "mobile telecommunication company of iran", "hamrah e aval", "hamrah aval"]],
  ["rightel", ["rightel", "righ tel"]],
  ["shatel", ["shatel", "aria shatel"]],
  ["mokhaberat", ["iran telecommunication company", "telecommunication company of iran", "tci", "mokhaberat"]],
  ["asiatech", ["asiatech", "asia tech"]],
  ["parsonline", ["pars online", "parsonline"]],
  ["hiweb", ["hiweb", "hi web"]],
  ["mobinnet", ["mobinnet", "mobin net"]],
  ["ziatel", ["ziatel", "zitel", "zia tel"]],
  ["pishgaman", ["pishgaman"]],
  ["respina", ["respina"]],
  ["fanava", ["fanava"]],
  ["afranet", ["afranet"]],
]);

export function normalizeIspKey(rawIsp) {
  const cleaned = String(rawIsp ?? "")
    .replace(/\bAS\d+\b/gi, "")
    .toLowerCase()
    .replace(/[^a-z0-9\s]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (!cleaned) return "";
  for (const [canonical, aliases] of ISP_ALIASES.entries()) {
    if (cleaned === canonical || aliases.some((a) => cleaned.includes(a))) {
      return canonical;
    }
  }
  return cleaned.slice(0, 64);
}

export function parseProtoPort(routeStr) {
  const parts = String(routeStr ?? "").trim().toLowerCase().split(":");
  if (parts.length !== 2) return null;
  const proto = parts[0].trim();
  const port = Number(parts[1]);
  if (!ALLOWED_PROTOS.has(proto) || !Number.isInteger(port) || port < 1 || port > 65535) {
    return null;
  }
  return { proto, port };
}

export function wilsonScore(ok, tried, z = 1.645) {
  if (!tried || tried <= 0) return 0;
  const p = Math.max(0, Math.min(1, ok / tried));
  const z2 = z * z;
  const denom = 1 + z2 / tried;
  const center = p + z2 / (2 * tried);
  const margin = z * Math.sqrt((p * (1 - p) + z2 / (4 * tried)) / tried);
  return Math.max(0, Math.round(((center - margin) / denom) * 1000) / 1000);
}

const VPN_DATACENTER_PATTERNS = [
  "datacamp",
  "tzulo",
  "m247",
  "packethub",
  "choopa",
  "vultr",
  "hetzner",
  "digitalocean",
  "ovh",
  "leaseweb",
  "performive",
  "zenlayer",
  "quadranet",
  "tefincom",
  "clouvider",
  "worldstream",
  "contabo",
  "amanah",
  "hostroyale",
  "linode",
  "scaleway",
];

export function isDatacenterIsp(ispKey) {
  const key = String(ispKey || "").trim().toLowerCase();
  if (!key || ISP_ALIASES.has(key)) return false;
  return VPN_DATACENTER_PATTERNS.some((pat) => key.includes(pat));
}

export function buildAdvisorySnapshot(events, nowMs = Date.now(), minTried = ADVISORY_MIN_TRIED, minClients = ADVISORY_MIN_CLIENTS) {
  const cutoff48h = nowMs - 48 * 3600 * 1000;
  const cutoff7d = nowMs - 7 * 24 * 3600 * 1000;
  const byIsp = new Map();

  const ensureSlot = (winMap, ppKey, proto, port) => {
    if (!winMap.has(ppKey)) {
      winMap.set(ppKey, { proto, port, byClient: new Map() });
    }
    return winMap.get(ppKey);
  };

  const recordClient = (slot, client, tsMs, tried, ok) => {
    const prev = slot.byClient.get(client);
    if (!prev || tsMs > prev.tsMs || (tsMs === prev.tsMs && tried > prev.tried)) {
      slot.byClient.set(client, { tsMs, tried, ok });
    }
  };

  for (const ev of events || []) {
    if (!ev || typeof ev !== "object") continue;
    const client = String(ev.client || "").trim();
    if (!client || client.startsWith("ts-livetest")) continue;
    const ispDisplay = asLine(ev.isp, 80);
    const ispKey = normalizeIspKey(ispDisplay);
    if (!ispKey || isDatacenterIsp(ispKey)) continue;
    const tsMs = Date.parse(ev.ts || "");
    if (!Number.isFinite(tsMs) || tsMs < cutoff7d) continue;

    if (!byIsp.has(ispKey)) {
      byIsp.set(ispKey, {
        display_name: ispDisplay || ispKey,
        country: asLine(ev.country, 60),
        w48h: new Map(),
        w7d: new Map(),
      });
    }
    const ispEntry = byIsp.get(ispKey);
    if (!ispEntry.country && ev.country) ispEntry.country = asLine(ev.country, 60);

    for (const row of ev.routes || []) {
      const pp = parseProtoPort(row?.route);
      if (!pp) continue;
      const tried = asCount(row?.tried);
      const ok = Math.min(tried, asCount(row?.ok));
      if (tried <= 0) continue;
      const ppKey = `${pp.proto}:${pp.port}`;

      const s7 = ensureSlot(ispEntry.w7d, ppKey, pp.proto, pp.port);
      recordClient(s7, client, tsMs, tried, ok);

      if (tsMs >= cutoff48h) {
        const s48 = ensureSlot(ispEntry.w48h, ppKey, pp.proto, pp.port);
        recordClient(s48, client, tsMs, tried, ok);
      }
    }
  }

  const finalize = (winMap) => {
    const out = [];
    for (const item of winMap.values()) {
      const clientCount = item.byClient.size;
      let tried = 0;
      let ok = 0;
      for (const sample of item.byClient.values()) {
        tried += sample.tried;
        ok += sample.ok;
      }
      if (tried < minTried || clientCount < minClients) continue;
      const rate = Math.round((ok / tried) * 1000) / 1000;
      const score = wilsonScore(ok, tried);
      out.push({ proto: item.proto, port: item.port, tried, ok, rate, score });
    }
    out.sort((a, b) => b.score - a.score || b.tried - a.tried || a.proto.localeCompare(b.proto) || a.port - b.port);
    return out.slice(0, 16);
  };

  const isps = {};
  for (const [ispKey, entry] of byIsp.entries()) {
    const w48h = finalize(entry.w48h);
    const w7d = finalize(entry.w7d);
    if (!w48h.length && !w7d.length) continue;
    isps[ispKey] = {
      display_name: entry.display_name,
      country: entry.country,
      w48h,
      w7d,
    };
  }

  return {
    ok: true,
    generated_at: new Date(nowMs).toISOString(),
    isps,
  };
}

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

// One line of text: control characters become spaces, so a crafted field cannot inject extra
// lines into the Telegram message.
const asLine = (value, limit = 200) =>
  String(value ?? "")
    .replace(/[\u0000-\u001f\u007f]+/g, " ")
    .trim()
    .slice(0, limit);

// Free text that keeps its line breaks (the log attachment), with CRLF normalised.
const asText = (value, limit = 200) =>
  String(value ?? "")
    .replace(/\r\n?/g, "\n")
    .replace(/[\u0000-\u0009\u000b\u000c\u000e-\u001f\u007f]+/g, " ")
    .trim()
    .slice(0, limit);

const asCount = (value) => {
  const number = Number(value);
  return Number.isFinite(number) && number > 0 ? Math.round(number) : 0;
};

export function routeRows(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return [];
  return Object.entries(value)
    .slice(0, MAX_ROUTES)
    .map(([route, row]) => ({
      route: asLine(route, 40),
      tried: asCount(row?.tried),
      connected: asCount(row?.connected),
      ok: asCount(row?.ok),
    }))
    .filter((row) => row.route);
}

export function cleanPayload(raw) {
  const extra = raw?.extra && typeof raw.extra === "object" && !Array.isArray(raw.extra) ? raw.extra : {};
  const cleanedExtra = {};
  if (extra.error !== undefined) cleanedExtra.error = asLine(extra.error, 500);
  if (extra.message !== undefined) cleanedExtra.message = asText(extra.message, 2000);
  if (extra.contact !== undefined) cleanedExtra.contact = asLine(extra.contact, 120);
  if (extra.ok !== undefined) cleanedExtra.ok = asCount(extra.ok);
  if (extra.fail !== undefined) cleanedExtra.fail = asCount(extra.fail);
  if (extra.kept !== undefined) cleanedExtra.kept = Boolean(extra.kept);
  if (!Object.keys(cleanedExtra).length) {
    for (const [key, value] of Object.entries(extra).slice(0, 8)) {
      cleanedExtra[asLine(key, 40)] = asLine(value, 200);
    }
  }
  const event = asLine(raw?.event, 40).toLowerCase();
  return {
    app: asLine(raw?.app, 60) || "unknown",
    version: asLine(raw?.version, 40) || "?",
    event: EVENTS.has(event) ? event : "session",
    os: asLine(raw?.os, 120),
    country: asLine(raw?.country, 60),
    // added in 19c29eb: the coarse pre-VPN city and the anonymous install id
    city: asLine(raw?.city, 60),
    clientId: asLine(raw?.client_id, 64),
    isp: asLine(raw?.isp, 80),
    asn: asLine(raw?.asn, 32),
    routes: routeRows(raw?.route_yields),
    log: asText(raw?.log_excerpt, MAX_LOG),
    extra: cleanedExtra,
  };
}

export function summarise(payload, alias = "") {
  const lines = [`${payload.app} ${payload.version} · ${payload.event}`];
  if (payload.os) lines.push(`OS: ${payload.os}`);
  const place = [payload.country, payload.city].filter(Boolean).join(" · ");
  const ispPart = [payload.isp, payload.asn].filter(Boolean).join(" ");
  const where = [place, ispPart].filter(Boolean).join(" / ");
  if (where) lines.push(`Location / ISP: ${where}`);
  if (payload.clientId) lines.push(`Client: ${payload.clientId}`);
  if (alias) lines.push(`Name: ${alias}`);
  if (payload.routes.length) {
    lines.push("", "route_yields  tried/connected/ok");
    for (const row of payload.routes) {
      lines.push(`  ${row.route.padEnd(16)} ${row.tried}/${row.connected}/${row.ok}`);
    }
  }
  const extra = Object.entries(payload.extra)
    .map(([key, value]) => `${key}: ${typeof value === "boolean" ? (value ? "yes" : "no") : value}`)
    .join("\n");
  if (extra) lines.push("", extra);
  if (payload.log) {
    const kb = (new TextEncoder().encode(payload.log).length / 1024).toFixed(1);
    lines.push("", `log: ${kb} KB attached as .txt`);
  }
  const summary = lines.join("\n");
  return summary.length > MAX_SUMMARY ? `${summary.slice(0, MAX_SUMMARY)}\n…` : summary;
}

// What the digest needs, without the log excerpt (the full log goes to Telegram as a file).
export function kvRecord(payload, now = new Date()) {
  return {
    ts: now.toISOString(),
    event: payload.event,
    version: payload.version,
    os: payload.os,
    country: payload.country,
    city: payload.city,
    isp: payload.isp,
    asn: payload.asn,
    client: payload.clientId,
    routes: payload.routes,
    extra: payload.extra,
  };
}

export function buildAdvisoryMetadata(rec) {
  const base = { event: rec.event, client: rec.client, ts: rec.ts };
  const encoder = new TextEncoder();
  const byteLen = (obj) => encoder.encode(JSON.stringify(obj)).length;
  const attachDigest = (meta, allRoutesIncluded) => {
    if (rec.event === "feedback" || rec.event === "tk_error" || !allRoutesIncluded) return meta;
    const d = { v: asLine(rec.version, 24), os: asLine(rec.os, 40), full: true };
    if (rec.country && !meta.adv?.c) d.c = asLine(rec.country, 24);
    if (rec.isp && !meta.adv?.isp) d.isp = asLine(rec.isp, 60);
    if (rec.asn) d.asn = asLine(rec.asn, 24);
    const withDigest = { ...meta, d };
    return byteLen(withDigest) <= ADVISORY_META_MAX_BYTES ? withDigest : meta;
  };

  const client = String(rec.client || "").trim();
  const isp = asLine(rec.isp, 60);
  const recRoutes = Array.isArray(rec.routes) ? rec.routes : [];
  if (!isp || !client || client.startsWith("ts-livetest")) {
    return attachDigest(base, recRoutes.length === 0);
  }
  const routes = [];
  for (const row of recRoutes) {
    const pp = parseProtoPort(row?.route);
    if (!pp) continue;
    const tried = asCount(row?.tried);
    if (tried <= 0) continue;
    const ok = Math.min(tried, asCount(row?.ok));
    const connected = Math.min(tried, asCount(row?.connected));
    routes.push([`${pp.proto}:${pp.port}`, tried, ok, connected]);
    if (routes.length >= MAX_ROUTES) break;
  }
  if (!routes.length) return attachDigest(base, recRoutes.length === 0);
  const country = asLine(rec.country, 24);
  const origRouteCount = recRoutes.length;
  while (routes.length) {
    const candidate = { ...base, adv: { isp, c: country, r: routes } };
    if (byteLen(candidate) <= ADVISORY_META_MAX_BYTES) {
      return attachDigest(candidate, routes.length === origRouteCount);
    }
    routes.pop();
  }
  return base;
}

async function store(env, payload) {
  if (!env.TELEMETRY_KV) return false;
  const rec = kvRecord(payload);
  await env.TELEMETRY_KV.put(`e:${rec.ts}:${crypto.randomUUID().slice(0, 8)}`, JSON.stringify(rec), {
    expirationTtl: RETENTION_SECONDS,
    metadata: buildAdvisoryMetadata(rec),
  });
  return true;
}

// Optional display names for known clients: KV key "aliases" holds {"ts-xxxxxxxx": "name"}.
async function lookupAlias(env, clientId) {
  if (!clientId || !env.TELEMETRY_KV) return "";
  try {
    const raw = await env.TELEMETRY_KV.get("aliases");
    const map = raw ? JSON.parse(raw) : null;
    return map && typeof map === "object" ? asLine(map[clientId], 40) : "";
  } catch {
    return "";
  }
}

async function authorised(request, env) {
  const token = env.DIGEST_TOKEN;
  if (!token) return false;
  const header = request.headers.get("authorization") || "";
  if (!header.startsWith("Bearer ")) return false;
  const a = new TextEncoder().encode(header.slice(7));
  const b = new TextEncoder().encode(token);
  if (a.length !== b.length) return false;
  // constant-time compare that also runs under plain Node (subtle.timingSafeEqual is Workers-only)
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}

export async function readAdvisoryEvents(env, { days = 7, maxLegacyGets = ADVISORY_MAX_LEGACY_GETS } = {}) {
  const span = Math.min(Math.max(Number(days) || 7, 1), 90);
  const cutoff = new Date(Date.now() - span * 86400000).toISOString();
  const out = [];
  const legacyKeys = [];
  let cursor;
  for (let page = 0; page < 20; page++) {
    const list = await env.TELEMETRY_KV.list({ prefix: "e:", cursor, limit: 1000 });
    for (const key of list.keys) {
      const meta = key.metadata || {};
      const ts = String(meta.ts || "");
      if (ts < cutoff) continue;
      const client = String(meta.client || "").trim();
      if (client.startsWith("ts-livetest")) continue;
      if (meta.adv && typeof meta.adv === "object" && Array.isArray(meta.adv.r)) {
        out.push({
          ts,
          event: meta.event || "session",
          client,
          isp: meta.adv.isp || "",
          country: meta.adv.c || "",
          routes: meta.adv.r
            .filter((row) => Array.isArray(row) && row.length >= 3)
            .map(([route, tried, ok]) => ({ route, tried, ok })),
        });
      } else {
        legacyKeys.push({ name: key.name, ts });
      }
    }
    if (list.list_complete) break;
    cursor = list.cursor;
  }
  legacyKeys.sort((a, b) => b.ts.localeCompare(a.ts));
  const toFetch = legacyKeys.slice(0, Math.max(0, Number(maxLegacyGets) || 0));
  const BATCH = 8;
  for (let i = 0; i < toFetch.length; i += BATCH) {
    const raws = await Promise.all(toFetch.slice(i, i + BATCH).map((k) => env.TELEMETRY_KV.get(k.name)));
    for (const raw of raws) {
      if (!raw) continue;
      try {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === "object") out.push(parsed);
      } catch {
        // skip corrupted record
      }
    }
  }
  return out;
}

export async function readEvents(env, { days = 7, event = "", limit = MAX_READ, maxGets = EVENTS_MAX_GETS } = {}) {
  const span = Math.min(Math.max(Number(days) || 7, 1), 90);
  const cutoff = new Date(Date.now() - span * 86400000).toISOString();
  const cap = Math.min(Math.max(Number(limit) || MAX_READ, 1), MAX_READ);
  const getCap = Math.max(0, Number(maxGets) || 0);
  const out = [];
  const needGet = [];
  let listCalls = 0;
  let cursor;
  for (let page = 0; page < EVENTS_MAX_LIST_PAGES; page++) {
    const list = await env.TELEMETRY_KV.list({ prefix: "e:", cursor, limit: 1000 });
    listCalls += 1;
    for (const key of list.keys) {
      const meta = key.metadata || {};
      const ts = String(meta.ts || "");
      if (ts < cutoff) continue;
      if (event && meta.event !== event) continue;
      if (meta.d && typeof meta.d === "object" && meta.d.full === true && meta.event !== "feedback" && meta.event !== "tk_error") {
        out.push({
          ts,
          event: meta.event || "session",
          version: meta.d.v || "?",
          os: meta.d.os || "",
          country: meta.adv?.c || meta.d.c || "",
          isp: meta.adv?.isp || meta.d.isp || "",
          asn: meta.d.asn || "",
          client: meta.client || "",
          routes: Array.isArray(meta.adv?.r)
            ? meta.adv.r
                .filter((row) => Array.isArray(row) && row.length >= 3)
                .map(([route, tried, ok, connected = 0]) => ({ route, tried, connected, ok }))
            : [],
          extra: {},
        });
      } else {
        needGet.push({ name: key.name, ts });
      }
    }
    if (list.list_complete) break;
    cursor = list.cursor;
  }
  needGet.sort((a, b) => b.ts.localeCompare(a.ts));
  const remainingGets = Math.max(0, Math.min(cap, Math.max(0, getCap - listCalls)));
  const toFetch = needGet.slice(0, remainingGets);
  const BATCH = 8;
  for (let i = 0; i < toFetch.length; i += BATCH) {
    const raws = await Promise.all(toFetch.slice(i, i + BATCH).map((item) => env.TELEMETRY_KV.get(item.name)));
    for (const raw of raws) {
      if (!raw) continue;
      try {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === "object") out.push(parsed);
      } catch {
        // skip corrupted record
      }
    }
  }
  out.sort((x, y) => (x.ts < y.ts ? 1 : -1));
  return out.slice(0, cap);
}

async function telegram(env, method, body) {
  const response = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/${method}`, {
    method: "POST",
    body,
  });
  const data = await response.json().catch(() => ({}));
  if (!data.ok) throw new Error(`${method} failed: ${data.description || response.status}`);
  return data.result;
}

export default {
  async fetch(request, env, ctx = { waitUntil() {} }) {
    const url = new URL(request.url);
    if (url.pathname === "/advisory") {
      if (request.method === "OPTIONS") {
        return new Response(null, { status: 204, headers: ADVISORY_CORS_HEADERS });
      }
      if (request.method !== "GET") {
        return new Response(JSON.stringify({ ok: false, error: "GET only" }), {
          status: 405,
          headers: { ...ADVISORY_HEADERS, "cache-control": "no-store" },
        });
      }
      if (!env.TELEMETRY_KV) return json({ ok: false, error: "storage missing" }, 500);
      const nowMs = Date.now();
      let snapshot = null;
      let bodyStr = "";
      const cachedRaw = await env.TELEMETRY_KV.get(ADVISORY_CACHE_KEY);
      if (cachedRaw) {
        try {
          const cached = JSON.parse(cachedRaw);
          const genMs = Date.parse(cached?.generated_at || "");
          if (Number.isFinite(genMs) && nowMs - genMs < ADVISORY_TTL_MS) {
            snapshot = cached;
            bodyStr = cachedRaw;
          }
        } catch {
          // rebuild below
        }
      }
      if (!snapshot) {
        const events = await readAdvisoryEvents(env, { days: 7 });
        snapshot = buildAdvisorySnapshot(events, nowMs);
        bodyStr = JSON.stringify(snapshot);
        ctx.waitUntil(
          env.TELEMETRY_KV.put(ADVISORY_CACHE_KEY, bodyStr, { expirationTtl: 24 * 3600 }).catch((e) =>
            console.error("advisory cache:", e),
          ),
        );
      }
      const rawIsp = url.searchParams.get("isp");
      if (rawIsp !== null && rawIsp.trim() !== "") {
        const ispKey = normalizeIspKey(rawIsp);
        const winParam = (url.searchParams.get("window") || "").trim().toLowerCase();
        const rawEntry = ispKey && snapshot?.isps ? snapshot.isps[ispKey] || null : null;
        let filteredEntry = rawEntry;
        if (rawEntry && (winParam === "48h" || winParam === "7d")) {
          filteredEntry = {
            display_name: rawEntry.display_name,
            country: rawEntry.country,
            w48h: winParam === "48h" ? rawEntry.w48h || [] : [],
            w7d: winParam === "7d" ? rawEntry.w7d || [] : [],
          };
        }
        return new Response(
          JSON.stringify({
            ok: true,
            generated_at: snapshot.generated_at,
            isp_key: ispKey,
            advisory: filteredEntry,
            isps: filteredEntry && ispKey ? { [ispKey]: filteredEntry } : {},
          }),
          { status: 200, headers: ADVISORY_HEADERS },
        );
      }
      return new Response(bodyStr, { status: 200, headers: ADVISORY_HEADERS });
    }
    if (url.pathname === "/events") {
      if (request.method !== "GET") return json({ ok: false, error: "GET only" }, 405);
      if (!(await authorised(request, env))) return json({ ok: false, error: "unauthorized" }, 401);
      if (!env.TELEMETRY_KV) return json({ ok: false, error: "storage missing" }, 500);
      const events = await readEvents(env, {
        days: url.searchParams.get("days") || 7,
        event: asLine(url.searchParams.get("event"), 40).toLowerCase(),
        limit: url.searchParams.get("limit") || MAX_READ,
      });
      return json({ ok: true, count: events.length, events });
    }
    if (request.method !== "POST") {
      return json({ ok: false, error: "POST only" }, 405);
    }
    if (url.pathname !== "/" && url.pathname !== "/telemetry") {
      return json({ ok: false, error: "not found" }, 404);
    }
    if (!(request.headers.get("content-type") || "").toLowerCase().includes("application/json")) {
      return json({ ok: false, error: "application/json only" }, 415);
    }
    const declared = Number(request.headers.get("content-length") || 0);
    if (declared > MAX_BODY) {
      return json({ ok: false, error: "body too large" }, 413);
    }
    const body = await request.text();
    if (new TextEncoder().encode(body).length > MAX_BODY) {
      return json({ ok: false, error: "body too large" }, 413);
    }
    let raw;
    try {
      raw = JSON.parse(body);
    } catch {
      return json({ ok: false, error: "invalid json" }, 400);
    }
    if (!raw || typeof raw !== "object") {
      return json({ ok: false, error: "invalid payload" }, 400);
    }
    if (!env.TELEGRAM_BOT_TOKEN || !env.TELEGRAM_CHAT_ID) {
      return json({ ok: false, error: "secrets missing" }, 500);
    }

    // ponytail: a name check only stops scanners, not anyone who read this file. Real abuse control
    // needs a per-IP counter in KV or Durable Objects; add it if the chat actually gets spam.
    if (!asLine(raw.app, 60).toLowerCase().includes("tunnelscout")) {
      return json({ ok: false, error: "unknown app" }, 403);
    }
    const payload = cleanPayload(raw);
    // Storage never blocks or fails the response: the Telegram copy is the primary record.
    ctx.waitUntil(store(env, payload).catch((error) => console.error("kv store:", error)));
    const alias = await lookupAlias(env, payload.clientId);
    const messageForm = new FormData();
    messageForm.set("chat_id", env.TELEGRAM_CHAT_ID);
    messageForm.set("text", summarise(payload, alias));
    messageForm.set("disable_web_page_preview", "true");

    try {
      const message = await telegram(env, "sendMessage", messageForm);
      let document = null;
      if (payload.log) {
        const file = new Blob([payload.log], { type: "text/plain;charset=utf-8" });
        const docForm = new FormData();
        docForm.set("chat_id", env.TELEGRAM_CHAT_ID);
        docForm.set("caption", `${payload.app} ${payload.version} · ${payload.event}`.slice(0, 1000));
        const name = `${payload.app}-${payload.event}-${payload.version}`
          .replace(/[^A-Za-z0-9._-]+/g, "_")
          .slice(0, 60);
        docForm.set("document", file, `${name}.txt`);
        document = await telegram(env, "sendDocument", docForm);
      }
      return json({
        ok: true,
        message_id: message?.message_id ?? null,
        document_id: document?.message_id ?? null,
      });
    } catch (error) {
      return json({ ok: false, error: String(error.message || error) }, 502);
    }
  },
};
