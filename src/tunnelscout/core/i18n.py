"""Translations (English, Farsi, Russian) and bidi-safe helpers for TunnelScout v2.

Qt6 (HarfBuzz/DirectWrite/CoreText) performs native Arabic/Persian shaping and bidirectional
layout via QApplication.setLayoutDirection(Qt.RightToLeft), so the Tk visual-reordering hack
(`vis()`) is completely gone. Only Unicode Isolate marks (LRI/PDI) are used where a Latin token
such as `wireguard:443` or a server name appears inside a Persian sentence.
"""

from __future__ import annotations

import locale

LANGUAGES: dict[str, str] = {"en": "English", "fa": "فارسی", "ru": "Русский"}

LANG: str = "en"
RTL: bool = False

_LRI = "\u2066"
_PDI = "\u2069"


def set_language(lang: str) -> str:
    global LANG, RTL
    LANG = lang if lang in LANGUAGES else "en"
    RTL = LANG == "fa"
    return LANG


def detect_language() -> str:
    """Pick the UI language on first launch from Windows display language or system locale."""
    try:
        import ctypes

        primary = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
        return {0x29: "fa", 0x19: "ru"}.get(primary, "en")
    except Exception:
        pass
    try:
        code = (locale.getlocale()[0] or "").split("_")[0].lower()
    except Exception:
        return "en"
    return code if code in LANGUAGES else "en"


def ltr(value: object) -> str:
    """Wrap an inherently LTR identifier (e.g. `stealth:443`, IP, path) safely for RTL text."""
    text = str(value)
    if not text or not RTL:
        return text
    return f"{_LRI}{text}{_PDI}"


def t(key: str, **kw: object) -> str:
    entry = STRINGS[key]
    text = entry.get(LANG) or entry["en"]
    return text.format(**kw) if kw else text


def num(n: int) -> str:
    text = f"{n:,}"
    return text.replace(",", "\u00a0") if LANG == "ru" else text


def region_name(region: str) -> str:
    return REGIONS.get(region, {}).get(LANG) or region


def duration(seconds: float) -> str:
    secs = int(max(0, seconds))
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    if h:
        return t("dur_h", h=h, m=f"{m:02d}")
    if m:
        return t("dur_m", m=m)
    return t("dur_s", s=s)


REGIONS: dict[str, dict[str, str]] = {
    "All": {"fa": "همه", "ru": "Все"},
    "USA": {"fa": "آمریکا", "ru": "США"},
    "Europe": {"fa": "اروپا", "ru": "Европа"},
    "Asia": {"fa": "آسیا", "ru": "Азия"},
    "Africa": {"fa": "آفریقا", "ru": "Африка"},
    "Oceania": {"fa": "اقیانوسیه", "ru": "Океания"},
    "Antarctica": {"fa": "جنوبگان", "ru": "Антарктида"},
    "North America": {"fa": "آمریکای شمالی", "ru": "Северная Америка"},
    "South America": {"fa": "آمریکای جنوبی", "ru": "Южная Америка"},
}

