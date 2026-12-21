"""统一生成服务：负责 Key 租约、task_id 绑定和 API 调用编排。"""
from __future__ import annotations

import hashlib
import logging
import random
import threading
import time
from collections.abc import Callable

from api_client import APIError, ImageSubmission, fetch_results, poll_task, query_task, submit_task
from config import (
    KEY_ACQUIRE_TIMEOUT_SECONDS,
    KEY_COOLDOWN_SECONDS,
    KEY_MAX_CONCURRENCY,
    LINGGANYA_API_KEYS,
    TASK_DB_FILE,
    SUBMISSION_RETRY_BASE_DELAY_SECONDS,
    SUBMISSION_RETRY_MAX_ATTEMPTS,
    SUBMISSION_RETRY_MAX_DELAY_SECONDS,
    SUBMISSION_RETRY_MIN_SPACING_SECONDS,
)
from key_pool import KeyPool, KeyPoolError
from image_utils import download_image
from task_store import TaskStore
from video_client import fetch_video_result, poll_video_task, submit_video_task

logger = logging.getLogger(__name__)

key_pool = KeyPool(
    LINGGANYA_API_KEYS,
    max_concurrency=KEY_MAX_CONCURRENCY,
    cooldown_seconds=KEY_COOLDOWN_SECONDS,
)
task_store = TaskStore(TASK_DB_FILE)
_retry_pacer_lock = threading.Lock()
_next_retry_at = 0.0


def _external_key_id(api_key: str) -> str:
    digest = hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:8]
    return f"external-{digest}"


def _should_retry_submit(error: Exception) -> bool:
    status = getattr(error, "status_code", None)
    # 只在服务端明确拒绝当前 Key 时换 Key。网络超时可能已经创建任务，
    # 自动重试会产生重复计费和无法追踪的任务。
    return status in (401, 402, 403, 429)


def _wait_before_retry(error: Exception, failed_attempt: int) -> float:
    """为换 Key 重试安排退避，并让所有任务的重试提交保持最小间隔。"""
    retry_after = getattr(error, "retry_after", None)
    exponential = min(
        SUBMISSION_RETRY_MAX_DELAY_SECONDS,
        SUBMISSION_RETRY_BASE_DELAY_SECONDS * (2 ** max(0, failed_attempt - 1)),
    )
    requested_delay = max(float(retry_after or 0), exponential)
    jitter = random.uniform(0, min(1.0, requested_delay * 0.25))
    global _next_retry_at
    with _retry_pacer_lock:
        now = time.monotonic()
        retry_at = max(now + requested_delay + jitter, _next_retry_at)
        _next_retry_at = retry_at + SUBMISSION_RETRY_MIN_SPACING_SECONDS
    wait_seconds = max(0.0, retry_at - time.monotonic())
    if wait_seconds:
        time.sleep(wait_seconds)
    return wait_seconds


def _normalize_image_submission(submission) -> ImageSubmission:
    """兼容旧测试/第三方补丁返回纯 task_id 的调用约定。"""
    if isinstance(submission, ImageSubmission):
        return submission
    if isinstance(submission, str) and submission:
        return ImageSubmission(task_id=submission)
    raise APIError("图片提交未返回有效任务或结果")


def _submission_task_id(submission: ImageSubmission) -> str:
    return submission.task_id or f"sync_{hashlib.sha256(repr(submission.data).encode()).hexdigest()[:24]}"


def _inline_images(submission: ImageSubmission, save_dir: str) -> list[str]:
    """将同步 OpenAI Images 格式的 URL/Base64 结果化为既有结果列表。"""
    import base64
    from image_utils import save_binary_image

    images: list[str] = []
    for item in submission.data or []:
        if not isinstance(item, dict):
            continue
        url = item.get("url") or item.get("image_url")
        if isinstance(url, str) and url:
            images.append(url)
            continue
        encoded = item.get("b64_json")
        if isinstance(encoded, str) and encoded:
            try:
                images.append(save_binary_image(base64.b64decode(encoded), save_dir))
            except (ValueError, OSError) as exc:
                raise APIError(f"同步图片 Base64 保存失败: {exc}") from exc
    if not images:
        raise APIError("同步图片响应中未找到可保存结果")
    return images


