"""公平批次调度器：最多五个批次共享随 Key 池变化的全局执行位。"""
from __future__ import annotations

import logging
import os
import shutil
import threading
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait

from batch_store import BatchStore
from asset_store import AssetStore
from config import GLOBAL_GENERATION_CONCURRENCY, MAX_ACTIVE_BATCHES, TASK_DB_FILE
from fair_scheduler import FairExecutionSlots
from generation_service import (
    download_managed_image, generate_and_wait, generate_video_and_wait, key_pool,
    pool_summary, resume_video_and_wait,
)
from image_utils import is_url
from video_models import build_video_payload
from reference_media import resolve_reference_assets

logger = logging.getLogger(__name__)


class BatchManager:
    def __init__(self, store: BatchStore | None = None, asset_store: AssetStore | None = None):
        self.store = store or BatchStore(TASK_DB_FILE)
        self.asset_store = asset_store
        self._batch_executor = ThreadPoolExecutor(
            max_workers=MAX_ACTIVE_BATCHES, thread_name_prefix="batch")
        self._tracked: set[str] = set()
        self._lock = threading.Lock()
        self._slots = FairExecutionSlots(
            capacity_provider=lambda: key_pool.usable_capacity(),
            hard_limit=GLOBAL_GENERATION_CONCURRENCY,
        )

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
        pending_exhausted = False
        self._slots.register(batch_id)
        try:
            with ThreadPoolExecutor(
                max_workers=self._slots.worker_limit(),
                thread_name_prefix=f"gen-{batch_id[-4:]}",
            ) as executor:
                while True:
                    finished = [future for future in active if future.done()]
                    for future in finished:
                        active.pop(future, None)
                        try:
                            future.result()
                        except Exception:
                            logger.exception("生成子任务发生未处理异常 batch=%s", batch_id)
                        self.store.refresh_counts(batch_id)

                    while (not pending_exhausted
                           and not self.store.is_cancel_requested(batch_id)):
                        try:
                            item = next(pending)
                        except StopIteration:
                            pending_exhausted = True
                            self._slots.set_demand(batch_id, False)
                            break
                        if not self._slots.acquire(
                                batch_id,
                                should_continue=lambda: not self.store.is_cancel_requested(batch_id)):
                            break
                        if self.store.is_cancel_requested(batch_id):
                            self._slots.release(batch_id)
                            break
                        active[executor.submit(
                            self._process_item_with_slot, batch, item)] = item

                    if self.store.is_cancel_requested(batch_id):
                        self.store.cancel_pending_items(batch_id)
                        self._slots.set_demand(batch_id, False)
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
                        self._slots.set_demand(batch_id, False)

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
        finally:
            self._slots.unregister(batch_id)

    def _process_item_with_slot(self, batch: dict, item: dict) -> None:
        try:
            self._process_item(batch, item)
        finally:
            self._slots.release(batch["id"])

    def _process_item(self, batch: dict, item: dict) -> None:
        if self.store.is_cancel_requested(batch["id"]):
            self.store.cancel_pending_items(batch["id"])
            return
        if not self.store.set_item_running(item["id"]):
            return
        provider_task_id = ""

        def on_submitted(task_id: str, key_id: str) -> None:
            nonlocal provider_task_id
            provider_task_id = task_id
            self.store.bind_provider_task(item["id"], task_id, key_id)

        try:
            legacy_references = item.get("references") or []
            input_assets = item.get("input_assets") or []
            legacy_options = item.get("options") or batch.get("request") or {}
            resumes_submitted_video = (
                batch.get("media_type") == "video"
                and item.get("provider_task_id")
                and item.get("key_id")
            )
            if not resumes_submitted_video and (
                legacy_references or any(legacy_options.get(field) for field in (
                    "reference_mode", "reference_videos", "reference_audios"
                ))
            ):
                raise RuntimeError("当前版本已取消参考素材，请创建新的纯文本任务")
            if input_assets and not self.asset_store:
                raise RuntimeError("当前运行环境未初始化本地素材库")
            references = resolve_reference_assets(self.asset_store, input_assets) if input_assets else {
                "images": [], "videos": [], "audios": []}
            if batch.get("media_type") == "video":
                self._process_video_item(batch, item, on_submitted, references)
                return
            task_id, results, _message = generate_and_wait(
                batch["model"], item["prompt"], batch["size"],
                batch["output_dir"], resolution=legacy_options.get("resolution", ""),
                references=references["images"],
                on_submitted=on_submitted,
            )
            provider_task_id = provider_task_id or task_id
            paths = self._materialize_results(batch, item, provider_task_id, results)
            if not paths:
                raise RuntimeError("API 完成但没有可保存的图片")
            self.store.finish_item(item["id"], "succeeded", paths)
        except Exception as exc:
            logger.warning("生成失败 batch=%s item=%s: %s", batch["id"], item["id"], exc)
            self.store.finish_item(item["id"], "failed", error=str(exc))

    def _process_video_item(self, batch: dict, item: dict, on_submitted, references: dict[str, list[str]]) -> None:
        if item.get("provider_task_id") and item.get("key_id"):
            task_id, results, _message = resume_video_and_wait(
                item["provider_task_id"], item["key_id"], batch["output_dir"])
        else:
            options = item.get("options") or batch.get("request") or {}
            payload = build_video_payload(
                model=batch["model"], prompt=item["prompt"],
                seconds=options.get("seconds", ""), size=batch["size"],
                resolution=options.get("resolution", ""),
                generate_audio=options.get("generate_audio"),
                fps=options.get("fps"),
                images=references["images"], videos=references["videos"], audios=references["audios"],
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
            saved.append(os.path.relpath(
                os.path.realpath(destination), os.path.realpath(batch["output_dir"])))
        return saved

    def status(self) -> dict:
        with self._lock:
            tracked = len(self._tracked)
        slot_state = self._slots.snapshot()
        return {
            "active_or_queued_batches": tracked,
            "max_active_batches": MAX_ACTIVE_BATCHES,
            "generation_concurrency_per_batch": None,
            "video_concurrency_per_batch": None,
            **slot_state,
            "key_pool": pool_summary(),
            "key_states": key_pool.snapshot(),
        }
