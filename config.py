import os
import json
from dotenv import load_dotenv

load_dotenv()

# ---- API 配置 ----
LINGGANYA_API_KEY = os.getenv("LINGGANYA_API_KEY", "")


def _load_api_keys() -> tuple[str, ...]:
    """读取 Key 池，兼容 JSON 数组、逗号/换行分隔和旧单 Key 配置。"""
    raw = os.getenv("LINGGANYA_API_KEYS", "").strip()
    keys: list[str] = []
    if raw:
        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError("LINGGANYA_API_KEYS 不是有效的 JSON 数组") from exc
            if not isinstance(parsed, list):
                raise ValueError("LINGGANYA_API_KEYS 的 JSON 值必须是数组")
            keys.extend(str(item).strip() for item in parsed)
        else:
            keys.extend(part.strip() for part in raw.replace("\n", ",").split(","))

    # 旧配置自动作为池中的一个 Key，便于平滑升级。
    if LINGGANYA_API_KEY:
        keys.append(LINGGANYA_API_KEY.strip())

    return tuple(dict.fromkeys(key for key in keys if key))


LINGGANYA_API_KEYS = _load_api_keys()
LINGGANYA_BASE_URL = os.getenv("LINGGANYA_BASE_URL", "https://www.lingganyaapi.com/v1/images")
CHEVERETO_API_URL = os.getenv("CHEVERETO_API_URL", "https://www.picgo.net/api/1/upload")
CHEVERETO_API_KEY = os.getenv("CHEVERETO_API_KEY", "")

# ---- 模型尺寸 ----
MODEL_SIZES: dict[str, list[str]] = {
    "gpt-image-2": ["1024x1024", "1536x1024", "1920x1080"],
    "gpt-image-2-special": [
        "1024x576", "576x1024", "1024x1024", "1920x1080", "2048x1152",
        "1080x1920", "1152x2048", "2048x2048", "3840x2160", "4096x2304",
        "2160x3840", "2304x4096", "4096x4096"
    ],
    "gpt-image-2-4k": [
        "3840x2160", "4096x2304", "2160x3840", "2304x4096", "4096x4096"
    ]
}

# ---- 本地存储 ----
DEFAULT_OUTPUT_DIR = "generated_images"
HISTORY_FILE = "task_history.json"
PROMPT_HISTORY_FILE = "prompt_history.json"
TASK_DB_FILE = os.getenv("TASK_DB_FILE", "task_registry.sqlite3")

# ---- 轮询设置 ----
POLL_MAX_RETRIES = 120
POLL_INTERVAL_SECONDS = 3
BATCH_PROMPT_DELAY_SECONDS = 3

# ---- 轻量 Key 池 ----
KEY_MAX_CONCURRENCY = max(1, int(os.getenv("KEY_MAX_CONCURRENCY", "1")))
KEY_ACQUIRE_TIMEOUT_SECONDS = max(1, int(os.getenv("KEY_ACQUIRE_TIMEOUT_SECONDS", "30")))
KEY_COOLDOWN_SECONDS = max(1, int(os.getenv("KEY_COOLDOWN_SECONDS", "60")))
