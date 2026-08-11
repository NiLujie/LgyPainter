"""灵感鸭统一视频任务客户端。"""
from __future__ import annotations

import json
import logging
import mimetypes
import os
import time
import uuid
from urllib.parse import urlparse

import requests

from api_client import APIError
from config import (
    LINGGANYA_VIDEO_BASE_URL, VIDEO_POLL_INTERVAL_SECONDS,
    VIDEO_POLL_MAX_RETRIES,
)

logger = logging.getLogger(__name__)


def _headers(api_key: str, json_content: bool = False) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {api_key}"}
    if json_content:
        headers["Content-Type"] = "application/json"
    return headers


def _error_message(response: requests.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:300]
    error = body.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or error)[:300]
    return str(error or body.get("message") or body)[:300]


def _retry_after(response: requests.Response) -> int | None:
    try:
        return max(1, int(response.headers.get("Retry-After", "")))
    except (TypeError, ValueError):
        return None


def submit_video_task(api_key: str, payload: dict) -> str:
    try:
        response = requests.post(
            LINGGANYA_VIDEO_BASE_URL,
            headers=_headers(api_key, json_content=True),
            json=payload,
            timeout=60,
        )
    except requests.RequestException as exc:
        raise APIError(f"提交视频任务失败: {exc}") from exc
    if response.status_code != 200:
        raise APIError(
            f"提交视频失败 (HTTP {response.status_code}): {_error_message(response)}",
            status_code=response.status_code,
            retry_after=_retry_after(response),
        )
    try:
        body = response.json()
    except ValueError as exc:
        raise APIError("提交视频响应不是有效 JSON") from exc
    task_id = body.get("task_id") or body.get("id")
    if not task_id:
        raise APIError("提交视频响应中没有 task_id")
    logger.info("视频任务已提交: task_id=%s model=%s", task_id, payload.get("model"))
    return str(task_id)


def query_video_task(api_key: str, task_id: str) -> dict:
    try:
        response = requests.get(
            f"{LINGGANYA_VIDEO_BASE_URL}/{task_id}",
            headers=_headers(api_key), timeout=20,
        )
    except requests.RequestException as exc:
        raise APIError(f"查询视频任务失败: {exc}") from exc
    if response.status_code != 200:
        raise APIError(
            f"查询视频失败 (HTTP {response.status_code}): {_error_message(response)}",
            status_code=response.status_code,
            retry_after=_retry_after(response),
        )
    try:
        return response.json()
    except ValueError as exc:
        raise APIError("查询视频响应不是有效 JSON") from exc


def poll_video_task(api_key: str, task_id: str) -> dict:
    for attempt in range(VIDEO_POLL_MAX_RETRIES):
        try:
            body = query_video_task(api_key, task_id)
        except APIError as exc:
            if exc.status_code is None and attempt < VIDEO_POLL_MAX_RETRIES - 1:
                time.sleep(min(10, VIDEO_POLL_INTERVAL_SECONDS))
                continue
            raise
        status = str(body.get("status") or body.get("data", {}).get("status") or "")
        if status == "completed":
            logger.info("视频任务完成: task_id=%s", task_id)
            return body
        if status == "failed":
            error = body.get("error") or body.get("message") or "供应商视频任务失败"
            if isinstance(error, dict):
                error = error.get("message") or json.dumps(error, ensure_ascii=False)
            raise APIError(str(error))
        if status not in {"queued", "in_progress"}:
            logger.warning("视频任务 %s 返回未知状态: %s", task_id, status or "<empty>")
        time.sleep(VIDEO_POLL_INTERVAL_SECONDS)
    raise APIError("视频生成超时，请稍后在任务中心恢复查询")


def _video_extension(content_type: str, url: str) -> str:
    content_type = content_type.split(";", 1)[0].strip().lower()
    guessed = mimetypes.guess_extension(content_type) if content_type else None
    if guessed in {".mp4", ".webm", ".mov", ".m4v"}:
        return guessed
    suffix = os.path.splitext(urlparse(url).path)[1].lower()
    return suffix if suffix in {".mp4", ".webm", ".mov", ".m4v"} else ".mp4"


def download_video(api_key: str, url: str, save_dir: str,
                   filename: str | None = None) -> str:
    headers = _headers(api_key) if urlparse(url).hostname == urlparse(LINGGANYA_VIDEO_BASE_URL).hostname else {}
    try:
        response = requests.get(
            url, headers=headers, timeout=(20, 600), stream=True, allow_redirects=True)
    except requests.RequestException as exc:
        raise APIError(f"下载视频失败: {exc}") from exc
    if response.status_code != 200:
        raise APIError(
            f"下载视频失败 (HTTP {response.status_code}): {_error_message(response)}",
            status_code=response.status_code,
            retry_after=_retry_after(response),
        )
    content_type = response.headers.get("Content-Type", "")
    if "application/json" in content_type:
        try:
            body = response.json()
        except ValueError as exc:
            raise APIError("视频内容接口返回了无效 JSON") from exc
        nested = body.get("data") if isinstance(body.get("data"), dict) else {}
        redirected_url = (
            body.get("video_url") or body.get("url")
            or nested.get("video_url") or nested.get("url")
        )
        if not redirected_url or redirected_url == url:
            raise APIError(f"视频内容接口未返回视频: {_error_message(response)}")
        return download_video(api_key, redirected_url, save_dir, filename)

    os.makedirs(save_dir, exist_ok=True)
    extension = _video_extension(content_type, response.url)
    output_name = filename or f"{uuid.uuid4().hex}{extension}"
    if not os.path.splitext(output_name)[1]:
        output_name += extension
    destination = os.path.join(save_dir, output_name)
    with open(destination, "wb") as output:
        for chunk in response.iter_content(chunk_size=1024 * 1024):
            if chunk:
                output.write(chunk)
    if os.path.getsize(destination) == 0:
        os.unlink(destination)
        raise APIError("视频内容为空")
    logger.info("视频已保存: %s", destination)
    return destination


def fetch_video_result(api_key: str, task_id: str, save_dir: str,
                       filename: str | None = None) -> str:
    return download_video(
        api_key, f"{LINGGANYA_VIDEO_BASE_URL}/{task_id}/content",
        save_dir, filename,
    )
