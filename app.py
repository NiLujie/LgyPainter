"""LgyPainter Web 服务入口。"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(errors="backslashreplace")

# Clash 等系统代理不应接管本地应用自检和浏览器请求。
for variable in ("NO_PROXY", "no_proxy"):
    existing = os.environ.get(variable, "")
    values = [value for value in existing.split(",") if value]
    for local_host in ("127.0.0.1", "localhost"):
        if local_host not in values:
            values.append(local_host)
    os.environ[variable] = ",".join(values)

import uvicorn
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_validator

from batch_manager import BatchManager
from batch_store import BatchStore
from config import (
    APP_ACCESS_TOKEN, APP_HOST, APP_PORT,
    DEFAULT_OUTPUT_DIR, DEFAULT_VIDEO_OUTPUT_DIR, GLOBAL_GENERATION_CONCURRENCY, MAX_ACTIVE_BATCHES,
    IMAGE_MODELS, MAX_IMAGES_PER_BATCH, MAX_VIDEOS_PER_BATCH, MODEL_SIZES, TASK_DB_FILE,
    UPLOAD_DIR, ENABLE_REVEAL_OUTPUT_DIR, ASSET_DB_FILE, ASSET_ROOT, MAX_ASSET_UPLOAD_BYTES,
)
from asset_store import AssetInUseError, AssetNotFoundError, AssetStore, AssetStoreError
from model_catalog import CATALOG_UPDATED_AT, PRICE_NOTE
from task_schema import AssetReference, build_generation_job
from pipeline_preflight import PipelinePreflightError, preflight_jobs
from image_utils import PROMPT_ARCHIVE_EXTS, PROMPT_FILE_EXTS, parse_prompt_archive, parse_prompt_file
from video_models import build_video_payload, public_video_models
from creative_agent import CreativeAgent
from version import APP_VERSION
from folder_picker import available as folder_picker_available, select_directory, FolderPickerError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
OUTPUT_ROOT = ROOT / DEFAULT_OUTPUT_DIR
VIDEO_OUTPUT_ROOT = ROOT / DEFAULT_VIDEO_OUTPUT_DIR
UPLOAD_ROOT = ROOT / UPLOAD_DIR
ASSET_ROOT_PATH = Path(ASSET_ROOT).expanduser()
if not ASSET_ROOT_PATH.is_absolute():
    ASSET_ROOT_PATH = ROOT / ASSET_ROOT_PATH
ASSET_DB_PATH = Path(ASSET_DB_FILE).expanduser()
if not ASSET_DB_PATH.is_absolute():
    ASSET_DB_PATH = ROOT / ASSET_DB_PATH
OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
VIDEO_OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)

asset_store = AssetStore(ASSET_ROOT_PATH, ASSET_DB_PATH)
store = BatchStore(TASK_DB_FILE)
manager = BatchManager(store, asset_store=asset_store)
agent = CreativeAgent(TASK_DB_FILE, str(UPLOAD_ROOT / "deepseek-settings.json"))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    manager.start()
    yield
    agent.shutdown()
    manager.shutdown()


app = FastAPI(title="LgyPainter", version=APP_VERSION, lifespan=lifespan)
app.mount("/assets", StaticFiles(directory=STATIC_DIR), name="assets")
app.mount("/generated", StaticFiles(directory=OUTPUT_ROOT), name="generated")
app.mount("/generated-videos", StaticFiles(directory=VIDEO_OUTPUT_ROOT), name="generated-videos")


def require_access(x_access_token: str = Header(default="")) -> None:
    if APP_ACCESS_TOKEN and x_access_token != APP_ACCESS_TOKEN:
        raise HTTPException(status_code=401, detail="访问口令不正确")


def _require_task_title(title: str) -> str:
    """任务名既是项目识别名，也是结果目录的逻辑归属。"""
    if not title.strip():
        raise ValueError("任务名称不能为空")
    return title


class PromptRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(min_length=1, max_length=20000)
    images: list[str] = Field(default_factory=list, max_length=64)


class BatchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["quick", "prompt_batch"] = "quick"
    title: str = Field(min_length=1, max_length=80)
    model: str
    size: str
    resolution: str = ""
    prompt: str = Field(default="", max_length=20000)
    prompts: list[str] = Field(default_factory=list, max_length=1000)
    count_per_prompt: int = Field(default=1, ge=1, le=1000)
    output_root: str = Field(default="", max_length=1024)
    input_assets: list[AssetReference] = Field(default_factory=list, max_length=64)
    rows: list[PromptRow] = Field(default_factory=list, max_length=1000)

    @model_validator(mode="after")
    def validate_model_and_content(self):
        _require_task_title(self.title)
        if self.model not in MODEL_SIZES:
            raise ValueError("不支持的模型")
        if self.size not in MODEL_SIZES[self.model]:
            raise ValueError("该模型不支持所选尺寸")
        model_resolutions = IMAGE_MODELS[self.model].get("resolutions", [])
        if self.resolution and self.resolution not in model_resolutions:
            raise ValueError("该图片模型不支持所选分辨率")
        if self.kind == "prompt_batch" and not self.prompts and not self.rows:
            raise ValueError("批量 Prompt 不能为空")
        if self.kind != "prompt_batch" and not self.prompt.strip():
            raise ValueError("Prompt 不能为空")
        return self


class VideoBatchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=80)
    model: str
    prompt: str = Field(default="", max_length=20000)
    prompts: list[str] = Field(default_factory=list, max_length=100)
    count_per_prompt: int = Field(default=1, ge=1, le=100)
    seconds: int = Field(ge=1, le=60)
    size: str = ""
    resolution: str = ""
    fps: int | None = Field(default=None, ge=1, le=60)
    generate_audio: bool | None = None
    output_root: str = Field(default="", max_length=1024)
    input_assets: list[AssetReference] = Field(default_factory=list, max_length=64)
    rows: list[PromptRow] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def validate_content(self):
        _require_task_title(self.title)
        if not self.prompt.strip() and not any(value.strip() for value in self.prompts) and not self.rows:
            raise ValueError("视频 Prompt 不能为空")
        return self


class ResubmitCreate(BaseModel):
    """从失败子任务创建新批次的可编辑参数。"""
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=80)
    model: str
    size: str
    count_per_item: int = Field(default=1, ge=1, le=1000)
    seconds: int | None = Field(default=None, ge=1, le=60)
    resolution: str = ""
    fps: int | None = Field(default=None, ge=1, le=60)
    generate_audio: bool | None = None

    @model_validator(mode="after")
    def validate_title(self):
        _require_task_title(self.title)
        return self


class AssetTagsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tags: list[str] = Field(default_factory=list, max_length=30)


class AssetLinkCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: str = Field(min_length=1, max_length=80)
    batch_id: str = Field(default="", max_length=80)


def _reference_capability_for(kind: str) -> str:
    return {"image": "images", "video": "videos", "audio": "audios"}[kind]


def _validate_input_assets(input_assets: list[AssetReference], *, model: str,
                           media_type: str) -> list[dict]:
    """Validate local references before a batch is made visible to the worker."""
    if not input_assets:
        return []
    _require_local_asset_library()
    catalog = IMAGE_MODELS if media_type == "image" else public_video_models()
    capability = catalog.get(model)
    if not capability:
        raise HTTPException(status_code=400, detail="不支持的模型")
    capabilities = capability.get("input_capabilities") or {}
    normalized = [reference.model_dump(mode="json") for reference in input_assets]
    counts: dict[str, int] = {}
    for reference in normalized:
        try:
            asset = asset_store.get_asset(reference["asset_id"])
        except AssetNotFoundError as exc:
            raise HTTPException(status_code=400, detail=f"参考素材不存在：{reference['asset_id']}") from exc
        if asset["kind"] != reference["kind"]:
            raise HTTPException(status_code=400, detail=f"参考素材类型不匹配：{asset['filename']}")
        key = _reference_capability_for(reference["kind"])
        counts[key] = counts.get(key, 0) + 1
    for key, count in counts.items():
        rule = capabilities.get(key) or {}
        status = rule.get("status", "unknown")
        maximum = rule.get("max_items")
        if status == "unsupported":
            raise HTTPException(status_code=400, detail=f"所选模型不支持{key}参考素材")
        if maximum is not None and count > maximum:
            raise HTTPException(status_code=400, detail=f"所选模型最多支持 {maximum} 个{key}参考素材")
    return normalized


def _link_item_assets(batch_id: str, items: list[dict]) -> None:
    for item in items:
        refs = item.get("input_assets") or []
        if refs:
            asset_store.link_assets(
                job_id=item["job_id"], batch_id=batch_id,
                asset_ids=[reference["asset_id"] for reference in refs],
            )


def _build_items(payload: BatchCreate) -> list[dict]:
    items: list[dict] = []
    options = {"size": payload.size, "resolution": payload.resolution}
    input_assets = _validate_input_assets(payload.input_assets, model=payload.model, media_type="image")

    def item_for(prompt: str, refs: list[dict]) -> dict:
        job = build_generation_job(
            media_type="image", model=payload.model, prompt=prompt,
            parameters=options, output={"count": 1},
            input_assets=[AssetReference.model_validate(reference) for reference in refs],
        )
        return {
            "job_id": job["job_id"], "job": job, "prompt": prompt,
            "options": options, "input_assets": refs,
        }

    if payload.rows:
        if payload.input_assets:
            raise HTTPException(status_code=400, detail="逐条素材与共享素材不能同时使用")
        seen_rows = set()
        for row in payload.rows:
            identity = (row.prompt.strip(), tuple(row.images))
            if identity in seen_rows:
                continue
            seen_rows.add(identity)
            refs = _validate_input_assets([AssetReference(asset_id=asset_id, kind="image") for asset_id in row.images], model=payload.model, media_type="image")
            items.extend(item_for(row.prompt.strip(), refs) for _ in range(payload.count_per_prompt))
    elif payload.kind == "prompt_batch":
        prompts = list(dict.fromkeys(prompt.strip() for prompt in payload.prompts if prompt.strip()))
        for prompt in prompts:
            items.extend(item_for(prompt, input_assets) for _ in range(payload.count_per_prompt))
    else:
        items = [item_for(payload.prompt.strip(), input_assets) for _ in range(payload.count_per_prompt)]

    if not items:
        raise HTTPException(status_code=400, detail="没有可生成的任务")
    if len(items) > MAX_IMAGES_PER_BATCH:
        raise HTTPException(
            status_code=400,
            detail=f"单批次最多生成 {MAX_IMAGES_PER_BATCH} 张，当前为 {len(items)} 张",
        )
    return items


def _build_video_items(payload: VideoBatchCreate) -> tuple[list[dict], dict]:
    prompts = list(dict.fromkeys(value.strip() for value in payload.prompts if value.strip()))
    if payload.rows:
        unique_rows = list({(row.prompt.strip(), tuple(row.images)): row for row in reversed(payload.rows)}.values())[::-1]
        prompts = [row.prompt.strip() for row in unique_rows]
    if not prompts:
        prompts = [payload.prompt.strip()]
    options = {
        "seconds": payload.seconds,
        "resolution": payload.resolution.strip(),
        "fps": payload.fps,
        "generate_audio": payload.generate_audio,
    }
    input_assets = _validate_input_assets(payload.input_assets, model=payload.model, media_type="video")
    validated = build_video_payload(
        model=payload.model, prompt=prompts[0], seconds=payload.seconds,
        size=payload.size, resolution=payload.resolution,
        generate_audio=payload.generate_audio, fps=payload.fps,
    )
    options["size"] = validated["size"]
    items = []
    if payload.rows and payload.input_assets:
        raise HTTPException(status_code=400, detail="逐条素材与共享素材不能同时使用")
    for index, prompt in enumerate(prompts):
        refs = _validate_input_assets([AssetReference(asset_id=asset_id, kind="image") for asset_id in unique_rows[index].images], model=payload.model, media_type="video") if payload.rows else input_assets
        for _ in range(payload.count_per_prompt):
            job = build_generation_job(
                media_type="video", model=payload.model, prompt=prompt,
                parameters=options, output={"count": 1},
                input_assets=[AssetReference.model_validate(reference) for reference in refs],
            )
            items.append({
                "job_id": job["job_id"], "job": job, "prompt": prompt,
                "options": options, "input_assets": refs,
            })
    if len(items) > MAX_VIDEOS_PER_BATCH:
        raise HTTPException(
            status_code=400,
            detail=f"单批次最多生成 {MAX_VIDEOS_PER_BATCH} 个视频，当前为 {len(items)} 个",
        )
    return items, options


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/config")
def get_config():
    return {
        "app_name": "LgyPainter",
        "version": APP_VERSION,
        "models": MODEL_SIZES,
        "image_models": IMAGE_MODELS,
        "video_models": public_video_models(),
        "catalog": {
            "updated_at": CATALOG_UPDATED_AT,
            "price_note": PRICE_NOTE,
            "image_model_count": len(IMAGE_MODELS),
            "video_model_count": len(public_video_models()),
        },
        "auth_required": bool(APP_ACCESS_TOKEN),
        "features": {
            "video_generation": True, "prompt_file_upload": True,
            "task_pagination": True, "usage_statistics": True,
            "reconfigured_resubmit": True,
            "reveal_output_directory": _can_reveal_output_directory(),
            "output_directory_picker": _can_select_output_directory(),
        },
        "limits": {
            "max_active_batches": MAX_ACTIVE_BATCHES,
            "global_generation_concurrency": GLOBAL_GENERATION_CONCURRENCY,
            "generation_concurrency_per_batch": None,
            "max_images_per_batch": MAX_IMAGES_PER_BATCH,
            "video_concurrency_per_batch": None,
            "max_videos_per_batch": MAX_VIDEOS_PER_BATCH,
        },
    }


@app.get("/api/status", dependencies=[Depends(require_access)])
def get_status():
    return manager.status()


@app.post("/api/session/verify", dependencies=[Depends(require_access)])
def verify_session():
    return {"ok": True}


@app.post("/api/uploads/prompts", dependencies=[Depends(require_access)])
async def upload_prompts(file: UploadFile = File(...)):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in (*PROMPT_FILE_EXTS, *PROMPT_ARCHIVE_EXTS):
        raise HTTPException(status_code=400, detail=f"不支持的 Prompt 文件格式: {suffix}")
    token = f"prompt_{uuid.uuid4().hex}{suffix}"
    destination = UPLOAD_ROOT / token
    try:
        with destination.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                if out.tell() + len(chunk) > 52 * 1024 * 1024:
                    raise HTTPException(status_code=413, detail="上传文件过大")
                out.write(chunk)
        def import_image(name, data):
            _require_local_asset_library()
            if len(data) > MAX_ASSET_UPLOAD_BYTES:
                raise ValueError(f"素材过大：{name}")
            staged = asset_store.staging_path(name)
            try:
                staged.write_bytes(data)
                return asset_store.import_staged_file(staged, name)[0]["id"]
            finally:
                staged.unlink(missing_ok=True)
        prompts = parse_prompt_archive(str(destination), import_image) if suffix in PROMPT_ARCHIVE_EXTS else parse_prompt_file(str(destination))
        if prompts and isinstance(prompts[0], dict):
            return {"rows": prompts, "count": len(prompts)}
    except (ValueError, ImportError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        destination.unlink(missing_ok=True)
    return {"prompts": prompts, "count": len(prompts)}


@app.post("/api/assets", dependencies=[Depends(require_access)])
async def import_asset(file: UploadFile = File(...), tags: str = Form(default="")):
    """Stream an image or video into the local, content-addressed asset library."""
    _require_local_asset_library()
    filename = file.filename or ""
    destination = asset_store.staging_path(filename)
    written = 0
    try:
        with destination.open("wb") as handle:
            while chunk := await file.read(1024 * 1024):
                written += len(chunk)
                if written > MAX_ASSET_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail=f"单个素材不能超过 {MAX_ASSET_UPLOAD_BYTES // (1024 * 1024)} MB",
                    )
                handle.write(chunk)
        asset, deduplicated = asset_store.import_staged_file(
            destination, filename, _parse_asset_tags(tags))
    except HTTPException:
        raise
    except AssetStoreError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        destination.unlink(missing_ok=True)
    return {"asset": asset, "deduplicated": deduplicated}


@app.get("/api/assets", dependencies=[Depends(require_access)])
def list_assets(kind: str = "", query: str = "", tag: str = "",
                created_after: float | None = None, created_before: float | None = None,
                page: int = 1, page_size: int = 48):
    _require_local_asset_library()
    try:
        return asset_store.list_assets(
            kind=kind, query=query, tag=tag, created_after=created_after,
            created_before=created_before, page=page, page_size=page_size)
    except AssetStoreError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/assets/{asset_id}", dependencies=[Depends(require_access)])
def get_asset(asset_id: str):
    _require_local_asset_library()
    try:
        asset = asset_store.get_asset(asset_id)
        asset["links"] = asset_store.list_links(asset_id)
        return asset
    except AssetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/assets/{asset_id}/file", dependencies=[Depends(require_access)])
def get_asset_file(asset_id: str):
    _require_local_asset_library()
    try:
        path = asset_store.file_path(asset_id)
    except AssetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(path)


@app.get("/api/assets/{asset_id}/thumbnail", dependencies=[Depends(require_access)])
def get_asset_thumbnail(asset_id: str):
    _require_local_asset_library()
    try:
        path = asset_store.file_path(asset_id, thumbnail=True)
    except AssetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return FileResponse(path, media_type="image/jpeg")


@app.put("/api/assets/{asset_id}/tags", dependencies=[Depends(require_access)])
def update_asset_tags(asset_id: str, payload: AssetTagsUpdate):
    _require_local_asset_library()
    try:
        return asset_store.set_tags(asset_id, payload.tags)
    except AssetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/assets/{asset_id}/links", dependencies=[Depends(require_access)])
def record_asset_link(asset_id: str, payload: AssetLinkCreate):
    _require_local_asset_library()
    try:
        asset_store.link_assets(job_id=payload.job_id, batch_id=payload.batch_id,
                                asset_ids=[asset_id])
    except AssetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True}


class AssetRemoval(BaseModel):
    ids: list[str] = Field(default_factory=list)
    clear_all: bool = False


@app.post("/api/assets/bulk-delete", dependencies=[Depends(require_access)])
def bulk_delete_assets(payload: AssetRemoval):
    _require_local_asset_library()
    if payload.clear_all == bool(payload.ids):
        raise HTTPException(status_code=400, detail="请选择指定素材或清空全库")
    ids = asset_store.asset_ids() if payload.clear_all else set(payload.ids)
    deleted = skipped = 0
    for asset_id in ids:
        try:
            asset_store.delete_asset(asset_id)
            deleted += 1
        except (AssetInUseError, AssetNotFoundError):
            skipped += 1
    return {"deleted": deleted, "skipped": skipped}


@app.delete("/api/assets/{asset_id}", dependencies=[Depends(require_access)])
def delete_asset(asset_id: str):
    _require_local_asset_library()
    try:
        asset_store.delete_asset(asset_id)
    except AssetInUseError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except AssetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"ok": True}


@app.post("/api/pipeline/preflight", dependencies=[Depends(require_access)])
async def preflight_pipeline(file: UploadFile = File(...)):
    """Parse and validate a JSONL generation plan without provider submission."""
    _require_local_asset_library()
    if not (file.filename or "").lower().endswith(".jsonl"):
        raise HTTPException(status_code=400, detail="流水线计划必须是 .jsonl 文件")
    try:
        content = await file.read()
        return preflight_jobs(
            content,
            image_models=IMAGE_MODELS,
            video_models=public_video_models(),
            get_asset=asset_store.get_asset,
        )
    except PipelinePreflightError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _safe_task_name(task_name: str, batch_id: str) -> str:
    safe_name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", task_name)
    safe_name = re.sub(r"\s+", " ", safe_name).strip(" ._")[:48]
    return safe_name or batch_id


def _resolve_output_root(requested_root: str, default_root: Path) -> Path:
    """使用默认目录或用户选择的绝对目录作为任务目录的父级。"""
    if not requested_root.strip():
        return default_root
    candidate = Path(requested_root.strip()).expanduser()
    if not candidate.is_absolute():
        raise HTTPException(status_code=400, detail="输出位置必须是绝对路径")
    try:
        candidate.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"无法创建输出位置：{exc}") from exc
    if not candidate.is_dir():
        raise HTTPException(status_code=400, detail="输出位置不是文件夹")
    return candidate.resolve()


def _create_output_directory(root: Path, task_name: str, batch_id: str) -> str:
    """将同名任务归入一个项目目录，每次提交保留独立、可安全删除的批次目录。"""
    project_name = _safe_task_name(task_name, batch_id)
    project_dir = root / project_name
    project_dir.mkdir(parents=True, exist_ok=True)
    run_name = time.strftime("%Y%m%d-%H%M%S") + f"_{batch_id.removeprefix('batch_')}"
    candidate = project_dir / run_name
    candidate.mkdir()
    (candidate / ".lgypainter-batch").write_text(batch_id, encoding="utf-8")
    return str(candidate)


def _managed_output_directory(output_dir: str, batch_id: str = "") -> Path | None:
    candidate = Path(output_dir).resolve()
    roots = (OUTPUT_ROOT.resolve(), VIDEO_OUTPUT_ROOT.resolve())
    if any(candidate != root and root in candidate.parents for root in roots):
        return candidate
    marker = candidate / ".lgypainter-batch"
    if batch_id and marker.is_file():
        try:
            if marker.read_text(encoding="utf-8").strip() == batch_id:
                return candidate
        except OSError:
            pass
    return None


def _can_reveal_output_directory() -> bool:
    return sys.platform == "win32" and ENABLE_REVEAL_OUTPUT_DIR


def _can_select_output_directory() -> bool:
    return os.getenv("APP_DEPLOYMENT_MODE", "local") != "cloud" and folder_picker_available()


def _local_asset_library_available() -> bool:
    """A hosted service must not expose its server disk as a user's asset library."""
    return os.getenv("APP_DEPLOYMENT_MODE", "local") != "cloud"


