"""Unit tests for i18n parity, v1->v2 config migration, and sanitized preset sharing."""

from __future__ import annotations

import json
import string

from tunnelscout.core import config, i18n


def test_all_i18n_keys_have_en_fa_ru_and_matching_placeholders():
    fmt = string.Formatter()
    for key, entry in i18n.STRINGS.items():
        assert set(entry.keys()) >= {"en", "fa", "ru"}, f"{key} missing language"
        en_fields = {f for _, f, _, _ in fmt.parse(entry["en"]) if f is not None}
        for lang in ("fa", "ru"):
            fields = {f for _, f, _, _ in fmt.parse(entry[lang]) if f is not None}
            assert fields == en_fields, f"{key} placeholder mismatch in {lang}: {fields} vs {en_fields}"
    assert i18n.ltr("stealth:443") == "stealth:443"
    i18n.set_language("fa")
    assert i18n.ltr("stealth:443") == "\u2066stealth:443\u2069"
    i18n.set_language("en")


def test_config_migrates_v1_8_and_preserves_user_data(tmp_path):
    cfg_file = tmp_path / "config.json"
    cfg_file.write_text(
        json.dumps(
            {
                "defaults_version": 1,
                "theme": "dark",
                "high_contrast": False,
                "saved_profiles": {"Home": {"timeout": "20"}},
                "last_settings": {
                    "timeout": "18",
                    "parallel_workers": 99,
                    "starred_routes": [{"city": "Vienna", "node": "Freud", "country": "Austria", "proto": "ikev2", "port": 500}],
                },
                "install_id": "ts-keep1234",
            }
        ),
        encoding="utf-8",
    )
    mgr = config.ConfigManager(cfg_file)
    loaded = mgr.load()
    assert loaded["defaults_version"] == config.DEFAULTS_VERSION
    assert loaded["theme"] == "velvet"
    assert loaded["install_id"] == "ts-keep1234"
    assert loaded["saved_profiles"]["Home"]["timeout"] == "20"
    assert loaded["last_settings"]["parallel_workers"] == 4
    assert len(loaded["last_settings"]["starred_routes"]) == 1


def test_shared_preset_strips_personal_data_and_imports_cross_format():
    raw_settings = {
        "timeout": "18",
        "quality_check": True,
        "client_favourites": ["SecretHome"],
        "cli_path": "C:/Users/secret/windscribe-cli.exe",
        "client_id": "secret-id",
        "minimize_to_tray": True,
        "parallel_workers": 10,
        "priority_order": ["stealth", "wstunnel"],
        "protocols": {"stealth": {"enabled": True, "ports": {"443": True}}},
    }
    payload = config.ConfigManager.build_shared_preset_payload(
        "Irancell",
        raw_settings,
        starred_routes=[{"city": "Tirana", "node": "Besa", "country": "Albania", "proto": "wstunnel", "port": 443}],
    )
    s = payload["settings"]
    for forbidden in ("client_favourites", "cli_path", "client_id", "minimize_to_tray"):
        assert forbidden not in s
    assert s["parallel_workers"] == 4

    existing = {"Irancell": {}}
    name, clean, stars = config.ConfigManager.parse_imported_payload(payload, existing)
    assert name == "Irancell (2)"
    assert clean is not None and clean["timeout"] == "18"
    assert len(stars) == 1 and stars[0]["city"] == "Tirana"

    # Bare starred-routes.json
    name2, clean2, stars2 = config.ConfigManager.parse_imported_payload(
        {"starred_routes": [{"city": "Miami", "node": "Vice", "country": "US East", "proto": "ikev2", "port": 500}]},
        existing,
    )
    assert name2 is None and clean2 is None and len(stars2) == 1
