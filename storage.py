"""SQLite storage for leads/bookings (standard library only)."""
import csv
import io
import sqlite3
from datetime import datetime, timezone

SERVICES = [
    ("consult", "Consultation", 30),
    ("setup", "Setup & onboarding", 60),
    ("followup", "Follow-up session", 45),
]
SERVICE_BY_CODE = {code: (title, minutes) for code, title, minutes in SERVICES}

STATUSES = ("new", "confirmed", "done", "cancelled")


class Storage:
    def __init__(self, path=":memory:"):
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self):
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS leads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_user_id INTEGER NOT NULL,
                tg_username TEXT,
                service_code TEXT NOT NULL,
                service_title TEXT NOT NULL,
                date TEXT NOT NULL,
                time TEXT NOT NULL,
                name TEXT NOT NULL,
                phone TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'new',
                created_at TEXT NOT NULL
            )
            """
        )
        self.conn.commit()

    def add_lead(self, tg_user_id, tg_username, service_code, date, time, name, phone):
        title, _ = SERVICE_BY_CODE[service_code]
        cur = self.conn.execute(
            """
            INSERT INTO leads (tg_user_id, tg_username, service_code, service_title,
                               date, time, name, phone, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tg_user_id,
                tg_username or "",
                service_code,
                title,
                date,
                time,
                name,
                phone,
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
            ),
        )
        self.conn.commit()
        return cur.lastrowid

    def get_lead(self, lead_id):
        row = self.conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
        return dict(row) if row else None

    def update_status(self, lead_id, status):
        if status not in STATUSES:
            raise ValueError(f"unknown status: {status}")
        self.conn.execute("UPDATE leads SET status = ? WHERE id = ?", (status, lead_id))
        self.conn.commit()

    def list_leads(self, limit=20, status=None):
        if status:
            rows = self.conn.execute(
                "SELECT * FROM leads WHERE status = ? ORDER BY id DESC LIMIT ?",
                (status, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM leads ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def leads_for_user(self, tg_user_id):
        rows = self.conn.execute(
            "SELECT * FROM leads WHERE tg_user_id = ? ORDER BY id DESC", (tg_user_id,)
        ).fetchall()
        return [dict(r) for r in rows]

    def is_slot_taken(self, date, time):
        row = self.conn.execute(
            "SELECT 1 FROM leads WHERE date = ? AND time = ? AND status != 'cancelled' LIMIT 1",
            (date, time),
        ).fetchone()
        return row is not None

    def stats(self):
        result = {s: 0 for s in STATUSES}
        for row in self.conn.execute("SELECT status, COUNT(*) AS n FROM leads GROUP BY status"):
            result[row["status"]] = row["n"]
        result["total"] = sum(result[s] for s in STATUSES)
        return result

    def export_csv(self):
        """Return CSV text with UTF-8 BOM so Excel opens Cyrillic/Unicode correctly."""
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            ["ID", "Service", "Date", "Time", "Name", "Phone", "Telegram username",
             "Telegram user ID", "Status", "Created at (UTC)"]
        )
        for r in self.conn.execute("SELECT * FROM leads ORDER BY id"):
            writer.writerow(
                [r["id"], r["service_title"], r["date"], r["time"], r["name"], r["phone"],
                 ("@" + r["tg_username"]) if r["tg_username"] else "", r["tg_user_id"],
                 r["status"], r["created_at"]]
            )
        return "\ufeff" + buf.getvalue()

    def close(self):
        self.conn.close()
