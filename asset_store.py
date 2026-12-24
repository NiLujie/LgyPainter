"""Local, content-addressed media asset library.

Binary files are stored outside SQLite.  SQLite only contains metadata and
references, so future object storage can implement the same asset_id contract.
"""
from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import shutil
import sqlite3
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw, ImageOps

from sqlite_utils import database_connection


IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".webm", ".m4v"}
ASSET_EXTENSIONS = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS


class AssetStoreError(ValueError):
    pass


class AssetNotFoundError(AssetStoreError):
    pass


class AssetInUseError(AssetStoreError):
    pass


def _safe_filename(name: str) -> str:
    candidate = Path(name or "asset").name.strip()
    return candidate[:180] or "asset"


def _kind_from_extension(extension: str) -> str:
    if extension in IMAGE_EXTENSIONS:
        return "image"
    if extension in VIDEO_EXTENSIONS:
        return "video"
    raise AssetStoreError("不支持的素材格式；仅支持 PNG、JPG、WebP、MP4、MOV、WebM、M4V")


def _normalise_tags(tags: Iterable[str]) -> list[str]:
    result = []
    for raw in tags:
        tag = str(raw).strip()
        if tag and tag not in result:
            result.append(tag[:40])
    return result[:30]


class AssetStore:
    def __init__(self, root: str | Path, db_path: str | Path):
        self.root = Path(root).expanduser().resolve()
        self.db_path = os.path.abspath(str(db_path))
        self.objects_root = self.root / "objects"
        self.thumbnails_root = self.root / "thumbnails"
        self.incoming_root = self.root / "incoming"
        self._initialized = False

    @contextmanager
    def _connect(self):
        os.makedirs(os.path.dirname(self.db_path) or ".", exist_ok=True)
        with database_connection(self.db_path, timeout=20) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=10000")
            yield conn

    def initialize(self) -> None:
        if self._initialized:
            return
        for directory in (self.objects_root, self.thumbnails_root, self.incoming_root):
            directory.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS assets (
                    id TEXT PRIMARY KEY,
                    sha256 TEXT NOT NULL UNIQUE,
                    kind TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    extension TEXT NOT NULL,
                    mime_type TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    width INTEGER,
                    height INTEGER,
                    duration_seconds REAL,
                    stored_path TEXT NOT NULL,
                    thumbnail_path TEXT NOT NULL DEFAULT '',
                    thumbnail_status TEXT NOT NULL DEFAULT 'pending',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS asset_links (
                    asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
                    job_id TEXT NOT NULL,
                    batch_id TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    PRIMARY KEY (asset_id, job_id)
                );
                CREATE INDEX IF NOT EXISTS idx_assets_kind_created ON assets(kind, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_asset_links_job ON asset_links(job_id);
            """)
        self._initialized = True

    @staticmethod
    def _decode(row: sqlite3.Row | None) -> dict | None:
        if row is None:
            return None
        value = dict(row)
        value["tags"] = json.loads(value.pop("tags_json") or "[]")
        return value

    def staging_path(self, filename: str) -> Path:
        self.initialize()
        suffix = Path(_safe_filename(filename)).suffix.lower()
        return self.incoming_root / f"upload-{time.time_ns()}{suffix}.part"

    def import_staged_file(self, staged_path: str | Path, filename: str,
                           tags: Iterable[str] = ()) -> tuple[dict, bool]:
        """Atomically import a staged binary file and return (asset, deduplicated)."""
        self.initialize()
        staged = Path(staged_path)
        safe_name = _safe_filename(filename)
        extension = Path(safe_name).suffix.lower()
        kind = _kind_from_extension(extension)
        if not staged.is_file():
            raise AssetStoreError("上传临时文件不存在")
        digest = self._hash_file(staged)
        asset_id = f"asset:{digest[:24]}"
        now = time.time()
        with self._connect() as conn:
            existing = self._decode(conn.execute(
                "SELECT * FROM assets WHERE sha256=?", (digest,)).fetchone())
            if existing:
                merged_tags = _normalise_tags([*existing["tags"], *tags])
                conn.execute("UPDATE assets SET tags_json=?, updated_at=? WHERE id=?",
                             (json.dumps(merged_tags), now, existing["id"]))
                staged.unlink(missing_ok=True)
                existing["tags"] = merged_tags
                return existing, True

            relative = Path("objects") / digest[:2] / f"{digest}{extension}"
            destination = self.root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(staged, destination)
            metadata = self._media_metadata(destination, kind)
            thumbnail_relative, thumbnail_status = self._create_thumbnail(
                destination, kind, asset_id, metadata)
            record = {
                "id": asset_id, "sha256": digest, "kind": kind, "filename": safe_name,
                "extension": extension, "mime_type": mimetypes.guess_type(safe_name)[0]
                or "application/octet-stream", "size_bytes": destination.stat().st_size,
                "width": metadata.get("width"), "height": metadata.get("height"),
                "duration_seconds": metadata.get("duration_seconds"),
                "stored_path": str(relative), "thumbnail_path": thumbnail_relative,
                "thumbnail_status": thumbnail_status, "tags": _normalise_tags(tags),
                "created_at": now, "updated_at": now,
            }
            conn.execute("""INSERT INTO assets(
                    id, sha256, kind, filename, extension, mime_type, size_bytes, width, height,
                    duration_seconds, stored_path, thumbnail_path, thumbnail_status, tags_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""", (
                record["id"], record["sha256"], record["kind"], record["filename"],
                record["extension"], record["mime_type"], record["size_bytes"], record["width"],
                record["height"], record["duration_seconds"], record["stored_path"],
                record["thumbnail_path"], record["thumbnail_status"], json.dumps(record["tags"]),
                now, now,
            ))
        return record, False

    def list_assets(self, *, kind: str = "", query: str = "", tag: str = "",
                    created_after: float | None = None, created_before: float | None = None,
                    page: int = 1, page_size: int = 48) -> dict:
        self.initialize()
        page = max(page, 1)
        page_size = min(max(page_size, 1), 100)
        clauses, values = [], []
        if kind:
            if kind not in {"image", "video"}:
                raise AssetStoreError("素材类型仅支持 image 或 video")
            clauses.append("kind=?")
            values.append(kind)
        if query:
            clauses.append("(filename LIKE ? OR id LIKE ?)")
            values.extend([f"%{query.strip()}%", f"%{query.strip()}%"])
        if created_after is not None:
            clauses.append("created_at>=?")
            values.append(created_after)
        if created_before is not None:
            clauses.append("created_at<=?")
            values.append(created_before)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            rows = [self._decode(row) for row in conn.execute(
                f"SELECT * FROM assets{where} ORDER BY created_at DESC", values).fetchall()]
        if tag.strip():
            rows = [asset for asset in rows if tag.strip() in asset["tags"]]
        total = len(rows)
        start = (page - 1) * page_size
        return {"items": rows[start:start + page_size], "pagination": {
            "page": page, "page_size": page_size, "total": total,
            "pages": max((total + page_size - 1) // page_size, 1),
        }}

    def get_asset(self, asset_id: str) -> dict:
        self.initialize()
        with self._connect() as conn:
            asset = self._decode(conn.execute("SELECT * FROM assets WHERE id=?", (asset_id,)).fetchone())
        if not asset:
            raise AssetNotFoundError("素材不存在")
        return asset

    def set_tags(self, asset_id: str, tags: Iterable[str]) -> dict:
        self.initialize()
        normalized = _normalise_tags(tags)
        with self._connect() as conn:
            updated = conn.execute("UPDATE assets SET tags_json=?, updated_at=? WHERE id=?",
                                   (json.dumps(normalized), time.time(), asset_id)).rowcount
        if not updated:
            raise AssetNotFoundError("素材不存在")
        return self.get_asset(asset_id)

    def link_assets(self, *, job_id: str, batch_id: str, asset_ids: Iterable[str]) -> None:
        self.initialize()
        unique_ids = list(dict.fromkeys(asset_ids))
        with self._connect() as conn:
            for asset_id in unique_ids:
                if not conn.execute("SELECT 1 FROM assets WHERE id=?", (asset_id,)).fetchone():
                    raise AssetNotFoundError(f"素材不存在：{asset_id}")
                conn.execute("""INSERT OR IGNORE INTO asset_links(asset_id, job_id, batch_id, created_at)
                                VALUES (?, ?, ?, ?)""", (asset_id, job_id, batch_id, time.time()))

    def list_links(self, asset_id: str) -> list[dict]:
        self.get_asset(asset_id)
        with self._connect() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT job_id, batch_id, created_at FROM asset_links WHERE asset_id=? ORDER BY created_at DESC",
                (asset_id,)).fetchall()]

    def asset_ids(self) -> list[str]:
        self.initialize()
        with self._connect() as conn:
            return [row[0] for row in conn.execute("SELECT id FROM assets")]

    def delete_asset(self, asset_id: str) -> None:
        asset = self.get_asset(asset_id)
        stored = self.root / asset["stored_path"]
        thumbnail = self.root / asset["thumbnail_path"] if asset["thumbnail_path"] else None
        with self._connect() as conn:
            changed = conn.execute(
                "DELETE FROM assets WHERE id=? AND NOT EXISTS "
                "(SELECT 1 FROM asset_links WHERE asset_id=?)", (asset_id, asset_id)).rowcount
            if not changed:
                raise AssetInUseError("素材已不存在或正在被任务引用，不能删除")
        stored.unlink(missing_ok=True)
        if thumbnail:
            thumbnail.unlink(missing_ok=True)

    def file_path(self, asset_id: str, *, thumbnail: bool = False) -> Path:
        asset = self.get_asset(asset_id)
        relative = asset["thumbnail_path"] if thumbnail else asset["stored_path"]
        if not relative:
            raise AssetNotFoundError("素材没有可用缩略图")
        path = (self.root / relative).resolve()
        if self.root not in path.parents or not path.is_file():
            raise AssetNotFoundError("素材文件不存在")
        return path

    @staticmethod
    def _hash_file(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _media_metadata(path: Path, kind: str) -> dict:
        if kind == "image":
            with Image.open(path) as image:
                return {"width": image.width, "height": image.height, "duration_seconds": None}
        return AssetStore._video_metadata(path)

    @staticmethod
    def _video_metadata(path: Path) -> dict:
        """Use ffprobe when installed; otherwise preserve a usable video asset with unknown media fields."""
        command = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                   "stream=width,height,duration:format=duration", "-of", "json", str(path)]
        try:
            completed = subprocess.run(command, capture_output=True, text=True, timeout=8, check=True)
            data = json.loads(completed.stdout)
            stream = (data.get("streams") or [{}])[0]
            duration = stream.get("duration") or (data.get("format") or {}).get("duration")
            return {
                "width": int(stream["width"]) if stream.get("width") else None,
                "height": int(stream["height"]) if stream.get("height") else None,
                "duration_seconds": round(float(duration), 3) if duration else None,
            }
        except (FileNotFoundError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
            return {"width": None, "height": None, "duration_seconds": None}

    def _create_thumbnail(self, source: Path, kind: str, asset_id: str,
                          metadata: dict) -> tuple[str, str]:
        target_relative = Path("thumbnails") / f"{asset_id.replace(':', '_')}.jpg"
        target = self.root / target_relative
        if kind == "image":
            with Image.open(source) as image:
                preview = ImageOps.exif_transpose(image).convert("RGB")
                preview.thumbnail((480, 480))
                preview.save(target, "JPEG", quality=85, optimize=True)
            return str(target_relative), "generated"
        command = ["ffmpeg", "-y", "-ss", "0.5", "-i", str(source), "-frames:v", "1",
                   "-vf", "scale='min(480,iw)':-2", str(target)]
        try:
            subprocess.run(command, capture_output=True, timeout=15, check=True)
            if target.is_file() and target.stat().st_size:
                return str(target_relative), "generated"
        except (FileNotFoundError, subprocess.SubprocessError):
            pass
        # A stable local fallback keeps video lists fast even on installations without ffmpeg.
        preview = Image.new("RGB", (480, 270), "#222b43")
        draw = ImageDraw.Draw(preview)
        draw.text((24, 105), "VIDEO", fill="#ffffff")
        details = " × ".join(str(value) for value in (metadata.get("width"), metadata.get("height")) if value)
        if metadata.get("duration_seconds") is not None:
            details = f"{details}  {metadata['duration_seconds']:g}s".strip()
        draw.text((24, 142), details or "预览需要 ffmpeg", fill="#b9c5dd")
        preview.save(target, "JPEG", quality=82)
        return str(target_relative), "placeholder"
