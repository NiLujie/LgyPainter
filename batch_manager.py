"""轻量批次调度器：最多两个批次并行，每批次最多五个生成并发。"""
from __future__ import annotations

import logging
import os
import shutil
import threading
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait

from batch_store import BatchStore
from config import (
    BATCH_GENERATION_CONCURRENCY, DEFAULT_OUTPUT_DIR, DEFAULT_VIDEO_OUTPUT_DIR,
    MAX_ACTIVE_BATCHES, TASK_DB_FILE, UPLOAD_DIR, VIDEO_GENERATION_CONCURRENCY,
)
from generation_service import (
    download_managed_image, generate_and_wait, generate_video_and_wait, key_pool,
    pool_summary, resume_video_and_wait,
)
from image_utils import image_to_data_uri, is_url
from video_models import build_video_payload

logger = logging.getLogger(__name__)


class ReferenceResolver:
    def __init__(self):
        self._cache: dict[str, str] = {}
        self._lock = threading.Lock()

    def resolve(self, sources: list[str]) -> list[str]:
        resolved: list[str] = []
        for source in sources:
            if is_url(source):
                resolved.append(source)
                continue
            real_path = os.path.realpath(source)
            upload_root = os.path.realpath(UPLOAD_DIR)
            if os.path.commonpath([real_path, upload_root]) != upload_root:
                raise ValueError("参考文件不在允许的上传目录中")
            with self._lock:
                cached = self._cache.get(real_path)
            if not cached:
                cached = image_to_data_uri(real_path)
                with self._lock:
                    self._cache[real_path] = cached
            resolved.append(cached)
        return resolved


