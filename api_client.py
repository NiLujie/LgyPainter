import time
import base64
import json
import logging
from dataclasses import dataclass

import requests

from config import LINGGANYA_BASE_URL, POLL_MAX_RETRIES, POLL_INTERVAL_SECONDS
from image_utils import save_binary_image

logger = logging.getLogger(__name__)


class APIError(Exception):
    """API 调用异常。"""

    def __init__(self, message: str, status_code: int | None = None,
                 retry_after: int | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


@dataclass(frozen=True)
class ImageSubmission:
    """图片创建回执：部分模型异步返回任务号，部分模型同步返回结果。"""
    task_id: str | None = None
    data: list[dict] | None = None


def _retry_after_seconds(resp) -> int | None:
    value = resp.headers.get("Retry-After")
    if not value:
        return None
    try:
        return max(1, int(value))
    except ValueError:
        return None


def upload_reference_image(api_key: str, data_uri: str) -> str:
    """Upload an in-memory local reference using the generation request's Key."""
    try:
        response = requests.post(
            f"{LINGGANYA_BASE_URL.rstrip('/').removesuffix('/images')}/files",
            headers={"Authorization": f"Bearer {api_key}"},
            data={"file": data_uri, "filename": "reference"}, timeout=60,
        )
    except requests.exceptions.RequestException as exc:
        raise APIError(f"参考图片上传失败: {exc}") from exc
    try:
        body = response.json()
    except ValueError:
        body = {}
    if not 200 <= response.status_code < 300:
        detail = body.get("error", {})
        message = detail.get("message", "") if isinstance(detail, dict) else ""
        raise APIError(f"参考图片上传失败 (HTTP {response.status_code}): {message or body.get('message', '请检查接口配置')}",
                       status_code=response.status_code, retry_after=_retry_after_seconds(response))
    file_id = body.get("file_id") or body.get("id")
    if not isinstance(file_id, str) or not file_id.startswith("file_"):
        raise APIError("参考图片上传成功但响应中没有有效 file_id")
    return file_id


# ---------------------------------------------------------------------------
# 提交任务
# ---------------------------------------------------------------------------
def submit_task(api_key: str, model: str, prompt: str, size: str,
                resolution: str = "", references: list[str] | None = None) -> ImageSubmission:
    """提交生成任务，兼容异步任务回执和同步图片结果。"""
    headers = {
        'Authorization': f'Bearer {api_key}',
        'Content-Type': 'application/json'
    }
    payload: dict = {
        "model": model,
        "prompt": prompt,
        "size": size,
        "response_format": "url",
        "n": 1
    }
    if resolution:
        payload["resolution"] = resolution
    if references:
        payload["images"] = [upload_reference_image(api_key, value) if value.startswith("data:") else value
                             for value in references]
    try:
        resp = requests.post(
            f"{LINGGANYA_BASE_URL}/generations",
            headers=headers, json=payload, timeout=30
        )
    except requests.exceptions.RequestException as e:
        raise APIError(f"提交请求失败: {e}")

    if resp.status_code != 200:
        err_detail = ""
        try:
            err_detail = resp.json().get("error", {}).get("message", "")
        except ValueError:
            pass
        raise APIError(
            f"提交失败 (HTTP {resp.status_code}): {err_detail or resp.text[:200]}",
            status_code=resp.status_code,
            retry_after=_retry_after_seconds(resp),
        )

    res_json = resp.json()
    nested = res_json.get("data") if isinstance(res_json.get("data"), dict) else {}
    task_id = res_json.get("task_id") or nested.get("task_id") or res_json.get("id")
    if task_id:
        logger.info("任务已提交: task_id=%s model=%s size=%s", task_id, model, size)
        return ImageSubmission(task_id=str(task_id))
    direct_data = res_json.get("data")
    if isinstance(direct_data, list) and direct_data:
        logger.info("图片同步返回: model=%s size=%s", model, size)
        return ImageSubmission(data=direct_data)
    raise APIError("响应中未获取到 task_id 或同步图片结果")


# ---------------------------------------------------------------------------
# 轮询任务
# ---------------------------------------------------------------------------
def poll_task(api_key: str, task_id: str) -> dict:
    """轮询任务状态直到完成或失败，返回原始状态 JSON。"""
    headers = {'Authorization': f'Bearer {api_key}'}
    status_url = f"{LINGGANYA_BASE_URL}/{task_id}"

    for attempt in range(POLL_MAX_RETRIES):
        try:
            resp = requests.get(status_url, headers=headers, timeout=10)
            if resp.status_code != 200:
                raise APIError(
                    f"查询状态失败 (HTTP {resp.status_code}): {resp.text[:200]}",
                    status_code=resp.status_code,
                    retry_after=_retry_after_seconds(resp),
                )
            status_json = resp.json()

            if "error" in status_json:
                err_msg = status_json["error"].get("message", "任务执行失败")
                raise APIError(f"任务执行失败: {err_msg}")

            status = status_json.get("status", "")
            if status in ["succeeded", "completed"]:
                logger.info("任务完成: task_id=%s", task_id)
                return status_json
            elif status in ["failed", "error"]:
                err_detail = status_json.get("error", {}).get("message", "任务执行失败")
                raise APIError(f"任务执行失败: {err_detail}")

            if attempt % 10 == 0:
                logger.info("生成中... 状态: %s (已等待 %d 秒)", status, attempt * POLL_INTERVAL_SECONDS)
            time.sleep(POLL_INTERVAL_SECONDS)

        except requests.exceptions.RequestException as e:
            if attempt < POLL_MAX_RETRIES - 1:
                time.sleep(5)
                continue
            raise APIError(f"查询状态时网络错误: {e}")
        except APIError:
            raise

    raise APIError("任务超时：图片生成时间过长，请稍后手动查询。")


# ---------------------------------------------------------------------------
# 获取任务结果
# ---------------------------------------------------------------------------
def fetch_results(api_key: str, task_id: str, save_dir: str = "generated_images") -> tuple[list[str], str]:
    """获取任务生成的图片列表，返回 (图片路径/URL列表, 状态信息)。"""
    headers = {'Authorization': f'Bearer {api_key}'}
    result_url = f"{LINGGANYA_BASE_URL}/{task_id}/content"

    try:
        resp = requests.get(result_url, headers=headers, timeout=120)
    except requests.exceptions.RequestException as e:
        return [], f"网络请求失败: {e}"

    if resp.status_code != 200:
        return [], f"HTTP 错误: {resp.status_code}"
    if not resp.content:
        return [], "响应内容为空"

    # ---- 尝试 JSON 解析 ----
    try:
        result_json = resp.json()
    except json.JSONDecodeError:
        # 非 JSON 响应：可能是二进制图片或纯文本 URL
        return _parse_non_json_response(resp, save_dir)

    # ---- 错误检查 ----
    if "error" in result_json:
        return [], f"API 错误: {result_json['error']}"

    # ---- data 字段 ----
    if "data" in result_json and result_json["data"]:
        images = _extract_urls_from_data(result_json["data"])
        if images:
            return images, f"成功获取 {len(images)} 张图片"
        return [], f"未找到图片 URL，响应: {json.dumps(result_json, ensure_ascii=False)[:200]}"

    # ---- url 字段 ----
    if "url" in result_json and result_json["url"]:
        return [result_json["url"]], "成功获取 1 张图片"

    # ---- b64_json 字段 ----
    if "b64_json" in result_json:
        image_data = base64.b64decode(result_json["b64_json"])
        local_path = save_binary_image(image_data, save_dir)
        return [local_path], "成功获取 1 张图片 (Base64)"

    return [], f"未找到图片数据，响应: {json.dumps(result_json, ensure_ascii=False)[:200]}"


def _parse_non_json_response(resp, save_dir: str) -> tuple[list[str], str]:
    """处理非 JSON 格式的响应（二进制图片流或纯 URL 文本）。"""
    content_type = resp.headers.get("Content-Type", "")
    if "image" in content_type or resp.content[:4] == b'\x89PNG':
        local_path = save_binary_image(resp.content, save_dir)
        return [local_path], "成功获取 1 张图片 (二进制流)"

    text_content = resp.text.strip()
    if text_content.startswith("http"):
        return [text_content], "成功获取 1 张图片 (URL)"

    return [], f"无法解析响应，Content-Type: {content_type}, 预览: {resp.text[:200]}"


def _extract_urls_from_data(data) -> list[str]:
    """从 data 字段中提取图片 URL 列表。"""
    images: list[str] = []
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                url = item.get("url") or item.get("image_url") or item.get("url_4k")
                if url:
                    images.append(url)
            elif isinstance(item, str) and item.startswith("http"):
                images.append(item)
    elif isinstance(data, dict):
        url = data.get("url") or data.get("image_url")
        if url:
            images.append(url)
    return images


# ---------------------------------------------------------------------------
# 查询任务（不轮询）
# ---------------------------------------------------------------------------
def query_task(api_key: str, task_id: str) -> tuple[list[str] | None, str]:
    """查询任务状态（一次性，不轮询）。"""
    headers = {'Authorization': f'Bearer {api_key}'}
    status_url = f"{LINGGANYA_BASE_URL}/{task_id}"

    try:
        resp = requests.get(status_url, headers=headers, timeout=10)
        status_json = resp.json()
        status = status_json.get("status", "unknown")

        if status in ["succeeded", "completed"]:
            img_list, msg = fetch_results(api_key, task_id)
            if img_list:
                return img_list, f"{msg} (状态: {status})"
            return None, "结果解析失败"

        return None, f"任务状态: **{status}** (尚未完成)"

    except requests.exceptions.RequestException as e:
        return None, f"查询错误: {e}"
    except Exception as e:
        return None, f"查询异常: {e}"


# ---------------------------------------------------------------------------
# 提交 + 自动轮询（便捷函数）
# ---------------------------------------------------------------------------
def submit_and_poll(api_key: str, model: str, prompt: str, size: str,
                    save_dir: str = "generated_images") -> tuple[str, list[str], str]:
    """提交任务并自动轮询直到完成。返回 (task_id, 图片列表, 状态信息)。"""
    task_id = submit_task(api_key, model, prompt, size)
    try:
        poll_task(api_key, task_id)
    except APIError as e:
        return task_id, [], str(e)

    img_list, msg = fetch_results(api_key, task_id, save_dir)
    return task_id, img_list, msg
