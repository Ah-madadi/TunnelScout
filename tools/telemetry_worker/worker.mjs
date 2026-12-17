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
const RETENTION_SECONDS = 90 * 24 * 3600;
const MAX_READ = 500;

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
    routes: routeRows(raw?.route_yields),
    log: asText(raw?.log_excerpt, MAX_LOG),
    extra: cleanedExtra,
  };
}

export function summarise(payload) {
  const lines = [`${payload.app} ${payload.version} · ${payload.event}`];
  if (payload.os) lines.push(`OS: ${payload.os}`);
  const place = [payload.country, payload.city].filter(Boolean).join(" · ");
  const where = [place, payload.isp].filter(Boolean).join(" / ");
  if (where) lines.push(`Location / ISP: ${where}`);
  if (payload.clientId) lines.push(`Client: ${payload.clientId}`);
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
    client: payload.clientId,
    routes: payload.routes,
    extra: payload.extra,
  };
}

async function store(env, payload) {
  if (!env.TELEMETRY_KV) return false;
  const rec = kvRecord(payload);
  await env.TELEMETRY_KV.put(`e:${rec.ts}:${crypto.randomUUID().slice(0, 8)}`, JSON.stringify(rec), {
    expirationTtl: RETENTION_SECONDS,
    metadata: { event: rec.event, client: rec.client, ts: rec.ts },
  });
  return true;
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

export async function readEvents(env, { days = 7, event = "", limit = MAX_READ } = {}) {
  const span = Math.min(Math.max(Number(days) || 7, 1), 90);
  const cutoff = new Date(Date.now() - span * 86400000).toISOString();
  const cap = Math.min(Math.max(Number(limit) || MAX_READ, 1), MAX_READ);
  const out = [];
  let cursor;
  for (let page = 0; page < 20; page++) {
    const list = await env.TELEMETRY_KV.list({ prefix: "e:", cursor, limit: 1000 });
    for (const key of list.keys) {
      const meta = key.metadata || {};
      if ((meta.ts || "") < cutoff) continue;
      if (event && meta.event !== event) continue;
      const raw = await env.TELEMETRY_KV.get(key.name);
      if (!raw) continue;
      out.push(JSON.parse(raw));
      if (out.length >= cap) break;
    }
    if (list.list_complete || out.length >= cap) break;
    cursor = list.cursor;
  }
  out.sort((x, y) => (x.ts < y.ts ? 1 : -1));
  return out;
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
    const messageForm = new FormData();
    messageForm.set("chat_id", env.TELEGRAM_CHAT_ID);
    messageForm.set("text", summarise(payload));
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