class BatchManager:
    def __init__(self, store: BatchStore | None = None):
        self.store = store or BatchStore(TASK_DB_FILE)
        self._batch_executor = ThreadPoolExecutor(
            max_workers=MAX_ACTIVE_BATCHES, thread_name_prefix="batch")
        self._tracked: set[str] = set()
        self._lock = threading.Lock()
        self._resolver = ReferenceResolver()

    def start(self) -> None:
        self.store.recover_interrupted()
        for batch in reversed(self.store.list_batches(limit=1000, status="queued")):
            self.submit(batch["id"])

    def shutdown(self) -> None:
        self._batch_executor.shutdown(wait=False, cancel_futures=False)

    def submit(self, batch_id: str) -> bool:
        with self._lock:
            if batch_id in self._tracked:
                return False
            self._tracked.add(batch_id)
        future = self._batch_executor.submit(self._run_batch, batch_id)
        future.add_done_callback(lambda _future: self._untrack(batch_id))
        return True

    def _untrack(self, batch_id: str) -> None:
        with self._lock:
            self._tracked.discard(batch_id)

    def _run_batch(self, batch_id: str) -> None:
        batch = self.store.get_batch(batch_id)
        if not batch or batch["status"] != "queued":
            return
        self.store.set_batch_status(batch_id, "running")
        pending = iter(self.store.list_items(batch_id, ["pending"]))
        active: dict[Future, dict] = {}
        # Key 尚未全部配置时，不创建一批注定只会等待租约的线程；
        # 10 个 Key 时仍按产品约定保持每批 5 路并发。
        configured_limit = (
            VIDEO_GENERATION_CONCURRENCY
            if batch.get("media_type") == "video"
            else BATCH_GENERATION_CONCURRENCY
        )
        worker_limit = min(configured_limit, max(1, len(key_pool)))
        try:
            with ThreadPoolExecutor(
                max_workers=worker_limit,
                thread_name_prefix=f"gen-{batch_id[-4:]}",
            ) as executor:
                while True:
                    while (len(active) < worker_limit
                           and not self.store.is_cancel_requested(batch_id)):
                        try:
                            item = next(pending)
                        except StopIteration:
                            break
                        active[executor.submit(self._process_item, batch, item)] = item

                    if not active:
                        break
                    done, _ = wait(active, return_when=FIRST_COMPLETED)
                    for future in done:
                        active.pop(future, None)
                        try:
                            future.result()
                        except Exception:
                            logger.exception("生成子任务发生未处理异常 batch=%s", batch_id)
                    self.store.refresh_counts(batch_id)

                    if self.store.is_cancel_requested(batch_id):
                        self.store.cancel_pending_items(batch_id)

            counts = self.store.refresh_counts(batch_id)
            if self.store.is_cancel_requested(batch_id):
                status = "cancelled"
            elif counts["failed"] and counts["succeeded"]:
                status = "partial"
            elif counts["failed"]:
                status = "failed"
            else:
                status = "completed"
            self.store.set_batch_status(batch_id, status)
        except Exception as exc:
            logger.exception("批次执行失败 batch=%s", batch_id)
            self.store.set_batch_status(batch_id, "failed", str(exc))

    def _process_item(self, batch: dict, item: dict) -> None:
        self.store.set_item_running(item["id"])
        provider_task_id = ""

        def on_submitted(task_id: str, key_id: str) -> None:
            nonlocal provider_task_id
            provider_task_id = task_id
            self.store.bind_provider_task(item["id"], task_id, key_id)

        try:
            if batch.get("media_type") == "video":
                self._process_video_item(batch, item, on_submitted)
                return
            references = self._resolver.resolve(item["references"])
            task_id, results, _message = generate_and_wait(
                batch["model"], item["prompt"], batch["size"], references,
                batch["output_dir"], on_submitted=on_submitted,
            )
            provider_task_id = provider_task_id or task_id
            paths = self._materialize_results(batch, item, provider_task_id, results)
            if not paths:
                raise RuntimeError("API 完成但没有可保存的图片")
            self.store.finish_item(item["id"], "succeeded", paths)
        except Exception as exc:
            logger.warning("生成失败 batch=%s item=%s: %s", batch["id"], item["id"], exc)
            self.store.finish_item(item["id"], "failed", error=str(exc))

    def _process_video_item(self, batch: dict, item: dict, on_submitted) -> None:
        if item.get("provider_task_id") and item.get("key_id"):
            task_id, results, _message = resume_video_and_wait(
                item["provider_task_id"], item["key_id"], batch["output_dir"])
        else:
            references = self._resolver.resolve(item["references"])
            options = item.get("options") or batch.get("request") or {}
            payload = build_video_payload(
                model=batch["model"], prompt=item["prompt"],
                seconds=options.get("seconds", ""), size=batch["size"],
                resolution=options.get("resolution", ""), images=references,
                reference_mode=options.get("reference_mode", ""),
                reference_videos=options.get("reference_videos", []),
                reference_audios=options.get("reference_audios", []),
                generate_audio=options.get("generate_audio"),
            )
            task_id, results, _message = generate_video_and_wait(
                payload, batch["output_dir"], on_submitted=on_submitted)
        paths = self._materialize_results(batch, item, task_id, results)
        if not paths:
            raise RuntimeError("API 完成但没有可保存的视频")
        self.store.finish_item(item["id"], "succeeded", paths)

    def _materialize_results(self, batch: dict, item: dict, task_id: str,
                             results: list[str]) -> list[str]:
        os.makedirs(batch["output_dir"], exist_ok=True)
        saved: list[str] = []
        for result_index, result in enumerate(results, 1):
            is_video = batch.get("media_type") == "video"
            extension = os.path.splitext(result)[1] if is_video and not is_url(result) else ""
            filename = f"{item['position']:04d}_{result_index:02d}{extension or ('.mp4' if is_video else '.png')}"
            destination = os.path.join(batch["output_dir"], filename)
            if is_url(result):
                if is_video:
                    raise RuntimeError("视频结果必须先由后端完成受保护下载")
                local = download_managed_image(
                    task_id, result, batch["output_dir"], filename)
                if not local:
                    raise RuntimeError("生成成功，但下载结果图片失败")
                destination = local
            else:
                if os.path.realpath(result) != os.path.realpath(destination):
                    shutil.move(result, destination)
            output_root = DEFAULT_VIDEO_OUTPUT_DIR if is_video else DEFAULT_OUTPUT_DIR
            saved.append(os.path.relpath(
                os.path.realpath(destination), os.path.realpath(output_root)))
        return saved

    def status(self) -> dict:
        with self._lock:
            tracked = len(self._tracked)
        return {
            "active_or_queued_batches": tracked,
            "max_active_batches": MAX_ACTIVE_BATCHES,
            "generation_concurrency_per_batch": BATCH_GENERATION_CONCURRENCY,
            "video_concurrency_per_batch": VIDEO_GENERATION_CONCURRENCY,
            "key_pool": pool_summary(),
            "key_states": key_pool.snapshot(),
        }
