// Runnable check for the parts of the worker that do not need the network or a Cloudflare account:
// payload cleaning, truncation, and the summary the app's own payload produces.
//   node selftest.mjs
import assert from "node:assert/strict";

import { cleanPayload, routeRows, summarise } from "./worker.mjs";

const sample = {
  app: "TunnelScout",
  version: "1.8.0",
  event: "run_finished",
  os: "Windows-11-10.0.22631-SP0",
  country: "IR",
  city: "Tehran",
  client_id: "6f3a91c2",
  isp: "Irancell",
  route_yields: {
    "stealth:443": { tried: 12, connected: 12, ok: 9 },
    "tcp:443": { tried: 8, connected: 8, ok: 5 },
    "wireguard:51820": { tried: 5, connected: 2, ok: 0 },
  },
  log_excerpt: "line one\nline two",
  extra: { ok: 9, fail: 1, kept: true },
};

const payload = cleanPayload(sample);
assert.equal(payload.event, "run_finished");
assert.equal(payload.routes.length, 3, "every route row survives");
assert.deepEqual(payload.extra, { ok: 9, fail: 1, kept: true });

const summary = summarise(payload);
assert.match(summary, /TunnelScout 1\.8\.0 · run_finished/);
assert.match(summary, /Location \/ ISP: IR · Tehran \/ Irancell/);
assert.match(summary, /Client: 6f3a91c2/);
assert.match(summary, /stealth:443\s+12\/12\/9/);
assert.match(summary, /kept=yes/);
assert.match(summary, /log: 0\.0 KB attached/);

assert.doesNotMatch(summary, /Country \/ ISP/);

const noCity = summarise(cleanPayload({ ...sample, city: "", client_id: "" }));
assert.match(noCity, /Location \/ ISP: IR \/ Irancell/);
assert.doesNotMatch(noCity, /Client:/);

// An unknown event is not a free-text field: it falls back rather than reaching the chat as-is.
assert.equal(cleanPayload({ ...sample, event: "rm -rf" }).event, "session");

// Control characters cannot break the message, and the log is capped server-side.
const nasty = cleanPayload({
  ...sample,
  isp: "bad\u0000\u0007isp",
  log_excerpt: "x".repeat(50000),
});
assert.equal(nasty.isp, "bad isp");
assert.equal(cleanPayload({ ...sample, city: "c".repeat(200) }).city.length, 60);
assert.equal(cleanPayload({ ...sample, client_id: "i".repeat(200) }).clientId.length, 64);
assert.equal(nasty.log.length, 8000, "log excerpt is truncated to 8000 chars");

// More than 12 routes are dropped, not forwarded.
const many = Object.fromEntries(Array.from({ length: 30 }, (_, i) => [`r${i}`, { tried: 1, connected: 1, ok: 1 }]));
assert.equal(routeRows(many).length, 12);

// Junk in every field must not throw.
const junk = cleanPayload({ route_yields: "nope", extra: [1, 2], log_excerpt: null });
assert.deepEqual(junk.routes, []);
assert.deepEqual(junk.extra, {});
assert.equal(junk.event, "session");
assert.equal(junk.app, "unknown");

// The summary must stay under Telegram's limit even with a full route table and a long log.
const huge = summarise(cleanPayload({ ...sample, log_excerpt: "y".repeat(8000) }));
assert.ok(huge.length <= 3901, `summary too long: ${huge.length}`);

// ---------------------------------------------------------------------------
// the handler itself, with Telegram stubbed out
// ---------------------------------------------------------------------------

const { default: worker } = await import("./worker.mjs");
const env = { TELEGRAM_BOT_TOKEN: "T0KEN", TELEGRAM_CHAT_ID: "42" };
const calls = [];
globalThis.fetch = async (url, init) => {
  calls.push({ url, init });
  return new Response(JSON.stringify({ ok: true, result: { message_id: calls.length } }), {
    headers: { "content-type": "application/json" },
  });
};

const post = (body, headers = { "content-type": "application/json" }) =>
  new Request("https://x.workers.dev/telemetry", { method: "POST", body, headers });
const call = (request, secrets = env) => worker.fetch(request, secrets);

assert.equal((await call(new Request("https://x.workers.dev/telemetry"))).status, 405, "GET is refused");
assert.equal((await call(post("{}"), {}))?.status, 500, "missing secrets is a server error");
assert.equal(
  (await call(new Request("https://x.workers.dev/nope", { method: "POST", body: "{}", headers: { "content-type": "application/json" } }))).status,
  404,
);
assert.equal((await call(post("<xml/>", { "content-type": "text/xml" }))).status, 415);
assert.equal((await call(post(JSON.stringify({ app: "someone-else" })))).status, 403);
assert.equal((await call(post(JSON.stringify({ ...sample, app: "x".repeat(40000) })))).status, 413);
assert.equal((await call(post("{not json"))).status, 400);

calls.length = 0;
const happy = await call(post(JSON.stringify(sample)));
assert.equal(happy.status, 200);
assert.deepEqual(await happy.json(), { ok: true, message_id: 1, document_id: 2 });
assert.equal(calls.length, 2, "message then document");
assert.match(calls[0].url, /\/sendMessage$/);
assert.equal(calls[0].init.body.get("chat_id"), "42");
assert.match(calls[0].init.body.get("text"), /stealth:443/);
assert.match(calls[1].url, /\/sendDocument$/);
assert.equal(calls[1].init.body.get("document").name, "TunnelScout-run_finished-1.8.0.txt");
assert.equal(await calls[1].init.body.get("document").text(), sample.log_excerpt);

// No log excerpt means no document, so a healthy run costs one API call.
calls.length = 0;
await call(post(JSON.stringify({ ...sample, log_excerpt: "" })));
assert.equal(calls.length, 1);

// A Telegram rejection is reported, not swallowed.
globalThis.fetch = async () =>
  new Response(JSON.stringify({ ok: false, description: "chat not found" }), { status: 400 });
const broken = await call(post(JSON.stringify(sample)));
assert.equal(broken.status, 502);
assert.match((await broken.json()).error, /chat not found/);

console.log("selftest ok");
console.log(summary);