def _require_local_asset_library() -> None:
    if not _local_asset_library_available():
        raise HTTPException(status_code=409, detail="云端服务暂不提供本地素材库")


def _parse_asset_tags(raw: str) -> list[str]:
    if not raw.strip():
        return []
    return [tag.strip() for tag in raw.replace("\n", ",").split(",") if tag.strip()]


@app.post("/api/output-directory/select", dependencies=[Depends(require_access)])
def select_output_directory(request: Request):
    """Only local users may open a native window on the service computer."""
    if not _can_select_output_directory():
        raise HTTPException(status_code=409, detail="当前服务不支持本机目录窗口，请使用默认位置")
    if not request.client or request.client.host not in {"127.0.0.1", "::1"}:
        raise HTTPException(status_code=403, detail="目录窗口仅允许本机访问")
    origin = request.headers.get("origin")
    if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
        raise HTTPException(status_code=403, detail="不允许跨站打开目录窗口")
    try:
        selected = select_directory()
    except FolderPickerError as exc:
        raise HTTPException(status_code=500, detail=f"无法打开文件夹选择器：{exc}") from exc
    return {"path": selected}


def _retry_title(source_title: str, requested_title: str) -> str:
    return _require_task_title(requested_title)[:80]


def _failed_source_items(batch: dict) -> list[dict]:
    items = [item for item in batch.get("items", []) if item["status"] in {"failed", "cancelled"}]
    if not items:
        raise HTTPException(status_code=409, detail="没有可重新提交的失败或已停止任务")
    legacy_fields = ("reference_mode", "reference_videos", "reference_audios")
    if any(item.get("references") for item in batch.get("items", [])) or any(
        (batch.get("request") or {}).get(field) for field in legacy_fields
    ):
        raise HTTPException(status_code=409, detail="当前版本已取消参考素材，请创建新的纯文本任务")
    return items


