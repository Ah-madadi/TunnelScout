// Runnable check for the parts of the worker that do not need the network or a Cloudflare account:
// payload cleaning, truncation, and the summary the app's own payload produces.
//   node selftest.mjs
import assert from "node:assert/strict";

import {
  buildAdvisoryMetadata,
  buildAdvisorySnapshot,
  cleanPayload,
  cleanServerLabel,
  extractServerHitsFromLog,
  isDatacenterIsp,
  lookupCityCountry,
  normalizeIspKey,
  parseProtoPort,
  readAdvisoryEvents,
  readEvents,
  routeRows,
  stripAdvisoryServers,
  summarise,
  verifyTelegramInitData,
} from "./worker.mjs";

const sample = {
  app: "TunnelScout",
  version: "1.8.0",
  event: "run_finished",
  os: "Windows-11-10.0.22631-SP0",
  country: "IR",
  city: "Tehran",
  client_id: "6f3a91c2",
  isp: "Irancell",
  asn: "AS44244",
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

const modePayload = cleanPayload({ ...sample, extra: { ok: 2, fail: 1, kept: true, mode: "smart_probe", free: true } });
assert.deepEqual(modePayload.extra, { ok: 2, fail: 1, kept: true, mode: "smart_probe", free: true });

const summary = summarise(payload);
assert.match(summary, /TunnelScout 1\.8\.0 · run_finished/);
assert.match(summary, /Location \/ ISP: IR · Tehran \/ Irancell AS44244/);
assert.match(summary, /Client: 6f3a91c2/);
assert.match(summary, /stealth:443\s+12\/12\/9/);
assert.match(summary, /kept:\s*yes/);
assert.match(summary, /log: 0\.0 KB attached/);

assert.doesNotMatch(summary, /Country \/ ISP/);

const noCity = summarise(cleanPayload({ ...sample, city: "", client_id: "" }));
assert.match(noCity, /Location \/ ISP: IR \/ Irancell AS44244/);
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
assert.equal(cleanPayload({ ...sample, asn: "AS" + "9".repeat(80) }).asn.length, 32);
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
const pending = [];
const call = (request, secrets = env) => worker.fetch(request, secrets, { waitUntil: (p) => pending.push(p) });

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

// ---------------------------------------------------------------------------
// storage (KV stub) and the authenticated read route
// ---------------------------------------------------------------------------

const kvStore = new Map();
const kv = {
  async put(name, value, opts = {}) {
    kvStore.set(name, { value, ...opts });
  },
  async get(name) {
    return kvStore.get(name)?.value ?? null;
  },
  async list({ prefix = "", limit = 1000 } = {}) {
    const keys = [...kvStore.entries()]
      .filter(([name]) => name.startsWith(prefix))
      .slice(0, limit)
      .map(([name, o]) => ({ name, metadata: o.metadata }));
    return { keys, list_complete: true };
  },
};

calls.length = 0;
globalThis.fetch = async (url, init) => {
  calls.push({ url, init });
  return new Response(JSON.stringify({ ok: true, result: { message_id: calls.length } }), {
    headers: { "content-type": "application/json" },
  });
};

// A stored event must not duplicate the log excerpt, and must expire after 90 days.
const stored = await call(post(JSON.stringify(sample)), { ...env, TELEMETRY_KV: kv });
await Promise.all(pending.splice(0));
assert.equal(stored.status, 200);
assert.equal(kvStore.size, 1);
const [key, rec] = [...kvStore.entries()][0];
assert.match(key, /^e:\d{4}-\d\d-\d\dT/);
assert.equal(rec.expirationTtl, 90 * 24 * 3600);
assert.equal(rec.metadata.event, "run_finished");
assert.equal(rec.metadata.client, "6f3a91c2");
const saved = JSON.parse(rec.value);
assert.equal(saved.version, "1.8.0");
assert.equal(saved.asn, "AS44244");
assert.equal(saved.routes.length, 3);
assert.equal(saved.log, undefined, "log excerpt is not duplicated into KV");
assert.equal(kvStore.size, 1, "log filter: one key per post");

// The read route: closed by default, then lists newest first, filters by days and event.
const readEnv = { ...env, TELEMETRY_KV: kv, DIGEST_TOKEN: "s3cret" };
const getEvents = (query = "", auth = "Bearer s3cret", e = readEnv) =>
  call(new Request(`https://x.workers.dev/events${query}`, { headers: auth ? { authorization: auth } : {} }), e);
assert.equal((await getEvents("?days=7", "")).status, 401, "no header is refused");
assert.equal((await getEvents("?days=7", "Bearer wrong")).status, 401, "wrong token is refused");
assert.equal((await getEvents("?days=7", "Bearer s3cret", { ...readEnv, DIGEST_TOKEN: "" })).status, 401, "no secret means closed");
assert.equal(
  (await getEvents("?days=7", "Bearer s3cret", { ...readEnv, TELEMETRY_KV: undefined })).status,
  500,
  "missing KV is a server error, not a silent empty list",
);

await call(
  post(JSON.stringify({ ...sample, event: "feedback", extra: { message: "cannot connect after update", contact: "@someone" } })),
  readEnv,
);
await Promise.all(pending.splice(0));
const listed = await (await getEvents("?days=7")).json();
assert.equal(listed.count, 2);
assert.equal(listed.events[0].event, "feedback");
assert.equal(listed.events[0].extra.message, "cannot connect after update");
assert.equal(listed.events[0].extra.contact, "@someone");
assert.equal((await (await getEvents("?days=7&event=feedback")).json()).count, 1);
assert.equal((await (await getEvents("?days=7&event=tk_error")).json()).count, 0);

const old = new Date(Date.now() - 30 * 86400000).toISOString();
kvStore.set(`e:${old}:old`, { value: JSON.stringify({ ts: old, event: "session" }), metadata: { ts: old, event: "session" } });
assert.equal((await (await getEvents("?days=7")).json()).count, 2, "a 30-day-old event is outside days=7");
assert.equal((await (await getEvents("?days=60")).json()).count, 3);

// A known client gets a display name from the KV "aliases" map, shown right under Client.
kvStore.set("aliases", { value: JSON.stringify({ [sample.client_id]: "Tester One" }) });
calls.length = 0;
await call(post(JSON.stringify({ ...sample, event: "session", log_excerpt: "" })), readEnv);
await Promise.all(pending.splice(0));
assert.match(calls[0].init.body.get("text"), /Client: 6f3a91c2\nName: Tester One/);
kvStore.delete("aliases");
calls.length = 0;
await call(post(JSON.stringify({ ...sample, event: "session", log_excerpt: "" })), readEnv);
await Promise.all(pending.splice(0));
assert.doesNotMatch(calls[0].init.body.get("text"), /Name: /, "an unknown client has no Name line");

// A failing KV never breaks the app's POST — Telegram still gets its message.
const badKv = { async put() { throw new Error("kv quota"); } };
const failures = [];
const originalError = console.error;
console.error = (...args) => failures.push(args.join(" "));
const withBadKv = await call(post(JSON.stringify(sample)), { ...readEnv, TELEMETRY_KV: badKv });
await Promise.all(pending.splice(0));
await new Promise((resolve) => setTimeout(resolve, 0));
console.error = originalError;
assert.equal(withBadKv.status, 200, "a KV failure still returns the Telegram result");
assert.ok(failures.some((line) => line.includes("kv store")), "the KV failure is logged, not swallowed");

// ---------------------------------------------------------------------------
// ISP Advisory aggregation (48h & 7d, k-anonymity, zero server/IP leakage)
// ---------------------------------------------------------------------------
assert.equal(normalizeIspKey("AS44244 MTN Irancell"), "irancell");
assert.equal(normalizeIspKey("Mobile Communication Company of Iran"), "mci");
assert.equal(normalizeIspKey("Iran Telecommunication Company PJS"), "mokhaberat");
assert.equal(normalizeIspKey("Shatel Mobile"), "shatel_mobile");
assert.equal(normalizeIspKey("Aria Shatel"), "shatel");
assert.equal(normalizeIspKey("Zitel"), "ziatel");
assert.equal(normalizeIspKey("Pishgaman"), "pishgaman");
assert.equal(normalizeIspKey("Datacamp Limited"), "datacamp limited");
assert.equal(isDatacenterIsp("datacamp limited"), true);
assert.equal(isDatacenterIsp("tzulo inc"), true);
assert.equal(isDatacenterIsp("mci"), false);
assert.equal(isDatacenterIsp("irancell"), false);
assert.equal(parseProtoPort("stealth:443")?.proto, "stealth");
assert.equal(parseProtoPort("Berlin:443"), null, "non-protocol route names are rejected");

const nowMs = Date.parse("2026-12-18T12:00:00Z");
const advisoryEvents = [
  {
    ts: "2026-12-18T10:00:00Z",
    client: "ts-user1",
    country: "Iran",
    isp: "MTN Irancell",
    routes: [
      { route: "stealth:443", tried: 6, connected: 6, ok: 5 },
      { route: "Berlin - Castle", tried: 99, connected: 99, ok: 99 },
    ],
  },
  {
    // Older cumulative log from the same client inside 48h must not double-count
    ts: "2026-12-18T08:00:00Z",
    client: "ts-user1",
    country: "Iran",
    isp: "Irancell",
    routes: [{ route: "stealth:443", tried: 5, connected: 5, ok: 4 }],
  },
  {
    ts: "2026-12-17T10:00:00Z",
    client: "ts-user2",
    country: "Iran",
    isp: "Irancell",
    routes: [{ route: "stealth:443", tried: 4, connected: 4, ok: 3 }],
  },
  {
    ts: "2026-12-14T10:00:00Z", // > 48h ago, within 7d
    client: "ts-user1",
    country: "Iran",
    isp: "Irancell",
    routes: [{ route: "wstunnel:443", tried: 5, connected: 5, ok: 4 }],
  },
  {
    ts: "2026-12-14T11:00:00Z",
    client: "ts-user2",
    country: "Iran",
    isp: "Irancell",
    routes: [{ route: "wstunnel:443", tried: 5, connected: 4, ok: 3 }],
  },
  {
    ts: "2026-12-18T11:00:00Z",
    client: "ts-single",
    country: "Iran",
    isp: "Rightel",
    routes: [{ route: "udp:53", tried: 20, connected: 20, ok: 20 }], // single client < minClients(2)
  },
  {
    ts: "2026-12-18T11:00:00Z",
    client: "ts-dc-1",
    country: "Germany",
    isp: "Datacamp Limited",
    routes: [{ route: "wireguard:443", tried: 10, connected: 10, ok: 10 }],
  },
  {
    ts: "2026-12-18T11:10:00Z",
    client: "ts-dc-2",
    country: "Germany",
    isp: "Datacamp Limited",
    routes: [{ route: "wireguard:443", tried: 10, connected: 10, ok: 10 }],
  },
  {
    ts: "2026-12-18T11:00:00Z",
    client: "ts-tz-1",
    country: "United States",
    isp: "Tzulo, Inc.",
    routes: [{ route: "stealth:443", tried: 10, connected: 10, ok: 10 }],
  },
  {
    ts: "2026-12-18T11:10:00Z",
    client: "ts-tz-2",
    country: "United States",
    isp: "Tzulo, Inc.",
    routes: [{ route: "stealth:443", tried: 10, connected: 10, ok: 10 }],
  },
];

const snap = buildAdvisorySnapshot(advisoryEvents, nowMs);
assert.ok(snap.isps.irancell, "alias-merged Irancell bucket exists");
assert.equal(snap.isps.rightel, undefined, "single-client noise is withheld by k-anonymity");
assert.equal(snap.isps["datacamp limited"], undefined, "VPN datacenter exits are excluded from /advisory");
assert.equal(snap.isps["tzulo inc"], undefined, "Tzulo datacenter exits are excluded from /advisory");
assert.equal(snap.isps.irancell.w48h.length, 1);
assert.equal(snap.isps.irancell.w48h[0].proto, "stealth");
assert.equal(snap.isps.irancell.w48h[0].port, 443);
assert.equal(snap.isps.irancell.w48h[0].tried, 10, "same client cumulative logs are deduplicated");
assert.equal(snap.isps.irancell.w48h[0].ok, 8);
assert.equal(snap.isps.irancell.w7d.length, 2);
const snapJson = JSON.stringify(snap);
assert.ok(!snapJson.includes("Berlin") && !snapJson.includes("ts-user"), "never leaks server names or client IDs");

// Metadata fast-path: buildAdvisoryMetadata stays under KV's 1024-byte limit and enables 0 per-event KV.get()
const builtMeta = buildAdvisoryMetadata({
  event: "run_finished",
  client: "ts-meta-1",
  ts: "2026-12-18T12:00:00.000Z",
  isp: "Mobile Communication Company of Iran",
  country: "Iran",
  routes: [
    { route: "stealth:443", tried: 6, ok: 5 },
    { route: "Berlin - Castle", tried: 50, ok: 50 },
  ],
});
assert.ok(builtMeta.adv, "metadata includes compact advisory summary");
assert.equal(builtMeta.adv.r.length, 1, "only allowed proto:port routes enter metadata");
assert.ok(new TextEncoder().encode(JSON.stringify(builtMeta)).length <= 950);

const fastStore = new Map();
let fastGetCount = 0;
const fastKv = {
  async put(name, value, opts = {}) {
    fastStore.set(name, { value, ...opts });
  },
  async get(name) {
    fastGetCount += 1;
    return fastStore.get(name)?.value ?? null;
  },
  async list({ prefix = "", limit = 1000 } = {}) {
    const keys = [...fastStore.entries()]
      .filter(([name]) => name.startsWith(prefix))
      .slice(0, limit)
      .map(([name, o]) => ({ name, metadata: o.metadata }));
    return { keys, list_complete: true };
  },
};
const fastEnv = { ...readEnv, TELEMETRY_KV: fastKv };
await call(
  post(JSON.stringify({ ...sample, client_id: "ts-fast-1", isp: "MTN Irancell", route_yields: { "stealth:443": { tried: 4, connected: 4, ok: 3 } } })),
  fastEnv,
);
await call(
  post(JSON.stringify({ ...sample, client_id: "ts-fast-2", isp: "Irancell", route_yields: { "stealth:443": { tried: 3, connected: 3, ok: 2 } } })),
  fastEnv,
);
await Promise.all(pending.splice(0));

const advOpt = await call(new Request("https://x.workers.dev/advisory", { method: "OPTIONS" }), fastEnv);
assert.equal(advOpt.status, 204);
assert.equal(advOpt.headers.get("access-control-allow-origin"), "*");

const advPost = await call(new Request("https://x.workers.dev/advisory", { method: "POST" }), fastEnv);
assert.equal(advPost.status, 405);

fastGetCount = 0;
const advResp = await call(new Request("https://x.workers.dev/advisory"), fastEnv);
await Promise.all(pending.splice(0));
assert.equal(advResp.status, 200);
assert.equal(fastGetCount, 1, "only advisory cache key is fetched via KV.get(); events come from metadata");
assert.equal(advResp.headers.get("access-control-allow-origin"), "*");
assert.equal(advResp.headers.get("x-content-type-options"), "nosniff");
assert.equal(advResp.headers.get("cache-control"), "public, max-age=900");
const advBody = await advResp.json();
assert.equal(advBody.ok, true);
assert.equal(advBody.isps.irancell.w48h[0].tried, 7);
assert.equal(advBody.isps.irancell.w48h[0].ok, 5);

const advFilteredResp = await call(new Request("https://x.workers.dev/advisory?isp=MTN%20Irancell&window=48h"), fastEnv);
assert.equal(advFilteredResp.status, 200);
const advFiltered = await advFilteredResp.json();
assert.equal(advFiltered.ok, true);
assert.equal(advFiltered.isp_key, "irancell");
assert.equal(advFiltered.advisory.w48h[0].tried, 7);
assert.deepEqual(advFiltered.advisory.w7d, []);
assert.ok(advFiltered.isps.irancell);

// Legacy fallback cap: fetches at most maxLegacyGets newest entries without metadata.adv
const legacyStore = new Map();
let legacyGetCalls = 0;
const legacyFetched = [];
for (let i = 0; i < 45; i++) {
  const ts = new Date(Date.now() - i * 3600 * 1000).toISOString();
  const keyName = `e:${ts}:legacy${String(i).padStart(2, "0")}`;
  legacyStore.set(keyName, {
    value: JSON.stringify({ ts, client: `ts-l${i}`, isp: "Irancell", routes: [] }),
    metadata: { ts, event: "session", client: `ts-l${i}` },
  });
}
const legacyKv = {
  async get(name) {
    legacyGetCalls += 1;
    legacyFetched.push(name);
    return legacyStore.get(name)?.value ?? null;
  },
  async list({ prefix = "", limit = 1000 } = {}) {
    const keys = [...legacyStore.entries()]
      .filter(([name]) => name.startsWith(prefix))
      .slice(0, limit)
      .map(([name, o]) => ({ name, metadata: o.metadata }));
    return { keys, list_complete: true };
  },
};
const legacyOut = await readAdvisoryEvents({ TELEMETRY_KV: legacyKv }, { days: 7, maxLegacyGets: 10 });
assert.equal(legacyGetCalls, 10, "legacy KV.get() calls respect maxLegacyGets cap");
assert.equal(legacyOut.length, 10);
assert.ok(legacyFetched.every((k) => /legacy0[0-9]$/.test(k)), "newest legacy keys are prioritized");

// readEvents fast-path & subrequest cap (stays under Free-plan 50 subrequests)
let eventsListCalls = 0;
let eventsGetCalls = 0;
const eventsStore = new Map();
for (let i = 0; i < 60; i++) {
  const ts = new Date(Date.now() - i * 60 * 1000).toISOString();
  const rec = {
    ts,
    event: i < 2 ? "run_finished" : "session",
    version: "2.0.1",
    os: "Windows-11",
    country: "Iran",
    isp: "Irancell",
    asn: "AS44244",
    client: `ts-ev-${i}`,
    routes: i < 2 ? [{ route: "stealth:443", tried: 5, connected: 4, ok: 3 }] : [],
    extra: {},
  };
  eventsStore.set(`e:${ts}:m${i}`, {
    value: JSON.stringify(rec),
    metadata: i < 50 ? buildAdvisoryMetadata(rec) : { ts, event: "session", client: rec.client },
  });
}
const eventsKv = {
  async get(name) {
    eventsGetCalls += 1;
    return eventsStore.get(name)?.value ?? null;
  },
  async list({ prefix = "", limit = 1000 } = {}) {
    eventsListCalls += 1;
    const keys = [...eventsStore.entries()]
      .filter(([name]) => name.startsWith(prefix))
      .slice(0, limit)
      .map(([name, o]) => ({ name, metadata: o.metadata }));
    return { keys, list_complete: true };
  },
};
const fastEventsOut = await readEvents({ TELEMETRY_KV: eventsKv }, { days: 7 });
assert.equal(fastEventsOut.length, 60, "metadata records avoid KV.get while legacy records fall back");
assert.equal(eventsGetCalls, 10, "only the 10 legacy records without digest metadata trigger KV.get");
assert.ok(eventsListCalls + eventsGetCalls < 50, "total subrequests stay under Free-plan limit");
const stealthRow = fastEventsOut.find((e) => e.event === "run_finished")?.routes?.[0];
assert.deepEqual(stealthRow, { route: "stealth:443", tried: 5, connected: 4, ok: 3 });
assert.equal(fastEventsOut.find((e) => e.event === "run_finished")?.asn, "AS44244", "fast-path preserves asn");
assert.equal(buildAdvisoryMetadata({ event: "session", client: "ts-asn", ts: new Date().toISOString(), version: "2.0.3", os: "Win", isp: "MCI", country: "IR", asn: "AS197207", routes: [] }).d?.asn, "AS197207");

// Fast-path preserves extra (ok/fail/kept/mode/free) and servers with 0 KV.get() calls
const richRec = {
  ts: new Date().toISOString(),
  event: "quick_find",
  version: "2.0.5",
  os: "Windows-11",
  country: "Iran",
  isp: "TCI",
  asn: "AS58224",
  client: "ts-rich-1",
  routes: [{ route: "wireguard:80", tried: 5, connected: 4, ok: 3 }],
  servers: [{ server: "Frankfurt - Castle", country: "Germany", route: "wireguard:80", ok: 3, ping: 142 }],
  extra: { ok: 3, fail: 2, kept: true, mode: "quick_find", free: true },
};
let richGetCalls = 0;
const richEventsOut = await readEvents(
  {
    TELEMETRY_KV: {
      async get() {
        richGetCalls += 1;
        return null;
      },
      async list() {
        return { keys: [{ name: `e:${richRec.ts}:r1`, metadata: buildAdvisoryMetadata(richRec) }], list_complete: true };
      },
    },
  },
  { days: 7 },
);
assert.equal(richGetCalls, 0, "rich fast-path event requires zero KV.get() calls");
assert.equal(richEventsOut.length, 1);
assert.deepEqual(richEventsOut[0].extra, { ok: 3, fail: 2, kept: true, mode: "quick_find", free: true });
assert.deepEqual(richEventsOut[0].servers, [
  { server: "Frankfurt - Castle", country: "Germany", route: "wireguard:80", ok: 3, ping: 142 },
]);

// Even with 100 legacy-only records, readEvents caps total subrequests under 50
eventsListCalls = 0;
eventsGetCalls = 0;
const allLegacy = new Map();
for (let i = 0; i < 100; i++) {
  const ts = new Date(Date.now() - i * 60 * 1000).toISOString();
  allLegacy.set(`e:${ts}:l${i}`, {
    value: JSON.stringify({ ts, event: "session", client: `ts-l-${i}` }),
    metadata: { ts, event: "session", client: `ts-l-${i}` },
  });
}
const cappedOut = await readEvents(
  {
    TELEMETRY_KV: {
      async get(name) {
        eventsGetCalls += 1;
        return allLegacy.get(name)?.value ?? null;
      },
      async list({ prefix = "", limit = 1000 } = {}) {
        eventsListCalls += 1;
        return {
          keys: [...allLegacy.entries()].filter(([n]) => n.startsWith(prefix)).slice(0, limit).map(([n, o]) => ({ name: n, metadata: o.metadata })),
          list_complete: true,
        };
      },
    },
  },
  { days: 7 },
);
assert.equal(cappedOut.length, 39, "legacy gets are capped to maxGets - listCalls (40 - 1)");
assert.ok(eventsListCalls + eventsGetCalls <= 40, "stays well below 50 subrequest limit");

// ---------------------------------------------------------------------------
// Top Connected Servers extraction + Telegram WebApp initData HMAC gate
// ---------------------------------------------------------------------------
const serverLogSample = [
  "2026-12-25 10:00:01 [HEADER] [1/10] Boston - Harvard (United States) via ikev2:500",
  "2026-12-25 10:00:04 [SUCCESS] Connected to Boston - Harvard via ikev2:500 in 3.20s",
  "2026-12-25 10:00:06 [INFO] Ping avg 112 ms (min 108 / max 118), loss 0%",
  "2026-12-25 10:00:10 [HEADER] [2/10] Frankfurt - Castle (Germany) via stealth:443",
  "2026-12-25 10:00:14 [SUCCESS] Connected to Frankfurt - Castle via stealth:443 in 4.10s",
  "2026-12-25 10:00:16 [INFO] Ping avg 95 ms (min 90 / max 101), loss 0%",
  "2026-12-25 10:00:17 [FAILURE] Connected but the tunnel dropped: timeout",
  "2026-12-25 10:00:20 [HEADER] [3/10] 1.2.3.4 via tcp:443",
  "2026-12-25 10:00:22 [SUCCESS] Connected to 1.2.3.4 via tcp:443 in 1.20s",
  "2026-12-25 10:00:24 [INFO] Ping avg 40 ms (min 38 / max 42), loss 0%",
].join("\n");

const parsedHits = extractServerHitsFromLog(serverLogSample);
assert.equal(parsedHits.length, 1, "dropped tunnel and raw IP are excluded");
assert.deepEqual(parsedHits[0], {
  server: "Boston - Harvard",
  country: "United States",
  route: "ikev2:500",
  ok: 1,
  ping: 112,
});
assert.equal(cleanServerLabel("192.168.1.1"), "");
assert.equal(cleanServerLabel("bad<script>"), "");
assert.equal(lookupCityCountry("Boston - Harvard"), "US East");
assert.equal(lookupCityCountry("Istanbul"), "Turkey");
assert.equal(lookupCityCountry("Los Angeles - Dogg"), "US West");

const singleConnectHits = extractServerHitsFromLog(
  [
    "2026-12-25 18:26:55 [HEADER] Connecting to Boston via ikev2:500",
    "2026-12-25 18:27:03 [SUCCESS] Connected to Boston via ikev2:500 in 7.88s",
    "2026-12-25 18:27:26 [INFO] Ping avg 270 ms (min 200 / max 653), loss 5%",
    "2026-12-25 18:28:00 [HEADER] Connecting to Istanbul (Turkey) via ikev2:500",
    "2026-12-25 18:28:07 [SUCCESS] Connected to Istanbul (Turkey) via ikev2:500 in 6.50s",
    "2026-12-25 18:28:15 [INFO] Ping avg 114 ms (min 80 / max 140), loss 0%",
  ].join("\n"),
);
assert.equal(singleConnectHits.length, 2);
assert.equal(singleConnectHits.find((s) => s.server === "Boston")?.country, "US East");
assert.equal(singleConnectHits.find((s) => s.server === "Istanbul")?.country, "Turkey");

// Em-dash node names emitted by runner.py (_loc_name: "Vienna — Couch of Freud") must be preserved
const emDashHits = extractServerHitsFromLog(
  [
    "2026-12-25 19:00:01 [HEADER] [1/20] Vienna (Austria) via ikev2:500",
    "2026-12-25 19:00:05 [SUCCESS] Connected to Vienna — Couch of Freud via ikev2:500 in 4.10s",
    "2026-12-25 19:00:08 [INFO] Ping avg 181 ms (min 150 / max 210), loss 0%",
    "2026-12-25 19:01:01 [HEADER] Connecting to Vienna — Hofburg (Austria) via ikev2:500",
    "2026-12-25 19:01:05 [SUCCESS] Connected to Vienna — Hofburg (Austria) via ikev2:500 in 5.02s",
    "2026-12-25 19:01:08 [INFO] Ping avg 324 ms (min 300 / max 360), loss 0%",
  ].join("\n"),
);
assert.equal(emDashHits.length, 2, "both exact Vienna nodes must be preserved distinctly");
assert.equal(emDashHits[0].server, "Vienna - Couch of Freud");
assert.equal(emDashHits[0].country, "Austria");
assert.equal(emDashHits[1].server, "Vienna - Hofburg");
assert.equal(emDashHits[1].country, "Austria");

// Latency-adjusted server ranking: 2 users beats 1 user; within 1 user, fast nodes beat slow 547ms node
const rankSnap = buildAdvisorySnapshot(
  [
    {
      ts: new Date(nowMs - 3600 * 1000).toISOString(),
      client: "ts-r1",
      isp: "MCI",
      country: "Iran",
      routes: [{ route: "ikev2:500", tried: 5, ok: 5 }],
      servers: [
        { server: "Vienna", country: "Austria", route: "ikev2:500", ok: 3, ping: 547 },
        { server: "Tel Aviv", country: "Israel", route: "wireguard:80", ok: 2, ping: 267 },
        { server: "Halifax", country: "Canada East", route: "ikev2:500", ok: 1, ping: 245 },
      ],
    },
    {
      ts: new Date(nowMs - 1800 * 1000).toISOString(),
      client: "ts-r2",
      isp: "MCI",
      country: "Iran",
      routes: [{ route: "ikev2:500", tried: 5, ok: 5 }],
      servers: [{ server: "Frankfurt - Castle", country: "Germany", route: "stealth:443", ok: 1, ping: 310 }],
    },
    {
      ts: new Date(nowMs - 900 * 1000).toISOString(),
      client: "ts-r3",
      isp: "MCI",
      country: "Iran",
      routes: [{ route: "ikev2:500", tried: 5, ok: 5 }],
      servers: [{ server: "Frankfurt - Castle", country: "Germany", route: "stealth:443", ok: 1, ping: 290 }],
    },
  ],
  nowMs,
);
assert.deepEqual(
  rankSnap.isps.mci.s48h.map((s) => s.server),
  ["Frankfurt - Castle", "Tel Aviv", "Halifax", "Vienna"],
);

async function signTelegramInitData(pairs, botToken) {
  const sorted = [...pairs].sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
  const checkStr = sorted.map(([k, v]) => `${k}=${v}`).join("\n");
  const enc = new TextEncoder();
  const wk = await crypto.subtle.importKey("raw", enc.encode("WebAppData"), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const secret = await crypto.subtle.sign("HMAC", wk, enc.encode(botToken));
  const hk = await crypto.subtle.importKey("raw", secret, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign("HMAC", hk, enc.encode(checkStr));
  const hash = [...new Uint8Array(sig)].map((b) => b.toString(16).padStart(2, "0")).join("");
  const params = new URLSearchParams([...pairs, ["hash", hash]]);
  return params.toString();
}

const nowSec = Math.floor(Date.now() / 1000);
const validInitData = await signTelegramInitData(
  [
    ["auth_date", String(nowSec - 60)],
    ["query_id", "AAHdF6IQAAAAAN0XohDhrOrc"],
    ["user", JSON.stringify({ id: 12345, first_name: "Test" })],
  ],
  "T0KEN",
);
const expiredInitData = await signTelegramInitData([["auth_date", String(nowSec - 90000)]], "T0KEN");
assert.equal(await verifyTelegramInitData(validInitData, "T0KEN"), true);
assert.equal(await verifyTelegramInitData(validInitData, "WRONG_TOKEN"), false);
assert.equal(await verifyTelegramInitData(validInitData.replace("12345", "99999"), "T0KEN"), false);
assert.equal(await verifyTelegramInitData(expiredInitData, "T0KEN"), false);

const srvStore = new Map();
const srvKv = {
  async put(name, value, opts = {}) {
    srvStore.set(name, { value, ...opts });
  },
  async get(name) {
    return srvStore.get(name)?.value ?? null;
  },
  async list({ prefix = "", limit = 1000 } = {}) {
    return {
      keys: [...srvStore.entries()].filter(([n]) => n.startsWith(prefix)).slice(0, limit).map(([n, o]) => ({ name: n, metadata: o.metadata })),
      list_complete: true,
    };
  },
};
const srvEnv = { ...readEnv, TELEMETRY_KV: srvKv };
await call(
  post(JSON.stringify({ ...sample, client_id: "ts-srv-1", isp: "MCI", route_yields: { "ikev2:500": { tried: 4, connected: 4, ok: 3 } }, log_excerpt: serverLogSample })),
  srvEnv,
);
await call(
  post(JSON.stringify({ ...sample, client_id: "ts-srv-2", isp: "MCI", route_yields: { "ikev2:500": { tried: 4, connected: 4, ok: 3 } }, log_excerpt: serverLogSample })),
  srvEnv,
);
await Promise.all(pending.splice(0));

const pubAdvResp = await call(new Request("https://x.workers.dev/advisory"), srvEnv);
await Promise.all(pending.splice(0));
const pubAdvText = await pubAdvResp.text();
const pubAdvJson = JSON.parse(pubAdvText);
assert.equal(pubAdvResp.headers.get("cache-control"), "public, max-age=900");
assert.equal(pubAdvJson.telegram_verified, undefined);
assert.equal(pubAdvJson.isps.mci.s48h, undefined);
assert.ok(!pubAdvText.includes("Boston - Harvard"), "public /advisory never leaks server names");
assert.equal(stripAdvisoryServers({ ok: true, generated_at: "t", isps: { mci: { display_name: "MCI", country: "IR", w48h: [], w7d: [], s48h: [{ server: "Boston - Harvard" }] } } }).isps.mci.s48h, undefined);

const tgAdvResp = await call(
  new Request("https://x.workers.dev/advisory", { headers: { "X-Telegram-Init-Data": validInitData } }),
  srvEnv,
);
const tgAdvJson = await tgAdvResp.json();
assert.equal(tgAdvResp.headers.get("cache-control"), "private, no-store");
assert.equal(tgAdvJson.telegram_verified, true);
assert.equal(tgAdvJson.isps.mci.s48h[0].server, "Boston - Harvard");
assert.equal(tgAdvJson.isps.mci.s48h[0].clients, 2);
assert.equal(tgAdvJson.isps.mci.s48h[0].avg_ping, 112);

// Telemetry schema v2.0.10 additions: stop_reason, skipped, qc_err, late_geo, and 950-byte metadata guardrail.
const schemaStore = new Map();
const schemaKv = {
  async put(name, value, opts = {}) {
    schemaStore.set(name, { value, ...opts });
  },
  async get(name) {
    return schemaStore.get(name)?.value ?? null;
  },
  async list({ prefix = "", limit = 1000 } = {}) {
    return {
      keys: [...schemaStore.entries()].filter(([n]) => n.startsWith(prefix)).slice(0, limit).map(([n, o]) => ({ name: n, metadata: o.metadata })),
      list_complete: true,
    };
  },
};
const schemaEnv = { ...readEnv, TELEMETRY_KV: schemaKv };
await call(
  post(JSON.stringify({
    ...sample,
    client_id: "ts-schema-1",
    isp: "Irancell",
    extra: {
      ok: 1,
      fail: 3,
      kept: false,
      mode: "manual",
      free: true,
      stop_reason: "disconnect_failed",
      skipped: 2,
      qc_err: { dns: 1, speed_low: 2, timeout: 0, bogus: 9 },
      scope: { loc: 46, tests: 48 },
      quality: { mbps: 4.126, ttfb_ms: 215.44 },
    },
    log_excerpt: serverLogSample,
  })),
  schemaEnv,
);
await call(
  post(JSON.stringify({
    ...sample,
    client_id: "ts-schema-2",
    event: "session",
    isp: "Rightel",
    route_yields: {},
    log_excerpt: "",
    extra: { free: false, late_geo: true, upd: "v2.0.10", last_run_orphaned: true, skipped: 0, stop_reason: "invalid_enum", qc_err: { timeout: 0 } },
  })),
  schemaEnv,
);
await call(
  post(JSON.stringify({
    ...sample,
    client_id: "ts-schema-3",
    event: "session",
    isp: "MCI",
    route_yields: {},
    log_excerpt: "",
    extra: { upd: "not-a-version", scope: { loc: 0, tests: 0 }, quality: { mbps: -1 } },
  })),
  schemaEnv,
);
await Promise.all(pending.splice(0));

const schemaEvents = await (await getEvents("?days=7", "Bearer s3cret", schemaEnv)).json();
assert.equal(schemaEvents.count, 3);
const lateGeoEv = schemaEvents.events.find((e) => e.client === "ts-schema-2");
const badEv = schemaEvents.events.find((e) => e.client === "ts-schema-3");
const runEv = schemaEvents.events.find((e) => e.client === "ts-schema-1");
assert.equal(runEv.extra.stop_reason, "disconnect_failed");
assert.equal(runEv.extra.skipped, 2);
assert.deepEqual(runEv.extra.qc_err, { dns: 1, speed_low: 2 });
assert.deepEqual(runEv.extra.scope, { loc: 46, tests: 48 });
assert.deepEqual(runEv.extra.quality, { mbps: 4.13, ttfb_ms: 215.4 });
assert.equal(lateGeoEv.extra.late_geo, true);
assert.equal(lateGeoEv.extra.free, false);
assert.equal(lateGeoEv.extra.upd, "2.0.10");
assert.equal(lateGeoEv.extra.last_run_orphaned, true);
assert.equal(lateGeoEv.extra.skipped, undefined, "zero skipped must be omitted");
assert.equal(lateGeoEv.extra.stop_reason, undefined, "invalid stop_reason must be omitted");
assert.equal(lateGeoEv.extra.qc_err, undefined, "empty qc_err must be omitted");
assert.equal(badEv.extra.upd, undefined, "invalid upd must be omitted");
assert.equal(badEv.extra.scope, undefined, "empty scope must be omitted");
assert.equal(badEv.extra.quality, undefined, "invalid quality must be omitted");
for (const entry of schemaStore.values()) {
  const bytes = new TextEncoder().encode(JSON.stringify(entry.metadata)).length;
  assert.ok(bytes <= 950, `metadata exceeded 950 bytes: ${bytes}`);
  if (entry.metadata.client === "ts-schema-1") {
    assert.ok(entry.metadata.adv, "adv must stay intact alongside round-2 d.x fields");
  }
}
for (const cdn of ["fastly inc", "cloudflare", "g core labs", "akamai", "cdn77", "datapacket", "the constant company llc", "hetzner online gmbh"]) {
  assert.equal(isDatacenterIsp(cdn), true, `expected datacenter filter for ${cdn}`);
}
assert.notEqual(normalizeIspKey("Tose'h Fanavari Ertebabat Pasargad Arian Co. PJS"), "fanava");
assert.equal(normalizeIspKey("Fanava Group"), "fanava");
assert.equal(normalizeIspKey("Iran Cell Service and Communication Company"), "irancell");

const prettySummary = summarise(cleanPayload({
  ...sample,
  extra: {
    ok: 1,
    fail: 2,
    kept: true,
    scope: { loc: 46, tests: 48 },
    quality: { mbps: 6.53, ttfb_ms: 515.4 },
    qc_err: { dns: 1, ssl: 1, speed_low: 2 },
  },
}));
assert.ok(!prettySummary.includes("[object Object]"), prettySummary);
assert.ok(prettySummary.includes("scope: 46 loc / 48 tests"), prettySummary);
assert.ok(prettySummary.includes("quality: 6.53 Mbps / 515 ms"), prettySummary);
assert.ok(prettySummary.includes("qc_err: dns=1, ssl=1, speed_low=2"), prettySummary);

console.log("selftest ok");
console.log(summary);
