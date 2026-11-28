from __future__ import annotations

import sqlite3
import threading
from typing import List, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id INTEGER NOT NULL,
    asin TEXT NOT NULL,
    domain TEXT NOT NULL,
    title TEXT,
    currency TEXT,
    last_price REAL,
    target_price REAL,
    fail_count INTEGER NOT NULL DEFAULT 0,
    last_checked TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(chat_id, asin, domain)
);
CREATE TABLE IF NOT EXISTS prices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    price REAL,
    checked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_prices_product ON prices(product_id, checked_at);
"""


class DB:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        self.lock = threading.Lock()

    def add_product(self, chat_id, asin, domain, title, currency, price) -> Optional[int]:
        """Devuelve el id, o None si ya existía."""
        with self.lock, self.conn:
            cur = self.conn.execute(
                "INSERT OR IGNORE INTO products(chat_id, asin, domain, title, currency, last_price,"
                " last_checked) VALUES (?,?,?,?,?,?, CURRENT_TIMESTAMP)",
                (chat_id, asin, domain, title, currency, price),
            )
            if cur.rowcount == 0:
                return None
            self.conn.execute(
                "INSERT INTO prices(product_id, price) VALUES (?,?)", (cur.lastrowid, price)
            )
            return cur.lastrowid

    def list_products(self, chat_id: Optional[int] = None) -> List[sqlite3.Row]:
        q = "SELECT * FROM products"
        args: tuple = ()
        if chat_id is not None:
            q += " WHERE chat_id=?"
            args = (chat_id,)
        with self.lock:
            return self.conn.execute(q + " ORDER BY id", args).fetchall()

    def get_product(self, chat_id: int, pid: int) -> Optional[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(
                "SELECT * FROM products WHERE id=? AND chat_id=?", (pid, chat_id)
            ).fetchone()

    def remove_product(self, chat_id: int, pid: int) -> bool:
        with self.lock, self.conn:
            return (
                self.conn.execute(
                    "DELETE FROM products WHERE id=? AND chat_id=?", (pid, chat_id)
                ).rowcount
                > 0
            )

    def set_target(self, chat_id: int, pid: int, target: Optional[float]) -> bool:
        with self.lock, self.conn:
            return (
                self.conn.execute(
                    "UPDATE products SET target_price=? WHERE id=? AND chat_id=?",
                    (target, pid, chat_id),
                ).rowcount
                > 0
            )

    def record_check(self, pid: int, price: Optional[float], changed: bool) -> None:
        with self.lock, self.conn:
            if changed:
                self.conn.execute("INSERT INTO prices(product_id, price) VALUES (?,?)", (pid, price))
            self.conn.execute(
                "UPDATE products SET last_price=?, fail_count=0, last_checked=CURRENT_TIMESTAMP"
                " WHERE id=?",
                (price, pid),
            )

    def record_failure(self, pid: int) -> int:
        with self.lock, self.conn:
            self.conn.execute("UPDATE products SET fail_count=fail_count+1 WHERE id=?", (pid,))
            return self.conn.execute(
                "SELECT fail_count FROM products WHERE id=?", (pid,)
            ).fetchone()[0]

    def history(self, pid: int, limit: int = 30) -> List[sqlite3.Row]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT price, checked_at FROM prices WHERE product_id=?"
                " ORDER BY id DESC LIMIT ?",
                (pid, limit),
            ).fetchall()
        return list(reversed(rows))

    def get_setting(self, key: str) -> Optional[str]:
        with self.lock:
            row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def set_setting(self, key: str, value: str) -> None:
        with self.lock, self.conn:
            self.conn.execute(
                "INSERT INTO settings(key, value) VALUES (?,?)"
                " ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
