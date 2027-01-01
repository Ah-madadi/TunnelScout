// Pure advisory parsing, ISP normalization, window selection, deep-link parsing, and i18n
// for the TunnelScout Telegram Mini-App. Zero DOM dependencies so Node selftest can import it directly.

export const ADVISORY_LIVE_URL = "https://tunnelscout-telemetry.aleoh1381.workers.dev/advisory";
export const ADVISORY_FALLBACK_URL = "./advisory-fallback.json";
export const RELEASES_PAGE_URL = "https://github.com/Ah-madadi/TunnelScout/releases/latest";
export const REPO_URL = "https://github.com/Ah-madadi/TunnelScout";

export const ALLOWED_PROTOS = new Set(["wireguard", "ikev2", "udp", "tcp", "stealth", "wstunnel"]);

export const PROTO_LABELS = {
  wireguard: "WireGuard",
  ikev2: "IKEv2",
  udp: "UDP",
  tcp: "TCP",
  stealth: "Stealth",
  wstunnel: "WStunnel",
};

// Keep exact alias/datacenter parity with tools/telemetry_worker/worker.mjs.
export const ISP_CATALOG = [
  {
    key: "mci",
    aliases: ["mci", "mobile communication company of iran", "mobile telecommunication company of iran", "hamrah e aval", "hamrah aval"],
    labels: { fa: "همراه اول (MCI)", en: "MCI (Hamrah Aval)", ru: "MCI (Hamrah Aval)" },
  },
  {
    key: "irancell",
    aliases: ["irancell", "mtn irancell", "iran cell"],
    labels: { fa: "ایرانسل (Irancell)", en: "MTN Irancell", ru: "MTN Irancell" },
  },
  {
    key: "mokhaberat",
    aliases: ["iran telecommunication company", "telecommunication company of iran", "tci", "mokhaberat"],
    labels: { fa: "مخابرات ایران (TCI)", en: "TCI (Mokhaberat)", ru: "TCI (Mokhaberat)" },
  },
  {
    key: "rightel",
    aliases: ["rightel", "righ tel"],
    labels: { fa: "رایتل (Rightel)", en: "Rightel", ru: "Rightel" },
  },
  {
    key: "shatel",
    aliases: ["shatel", "aria shatel"],
    labels: { fa: "شاتل (Shatel)", en: "Shatel", ru: "Shatel" },
  },
  {
    key: "shatel_mobile",
    aliases: ["shatel mobile"],
    labels: { fa: "شاتل موبایل (Shatel Mobile)", en: "Shatel Mobile", ru: "Shatel Mobile" },
  },
  {
    key: "asiatech",
    aliases: ["asiatech", "asia tech"],
    labels: { fa: "آسیاتک (Asiatech)", en: "Asiatech", ru: "Asiatech" },
  },
  {
    key: "hiweb",
    aliases: ["hiweb", "hi web"],
    labels: { fa: "های‌وب (HiWeb)", en: "HiWeb", ru: "HiWeb" },
  },
  {
    key: "mobinnet",
    aliases: ["mobinnet", "mobin net"],
    labels: { fa: "مبین‌نت (MobinNet)", en: "MobinNet", ru: "MobinNet" },
  },
  {
    key: "pishgaman",
    aliases: ["pishgaman"],
    labels: { fa: "پیشگامان (Pishgaman)", en: "Pishgaman", ru: "Pishgaman" },
  },
  {
    key: "parsonline",
    aliases: ["pars online", "parsonline"],
    labels: { fa: "پارس‌آنلاین (ParsOnline)", en: "ParsOnline", ru: "ParsOnline" },
  },
  {
    key: "ziatel",
    aliases: ["ziatel", "zitel", "zia tel"],
    labels: { fa: "زی‌تل (Zitel)", en: "Zitel", ru: "Zitel" },
  },
  {
    key: "respina",
    aliases: ["respina"],
    labels: { fa: "رسپینا (Respina)", en: "Respina", ru: "Respina" },
  },
  {
    key: "fanava",
    aliases: ["fanava"],
    labels: { fa: "فن‌آوا (Fanava)", en: "Fanava", ru: "Fanava" },
  },
  {
    key: "afranet",
    aliases: ["afranet"],
    labels: { fa: "افرانت (Afranet)", en: "Afranet", ru: "Afranet" },
  },
];

