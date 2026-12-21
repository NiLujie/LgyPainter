"""Resolve managed local assets into provider request values.

Task records only keep opaque ``asset_id`` values.  This module is the narrow
boundary where a worker reads the local bytes and creates a data URI for the
upstream request.  Nothing is written back to SQLite, logs or JSONL as binary.
"""
from __future__ import annotations

import base64
import mimetypes
from collections.abc import Iterable

from asset_store import AssetStore


MAX_REFERENCE_BYTES = 20 * 1024 * 1024


class ReferenceMediaError(ValueError):
    pass


def _to_data_uri(path, mime_type: str) -> str:
    size = path.stat().st_size
    if size > MAX_REFERENCE_BYTES:
        raise ReferenceMediaError(
            f"参考素材 {path.name} 超过 20 MB，不能以内联方式提交")
    try:
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    except OSError as exc:
        raise ReferenceMediaError(f"无法读取参考素材 {path.name}: {exc}") from exc
    return f"data:{mime_type or 'application/octet-stream'};base64,{encoded}"


def resolve_reference_assets(store: AssetStore, references: Iterable[dict]) -> dict[str, list[str]]:
    """Return provider-ready ``images`` / ``videos`` groups from asset IDs."""
    result = {"images": [], "videos": [], "audios": []}
    for reference in references:
        asset_id = str(reference.get("asset_id") or "")
        declared_kind = str(reference.get("kind") or "")
        asset = store.get_asset(asset_id)
        actual_kind = asset.get("kind")
        if declared_kind != actual_kind:
            raise ReferenceMediaError(f"素材类型不匹配：{asset_id}")
        if actual_kind not in {"image", "video"}:
            raise ReferenceMediaError(f"当前不支持的参考素材类型：{actual_kind}")
        path = store.file_path(asset_id)
        mime_type = asset.get("mime_type") or mimetypes.guess_type(path.name)[0] or ""
        result[f"{actual_kind}s"].append(_to_data_uri(path, mime_type))
    return result
