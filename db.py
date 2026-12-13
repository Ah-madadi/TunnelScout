"""SQLite storage and CSV export for TunnelScout test results."""
import csv
import datetime
import os
import shutil
import sqlite3
import threading


#: One row per route *per network*. The key used to be the route alone, so re-testing on a
#: different connection replaced the row - including its net_fp - and the previous network's
#: result was gone, which is exactly what the This network filter is supposed to preserve.
COLUMNS = ("id", "location", "city", "country", "protocol", "port", "status", "duration",
           "ping", "packet_loss", "profile_name", "timestamp", "reason", "net_fp",
           "speed_mbps")

SCHEMA = '''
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
'''


class DatabaseManager:
    """Thread-safe SQLite store and CSV exporter for route test results."""

    EXPORT_COLUMNS = [
        "city", "location", "country", "protocol", "port", "status",
        "duration", "ping", "packet_loss", "profile_name", "timestamp", "reason",
    ]

    def __init__(self, app=None, db_file="windscribe_results.db", reports_dir="reports"):
        self.app = app
        self.db_file = db_file
        self.reports_dir = reports_dir
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(self.db_file, check_same_thread=False)
        self.cursor = self.conn.cursor()
        self.create_table()

    def create_table(self):
        with self.lock:
            self.cursor.execute(SCHEMA)
            self.conn.commit()
            cols = {r[1] for r in self.cursor.execute("PRAGMA table_info(tests)").fetchall()}
            if "packet_loss" not in cols:
                self.cursor.execute("ALTER TABLE tests ADD COLUMN packet_loss REAL")
                self.conn.commit()
            if "reason" not in cols:
                self.cursor.execute("ALTER TABLE tests ADD COLUMN reason TEXT DEFAULT ''")
                self.conn.commit()
            if "net_fp" not in cols:
                self.cursor.execute("ALTER TABLE tests ADD COLUMN net_fp TEXT DEFAULT ''")
                self.conn.commit()
            if "speed_mbps" not in cols:
                self.cursor.execute("ALTER TABLE tests ADD COLUMN speed_mbps REAL")
                self.conn.commit()
            # The constraint is part of the table, so an older file keeps the route-only key
            # until the table is rebuilt. Done here, once, with a copy kept beside it.
            if not self._unique_covers_net_fp():
                self._rebuild_with_network_key()
            try:
                self.cursor.execute("PRAGMA journal_mode=WAL")
                self.cursor.execute("PRAGMA synchronous=NORMAL")
            except Exception:
                pass
            self.cursor.execute("CREATE INDEX IF NOT EXISTS idx_tests_status_ping ON tests(status, ping)")
            self.cursor.execute("CREATE INDEX IF NOT EXISTS idx_tests_net_fp ON tests(net_fp)")
            self.conn.commit()

    def _unique_covers_net_fp(self):
        """True when the table's unique key already includes net_fp."""
        for row in self.cursor.execute("PRAGMA index_list(tests)").fetchall():
            name, unique = row[1], row[2]
            if not unique:
                continue
            cols = [r[2] for r in self.cursor.execute("PRAGMA index_info('%s')" % name)]
            if "net_fp" in cols:
                return True
        return False

    def _rebuild_with_network_key(self):
        """Rebuilds `tests` so a route can hold one row per network. SQLite cannot alter a
        UNIQUE constraint, so this is the rename-copy-drop dance.

        The file is copied beside itself first: this touches every existing result, and a
        migration that can fail must leave something to go back to.
        """
        backup = self.db_file + ".pre-netfp.bak"
        if self.db_file and not backup.startswith(":memory:"):
            try:
                if not os.path.exists(backup):
                    shutil.copy2(self.db_file, backup)
            except OSError:
                pass          # nothing to copy on a fresh database
        cols = ", ".join(COLUMNS)
        self.cursor.execute("ALTER TABLE tests RENAME TO tests_old")
        self.cursor.execute(SCHEMA)
        self.cursor.execute("INSERT INTO tests (%s) SELECT %s FROM tests_old" % (cols, cols))
        self.cursor.execute("DROP TABLE tests_old")
        self.conn.commit()


    def record_result(self, location, city, country, proto, port, status, duration,
                      ping, loss, profile_name, reason="", net_fp="", speed_mbps=None):
        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self.lock:
            try:
                self.cursor.execute('''
                    INSERT OR REPLACE INTO tests
                    (location, city, country, protocol, port, status, duration, ping,
                     packet_loss, profile_name, timestamp, reason, net_fp, speed_mbps)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (location, city, country, proto, port, status, round(duration, 2), ping, loss,
                      profile_name, timestamp, reason or "", net_fp or "", speed_mbps))
                self.conn.commit()
                return True
            except Exception as e:
                if self.app:
                    self.app.post(self.app.log_message, f"DB ERROR: {e}", "FAILURE")
                return False

    def get_row_count(self):
        """Rows in the results table, or None when the count could not be read."""
        with self.lock:
            try:
                self.cursor.execute("SELECT COUNT(*) FROM tests")
                return self.cursor.fetchone()[0]
            except Exception:
                return None

    def is_tested(self, location, city, country, proto, port, net_fp=None):
        """True when this route already has a real verdict (excludes CLI_STUCK).

        With net_fp, only that network's verdict counts: a route proved working on one ISP
        says nothing about another, and pretending otherwise made Skip already tested skip
        everything the moment you changed connection.
        """
        sql = ("SELECT 1 FROM tests WHERE location=? AND city=? AND country=? AND protocol=?"
               " AND port=? AND status <> 'CLI_STUCK'")
        args = [location, city, country, proto, port]
        if net_fp:
            sql += " AND net_fp=?"
            args.append(net_fp)
        with self.lock:
            self.cursor.execute(sql, args)
            return self.cursor.fetchone() is not None

    def tested_route_keys(self, net_fp=None):
        """Every route that already has a real verdict, as one set: (location, city, country, proto, port).

        One query rather than one per route. The scope preview asks "how many are left" on every
        settings change and after every run, and N queries per tick over a 200-server x 36-route
        scope is the kind of thing that makes a checkbox feel slow.

        CLI_STUCK is excluded for the same reason is_tested() excludes it: the client was wedged,
        which says nothing about the route, so it stays in the queue.
        """
        sql = ("SELECT location, city, country, protocol, port FROM tests "
               "WHERE status <> 'CLI_STUCK'")
        args = []
        if net_fp:
            sql += " AND net_fp=?"
            args.append(net_fp)
        with self.lock:
            self.cursor.execute(sql, args)
            return {(loc, city, country, proto, int(port))
                    for loc, city, country, proto, port in self.cursor.fetchall()}

    def fetch_results(self):
        with self.lock:
            self.cursor.execute(
                "SELECT city, location, country, protocol, port, status, duration, ping, packet_loss "
                "FROM tests ORDER BY id")
            return self.cursor.fetchall()

    def fetch_reasons(self):
        """Returns {(city, location, country, protocol, port): reason} for rows with a reason."""
        with self.lock:
            try:
                self.cursor.execute(
                    "SELECT city, location, country, protocol, port, reason FROM tests "
                    "WHERE reason IS NOT NULL AND reason <> ''")
                return {
                    (city, loc or "", country, proto, port): reason
                    for city, loc, country, proto, port, reason in self.cursor.fetchall()
                }
            except Exception:
                return {}

    def fetch_extras(self):
        """Returns {(city, location, country, protocol, port): extras}, timestamp included."""
        with self.lock:
            try:
                self.cursor.execute(
                    "SELECT city, location, country, protocol, port, reason, net_fp, speed_mbps,"
                    " timestamp FROM tests ORDER BY id")
                return {
                    (city, loc or "", country, proto, port): {
                        "reason": reason or "",
                        "net_fp": net_fp or "",
                        "speed_mbps": speed_mbps,
                        "timestamp": timestamp or "",
                    }
                    for (city, loc, country, proto, port, reason, net_fp, speed_mbps,
                         timestamp) in self.cursor.fetchall()
                }
            except Exception:
                return {}

    def fetch_best_for_network(self, net_fp="", limit=25):
        """Return successful routes prioritizing *net_fp* matches, then low loss/ping and speed."""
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

    def export_to_csv(self, current_profile_name="Manual"):
        try:
            os.makedirs(self.reports_dir, exist_ok=True)
        except OSError as e:
            return -1, f"Failed to create directory: {e}"

        max_id = 0
        for f in os.listdir(self.reports_dir):
            if f.endswith(".csv"):
                head = f.split("_")[0]
                if head.isdigit():
                    max_id = max(max_id, int(head))

        ts = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        safe_profile = "".join(c for c in current_profile_name if c.isalnum() or c in (" ", "-", "_")).strip()
        safe_profile = safe_profile.replace(" ", "_") or "Manual"
        csv_file = os.path.join(self.reports_dir, f"{max_id + 1}_{safe_profile}_{ts}.csv")

        with self.lock:
            self.cursor.execute(f"SELECT {', '.join(self.EXPORT_COLUMNS)} FROM tests ORDER BY id")
            rows = self.cursor.fetchall()

        try:
            with open(csv_file, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(self.EXPORT_COLUMNS)
                writer.writerows(rows)
            return len(rows), csv_file
        except PermissionError:
            return -1, "File Open Error - Close the file if open."
        except OSError as e:
            return -1, f"Could not write the report: {e}"

    def clear_db(self):
        with self.lock:
            self.cursor.execute("DELETE FROM tests")
            self.conn.commit()