// Match worker.mjs evaluation order: check "shatel_mobile" before "shatel".
const ISP_ALIAS_ORDER = [
  "shatel_mobile",
  "irancell",
  "mci",
  "rightel",
  "shatel",
  "mokhaberat",
  "asiatech",
  "parsonline",
  "hiweb",
  "mobinnet",
  "ziatel",
  "pishgaman",
  "respina",
  "fanava",
  "afranet",
];

const ISP_BY_KEY = new Map(ISP_CATALOG.map((item, idx) => [item.key, { ...item, order: idx }]));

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

export const I18N = {
  fa: {
    dir: "rtl",
    subtitle: "پیشنهاد جامعهٔ کاربران برای اپراتور",
    statusLive: "زنده",
    statusFallback: "کش کمکی",
    statusCached: "آفلاین",
    statusLoading: "در حال بارگذاری",
    searchPlaceholder: "جستجوی اپراتور…",
    detectIsp: "تشخیص اپراتور من",
    detecting: "در حال تشخیص…",
    detectVpnWarn: "VPN روشن است؛ برای تشخیص اپراتور واقعی ابتدا VPN را موقتاً قطع کنید.",
    detectMatched: "اپراتور شما تشخیص داده شد: {isp}",
    detectNoData: "اپراتور «{isp}» تشخیص داده شد، اما هنوز نمونهٔ کافی برای نمایش ندارد.",
    detectFailed: "تشخیص خودکار اپراتور ممکن نشد.",
    win48h: "۴۸ ساعت",
    win7d: "۷ روز",
    serversTitle: "سرورهای برتر متصل‌شده",
    serversBadge: "{n} سرور",
    serversPending: "به‌محض ثبت تست‌های جدید روی این اپراتور، سرورهای برتر اینجا نمایش داده می‌شوند.",
    pingMs: "{n} ms",
    connsLabel: "{ok} اتصال",
    clientsLabel: "{n} کاربر",
    shareServersHeader: "سرورهای برتر:",
    updatedAt: "به‌روزرسانی: {time}",
    updatedUnknown: "زمان به‌روزرسانی نامشخص",
    fallbackWin48To7: "دادهٔ کافی در ۴۸ ساعت اخیر نبود؛ نتایج ۷ روز اخیر نمایش داده شده است.",
    fallbackWin7To48: "نتایج ۴۸ ساعت اخیر نمایش داده شده است.",
    routeCount: "{n} ترکیب برتر",
    metricRate: "موفقیت",
    metricSamples: "تست موفق",
    metricScore: "امتیاز اطمینان",
    copyBtn: "کپی",
    copiedBtn: "کپی شد",
    copySummaryBtn: "کپی خلاصهٔ بهترین پروتکل‌ها",
    summaryCopied: "خلاصهٔ پروتکل‌ها کپی شد",
    copyRouteToast: "کپی شد: {route}",
    emptyTitle: "هنوز داده‌ای ثبت نشده است",
    emptyBody: "برای نمایش هر پروتکل حداقل ۲ کاربر مجزا و ۵ تلاش در بازهٔ اخیر لازم است.",
    errorTitle: "دریافت اطلاعات ممکن نشد",
    errorBody: "دسترسی به سرور وضعیت و کش کمکی برقرار نشد. دوباره تلاش کنید.",
    retryBtn: "تلاش دوباره",
    refreshLabel: "تازه‌سازی",
    themeLight: "تم روشن",
    themeDark: "تم مخملی",
    privacyNote: "کاملاً ناشناس · حداقل ۲ کاربر و ۵ تست برای هر ترکیب · بدون IP یا نام سرور",
    desktopCta: "دانلود نسخهٔ دسکتاپ TunnelScout",
    shareHeader: "بهترین پروتکل‌های Windscribe برای {isp} ({win})",
    shareUpdated: "به‌روزرسانی: {time}",
    shareEmpty: "هنوز ترکیب فعالی در این بازه ثبت نشده است.",
    justNow: "همین الان",
    minsAgo: "{n} دقیقه پیش",
    hoursAgo: "{n} ساعت پیش",
    daysAgo: "{n} روز پیش",
    noSearchMatch: "اپراتوری با این عبارت پیدا نشد.",
  },
  en: {
    dir: "ltr",
    subtitle: "Community ISP protocol:port advisory",
    statusLive: "Live",
    statusFallback: "Fallback",
    statusCached: "Cached",
    statusLoading: "Loading",
    searchPlaceholder: "Search carrier…",
    detectIsp: "Detect my ISP",
    detecting: "Detecting…",
    detectVpnWarn: "VPN appears active — disconnect briefly to detect your real carrier.",
    detectMatched: "Detected your carrier: {isp}",
    detectNoData: "Detected {isp}, but it doesn't have enough community samples yet.",
    detectFailed: "Could not detect your ISP automatically.",
    win48h: "48h",
    win7d: "7d",
    serversTitle: "Top Connected Servers",
    serversBadge: "{n} servers",
    serversPending: "Top servers will appear here as new runs are recorded on this carrier.",
    pingMs: "{n} ms",
    connsLabel: "{ok} ok",
    clientsLabel: "{n} users",
    clientsLabelOne: "{n} user",
    shareServersHeader: "Top servers:",
    updatedAt: "Updated: {time}",
    updatedUnknown: "Update time unavailable",
    fallbackWin48To7: "No quorum in the last 48 hours; showing 7-day rankings instead.",
    fallbackWin7To48: "Showing 48-hour rankings.",
    routeCount: "{n} ranked routes",
    metricRate: "Success",
    metricSamples: "Passed / Tried",
    metricScore: "Confidence",
    copyBtn: "Copy",
    copiedBtn: "Copied",
    copySummaryBtn: "Copy Top Summary",
    summaryCopied: "Top protocol summary copied",
    copyRouteToast: "Copied: {route}",
    emptyTitle: "No advisory data yet",
    emptyBody: "Each proto:port needs at least 2 distinct clients and 5 attempts in the active window.",
    errorTitle: "Could not load advisory",
    errorBody: "Neither the live endpoint nor fallback snapshot could be reached. Please retry.",
    retryBtn: "Retry",
    refreshLabel: "Refresh",
    themeLight: "Light theme",
    themeDark: "Velvet theme",
    privacyNote: "Anonymous aggregate · ≥2 clients & ≥5 tries per route · zero IPs or server names",
    desktopCta: "Download TunnelScout Desktop",
    shareHeader: "Top Windscribe protocols for {isp} ({win})",
    shareUpdated: "Updated: {time}",
    shareEmpty: "No ranked routes in this window yet.",
    justNow: "just now",
    minsAgo: "{n}m ago",
    hoursAgo: "{n}h ago",
    daysAgo: "{n}d ago",
    noSearchMatch: "No carriers match your search.",
  },
  ru: {
    dir: "ltr",
    subtitle: "Рекомендации сообщества по операторам",
    statusLive: "Онлайн",
    statusFallback: "Резерв",
    statusCached: "Кэш",
    statusLoading: "Загрузка",
    searchPlaceholder: "Поиск оператора…",
    detectIsp: "Определить оператор",
    detecting: "Определяем…",
    detectVpnWarn: "Похоже, VPN включён — отключите его на минуту, чтобы определить реального провайдера.",
    detectMatched: "Определён оператор: {isp}",
    detectNoData: "Определён {isp}, но пока недостаточно анонимных замеров.",
    detectFailed: "Не удалось определить оператора автоматически.",
    win48h: "48 ч",
    win7d: "7 дн",
    serversTitle: "Лучшие подключённые серверы",
    serversBadge: "{n} серверов",
    serversPending: "Лучшие серверы появятся по мере новых тестов на этом операторе.",
    pingMs: "{n} ms",
    connsLabel: "{ok} усп.",
    clientsLabel: "{n} польз.",
    shareServersHeader: "Лучшие серверы:",
    updatedAt: "Обновлено: {time}",
    updatedUnknown: "Время обновления неизвестно",
    fallbackWin48To7: "За последние 48 ч недостаточно данных; показаны результаты за 7 дней.",
    fallbackWin7To48: "Показаны результаты за 48 ч.",
    routeCount: "{n} лучших связок",
    metricRate: "Успех",
    metricSamples: "Успешно / всего",
    metricScore: "Надёжность",
    copyBtn: "Копия",
    copiedBtn: "Готово",
    copySummaryBtn: "Скопировать сводку",
    summaryCopied: "Сводка протоколов скопирована",
    copyRouteToast: "Скопировано: {route}",
    emptyTitle: "Данных пока нет",
    emptyBody: "Для публикации связки нужно минимум 2 разных клиента и 5 попыток.",
    errorTitle: "Не удалось загрузить данные",
    errorBody: "Ни живой эндпоинт, ни резервный снимок недоступны. Повторите попытку.",
    retryBtn: "Повторить",
    refreshLabel: "Обновить",
    themeLight: "Светлая тема",
    themeDark: "Тёмная тема",
    privacyNote: "Анонимно · ≥2 клиентов и ≥5 попыток · без IP и имён серверов",
    desktopCta: "Скачать TunnelScout для ПК",
    shareHeader: "Лучшие протоколы Windscribe для {isp} ({win})",
    shareUpdated: "Обновлено: {time}",
    shareEmpty: "В этом окне пока нет данных.",
    justNow: "только что",
    minsAgo: "{n} мин назад",
    hoursAgo: "{n} ч назад",
    daysAgo: "{n} дн назад",
    noSearchMatch: "Операторы не найдены.",
  },
};

