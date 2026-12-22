"""SQLite WAL storage for test results, physical network profiles, ISP advisory cache, and CSV export."""

from __future__ import annotations

import csv
import datetime
import json
import os
import shutil
import sqlite3
import threading
from pathlib import Path
from typing import Any, Callable

COLUMNS = (
    "id",
    "location",
    "city",
    "country",
    "protocol",
    "port",
    "status",
    "duration",
    "ping",
    "packet_loss",
    "profile_name",
    "timestamp",
    "reason",
    "net_fp",
    "speed_mbps",
)

TESTS_SCHEMA = """
    CREATE TABLE IF NOT EXISTS tests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        location TEXT,
        city TEXT,
        country TEXT,
        protocol TEXT,
        port INTEGER,
        status TEXT,
        duration REAL,
        ping REAL,
        packet_loss REAL,
        profile_name TEXT,
        timestamp TEXT,
        reason TEXT DEFAULT '',
        net_fp TEXT DEFAULT '',
        speed_mbps REAL,
        UNIQUE(location, city, country, protocol, port, net_fp)
    )
"""

NETWORKS_SCHEMA = """
    CREATE TABLE IF NOT EXISTS networks (
        net_fp TEXT PRIMARY KEY,
        label TEXT NOT NULL DEFAULT '',
        isp TEXT NOT NULL DEFAULT '',
        asn TEXT NOT NULL DEFAULT '',
        country TEXT NOT NULL DEFAULT '',
        city TEXT NOT NULL DEFAULT '',
        iface_hint TEXT NOT NULL DEFAULT '',
        first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL
    )
"""

ADVISORY_SCHEMA = """
    CREATE TABLE IF NOT EXISTS advisory_cache (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        fetched_at TEXT NOT NULL,
        payload_json TEXT NOT NULL
    )
"""


