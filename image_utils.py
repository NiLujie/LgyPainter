import os
import csv
import uuid
import json
import hashlib
import logging
import requests
import tempfile
import zipfile
from pathlib import Path

logger = logging.getLogger(__name__)

PROMPT_FILE_EXTS = ('.txt', '.csv', '.xlsx', '.jsonl')
PROMPT_ARCHIVE_EXTS = ('.zip',)
MAX_PROMPT_ARCHIVE_ENTRIES = 2_000
MAX_PROMPT_ARCHIVE_UNCOMPRESSED_BYTES = 50 * 1024 * 1024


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


def parse_prompt_archive(file_path: str, import_image):
    """Resolve ordered image paths relative to the manifest, never to the host."""
    try:
        with zipfile.ZipFile(file_path) as archive:
            members = [member for member in archive.infolist() if not member.is_dir()]
            if len(members) > MAX_PROMPT_ARCHIVE_ENTRIES:
                raise ValueError(f"ZIP 内文件不能超过 {MAX_PROMPT_ARCHIVE_ENTRIES} 个")
            if sum(member.file_size for member in members) > MAX_PROMPT_ARCHIVE_UNCOMPRESSED_BYTES:
                raise ValueError("ZIP 解压后内容不能超过 50 MB")
            candidates = []
            for member in members:
                name = Path(member.filename).name.lower()
                suffix = Path(name).suffix
                if name in {"jobs.jsonl", "prompts.jsonl"} or name == "prompts.txt" or name == "prompts.csv" or name == "prompts.xlsx":
                    candidates.append(member)
            if not candidates:
                raise ValueError("ZIP 中需要包含 jobs.jsonl 或 prompts.txt / csv / xlsx / jsonl")
            # Prefer an explicit generation manifest, then the smallest lexical name.
            candidates.sort(key=lambda member: (Path(member.filename).name.lower() != "jobs.jsonl", member.filename.lower()))
            manifest = candidates[0]
            suffix = Path(manifest.filename).suffix.lower()
            content = archive.read(manifest)
            if suffix == ".jsonl":
                rows = [json.loads(line) for line in content.decode("utf-8-sig").splitlines() if line.strip()]
                if any(isinstance(row, dict) and "images" in row for row in rows):
                    from PIL import Image
                    from io import BytesIO
                    from pathlib import PurePosixPath
                    entries = {m.filename: m for m in members}
                    if len(entries) != len(members):
                        raise ValueError("ZIP 含重名文件")
                    base = PurePosixPath(manifest.filename).parent
                    targets = {}
                    for index, row in enumerate(rows, 1):
                        if not isinstance(row, dict) or set(row) - {"prompt", "images"} or not isinstance(row.get("prompt"), str) or not row["prompt"].strip() or not isinstance(row.get("images", []), list):
                            raise ValueError(f"第 {index} 行需要 prompt 和有序 images 数组")
                        for name in row.get("images", []):
                            if not isinstance(name, str) or any(p in {"", ".", ".."} for p in name.split("/")) or "\\" in name or ":" in name:
                                raise ValueError(f"第 {index} 行请填写包内相对路径；已有素材 ID 请直接导入 JSONL")
                            member = entries.get(str(base / name))
                            if not member or PurePosixPath(name).suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
                                raise ValueError(f"第 {index} 行找不到支持的图片：{name}")
                            if name not in targets:
                                try:
                                    with Image.open(BytesIO(archive.read(member))) as img:
                                        if img.format not in {"JPEG", "PNG", "WEBP"}:
                                            raise ValueError("不支持的图片")
                                        img.verify()
                                except (OSError, ValueError, Image.DecompressionBombError) as exc:
                                    raise ValueError(f"第 {index} 行图片无效：{name}") from exc
                                targets[name] = member
                    ids = {name: import_image(PurePosixPath(name).name, archive.read(member)) for name, member in targets.items()}
                    return [{"prompt":row["prompt"].strip(), "images":[ids[n] for n in row.get("images", [])]} for row in rows]
            with tempfile.TemporaryDirectory() as temporary:
                destination = Path(temporary) / f"prompts{suffix}"
                destination.write_bytes(content)
                return parse_prompt_file(str(destination))
    except zipfile.BadZipFile as exc:
        raise ValueError("ZIP 文件损坏或不是有效压缩包") from exc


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
