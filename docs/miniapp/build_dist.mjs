#!/usr/bin/env node
// Assemble a self-contained static bundle for Cloudflare Pages (zero .ir domain link).
// Usage:
//   node docs/miniapp/build_dist.mjs
//   node docs/miniapp/build_dist.mjs --offline
//   node docs/miniapp/build_dist.mjs dist/miniapp

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..", "..");
const DEFAULT_OUT = path.join(REPO_ROOT, "dist", "miniapp");
const LIVE_ADVISORY_URL = "https://tunnelscout-telemetry.aleoh1381.workers.dev/advisory";

const MINIAPP_FILES = ["index.html", "styles.css", "app.mjs", "advisory_core.mjs"];
const FONT_FILES = ["Vazirmatn-Regular.ttf", "Vazirmatn-Medium.ttf", "Vazirmatn-Bold.ttf"];
const ICON_FILE = "logo_68.png";
const FALLBACK_EMPTY = JSON.stringify({ ok: true, generated_at: "", isps: {} });

const HEADERS_CONTENT = `/*
  X-Content-Type-Options: nosniff
  Referrer-Policy: no-referrer
  Permissions-Policy: geolocation=(), camera=(), microphone=()

/assets/*
  Cache-Control: public, max-age=604800, immutable

/advisory-fallback.json
  Cache-Control: public, max-age=300
`;

async function fetchFallbackJson(timeoutMs = 6000) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const resp = await fetch(LIVE_ADVISORY_URL, {
      method: "GET",
      signal: ctrl.signal,
      headers: { Accept: "application/json" },
    });
    if (!resp.ok) return FALLBACK_EMPTY;
    const text = await resp.text();
    const parsed = JSON.parse(text);
    if (parsed && parsed.ok === true && parsed.isps && typeof parsed.isps === "object") {
      return text;
    }
    return FALLBACK_EMPTY;
  } catch {
    return FALLBACK_EMPTY;
  } finally {
    clearTimeout(timer);
  }
}

export async function buildDist(outDir = DEFAULT_OUT, { offline = false } = {}) {
  const target = path.resolve(outDir);
  const assetsDir = path.join(target, "assets");
  fs.rmSync(target, { recursive: true, force: true });
  fs.mkdirSync(assetsDir, { recursive: true });

  for (const name of MINIAPP_FILES) {
    fs.copyFileSync(path.join(__dirname, name), path.join(target, name));
  }
  for (const font of FONT_FILES) {
    fs.copyFileSync(path.join(REPO_ROOT, "assets", "fonts", font), path.join(assetsDir, font));
  }
  fs.copyFileSync(path.join(REPO_ROOT, "assets", "icons", ICON_FILE), path.join(assetsDir, ICON_FILE));

  const fallback = offline ? FALLBACK_EMPTY : await fetchFallbackJson();
  fs.writeFileSync(path.join(target, "advisory-fallback.json"), `${fallback}\n`, "utf8");
  fs.writeFileSync(path.join(target, "_headers"), HEADERS_CONTENT, "utf8");
  return target;
}

const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  const args = process.argv.slice(2);
  const offline = args.includes("--offline");
  const customOut = args.find((a) => !a.startsWith("--"));
  const built = await buildDist(customOut || DEFAULT_OUT, { offline });
  console.log(`Built Cloudflare Pages Mini-App bundle at ${built}`);
}
