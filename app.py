"""LgyPainter Web 服务入口。"""
from __future__ import annotations

import logging
import os
import sys
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

# Clash 等系统代理不应接管本地应用自检和浏览器请求。
for variable in ("NO_PROXY", "no_proxy"):
    existing = os.environ.get(variable, "")
    values = [value for value in existing.split(",") if value]
    for local_host in ("127.0.0.1", "localhost"):
        if local_host not in values:
            values.append(local_host)
    os.environ[variable] = ",".join(values)

import uvicorn
from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, model_validator

from batch_manager import BatchManager
from batch_store import BatchStore
from config import (
    APP_ACCESS_TOKEN, APP_HOST, APP_PORT, BATCH_GENERATION_CONCURRENCY,
    DEFAULT_OUTPUT_DIR, DEFAULT_VIDEO_OUTPUT_DIR, MAX_ACTIVE_BATCHES,
    MAX_IMAGES_PER_BATCH, MAX_REFERENCE_IMAGE_BYTES, MAX_VIDEOS_PER_BATCH,
    MODEL_SIZES, TASK_DB_FILE, UPLOAD_DIR, VIDEO_GENERATION_CONCURRENCY,
)
from image_utils import PROMPT_FILE_EXTS, SUPPORTED_EXTENSIONS, parse_prompt_file
from video_models import build_video_payload, public_video_models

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
OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
VIDEO_OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)

store = BatchStore(TASK_DB_FILE)
manager = BatchManager(store)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    manager.start()
    yield
    manager.shutdown()


app = FastAPI(title="LgyPainter", version="4.0.0", lifespan=lifespan)
app.mount("/assets", StaticFiles(directory=STATIC_DIR), name="assets")
app.mount("/generated", StaticFiles(directory=OUTPUT_ROOT), name="generated")
app.mount("/generated-videos", StaticFiles(directory=VIDEO_OUTPUT_ROOT), name="generated-videos")


def require_access(x_access_token: str = Header(default="")) -> None:
    if APP_ACCESS_TOKEN and x_access_token != APP_ACCESS_TOKEN:
        raise HTTPException(status_code=401, detail="访问口令不正确")


class BatchCreate(BaseModel):
    kind: Literal["quick", "prompt_batch", "reference_batch"] = "quick"
    title: str = Field(default="", max_length=80)
    model: str
    size: str
    prompt: str = Field(default="", max_length=20000)
    prompts: list[str] = Field(default_factory=list, max_length=1000)
    count_per_prompt: int = Field(default=1, ge=1, le=1000)
    reference_urls: list[str] = Field(default_factory=list, max_length=20)
    reference_tokens: list[str] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def validate_model_and_content(self):
        if self.model not in MODEL_SIZES:
            raise ValueError("不支持的模型")
        if self.size not in MODEL_SIZES[self.model]:
            raise ValueError("该模型不支持所选尺寸")
        if self.kind == "prompt_batch" and not self.prompts:
            raise ValueError("批量 Prompt 不能为空")
        if self.kind != "prompt_batch" and not self.prompt.strip():
            raise ValueError("Prompt 不能为空")
        return self


class VideoBatchCreate(BaseModel):
    title: str = Field(default="", max_length=80)
    model: str
    prompt: str = Field(default="", max_length=20000)
    prompts: list[str] = Field(default_factory=list, max_length=100)
    count_per_prompt: int = Field(default=1, ge=1, le=100)
    seconds: int = Field(ge=1, le=60)
    size: str = ""
    resolution: str = ""
    reference_urls: list[str] = Field(default_factory=list, max_length=14)
    reference_tokens: list[str] = Field(default_factory=list, max_length=14)
    reference_mode: str = ""
    reference_videos: list[str] = Field(default_factory=list, max_length=3)
    reference_audios: list[str] = Field(default_factory=list, max_length=3)
    generate_audio: bool | None = None

    @model_validator(mode="after")
    def validate_content(self):
        if not self.prompt.strip() and not any(value.strip() for value in self.prompts):
            raise ValueError("视频 Prompt 不能为空")
        return self


def _resolve_reference_tokens(tokens: list[str]) -> list[str]:
    paths: list[str] = []
    for token in tokens:
        safe_name = Path(token).name
        path = (UPLOAD_ROOT / safe_name).resolve()
        if path.parent != UPLOAD_ROOT.resolve() or not path.is_file():
            raise HTTPException(status_code=400, detail=f"无效的参考图令牌: {token}")
        paths.append(str(path))
    return paths