def _submit_from_pool(model: str, prompt: str, size: str, resolution: str = "",
                      references: list[str] | None = None):
    """从池中选择 Key 并提交；Key 被明确拒绝时尝试池中其他 Key。"""
    if not len(key_pool):
        raise KeyPoolError("服务端未配置 API Key 池")

    max_attempts = min(len(key_pool), SUBMISSION_RETRY_MAX_ATTEMPTS)
    last_error: Exception | None = None
    for attempt in range(max_attempts):
        lease = key_pool.acquire(timeout=KEY_ACQUIRE_TIMEOUT_SECONDS)
        try:
            submission = _normalize_image_submission(
                submit_task(lease.secret, model, prompt, size, resolution, references))
            task_id = _submission_task_id(submission)
        except Exception as exc:
            lease.release(success=False, error=exc)
            last_error = exc
            if not _should_retry_submit(exc) or attempt == max_attempts - 1:
                raise
            wait_seconds = _wait_before_retry(exc, attempt + 1)
            logger.warning(
                "Key %s 提交失败，%.1f 秒后尝试其他 Key（第 %s/%s 次）：%s",
                lease.key_id, wait_seconds, attempt + 2, max_attempts, exc)
            continue

        try:
            task_store.bind(task_id, lease.key_id)
        except Exception as exc:
            lease.release(success=False, error=exc)
            logger.exception("任务 %s 已提交，但保存 Key 绑定失败", task_id)
            raise
        return task_id, lease, submission

    raise last_error or KeyPoolError("没有可用的 API Key")


def _submit_external(api_key: str, model: str, prompt: str,
                     size: str, resolution: str = "", references: list[str] | None = None) -> tuple[str, None]:
    submission = _normalize_image_submission(submit_task(api_key, model, prompt, size, resolution, references))
    task_id = _submission_task_id(submission)
    task_store.bind(task_id, _external_key_id(api_key))
    return task_id, None, submission


def _submit(model: str, prompt: str, size: str, fallback_api_key: str = "",
            resolution: str = "", references: list[str] | None = None):
    # 只要池中有 Key，就禁止前端传入的 Key 绕过池。
    if len(key_pool):
        return _submit_from_pool(model, prompt, size, resolution, references)
    if fallback_api_key and fallback_api_key.strip():
        return _submit_external(fallback_api_key.strip(), model, prompt, size, resolution, references)
    raise KeyPoolError("未配置 API Key：请设置 LINGGANYA_API_KEYS")


def submit_managed_task(model: str, prompt: str, size: str,
                        fallback_api_key: str = "", resolution: str = "",
                        references: list[str] | None = None) -> str:
    """仅提交任务，并持久化任务与 Key 的绑定。"""
    task_id, lease, _submission = _submit(model, prompt, size, fallback_api_key, resolution, references)
    if lease:
        lease.release(success=True)
    return task_id


def generate_and_wait(model: str, prompt: str, size: str,
                      save_dir: str = "generated_images",
                      fallback_api_key: str = "",
                      resolution: str = "",
                      references: list[str] | None = None,
                      on_submitted: Callable[[str, str], None] | None = None,
                      ) -> tuple[str, list[str], str]:
    """提交并等待任务完成；整个任务生命周期固定使用同一个 Key。"""
    task_id, lease, submission = _submit(model, prompt, size, fallback_api_key, resolution, references)
    api_key = lease.secret if lease else fallback_api_key.strip()
    key_id = lease.key_id if lease else _external_key_id(api_key)
    try:
        if on_submitted:
            on_submitted(task_id, key_id)
        if submission.task_id:
            poll_task(api_key, task_id)
            images, message = fetch_results(api_key, task_id, save_dir)
        else:
            images = _inline_images(submission, save_dir)
            message = f"成功获取 {len(images)} 张同步图片"
        if not images:
            raise APIError(message)
    except Exception as exc:
        try:
            task_store.update_status(task_id, "failed")
        except Exception:
            logger.exception("更新任务 %s 的失败状态时出错", task_id)
        if lease:
            lease.release(success=False, error=exc)
        raise
    else:
        try:
            task_store.update_status(task_id, "completed")
        except Exception:
            # 状态更新失败不应让已经成功生成的图片对用户表现为失败。
            logger.exception("更新任务 %s 的完成状态时出错", task_id)
        if lease:
            lease.release(success=True)
        return task_id, images, message


