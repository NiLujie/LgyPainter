import os
import csv
import uuid
import json
import hashlib
import logging
import base64
import mimetypes
import requests

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.bmp', '.gif', '.webp')
PROMPT_FILE_EXTS = ('.txt', '.csv', '.xlsx', '.jsonl')


def save_binary_image(binary_data: bytes, save_dir: str) -> str:
    """保存二进制图片数据，返回本地文件路径。"""
    os.makedirs(save_dir, exist_ok=True)
    file_path = os.path.join(save_dir, f"{uuid.uuid4().hex}.png")
    with open(file_path, "wb") as f:
        f.write(binary_data)
    logger.info("图片已保存: %s", file_path)
    return file_path


def download_image(url: str, dest_dir: str, filename: str | None = None,
                   api_key: str | None = None) -> str | None:
    """从 URL 下载图片到指定目录，返回本地路径。"""
    os.makedirs(dest_dir, exist_ok=True)
    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        resp = requests.get(url, timeout=30, headers=headers)
        resp.raise_for_status()
        fname = filename or f"{uuid.uuid4().hex}.png"
        file_path = os.path.join(dest_dir, fname)
        with open(file_path, "wb") as f:
            f.write(resp.content)
        logger.info("图片已下载: %s -> %s", url, file_path)
        return file_path
    except requests.exceptions.RequestException as e:
        status = getattr(e.response, 'status_code', 'N/A') if hasattr(e, 'response') else 'N/A'
        logger.error("下载图片失败 HTTP=%s: %s, 错误: %s", status, url[:80], e)
        return None


def is_url(text: str) -> bool:
    return text.startswith(("http://", "https://"))


def image_to_data_uri(file_path: str) -> str:
    """将受控的本地参考图编码为供应商支持的 data URI。"""
    mime_type = mimetypes.guess_type(file_path)[0] or "image/png"
    if not mime_type.startswith("image/"):
        raise ValueError("参考文件不是图片")
    with open(file_path, "rb") as source:
        encoded = base64.b64encode(source.read()).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def prompt_hash(prompt: str) -> str:
    """取 prompt 的 MD5 前 6 位作为短哈希。"""
    return hashlib.md5(prompt.encode("utf-8")).hexdigest()[:6]


def parse_prompt_file(file_path: str) -> list[str]:
    """根据扩展名解析文件，返回去重去空后的 prompt 列表。
    支持: .txt(.csv(取 prompt 列或第一列) / .xlsx(同 csv) / .jsonl(取 prompt 字段)
    """
    ext = os.path.splitext(file_path)[1].lower()
    if ext not in PROMPT_FILE_EXTS:
        raise ValueError(f"不支持的文件格式: {ext}，支持: {', '.join(PROMPT_FILE_EXTS)}")

    if ext == '.txt':
        lines = _parse_txt(file_path)
    elif ext == '.csv':
        lines = _parse_csv(file_path)
    elif ext == '.xlsx':
        lines = _parse_xlsx(file_path)
    elif ext == '.jsonl':
        lines = _parse_jsonl(file_path)
    else:
        raise ValueError(f"不支持的文件格式: {ext}")

    seen: set[str] = set()
    result: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped in seen:
            continue
        seen.add(stripped)
        result.append(stripped)

    if not result:
        raise ValueError("文件中未解析到任何有效 prompt")
    logger.info("从 %s 解析到 %d 条 prompt", os.path.basename(file_path), len(result))
    return result


def _parse_txt(file_path: str) -> list[str]:
    """每行一个 prompt。"""
    with open(file_path, "r", encoding="utf-8-sig") as f:
        return f.read().splitlines()


def _parse_csv(file_path: str) -> list[str]:
    """取名为 prompt 的列，找不到则取第一列。"""
    prompts: list[str] = []
    with open(file_path, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames is None:
            raise ValueError("CSV 文件头为空")
        # 优先匹配 prompt 列（大小写不敏感）
        field_lower = {k.lower(): k for k in reader.fieldnames}
        col = field_lower.get("prompt") or reader.fieldnames[0]
        for row in reader:
            val = row.get(col, "").strip()
            if val:
                prompts.append(val)
    return prompts


def _parse_xlsx(file_path: str) -> list[str]:
    """同 CSV 逻辑，读取第一个工作表。"""
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise ImportError("解析 .xlsx 需要 openpyxl 库，请执行: pip install openpyxl")

    wb = load_workbook(file_path, read_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        raise ValueError("Excel 文件为空")

    headers = [str(h).strip() if h else "" for h in rows[0]]
    col_idx = 0
    for i, h in enumerate(headers):
        if h.lower() == "prompt":
            col_idx = i
            break

    prompts: list[str] = []
    for row in rows[1:]:
        if col_idx < len(row) and row[col_idx]:
            val = str(row[col_idx]).strip()
            if val:
                prompts.append(val)
    wb.close()
    return prompts


def _parse_jsonl(file_path: str) -> list[str]:
    """每行一个 JSON 对象，取 prompt 字段。"""
    prompts: list[str] = []
    with open(file_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as e:
                logger.warning("跳过无效 JSON 行: %s", e)
                continue
            val = obj.get("prompt", "")
            if val:
                prompts.append(str(val))
    return prompts