def _build_items(payload: BatchCreate) -> list[dict]:
    references = [url.strip() for url in payload.reference_urls if url.strip()]
    references.extend(_resolve_reference_tokens(payload.reference_tokens))
    items: list[dict] = []
    if payload.kind == "prompt_batch":
        prompts = list(dict.fromkeys(prompt.strip() for prompt in payload.prompts if prompt.strip()))
        for prompt in prompts:
            items.extend(
                {"prompt": prompt, "references": references}
                for _ in range(payload.count_per_prompt)
            )
    elif payload.kind == "reference_batch":
        if not references:
            raise HTTPException(status_code=400, detail="参考图批次至少需要一张图片或 URL")
        for reference in references:
            items.extend(
                {"prompt": payload.prompt.strip(), "references": [reference]}
                for _ in range(payload.count_per_prompt)
            )
    else:
        items = [
            {"prompt": payload.prompt.strip(), "references": references}
            for _ in range(payload.count_per_prompt)
        ]

    if not items:
        raise HTTPException(status_code=400, detail="没有可生成的任务")
    if len(items) > MAX_IMAGES_PER_BATCH:
        raise HTTPException(
            status_code=400,
            detail=f"单批次最多生成 {MAX_IMAGES_PER_BATCH} 张，当前为 {len(items)} 张",
        )
    return items


def _build_video_items(payload: VideoBatchCreate) -> tuple[list[dict], dict]:
    references = [url.strip() for url in payload.reference_urls if url.strip()]
    references.extend(_resolve_reference_tokens(payload.reference_tokens))
    prompts = list(dict.fromkeys(
        value.strip() for value in payload.prompts if value.strip()))
    if not prompts:
        prompts = [payload.prompt.strip()]
    options = {
        "seconds": payload.seconds,
        "resolution": payload.resolution.strip(),
        "reference_mode": payload.reference_mode.strip(),
        "reference_videos": [value.strip() for value in payload.reference_videos if value.strip()],
        "reference_audios": [value.strip() for value in payload.reference_audios if value.strip()],
        "generate_audio": payload.generate_audio,
    }
    # 使用原始路径只做数量和参数校验；实际提交前调度器会转换为 data URI。
    validated = build_video_payload(
        model=payload.model, prompt=prompts[0], seconds=payload.seconds,
        size=payload.size, resolution=payload.resolution, images=references,
        reference_mode=payload.reference_mode,
        reference_videos=options["reference_videos"],
        reference_audios=options["reference_audios"],
        generate_audio=payload.generate_audio,
    )
    options["size"] = validated["size"]
    items = [
        {"prompt": prompt, "references": references, "options": options}
        for prompt in prompts for _ in range(payload.count_per_prompt)
    ]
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
        "version": "4.0.0",
        "models": MODEL_SIZES,
        "video_models": public_video_models(),
        "auth_required": bool(APP_ACCESS_TOKEN),
        "features": {"local_reference_upload": True, "video_generation": True},
        "limits": {
            "max_active_batches": MAX_ACTIVE_BATCHES,
            "generation_concurrency_per_batch": BATCH_GENERATION_CONCURRENCY,
            "max_images_per_batch": MAX_IMAGES_PER_BATCH,
            "video_concurrency_per_batch": VIDEO_GENERATION_CONCURRENCY,
            "max_videos_per_batch": MAX_VIDEOS_PER_BATCH,
            "max_reference_image_bytes": MAX_REFERENCE_IMAGE_BYTES,
        },
    }


@app.get("/api/status", dependencies=[Depends(require_access)])
def get_status():
    return manager.status()


@app.post("/api/session/verify", dependencies=[Depends(require_access)])
def verify_session():
    return {"ok": True}


@app.post("/api/uploads/references", dependencies=[Depends(require_access)])
async def upload_references(files: list[UploadFile] = File(...)):
    if len(files) > 50:
        raise HTTPException(status_code=400, detail="一次最多上传 50 张参考图")
    uploaded = []
    for upload in files:
        suffix = Path(upload.filename or "").suffix.lower()
        if suffix not in SUPPORTED_EXTENSIONS:
            raise HTTPException(status_code=400, detail=f"不支持的图片格式: {suffix}")
        token = f"{uuid.uuid4().hex}{suffix}"
        destination = UPLOAD_ROOT / token
        content = await upload.read(MAX_REFERENCE_IMAGE_BYTES + 1)
        if len(content) > MAX_REFERENCE_IMAGE_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"参考图 {upload.filename} 超过单文件大小限制",
            )
        destination.write_bytes(content)
        uploaded.append({"token": token, "name": upload.filename})
    return {"files": uploaded}


