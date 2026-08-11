import os
import logging
import requests

from config import CHEVERETO_API_URL, CHEVERETO_API_KEY

logger = logging.getLogger(__name__)


class UploadError(Exception):
    """图床上传异常。"""
    pass


def upload_to_chevereto(file_path: str, api_key: str | None = None) -> str:
    """上传图片到 Chevereto 图床，返回公网 URL。"""
    key = api_key or CHEVERETO_API_KEY
    if not key:
        raise UploadError("未配置 Chevereto API Key，请设置环境变量 CHEVERETO_API_KEY")

    if not os.path.isfile(file_path):
        raise UploadError(f"文件不存在: {file_path}")

    try:
        with open(file_path, 'rb') as f:
            files = {'source': (os.path.basename(file_path), f, 'image/*')}
            headers = {'X-API-Key': key}
            resp = requests.post(CHEVERETO_API_URL, files=files, headers=headers, timeout=30)
    except requests.exceptions.RequestException as e:
        raise UploadError(f"上传请求失败: {e}")

    if resp.status_code != 200:
        raise UploadError(f"HTTP {resp.status_code}: {resp.text}")

    try:
        data = resp.json()
    except ValueError:
        raise UploadError("响应不是有效 JSON")

    if data.get('status_code') != 200:
        raise UploadError(f"上传失败: {data.get('status_txt', '未知错误')}")

    image_info = data.get('image')
    if not image_info:
        raise UploadError("响应中未包含图片信息")

    url = image_info.get('url') or image_info.get('display_url')
    if not url:
        raise UploadError("未找到图片 URL")

    logger.info("图片已上传到图床: %s -> %s", file_path, url)
    return url
