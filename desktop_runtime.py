"""桌面版运行时：将用户目录中的 YAML 配置映射为 Web 服务配置。"""
from __future__ import annotations

import json
import os
import socket
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml
from version import APP_VERSION

DESKTOP_VERSION = APP_VERSION
APP_DIRECTORY_NAME = "LgyPainter"

DEFAULT_CONFIG: dict[str, Any] = {
    "api": {"keys": []},
    "runtime": {
        "max_active_batches": 5,
        "global_generation_concurrency": 0,
    },
}


class DesktopConfigError(ValueError):
    """桌面配置不存在或格式无效。"""


def desktop_data_dir() -> Path:
    """返回每位用户独立的数据目录，方便 Windows 安装版升级时保留数据。"""
    override = os.getenv("LGP_DESKTOP_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    if sys.platform.startswith("win"):
        return Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / APP_DIRECTORY_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_DIRECTORY_NAME
    return Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_DIRECTORY_NAME


def config_path(data_dir: Path | None = None) -> Path:
    return (data_dir or desktop_data_dir()) / "config.yaml"


def desktop_documents_dir() -> Path:
    """返回当前用户的文档目录；允许构建和自动化测试覆盖该位置。"""
    override = os.getenv("LGP_DESKTOP_DOCUMENTS_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    if sys.platform.startswith("win"):
        return Path(os.getenv("USERPROFILE", Path.home())) / "Documents"
    return Path.home() / "Documents"


def _normalize_keys(value: Any) -> list[str]:
    if not isinstance(value, list):
        raise DesktopConfigError("api.keys 必须是 YAML 列表")
    keys = list(dict.fromkeys(str(item).strip() for item in value if str(item).strip()))
    if len(keys) > 10:
        raise DesktopConfigError("桌面版最多配置 10 个 API Key")
    return keys


def _bounded_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        result = int(value)
    except (TypeError, ValueError):
        return default
    return min(maximum, max(minimum, result))


def normalize_config(raw: Any) -> dict[str, Any]:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise DesktopConfigError("config.yaml 的顶层必须是对象")
    api = raw.get("api", {})
    runtime = raw.get("runtime", {})
    if not isinstance(api, dict) or not isinstance(runtime, dict):
        raise DesktopConfigError("api 与 runtime 必须是对象")
    config = deepcopy(DEFAULT_CONFIG)
    config["api"]["keys"] = _normalize_keys(api.get("keys", []))
    config["runtime"]["max_active_batches"] = _bounded_int(
        runtime.get("max_active_batches"), 5, 1, 5)
    config["runtime"]["global_generation_concurrency"] = _bounded_int(
        runtime.get("global_generation_concurrency"), 0, 0, 100)
    return config


def load_config(path: Path | None = None) -> dict[str, Any]:
    target = path or config_path()
    if not target.exists():
        raise DesktopConfigError(f"未找到桌面配置：{target}")
    try:
        with target.open("r", encoding="utf-8") as handle:
            raw = yaml.safe_load(handle)
    except yaml.YAMLError as exc:
        raise DesktopConfigError("config.yaml 不是有效的 YAML") from exc
    return normalize_config(raw)


def save_config(config: dict[str, Any], path: Path | None = None) -> Path:
    target = path or config_path()
    normalized = normalize_config(config)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as handle:
        yaml.safe_dump(normalized, handle, allow_unicode=True, sort_keys=False)
    try:
        target.chmod(0o600)
    except OSError:
        pass
    return target


def find_available_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def apply_environment(config: dict[str, Any], data_dir: Path | None = None, port: int | None = None) -> dict[str, str]:
    """在导入 app/config 前调用；返回本次注入的环境变量便于测试。"""
    normalized = normalize_config(config)
    root = data_dir or desktop_data_dir()
    resolved_port = port if port is not None else find_available_port()
    runtime = normalized["runtime"]
    values = {
        "LGP_DESKTOP_MODE": "1",
        "APP_DEPLOYMENT_MODE": "local",
        "LGP_DESKTOP_VERSION": DESKTOP_VERSION,
        "LINGGANYA_API_KEYS": json.dumps(normalized["api"]["keys"]),
        "TASK_DB_FILE": str(root / "task_registry.sqlite3"),
        "ASSET_DB_FILE": str(root / "asset_registry.sqlite3"),
        "ASSET_ROOT": str(root / "assets"),
        "DEFAULT_OUTPUT_DIR": str(desktop_documents_dir() / APP_DIRECTORY_NAME / "图片"),
        "DEFAULT_VIDEO_OUTPUT_DIR": str(desktop_documents_dir() / APP_DIRECTORY_NAME / "视频"),
        "UPLOAD_DIR": str(root / "runtime_uploads"),
        "APP_HOST": "127.0.0.1",
        "APP_PORT": str(resolved_port),
        "APP_ACCESS_TOKEN": "",
        "ENABLE_REVEAL_OUTPUT_DIR": "true",
        "MAX_ACTIVE_BATCHES": str(runtime["max_active_batches"]),
        "GLOBAL_GENERATION_CONCURRENCY": str(runtime["global_generation_concurrency"]),
    }
    for key, value in values.items():
        os.environ[key] = value
    return values
