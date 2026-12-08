"""Адаптер хранилища на SQLite (входит в стандартную библиотеку Python)."""
import json
import sqlite3
from datetime import datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, state TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,          -- booking | complaint | refusal | status_request | handoff
    created_at TEXT NOT NULL,
    data TEXT NOT NULL           -- JSON: набор полей задает конфиг бизнеса
);
CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY, device TEXT NOT NULL, status TEXT NOT NULL);
"""


class SQLiteStorage:
    def __init__(self, path: str = "data.db"):
        # check_same_thread=False: Streamlit обращается к базе из разных потоков
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def load_session(self, session_id: str) -> dict | None:
        row = self.db.execute("SELECT state FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return json.loads(row["state"]) if row else None

    def save_session(self, session_id: str, state: dict) -> None:
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO sessions (id, state) VALUES (?, ?)",
                (session_id, json.dumps(state, ensure_ascii=False)),
            )

    def add_record(self, kind: str, data: dict) -> int:
        with self.db:
            cursor = self.db.execute(
                "INSERT INTO records (kind, created_at, data) VALUES (?, ?, ?)",
                (kind, datetime.now().isoformat(timespec="seconds"), json.dumps(data, ensure_ascii=False)),
            )
        return cursor.lastrowid

    def get_records(self, kind: str) -> list[dict]:
        rows = self.db.execute("SELECT id, data FROM records WHERE kind = ? ORDER BY id", (kind,))
        return [{"id": row["id"], **json.loads(row["data"])} for row in rows]

    def get_record(self, record_id: int) -> dict | None:
        row = self.db.execute("SELECT id, data FROM records WHERE id = ?", (record_id,)).fetchone()
        return {"id": row["id"], **json.loads(row["data"])} if row else None

    def update_record(self, record_id: int, changes: dict) -> None:
        record = self.get_record(record_id)
        del record["id"]
        with self.db:
            self.db.execute("UPDATE records SET data = ? WHERE id = ?",
                            (json.dumps({**record, **changes}, ensure_ascii=False), record_id))

    def get_order(self, order_id: int) -> dict | None:
        row = self.db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        return dict(row) if row else None

    def add_order(self, order_id: int, device: str, status: str) -> None:
        """Заказы заводит сам сервис, а не чат-агент. Нужен для демо и эксперимента."""
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO orders VALUES (?, ?, ?)", (order_id, device, status))
