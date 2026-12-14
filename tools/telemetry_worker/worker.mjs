// TunnelScout telemetry endpoint.
//
// One POST from the app becomes one Telegram message, plus a .txt document when the app attached a
// log excerpt. The payload is validated and truncated here rather than trusted: the URL is public,
// so anyone can post to it.
//
// Secrets, set with `wrangler secret put`, never in this file:
//   TELEGRAM_BOT_TOKEN
//   TELEGRAM_CHAT_ID

const MAX_BODY = 32 * 1024;
const MAX_LOG = 8000;
const MAX_ROUTES = 12;
const MAX_SUMMARY = 3900; // Telegram's cap is 4096; leave room for the header
const EVENTS = new Set(["run_finished", "quick_find", "tk_error", "session"]);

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
    .map(([key, value]) => `${key}=${typeof value === "boolean" ? (value ? "yes" : "no") : value}`)
    .join("  ");
  if (extra) lines.push("", `extra: ${extra}`);
  if (payload.log) {
    const kb = (new TextEncoder().encode(payload.log).length / 1024).toFixed(1);
    lines.push("", `log: ${kb} KB attached as .txt`);
  }
  const summary = lines.join("\n");
  return summary.length > MAX_SUMMARY ? `${summary.slice(0, MAX_SUMMARY)}\n…` : summary;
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
  async fetch(request, env) {
    const url = new URL(request.url);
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