@app.post("/api/batches", dependencies=[Depends(require_access)])
def create_batch(payload: BatchCreate):
    items = _build_items(payload)
    task_name = payload.title.strip()
    output_root = _resolve_output_root(payload.output_root, OUTPUT_ROOT)
    batch_id = f"pending_{uuid.uuid4().hex[:8]}"
    output_dir = str(OUTPUT_ROOT / batch_id)
    # Store 生成最终 ID 后，再使用该 ID 对应的独立目录。
    real_id = store.create_batch(
        payload.kind, task_name, payload.model, payload.size, output_dir, items,
        request={"count_per_prompt": payload.count_per_prompt,
                 "resolution": payload.resolution,
                 "input_assets": [reference.model_dump(mode="json") for reference in payload.input_assets]},
    )
    _link_item_assets(real_id, items)
    real_output = _create_output_directory(output_root, task_name, real_id)
    store.set_output_dir(real_id, real_output)
    manager.submit(real_id)
    return store.get_batch(real_id)


@app.post("/api/batches/validate", dependencies=[Depends(require_access)])
def validate_batch(payload: BatchCreate):
    items = _build_items(payload)
    return {"total": len(items), "items": [{"prompt": item["prompt"], "input_assets": item["input_assets"]} for item in items]}


@app.post("/api/video-batches", dependencies=[Depends(require_access)])
def create_video_batch(payload: VideoBatchCreate):
    try:
        items, options = _build_video_items(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    task_name = payload.title.strip()
    output_root = _resolve_output_root(payload.output_root, VIDEO_OUTPUT_ROOT)
    placeholder_dir = str(VIDEO_OUTPUT_ROOT / f"pending_{uuid.uuid4().hex[:8]}")
    real_id = store.create_batch(
        "video", task_name, payload.model, options["size"],
        placeholder_dir, items, media_type="video",
        request={**options, "count_per_prompt": payload.count_per_prompt},
    )
    _link_item_assets(real_id, items)
    store.set_output_dir(real_id, _create_output_directory(output_root, task_name, real_id))
    manager.submit(real_id)
    return store.get_batch(real_id)


@app.post("/api/video-batches/validate", dependencies=[Depends(require_access)])
def validate_video_batch(payload: VideoBatchCreate):
    try:
        items, _ = _build_video_items(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"total": len(items), "items": [{"prompt": item["prompt"], "input_assets": item["input_assets"]} for item in items]}


@app.get("/api/batches", dependencies=[Depends(require_access)])
def list_batches(page: int = 1, page_size: int = 20, status: str | None = None,
                 media_type: str | None = None, include_archived: bool = False):
    return store.list_batches_page(
        page, page_size, status, media_type, include_archived)


@app.get("/api/batches/{batch_id}", dependencies=[Depends(require_access)])
def get_batch(batch_id: str, page: int = 1, page_size: int = 24):
    batch = store.get_batch_page(batch_id, page, page_size)
    if not batch:
        raise HTTPException(status_code=404, detail="批次不存在")
    return batch


@app.get("/api/batches/{batch_id}/prompts", dependencies=[Depends(require_access)])
def get_batch_prompts(batch_id: str):
    """提供可复制/复用的逻辑 Prompt 列表，不加载生成文件。"""
    batch = store.get_batch(batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="批次不存在")
    return {"batch_id": batch_id, "prompts": store.list_unique_prompts(batch_id)}


@app.get("/api/batches/{batch_id}/previews", dependencies=[Depends(require_access)])
def get_batch_previews(batch_id: str):
    """只返回已生成结果的轻量索引，预览媒体在用户切换时才按需加载。"""
    batch = store.get_batch(batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="批次不存在")
    return {
        "batch_id": batch_id,
        "media_type": batch["media_type"],
        "items": store.list_preview_items(batch_id),
    }


@app.get("/api/batches/{batch_id}/items/{item_id}/results/{result_index}")
def get_result_file(batch_id: str, item_id: str, result_index: int):
    """按任务记录提供结果文件，兼容默认输出目录与用户自选目录。"""
    if result_index < 0:
        raise HTTPException(status_code=404, detail="结果不存在")
    batch = store.get_batch(batch_id)
    item = store.get_item(batch_id, item_id)
    if not batch or not item:
        raise HTTPException(status_code=404, detail="任务或结果不存在")
    results = item.get("result_paths", [])
    if result_index >= len(results):
        raise HTTPException(status_code=404, detail="结果不存在")
    output_dir = Path(batch["output_dir"]).resolve()
    result_path = Path(results[result_index])
    candidate = (output_dir / result_path).resolve()
    try:
        candidate.relative_to(output_dir)
    except ValueError:
        candidate = Path()
    # 兼容 v5.3.0 及以前按默认输出根目录保存的相对路径。
    if not candidate.is_file():
        legacy_root = VIDEO_OUTPUT_ROOT if batch.get("media_type") == "video" else OUTPUT_ROOT
        legacy_candidate = (legacy_root / result_path).resolve()
        try:
            legacy_candidate.relative_to(legacy_root.resolve())
        except ValueError:
            raise HTTPException(status_code=404, detail="结果路径无效")
        candidate = legacy_candidate
    if not candidate.is_file():
        raise HTTPException(status_code=404, detail="结果文件尚不可用")
    return FileResponse(candidate, filename=candidate.name)


def _remove_batch_output(output_dir: str, batch_id: str) -> None:
    """只清理受应用管理的结果目录，避免历史数据污染造成越界删除。"""
    candidate = _managed_output_directory(output_dir, batch_id)
    if candidate:
        shutil.rmtree(candidate, ignore_errors=True)


@app.delete("/api/batches/{batch_id}", dependencies=[Depends(require_access)])
def delete_batch(batch_id: str):
    try:
        batch = store.delete_finished_batch(batch_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not batch:
        raise HTTPException(status_code=404, detail="批次不存在")
    _remove_batch_output(batch["output_dir"], batch_id)
    return {"ok": True, "message": "任务及本地结果已删除"}


@app.post("/api/batches/{batch_id}/reveal-output", dependencies=[Depends(require_access)])
def reveal_output_directory(batch_id: str):
    if not _can_reveal_output_directory():
        raise HTTPException(status_code=409, detail="打开结果文件夹仅在启用该功能的 Windows 本机服务中可用")
    batch = store.get_batch(batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="批次不存在")
    output_dir = _managed_output_directory(batch["output_dir"], batch_id)
    if not output_dir:
        raise HTTPException(status_code=403, detail="结果目录不在应用管理范围内")
    if not output_dir.is_dir():
        raise HTTPException(status_code=404, detail="结果目录尚未创建，请等待任务开始生成")
    try:
        subprocess.Popen(["explorer.exe", str(output_dir)])
    except OSError as exc:
        logger.warning("无法打开结果目录 %s: %s", output_dir, exc)
        raise HTTPException(status_code=500, detail="无法启动 Windows 文件资源管理器") from exc
    return {"ok": True, "message": "已在文件资源管理器中打开结果目录"}


@app.get("/api/statistics", dependencies=[Depends(require_access)])
def get_statistics(days: int = 30):
    return store.usage_statistics(days)


@app.post("/api/batches/{batch_id}/cancel", dependencies=[Depends(require_access)])
def cancel_batch(batch_id: str):
    batch = store.get_batch(batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="批次不存在")
    if not store.request_cancel(batch_id):
        raise HTTPException(status_code=409, detail="当前状态不能停止")
    store.cancel_pending_items(batch_id)
    store.refresh_counts(batch_id)
    if batch["status"] == "queued":
        store.set_batch_status(batch_id, "cancelled")
    return {"ok": True, "message": "已停止提交新任务，正在运行的任务会完成"}


@app.post("/api/batches/{batch_id}/retry", dependencies=[Depends(require_access)])
def retry_batch(batch_id: str):
    batch = store.get_batch(batch_id, include_items=True)
    if not batch:
        raise HTTPException(status_code=404, detail="批次不存在")
    legacy_fields = ("reference_mode", "reference_videos", "reference_audios")
    if any(item.get("references") for item in batch.get("items", [])) or any(
        (batch.get("request") or {}).get(field) for field in legacy_fields
    ):
        raise HTTPException(
            status_code=409,
            detail="当前版本已取消参考素材，请使用纯文本 Prompt 创建新任务",
        )
    count = store.retry_failed(batch_id)
    if not count:
        raise HTTPException(status_code=409, detail="没有可重试的失败或取消任务")
    manager.submit(batch_id)
    return {"ok": True, "retried": count}


@app.post("/api/batches/{batch_id}/resubmit", dependencies=[Depends(require_access)])
def resubmit_failed_items(batch_id: str, payload: ResubmitCreate):
    source = store.get_batch(batch_id, include_items=True)
    if not source:
        raise HTTPException(status_code=404, detail="批次不存在")
    source_items = _failed_source_items(source)
    title = _retry_title(source["title"], payload.title)
    source_meta = {
        "source_batch_id": source["id"],
        "source_item_ids": [item["id"] for item in source_items],
        "retry_mode": "reconfigured",
    }

    if source["media_type"] == "image":
        # 复用既有图片模型与尺寸校验，同时保留失败项中相同 Prompt 的独立次数。
        image_resolution = str((source.get("request") or {}).get("resolution") or "")
        try:
            BatchCreate(kind="prompt_batch", title=title, model=payload.model, size=payload.size,
                        resolution=image_resolution,
                        prompts=[item["prompt"] for item in source_items])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        items = [
            {"prompt": item["prompt"]}
            for item in source_items for _ in range(payload.count_per_item)
        ]
        if len(items) > MAX_IMAGES_PER_BATCH:
            raise HTTPException(status_code=400, detail=f"单批次最多生成 {MAX_IMAGES_PER_BATCH} 张，当前为 {len(items)} 张")
        placeholder_dir = str(OUTPUT_ROOT / f"pending_{uuid.uuid4().hex[:8]}")
        real_id = store.create_batch(
            "retry", title, payload.model, payload.size, placeholder_dir, items,
            request={**source_meta, "resolution": image_resolution},
        )
        store.set_output_dir(real_id, _create_output_directory(OUTPUT_ROOT, title, real_id))
    else:
        if payload.seconds is None:
            raise HTTPException(status_code=400, detail="视频重新提交需要指定时长")
        try:
            validated = build_video_payload(
                model=payload.model, prompt=source_items[0]["prompt"],
                seconds=payload.seconds, size=payload.size,
                resolution=payload.resolution, generate_audio=payload.generate_audio,
                fps=payload.fps,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        options = {
            "seconds": payload.seconds,
            "size": validated["size"],
            "resolution": payload.resolution.strip(),
            "fps": payload.fps,
            "generate_audio": payload.generate_audio,
        }
        items = [
            {"prompt": item["prompt"], "options": options}
            for item in source_items for _ in range(payload.count_per_item)
        ]
        if len(items) > MAX_VIDEOS_PER_BATCH:
            raise HTTPException(status_code=400, detail=f"单批次最多生成 {MAX_VIDEOS_PER_BATCH} 个视频，当前为 {len(items)} 个")
        placeholder_dir = str(VIDEO_OUTPUT_ROOT / f"pending_{uuid.uuid4().hex[:8]}")
        real_id = store.create_batch(
            "retry", title, payload.model, validated["size"], placeholder_dir, items,
            media_type="video", request={**options, **source_meta},
        )
        store.set_output_dir(real_id, _create_output_directory(VIDEO_OUTPUT_ROOT, title, real_id))

    manager.submit(real_id)
    return store.get_batch(real_id)


class AgentMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=8000)


class AgentEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft: dict
    revision: int


class AgentSubmit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int


class AgentConfirm(AgentSubmit):
    mode: Literal["manual", "auto"] = "manual"


class AgentSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    api_key: str = Field(min_length=1, max_length=512)


def _agent_call(function, *args):
    try:
        return function(*args)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="对话不存在") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/agent/config", dependencies=[Depends(require_access)])
def agent_config():
    return agent.config()


@app.put("/api/agent/config", dependencies=[Depends(require_access)])
def agent_settings(payload: AgentSettings):
    return _agent_call(agent.configure, payload.api_key)


@app.post("/api/agent/sessions", dependencies=[Depends(require_access)])
def agent_create():
    return agent.create()


@app.get("/api/agent/sessions", dependencies=[Depends(require_access)])
def agent_history(limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0)):
    return agent.history(limit, offset)