export function tr(lang, key, vars = {}) {
  const dict = I18N[lang] || I18N.fa;
  let text = dict[key] ?? I18N.en[key] ?? key;
  for (const [k, v] of Object.entries(vars)) {
    text = text.replaceAll(`{${k}}`, String(v));
  }
  return text;
}

export function normalizeIspKey(rawIsp) {
  const cleaned = String(rawIsp ?? "")
    .replace(/\bAS\d+\b/gi, "")
    .toLowerCase()
    .replace(/[^a-z0-9\s]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (!cleaned) return "";
  const padded = ` ${cleaned} `;
  for (const canonical of ISP_ALIAS_ORDER) {
    const entry = ISP_BY_KEY.get(canonical);
    if (!entry) continue;
    if (cleaned === canonical || entry.aliases.some((a) => padded.includes(` ${a} `))) {
      return canonical;
    }
  }
  return cleaned.slice(0, 64);
}

export function isDatacenterIsp(ispKey) {
  const key = String(ispKey || "").trim().toLowerCase();
  if (!key || ISP_BY_KEY.has(key)) return false;
  return VPN_DATACENTER_PATTERNS.some((pat) => key.includes(pat));
}

export function resolveIspLabel(ispKey, fallbackDisplayName = "", lang = "fa") {
  const entry = ISP_BY_KEY.get(ispKey);
  if (entry) {
    return entry.labels[lang] || entry.labels.en || entry.labels.fa;
  }
  const cleanFallback = String(fallbackDisplayName || "").trim();
  return cleanFallback || String(ispKey || "");
}

function clampUnit(value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return 0;
  return Math.max(0, Math.min(1, n));
}

function nonNegInt(value) {
  const n = Number(value);
  if (!Number.isFinite(n) || n <= 0) return 0;
  return Math.round(n);
}

function sanitizeRows(rows) {
  if (!Array.isArray(rows)) return [];
  const out = [];
  for (const row of rows) {
    if (!row || typeof row !== "object") continue;
    const proto = String(row.proto || "").trim().toLowerCase();
    const port = Number(row.port);
    if (!ALLOWED_PROTOS.has(proto) || !Number.isInteger(port) || port < 1 || port > 65535) continue;
    const tried = nonNegInt(row.tried);
    if (tried <= 0) continue;
    const ok = Math.min(tried, nonNegInt(row.ok));
    const rate = row.rate !== undefined ? clampUnit(row.rate) : ok / tried;
    const score = clampUnit(row.score);
    out.push({
      proto,
      port,
      route: `${proto}:${port}`,
      tried,
      ok,
      rate: Math.round(rate * 1000) / 1000,
      score: Math.round(score * 1000) / 1000,
    });
  }
  out.sort((a, b) => b.score - a.score || b.tried - a.tried || a.proto.localeCompare(b.proto) || a.port - b.port);
  return out.slice(0, 16);
}

export function serverSearchCopyText(serverLabel) {
  const clean = String(serverLabel || "").replace(/\s*[\u2013\u2014]\s*/g, " - ").replace(/\s+/g, " ").trim();
  if (!clean) return "";
  const idx = clean.indexOf(" - ");
  if (idx >= 0) {
    const node = clean.slice(idx + 3).trim();
    if (node) return node;
  }
  return clean;
}

export function formatClientsLabel(lang, count) {
  const n = Math.max(1, Math.round(Number(count) || 1));
  if (n === 1 && I18N[lang]?.clientsLabelOne) {
    return tr(lang, "clientsLabelOne", { n });
  }
  return tr(lang, "clientsLabel", { n });
}

function sanitizeServerRows(rows) {
  if (!Array.isArray(rows)) return [];
  const out = [];
  for (const row of rows) {
    if (!row || typeof row !== "object") continue;
    const server = String(row.server || "")
      .replace(/[\u0000-\u001f\u007f]+/g, " ")
      .replace(/\s*[\u2013\u2014]\s*/g, " - ")
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, 56);
    if (!server || /\b\d{1,3}(?:\.\d{1,3}){3}\b/.test(server) || /<user>|<home>/i.test(server)) continue;
    if (!/^[A-Za-z0-9][A-Za-z0-9 .,'&-]{1,55}$/.test(server)) continue;
    const country = String(row.country || "").replace(/[\u0000-\u001f\u007f]+/g, " ").trim().slice(0, 40);
    const proto = String(row.proto || "").trim().toLowerCase();
    const port = Number(row.port);
    if (!ALLOWED_PROTOS.has(proto) || !Number.isInteger(port) || port < 1 || port > 65535) continue;
    const ok = nonNegInt(row.ok);
    if (ok <= 0) continue;
    const clients = Math.max(1, nonNegInt(row.clients));
    const avgPing = nonNegInt(row.avg_ping);
    out.push({
      server,
      country,
      proto,
      port,
      route: `${proto}:${port}`,
      ok,
      clients,
      avgPing,
    });
  }
  const serverRankScore = (s) => (s.avgPing > 0 ? s.avgPing : 600) - (Math.min(s.ok, 5) - 1) * 25;
  out.sort(
    (a, b) =>
      b.clients - a.clients ||
      serverRankScore(a) - serverRankScore(b) ||
      b.ok - a.ok ||
      a.server.localeCompare(b.server),
  );
  return out.slice(0, 8);
}

export function parseAdvisorySnapshot(payload) {
  const isps = new Map();
  if (!payload || typeof payload !== "object" || payload.ok !== true || !payload.isps || typeof payload.isps !== "object") {
    return { generatedAt: "", telegramVerified: false, isps, orderedKeys: [] };
  }

  for (const [rawKey, entry] of Object.entries(payload.isps)) {
    if (!entry || typeof entry !== "object") continue;
    const key = normalizeIspKey(rawKey);
    if (!key || isDatacenterIsp(key)) continue;
    const w48h = sanitizeRows(entry.w48h);
    const w7d = sanitizeRows(entry.w7d);
    const s48h = sanitizeServerRows(entry.s48h);
    const s7d = sanitizeServerRows(entry.s7d);
    if (!w48h.length && !w7d.length) continue;
    const displayName = String(entry.display_name || key).replace(/[\u0000-\u001f\u007f]+/g, " ").trim().slice(0, 80);
    const country = String(entry.country || "").replace(/[\u0000-\u001f\u007f]+/g, " ").trim().slice(0, 60);
    const totalTried = w48h.reduce((s, r) => s + r.tried, 0) + w7d.reduce((s, r) => s + r.tried, 0);
    isps.set(key, { key, displayName, country, w48h, w7d, s48h, s7d, totalTried });
  }

  const orderedKeys = [...isps.keys()].sort((a, b) => {
    const ea = ISP_BY_KEY.get(a);
    const eb = ISP_BY_KEY.get(b);
    if (ea && eb) return ea.order - eb.order;
    if (ea) return -1;
    if (eb) return 1;
    return (isps.get(b)?.totalTried || 0) - (isps.get(a)?.totalTried || 0) || a.localeCompare(b);
  });

  const generatedAt = typeof payload.generated_at === "string" ? payload.generated_at.trim() : "";
  return { generatedAt, telegramVerified: payload.telegram_verified === true, isps, orderedKeys };
}

export function selectWindowRoutes(ispEntry, preferredWindow = "48h") {
  const requestedWindow = preferredWindow === "7d" ? "7d" : "48h";
  if (!ispEntry || typeof ispEntry !== "object") {
    return { requestedWindow, activeWindow: requestedWindow, fellBack: false, routes: [] };
  }
  const w48h = Array.isArray(ispEntry.w48h) ? ispEntry.w48h : [];
  const w7d = Array.isArray(ispEntry.w7d) ? ispEntry.w7d : [];
  const primary = requestedWindow === "48h" ? w48h : w7d;
  const fallback = requestedWindow === "48h" ? w7d : w48h;
  if (primary.length > 0) {
    return { requestedWindow, activeWindow: requestedWindow, fellBack: false, routes: primary };
  }
  if (fallback.length > 0) {
    return {
      requestedWindow,
      activeWindow: requestedWindow === "48h" ? "7d" : "48h",
      fellBack: true,
      routes: fallback,
    };
  }
  return { requestedWindow, activeWindow: requestedWindow, fellBack: false, routes: [] };
}

export function selectWindowServers(ispEntry, preferredWindow = "48h") {
  const requestedWindow = preferredWindow === "7d" ? "7d" : "48h";
  if (!ispEntry || typeof ispEntry !== "object") {
    return { requestedWindow, activeWindow: requestedWindow, fellBack: false, servers: [] };
  }
  const s48h = Array.isArray(ispEntry.s48h) ? ispEntry.s48h : [];
  const s7d = Array.isArray(ispEntry.s7d) ? ispEntry.s7d : [];
  const primary = requestedWindow === "48h" ? s48h : s7d;
  const fallback = requestedWindow === "48h" ? s7d : s48h;
  if (primary.length > 0) {
    return { requestedWindow, activeWindow: requestedWindow, fellBack: false, servers: primary };
  }
  if (fallback.length > 0) {
    return {
      requestedWindow,
      activeWindow: requestedWindow === "48h" ? "7d" : "48h",
      fellBack: true,
      servers: fallback,
    };
  }
  return { requestedWindow, activeWindow: requestedWindow, fellBack: false, servers: [] };
}

function parseStartToken(rawToken) {
  let token = String(rawToken || "").trim().toLowerCase();
  if (!token) return { ispKey: "", win: "" };
  let win = "";
  const suffixMatch = token.match(/^(.*?)[_-](48h|7d)$/);
  if (suffixMatch) {
    token = suffixMatch[1];
    win = suffixMatch[2];
  }
  const ispKey = normalizeIspKey(token.replace(/[_-]+/g, " "));
  return { ispKey, win };
}

export function parseLaunchParams({ startParam = "", search = "", navLang = "" } = {}) {
  const params = new URLSearchParams(search || "");
  const startRaw = startParam || params.get("tgWebAppStartParam") || params.get("startapp") || "";
  const fromStart = parseStartToken(startRaw);

  const queryIsp = params.get("isp") ? normalizeIspKey(params.get("isp")) : "";
  const queryWinRaw = String(params.get("window") || "").trim().toLowerCase();
  const queryWin = queryWinRaw === "48h" || queryWinRaw === "7d" ? queryWinRaw : "";

  const queryLangRaw = String(params.get("lang") || "").trim().toLowerCase();
  let lang = "";
  if (queryLangRaw === "fa" || queryLangRaw === "en" || queryLangRaw === "ru") {
    lang = queryLangRaw;
  } else {
    const nl = String(navLang || "").trim().toLowerCase();
    if (nl.startsWith("fa")) lang = "fa";
    else if (nl.startsWith("ru")) lang = "ru";
    else if (nl.startsWith("en")) lang = "en";
    else lang = "fa";
  }

  const queryThemeRaw = String(params.get("theme") || "").trim().toLowerCase();
  const theme = queryThemeRaw === "light" || queryThemeRaw === "velvet" ? queryThemeRaw : "";

  return {
    ispKey: queryIsp || fromStart.ispKey || "",
    window: queryWin || fromStart.win || "48h",
    lang,
    theme,
  };
}

export function formatRelativeTime(isoString, lang = "fa", nowMs = Date.now()) {
  const ts = Date.parse(isoString || "");
  if (!Number.isFinite(ts)) return tr(lang, "updatedUnknown");
  const diffSec = Math.max(0, Math.floor((nowMs - ts) / 1000));
  if (diffSec < 60) return tr(lang, "justNow");
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return tr(lang, "minsAgo", { n: diffMin });
  const diffHours = Math.floor(diffMin / 60);
  if (diffHours < 48) return tr(lang, "hoursAgo", { n: diffHours });
  return tr(lang, "daysAgo", { n: Math.floor(diffHours / 24) });
}

export function formatShareSummary(
  ispEntry,
  ispKey,
  activeWindow,
  routes,
  lang = "fa",
  generatedAt = "",
  nowMs = Date.now(),
  servers = [],
) {
  const ispLabel = resolveIspLabel(ispKey, ispEntry?.displayName, lang);
  const winLabel = tr(lang, activeWindow === "7d" ? "win7d" : "win48h");
  const lines = [tr(lang, "shareHeader", { isp: ispLabel, win: winLabel })];
  const top = Array.isArray(routes) ? routes.slice(0, 4) : [];
  if (!top.length) {
    lines.push(tr(lang, "shareEmpty"));
  } else {
    top.forEach((r, idx) => {
      const pct = Math.round(r.rate * 100);
      lines.push(`${idx + 1}. ${r.route} — ${pct}% (${r.ok}/${r.tried})`);
    });
  }
  const topServers = Array.isArray(servers) ? servers.slice(0, 3) : [];
  if (topServers.length) {
    lines.push("", tr(lang, "shareServersHeader"));
    for (const sv of topServers) {
      const pingPart = sv.avgPing ? ` (${sv.avgPing} ms)` : "";
      const label = sv.country ? `${sv.country} · ${sv.server}` : sv.server;
      lines.push(`• ${label} · ${sv.route}${pingPart}`);
    }
  }
  if (generatedAt) {
    lines.push(tr(lang, "shareUpdated", { time: formatRelativeTime(generatedAt, lang, nowMs) }));
  }
  lines.push(REPO_URL);
  return lines.join("\n");
}