class DatabaseManager:
    """Thread-safe SQLite store and CSV exporter for TunnelScout v2."""

    EXPORT_COLUMNS = [
        "city",
        "location",
        "country",
        "protocol",
        "port",
        "status",
        "duration",
        "ping",
        "packet_loss",
        "speed_mbps",
        "profile_name",
        "net_fp",
        "timestamp",
        "reason",
    ]

    def __init__(
        self,
        db_file: Path | str = "windscribe_results.db",
        reports_dir: Path | str = "reports",
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.db_file = str(db_file)
        self.reports_dir = Path(reports_dir)
        self._on_error = on_error
        self.lock = threading.RLock()
        if self.db_file != ":memory:":
            Path(self.db_file).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_file, check_same_thread=False)
        self.cursor = self.conn.cursor()
        self.cursor.execute("PRAGMA busy_timeout=5000")
        self._init_schema()

    def close(self) -> None:
        with self.lock:
            try:
                self.conn.close()
            except Exception:
                pass

    def _init_schema(self) -> None:
        with self.lock:
            self.cursor.execute(TESTS_SCHEMA)
            self.conn.commit()
            cols = {r[1] for r in self.cursor.execute("PRAGMA table_info(tests)").fetchall()}
            for col_name, col_def in (
                ("packet_loss", "REAL"),
                ("reason", "TEXT DEFAULT ''"),
                ("net_fp", "TEXT DEFAULT ''"),
                ("speed_mbps", "REAL"),
            ):
                if col_name not in cols:
                    self.cursor.execute(f"ALTER TABLE tests ADD COLUMN {col_name} {col_def}")
                    self.conn.commit()

            if not self._unique_covers_net_fp():
                self._rebuild_with_network_key()

            self.cursor.execute(NETWORKS_SCHEMA)
            net_cols = {r[1] for r in self.cursor.execute("PRAGMA table_info(networks)").fetchall()}
            if "asn" not in net_cols:
                self.cursor.execute("ALTER TABLE networks ADD COLUMN asn TEXT NOT NULL DEFAULT ''")
                self.conn.commit()
            self.cursor.execute(ADVISORY_SCHEMA)
            try:
                self.cursor.execute("PRAGMA journal_mode=WAL")
                self.cursor.execute("PRAGMA synchronous=NORMAL")
            except Exception:
                pass
            self.cursor.execute("CREATE INDEX IF NOT EXISTS idx_tests_status_ping ON tests(status, ping)")
            self.cursor.execute("CREATE INDEX IF NOT EXISTS idx_tests_net_fp ON tests(net_fp)")
            self.cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_tests_route_ts "
                "ON tests(city, location, country, protocol, port, timestamp)"
            )
            self.conn.commit()

    def _unique_covers_net_fp(self) -> bool:
        for row in self.cursor.execute("PRAGMA index_list(tests)").fetchall():
            name, unique = row[1], row[2]
            if not unique:
                continue
            cols = [r[2] for r in self.cursor.execute(f"PRAGMA index_info('{name}')")]
            if "net_fp" in cols:
                return True
        return False

    def _rebuild_with_network_key(self) -> None:
        if self.db_file and not self.db_file.startswith(":memory:"):
            backup = self.db_file + ".pre-v2.bak"
            try:
                if not os.path.exists(backup):
                    shutil.copy2(self.db_file, backup)
            except OSError:
                pass
        cols = ", ".join(COLUMNS)
        select_cols = ", ".join("COALESCE(net_fp, '')" if c == "net_fp" else c for c in COLUMNS)
        self.cursor.execute("ALTER TABLE tests RENAME TO tests_old")
        self.cursor.execute(TESTS_SCHEMA)
        self.cursor.execute(f"INSERT INTO tests ({cols}) SELECT {select_cols} FROM tests_old")
        self.cursor.execute("DROP TABLE tests_old")
        self.conn.commit()

    # ---------------- Test results ----------------
    def record_result(
        self,
        location: str,
        city: str,
        country: str,
        proto: str,
        port: int,
        status: str,
        duration: float,
        ping: float | None,
        loss: float | None,
        profile_name: str,
        reason: str = "",
        net_fp: str = "",
        speed_mbps: float | None = None,
    ) -> bool:
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self.lock:
            try:
                self.cursor.execute(
                    """
                    INSERT OR REPLACE INTO tests
                    (location, city, country, protocol, port, status, duration, ping,
                     packet_loss, profile_name, timestamp, reason, net_fp, speed_mbps)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        location,
                        city,
                        country,
                        proto,
                        int(port),
                        status,
                        round(float(duration or 0.0), 2),
                        ping,
                        loss,
                        profile_name,
                        timestamp,
                        reason or "",
                        net_fp or "",
                        speed_mbps,
                    ),
                )
                self.conn.commit()
                return True
            except Exception as exc:
                if self._on_error:
                    self._on_error(f"DB ERROR: {exc}")
                return False

    def get_row_count(self) -> int | None:
        with self.lock:
            try:
                self.cursor.execute("SELECT COUNT(*) FROM tests")
                row = self.cursor.fetchone()
                return int(row[0]) if row else 0
            except Exception:
                return None

    def count_results(self, net_fp: str | None = None) -> int:
        with self.lock:
            try:
                if net_fp:
                    self.cursor.execute("SELECT COUNT(*) FROM tests WHERE net_fp=?", (net_fp,))
                else:
                    self.cursor.execute("SELECT COUNT(*) FROM tests")
                row = self.cursor.fetchone()
                return int(row[0]) if row else 0
            except Exception:
                return 0

    def clear_results(self, net_fp: str | None = None) -> None:
        with self.lock:
            if net_fp:
                self.cursor.execute("DELETE FROM tests WHERE net_fp=?", (net_fp,))
            else:
                self.cursor.execute("DELETE FROM tests")
            self.conn.commit()

    def tested_route_keys(self, net_fp: str | None = None) -> set[tuple[str, str, str, str, int]]:
        sql = "SELECT location, city, country, protocol, port FROM tests WHERE status <> 'CLI_STUCK'"
        args: list[Any] = []
        if net_fp:
            sql += " AND net_fp=?"
            args.append(net_fp)
        with self.lock:
            self.cursor.execute(sql, args)
            return {(loc or "", city, country, proto, int(port)) for loc, city, country, proto, port in self.cursor.fetchall()}

    def fetch_all_results(self) -> list[dict[str, Any]]:
        """Return all stored result rows as normalized dicts ordered by insertion/update id."""
        with self.lock:
            self.cursor.execute(
                """
                SELECT id, city, location, country, protocol, port, status, duration,
                       ping, packet_loss, reason, net_fp, speed_mbps, timestamp
                FROM tests
                ORDER BY id
                """
            )
            out: list[dict[str, Any]] = []
            for (
                row_id,
                city,
                loc,
                country,
                proto,
                port,
                status,
                dur,
                ping,
                loss,
                reason,
                net_fp,
                speed_mbps,
                ts,
            ) in self.cursor.fetchall():
                out.append(
                    {
                        "id": row_id,
                        "city": city,
                        "node": loc or "",
                        "country": country,
                        "proto": proto,
                        "port": int(port or 0),
                        "status": status,
                        "duration": dur or 0.0,
                        "ping": ping,
                        "loss": loss,
                        "reason": reason or "",
                        "net_fp": net_fp or "",
                        "speed_mbps": speed_mbps,
                        "tested_at": ts or "",
                    }
                )
            return out

    def fetch_best_for_network(self, net_fp: str = "", limit: int = 25) -> list[dict[str, Any]]:
        with self.lock:
            try:
                self.cursor.execute(
                    """
                    SELECT city, location, country, protocol, port, ping, packet_loss,
                           duration, speed_mbps, net_fp
                    FROM tests
                    WHERE status = 'SUCCESS' AND ping IS NOT NULL
                    ORDER BY
                        CASE WHEN ? <> '' AND net_fp = ? THEN 0 ELSE 1 END,
                        CASE WHEN packet_loss IS NOT NULL AND packet_loss > 35 THEN 1 ELSE 0 END,
                        CASE
                            WHEN speed_mbps >= 0.5 THEN 0
                            WHEN speed_mbps IS NULL THEN 1
                            ELSE 2
                        END,
                        COALESCE(packet_loss, 0) ASC,
                        ping ASC,
                        COALESCE(speed_mbps, 0) DESC
                    LIMIT ?
                    """,
                    (net_fp or "", net_fp or "", max(1, int(limit or 25))),
                )
                return [
                    {
                        "city": city,
                        "node": loc or "",
                        "country": country,
                        "proto": proto,
                        "port": int(port),
                        "ping": ping,
                        "loss": loss,
                        "duration": dur or 0.0,
                        "speed_mbps": spd,
                        "net_fp": fp or "",
                    }
                    for city, loc, country, proto, port, ping, loss, dur, spd, fp in self.cursor.fetchall()
                ]
            except Exception:
                return []

    def clear_db(self) -> None:
        with self.lock:
            self.cursor.execute("DELETE FROM tests")
            self.conn.commit()

    def export_to_csv(self, current_profile_name: str = "Manual") -> tuple[int, str]:
        try:
            self.reports_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return -1, f"Failed to create directory: {exc}"

        max_id = 0
        for p in self.reports_dir.iterdir():
            if p.suffix == ".csv":
                head = p.name.split("_")[0]
                if head.isdigit():
                    max_id = max(max_id, int(head))

        ts = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        safe_profile = "".join(c for c in current_profile_name if c.isalnum() or c in (" ", "-", "_")).strip()
        safe_profile = safe_profile.replace(" ", "_") or "Manual"
        csv_file = self.reports_dir / f"{max_id + 1}_{safe_profile}_{ts}.csv"

        with self.lock:
            self.cursor.execute(f"SELECT {', '.join(self.EXPORT_COLUMNS)} FROM tests ORDER BY id")
            rows = self.cursor.fetchall()

        try:
            with open(csv_file, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(self.EXPORT_COLUMNS)
                writer.writerows(rows)
            return len(rows), str(csv_file)
        except PermissionError:
            return -1, "File Open Error - Close the file if open."
        except OSError as exc:
            return -1, f"Could not write the report: {exc}"

    # ---------------- Networks registry ----------------
    def upsert_network(
        self,
        net_fp: str,
        *,
        label: str | None = None,
        isp: str = "",
        asn: str = "",
        country: str = "",
        city: str = "",
        iface_hint: str = "",
        replace_isp: bool = False,
    ) -> None:
        if not net_fp:
            return
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self.lock:
            self.cursor.execute(
                "SELECT label, isp, asn, country, city, iface_hint FROM networks WHERE net_fp=?",
                (net_fp,),
            )
            existing = self.cursor.fetchone()
            if existing is None:
                self.cursor.execute(
                    """
                    INSERT INTO networks (net_fp, label, isp, asn, country, city, iface_hint, first_seen, last_seen)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (net_fp, label or "", isp, asn, country, city, iface_hint, now, now),
                )
            else:
                cur_label, cur_isp, cur_asn, cur_country, cur_city, cur_iface = existing
                self.cursor.execute(
                    """
                    UPDATE networks
                    SET label=?, isp=?, asn=?, country=?, city=?, iface_hint=?, last_seen=?
                    WHERE net_fp=?
                    """,
                    (
                        cur_label if label is None else label,
                        isp if replace_isp else (isp or cur_isp),
                        asn if replace_isp else (asn or cur_asn),
                        country if replace_isp else (country or cur_country),
                        city if replace_isp else (city or cur_city),
                        iface_hint or cur_iface,
                        now,
                        net_fp,
                    ),
                )
            self.conn.commit()

    def rename_network(self, net_fp: str, label: str) -> None:
        with self.lock:
            self.cursor.execute("UPDATE networks SET label=? WHERE net_fp=?", (label.strip(), net_fp))
            self.conn.commit()

    def get_network(self, net_fp: str) -> dict[str, str] | None:
        if not net_fp:
            return None
        with self.lock:
            self.cursor.execute(
                "SELECT net_fp, label, isp, asn, country, city, iface_hint, first_seen, last_seen "
                "FROM networks WHERE net_fp=?",
                (net_fp,),
            )
            row = self.cursor.fetchone()
            if not row:
                return None
            return {
                "net_fp": row[0],
                "label": row[1],
                "isp": row[2],
                "asn": row[3],
                "country": row[4],
                "city": row[5],
                "iface_hint": row[6],
                "first_seen": row[7],
                "last_seen": row[8],
            }

    def list_networks(self) -> list[dict[str, str]]:
        with self.lock:
            self.cursor.execute(
                "SELECT net_fp, label, isp, asn, country, city, iface_hint, first_seen, last_seen "
                "FROM networks ORDER BY last_seen DESC"
            )
            return [
                {
                    "net_fp": r[0],
                    "label": r[1],
                    "isp": r[2],
                    "asn": r[3],
                    "country": r[4],
                    "city": r[5],
                    "iface_hint": r[6],
                    "first_seen": r[7],
                    "last_seen": r[8],
                }
                for r in self.cursor.fetchall()
            ]

    # ---------------- ISP Advisory cache ----------------
    def load_advisory_cache(self) -> tuple[str, dict[str, Any]] | None:
        with self.lock:
            self.cursor.execute("SELECT fetched_at, payload_json FROM advisory_cache WHERE id=1")
            row = self.cursor.fetchone()
            if not row:
                return None
            try:
                return row[0], json.loads(row[1])
            except Exception:
                return None

    def save_advisory_cache(self, payload: dict[str, Any]) -> None:
        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with self.lock:
            self.cursor.execute(
                """
                INSERT INTO advisory_cache (id, fetched_at, payload_json)
                VALUES (1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET fetched_at=excluded.fetched_at, payload_json=excluded.payload_json
                """,
                (now, json.dumps(payload, ensure_ascii=False)),
            )
            self.conn.commit()
