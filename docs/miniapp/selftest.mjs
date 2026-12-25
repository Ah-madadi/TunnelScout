// Node.js selftest for TunnelScout Telegram Mini-App (no browser or network required).
//   node docs/miniapp/selftest.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { buildDist } from "./build_dist.mjs";

import {
  formatClientsLabel,
  formatShareSummary,
  isDatacenterIsp as appIsDc,
  normalizeIspKey as appNormalize,
  parseAdvisorySnapshot,
  parseLaunchParams,
  resolveIspLabel,
  selectWindowRoutes,
  selectWindowServers,
  serverSearchCopyText,
} from "./advisory_core.mjs";
import {
  isDatacenterIsp as workerIsDc,
  normalizeIspKey as workerNormalize,
} from "../../tools/telemetry_worker/worker.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

// 1. 100% parity with Cloudflare Worker ISP normalization & VPN datacenter filtering
const ispSamples = [
  "AS197207 Mobile Communication Company of Iran",
  "Hamrah Aval",
  "AS44244 MTN Irancell",
  "Iran Telecommunication Company PJS",
  "Shatel Mobile",
  "Aria Shatel",
  "Rightel",
  "Asiatech",
  "Pars Online",
  "HiWeb",
  "MobinNet",
  "Zitel",
  "Pishgaman",
  "Respina",
  "Fanava",
  "Afranet",
  "Datacamp Limited",
  "Tzulo, Inc.",
  "M247 Europe SRL",
  "Vultr Holdings",
  "Hetzner Online GmbH",
];

for (const sample of ispSamples) {
  const wk = workerNormalize(sample);
  const ak = appNormalize(sample);
  assert.equal(ak, wk, `normalizeIspKey parity mismatch for "${sample}"`);
  assert.equal(appIsDc(ak), workerIsDc(wk), `isDatacenterIsp parity mismatch for "${sample}"`);
}
assert.equal(appIsDc("datacamp limited"), true);
assert.equal(appIsDc("tzulo inc"), true);
assert.equal(appIsDc("mci"), false);

// 2. Snapshot parsing, sanitization & datacenter exclusion
const rawSnapshot = {
  ok: true,
  generated_at: "2026-12-25T02:09:51.337Z",
  isps: {
    mci: {
      display_name: "MCI",
      country: "Iran",
      w48h: [],
      w7d: [
        { proto: "stealth", port: 443, tried: 12, ok: 10, rate: 0.833, score: 0.61 },
        { proto: "Berlin", port: 443, tried: 99, ok: 99, rate: 1, score: 1 },
        { proto: "tcp", port: 99999, tried: 10, ok: 10, rate: 1, score: 1 },
        { proto: "udp", port: 53, tried: 6, ok: 9, rate: 1.5, score: 2.0 },
      ],
    },
    mokhaberat: {
      display_name: "Iran Telecommunication Company",
      country: "Iran",
      w48h: [{ proto: "wireguard", port: 443, tried: 8, ok: 7, rate: 0.875, score: 0.58 }],
      w7d: [{ proto: "wstunnel", port: 443, tried: 10, ok: 8, rate: 0.8, score: 0.55 }],
    },
    "datacamp limited": {
      display_name: "Datacamp Limited",
      country: "Germany",
      w48h: [{ proto: "wireguard", port: 443, tried: 20, ok: 20, rate: 1, score: 0.9 }],
      w7d: [],
    },
    empty_isp: {
      display_name: "Empty",
      country: "Iran",
      w48h: [],
      w7d: [],
    },
  },
};

const parsed = parseAdvisorySnapshot(rawSnapshot);
assert.deepEqual(parsed.orderedKeys, ["mci", "mokhaberat"]);
assert.equal(parsed.isps.has("datacamp limited"), false, "datacenter ISP excluded");
assert.equal(parsed.isps.has("empty_isp"), false, "empty ISP excluded");
assert.equal(parsed.isps.get("mci").w7d.length, 2, "only valid proto:port rows survive");
const udpRow = parsed.isps.get("mci").w7d.find((r) => r.route === "udp:53");
assert.equal(udpRow.ok, 6, "ok clamped to tried");
assert.equal(udpRow.rate, 1, "rate clamped to <= 1");
assert.equal(udpRow.score, 1, "score clamped to <= 1");

// 3. Smart window fallback (48h empty -> 7d)
const mciWin = selectWindowRoutes(parsed.isps.get("mci"), "48h");
assert.equal(mciWin.requestedWindow, "48h");
assert.equal(mciWin.activeWindow, "7d");
assert.equal(mciWin.fellBack, true);
assert.equal(mciWin.routes.length, 2);

const mokhWin = selectWindowRoutes(parsed.isps.get("mokhaberat"), "48h");
assert.equal(mokhWin.activeWindow, "48h");
assert.equal(mokhWin.fellBack, false);
assert.equal(mokhWin.routes[0].route, "wireguard:443");

// 4. Deep-link / launch parameter parsing
assert.deepEqual(parseLaunchParams({ startParam: "mci_7d", navLang: "fa-IR" }), {
  ispKey: "mci",
  window: "7d",
  lang: "fa",
  theme: "",
});
assert.deepEqual(parseLaunchParams({ startParam: "shatel_mobile_48h", navLang: "en-US" }), {
  ispKey: "shatel_mobile",
  window: "48h",
  lang: "en",
  theme: "",
});
assert.deepEqual(parseLaunchParams({ search: "?isp=mokhaberat&window=7d&lang=ru&theme=light" }), {
  ispKey: "mokhaberat",
  window: "7d",
  lang: "ru",
  theme: "light",
});
assert.equal(resolveIspLabel("mci", "MCI", "fa"), "همراه اول (MCI)");

