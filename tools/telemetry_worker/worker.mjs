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
const MAX_SERVERS = 8;
const MAX_META_SERVERS = 6;
const TELEGRAM_INITDATA_MAX_AGE_SEC = 86400;
const MAX_SUMMARY = 3900; // Telegram's cap is 4096; leave room for the header
const EVENTS = new Set(["run_finished", "quick_find", "tk_error", "session", "feedback"]);
const STOP_REASONS = new Set(["done", "user_stop", "disconnect_failed", "engine_hung", "free_no_servers"]);
const QC_ERROR_KINDS = new Set(["dns", "ssl", "timeout", "http", "speed_low"]);
const ALLOWED_PROTOS = new Set(["wireguard", "ikev2", "udp", "tcp", "stealth", "wstunnel"]);
const RETENTION_SECONDS = 90 * 24 * 3600;
const MAX_READ = 500;
const EVENTS_MAX_LIST_PAGES = 5;
const EVENTS_MAX_GETS = 40; // stay under Cloudflare Free-plan 50-subrequest cap (list + get)
const ADVISORY_CACHE_KEY = "advisory:snapshot:v6";
const ADVISORY_TTL_MS = 15 * 60 * 1000;
const ADVISORY_MIN_TRIED = 5;
const ADVISORY_MIN_CLIENTS = 2;
const ADVISORY_MAX_LEGACY_GETS = 35;
const ADVISORY_META_MAX_BYTES = 950;
const ADVISORY_HEADERS = {
  "content-type": "application/json",
  "cache-control": "public, max-age=900",
  "access-control-allow-origin": "*",
  "vary": "X-Telegram-Init-Data",
  "x-content-type-options": "nosniff",
};
const ADVISORY_CORS_HEADERS = {
  "access-control-allow-origin": "*",
  "access-control-allow-methods": "GET, OPTIONS",
  "access-control-allow-headers": "X-Telegram-Init-Data",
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
  const padded = ` ${cleaned} `;
  for (const [canonical, aliases] of ISP_ALIASES.entries()) {
    if (cleaned === canonical || aliases.some((a) => padded.includes(` ${a} `))) {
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
  "fastly",
  "cloudflare",
  "g core",
  "gcore",
  "akamai",
  "cdn77",
  "datapacket",
  "constant company",
];

export function isDatacenterIsp(ispKey) {
  const key = String(ispKey || "").trim().toLowerCase();
  if (!key || ISP_ALIASES.has(key)) return false;
  return VPN_DATACENTER_PATTERNS.some((pat) => key.includes(pat));
}

export function cleanServerLabel(raw, limit = 56) {
  const cleaned = asLine(raw, limit).replace(/\s*[\u2013\u2014]\s*/g, " - ").replace(/\s+/g, " ").trim().slice(0, limit);
  if (!cleaned) return "";
  if (/\b\d{1,3}(?:\.\d{1,3}){3}\b/.test(cleaned) || /<user>|<home>/i.test(cleaned)) return "";
  if (!/^[A-Za-z0-9][A-Za-z0-9 .,'&-]{1,55}$/.test(cleaned)) return "";
  return cleaned;
}

const CITY_COUNTRY = {
  "adelaide": "Australia", "amsterdam": "Netherlands", "ashburn": "US East", "ashdod": "Israel",
  "asuncion": "Paraguay", "athens": "Greece", "atlanta": "US Central", "auckland": "New Zealand",
  "bali": "Indonesia", "bangkok": "Thailand", "barcelona": "Spain", "belgrade": "Serbia",
  "bend": "US West", "berlin": "Germany", "bogota": "Colombia", "bordeaux": "France",
  "boston": "US East", "bratislava": "Slovakia", "brisbane": "Australia", "brussels": "Belgium",
  "bucharest": "Romania", "budapest": "Hungary", "buenos aires": "Argentina", "buffalo": "US East",
  "calgary": "Canada West", "charlotte": "US East", "chicago": "US East", "chisinau": "Moldova",
  "cleveland": "US East", "copenhagen": "Denmark", "dallas": "US Central", "denver": "US Central",
  "detroit": "US East", "dubai": "United Arab Emirates", "dublin": "Ireland", "edinburgh": "United Kingdom",
  "fake mumbai": "India", "fake st petersburg": "Russia", "frankfurt": "Germany", "gdansk": "Poland",
  "guatemala city": "Guatemala", "halifax": "Canada East", "hanoi": "Vietnam", "helsinki": "Finland",
  "hong kong": "Hong Kong", "houston": "US Central", "istanbul": "Turkey", "jakarta": "Indonesia",
  "johannesburg": "South Africa", "kansas city": "US Central", "kuala lumpur": "Malaysia", "kyiv": "Ukraine",
  "lagos": "Nigeria", "las vegas": "US West", "lima": "Peru", "limassol": "Cyprus",
  "lisbon": "Portugal", "ljubljana": "Slovenia", "london": "United Kingdom", "los angeles": "US West",
  "luxembourg": "Luxembourg", "madrid": "Spain", "manchester": "United Kingdom", "manila": "Philippines",
  "marseille": "France", "melbourne": "Australia", "miami": "US East", "milan": "Italy",
  "montevideo": "Uruguay", "monticello": "US Central", "montreal": "Canada East", "mumbai": "India",
  "nairobi": "Kenya", "new jersey": "US East", "new york": "US East", "nicosia": "Cyprus",
  "novi travnik": "Bosnia", "oslo": "Norway", "palermo": "Italy", "panama city": "Panama",
  "paris": "France", "perth": "Australia", "philadelphia": "US East", "phoenix": "US West",
  "prague": "Czech Republic", "queretaro": "Mexico", "quito": "Ecuador", "raleigh": "US East",
  "reykjavik": "Iceland", "riga": "Latvia", "salt lake city": "US West", "san francisco": "US West",
  "san jose": "US West", "san salvador": "El Salvador", "santa clara": "US West", "santiago": "Chile",
  "sao paulo": "Brazil", "sarajevo": "Bosnia", "seattle": "US West", "seoul": "South Korea",
  "singapore": "Singapore", "skopje": "North Macedonia", "sofia": "Bulgaria", "south bend": "US East",
  "stockholm": "Sweden", "surabaya": "Indonesia", "sydney": "Australia", "taipei": "Taiwan",
  "tallinn": "Estonia", "tampa": "US East", "tbilisi": "Georgia", "tel aviv": "Israel",
  "tirana": "Albania", "tokyo": "Japan", "toronto": "Canada East", "troll": "Fake Antarctica",
  "vancouver": "Canada West", "vienna": "Austria", "vilnius": "Lithuania", "warsaw": "Poland",
  "washington dc": "US East", "winnipeg": "Canada West", "zagreb": "Croatia", "zurich": "Switzerland",
};

export function lookupCityCountry(serverLabel) {
  const city = String(serverLabel || "").split(/\s*[\u2013\u2014-]\s*/)[0].trim().toLowerCase();
  if (!city) return "";
  return CITY_COUNTRY[city] || "";
}

const LOG_LINE_RE = /^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\s+\[(\w+)\]\s+(.*)$/;
const LOG_HEADER_COUNTRY_RE = /\[(\d+)\/\d+\]\s+([A-Za-z0-9 .,'\u2013\u2014&-]{2,56})\s+\(([A-Za-z0-9 .,'&-]{2,48})\)\s+via\s+([a-z0-9]+:\d+)/i;
const LOG_HEADER_SIMPLE_RE = /\[(\d+)\/\d+\]\s+([A-Za-z0-9 .,'\u2013\u2014&-]{2,56})\s+via\s+([a-z0-9]+:\d+)/i;
const LOG_CONNECTING_RE = /^Connecting to ([A-Za-z0-9 .,'\u2013\u2014&-]{2,56})(?:\s+\(([A-Za-z0-9 .,'&-]{2,48})\))? via ([a-z0-9]+:\d+)$/i;
const LOG_CONNECTED_TO_RE = /^Connected to ([A-Za-z0-9 .,'\u2013\u2014&-]{2,56})(?:\s+\(([A-Za-z0-9 .,'&-]{2,48})\))? via ([a-z0-9]+:\d+) in [\d.]+s/i;
const LOG_CONNECTED_IN_RE = /Connected in [\d.]+s/i;
const LOG_PING_AVG_RE = /Ping avg (\d+) ms/i;
const LOG_DROP_RE = /tunnel dropped|carried no traffic|carries no traffic|Stopped while/i;

export function extractServerHitsFromLog(logText) {
  if (!logText || typeof logText !== "string") return [];
  const blocks = [];
  let cur = null;
  for (const rawLine of logText.split(/\r?\n/)) {
    const m = rawLine.match(LOG_LINE_RE);
    if (!m) continue;
    const msg = m[2].trim();
    const hc = msg.match(LOG_HEADER_COUNTRY_RE);
    if (hc) {
      if (cur) blocks.push(cur);
      cur = { server: hc[2].trim(), country: hc[3].trim(), route: hc[4].toLowerCase(), connected: false, ping: null, dropped: false };
      continue;
    }
    const hs = msg.match(LOG_HEADER_SIMPLE_RE);
    if (hs) {
      if (cur) blocks.push(cur);
      cur = { server: hs[2].trim(), country: "", route: hs[3].toLowerCase(), connected: false, ping: null, dropped: false };
      continue;
    }
    const cg = msg.match(LOG_CONNECTING_RE);
    if (cg) {
      if (cur) blocks.push(cur);
      cur = { server: cg[1].trim(), country: (cg[2] || "").trim(), route: cg[3].toLowerCase(), connected: false, ping: null, dropped: false };
      continue;
    }
    if (!cur) continue;
    const ct = msg.match(LOG_CONNECTED_TO_RE);
    if (ct) {
      cur.connected = true;
      cur.server = ct[1].trim();
      if (ct[2] && !cur.country) cur.country = ct[2].trim();
      cur.route = ct[3].toLowerCase();
      continue;
    }
    if (LOG_CONNECTED_IN_RE.test(msg)) {
      cur.connected = true;
    }
    const pm = msg.match(LOG_PING_AVG_RE);
    if (pm) {
      cur.ping = asCount(pm[1]);
    }
    if (LOG_DROP_RE.test(msg)) {
      cur.dropped = true;
    }
  }
  if (cur) blocks.push(cur);

  const agg = new Map();
  for (const b of blocks) {
    if (!b.connected || b.ping === null || b.dropped) continue;
    const pp = parseProtoPort(b.route);
    const server = cleanServerLabel(b.server);
    if (!pp || !server) continue;
    const country = cleanServerLabel(b.country, 40) || lookupCityCountry(server);
    const route = `${pp.proto}:${pp.port}`;
    const key = `${server.toLowerCase()}|${route}`;
    if (!agg.has(key)) {
      agg.set(key, { server, country, route, ok: 0, pingSum: 0, pingCount: 0 });
    }
    const slot = agg.get(key);
    if (!slot.country && country) slot.country = country;
    slot.ok += 1;
    if (b.ping > 0) {
      slot.pingSum += b.ping;
      slot.pingCount += 1;
    }
  }

  const out = [...agg.values()].map((s) => ({
    server: s.server,
    country: s.country,
    route: s.route,
    ok: s.ok,
    ping: s.pingCount > 0 ? Math.round(s.pingSum / s.pingCount) : 0,
  }));
  out.sort((a, b) => b.ok - a.ok || (a.ping || 9999) - (b.ping || 9999) || a.server.localeCompare(b.server));
  return out.slice(0, MAX_SERVERS);
}

export function stripAdvisoryServers(snapshot) {
  if (!snapshot || typeof snapshot !== "object") {
    return { ok: true, generated_at: "", isps: {} };
  }
  const isps = {};
  for (const [key, entry] of Object.entries(snapshot.isps || {})) {
    if (!entry || typeof entry !== "object") continue;
    isps[key] = {
      display_name: entry.display_name,
      country: entry.country,
      w48h: Array.isArray(entry.w48h) ? entry.w48h : [],
      w7d: Array.isArray(entry.w7d) ? entry.w7d : [],
    };
  }
  return {
    ok: Boolean(snapshot.ok),
    generated_at: snapshot.generated_at || "",
    isps,
  };
}

export async function verifyTelegramInitData(initData, botToken, nowMs = Date.now(), maxAgeSec = TELEGRAM_INITDATA_MAX_AGE_SEC) {
  if (!initData || typeof initData !== "string" || initData.length > 4096 || !botToken) return false;
  let params;
  try {
    params = new URLSearchParams(initData);
  } catch {
    return false;
  }
  const hashHex = String(params.get("hash") || "").trim().toLowerCase();
  if (!/^[0-9a-f]{64}$/.test(hashHex)) return false;

  const authDate = Number(params.get("auth_date"));
  const nowSec = Math.floor(nowMs / 1000);
  if (!Number.isFinite(authDate) || authDate <= 0 || authDate > nowSec + 300 || nowSec - authDate > maxAgeSec) {
    return false;
  }

  const pairs = [];
  for (const [key, value] of params.entries()) {
    if (key === "hash") continue;
    pairs.push([key, value]);
  }
  if (!pairs.length) return false;
  pairs.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
  const dataCheckString = pairs.map(([k, v]) => `${k}=${v}`).join("\n");

  try {
    const enc = new TextEncoder();
    const webAppKey = await crypto.subtle.importKey(
      "raw",
      enc.encode("WebAppData"),
      { name: "HMAC", hash: "SHA-256" },
      false,
      ["sign"],
    );
    const secretBytes = await crypto.subtle.sign("HMAC", webAppKey, enc.encode(botToken));
    const hmacKey = await crypto.subtle.importKey(
      "raw",
      secretBytes,
      { name: "HMAC", hash: "SHA-256" },
      false,
      ["sign"],
    );
    const sigBuf = await crypto.subtle.sign("HMAC", hmacKey, enc.encode(dataCheckString));
    const expectedHex = [...new Uint8Array(sigBuf)].map((b) => b.toString(16).padStart(2, "0")).join("");
    let diff = 0;
    for (let i = 0; i < 64; i++) diff |= expectedHex.charCodeAt(i) ^ hashHex.charCodeAt(i);
    return diff === 0;
  } catch {
    return false;
  }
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

  const ensureServerSlot = (srvMap, key, server, country, proto, port) => {
    if (!srvMap.has(key)) {
      srvMap.set(key, { server, country, proto, port, byClient: new Map() });
    }
    const slot = srvMap.get(key);
    if (!slot.country && country) slot.country = country;
    return slot;
  };

  const recordClient = (slot, client, tsMs, tried, ok) => {
    const prev = slot.byClient.get(client);
    if (!prev || tsMs > prev.tsMs || (tsMs === prev.tsMs && tried > prev.tried)) {
      slot.byClient.set(client, { tsMs, tried, ok });
    }
  };

  const recordServerClient = (slot, client, tsMs, ok, ping) => {
    const prev = slot.byClient.get(client);
    if (!prev || tsMs > prev.tsMs || (tsMs === prev.tsMs && ok > prev.ok)) {
      slot.byClient.set(client, { tsMs, ok, ping });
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
        s48h: new Map(),
        s7d: new Map(),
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

    for (const sv of ev.servers || []) {
      const pp = parseProtoPort(sv?.route);
      const server = cleanServerLabel(sv?.server);
      const ok = asCount(sv?.ok);
      if (!pp || !server || ok <= 0) continue;
      const ping = asCount(sv?.ping);
      const country = cleanServerLabel(sv?.country, 40) || lookupCityCountry(server);
      const sKey = `${server.toLowerCase()}|${pp.proto}:${pp.port}`;

      const srv7 = ensureServerSlot(ispEntry.s7d, sKey, server, country, pp.proto, pp.port);
      recordServerClient(srv7, client, tsMs, ok, ping);

      if (tsMs >= cutoff48h) {
        const srv48 = ensureServerSlot(ispEntry.s48h, sKey, server, country, pp.proto, pp.port);
        recordServerClient(srv48, client, tsMs, ok, ping);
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

  const finalizeServers = (srvMap) => {
    const all = [];
    for (const item of srvMap.values()) {
      const clients = item.byClient.size;
      let ok = 0;
      let pingSum = 0;
      let pingCount = 0;
      for (const sample of item.byClient.values()) {
        ok += sample.ok;
        if (sample.ping > 0) {
          pingSum += sample.ping;
          pingCount += 1;
        }
      }
      if (ok <= 0) continue;
      all.push({
        server: item.server,
        country: item.country,
        proto: item.proto,
        port: item.port,
        ok,
        clients,
        avg_ping: pingCount > 0 ? Math.round(pingSum / pingCount) : 0,
      });
    }
    // Rank strictly by distinct users first; within the same user count, balance ping speed against repeat success.
    const serverRankScore = (s) => (s.avg_ping > 0 ? s.avg_ping : 600) - (Math.min(s.ok, 5) - 1) * 25;
    all.sort(
      (a, b) =>
        b.clients - a.clients ||
        serverRankScore(a) - serverRankScore(b) ||
        b.ok - a.ok ||
        a.server.localeCompare(b.server),
    );
    const out = [];
    const seenPerServer = new Map();
    for (const item of all) {
      const sk = item.server.toLowerCase();
      const cnt = seenPerServer.get(sk) || 0;
      if (cnt >= 2) continue;
      seenPerServer.set(sk, cnt + 1);
      out.push(item);
      if (out.length >= MAX_SERVERS) break;
    }
    return out;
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
      s48h: finalizeServers(entry.s48h),
      s7d: finalizeServers(entry.s7d),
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

function cleanQcErr(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const out = {};
  for (const kind of QC_ERROR_KINDS) {
    const n = asCount(value[kind]);
    if (n > 0) out[kind] = n;
  }
  return Object.keys(out).length ? out : null;
}

function cleanStopReason(value) {
  const v = asLine(value, 32).toLowerCase();
  return STOP_REASONS.has(v) ? v : "";
}

function cleanUpd(value) {
  const v = asLine(value, 24).replace(/^v/i, "");
  if (v === "fail") return "fail";
  return /^\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?$/.test(v) ? v : "";
}

function cleanScope(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const loc = asCount(value.loc ?? value.locations);
  const tests = asCount(value.tests);
  if (tests <= 0 && loc <= 0) return null;
  return { loc, tests };
}

function cleanQuality(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const out = {};
  const mbps = Number(value.mbps);
  if (Number.isFinite(mbps) && mbps >= 0 && mbps < 100000) out.mbps = Math.round(mbps * 100) / 100;
  const ttfb = Number(value.ttfb_ms);
  if (Number.isFinite(ttfb) && ttfb >= 0 && ttfb < 600000) out.ttfb_ms = Math.round(ttfb * 10) / 10;
  return Object.keys(out).length ? out : null;
}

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
  if (extra.mode !== undefined) cleanedExtra.mode = asLine(extra.mode, 24);
  if (extra.free !== undefined) cleanedExtra.free = Boolean(extra.free);
  const stopReason = cleanStopReason(extra.stop_reason);
  if (stopReason) cleanedExtra.stop_reason = stopReason;
  const skipped = asCount(extra.skipped);
  if (skipped > 0) cleanedExtra.skipped = skipped;
  const qcErr = cleanQcErr(extra.qc_err);
  if (qcErr) cleanedExtra.qc_err = qcErr;
  if (extra.late_geo === true) cleanedExtra.late_geo = true;
  const upd = cleanUpd(extra.upd);
  if (upd) cleanedExtra.upd = upd;
  const scope = cleanScope(extra.scope);
  if (scope) cleanedExtra.scope = scope;
  if (extra.last_run_orphaned === true) cleanedExtra.last_run_orphaned = true;
  const quality = cleanQuality(extra.quality);
  if (quality) cleanedExtra.quality = quality;
  if (!Object.keys(cleanedExtra).length) {
    for (const [key, value] of Object.entries(extra).slice(0, 8)) {
      cleanedExtra[asLine(key, 40)] = asLine(value, 200);
    }
  }
  const event = asLine(raw?.event, 40).toLowerCase();
  const log = asText(raw?.log_excerpt, MAX_LOG);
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
    servers: extractServerHitsFromLog(log),
    log,
    extra: cleanedExtra,
  };
}

function formatExtraValue(key, value) {
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (value && typeof value === "object" && !Array.isArray(value)) {
    if (key === "scope") return `${value.loc ?? 0} loc / ${value.tests ?? 0} tests`;
    if (key === "quality") {
      const parts = [];
      if (value.mbps !== undefined) parts.push(`${value.mbps} Mbps`);
      if (value.ttfb_ms !== undefined) parts.push(`${Math.round(value.ttfb_ms)} ms`);
      return parts.join(" / ") || JSON.stringify(value);
    }
    if (key === "qc_err") {
      return Object.entries(value)
        .map(([k, v]) => `${k}=${v}`)
        .join(", ");
    }
    return JSON.stringify(value);
  }
  return String(value);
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
    .map(([key, value]) => `${key}: ${formatExtraValue(key, value)}`)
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
    servers: Array.isArray(payload.servers) ? payload.servers : [],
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
    const ex = rec.extra && typeof rec.extra === "object" && !Array.isArray(rec.extra) ? rec.extra : null;
    if (ex) {
      const dx = {};
      if (ex.ok !== undefined) dx.ok = asCount(ex.ok);
      if (ex.fail !== undefined) dx.fail = asCount(ex.fail);
      if (ex.kept !== undefined) dx.kept = Boolean(ex.kept);
      if (ex.mode) dx.mode = asLine(ex.mode, 24);
      if (ex.free !== undefined) dx.free = Boolean(ex.free);
      const stopReason = cleanStopReason(ex.stop_reason);
      if (stopReason) dx.stop_reason = stopReason;
      const skipped = asCount(ex.skipped);
      if (skipped > 0) dx.skipped = skipped;
      const qcErr = cleanQcErr(ex.qc_err);
      if (qcErr) dx.qc_err = qcErr;
      if (ex.late_geo === true) dx.late_geo = true;
      const upd = cleanUpd(ex.upd);
      if (upd) dx.upd = upd;
      const scope = cleanScope(ex.scope);
      if (scope) dx.scope = scope;
      if (ex.last_run_orphaned === true) dx.last_run_orphaned = true;
      const quality = cleanQuality(ex.quality);
      if (quality) dx.quality = quality;
      if (Object.keys(dx).length) d.x = dx;
    }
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
  const srvTuples = [];
  for (const sv of (Array.isArray(rec.servers) ? rec.servers : []).slice(0, MAX_META_SERVERS)) {
    const pp = parseProtoPort(sv?.route);
    const server = cleanServerLabel(sv?.server);
    if (!pp || !server) continue;
    const country = cleanServerLabel(sv?.country, 40);
    srvTuples.push([server, country, `${pp.proto}:${pp.port}`, Math.max(1, asCount(sv?.ok)), asCount(sv?.ping)]);
  }
  while (routes.length) {
    const candidate = { ...base, adv: { isp, c: country, r: routes } };
    if (byteLen(candidate) <= ADVISORY_META_MAX_BYTES) {
      const allRoutes = routes.length === origRouteCount;
      const withDigest = attachDigest(candidate, allRoutes);
      const shrinkable = srvTuples.slice();
      while (shrinkable.length) {
        const withServers = { ...withDigest, adv: { ...withDigest.adv, s: shrinkable } };
        if (byteLen(withServers) <= ADVISORY_META_MAX_BYTES) {
          return withServers;
        }
        shrinkable.pop();
      }
      return withDigest;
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
          servers: Array.isArray(meta.adv.s)
            ? meta.adv.s
                .filter((row) => Array.isArray(row) && row.length >= 4)
                .map(([server, country, route, ok, ping = 0]) => ({ server, country, route, ok, ping }))
            : [],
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
          servers: Array.isArray(meta.adv?.s)
            ? meta.adv.s
                .filter((row) => Array.isArray(row) && row.length >= 4)
                .map(([server, country, route, ok, ping = 0]) => ({ server, country, route, ok, ping }))
            : [],
          extra: meta.d.x && typeof meta.d.x === "object" ? { ...meta.d.x } : {},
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
      const rawInitData = (request.headers.get("x-telegram-init-data") || "").trim();
      const tgVerified = rawInitData ? await verifyTelegramInitData(rawInitData, env.TELEGRAM_BOT_TOKEN, nowMs) : false;
      const viewSnapshot = tgVerified ? { ...snapshot, telegram_verified: true } : stripAdvisoryServers(snapshot);
      const respHeaders = rawInitData
        ? { ...ADVISORY_HEADERS, "cache-control": "private, no-store" }
        : ADVISORY_HEADERS;

      const rawIsp = url.searchParams.get("isp");
      if (rawIsp !== null && rawIsp.trim() !== "") {
        const ispKey = normalizeIspKey(rawIsp);
        const winParam = (url.searchParams.get("window") || "").trim().toLowerCase();
        const rawEntry = ispKey && viewSnapshot?.isps ? viewSnapshot.isps[ispKey] || null : null;
        let filteredEntry = rawEntry;
        if (rawEntry && (winParam === "48h" || winParam === "7d")) {
          filteredEntry = {
            display_name: rawEntry.display_name,
            country: rawEntry.country,
            w48h: winParam === "48h" ? rawEntry.w48h || [] : [],
            w7d: winParam === "7d" ? rawEntry.w7d || [] : [],
            ...(tgVerified
              ? {
                  s48h: winParam === "48h" ? rawEntry.s48h || [] : [],
                  s7d: winParam === "7d" ? rawEntry.s7d || [] : [],
                }
              : {}),
          };
        }
        return new Response(
          JSON.stringify({
            ok: true,
            generated_at: viewSnapshot.generated_at,
            ...(tgVerified ? { telegram_verified: true } : {}),
            isp_key: ispKey,
            advisory: filteredEntry,
            isps: filteredEntry && ispKey ? { [ispKey]: filteredEntry } : {},
          }),
          { status: 200, headers: respHeaders },
        );
      }
      return new Response(JSON.stringify(viewSnapshot), { status: 200, headers: respHeaders });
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
