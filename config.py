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
LINGGANYA_VIDEO_BASE_URL = os.getenv(
    "LINGGANYA_VIDEO_BASE_URL", "https://www.lingganyaapi.com/v1/videos")

# ---- 图片模型能力与价格 ----
IMAGE_MODELS: dict[str, dict[str, object]] = {
    "gpt-image-2": {
        "label": "GPT Image 2", "sizes": ["1024x1024", "1536x1024", "1920x1080"],
        "price": "¥0.04 / 次",
    },
    "gpt-image-2-special": {
        "label": "GPT Image 2 Special", "sizes": [
        "1024x576", "576x1024", "1024x1024", "1920x1080", "2048x1152",
        "1080x1920", "1152x2048", "2048x2048", "3840x2160", "4096x2304",
        "2160x3840", "2304x4096", "4096x4096"
        ], "price": "¥0.80 / 次",
    },
    "gpt-image-2-4k": {
        "label": "GPT Image 2 4K", "sizes": [
            "3840x2160", "4096x2304", "2160x3840", "2304x4096", "4096x4096"
        ], "price": "¥0.14 / 次",
    },
    "nano_banana_2": {
        "label": "Nano Banana 2", "sizes": ["1024x1024"],
        "price": "1K ¥0.18 · 2K ¥0.26 · 4K ¥0.26 / 次",
    },
    "nano_banana_pro": {
        "label": "Nano Banana Pro", "sizes": ["1024x1024"],
        "price": "1K ¥0.18 · 2K ¥0.26 · 4K ¥0.26 / 次",
    },
}
MODEL_SIZES: dict[str, list[str]] = {
    model: list(spec["sizes"]) for model, spec in IMAGE_MODELS.items()
}

# ---- 本地存储 ----
DEFAULT_OUTPUT_DIR = os.getenv("DEFAULT_OUTPUT_DIR", "generated_images")
DEFAULT_VIDEO_OUTPUT_DIR = os.getenv("DEFAULT_VIDEO_OUTPUT_DIR", "generated_videos")
TASK_DB_FILE = os.getenv("TASK_DB_FILE", "task_registry.sqlite3")
UPLOAD_DIR = os.getenv("UPLOAD_DIR", "runtime_uploads")

# 桌面启动器会在导入本模块前将 YAML 配置转换为环境变量。
DESKTOP_MODE = os.getenv("LGP_DESKTOP_MODE", "").strip() == "1"
DESKTOP_VERSION = os.getenv("LGP_DESKTOP_VERSION", "desktop-v1.3.0-beta.1").strip()

# ---- 轮询设置 ----
POLL_MAX_RETRIES = 120
POLL_INTERVAL_SECONDS = 3
VIDEO_POLL_INTERVAL_SECONDS = max(
    1, int(os.getenv("VIDEO_POLL_INTERVAL_SECONDS", "30")))
VIDEO_POLL_MAX_RETRIES = max(
    1, int(os.getenv("VIDEO_POLL_MAX_RETRIES", "120")))

# ---- 轻量 Key 池 ----
KEY_MAX_CONCURRENCY = max(1, int(os.getenv("KEY_MAX_CONCURRENCY", "1")))
KEY_ACQUIRE_TIMEOUT_SECONDS = max(1, int(os.getenv("KEY_ACQUIRE_TIMEOUT_SECONDS", "600")))
KEY_COOLDOWN_SECONDS = max(1, int(os.getenv("KEY_COOLDOWN_SECONDS", "60")))
SUBMISSION_RETRY_MAX_ATTEMPTS = min(
    10, max(1, int(os.getenv("SUBMISSION_RETRY_MAX_ATTEMPTS", "3"))))
SUBMISSION_RETRY_BASE_DELAY_SECONDS = max(
    0.5, float(os.getenv("SUBMISSION_RETRY_BASE_DELAY_SECONDS", "2")))
SUBMISSION_RETRY_MAX_DELAY_SECONDS = max(
    SUBMISSION_RETRY_BASE_DELAY_SECONDS,
    float(os.getenv("SUBMISSION_RETRY_MAX_DELAY_SECONDS", "30")))
SUBMISSION_RETRY_MIN_SPACING_SECONDS = max(
    0.1, float(os.getenv("SUBMISSION_RETRY_MIN_SPACING_SECONDS", "1")))

# ---- Web 应用与批次调度 ----
APP_HOST = os.getenv("APP_HOST", "127.0.0.1")
APP_PORT = int(os.getenv("APP_PORT", "9527"))
APP_ACCESS_TOKEN = os.getenv("APP_ACCESS_TOKEN", "").strip()
ENABLE_REVEAL_OUTPUT_DIR = os.getenv("ENABLE_REVEAL_OUTPUT_DIR", "true").strip().lower() in {
    "1", "true", "yes", "on",
}
MAX_ACTIVE_BATCHES = min(5, max(1, int(os.getenv("MAX_ACTIVE_BATCHES", "5"))))
GLOBAL_GENERATION_CONCURRENCY = max(
    0, int(os.getenv("GLOBAL_GENERATION_CONCURRENCY", "0")))
BATCH_GENERATION_CONCURRENCY = min(
    5, max(1, int(os.getenv("BATCH_GENERATION_CONCURRENCY", "5"))))
MAX_IMAGES_PER_BATCH = min(
    1000, max(1, int(os.getenv("MAX_IMAGES_PER_BATCH", "1000"))))
VIDEO_GENERATION_CONCURRENCY = min(
    5, max(1, int(os.getenv("VIDEO_GENERATION_CONCURRENCY", "2"))))
MAX_VIDEOS_PER_BATCH = min(
    100, max(1, int(os.getenv("MAX_VIDEOS_PER_BATCH", "50"))))
