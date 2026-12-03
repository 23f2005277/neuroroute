"""SQLite storage for cached responses and a log of real API calls."""
import sqlite3
import time
from contextlib import closing
from pathlib import Path


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._run("CREATE TABLE IF NOT EXISTS cache"
                  "(key TEXT PRIMARY KEY, result TEXT NOT NULL)")
        self._run("CREATE TABLE IF NOT EXISTS calls"
                  "(ts REAL, model TEXT, tokens INTEGER, latency_ms INTEGER)")

    def _run(self, sql: str, args: tuple = ()):
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute(sql, args).fetchall()

    def get(self, key: str) -> str | None:
        rows = self._run("SELECT result FROM cache WHERE key = ?", (key,))
        return rows[0][0] if rows else None

    def put(self, key: str, result: str) -> None:
        self._run("INSERT OR REPLACE INTO cache VALUES (?, ?)", (key, result))

    def seed(self, rows: list[tuple[str, str]]) -> int:
        """Add saved results whose key is not cached yet. Never overwrites a live result."""
        added = 0
        for key, result in rows:
            if self.get(key) is None:
                self.put(key, result)
                added += 1
        return added

    def log_call(self, model: str, tokens: int, latency_ms: int) -> None:
        self._run("INSERT INTO calls VALUES (?, ?, ?, ?)",
                  (time.time(), model, tokens, latency_ms))

    def tokens_last_24h(self, model: str) -> int:
        rows = self._run(
            "SELECT COALESCE(SUM(tokens), 0) FROM calls WHERE model = ? AND ts > ?",
            (model, time.time() - 86400))
        return rows[0][0]
