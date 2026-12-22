"""批次与生成子任务的 SQLite 持久化仓库。"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from typing import Iterable
from contextlib import contextmanager
from sqlite_utils import database_connection


class BatchStore:
    def __init__(self, db_path: str):
        self.db_path = os.path.abspath(db_path)
        self._init_lock = threading.Lock()
        self._initialized = False

    @contextmanager
    def _connect(self):
        parent = os.path.dirname(self.db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with database_connection(self.db_path, timeout=20) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=10000")
            yield conn

    def initialize(self) -> None:
        if self._initialized:
            return
        with self._init_lock:
            if self._initialized:
                return
            with self._connect() as conn:
                conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS batches (
                        id TEXT PRIMARY KEY,
                        kind TEXT NOT NULL,
                        media_type TEXT NOT NULL DEFAULT 'image',
                        title TEXT NOT NULL,
                        model TEXT NOT NULL,
                        size TEXT NOT NULL,
                        status TEXT NOT NULL,
                        total INTEGER NOT NULL,
                        succeeded INTEGER NOT NULL DEFAULT 0,
                        failed INTEGER NOT NULL DEFAULT 0,
                        cancelled INTEGER NOT NULL DEFAULT 0,
                        cancel_requested INTEGER NOT NULL DEFAULT 0,
                        output_dir TEXT NOT NULL,
                        request_json TEXT NOT NULL DEFAULT '{}',
                        error TEXT NOT NULL DEFAULT '',
                        created_at REAL NOT NULL,
                        started_at REAL,
                        completed_at REAL,
                        updated_at REAL NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS generation_items (
                        id TEXT PRIMARY KEY,
                        batch_id TEXT NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
                        position INTEGER NOT NULL,
                        prompt TEXT NOT NULL,
                        references_json TEXT NOT NULL DEFAULT '[]',
                        input_assets_json TEXT NOT NULL DEFAULT '[]',
                        options_json TEXT NOT NULL DEFAULT '{}',
                        job_json TEXT NOT NULL DEFAULT '{}',
                        status TEXT NOT NULL,
                        provider_task_id TEXT,
                        key_id TEXT,
                        result_paths_json TEXT NOT NULL DEFAULT '[]',
                        error TEXT NOT NULL DEFAULT '',
                        created_at REAL NOT NULL,
                        started_at REAL,
                        completed_at REAL,
                        updated_at REAL NOT NULL,
                        UNIQUE(batch_id, position)
                    );

                    CREATE INDEX IF NOT EXISTS idx_batches_status_created
                    ON batches(status, created_at);

                    CREATE INDEX IF NOT EXISTS idx_generation_items_batch_status_position
                    ON generation_items(batch_id, status, position);
                    """
                )
                # 兼容已存在的图片任务数据库，迁移只增加带默认值的列。
                batch_columns = {
                    row[1] for row in conn.execute("PRAGMA table_info(batches)")}
                if "media_type" not in batch_columns:
                    conn.execute(
                        "ALTER TABLE batches ADD COLUMN media_type TEXT NOT NULL DEFAULT 'image'")
                if "request_json" not in batch_columns:
                    conn.execute(
                        "ALTER TABLE batches ADD COLUMN request_json TEXT NOT NULL DEFAULT '{}'")
                item_columns = {
                    row[1] for row in conn.execute("PRAGMA table_info(generation_items)")}
                if "options_json" not in item_columns:
                    conn.execute(
                        "ALTER TABLE generation_items ADD COLUMN options_json TEXT NOT NULL DEFAULT '{}'")
                if "input_assets_json" not in item_columns:
                    conn.execute(
                        "ALTER TABLE generation_items ADD COLUMN input_assets_json TEXT NOT NULL DEFAULT '[]'")
                if "job_json" not in item_columns:
                    conn.execute(
                        "ALTER TABLE generation_items ADD COLUMN job_json TEXT NOT NULL DEFAULT '{}'")
                conn.execute("PRAGMA optimize")
            self._initialized = True

    @staticmethod
    def _decode(row: sqlite3.Row | None) -> dict | None:
        if row is None:
            return None
        item = dict(row)
        for field in (
            "references_json", "input_assets_json", "result_paths_json", "request_json",
            "options_json", "job_json",
        ):
            if field in item:
                item[field.removesuffix("_json")] = json.loads(item.pop(field) or "[]")
        if "id" in item:
            # Existing item IDs are stable and remain valid job IDs for legacy batches.
            item["job_id"] = item["id"]
        item["cancel_requested"] = bool(item.get("cancel_requested", 0))
        return item

    def create_batch(self, kind: str, title: str, model: str, size: str,
                     output_dir: str, items: list[dict], media_type: str = "image",
                     request: dict | None = None) -> str:
        self.initialize()
        batch_id = f"batch_{uuid.uuid4().hex[:12]}"
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO batches(
                    id, kind, media_type, title, model, size, status, total,
                    output_dir, request_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?)""",
                (
                    batch_id, kind, media_type, title, model, size, len(items),
                    output_dir, json.dumps(request or {}), now, now,
                ),
            )
            conn.executemany(
                """INSERT INTO generation_items(
                    id, batch_id, position, prompt, references_json, input_assets_json,
                    options_json, job_json,
                    status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)""",
                [
                    (
                        item.get("job_id") or f"job_{uuid.uuid4().hex}", batch_id, index,
                        item["prompt"], json.dumps(item.get("references", [])),
                        json.dumps(item.get("input_assets", [])),
                        json.dumps(item.get("options", {})), json.dumps(item.get("job", {})),
                        now, now,
                    )
                    for index, item in enumerate(items, 1)
                ],
            )
        return batch_id

    def get_batch(self, batch_id: str, include_items: bool = False) -> dict | None:
        self.initialize()
        with self._connect() as conn:
            batch = self._decode(conn.execute(
                "SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone())
            if batch and include_items:
                rows = conn.execute(
                    "SELECT * FROM generation_items WHERE batch_id = ? ORDER BY position",
                    (batch_id,),
                ).fetchall()
                batch["items"] = [self._decode(row) for row in rows]
        return batch

    def get_batch_page(self, batch_id: str, page: int = 1,
                       page_size: int = 24) -> dict | None:
        """返回批次及其分页子任务，避免大批次一次加载全部结果。"""
        self.initialize()
        page = max(page, 1)
        page_size = min(max(page_size, 1), 100)
        with self._connect() as conn:
            batch = self._decode(conn.execute(
                "SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone())
            if not batch:
                return None
            total = conn.execute(
                "SELECT COUNT(*) FROM generation_items WHERE batch_id = ?", (batch_id,)
            ).fetchone()[0]
            pages = max((total + page_size - 1) // page_size, 1)
            page = min(page, pages)
            rows = conn.execute(
                """SELECT * FROM generation_items WHERE batch_id = ?
                   ORDER BY position LIMIT ? OFFSET ?""",
                (batch_id, page_size, (page - 1) * page_size),
            ).fetchall()
        batch["items"] = [self._decode(row) for row in rows]
        batch["items_pagination"] = {
            "page": page, "page_size": page_size, "total": total, "pages": pages,
        }
        return batch

    def get_item(self, batch_id: str, item_id: str) -> dict | None:
        """读取一个子任务，用于安全地提供本地结果文件。"""
        self.initialize()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM generation_items WHERE id=? AND batch_id=?",
                (item_id, batch_id),
            ).fetchone()
        return self._decode(row)

    def list_unique_prompts(self, batch_id: str) -> list[str]:
        """按首次出现顺序返回本批次逻辑 Prompt，忽略同一 Prompt 的生成份数。"""
        self.initialize()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT prompt FROM generation_items WHERE batch_id=? ORDER BY position",
                (batch_id,),
            ).fetchall()
        return list(dict.fromkeys(row["prompt"] for row in rows))

    def list_preview_items(self, batch_id: str) -> list[dict]:
        """返回已完成项目的结果索引；不读取图片或视频内容。"""
        self.initialize()
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT id, position, prompt, result_paths_json FROM generation_items
                   WHERE batch_id=? AND result_paths_json != '[]' ORDER BY position""",
                (batch_id,),
            ).fetchall()
        return [
            {
                "id": row["id"], "position": row["position"], "prompt": row["prompt"],
                "result_paths": json.loads(row["result_paths_json"] or "[]"),
            }
            for row in rows
        ]

    def set_output_dir(self, batch_id: str, output_dir: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE batches SET output_dir=?, updated_at=? WHERE id=?",
                (output_dir, time.time(), batch_id),
            )

    def list_batches_page(self, page: int = 1, page_size: int = 20,
                          status: str | None = None,
                          media_type: str | None = None,
                          include_archived: bool = False,
                          archive_days: int = 90) -> dict:
        """分页列出批次；默认隐藏过期的已结束历史，运行中任务始终保留。"""
        self.initialize()
        page = max(page, 1)
        page_size = min(max(page_size, 1), 100)
        conditions: list[str] = []
        params: list = []
        if status:
            if status == "failed":
                conditions.append("status IN ('failed','partial','cancelled')")
            else:
                conditions.append("status = ?")
                params.append(status)
        if media_type in {"image", "video"}:
            conditions.append("media_type = ?")
            params.append(media_type)
        elif media_type in {"text_image", "reference_image", "text_video", "reference_video"}:
            mode, kind = media_type.split("_", 1)
            conditions.append("media_type = ?")
            params.append(kind)
            reference_exists = "EXISTS (SELECT 1 FROM generation_items gi WHERE gi.batch_id = batches.id AND (COALESCE(gi.input_assets_json, '[]') != '[]' OR COALESCE(gi.references_json, '[]') != '[]'))"
            conditions.append(reference_exists if mode == "reference" else f"NOT {reference_exists}")
        if not include_archived:
            cutoff = time.time() - max(archive_days, 1) * 86400
            conditions.append(
                "(status IN ('queued', 'running') OR COALESCE(completed_at, created_at) >= ?)"
            )
            params.append(cutoff)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        with self._connect() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) FROM batches {where}", params
            ).fetchone()[0]
            pages = max((total + page_size - 1) // page_size, 1)
            page = min(page, pages)
            rows = conn.execute(
                f"""SELECT * FROM batches {where}
                    ORDER BY created_at DESC LIMIT ? OFFSET ?""",
                [*params, page_size, (page - 1) * page_size],
            ).fetchall()
        return {
            "batches": [self._batch_with_reference_flag(row) for row in rows],
            "pagination": {"page": page, "page_size": page_size, "total": total, "pages": pages},
            "archive_days": archive_days,
            "include_archived": include_archived,
        }

    def _batch_with_reference_flag(self, row) -> dict:
        batch = self._decode(row)
        with self._connect() as conn:
            batch["has_references"] = bool(conn.execute(
                "SELECT 1 FROM generation_items WHERE batch_id=? AND (COALESCE(input_assets_json, '[]') != '[]' OR COALESCE(references_json, '[]') != '[]') LIMIT 1",
                (batch["id"],),
            ).fetchone())
        return batch

    def list_batches(self, limit: int = 50, status: str | None = None,
                     media_type: str | None = None) -> list[dict]:
        """兼容调度器的完整队列读取；前端列表请使用 list_batches_page。"""
        self.initialize()
        conditions: list[str] = []
        params: list = []
        if status:
            if status == "failed":
                conditions.append("status IN ('failed','partial','cancelled')")
            else:
                conditions.append("status = ?")
                params.append(status)
        if media_type in {"image", "video"}:
            conditions.append("media_type = ?")
            params.append(media_type)
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM batches {where} ORDER BY created_at DESC LIMIT ?",
                [*params, min(max(limit, 1), 5000)],
            ).fetchall()
        return [self._decode(row) for row in rows]

    def delete_finished_batch(self, batch_id: str) -> dict | None:
        """删除已结束批次及关联子任务，结果目录由调用方在校验后清理。"""
        self.initialize()
        with self._connect() as conn:
            batch = self._decode(conn.execute(
                "SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone())
            if not batch:
                return None
            if batch["status"] in {"queued", "running"}:
                raise ValueError("运行中的任务不能删除")
            conn.execute("DELETE FROM batches WHERE id = ?", (batch_id,))
        return batch

    def usage_statistics(self, days: int = 30) -> dict:
        """基于现有任务表聚合轻量使用统计，不记录额外行为数据。"""
        self.initialize()
        days = min(max(days, 1), 365)
        cutoff = time.time() - days * 86400
        with self._connect() as conn:
            summary = conn.execute(
                """SELECT COUNT(*) AS batches, COALESCE(SUM(total), 0) AS requested,
                          COALESCE(SUM(succeeded), 0) AS succeeded,
                          COALESCE(SUM(failed), 0) AS failed,
                          COALESCE(SUM(cancelled), 0) AS cancelled
                   FROM batches WHERE created_at >= ?""", (cutoff,)
            ).fetchone()
            media = conn.execute(
                """SELECT media_type, COALESCE(SUM(total), 0) AS value
                   FROM batches WHERE created_at >= ? GROUP BY media_type""", (cutoff,)
            ).fetchall()
            models = conn.execute(
                """SELECT model, COALESCE(SUM(total), 0) AS value
                   FROM batches WHERE created_at >= ? GROUP BY model
                   ORDER BY value DESC, model ASC LIMIT 8""", (cutoff,)
            ).fetchall()
            created = conn.execute(
                """SELECT date(created_at, 'unixepoch', 'localtime') AS day, COUNT(*) AS value
                   FROM batches WHERE created_at >= ? GROUP BY day ORDER BY day""", (cutoff,)
            ).fetchall()
            completed = conn.execute(
                """SELECT date(completed_at, 'unixepoch', 'localtime') AS day, COUNT(*) AS value
                   FROM generation_items WHERE completed_at >= ? AND status = 'succeeded'
                   GROUP BY day ORDER BY day""", (cutoff,)
            ).fetchall()
        successful = int(summary["succeeded"] or 0)
        failed = int(summary["failed"] or 0)
        return {
            "days": days,
            "summary": {
                "batches": int(summary["batches"] or 0),
                "requested": int(summary["requested"] or 0),
                "succeeded": successful,
                "failed": failed,
                "cancelled": int(summary["cancelled"] or 0),
                "success_rate": round(successful / (successful + failed) * 100, 1)
                if successful + failed else 0,
            },
            "media": [dict(row) for row in media],
            "models": [dict(row) for row in models],
            "created_daily": [dict(row) for row in created],
            "completed_daily": [dict(row) for row in completed],
        }

    def list_items(self, batch_id: str, statuses: Iterable[str] | None = None) -> list[dict]:
        self.initialize()
        params: list = [batch_id]
        where = "batch_id = ?"
        if statuses:
            statuses = list(statuses)
            where += f" AND status IN ({','.join('?' for _ in statuses)})"
            params.extend(statuses)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM generation_items WHERE {where} ORDER BY position", params
            ).fetchall()
        return [self._decode(row) for row in rows]

    def set_batch_status(self, batch_id: str, status: str, error: str = "") -> None:
        now = time.time()
        start = now if status == "running" else None
        complete = now if status in {"completed", "partial", "failed", "cancelled"} else None
        with self._connect() as conn:
            conn.execute(
                """UPDATE batches SET status = ?, error = ?, updated_at = ?,
                    started_at = COALESCE(started_at, ?),
                    completed_at = COALESCE(?, completed_at)
                    WHERE id = ?""",
                (status, error[:500], now, start, complete, batch_id),
            )

    def set_item_running(self, item_id: str) -> bool:
        now = time.time()
        with self._connect() as conn:
            cursor = conn.execute(
                """UPDATE generation_items SET status='running', started_at=?,
                   updated_at=?, error='' WHERE id=? AND status='pending'
                   AND EXISTS (SELECT 1 FROM batches WHERE batches.id=generation_items.batch_id
                               AND cancel_requested=0)""", (now, now, item_id))
        return cursor.rowcount > 0

    def bind_provider_task(self, item_id: str, task_id: str, key_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """UPDATE generation_items SET provider_task_id=?, key_id=?, updated_at=?
                   WHERE id=?""", (task_id, key_id, time.time(), item_id))

    def finish_item(self, item_id: str, status: str,
                    paths: list[str] | None = None, error: str = "") -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """UPDATE generation_items SET status=?, result_paths_json=?, error=?,
                   completed_at=?, updated_at=? WHERE id=?""",
                (status, json.dumps(paths or []), error[:1000], now, now, item_id),
            )

    def refresh_counts(self, batch_id: str) -> dict:
        with self._connect() as conn:
            counts = conn.execute(
                """SELECT
                    SUM(status='succeeded') AS succeeded,
                    SUM(status='failed') AS failed,
                    SUM(status='cancelled') AS cancelled
                   FROM generation_items WHERE batch_id=?""", (batch_id,)
            ).fetchone()
            values = tuple(int(counts[key] or 0) for key in ("succeeded", "failed", "cancelled"))
            conn.execute(
                """UPDATE batches SET succeeded=?, failed=?, cancelled=?, updated_at=?
                   WHERE id=?""", (*values, time.time(), batch_id))
        return {"succeeded": values[0], "failed": values[1], "cancelled": values[2]}

    def request_cancel(self, batch_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                """UPDATE batches SET cancel_requested=1, updated_at=?
                   WHERE id=? AND status IN ('queued','running')""", (time.time(), batch_id))
        return cursor.rowcount > 0

    def is_cancel_requested(self, batch_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT cancel_requested FROM batches WHERE id=?", (batch_id,)).fetchone()
        return bool(row and row[0])

    def cancel_pending_items(self, batch_id: str) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """UPDATE generation_items SET status='cancelled',
                   error='用户停止了尚未提交的任务', completed_at=?, updated_at=?
                   WHERE batch_id=? AND status='pending'""", (now, now, batch_id))

    def retry_failed(self, batch_id: str) -> int:
        now = time.time()
        with self._connect() as conn:
            cursor = conn.execute(
                """UPDATE generation_items SET status='pending', provider_task_id=NULL,
                   key_id=NULL, result_paths_json='[]', error='', started_at=NULL,
                   completed_at=NULL, updated_at=?
                   WHERE batch_id=? AND status IN ('failed','cancelled')""",
                (now, batch_id),
            )
            if cursor.rowcount:
                conn.execute(
                    """UPDATE batches SET status='queued', cancel_requested=0, error='',
                       failed=0, cancelled=0, completed_at=NULL, updated_at=? WHERE id=?""",
                    (now, batch_id),
                )
        return cursor.rowcount

    def recover_interrupted(self) -> None:
        self.initialize()
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """UPDATE generation_items SET status='pending',
                   error='应用重启后将继续查询原视频任务', updated_at=?
                   WHERE status='running' AND provider_task_id IS NOT NULL
                   AND key_id IS NOT NULL AND batch_id IN (
                       SELECT id FROM batches WHERE media_type='video'
                   )""", (now,))
            conn.execute(
                """UPDATE generation_items SET status='failed',
                   error='应用重启中断了本地等待，可在任务中心重试', completed_at=?, updated_at=?
                   WHERE status='running'""", (now, now))
            conn.execute(
                """UPDATE batches SET status='queued', error='', completed_at=NULL, updated_at=?
                   WHERE status='running' AND media_type='video'""", (now,))
            conn.execute(
                """UPDATE batches SET status='failed',
                   error='应用重启中断，请检查并重试失败项', completed_at=?, updated_at=?
                   WHERE status='running' AND media_type!='video'""", (now, now))