@app.get("/api/agent/sessions/{sid}", dependencies=[Depends(require_access)])
def agent_session(sid: str):
    return _agent_call(agent.get, sid)


@app.post("/api/agent/sessions/{sid}/messages", dependencies=[Depends(require_access)])
def agent_message(sid: str, payload: AgentMessage):
    if not payload.message.strip():
        raise HTTPException(status_code=400, detail="请输入需求")
    return _agent_call(agent.start, sid, payload.message.strip())


@app.put("/api/agent/sessions/{sid}/draft", dependencies=[Depends(require_access)])
def agent_edit(sid: str, payload: AgentEdit):
    return _agent_call(agent.edit, sid, payload.draft, payload.revision)


@app.post("/api/agent/sessions/{sid}/expand", dependencies=[Depends(require_access)])
def agent_expand(sid: str):
    return _agent_call(agent.start, sid, None, True)


@app.post("/api/agent/sessions/{sid}/stop", dependencies=[Depends(require_access)])
def agent_stop(sid: str):
    return _agent_call(agent.stop, sid)


@app.post("/api/agent/sessions/{sid}/confirm", dependencies=[Depends(require_access)])
def agent_confirm(sid: str, payload: AgentConfirm):
    return _agent_call(agent.confirm, sid, payload.revision, payload.mode)


@app.post("/api/agent/sessions/{sid}/submit", dependencies=[Depends(require_access)])
def agent_submit(sid: str, payload: AgentSubmit):
    return _agent_call(agent.submit, sid, payload.revision)


def _submit_agent_draft(draft: dict):
    common = {key: draft[key] for key in ("title", "model", "size", "prompts", "count_per_prompt")}
    if draft["media_type"] == "image":
        return create_batch(BatchCreate(kind="prompt_batch", **common))
    return create_video_batch(VideoBatchCreate(**common, **{
        key: draft[key] for key in ("seconds", "resolution", "fps")}))


agent.submit_callback = _submit_agent_draft


def main() -> None:
    uvicorn.run("app:app", host=APP_HOST, port=APP_PORT, reload=False, access_log=False)


if __name__ == "__main__":
    main()