STRINGS: dict[str, dict[str, str]] = {
    # --- general ---
    "language": {"en": "Language", "fa": "زبان", "ru": "Язык"},
    "tagline": {
        "en": "Protocol & ping tester · v{v}",
        "fa": "آزمایش پروتکل و پینگ · نسخهٔ {v}",
        "ru": "Тест протоколов и пинга · v{v}",
    },
    "dur_h": {"en": "{h} h {m} min", "fa": "{h} ساعت و {m} دقیقه", "ru": "{h} ч {m} мин"},
    "dur_m": {"en": "{m} min", "fa": "{m} دقیقه", "ru": "{m} мин"},
    "dur_s": {"en": "{s} s", "fa": "{s} ثانیه", "ru": "{s} с"},
    "secs": {"en": "{v} s", "fa": "{v} ثانیه", "ru": "{v} с"},
    "ms": {"en": "ms", "fa": "ms", "ru": "мс"},
    "and": {"en": " and ", "fa": " و ", "ru": " и "},
    "save": {"en": "Save", "fa": "ذخیره", "ru": "Сохранить"},
    "cancel": {"en": "Cancel", "fa": "انصراف", "ru": "Отмена"},
    "done": {"en": "Done", "fa": "تأیید", "ru": "Готово"},
    "copy": {"en": "Copy", "fa": "کپی", "ru": "Копировать"},
    "clear": {"en": "Clear", "fa": "پاک کردن", "ru": "Очистить"},
    "browse": {"en": "Browse", "fa": "انتخاب", "ru": "Обзор"},
    "download": {"en": "Download", "fa": "دانلود", "ru": "Загрузить"},
    "open_folder": {"en": "Open folder", "fa": "باز کردن پوشه", "ru": "Открыть папку"},
    "close": {"en": "Close", "fa": "بستن", "ru": "Закрыть"},
    "lang_busy": {
        "en": "Finish or stop the current run before changing the language.",
        "fa": "پیش از تغییر زبان، تست فعلی را تمام یا متوقف کنید.",
        "ru": "Завершите или остановите текущий тест, прежде чем менять язык.",
    },

    # --- sidebar & controls ---
    "hide_panel_tip": {
        "en": "Hide the setup panel  (Ctrl+B)",
        "fa": "پنهان کردن پنل تنظیمات  (Ctrl+B)",
        "ru": "Скрыть панель настроек  (Ctrl+B)",
    },
    "show_panel_tip": {
        "en": "Show the setup panel  (Ctrl+B)",
        "fa": "نمایش پنل تنظیمات  (Ctrl+B)",
        "ru": "Показать панель настроек  (Ctrl+B)",
    },
    "profile": {"en": "Profile", "fa": "پروفایل", "ru": "Профиль"},
    "save_profile_tip": {
        "en": "Save settings as a profile  (Ctrl+S)",
        "fa": "ذخیرهٔ تنظیمات به‌عنوان پروفایل  (Ctrl+S)",
        "ru": "Сохранить настройки как профиль  (Ctrl+S)",
    },
    "delete_profile_tip": {
        "en": "Delete this profile",
        "fa": "حذف این پروفایل",
        "ru": "Удалить этот профиль",
    },
    "choose_profile": {
        "en": "Choose a profile…",
        "fa": "یک پروفایل انتخاب کنید…",
        "ru": "Выберите профиль…",
    },
    "no_profiles": {"en": "No saved profiles", "fa": "پروفایلی ذخیره نشده", "ru": "Профилей нет"},
    "locations": {"en": "Locations", "fa": "مکان‌ها", "ru": "Локации"},
    "locations_tip": {"en": "Locations  (Ctrl+L)", "fa": "مکان‌ها  (Ctrl+L)", "ru": "Локации  (Ctrl+L)"},
    "update_list": {"en": "Update list", "fa": "به‌روزرسانی فهرست", "ru": "Обновить список"},
    "updating": {"en": "Updating…", "fa": "در حال به‌روزرسانی…", "ru": "Обновление…"},
    "filter_favourites": {"en": "Favourites only", "fa": "فقط علاقه‌مندی‌ها", "ru": "Только избранные"},
    "sidebar_favourites": {"en": "Favourites only", "fa": "فقط علاقه‌مندی‌ها", "ru": "Только избранные"},
    "filter_free": {"en": "Free servers only", "fa": "فقط سرورهای رایگان", "ru": "Только бесплатные"},
    "refresh_favourites": {
        "en": "Sync with Windscribe",
        "fa": "همگام‌سازی با وینداسکرایب",
        "ru": "Синхронизировать с Windscribe",
    },
    "favourites_loaded": {
        "en": "{n} favourites loaded.",
        "fa": "{n} علاقه‌مندی بارگذاری شد.",
        "ru": "Загружено избранных: {n}.",
    },
    "favourites_failed": {
        "en": "Could not read favourites: {e}",
        "fa": "خواندن علاقه‌مندی‌ها ناموفق: {e}",
        "ru": "Не удалось прочитать избранные: {e}",
    },
    "favourites_empty_tip": {
        "en": "No favourites yet — star a route in the best-route card, or sync with the client.",
        "fa": "هنوز علاقه‌مندی‌ای نیست — یک مسیر را در کارت بهترین مسیر ستاره کن، یا با کلاینت همگام شو.",
        "ru": "Избранных пока нет — отметьте маршрут звездой или синхронизируйтесь с клиентом.",
    },
    "test_starred": {"en": "Test Starred", "fa": "تست مسیرهای ستاره‌دار", "ru": "Тест избранного"},
    "connect_best": {"en": "Connect Best", "fa": "اتصال به بهترین", "ru": "Лучшее соединение"},
    "connect_best_tip": {
        "en": "Connect to the best starred route that has worked before, and stay connected.",
        "fa": "اتصال به بهترین مسیر ستاره‌دار که قبلاً کار کرده، و نگه‌داشتن اتصال.",
        "ru": "Подключиться к лучшему избранному маршруту, который уже работал, и остаться в сети.",
    },
    "export_starred": {"en": "Export", "fa": "خروجی", "ru": "Экспорт"},
    "import_starred": {"en": "Import", "fa": "ورودی", "ru": "Импорт"},
    "starred_exported": {
        "en": "Exported {n} starred routes to {f}.",
        "fa": "{n} مسیر ستاره‌دار در {f} ذخیره شد.",
        "ru": "Экспортировано {n} избранных маршрутов в {f}.",
    },
    "starred_imported": {
        "en": "Imported {n} new starred routes.",
        "fa": "{n} مسیر ستاره‌دار جدید اضافه شد.",
        "ru": "Импортировано {n} новых избранных маршрутов.",
    },
    "import_failed": {
        "en": "Failed to import routes: {e}",
        "fa": "خواندن فایل مسیرها ناموفق بود: {e}",
        "ru": "Не удалось импортировать маршруты: {e}",
    },
    "picker_star": {"en": "Star selected", "fa": "ستاره‌دار کردن انتخاب‌شده‌ها", "ru": "В избранное выбранные"},
    "picker_unstar": {
        "en": "Unstar selected",
        "fa": "برداشتن ستارهٔ انتخاب‌شده‌ها",
        "ru": "Убрать выбранные из избранного",
    },
    "nothing_to_test": {
        "en": "Nothing to test: the filters leave no servers. Turn a filter off, or star a route first.",
        "fa": "چیزی برای تست نیست: فیلترها هیچ سروری باقی نگذاشته‌اند. یک فیلتر را خاموش کنید یا اول یک مسیر را ستاره‌دار کنید.",
        "ru": "Нечего проверять: фильтры не оставили ни одного сервера. Отключите фильтр или сначала добавьте маршрут в избранное.",
    },
    "star_btn": {"en": "Star Route", "fa": "ستاره کردن مسیر", "ru": "В избранное"},
    "starred_btn": {"en": "Starred", "fa": "ستاره‌شده", "ru": "В избранном"},
    "favourite_added": {"en": "Added {name} to favourites.", "fa": "{name} به علاقه‌مندی‌ها اضافه شد.", "ru": "{name} добавлен в избранное."},
    "favourite_removed": {"en": "Removed {name} from favourites.", "fa": "{name} از علاقه‌مندی‌ها حذف شد.", "ru": "{name} удалён из избранного."},
    "n_shown_selected": {
        "en": "{shown} shown · {n} selected",
        "fa": "{shown} نمایش‌داده‌شده · {n} انتخاب‌شده",
        "ru": "Показано {shown} · выбрано {n}",
    },
    "n_shown_none": {
        "en": "{shown} shown · 0 selected (click Select shown to use these)",
        "fa": "{shown} نمایش‌داده‌شده · ۰ انتخاب‌شده (برای انتخاب این‌ها «انتخاب نمایش‌داده‌شده‌ها» را بزنید)",
        "ru": "Показано {shown} · 0 выбрано (нажмите «Выбрать показанные»)",
    },
    "change": {"en": "Change", "fa": "تغییر", "ru": "Изменить"},
    "change_tip": {
        "en": "Search and pick countries, cities or servers  (Ctrl+L)",
        "fa": "جستجو و انتخاب کشور، شهر یا سرور  (Ctrl+L)",
        "ru": "Поиск и выбор стран, городов и серверов  (Ctrl+L)",
    },
    "no_list_hint": {
        "en": "No server list yet. Click Update list to download it from windscribe.com.",
        "fa": "هنوز فهرست سروری وجود ندارد. برای دانلود آن از windscribe.com روی «به‌روزرسانی فهرست» کلیک کنید.",
        "ru": "Списка серверов пока нет. Нажмите «Обновить список», чтобы загрузить его с windscribe.com.",
    },
    "protocols": {"en": "Protocols", "fa": "پروتکل‌ها", "ru": "Протоколы"},
    "top_first": {"en": "top runs first", "fa": "بالایی‌ها اول اجرا می‌شوند", "ru": "верхние — первыми"},
    "ports_tip": {"en": "Choose which ports to test", "fa": "انتخاب پورت‌ها برای تست", "ru": "Выбрать порты для теста"},
    "options": {"en": "Options", "fa": "گزینه‌ها", "ru": "Параметры"},
    "opt_resume": {"en": "Skip already tested", "fa": "رد کردن موارد تست‌شده", "ru": "Пропускать проверенные"},
    "opt_resume_tip": {
        "en": "Keep stored results for the current network and only test what is missing.",
        "fa": "نتایج ذخیره‌شده روی شبکهٔ فعلی حفظ می‌شود و فقط موارد باقی‌مانده تست می‌شوند.",
        "ru": "Сохранить результаты для текущей сети и проверить только недостающее.",
    },
    "opt_shuffle": {"en": "Shuffle cities", "fa": "ترتیب تصادفی شهرها", "ru": "Перемешать города"},
    "opt_shuffle_tip": {"en": "Test cities in random order.", "fa": "شهرها به ترتیب تصادفی تست می‌شوند.", "ru": "Проверять города в случайном порядке."},
    "opt_chaos": {"en": "Shuffle every test", "fa": "ترتیب تصادفی همهٔ تست‌ها", "ru": "Перемешать все тесты"},
    "opt_chaos_tip": {
        "en": "Randomise the full list of server × protocol × port tests.",
        "fa": "کل فهرست تست‌های سرور × پروتکل × پورت به‌صورت تصادفی مرتب می‌شود.",
        "ru": "Случайный порядок всех тестов «сервер × протокол × порт».",
    },
    "opt_stop": {"en": "Stop on first success", "fa": "توقف با اولین اتصال موفق", "ru": "Стоп при первом успехе"},
    "opt_stop_tip": {
        "en": "End the run as soon as one route works and stay connected.",
        "fa": "به محض کار کردن یک مسیر، تست متوقف می‌شود و اتصال برقرار می‌ماند.",
        "ru": "Завершить тест, как только заработает маршрут, и остаться подключённым.",
    },
    "opt_quality": {"en": "Quality check", "fa": "بررسی کیفیت", "ru": "Проверка качества"},
    "opt_quality_tip": {
        "en": "After a tunnel works, measure speed over HTTPS and keep only routes that are actually fast.",
        "fa": "بعد از برقراری تونل، سرعت روی HTTPS سنجیده می‌شود و فقط مسیرهای واقعاً سریع می‌مانند.",
        "ru": "После подключения скорость проверяется по HTTPS, и остаются только действительно быстрые маршруты.",
    },
    "opt_watchdog": {"en": "Auto-failover watchdog", "fa": "پایش و تغییر خودکار مسیر", "ru": "Автопереключение при обрыве"},
    "opt_watchdog_tip": {
        "en": "Watch the tunnel and move to the next working route by itself if it drops.",
        "fa": "تونل را زیر نظر می‌گیرد و در صورت قطع شدن، خودکار به مسیر سالم بعدی می‌رود.",
        "ru": "Следит за туннелем и сам переключается на следующий рабочий маршрут при обрыве.",
    },
    "opt_min_windscribe": {"en": "Minimize Windscribe window", "fa": "مینیمایز خودکار Windscribe", "ru": "Сворачивать окно Windscribe"},
    "opt_min_windscribe_tip": {
        "en": "Automatically minimize the Windscribe window so TunnelScout stays your main control panel.",
        "fa": "پنجره Windscribe به‌صورت خودکار مینیمایز می‌شود تا کنترل اصلی روی TunnelScout بماند.",
        "ru": "Автоматически сворачивает окно Windscribe, оставляя главным окном TunnelScout.",
    },
    "opt_parallel_workers": {"en": "Parallel Docker workers", "fa": "تست موازی با Docker", "ru": "Параллельные воркеры Docker"},
    "opt_parallel_tip": {
        "en": "Run tests in 1–4 Docker containers at once. Needs a working Docker install.",
        "fa": "تست‌ها هم‌زمان در ۱ تا ۴ کانتینر Docker اجرا می‌شوند. به Docker سالم نیاز دارد.",
        "ru": "Тесты идут в 1–4 контейнерах Docker. Нужен работающий Docker.",
    },
    "opt_reduced_motion": {"en": "Reduce animations", "fa": "کاهش انیمیشن‌ها", "ru": "Уменьшить анимацию"},
    "opt_reduced_motion_tip": {
        "en": "Disable smooth UI animations for screen readers or low-power devices.",
        "fa": "برای صفحه‌خوان‌ها یا سیستم‌های ضعیف، انیمیشن‌های رابط کاربری غیرفعال می‌شود.",
        "ru": "Отключает анимацию для программ чтения с экрана и слабых ПК.",
    },
    "docker_status_ready": {"en": "Docker ready ({v})", "fa": "Docker آماده ({v})", "ru": "Docker готов ({v})"},
    "docker_status_missing": {"en": "Docker unavailable", "fa": "Docker در دسترس نیست", "ru": "Docker недоступен"},
    "watchdog_switched": {"en": "Switched to {route} automatically", "fa": "مسیر به {route} تغییر یافت", "ru": "Автопереключение на {route}"},
    "opt_tray": {"en": "Minimize to tray on close", "fa": "کوچک شدن در سینی سیستم هنگام بستن", "ru": "Сворачивать в трей при закрытии"},
    "opt_tray_tip": {
        "en": "Keep TunnelScout running in the system tray when closing the window.",
        "fa": "با بستن پنجره، برنامه در سینی سیستم کنار ساعت فعال می‌ماند.",
        "ru": "Оставлять TunnelScout в системном трее при закрытии окна.",
    },
    "tray_show": {"en": "Show TunnelScout", "fa": "نمایش TunnelScout", "ru": "Показать TunnelScout"},
    "tray_quick_find": {"en": "Quick Find", "fa": "جستجوی سریع", "ru": "Быстрый поиск"},
    "tray_disconnect": {"en": "Disconnect", "fa": "قطع اتصال", "ru": "Отключиться"},
    "tray_exit": {"en": "Exit", "fa": "خروج کامل", "ru": "Выход"},

    # --- network identity (v2.0) ---
    "net_all": {"en": "All networks", "fa": "همهٔ شبکه‌ها", "ru": "Все сети"},
    "net_this": {"en": "This network: {name}", "fa": "این شبکه: {name}", "ru": "Эта сеть: {name}"},
    "net_unknown": {"en": "Current network", "fa": "شبکهٔ فعلی", "ru": "Текущая сеть"},
    "net_unknown_vpn": {"en": "Unknown (VPN active)", "fa": "نامشخص (VPN فعال است)", "ru": "Неизвестно (VPN активен)"},
    "net_manage_title": {"en": "Networks & ISP identity", "fa": "مدیریت شبکه‌ها و اپراتور", "ru": "Сети и провайдеры"},
    "net_manage_hint": {
        "en": "TunnelScout identifies your physical network interface & router without location permissions or console popups. Rename networks below for clarity.",
        "fa": "تانل‌اسکات شبکهٔ فیزیکی و روتر شما را بدون مجوز مکان (Location) و بدون پنجرهٔ CMD تشخیص می‌دهد. می‌توانید نام شبکه‌ها را ویرایش کنید.",
        "ru": "TunnelScout определяет физическую сеть и шлюз без прав геолокации и всплывающих окон консоли.",
    },
    "net_label_col": {"en": "Friendly name", "fa": "نام دلخواه", "ru": "Название"},
    "net_isp_col": {"en": "ISP / Location", "fa": "اپراتور / شهر", "ru": "Провайдер / город"},
    "net_iface_col": {"en": "Adapter / Key", "fa": "آداپتور / کلید", "ru": "Адаптер / ключ"},
    "net_rename_btn": {"en": "Rename", "fa": "تغییر نام", "ru": "Переименовать"},
    "net_refresh_btn": {"en": "Re-detect", "fa": "تشخیص مجدد", "ru": "Обновить"},
    "net_scope_tip": {
        "en": "Filter results and Smart Rank by physical network without duplicating rows.",
        "fa": "فیلتر نتایج و رتبه‌بندی بر اساس شبکهٔ فیزیکی، بدون تکراری شدن ردیف‌ها.",
        "ru": "Фильтровать результаты и рейтинг по физической сети без дублирования строк.",
    },

    # --- ISP advisory (v2.0) ---
    "advisory_title": {"en": "Community ISP Advisory", "fa": "پیشنهاد زندهٔ جامعه برای اینترنت شما", "ru": "Совет сообщества по провайдеру"},
    "advisory_window_48h": {"en": "48h", "fa": "۴۸ ساعت", "ru": "48 ч"},
    "advisory_window_7d": {"en": "7d", "fa": "۷ روز", "ru": "7 д"},
    "advisory_summary": {
        "en": "{isp} ({win}): {top}",
        "fa": "{isp} ({win}): {top}",
        "ru": "{isp} ({win}): {top}",
    },
    "advisory_none": {
        "en": "No community protocol stats for your ISP yet — run Quick Find to contribute.",
        "fa": "هنوز آمار کافی برای اپراتور شما ثبت نشده — با اجرای Quick Find می‌توانید کمک کنید.",
        "ru": "Пока недостаточно статистики для вашего провайдера.",
    },
    "advisory_apply_btn": {"en": "Apply priority", "fa": "اعمال اولویت", "ru": "Применить"},
    "advisory_applied": {
        "en": "Applied community priority for {isp}.",
        "fa": "ترتیب پیشنهادی برای {isp} روی پروتکل‌ها اعمال شد.",
        "ru": "Применён приоритет сообщества для {isp}.",
    },
    "advisory_opt_use": {"en": "Use ISP advisory in Quick Find", "fa": "استفاده از پیشنهاد اپراتور در Quick Find", "ru": "Учитывать советы ISP в Quick Find"},
    "advisory_opt_tip": {
        "en": "Prioritize protocol:port combos that worked best on your ISP over the last 48h/7d (no server names or IPs are ever shared).",
        "fa": "در Quick Find ابتدا پروتکل و پورت‌هایی که در ۴۸ ساعت یا ۷ روز اخیر روی اپراتور شما بیشترین موفقیت را داشته‌اند تست می‌شوند (هرگز نام یا IP سرور خاصی منتشر نمی‌شود).",
        "ru": "Приоритет пар протокол:порт, лучше работавших у вашего провайдера за 48ч/7д (имена серверов и IP никогда не передаются).",
    },

    # --- Windscribe control & status ---
    "firewall_on": {"en": "Firewall On", "fa": "فایروال روشن", "ru": "Брандмауэр вкл."},
    "firewall_off": {"en": "Firewall Off", "fa": "فایروال خاموش", "ru": "Брандмауэр выкл."},
    "firewall_tip": {
        "en": "Toggle the Windscribe firewall. When on, traffic is blocked if the tunnel drops.",
        "fa": "فایروال Windscribe را روشن یا خاموش می‌کند. در حالت روشن، اگر تونل قطع شود ترافیک مسدود می‌شود.",
        "ru": "Переключает брандмауэр Windscribe. Когда он включён, при обрыве туннеля трафик блокируется.",
    },
    "firewall_failed": {"en": "Could not change the firewall", "fa": "تغییر فایروال نشد", "ru": "Не удалось изменить брандмауэр"},
    "rotate_ip": {"en": "Rotate IP", "fa": "تغییر IP", "ru": "Сменить IP"},
    "rotate_ip_tip": {
        "en": "Ask Windscribe for a new IP on the current server. Only works while connected.",
        "fa": "درخواست IP جدید از Windscribe روی سرور فعلی. فقط در حالت متصل کار می‌کند.",
        "ru": "Запросить новый IP у Windscribe на текущем сервере. Работает только при подключении.",
    },
    "rotate_ip_done": {"en": "IP rotation requested", "fa": "درخواست تغییر IP ثبت شد", "ru": "Запрос смены IP отправлен"},
    "rotate_ip_failed": {"en": "Could not rotate the IP", "fa": "تغییر IP انجام نشد", "ru": "Не удалось сменить IP"},
    "vpn_ip": {"en": "IP {ip}", "fa": "IP {ip}", "ru": "IP {ip}"},
    "data_used": {"en": "Data {v}", "fa": "مصرف {v}", "ru": "Трафик {v}"},
    "status_unknown": {"en": "Status unavailable", "fa": "وضعیت در دسترس نیست", "ru": "Статус недоступен"},

    # --- AmneziaWG presets ---
    "awg_title": {"en": "AmneziaWG presets", "fa": "پیش‌تنظیم‌های AmneziaWG", "ru": "Пресеты AmneziaWG"},
    "awg_link": {"en": "AmneziaWG", "fa": "AmneziaWG", "ru": "AmneziaWG"},
    "awg_tip": {
        "en": "Shows the client's anti-censorship presets and which one is active in logs. Windscribe CLI cannot switch presets; change it in Windscribe Preferences.",
        "fa": "پیش‌تنظیم‌های ضدسانسور و گزینهٔ فعال فعلی را از لاگ نشان می‌دهد. CLI واینداسکرایب امکان تغییر آن را ندارد؛ تغییر را در تنظیمات Windscribe انجام دهید.",
        "ru": "Показывает пресеты обхода блокировок и активный пресет из лога. CLI не умеет переключать их; меняйте в настройках Windscribe.",
    },
    "awg_active_banner": {"en": "Active in client log: {name}", "fa": "فعال در لاگ کلاینت: {name}", "ru": "Активен по логу клиента: {name}"},
    "awg_none_active": {"en": "Active in client log: Off / standard", "fa": "فعال در لاگ کلاینت: خاموش / عادی", "ru": "Активен по логу клиента: выкл. / стандарт"},
    "awg_active_tag": {"en": "Active", "fa": "فعال", "ru": "Активен"},
    "awg_empty": {"en": "This client reports no AmneziaWG presets.", "fa": "این کلاینت هیچ پیش‌تنظیم AmneziaWG گزارش نمی‌کند.", "ru": "Этот клиент не сообщает ни одного пресета AmneziaWG."},
    "awg_loading": {"en": "Reading presets…", "fa": "در حال خواندن پیش‌تنظیم‌ها…", "ru": "Чтение пресетов…"},

    # --- Themes ---
    "opt_theme": {"en": "Theme", "fa": "تم", "ru": "Тема"},
    "theme_dark": {"en": "Dark", "fa": "تیره", "ru": "Тёмная"},
    "theme_velvet": {"en": "Velvet", "fa": "مخملی", "ru": "Бархат"},
    "theme_light": {"en": "Light", "fa": "روشن", "ru": "Светлая"},
    "theme_rose": {"en": "Rose", "fa": "صورتی", "ru": "Розовая"},
    "theme_ocean": {"en": "Ocean", "fa": "اقیانوسی", "ru": "Океан"},
    "theme_emerald": {"en": "Emerald", "fa": "زمردی", "ru": "Изумруд"},
    "theme_high_contrast": {"en": "High contrast", "fa": "کنتراست بالا", "ru": "Высокий контраст"},

    # --- Updates ---
    "check_updates_tip": {"en": "Click to look for a new version", "fa": "برای جستجوی نسخهٔ تازه کلیک کنید", "ru": "Нажмите, чтобы проверить новую версию"},
    "update_checking": {"en": "Checking for updates...", "fa": "در حال بررسی به‌روزرسانی...", "ru": "Проверяем обновления..."},
    "update_uptodate": {"en": "Up to date (v{v})", "fa": "به‌روز است (v{v})", "ru": "Обновлений нет (v{v})"},
    "update_unreachable": {"en": "Could not check for updates", "fa": "بررسی به‌روزرسانی ممکن نشد", "ru": "Не удалось проверить обновления"},
    "update_available": {"en": "Update available: {v}", "fa": "نسخهٔ تازه موجود است: {v}", "ru": "Доступно обновление: {v}"},
    "update_now": {"en": "Update", "fa": "به‌روزرسانی", "ru": "Обновить"},
    "update_downloading": {"en": "Downloading the update...", "fa": "در حال دانلود به‌روزرسانی...", "ru": "Скачиваем обновление..."},
    "update_ready": {"en": "{v} is ready", "fa": "{v} آماده است", "ru": "{v} готово"},
    "restart_to_update": {"en": "Restart to update", "fa": "راه‌اندازی دوباره برای به‌روزرسانی", "ru": "Перезапустить для обновления"},
    "update_busy": {"en": "Finish or stop the current test first", "fa": "اول تست جاری را تمام یا متوقف کنید", "ru": "Сначала завершите или остановите текущий тест"},
    "update_download_failed": {"en": "The update could not be downloaded or verified", "fa": "دانلود یا تأیید امنیتی به‌روزرسانی انجام نشد", "ru": "Не удалось скачать или проверить обновление"},
    "update_swap_locked": {
        "en": "Previous update could not replace the executable — close all TunnelScout windows and retry",
        "fa": "آپدیت قبلی به‌خاطر باز بودن پنجرهٔ دیگر جایگزین نشد؛ همهٔ پنجره‌ها را ببندید و دوباره بزنید",
        "ru": "Предыдущее обновление не удалось — закройте все окна TunnelScout и повторите",
    },
    "update_source_run": {"en": "Running from source: download the new version from the releases page", "fa": "اجرا از سورس: نسخهٔ تازه را از صفحهٔ انتشارات بگیرید", "ru": "Запуск из исходников: скачайте новую версию со страницы релизов"},
    "open_release_page": {"en": "Open releases", "fa": "صفحهٔ انتشارات", "ru": "Страница релизов"},
    "restart_to_update_pill": {"en": "Restart to Update", "fa": "راه‌اندازی دوباره برای آپدیت", "ru": "Перезапустить для обновления"},
    "update_pill_downloading": {"en": "Downloading {v}...", "fa": "در حال دانلود {v}...", "ru": "Скачиваем {v}..."},
    "update_pill_version": {"en": "Update {v}", "fa": "آپدیت به {v}", "ru": "Обновить до {v}"},

    # --- Timing & CLI ---
    "timing_summary": {"en": "Ping & timing · {host} · {count} pings · {timeout} s", "fa": "پینگ و زمان‌بندی · {host} · {count} پینگ · {timeout} ثانیه", "ru": "Пинг и тайминги · {host} · пингов: {count} · {timeout} с"},
    "ping_timing": {"en": "Ping & timing", "fa": "پینگ و زمان‌بندی", "ru": "Пинг и тайминги"},
    "ping_host": {"en": "Ping host", "fa": "میزبان پینگ", "ru": "Адрес для пинга"},
    "ping_host_tip": {"en": "Host pinged through the tunnel after connecting.", "fa": "آدرسی که پس از اتصال از داخل تونل پینگ می‌شود.", "ru": "Адрес, который пингуется через туннель после подключения."},
    "pings_per_test": {"en": "Pings per test", "fa": "تعداد پینگ در هر تست", "ru": "Пингов на тест"},
    "connect_timeout": {"en": "Connect timeout (s)", "fa": "مهلت اتصال (ثانیه)", "ru": "Тайм-аут подключения (с)"},
    "connect_timeout_tip": {"en": "3 – 300 seconds", "fa": "3 تا 300 ثانیه", "ru": "3–300 секунд"},
    "settle_delay": {"en": "Settle delay (s)", "fa": "مکث پس از اتصال (ثانیه)", "ru": "Пауза после подключения (с)"},
    "settle_delay_tip": {"en": "Pause after connecting before pinging (0 – 60 s).", "fa": "مکث بین اتصال و پینگ (0 تا 60 ثانیه).", "ru": "Пауза между подключением и пингом (0–60 с)."},
    "windscribe_cli": {"en": "Windscribe CLI", "fa": "Windscribe CLI", "ru": "Windscribe CLI"},
    "cli_ready": {"en": "Windscribe CLI ready", "fa": "Windscribe CLI آماده است", "ru": "Windscribe CLI готов"},
    "cli_missing": {"en": "Windscribe CLI not found · set path", "fa": "Windscribe CLI پیدا نشد · مسیر را تعیین کنید", "ru": "Windscribe CLI не найден · укажите путь"},
    "set_cli_path": {"en": "Set the path to windscribe-cli under Ping & timing.", "fa": "مسیر windscribe-cli را در بخش «پینگ و زمان‌بندی» تعیین کنید.", "ru": "Укажите путь к windscribe-cli в разделе «Пинг и тайминги»."},
    "locate_cli": {"en": "Locate windscribe-cli", "fa": "پیدا کردن windscribe-cli", "ru": "Найти windscribe-cli"},
    "all_files": {"en": "All files", "fa": "همهٔ فایل‌ها", "ru": "Все файлы"},
    "cli_found": {"en": "Windscribe CLI found.", "fa": "Windscribe CLI پیدا شد.", "ru": "Windscribe CLI найден."},

    # --- Header / buttons ---
    "export_csv": {"en": "Export CSV", "fa": "خروجی CSV", "ru": "Экспорт CSV"},
    "export_tip": {"en": "Save all stored results to the reports folder  (Ctrl+E)", "fa": "ذخیرهٔ همهٔ نتایج در پوشهٔ reports  (Ctrl+E)", "ru": "Сохранить все результаты в папку reports  (Ctrl+E)"},
    "disconnect": {"en": "Disconnect", "fa": "قطع اتصال", "ru": "Отключить"},
    "disconnect_tip": {"en": "Disconnect Windscribe", "fa": "قطع اتصال Windscribe", "ru": "Отключить Windscribe"},
    "start": {"en": "Start", "fa": "شروع", "ru": "Старт"},
    "start_n": {"en": "Start  ·  {n} tests", "fa": "شروع  ·  {n} تست", "ru": "Старт  ·  тестов: {n}"},
    "start_tip": {"en": "Start testing  (Ctrl+Enter)", "fa": "شروع تست  (Ctrl+Enter)", "ru": "Начать тест  (Ctrl+Enter)"},
    "stop": {"en": "Stop", "fa": "توقف", "ru": "Стоп"},
    "stop_tip": {"en": "Stop the current run  (Esc)", "fa": "توقف تست فعلی  (Esc)", "ru": "Остановить текущую проверку  (Esc)"},
    "stopping": {"en": "Stopping…", "fa": "در حال توقف…", "ru": "Остановка…"},
    "disconnecting": {"en": "Disconnecting…", "fa": "در حال قطع اتصال…", "ru": "Отключение…"},
    "connected_chip": {
        "en": "Active tunnel: {x} (click to view on Dashboard)",
        "fa": "تونل فعال: {x} (برای نمایش در داشبورد کلیک کنید)",
        "ru": "Активный туннель: {x} (нажмите для перехода к обзору)",
    },
    "connected_short": {"en": "VPN", "fa": "VPN", "ru": "VPN"},
    "mbps": {"en": "Mbps", "fa": "مگابیت", "ru": "Мбит/с"},

    # --- Header titles ---
    "ready": {"en": "Ready to test", "fa": "آمادهٔ تست", "ru": "Готово к тесту"},
    "ready_sub": {"en": "{scope} · {n} tests", "fa": "{scope} · {n} تست", "ru": "{scope} · тестов: {n}"},
    "testing": {"en": "Testing {scope}", "fa": "در حال تست {scope}", "ru": "Тестирование: {scope}"},
    "started": {"en": "Started {t}", "fa": "شروع در {t}", "ru": "Начато в {t}"},
    "with_profile": {"en": " · profile “{p}”", "fa": " · پروفایل «{p}»", "ru": " · профиль «{p}»"},
    "finished_sub": {"en": "{scope} · finished {t} · took {d}", "fa": "{scope} · پایان در {t} · مدت {d}", "ru": "{scope} · завершено в {t} · заняло {d}"},
    "found_route": {"en": "Found a working route", "fa": "یک مسیر سالم پیدا شد", "ru": "Найден рабочий маршрут"},
    "stopped_first": {"en": "Stopped on first success", "fa": "توقف با اولین موفقیت", "ru": "Остановлено на первом успехе"},
    "run_stopped": {"en": "Run stopped", "fa": "تست متوقف شد", "ru": "Тест остановлен"},
    "run_complete": {"en": "Run complete", "fa": "تست کامل شد", "ru": "Тест завершён"},
    "n_of_tests": {"en": "{a} of {b} tests", "fa": "{a} از {b} تست", "ru": "тестов: {a} из {b}"},

    # --- Live card ---
    "cap_ready": {"en": "Ready to test", "fa": "آمادهٔ تست", "ru": "Готово к тесту"},
    "cap_testing": {"en": "Now testing", "fa": "در حال تست", "ru": "Сейчас проверяется"},
    "cap_connecting": {"en": "Connecting to tunnel…", "fa": "در حال اتصال به تونل…", "ru": "Подключение к туннелю…"},
    "cap_starting": {"en": "Starting", "fa": "در حال شروع", "ru": "Запуск"},
    "cap_stopping": {"en": "Stopping after this step", "fa": "توقف پس از این مرحله", "ru": "Остановка после этого шага"},
    "phase_disconnect": {"en": "Disconnect", "fa": "قطع اتصال", "ru": "Отключение"},
    "phase_connect": {"en": "Connect", "fa": "اتصال", "ru": "Подключение"},
    "phase_settle": {"en": "Settle", "fa": "مکث", "ru": "Пауза"},
    "phase_ping": {"en": "Ping", "fa": "پینگ", "ru": "Пинг"},
    "phase_speed": {"en": "Speed", "fa": "سرعت", "ru": "Скорость"},
    "no_https": {"en": "no HTTPS", "fa": "بدون HTTPS", "ru": "нет HTTPS"},
    "quality_rejected_toast": {
        "en": "Skipped {route}: slow ({detail})",
        "fa": "مسیر {route} رد شد: سرعت پایین ({detail})",
        "ru": "Пропущен {route}: низкая скорость ({detail})",
    },

    # --- Welcome wizard & tour ---
    "welcome_title": {"en": "Welcome to TunnelScout", "fa": "به تانل‌اسکات خوش آمدید", "ru": "Добро пожаловать в TunnelScout"},
    "welcome_head": {"en": "Welcome to TunnelScout {v}", "fa": "به تانل‌اسکات {v} خوش آمدید", "ru": "Добро пожаловать в TunnelScout {v}"},
    "welcome_subtitle": {
        "en": "Scout healthy Windscribe protocols, ports, and speeds without guessing.",
        "fa": "بهترین پروتکل، پورت و سرعت ویندسکرایب را روی اینترنت خودتان دقیق پیدا کنید.",
        "ru": "Находите рабочие протоколы, порты и быстрые серверы Windscribe без угадывания.",
    },
    "welcome_cli_ok": {"en": "Windscribe CLI detected — ready to scout", "fa": "Windscribe CLI آماده است — می‌توانید تست را شروع کنید", "ru": "Windscribe CLI найден — всё готово к проверке"},
    "welcome_cli_missing": {"en": "Windscribe CLI not detected yet — pick its path in the sidebar", "fa": "Windscribe CLI هنوز پیدا نشد — مسیرش را از نوار کناری انتخاب کنید", "ru": "Windscribe CLI пока не найден — укажите путь на боковой панели"},
    "welcome_f1_title": {"en": "Quick Find", "fa": "یافتن سریع مسیر", "ru": "Быстрый поиск"},
    "welcome_f1_desc": {"en": "Scouts protocols and ports on your network in minutes.", "fa": "پروتکل‌ها و پورت‌های سالم اینترنت شما را سریع پیدا می‌کند.", "ru": "Быстро находит рабочие протоколы и порты вашей сети."},
    "welcome_f2_title": {"en": "Speed & Quality Check", "fa": "تست سرعت و کیفیت واقعی", "ru": "Проверка скорости HTTPS"},
    "welcome_f2_desc": {"en": "Measures real HTTPS throughput alongside ping and loss.", "fa": "سرعت دانلود HTTPS را در کنار پینگ و اُفت بسته می‌سنجد.", "ru": "Измеряет реальную скорость HTTPS вместе с пингом и потерями."},
    "welcome_f3_title": {"en": "Smart Rank & ISP Insights", "fa": "رتبه‌بندی هوشمند و پیشنهاد اپراتور", "ru": "Умный рейтинг и советы ISP"},
    "welcome_f3_desc": {"en": "Ranks healthy routes first and reveals what works on your ISP.", "fa": "مسیرهای سالم را اول می‌چیند و بهترین پروتکل‌های اپراتور شما را نشان می‌دهد.", "ru": "Ставит надёжные маршруты вверх и показывает лучшие протоколы для вашего провайдера."},
    "welcome_f4_title": {"en": "Safe Failover Watchdog", "fa": "نگهبان خودکار اتصال", "ru": "Авто-восстановление"},
    "welcome_f4_desc": {"en": "Recovers dropped tunnels without overriding manual disconnects.", "fa": "افت تونل را جبران می‌کند، بدون تداخل با قطع دستی شما.", "ru": "Восстанавливает обрыв туннеля, не мешая ручному отключению."},
    "welcome_f5_title": {"en": "Starred & Profiles", "fa": "ستاره‌دارها و پروفایل", "ru": "Избранное и профили"},
    "welcome_f5_desc": {"en": "Pin proven routes, batch-test favourites, or save presets.", "fa": "مسیرهای مطمئن را پین و یکجا تست کنید یا پروفایل بسازید.", "ru": "Закрепляйте маршруты, тестируйте пачкой и сохраняйте пресеты."},
    "welcome_f6_title": {"en": "Tray & Parallel Docker", "fa": "اجرای مخفی و Docker موازی", "ru": "Трей и параллельный Docker"},
    "welcome_f6_desc": {"en": "Minimize to tray and run up to 4 parallel probes on Docker.", "fa": "مینیمایز در تری و تست هم‌زمان تا ۴ کانتینر با Docker.", "ru": "Сворачивание в трей и до 4 параллельных проверок в Docker."},
    "welcome_slide1_note": {"en": "Need a guided walkthrough? Launch the 30-second interactive tour on the live window.", "fa": "می‌خواهید سریع با بخش‌های کلیدی آشنا شوید؟ تور تعاملی ۳۰ ثانیه‌ای را روی پنجره اجرا کنید.", "ru": "Нужна подсказка по интерфейсу? Запустите 30-секундный интерактивный тур по окну."},
    "welcome_tour_btn": {"en": "Take 30s interactive tour", "fa": "شروع تور تعاملی ۳۰ ثانیه‌ای", "ru": "Запустить 30-сек. тур"},
    "welcome_diag_title": {"en": "Help improve TunnelScout", "fa": "به بهبود تانل‌اسکات کمک کنید", "ru": "Помогите улучшить TunnelScout"},
    "welcome_diag_toggle": {"en": "Automatically send crash & test logs", "fa": "ارسال خودکار گزارش تست‌ها و خطاها", "ru": "Автоматически отправлять логи проверок и ошибок"},
    "welcome_diag_desc": {"en": "Helps fix bugs faster and track which Windscribe protocols work on each ISP. Your username, folders, credentials, and exact IP are stripped and never sent.", "fa": "به رفع سریع‌تر باگ‌ها و شناخت پروتکل‌های سالم روی اینترنت‌های مختلف کمک می‌کند. نام کاربری، مسیر فایل‌ها، رمز و IP دقیق شما همیشه حذف می‌شوند.", "ru": "Помогает быстрее чинить ошибки и видеть рабочие протоколы на разных сетях. Имя пользователя, пути и реальный IP всегда удаляются."},
    "welcome_diag_whats_sent": {"en": "What's included", "fa": "چه اطلاعاتی ارسال می‌شود؟", "ru": "Что передаётся"},
    "welcome_diag_item1": {"en": "App version, OS build, Windscribe CLI status, and a random anonymous ID", "fa": "نسخهٔ برنامه، سیستم‌عامل، وضعیت Windscribe CLI و یک شناسهٔ تصادفی بی‌نام", "ru": "Версия приложения, ОС, статус Windscribe CLI и случайный анонимный ID"},
    "welcome_diag_item2": {"en": "Sanitized session log excerpt & error tracebacks (no local paths or usernames)", "fa": "بخش پاک‌سازی‌شدهٔ لاگ و خطاها (بدون مسیر فایل یا نام کاربری)", "ru": "Очищенный фрагмент лога и ошибки (без путей и имени пользователя)"},
    "welcome_diag_item3": {"en": "Protocol:port success yields (Stealth, WireGuard, WStunnel, UDP, TCP, IKEv2) — never server names", "fa": "نرخ موفقیت پروتکل:پورت‌ها — هرگز نام یا IP سرور خاصی ارسال نمی‌شود", "ru": "Успешность протоколов и портов — без имён серверов"},
    "welcome_diag_item4": {"en": "Pre-VPN coarse ISP, city & country only — never raw IP or GPS", "fa": "فقط نام اپراتور، شهر و کشور پیش از اتصال به VPN — هرگز IP واقعی یا GPS", "ru": "Только провайдер, город и страна до подключения VPN — без реального IP или GPS"},
    "welcome_diag_footer": {"en": "On by default — turn off anytime. Local reports are always available in the Log tab.", "fa": "به‌صورت پیش‌فرض روشن است و هر زمان بخواهید خاموش می‌شود. خروجی لوکال هم همیشه در تب Log هست.", "ru": "Включено по умолчанию — можно выключить в любой момент. Локальный отчёт всегда есть во вкладке Журнал."},
    "tour_step_fmt": {"en": "Step {i} of {n}", "fa": "گام {i} از {n}", "ru": "Шаг {i} из {n}"},
    "tour_1_title": {"en": "1. Scope & Protocols", "fa": "۱. انتخاب سرور و پروتکل‌ها", "ru": "1. Локации и протоколы"},
    "tour_1_body": {
        "en": "Pick countries or toggle Favourites/Free here, and reorder or configure ports for WireGuard, Stealth, and WStunnel.",
        "fa": "اینجا کشورها، سرورهای رایگان یا محبوب را انتخاب کنید و ترتیب یا پورت پروتکل‌ها را تنظیم نمایید.",
        "ru": "Выберите серверы или фильтры здесь и настройте приоритет и порты протоколов.",
    },
    "tour_2_title": {"en": "2. Start with Quick Find", "fa": "۲. با Quick Find سریع شروع کنید", "ru": "2. Начните с Quick Find"},
    "tour_2_body": {
        "en": "Click Quick Find to scout working protocols on your ISP in ~90s and connect automatically — or press Start for a full benchmark.",
        "fa": "روی Quick Find کلیک کنید تا بهترین پروتکل سالم روی اینترنت شما سریع پیدا و متصل شود، یا با Start تست کامل بگیرید.",
        "ru": "Нажмите Quick Find, чтобы быстро найти рабочий протокол и подключиться, или Start для полной проверки.",
    },
    "tour_3_title": {"en": "3. Watch \"What works here\"", "fa": "۳. تحلیل اپراتور و پیشنهاد هوشمند", "ru": "3. Панель «Что работает здесь»"},
    "tour_3_body": {
        "en": "See live success rates by protocol and apply 48h/7d community ISP recommendations in one click.",
        "fa": "اینجا درصد موفقیت هر پروتکل و پیشنهاد ۴۸ ساعته/۷ روزه کاربران اپراتور خودتان را می‌بینید و با یک کلیک اعمال می‌کنید.",
        "ru": "Здесь видна статистика протоколов и советы сообщества по вашему провайдеру за 48ч/7д.",
    },
    "tour_4_title": {"en": "4. Auto-Failover Watchdog", "fa": "۴. نگهبان خودکار اتصال", "ru": "4. Авто-восстановление"},
    "tour_4_body": {
        "en": "Enable Auto-failover watchdog when staying connected: if the tunnel stalls silently, it switches to a healthy backup without overriding manual disconnects.",
        "fa": "وقتی می‌خواهید مدت طولانی متصل بمانید این کلید را روشن کنید؛ در صورت افت بی‌صدای تونل، خودکار به مسیر سالم بعدی جابه‌جا می‌شود.",
        "ru": "Включите Watchdog при длительной работе: при скрытом обрыве он сам переключит туннель на рабочий резерв.",
    },
    "tour_interactive_hint": {
        "en": "Tip: you can click the highlighted control directly, or use Next.",
        "fa": "نکته: می‌توانید مستقیماً روی بخش روشن‌شده کلیک کنید یا «بعدی» را بزنید.",
        "ru": "Совет: нажмите на подсвеченный элемент или кнопку «Далее».",
    },
    "tour_done": {"en": "Finish tour", "fa": "پایان تور", "ru": "Завершить"},
    "tour_skip": {"en": "Skip", "fa": "بستن تور", "ru": "Закрыть"},
    "welcome_thanks_title": {"en": "Thank you", "fa": "ممنون از همراهی شما", "ru": "Спасибо"},
    "welcome_thanks_body": {
        "en": (
            "Your feedback and testing keep TunnelScout sharp. Thank you for making it part of your daily toolkit.\n\n"
            "TunnelScout will stay free and open-source forever, with no ads. If it helped you find faster routes, a star or feedback keeps updates coming.\n\n"
            "— Amir Hossein Madadi"
        ),
        "fa": (
            "بازخوردها و تست‌های شما باعث رشد تانل‌اسکات می‌شود. ممنون که این ابزار را همراه خودتان دارید.\n\n"
            "تانل‌اسکات همیشه رایگان، متن‌باز و بدون تبلیغات خواهد ماند. اگر به پیدا کردن مسیرهای سریع‌تر کمکتان کرد، یک ستاره در گیت‌هاب یا معرفی به دوستان بیشترین انگیزه است.\n\n"
            "— امیرحسین مددی"
        ),
        "ru": (
            "Ваши отзывы и тесты помогают развивать TunnelScout. Спасибо, что пользуетесь им.\n\n"
            "TunnelScout навсегда останется бесплатным, открытым и без рекламы. Звезда на GitHub или отзыв — лучшая поддержка обновлений.\n\n"
            "— Amir Hossein Madadi"
        ),
    },
    "welcome_star_btn": {"en": "Star on GitHub", "fa": "ستاره در گیت‌هاب", "ru": "Звезда на GitHub"},
    "welcome_starred_thanks": {"en": "Thank you!", "fa": "ممنون از حمایت شما!", "ru": "Спасибо за поддержку!"},
    "welcome_ideas_btn": {"en": "Share ideas", "fa": "پیشنهاد ایده", "ru": "Предложить идею"},
    "welcome_referral_btn": {"en": "Need Windscribe? (+1 GB/mo)", "fa": "اکانت وینداسکرایب (+۱ گیگ رایگان)", "ru": "Нет Windscribe? (+1 ГБ/мес.)"},
    "welcome_referral_title": {"en": "New to Windscribe? Get +1 GB/month free", "fa": "حساب وینداسکرایب ندارید؟ ماهانه +۱ گیگ رایگان بگیرید", "ru": "Нет аккаунта Windscribe? Получите +1 ГБ/мес. бесплатно"},
    "welcome_referral_note": {"en": "Sign up via this referral link — you get +1 GB/mo forever and support TunnelScout.", "fa": "با ثبت‌نام از این لینک، هر دو ماهانه ۱ گیگابایت حجم رایگان همیشگی می‌گیریم.", "ru": "Зарегистрируйтесь по этой ссылке: вы и автор получите по +1 ГБ/мес. навсегда."},
    "welcome_referral_action": {"en": "Sign up", "fa": "ثبت‌نام", "ru": "Создать"},
    "welcome_ws_steps": {
        "en": "1) Sign up with your email (+1 GB/mo bonus) & confirm email   2) Download & install Windscribe   3) Sign in to Windscribe",
        "fa": "۱) ثبت‌نام با ایمیل (+۱ گیگ رایگان ماهانه) و تایید ایمیل   ۲) نصب برنامهٔ Windscribe   ۳) ورود به حساب در برنامه",
        "ru": "1) Создайте аккаунт (+1 ГБ/мес.) и подтвердите email   2) Установите Windscribe   3) Войдите в приложение",
    },
    "welcome_ws_download": {"en": "Download Windscribe", "fa": "دانلود Windscribe", "ru": "Скачать Windscribe"},
    "welcome_dont_show": {"en": "Don't show on startup", "fa": "دیگر هنگام شروع نشان نده", "ru": "Не показывать при запуске"},
    "welcome_next": {"en": "Next", "fa": "بعدی", "ru": "Далее"},
    "welcome_back": {"en": "Back", "fa": "قبلی", "ru": "Назад"},
    "welcome_start_btn": {"en": "Start scouting", "fa": "شروع استفاده", "ru": "Начать работу"},
    "welcome_open_tip": {"en": "Welcome guide, diagnostics & GitHub links", "fa": "راهنمای شروع، گزارش عیب‌یابی و لینک‌های پروژه", "ru": "Приветствие, диагностика и ссылки проекта"},
    "smart_rank_btn": {"en": "Smart rank", "fa": "رتبهٔ هوشمند", "ru": "Умный рейтинг"},
    "smart_rank_tip": {
        "en": "Sorted by Smart Rank (speed, loss, ping). Click to reset manual column sort.",
        "fa": "مرتب‌سازی بر اساس رتبهٔ هوشمند (سرعت، اتلاف، پینگ). برای لغو مرتب‌سازی دستی کلیک کنید.",
        "ru": "Сортировка по умному рейтингу (скорость, потери, пинг). Нажмите для сброса.",
    },
    "stat_connected_tip": {
        "en": "Click to filter Results to connected routes",
        "fa": "برای نمایش فقط مسیرهای متصل در نتایج کلیک کنید",
        "ru": "Нажмите, чтобы показать только успешные маршруты",
    },
    "stat_failed_tip": {
        "en": "Click to filter Results to failed routes",
        "fa": "برای نمایش فقط مسیرهای ناموفق در نتایج کلیک کنید",
        "ru": "Нажмите, чтобы показать только неудачные маршруты",
    },
    "stat_best_tip": {
        "en": "Click to open Best routes ranked by Smart Rank",
        "fa": "برای رفتن به تب بهترین مسیرها کلیک کنید",
        "ru": "Нажмите, чтобы открыть лучшие маршруты",
    },
    "log_search_ph": {
        "en": "Search log...",
        "fa": "جستجو در گزارش...",
        "ru": "Поиск в журнале...",
    },
    "log_filter_errors": {
        "en": "Errors",
        "fa": "خطاها",
        "ru": "Ошибки",
    },
    "sort_header_tip": {
        "en": "Click to sort · Shift+Click to multi-sort · 3rd click returns to Smart Rank",
        "fa": "کلیک: مرتب‌سازی · Shift+Click: مرتب‌سازی چندستونه · کلیک سوم: بازگشت به رتبهٔ هوشمند",
        "ru": "Клик: сортировка · Shift+Клик: по нескольким столбцам · 3-й клик: умный рейтинг",
    },
    "settings_group_about": {"en": "About & Updates", "fa": "درباره و به‌روزرسانی", "ru": "О программе и обновления"},
    "about_version_sub": {
        "en": "Free & open-source · AGPL-3.0 License · SHA-256 verified updates",
        "fa": "رایگان و متن‌باز · لایسنس AGPL-3.0 · آپدیت امن با تأیید SHA-256",
        "ru": "Открытый исходный код · Лицензия AGPL-3.0 · Обновления с SHA-256",
    },
    "check_updates_btn": {"en": "Check for updates", "fa": "بررسی آپدیت", "ru": "Проверить обновления"},
    "check_updates_btn_tip": {
        "en": "Check GitHub Releases for a newer version",
        "fa": "بررسی انتشار نسخهٔ جدید در گیت‌هاب",
        "ru": "Проверить наличие новой версии на GitHub",
    },
    "update_capsule_dl_pct": {
        "en": "Downloading {v} · {pct}%",
        "fa": "دانلود {v} · {pct}%",
        "ru": "Загрузка {v} · {pct}%",
    },
    "update_capsule_verifying": {
        "en": "Verifying {v}…",
        "fa": "بررسی امنیتی {v}…",
        "ru": "Проверка {v}…",
    },
    "update_capsule_ready": {
        "en": "Update ready · {v}",
        "fa": "آپدیت آماده · {v}",
        "ru": "Готово · {v}",
    },
    "update_capsule_ready_tip": {
        "en": "Update {v} downloaded and verified — click to view notes or restart",
        "fa": "نسخهٔ {v} دانلود و تأیید شد — برای مشاهدهٔ تغییرات یا راه‌اندازی مجدد کلیک کنید",
        "ru": "Обновление {v} скачано и проверено — нажмите для перезапуска",
    },
    "update_sim_done": {
        "en": "Auto-update preview complete — in a real release, TunnelScout now installs silently and restarts.",
        "fa": "تست آپدیت خودکار با موفقیت انجام شد — در انتشار واقعی، نصاب بی‌صدا اجرا و برنامه ری‌استارت می‌شود.",
        "ru": "Тест автообновления завершён — в реальном релизе запускается тихая установка и перезапуск.",
    },
    "cli_auto_placeholder": {
        "en": "Auto-detect ({p})",
        "fa": "تشخیص خودکار ({p})",
        "ru": "Автоопределение ({p})",
    },
    "update_modal_sub_auto": {
        "en": "Downloads in the background and verifies SHA-256 before installing.",
        "fa": "در پس‌زمینه دانلود می‌شود و پیش از نصب با SHA-256 بررسی امنیتی می‌شود.",
        "ru": "Скачивается в фоне и проверяется по SHA-256 перед установкой.",
    },
    "update_modal_sub_manual": {
        "en": "Download the new release directly from GitHub Releases.",
        "fa": "نسخهٔ تازه را مستقیم از صفحهٔ انتشارات گیت‌هاب دریافت کنید.",
        "ru": "Скачайте новую версию напрямую со страницы релизов GitHub.",
    },
    "update_whats_new": {"en": "WHAT'S NEW", "fa": "تغییرات نسخهٔ جدید", "ru": "ЧТО НОВОГО"},
    "update_no_notes": {
        "en": "Performance improvements, bug fixes, and updated reliability.",
        "fa": "بهبود عملکرد، رفع ایرادات و افزایش پایداری.",
        "ru": "Улучшения производительности, исправления ошибок и стабильность.",
    },
    "update_later": {"en": "Later", "fa": "بعداً", "ru": "Позже"},
    "update_dl_install": {"en": "Download & Install", "fa": "دانلود و نصب", "ru": "Скачать и установить"},
    "update_bg_btn": {"en": "Run in background", "fa": "ادامه در پس‌زمینه", "ru": "В фоновом режиме"},
    "update_dl_progress": {
        "en": "Downloading… {done:.1f} / {total:.1f} MB ({pct}%)",
        "fa": "در حال دانلود… {done:.1f} از {total:.1f} مگابایت ({pct}%)",
        "ru": "Загрузка… {done:.1f} / {total:.1f} МБ ({pct}%)",
    },
    "update_dl_progress_unknown": {
        "en": "Downloading… {done:.1f} MB",
        "fa": "در حال دانلود… {done:.1f} مگابایت",
        "ru": "Загрузка… {done:.1f} МБ",
    },
    "update_verifying_sha": {
        "en": "Verifying SHA-256 checksum…",
        "fa": "در حال بررسی امنیتی SHA-256…",
        "ru": "Проверка контрольной суммы SHA-256…",
    },
    "update_retry": {"en": "Retry", "fa": "تلاش دوباره", "ru": "Повторить"},

    # --- Feedback ---
    "feedback_btn": {"en": "Feedback", "fa": "ارسال نظر", "ru": "Отзыв"},
    "feedback_tip": {"en": "Send feedback or report a bug", "fa": "ارسال نظر، پیشنهاد یا گزارش باگ", "ru": "Отправить отзыв или сообщить об ошибке"},
    "feedback_type_idea": {"en": "Idea", "fa": "پیشنهاد", "ru": "Идея"},
    "feedback_type_bug": {"en": "Bug", "fa": "گزارش خطا", "ru": "Ошибка"},
    "feedback_type_other": {"en": "Question", "fa": "پرسش", "ru": "Вопрос"},
    "feedback_title": {"en": "Send feedback", "fa": "ارسال نظر یا پیشنهاد", "ru": "Отправить отзыв"},
    "feedback_hint": {
        "en": "No GitHub account needed — your note goes straight to the maintainer on Telegram.",
        "fa": "نیازی به اکانت گیت‌هاب نیست — پیام شما مستقیم به تلگرام سازنده ارسال می‌شود.",
        "ru": "Аккаунт GitHub не нужен — сообщение придёт напрямую автору в Telegram.",
    },
    "feedback_msg_label": {"en": "Your message or bug report", "fa": "پیام، پیشنهاد یا گزارش باگ", "ru": "Сообщение или ошибка"},
    "feedback_contact_label": {"en": "Telegram @username or email (optional)", "fa": "آیدی تلگرام یا ایمیل برای پاسخ (اختیاری)", "ru": "Telegram @username или email (необязательно)"},
    "feedback_send": {"en": "Send", "fa": "ارسال", "ru": "Отправить"},
    "feedback_sending": {"en": "Sending…", "fa": "در حال ارسال…", "ru": "Отправка…"},
    "feedback_empty": {"en": "Write a short message before sending.", "fa": "لطفاً ابتدا پیام خود را بنویسید.", "ru": "Напишите сообщение перед отправкой."},
    "feedback_sent": {"en": "Feedback sent — thank you!", "fa": "پیام شما ارسال شد — ممنون!", "ru": "Отзыв отправлен — спасибо!"},
    "feedback_failed": {"en": "Could not send right now. Connect VPN or use GitHub Issues.", "fa": "الان ارسال نشد. با VPN امتحان کنید یا در گیت‌هاب بنویسید.", "ru": "Не удалось отправить. Попробуйте через VPN или GitHub Issues."},

    # --- Progress / stats / hero ---
    "skipped": {"en": "skipped", "fa": "رد شد", "ru": "пропущено"},
    "failed_lc": {"en": "failed", "fa": "ناموفق", "ru": "ошибка"},
    "tests_queued": {"en": "{n} tests queued", "fa": "{n} تست در صف", "ru": "Тестов в очереди: {n}"},
    "press_start": {"en": "Press Start or Ctrl+Enter", "fa": "روی «شروع» بزنید یا Ctrl+Enter", "ru": "Нажмите «Старт» или Ctrl+Enter"},
    "test_progress": {"en": "Test {i} of {total} · {pct}%", "fa": "تست {i} از {total} · {pct}%", "ru": "Тест {i} из {total} · {pct}%"},
    "preparing": {"en": "Preparing the test queue…", "fa": "در حال آماده‌سازی صف تست…", "ru": "Подготовка очереди тестов…"},
    "manual_connection": {"en": "Manual connection", "fa": "اتصال دستی", "ru": "Ручное подключение"},
    "elapsed": {"en": "{t} elapsed", "fa": "{t} گذشته", "ru": "прошло {t}"},
    "time_left": {"en": "about {left} left · {elapsed}", "fa": "حدود {left} مانده · {elapsed}", "ru": "осталось около {left} · {elapsed}"},
    "estimating": {"en": "estimating time left · {elapsed}", "fa": "در حال تخمین زمان باقی‌مانده · {elapsed}", "ru": "оценка оставшегося времени · {elapsed}"},
    "ping_detail": {"en": "min {a} · max {b} · loss {c}%", "fa": "کمترین {a} · بیشترین {b} · اتلاف {c}%", "ru": "мин {a} · макс {b} · потери {c}%"},
    "no_reply": {"en": "no reply", "fa": "بدون پاسخ", "ru": "нет ответа"},
    "best_route_caption": {"en": "Best route", "fa": "بهترین مسیر", "ru": "Лучший маршрут"},
    "connected_route_caption": {"en": "Connected", "fa": "متصل", "ru": "Подключено"},
    "ping": {"en": "Ping", "fa": "پینگ", "ru": "Пинг"},
    "loss": {"en": "Loss", "fa": "اتلاف", "ru": "Потери"},
    "connect_time": {"en": "Connect", "fa": "زمان اتصال", "ru": "Подключение"},
    "connect_btn": {"en": "Connect", "fa": "اتصال", "ru": "Подключить"},
    "stat_connected": {"en": "Connected", "fa": "متصل", "ru": "Подключено"},
    "stat_failed": {"en": "Failed", "fa": "ناموفق", "ru": "Неудачно"},
    "stat_rate": {"en": "Success rate", "fa": "درصد موفقیت", "ru": "Успешность"},
    "stat_best": {"en": "Best ping", "fa": "بهترین پینگ", "ru": "Лучший пинг"},
    "stat_avg": {"en": "Avg connect", "fa": "میانگین زمان اتصال", "ru": "Ср. подключение"},

    # --- Results & tables ---
    "tab_results": {"en": "Results", "fa": "نتایج", "ru": "Результаты"},
    "tab_best": {"en": "Best routes", "fa": "بهترین مسیرها", "ru": "Лучшие"},
    "tab_log": {"en": "Log", "fa": "گزارش", "ru": "Журнал"},
    "tab_starred": {"en": "★ Starred", "fa": "★ ستاره‌شده", "ru": "★ Избранное"},
    "menu_test_n": {"en": "Test selected ({n})", "fa": "تست انتخاب‌شده‌ها ({n})", "ru": "Тестировать выбранные ({n})"},
    "menu_star": {"en": "Star this route", "fa": "ستاره کردن این مسیر", "ru": "В избранное"},
    "menu_unstar": {"en": "Unstar this route", "fa": "برداشتن ستاره", "ru": "Убрать из избранного"},
    "menu_star_n": {"en": "Star selected ({n})", "fa": "ستاره‌دار کردن انتخاب‌ها ({n})", "ru": "В избранное ({n})"},
    "menu_unstar_n": {"en": "Unstar selected ({n})", "fa": "برداشتن ستارهٔ انتخاب‌ها ({n})", "ru": "Убрать из избранного ({n})"},
    "starred_empty": {
        "en": "No starred routes yet — right-click a result row, or use the star on the best-route card.",
        "fa": "هنوز مسیری ستاره نشده — روی یک ردیف نتیجه راست‌کلیک کن، یا از ستارهٔ کارت بهترین مسیر استفاده کن.",
        "ru": "Избранных маршрутов пока нет — щёлкните правой кнопкой по строке или используйте звезду на карточке.",
    },
    "favourite_no_route": {
        "en": "This server was starred without a route; connect to it from the results table.",
        "fa": "این سرور بدون مسیر ستاره شده؛ از جدول نتایج به آن وصل شو.",
        "ru": "Сервер сохранён без маршрута; подключитесь к нему из таблицы результатов.",
    },
    "search_results": {"en": "Search city, country, protocol…", "fa": "جستجوی شهر، کشور، پروتکل…", "ru": "Поиск…"},
    "search_tip": {"en": "Filter the results  (Ctrl+F)", "fa": "فیلتر نتایج  (Ctrl+F)", "ru": "Фильтр результатов  (Ctrl+F)"},
    "filter_all": {"en": "All", "fa": "همه", "ru": "Все"},
    "filter_connected": {"en": "Connected", "fa": "متصل", "ru": "Успех"},
    "filter_failed": {"en": "Failed", "fa": "ناموفق", "ru": "Сбои"},
    "col_location": {"en": "Location", "fa": "مکان", "ru": "Локация"},
    "col_country": {"en": "Country", "fa": "کشور", "ru": "Страна"},
    "col_route": {"en": "Route", "fa": "مسیر", "ru": "Маршрут"},
    "col_result": {"en": "Result", "fa": "نتیجه", "ru": "Результат"},
    "col_connect": {"en": "Connect", "fa": "اتصال", "ru": "Подкл."},
    "col_ping": {"en": "Ping", "fa": "پینگ", "ru": "Пинг"},
    "col_loss": {"en": "Loss", "fa": "اتلاف", "ru": "Потери"},
    "today_at": {"en": "Today {hm}", "fa": "امروز {hm}", "ru": "Сегодня {hm}"},
    "col_speed": {"en": "Speed", "fa": "سرعت", "ru": "Скорость"},
    "hero_elapsed": {"en": "Elapsed", "fa": "زمان سپری‌شده", "ru": "Прошло"},
    "hero_last_ping": {"en": "Last ping", "fa": "آخرین پینگ", "ru": "Прошл. пинг"},
    "hero_last_speed": {"en": "Last speed", "fa": "آخرین سرعت", "ru": "Прошл. скорость"},
    "hero_eta": {"en": "Est. left", "fa": "زمان باقی‌مانده", "ru": "Осталось"},
    "hero_eta_tip": {
        "en": "Estimated from ~{s}s average per test",
        "fa": "تخمین بر اساس میانگین ~{s} ثانیه برای هر تست",
        "ru": "Оценка по среднему времени ~{s} с на тест",
    },
    "col_tested": {"en": "Tested", "fa": "آخرین تست", "ru": "Проверено"},
    "never_tested": {"en": "never", "fa": "هرگز", "ru": "никогда"},
    "status_SUCCESS": {"en": "Connected", "fa": "متصل شد", "ru": "Подключено"},
    "status_FAILURE": {"en": "Timed out", "fa": "پایان مهلت", "ru": "Тайм-аут"},
    "status_INVALID_LOC": {"en": "Unavailable", "fa": "ناموجود", "ru": "Недоступно"},
    "status_DROPPED": {"en": "Dropped", "fa": "افتاد", "ru": "Обрыв"},
    "status_CLI_STUCK": {"en": "VPN stuck", "fa": "وایند گیر کرد", "ru": "VPN завис"},
    "reason_handshake_blocked": {"en": "Handshake blocked", "fa": "انسداد هندشیک", "ru": "Блокировка рукопожатия"},
    "reason_dns_timeout": {"en": "DNS timeout", "fa": "خطای DNS", "ru": "Тайм-аут DNS"},
    "reason_network_interference": {"en": "DPI interference", "fa": "اختلال DPI", "ru": "Вмешательство сети"},
    "reason_auth_failed": {"en": "Auth failed", "fa": "خطای احراز هویت", "ru": "Ошибка авторизации"},
    "reason_server_unavailable": {"en": "Unavailable", "fa": "ناموجود", "ru": "Недоступно"},
    "reason_engine_error": {"en": "Engine error", "fa": "خطای موتور VPN", "ru": "Ошибка движка"},
    "reason_connect_timeout": {"en": "Client timeout", "fa": "اتمام مهلت کلاینت", "ru": "Тайм-аут клиента"},
    "reason_wrong_server": {"en": "Wrong server", "fa": "سرور اشتباه", "ru": "Другой сервер"},
    "reason_tunnel_reset": {"en": "Tunnel reset", "fa": "ریست تونل", "ru": "Сброс туннеля"},
    "reason_tunnel_dropped": {"en": "Tunnel dropped", "fa": "افتادن تونل", "ru": "Туннель оборвался"},
    "reason_quality_slow": {"en": "Slow speed", "fa": "سرعت پایین", "ru": "Низкая скорость"},
    "smart_probe": {"en": "Smart Probe", "fa": "اسکن هوشمند", "ru": "Умный подбор"},
    "smart_probe_tip": {
        "en": "Test every protocol & port on up to 3 servers first, then keep only what works.",
        "fa": "ابتدا همهٔ پروتکل‌ها و پورت‌ها را روی حداکثر ۳ سرور تست می‌کند و فقط موارد سالم را نگه می‌دارد.",
        "ru": "Проверит все протоколы и порты на 1–3 серверах и оставит только рабочие.",
    },
    "probe_done": {"en": "Smart Probe found {n} working route(s) and updated Protocols.", "fa": "اسکن هوشمند {n} مسیر سالم پیدا کرد و پروتکل‌ها را به‌روز کرد.", "ru": "Найдено рабочих маршрутов: {n}; список протоколов обновлён."},
    "probe_stopped": {"en": "Smart Probe stopped; protocol settings left unchanged.", "fa": "اسکن هوشمند متوقف شد؛ تنظیمات پروتکل بدون تغییر ماند.", "ru": "Подбор остановлен; настройки протоколов не изменены."},
    "probe_none": {
        "en": "Smart Probe found no working routes — try Quick Find to rotate across more servers.",
        "fa": "اسکن هوشمند مسیر سالمی پیدا نکرد — «جست‌وجوی سریع» را امتحان کنید تا سرورهای بیشتری تست شوند.",
        "ru": "Рабочих маршрутов не найдено — попробуйте «Быстрый поиск» для проверки других серверов.",
    },
    "quick_find": {"en": "Quick Find", "fa": "جست‌وجوی سریع", "ru": "Быстрый поиск"},
    "quick_find_tip": {
        "en": "Find a server that works on this network and stay connected, in one step. Searches every server, ignoring your location selection and filters.",
        "fa": "در یک قدم سروری پیدا می‌کند که روی این شبکه کار می‌کند و متصل می‌ماند. همهٔ سرورها را می‌گردد و انتخاب مکان و فیلترها را نادیده می‌گیرد.",
        "ru": "Найдёт рабочий в этой сети сервер и останется подключённым — за один шаг. Ищет по всем серверам, игнорируя выбранные локации и фильтры.",
    },
    "quick_free_hint": {
        "en": "This Windscribe account can only use free servers, and none of them worked.",
        "fa": "هیچ سرور رایگانی کار نکرد. «فقط سرورهای رایگان» را روشن کن.",
        "ru": "Ни один бесплатный сервер не подошёл. Включите «Только бесплатные».",
    },
    "best_per_country": {"en": "Best per country", "fa": "بهترینِ هر کشور", "ru": "Лучший по стране"},
    "support_report": {"en": "Support report", "fa": "گزارش پشتیبانی", "ru": "Отчёт поддержки"},
    "locations_refreshed": {"en": "Server list refreshed: {n} servers.", "fa": "فهرست سرورها به‌روز شد: {n} سرور.", "ru": "Список серверов обновлён: {n} серверов."},
    "support_saved": {"en": "Saved support report to {f}.", "fa": "گزارش پشتیبانی در {f} ذخیره شد.", "ru": "Отчёт поддержки сохранён в {f}."},
    "support_failed": {"en": "Could not save support report: {e}", "fa": "ذخیرهٔ گزارش پشتیبانی ناموفق بود: {e}", "ru": "Не удалось сохранить отчёт: {e}"},
    "menu_connect": {"en": "Connect to {place}", "fa": "اتصال به {place}", "ru": "Подключиться к {place}"},
    "picker_needs_one": {"en": "Pick at least one server, or press Escape to keep the current set.", "fa": "حداقل یک سرور انتخاب کن، یا Escape بزن تا انتخاب فعلی بماند.", "ru": "Выберите хотя бы один сервер или нажмите Escape."},
    "this_route": {"en": "this route", "fa": "این مسیر", "ru": "этот маршрут"},
    "menu_copy_route": {"en": "Copy route", "fa": "کپی مسیر", "ru": "Копировать маршрут"},
    "menu_copy_row": {"en": "Copy row", "fa": "کپی ردیف", "ru": "Копировать строку"},
    "empty_results": {
        "en": "No results yet.\nPress Start (Ctrl+Enter) to begin testing.",
        "fa": "هنوز نتیجه‌ای نیست.\nبرای شروع تست روی «شروع» بزنید (Ctrl+Enter).",
        "ru": "Результатов пока нет.\nНажмите «Старт» (Ctrl+Enter), чтобы начать.",
    },
    "empty_filter": {"en": "Nothing matches this filter.", "fa": "موردی با این فیلتر پیدا نشد.", "ru": "По этому фильтру ничего не найдено."},
    "copied": {"en": "Copied to clipboard.", "fa": "در کلیپ‌بورد کپی شد.", "ru": "Скопировано в буфер обмена."},
    "log_copied": {"en": "Log copied to clipboard.", "fa": "گزارش در کلیپ‌بورد کپی شد.", "ru": "Журнал скопирован в буфер обмена."},

    # --- Insights ---
    "works_title": {"en": "What works here", "fa": "اینجا چه کار می‌کند", "ru": "Что здесь работает"},
    "works_sub": {"en": "Success rate by protocol", "fa": "درصد موفقیت هر پروتکل", "ru": "Успешность по протоколам"},
    "works_empty": {
        "en": "Once tests run, this shows which protocols get through on your network.",
        "fa": "پس از اجرای تست‌ها، اینجا نشان می‌دهد کدام پروتکل‌ها در شبکهٔ شما کار می‌کنند.",
        "ru": "После тестов здесь будет видно, какие протоколы проходят в вашей сети.",
    },
    "tip_one": {"en": "Tip: {names} rarely connects here. Turn it off to save time.", "fa": "پیشنهاد: {names} اینجا به‌ندرت وصل می‌شود. برای صرفه‌جویی در زمان، خاموشش کنید.", "ru": "Совет: {names} здесь почти не подключается. Отключите его, чтобы сэкономить время."},
    "tip_many": {"en": "Tip: {names} rarely connect here. Turn them off to save time.", "fa": "پیشنهاد: {names} اینجا به‌ندرت وصل می‌شوند. برای صرفه‌جویی در زمان، خاموششان کنید.", "ru": "Совет: {names} здесь почти не подключаются. Отключите их, чтобы сэкономить время."},

    # --- Scope & picker ---
    "all_servers": {"en": "All servers", "fa": "همهٔ سرورها", "ru": "Все серверы"},
    "servers_in": {"en": "{n} servers in {c} countries", "fa": "{n} سرور در {c} کشور", "ru": "Серверов: {n} · стран: {c}"},
    "servers_in_one": {"en": "{n} servers in 1 country", "fa": "{n} سرور در 1 کشور", "ru": "Серверов: {n} · стран: 1"},
    "more": {"en": " +{n} more", "fa": " و {n} مورد دیگر", "ru": " и ещё {n}"},
    "scope_math": {"en": "{s} servers × {r} routes", "fa": "{s} سرور × {r} مسیر", "ru": "{s} серв. × {r} маршр."},
    "tests_n": {"en": "{n} tests", "fa": "{n} تست", "ru": "тестов: {n}"},
    "no_list_toast": {"en": "There's no server list yet.", "fa": "هنوز فهرست سروری وجود ندارد.", "ru": "Списка серверов пока нет."},
    "update_tip": {"en": "Download the latest server list from windscribe.com.", "fa": "دانلود جدیدترین فهرست سرورها از windscribe.com.", "ru": "Загрузить актуальный список серверов с windscribe.com."},
    "current_list": {"en": "Current list: {d}", "fa": "فهرست فعلی: {d}", "ru": "Текущий список: {d}"},
    "no_list_yet": {"en": "No list downloaded yet.", "fa": "هنوز فهرستی دانلود نشده است.", "ru": "Список ещё не загружен."},
    "update_failed": {"en": "Couldn't download the server list: {e}", "fa": "دانلود فهرست سرورها ممکن نشد: {e}", "ru": "Не удалось загрузить список серверов: {e}"},
    "list_updated": {"en": "Server list updated: {n} servers in {c} countries", "fa": "فهرست سرورها به‌روز شد: {n} سرور در {c} کشور", "ru": "Список серверов обновлён: серверов — {n}, стран — {c}"},
    "changes_new": {"en": "{n} new", "fa": "{n} جدید", "ru": "новых: {n}"},
    "changes_removed": {"en": "{n} removed", "fa": "{n} حذف‌شده", "ru": "удалено: {n}"},
    "selection_gone": {
        "en": " None of your selected servers exist any more, so all servers are selected.",
        "fa": " هیچ‌کدام از سرورهای انتخاب‌شده دیگر وجود ندارند، پس همهٔ سرورها انتخاب شدند.",
        "ru": " Выбранных серверов больше нет, поэтому выбраны все серверы.",
    },
    "choose_locations": {"en": "Choose locations", "fa": "انتخاب مکان‌ها", "ru": "Выбор локаций"},
    "picker_hint": {
        "en": "Search, or browse by region. Toggle a server or country checkbox. Nothing selected means every server.",
        "fa": "جستجو کنید یا بر اساس منطقه مرور کنید. تیک یک سرور یا کل یک کشور را بزنید. اگر چیزی انتخاب نشود، همهٔ سرورها تست می‌شوند.",
        "ru": "Ищите или выбирайте по региону. Отметьте сервер или всю страну. Если ничего не выбрано, проверяются все серверы.",
    },
    "search_locations": {"en": "Search country, city or server…", "fa": "جستجوی کشور، شهر یا سرور…", "ru": "Поиск страны, города или сервера…"},
    "no_match_locations": {"en": "No locations match your search.", "fa": "مکانی با این جستجو پیدا نشد.", "ru": "По вашему запросу ничего не найдено."},
    "n_selected": {"en": "{n} of {total} servers selected", "fa": "{n} از {total} سرور انتخاب شده", "ru": "Выбрано серверов: {n} из {total}"},
    "nothing_selected": {"en": "Nothing selected · all {total} servers will be tested", "fa": "چیزی انتخاب نشده · همهٔ {total} سرور تست می‌شوند", "ru": "Ничего не выбрано · будут проверены все серверы ({total})"},
    "select_shown": {"en": "Select shown", "fa": "انتخاب موارد نمایش‌داده‌شده", "ru": "Выбрать показанные"},
    "expand_all": {"en": "Expand all", "fa": "باز کردن همه", "ru": "Развернуть все"},
    "collapse_all": {"en": "Collapse all", "fa": "بستن همه", "ru": "Свернуть все"},

    # --- Ports ---
    "ports_title": {"en": "{p} ports", "fa": "پورت‌های {p}", "ru": "Порты {p}"},
    "ports_hint": {"en": "Each selected port is tested on every server.", "fa": "هر پورت انتخاب‌شده روی همهٔ سرورها تست می‌شود.", "ru": "Каждый выбранный порт проверяется на всех серверах."},
    "select_all": {"en": "Select all", "fa": "انتخاب همه", "ru": "Выбрать все"},
    "select_none": {"en": "None", "fa": "هیچ‌کدام", "ru": "Ничего"},
    "ports_none": {"en": "none", "fa": "هیچ", "ru": "нет"},
    "ports_all": {"en": "all {n}", "fa": "همه ({n})", "ru": "все {n}"},
    "ports_some": {"en": "{a} of {b}", "fa": "{a} از {b}", "ru": "{a} из {b}"},

    # --- Profiles & presets ---
    "save_profile": {"en": "Save profile", "fa": "ذخیرهٔ پروفایل", "ru": "Сохранить профиль"},
    "save_profile_hint": {"en": "Saves locations, protocols and options under this name.", "fa": "مکان‌ها، پروتکل‌ها و گزینه‌ها با این نام ذخیره می‌شوند.", "ru": "Локации, протоколы и параметры сохраняются под этим именем."},
    "profile_name": {"en": "Profile name", "fa": "نام پروفایل", "ru": "Название профиля"},
    "profile_saved": {"en": "Profile “{n}” saved.", "fa": "پروفایل «{n}» ذخیره شد.", "ru": "Профиль «{n}» сохранён."},
    "profile_loaded": {"en": "Profile “{n}” loaded.", "fa": "پروفایل «{n}» بارگذاری شد.", "ru": "Профиль «{n}» загружен."},
    "profile_deleted": {"en": "Profile “{n}” deleted.", "fa": "پروفایل «{n}» حذف شد.", "ru": "Профиль «{n}» удалён."},
    "choose_to_delete": {"en": "Choose a saved profile to delete.", "fa": "یک پروفایل ذخیره‌شده را برای حذف انتخاب کنید.", "ru": "Выберите сохранённый профиль для удаления."},
    "delete_profile": {"en": "Delete profile", "fa": "حذف پروفایل", "ru": "Удалить профиль"},
    "delete_profile_q": {"en": "Delete profile “{n}”?", "fa": "پروفایل «{n}» حذف شود؟", "ru": "Удалить профиль «{n}»?"},
    "export_profile": {"en": "Share preset", "fa": "اشتراک‌پذیری پریست", "ru": "Поделиться пресетом"},
    "import_profile": {"en": "Load preset", "fa": "بارگذاری پریست", "ru": "Загрузить пресет"},
    "share_preset": {"en": "Share", "fa": "اشتراک", "ru": "Поделиться"},
    "load_preset": {"en": "Load", "fa": "بارگذاری", "ru": "Загрузить"},
    "export_profile_tip": {"en": "Share preset JSON (settings + optional ★ routes, strips personal data)", "fa": "اشتراک‌گذاری فایل JSON پریست (تنظیمات + مسیرهای ★ اختیاری، بدون دادهٔ شخصی)", "ru": "Экспорт пресета JSON (настройки и ★ маршруты по желанию, без личных данных)"},
    "import_profile_tip": {"en": "Load a shared preset or starred routes JSON file", "fa": "بارگذاری فایل JSON پریست یا مسیرهای ستاره‌دار", "ru": "Загрузить общий файл пресета или избранных маршрутов JSON"},
    "export_profile_include_starred_q": {
        "en": "Include your {n} ★ Starred routes in this shared preset too?\n\n(No personal data, IPs, or client favourites are included.)",
        "fa": "{n} مسیر ★ ستاره‌دار هم در این فایل اشتراکی قرار بگیرد؟\n\n(هیچ دادهٔ شخصی، IP یا علاقه‌مندی کلاینت ذخیره نمی‌شود.)",
        "ru": "Добавить ваши {n} ★ избранных маршрута в этот пресет?\n\n(Личные данные, IP и избранное клиента не включаются.)",
    },
    "profile_exported": {"en": "Exported preset “{n}” to {f}.", "fa": "پریست «{n}» در {f} ذخیره شد.", "ru": "Пресет «{n}» сохранён в {f}."},
    "profile_imported": {"en": "Loaded and applied preset “{n}”.", "fa": "پریست «{n}» بارگذاری و اعمال شد.", "ru": "Пресет «{n}» загружен и применён."},
    "profile_imported_with_starred": {"en": "Loaded preset “{n}” (+{s} ★ routes).", "fa": "پریست «{n}» با {s} مسیر ★ بارگذاری و اعمال شد.", "ru": "Пресет «{n}» и {s} ★ маршрутов загружены."},
    "profile_import_failed": {"en": "Failed to load preset: {e}", "fa": "بارگذاری پریست ناموفق بود: {e}", "ru": "Не удалось загрузить пресет: {e}"},

    # --- Validation & jobs ---
    "need_protocol": {"en": "Turn on at least one protocol with at least one port.", "fa": "دست‌کم یک پروتکل با دست‌کم یک پورت را روشن کنید.", "ru": "Включите хотя бы один протокол хотя бы с одним портом."},
    "must_be_number": {"en": "{name} must be a whole number between {a} and {b}.", "fa": "«{name}» باید عددی صحیح بین {a} و {b} باشد.", "ru": "«{name}» — целое число от {a} до {b}."},
    "name_timeout": {"en": "Connect timeout", "fa": "مهلت اتصال", "ru": "Тайм-аут подключения"},
    "name_settle": {"en": "Settle delay", "fa": "مکث پس از اتصال", "ru": "Пауза после подключения"},
    "name_pings": {"en": "Pings per test", "fa": "تعداد پینگ در هر تست", "ru": "Пингов на тест"},
    "bad_host": {"en": "Enter a valid ping host, for example 1.1.1.1.", "fa": "یک میزبان پینگ معتبر وارد کنید، مثلاً 1.1.1.1.", "ru": "Введите корректный адрес для пинга, например 1.1.1.1."},
    "start_fresh": {"en": "Start fresh?", "fa": "از نو شروع شود؟", "ru": "Начать заново?"},
    "start_fresh_q": {
        "en": "This will erase {n} stored results and start over.\n\nTurn on “Skip already tested” to keep them and continue instead.",
        "fa": "{n} نتیجهٔ ذخیره‌شده پاک می‌شود و تست از نو شروع می‌شود.\n\nبرای نگه داشتن آن‌ها و ادامهٔ کار، «رد کردن موارد تست‌شده» را روشن کنید.",
        "ru": "Сохранённые результаты ({n}) будут удалены, и тест начнётся заново.\n\nВключите «Пропускать проверенные», чтобы сохранить их и продолжить.",
    },
    "connected_to": {"en": "Connected to {x}.", "fa": "به {x} متصل شد.", "ru": "Подключено: {x}."},
    "finished_toast": {"en": "Finished: {ok} connected, {fail} failed.", "fa": "پایان: {ok} متصل، {fail} ناموفق.", "ru": "Готово: успешно — {ok}, неудачно — {fail}."},
    "finished_zero_try_qf": {
        "en": "0 working routes ({fail} failed) — try Quick Find to rotate servers and protocols.",
        "fa": "مسیر سالمی پیدا نشد ({fail} ناموفق) — «جست‌وجوی سریع» را امتحان کنید.",
        "ru": "Рабочих маршрутов: 0 (ошибок: {fail}) — попробуйте «Быстрый поиск».",
    },
    "wait_run": {"en": "Wait for the current run to finish first.", "fa": "ابتدا صبر کنید تست فعلی تمام شود.", "ru": "Сначала дождитесь окончания текущего теста."},
    "connected_via": {"en": "Connected to {w} via {r}.", "fa": "از طریق {r} به {w} متصل شد.", "ru": "Подключено к {w} через {r}."},
    "could_not_connect": {"en": "Could not connect to {w} via {r}.", "fa": "اتصال به {w} از طریق {r} ممکن نشد.", "ru": "Не удалось подключиться к {w} через {r}."},
    "disconnected": {"en": "Disconnected.", "fa": "اتصال قطع شد.", "ru": "Отключено."},
    "could_not_disconnect": {"en": "Could not disconnect.", "fa": "قطع اتصال ممکن نشد.", "ru": "Не удалось отключиться."},
    "csv_failed": {"en": "Could not save CSV. {e}", "fa": "ذخیرهٔ CSV ممکن نشد. {e}", "ru": "Не удалось сохранить CSV. {e}"},
    "exported": {"en": "Exported {n} rows to {f}", "fa": "{n} ردیف در {f} ذخیره شد", "ru": "Экспортировано строк: {n} → {f}"},
    "quit": {"en": "Quit", "fa": "خروج", "ru": "Выход"},
    "quit_q": {"en": "A test is still running. Stop it and quit?", "fa": "تستی در حال اجراست. متوقف شود و خارج شوید؟", "ru": "Тест ещё идёт. Остановить его и выйти?"},

    # --- Watchdog ---
    "watchdog_manual_disarmed": {
        "en": "Windscribe disconnected manually — auto-failover paused for this session.",
        "fa": "اتصال دستی در Windscribe قطع شد — جابه‌جایی خودکار متوقف گردید.",
        "ru": "Отключено вручную в Windscribe — автопереключение остановлено.",
    },
    "watchdog_waiting_net": {
        "en": "Base internet is offline — watchdog paused until connection returns.",
        "fa": "اینترنت پایه قطع شده است — پایش مسیر تا بازگشت اینترنت متوقف شد.",
        "ru": "Базовый интернет отключён — наблюдатель на паузе до восстановления связи.",
    },
    "watchdog_net_restored": {
        "en": "Internet restored — reconnecting to {route}",
        "fa": "اینترنت وصل شد — اتصال مجدد به {route}",
        "ru": "Интернет восстановлен — переподключение к {route}",
    },
    "watchdog_retrying_same": {
        "en": "Tunnel stalled — retrying {route} once before switching",
        "fa": "تونل قطع شد — تلاش مجدد روی {route} پیش از تغییر سرور",
        "ru": "Туннель завис — повтор {route} перед переключением",
    },
    "watchdog_exhausted": {
        "en": "No healthy backup route left in this country",
        "fa": "مسیر جایگزین سالمی در این کشور باقی نمانده است",
        "ru": "В этой стране больше нет здоровых резервных маршрутов",
    },
    "next_faster": {"en": "Switch faster", "fa": "مسیر سریع‌تر", "ru": "Быстрее"},
    "next_faster_tip": {
        "en": "Switch to the next proven faster route (skips the current connection)",
        "fa": "انتقال به بهترین مسیر سریع‌تر بعدی (مسیر فعلی نادیده گرفته می‌شود)",
        "ru": "Переключиться на следующий более быстрый проверенный маршрут",
    },
    "hero_idle_sub": {
        "en": "Scout healthy Windscribe protocols on your network in ~90s, or benchmark selected servers.",
        "fa": "بهترین پروتکل سالم ویندسکرایب را در ~۹۰ ثانیه روی اینترنت خود پیدا کنید یا سرورهای دلخواه را بسنجید.",
        "ru": "Найдите рабочий протокол Windscribe за ~90 сек. или протестируйте выбранные серверы.",
    },
    "route_auto": {"en": "Auto (active)", "fa": "خودکار (فعال)", "ru": "Авто (активные)"},
    "starred_locations_added": {
        "en": "Pinned {n} location(s) to Starred (runs across active protocols).",
        "fa": "{n} مکان به ستاره‌دارها سنجاق شد (روی پروتکل‌های فعال تست می‌شود).",
        "ru": "Закреплено локаций в Избранном: {n} (тест по активным протоколам).",
    },
    "sync_favs_tip": {
        "en": "Import favourites saved in your Windscribe app",
        "fa": "دریافت علاقه‌مندی‌های ذخیره‌شده در برنامهٔ Windscribe",
        "ru": "Импортировать избранное из клиента Windscribe",
    },

    # --- Multi-page Navigation & Settings ---
    "nav_dashboard": {"en": "Dashboard", "fa": "داشبورد", "ru": "Обзор"},
    "nav_setup": {"en": "Servers & Protocols", "fa": "سرورها و پروتکل‌ها", "ru": "Серверы и протоколы"},
    "nav_starred": {"en": "Starred", "fa": "ستاره‌دارها", "ru": "Избранное"},
    "nav_insights": {"en": "ISP Insights", "fa": "تحلیل اپراتور", "ru": "Анализ ISP"},
    "nav_logs": {"en": "Logs", "fa": "گزارش اجرا", "ru": "Журнал"},
    "nav_settings": {"en": "Settings", "fa": "تنظیمات", "ru": "Настройки"},
    "settings_group_appearance": {"en": "Appearance & Language", "fa": "ظاهر و زبان", "ru": "Внешний вид и язык"},
    "settings_group_testing": {"en": "Scouting Behaviour", "fa": "رفتار تست و اسکن", "ru": "Поведение проверки"},
    "settings_group_connection": {"en": "Connection, Watchdog & Tray", "fa": "اتصال، نگهبان و اجرای پس‌زمینه", "ru": "Соединение и авто-резерв"},
    "settings_group_engine": {"en": "Timing, Windscribe CLI & Docker", "fa": "زمان‌بندی، مسیر CLI و Docker", "ru": "Тайминги, CLI и Docker"},

    # --- Hero v2.0 Live State Captions ---
    "cap_disconnecting": {"en": "Disconnecting…", "fa": "در حال قطع اتصال…", "ru": "Отключение…"},
    "cap_disconnected_ready": {"en": "Not connected · Ready to scout", "fa": "قطع · آمادهٔ اسکن", "ru": "Не подключено · Готов к тесту"},
    "cap_best_disconnected": {"en": "Not connected · Best proven route", "fa": "قطع · بهترین مسیر تست‌شده", "ru": "Не подключено · Лучший маршрут"},
    "cap_connected_active": {"en": "Connected · Tunnel active", "fa": "متصل · تونل برقرار است", "ru": "Подключено · Туннель активен"},
    "hero_footer_connected": {
        "en": "Tunnel active — double-click any route below to switch instantly.",
        "fa": "تونل فعال است — برای جابه‌جایی سریع، روی هر مسیر در جدول دوبار کلیک کنید.",
        "ru": "Туннель активен — дважды нажмите на любой маршрут ниже для переключения.",
    },
    "hero_footer_best": {
        "en": "Best proven route ready — press Connect to open tunnel, or Quick Find to re-scout.",
        "fa": "بهترین مسیر آمادهٔ اتصال است — روی اتصال بزنید یا جست‌وجوی سریع را اجرا کنید.",
        "ru": "Лучший маршрут готов — нажмите Подключить или Быстрый поиск.",
    },
    "hero_footer_idle": {
        "en": "Press Quick Find for a ~90s protocol scan, or Start for a full benchmark.",
        "fa": "برای اسکن ~۹۰ ثانیه‌ای پروتکل‌ها روی جست‌وجوی سریع یا برای تست کامل روی شروع بزنید.",
        "ru": "Нажмите Быстрый поиск для проверки за ~90 сек. или Старт для полного теста.",
    },
    "dock_ip": {"en": "IP", "fa": "آی‌پی", "ru": "IP"},
    "dock_data": {"en": "Data", "fa": "حجم", "ru": "Трафик"},
    "fw_short_on": {"en": "FW On", "fa": "فایروال ✓", "ru": "FW вкл"},
    "fw_short_off": {"en": "Firewall", "fa": "فایروال", "ru": "Брандм."},
    "rotate_short": {"en": "Rotate IP", "fa": "تغییر IP", "ru": "Новый IP"},
}