@app.post("/api/uploads/prompts", dependencies=[Depends(require_access)])
async def upload_prompts(file: UploadFile = File(...)):
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in PROMPT_FILE_EXTS:
        raise HTTPException(status_code=400, detail=f"不支持的 Prompt 文件格式: {suffix}")
    token = f"prompt_{uuid.uuid4().hex}{suffix}"
    destination = UPLOAD_ROOT / token
    try:
        destination.write_bytes(await file.read())
        prompts = parse_prompt_file(str(destination))
    finally:
        destination.unlink(missing_ok=True)
    return {"prompts": prompts, "count": len(prompts)}


@app.post("/api/batches", dependencies=[Depends(require_access)])
def create_batch(payload: BatchCreate):
    items = _build_items(payload)
    title = payload.title.strip() or {
        "quick": "快速生成",
        "prompt_batch": "批量 Prompt",
        "reference_batch": "参考图批次",
    }[payload.kind]
    batch_id = f"pending_{uuid.uuid4().hex[:8]}"
    output_dir = str(OUTPUT_ROOT / batch_id)
    # Store 生成最终 ID 后，再使用该 ID 对应的独立目录。
    real_id = store.create_batch(
        payload.kind, title, payload.model, payload.size, output_dir, items)
    real_output = str(OUTPUT_ROOT / real_id)
    store.set_output_dir(real_id, real_output)
    manager.submit(real_id)
    return store.get_batch(real_id)


@app.post("/api/video-batches", dependencies=[Depends(require_access)])
def create_video_batch(payload: VideoBatchCreate):
    try:
        items, options = _build_video_items(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    title = payload.title.strip() or (
        "批量视频" if len({item["prompt"] for item in items}) > 1 else "视频生成")
    placeholder_dir = str(VIDEO_OUTPUT_ROOT / f"pending_{uuid.uuid4().hex[:8]}")
    real_id = store.create_batch(
        "video", title, payload.model, options["size"],
        placeholder_dir, items, media_type="video", request=options,
    )
    store.set_output_dir(real_id, str(VIDEO_OUTPUT_ROOT / real_id))
    manager.submit(real_id)
    return store.get_batch(real_id)


@app.get("/api/batches", dependencies=[Depends(require_access)])
def list_batches(limit: int = 50, status: str | None = None,
                 media_type: str | None = None):
    return {"batches": store.list_batches(
        min(max(limit, 1), 100), status, media_type)}


@app.get("/api/batches/{batch_id}", dependencies=[Depends(require_access)])
def get_batch(batch_id: str):
    batch = store.get_batch(batch_id, include_items=True)
    if not batch:
        raise HTTPException(status_code=404, detail="批次不存在")
    return batch


@app.post("/api/batches/{batch_id}/cancel", dependencies=[Depends(require_access)])
def cancel_batch(batch_id: str):
    batch = store.get_batch(batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail="批次不存在")
    if not store.request_cancel(batch_id):
        raise HTTPException(status_code=409, detail="当前状态不能停止")
    if batch["status"] == "queued":
        store.cancel_pending_items(batch_id)
        store.refresh_counts(batch_id)
        store.set_batch_status(batch_id, "cancelled")
    return {"ok": True, "message": "已停止提交新任务，正在运行的任务会完成"}


@app.post("/api/batches/{batch_id}/retry", dependencies=[Depends(require_access)])
def retry_batch(batch_id: str):
    if not store.get_batch(batch_id):
        raise HTTPException(status_code=404, detail="批次不存在")
    count = store.retry_failed(batch_id)
    if not count:
        raise HTTPException(status_code=409, detail="没有可重试的失败或取消任务")
    manager.submit(batch_id)
    return {"ok": True, "retried": count}


def main() -> None:
    uvicorn.run("app:app", host=APP_HOST, port=APP_PORT, reload=False, access_log=False)


if __name__ == "__main__":
    main()