// 5. Share summary formatting in all 3 languages (including optional top servers)
for (const lang of ["fa", "en", "ru"]) {
  const txt = formatShareSummary(
    parsed.isps.get("mci"),
    "mci",
    "7d",
    mciWin.routes,
    lang,
    rawSnapshot.generated_at,
    Date.parse("2026-12-25T02:29:51.337Z"),
    [{ server: "Boston - Harvard", country: "US East", route: "ikev2:500", avgPing: 112 }],
  );
  assert.ok(txt.includes("stealth:443"), `${lang} summary includes top route`);
  assert.ok(txt.includes("US East · Boston - Harvard"), `${lang} summary includes country and top server`);
  assert.ok(txt.includes("https://github.com/Ah-madadi/TunnelScout"), `${lang} summary includes repo URL`);
}

// 5b. Telegram-verified top servers parsing & window fallback
const tgSnap = parseAdvisorySnapshot({
  ok: true,
  telegram_verified: true,
  generated_at: "2026-12-25T02:09:51.337Z",
  isps: {
    mci: {
      display_name: "MCI",
      country: "Iran",
      w48h: [],
      w7d: [{ proto: "ikev2", port: 500, tried: 10, ok: 8, rate: 0.8, score: 0.5 }],
      s48h: [],
      s7d: [
        { server: "Boston - Harvard", country: "United States", proto: "ikev2", port: 500, ok: 5, clients: 2, avg_ping: 112 },
        { server: "1.2.3.4", country: "Germany", proto: "tcp", port: 443, ok: 99, clients: 9, avg_ping: 50 },
      ],
    },
  },
});
assert.equal(tgSnap.telegramVerified, true);
const mciSrv = selectWindowServers(tgSnap.isps.get("mci"), "48h");
assert.equal(mciSrv.activeWindow, "7d");
assert.equal(mciSrv.fellBack, true);
assert.equal(mciSrv.servers.length, 1, "raw IP server label rejected");
assert.equal(mciSrv.servers[0].server, "Boston - Harvard");
assert.equal(mciSrv.servers[0].avgPing, 112);
assert.equal(serverSearchCopyText("Vienna - Couch of Freud"), "Couch of Freud");
assert.equal(serverSearchCopyText("Vienna — Hofburg"), "Hofburg");
assert.equal(serverSearchCopyText("Vienna"), "Vienna");
assert.equal(formatClientsLabel("en", 1), "1 user");
assert.equal(formatClientsLabel("en", 2), "2 users");
assert.equal(formatClientsLabel("fa", 1), "1 کاربر");

// Latency-adjusted ordering matches Worker (2 users first, then fast nodes over slow 547ms node)
const orderedSnap = parseAdvisorySnapshot({
  ok: true,
  telegram_verified: true,
  generated_at: "2026-12-25T15:00:00Z",
  isps: {
    mokhaberat: {
      display_name: "TCI",
      country: "Iran",
      w48h: [{ proto: "ikev2", port: 500, tried: 10, ok: 5, rate: 0.5, score: 0.3 }],
      w7d: [],
      s48h: [
        { server: "Vienna", country: "Austria", proto: "ikev2", port: 500, ok: 3, clients: 1, avg_ping: 547 },
        { server: "Tel Aviv", country: "Israel", proto: "wireguard", port: 80, ok: 2, clients: 1, avg_ping: 267 },
        { server: "Halifax", country: "Canada East", proto: "ikev2", port: 500, ok: 1, clients: 1, avg_ping: 245 },
        { server: "Frankfurt - Castle", country: "Germany", proto: "stealth", port: 443, ok: 2, clients: 2, avg_ping: 300 },
      ],
      s7d: [],
    },
  },
});
assert.deepEqual(
  orderedSnap.isps.get("mokhaberat").s48h.map((s) => s.server),
  ["Frankfurt - Castle", "Tel Aviv", "Halifax", "Vienna"],
);

// 6. Static security & mobile-viewport (#344) checks
const indexHtml = fs.readFileSync(path.join(__dirname, "index.html"), "utf8");
const appMjs = fs.readFileSync(path.join(__dirname, "app.mjs"), "utf8");
assert.ok(indexHtml.includes("interactive-widget=resizes-content"), "viewport must include #344 keyboard fix");
assert.ok(indexHtml.includes("Content-Security-Policy"), "CSP meta tag must be present");
assert.ok(indexHtml.includes("https://telegram.org/js/telegram-web-app.js"), "Telegram WebApp SDK included");
assert.equal(appMjs.includes(".innerHTML"), false, "app.mjs must never assign innerHTML");

// 7. Cloudflare Pages bundle builder smoke test
const tmpDist = fs.mkdtempSync(path.join(os.tmpdir(), "ts-miniapp-dist-"));
try {
  await buildDist(tmpDist, { offline: true });
  for (const rel of [
    "index.html",
    "styles.css",
    "app.mjs",
    "advisory_core.mjs",
    "advisory-fallback.json",
    "_headers",
    "assets/logo_68.png",
    "assets/Vazirmatn-Regular.ttf",
    "assets/Vazirmatn-Medium.ttf",
    "assets/Vazirmatn-Bold.ttf",
  ]) {
    assert.ok(fs.existsSync(path.join(tmpDist, rel)), `missing built asset: ${rel}`);
  }
} finally {
  fs.rmSync(tmpDist, { recursive: true, force: true });
}

console.log("miniapp selftest ok");
