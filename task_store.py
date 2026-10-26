"""用 SQLite 保存 task_id 与 Key 的绑定，保证程序重启后仍能查询任务。"""
from __future__ import annotations

import os
import threading
import time
from contextlib import contextmanager
from sqlite_utils import database_connection


class TaskStore:
    def __init__(self, db_path: str):
        self.db_path = os.path.abspath(db_path)
        self._init_lock = threading.Lock()
        self._initialized = False

    @contextmanager
    def _connect(self):
        parent = os.path.dirname(self.db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with database_connection(self.db_path, timeout=10) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            yield conn

    def _initialize(self) -> None:
        if self._initialized:
            return
        with self._init_lock:
            if self._initialized:
                return
            with self._connect() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS task_keys (
                        task_id TEXT PRIMARY KEY,
                        key_id TEXT NOT NULL,
                        status TEXT NOT NULL,
                        created_at REAL NOT NULL,
                        updated_at REAL NOT NULL
                    )
                    """
                )
            self._initialized = True

    def bind(self, task_id: str, key_id: str, status: str = "submitted") -> None:
        self._initialize()
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO task_keys(task_id, key_id, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(task_id) DO UPDATE SET
                    key_id=excluded.key_id,
                    status=excluded.status,
                    updated_at=excluded.updated_at
                """,
                (task_id, key_id, status, now, now),
            )

    def get_key_id(self, task_id: str) -> str | None:
        self._initialize()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT key_id FROM task_keys WHERE task_id = ?", (task_id,)
            ).fetchone()
        return row[0] if row else None

    def update_status(self, task_id: str, status: str) -> None:
        self._initialize()
        with self._connect() as conn:
            conn.execute(
                "UPDATE task_keys SET status = ?, updated_at = ? WHERE task_id = ?",
                (status, time.time(), task_id),
            )