def _submit_video_from_pool(payload: dict):
    if not len(key_pool):
        raise KeyPoolError("服务端未配置 API Key 池")
    last_error: Exception | None = None
    max_attempts = min(len(key_pool), SUBMISSION_RETRY_MAX_ATTEMPTS)
    for attempt in range(max_attempts):
        lease = key_pool.acquire(timeout=KEY_ACQUIRE_TIMEOUT_SECONDS)
        try:
            task_id = submit_video_task(lease.secret, payload)
        except Exception as exc:
            lease.release(success=False, error=exc)
            last_error = exc
            if not _should_retry_submit(exc) or attempt == max_attempts - 1:
                raise
            wait_seconds = _wait_before_retry(exc, attempt + 1)
            logger.warning(
                "Key %s 提交视频失败，%.1f 秒后尝试其他 Key（第 %s/%s 次）：%s",
                lease.key_id, wait_seconds, attempt + 2, max_attempts, exc)
            continue
        try:
            task_store.bind(task_id, lease.key_id)
        except Exception as exc:
            lease.release(success=False, error=exc)
            logger.exception("视频任务 %s 已提交，但保存 Key 绑定失败", task_id)
            raise
        return task_id, lease
    raise last_error or KeyPoolError("没有可用的 API Key")


def generate_video_and_wait(
    payload: dict, save_dir: str,
    on_submitted: Callable[[str, str], None] | None = None,
) -> tuple[str, list[str], str]:
    """提交视频并等待完成，完整生命周期固定使用同一个 Key。"""
    task_id, lease = _submit_video_from_pool(payload)
    try:
        if on_submitted:
            on_submitted(task_id, lease.key_id)
        poll_video_task(lease.secret, task_id)
        result = fetch_video_result(lease.secret, task_id, save_dir)
        task_store.update_status(task_id, "completed")
    except Exception as exc:
        try:
            task_store.update_status(task_id, "failed")
        except Exception:
            logger.exception("更新视频任务 %s 的失败状态时出错", task_id)
        lease.release(success=False, error=exc)
        raise
    lease.release(success=True)
    return task_id, [result], "视频生成完成"


def resume_video_and_wait(task_id: str, key_id: str, save_dir: str) -> tuple[str, list[str], str]:
    """应用重启后使用原 Key 恢复等待已提交的视频任务。"""
    with key_pool.lease(timeout=KEY_ACQUIRE_TIMEOUT_SECONDS, key_id=key_id) as lease:
        poll_video_task(lease.secret, task_id)
        result = fetch_video_result(lease.secret, task_id, save_dir)
    task_store.update_status(task_id, "completed")
    return task_id, [result], "已恢复并完成视频任务"


def query_managed_task(task_id: str, fallback_api_key: str = ""):
    """按持久化绑定找到任务原 Key；旧任务可回退到前端临时 Key。"""
    key_id = task_store.get_key_id(task_id)
    if key_id and key_id.startswith("key-"):
        with key_pool.lease(timeout=KEY_ACQUIRE_TIMEOUT_SECONDS, key_id=key_id) as lease:
            return query_task(lease.secret, task_id)

    if fallback_api_key and fallback_api_key.strip():
        return query_task(fallback_api_key.strip(), task_id)

    if key_id:
        return None, "该任务由临时 Key 提交，请提供原 Key 后查询"
    return None, "未找到任务对应的 Key；旧任务请提供原 API Key 后查询"


def download_managed_image(task_id: str, url: str, dest_dir: str,
                           filename: str | None = None,
                           fallback_api_key: str = "") -> str | None:
    """使用任务绑定的 Key 下载受保护结果。"""
    key_id = task_store.get_key_id(task_id)
    if key_id and key_id.startswith("key-"):
        with key_pool.lease(timeout=KEY_ACQUIRE_TIMEOUT_SECONDS, key_id=key_id) as lease:
            return download_image(url, dest_dir, filename, api_key=lease.secret)
    api_key = fallback_api_key.strip() if fallback_api_key else ""
    return download_image(url, dest_dir, filename, api_key=api_key or None)


def pool_summary() -> dict[str, int]:
    states = key_pool.snapshot()
    return {
        "total": len(states),
        "available": sum(
            1 for item in states
            if item["enabled"] and not item["cooling_down"]
            and item["inflight"] < item["max_concurrency"]
        ),
        "busy": sum(1 for item in states if item["inflight"] >= item["max_concurrency"]),
        "cooling_down": sum(1 for item in states if item["cooling_down"]),
        "disabled": sum(1 for item in states if not item["enabled"]),
    }
