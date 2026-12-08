"""SQLite storage and CSV export for TunnelScout test results."""
import csv
import datetime
import os
import sqlite3
import threading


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
            self.cursor.execute('''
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
                    UNIQUE(location, city, country, protocol, port)
                )
            ''')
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
            try:
                self.cursor.execute("PRAGMA journal_mode=WAL")
                self.cursor.execute("PRAGMA synchronous=NORMAL")
            except Exception:
                pass
            self.cursor.execute("CREATE INDEX IF NOT EXISTS idx_tests_status_ping ON tests(status, ping)")
            self.cursor.execute("CREATE INDEX IF NOT EXISTS idx_tests_net_fp ON tests(net_fp)")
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

    def is_tested(self, location, city, country, proto, port):
        """True when this route already has a real verdict (excludes CLI_STUCK)."""
        with self.lock:
            self.cursor.execute(
                "SELECT 1 FROM tests WHERE location=? AND city=? AND country=? AND protocol=? AND port=?"
                " AND status <> 'CLI_STUCK'",
                (location, city, country, proto, port))
            return self.cursor.fetchone() is not None

    def tested_route_keys(self):
        """Every route that already has a real verdict, as one set: (location, city, country, proto, port).

        One query rather than one per route. The scope preview asks "how many are left" on every
        settings change and after every run, and N queries per tick over a 200-server x 36-route
        scope is the kind of thing that makes a checkbox feel slow.

        CLI_STUCK is excluded for the same reason is_tested() excludes it: the client was wedged,
        which says nothing about the route, so it stays in the queue.
        """
        with self.lock:
            self.cursor.execute(
                "SELECT location, city, country, protocol, port FROM tests "
                "WHERE status <> 'CLI_STUCK'")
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
        """Returns {(city, location, country, protocol, port): {'reason', 'net_fp', 'speed_mbps'}}."""
        with self.lock:
            try:
                self.cursor.execute(
                    "SELECT city, location, country, protocol, port, reason, net_fp, speed_mbps FROM tests")
                return {
                    (city, loc or "", country, proto, port): {
                        "reason": reason or "",
                        "net_fp": net_fp or "",
                        "speed_mbps": speed_mbps,
                    }
                    for city, loc, country, proto, port, reason, net_fp, speed_mbps in self.cursor.fetchall()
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
