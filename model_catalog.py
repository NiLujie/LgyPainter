"""灵感鸭图片/视频模型目录快照。

数据来源：公开 ``/api/pricing`` 与统一接口文档，采集于 2026-11-30。
这里保留供应商模型 ID；展示名称和能力参数由本应用统一管理。价格的
``credits`` 原样保留为站点的 🦆 数值，当前产品按 100 🦆 = ¥1 展示。
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any


CATALOG_UPDATED_AT = "2026-11-30"
PRICE_NOTE = "🦆 为中转站积分；本版本按 100 🦆 = ¥1 参考展示，实际扣费以供应商回执为准。"
CREDITS_PER_YUAN = 100

# 参考素材能力是后续本地素材库、JSONL 流水线与云端存储适配的统一契约。
# ``declared`` 表示模型目录或供应商描述声称支持；只有完成真实接口冒烟测试后
# 才会改成 ``verified``。这样前端和任务校验不会把推断信息误作已验证事实。
INPUT_CAPABILITY_STATUS = {
    "declared": "供应商目录或说明已声明，尚待真实接口验证",
    "verified": "已通过真实接口冒烟验证",
    "unsupported": "供应商明确不支持",
    "unknown": "尚未获得足够参数资料",
}


def _input_capabilities(*, image: str = "unknown", video: str = "unsupported",
                        audio: str = "unsupported", max_images: int | None = None,
                        max_videos: int | None = None, max_audios: int | None = None,
                        notes: str = "") -> dict[str, Any]:
    """返回稳定的参考素材能力 Schema。

    ``max_*`` 为 ``None`` 时表示模型可能支持该类素材，但上限仍待确认；它绝不
    表示无限制。传输方式在获得统一接口文档或真实调用记录前保持 ``unknown``。
    """
    return {
        "schema_version": "1.0",
        "verification_status": "declared" if "declared" in {image, video, audio} else "unknown",
        "transport": {"status": "unknown", "accepted": []},
        "images": {"status": image, "max_items": max_images, "formats": []},
        "videos": {"status": video, "max_items": max_videos, "formats": []},
        "audios": {"status": audio, "max_items": max_audios, "formats": []},
        "notes": notes,
    }

_PROVIDER_RULES = [
    ("GPT Image", "OpenAI"),
    ("Nano Banana", "Google"),
    ("Midjourney", "Midjourney"),
    ("Seedream", "字节跳动"),
    ("Seedance", "字节跳动"),
    ("MiniMax", "MiniMax"),
    ("Wan", "阿里巴巴"),
    ("Gemini", "Google"),
    ("Grok", "xAI"),
    ("Muse", "Meta"),
    ("MAGI", "SandAI"),
]


def _provider_of(label: str) -> str:
    for prefix, name in _PROVIDER_RULES:
        if label.startswith(prefix):
            return name
    return "other"


def _format_yuan(credits: float) -> str:
    """积分按 100 🦆 = ¥1 换算，保留实际所需精度而不补无意义的尾零。"""
    return f"{credits / CREDITS_PER_YUAN:.4f}".rstrip("0").rstrip(".")


def _price(credits: float, unit: str, resolution_prices: dict[str, float] | None = None) -> dict[str, Any]:
    if resolution_prices:
        chunks = [f"{name} 🦆 {value:g}（¥{_format_yuan(value)}）" for name, value in resolution_prices.items()]
        text = " · ".join(chunks) + f" / {unit}"
    else:
        text = f"🦆 {credits:g}（¥{_format_yuan(credits)}）/ {unit}"
    return {"credits": credits, "currency": "🦆", "price": text,
            "resolution_prices": resolution_prices or {}}


def _image(label: str, credits: float, *, sizes: list[str] | None = None,
           resolutions: dict[str, float] | None = None, billing: str = "per_request",
           description: str = "", endpoint_types: list[str] | None = None,
           input_capabilities: dict[str, Any] | None = None) -> dict[str, Any]:
    spec = {
        "label": label, "family": _provider_of(label),
        "sizes": sizes or ["1920x1080", "1024x1024"],
        "resolutions": list((resolutions or {}).keys()),
        "billing_mode": billing, "endpoint_types": endpoint_types or ["image-generation"],
        "description": description, "catalog_updated_at": CATALOG_UPDATED_AT,
        # 图片模型在产品规划中按“支持参考图/编辑”列为待验证能力；具体数量、
        # 文件格式和传输方式必须以后续接口验证结果为准。
        "input_capabilities": input_capabilities or _input_capabilities(
            image="declared", notes="图片参考与编辑能力待接口验证。"
        ),
    }
    spec.update(_price(credits, "张" if billing != "per_request" else "次", resolutions))
    return spec


# 全部 23 个图片模型。仅展示已在统一接口文档中可安全用于文生图的尺寸；
# 更高分辨率由 resolution 字段明确传递，避免把像素尺寸误传给方向型模型。
IMAGE_MODELS: dict[str, dict[str, Any]] = {
    "gpt-image-2.5-sunburst": _image("GPT Image 2.5 Sunburst", 2.8, description="高画质、强编辑精度，适合广告与复杂创意。", endpoint_types=["image-generation", "openai"]),
    "gpt-image-2.5": _image("GPT Image 2.5", 2.8, description="全能创作与连续编辑。", endpoint_types=["image-generation", "openai"]),
    "gpt-image-2.5-flare": _image("GPT Image 2.5 Flare", 2.8, description="快速批量生图。", endpoint_types=["image-generation", "openai"]),
    "gpt-image-2.5-sunburst-special": _image("GPT Image 2.5 Sunburst Special", 4, resolutions={"1K": 4, "2K": 4, "4K": 4}, description="支持 1K、2K、4K。", endpoint_types=["image-generation", "openai"]),
    "nano_banana_2.1": _image("Nano Banana 2.1", 12, resolutions={"4K": 12}, description="人物一致性优化。", endpoint_types=["image-generation", "gemini", "openai"]),
    "gpt-image-2-special": _image("GPT Image 2 Special", 4, resolutions={"1K": 4, "2K": 4, "4K": 4}, description="支持 1K、2K、4K。", endpoint_types=["image-generation", "openai"]),
    "gpt-image-2.6": _image("GPT Image 2.6", 2.8, resolutions={"1K": 2.8, "2K": 4, "4K": 4}, billing="image_resolution", description="支持 GIF 生成。", endpoint_types=["image-generation", "openai"]),
    "Midjourney-N": _image("Midjourney N", 28, sizes=["1:1", "16:9", "9:16"], description="一次请求出 4 张图，仅计一次费。"),
    "gpt-image-2.5-flare-adobe": _image("GPT Image 2.5 Flare Adobe", 18, resolutions={"1K": 18, "2K": 18, "4K": 18}, description="Adobe 原生 1K、2K、4K。", endpoint_types=["image-generation", "openai"]),
    "gpt-image-2.6-flare-adobe": _image("GPT Image 2.6 Flare Adobe", 18, resolutions={"1K": 18, "2K": 18, "4K": 18}, description="Adobe 原生 1K、2K、4K。", endpoint_types=["image-generation", "openai"]),
    "gpt-image-2.6-sunburst": _image("GPT Image 2.6 Sunburst", 2.8, resolutions={"1K": 2.8, "2K": 4, "4K": 4}, billing="image_resolution", endpoint_types=["image-generation", "openai"]),
    "gpt-image-2.6-sunburst-adobe": _image("GPT Image 2.6 Sunburst Adobe", 18, resolutions={"1K": 18, "2K": 18, "4K": 18}, description="Adobe 原生 1K、2K、4K。", endpoint_types=["image-generation", "openai"]),
    "gpt-image-2.5-sunburst-adobe": _image("GPT Image 2.5 Sunburst Adobe", 18, resolutions={"1K": 18, "2K": 18, "4K": 18}, description="Adobe 原生 1K、2K、4K。", endpoint_types=["image-generation", "openai"]),
    "Midjourney": _image("Midjourney", 30, sizes=["1:1", "16:9", "9:16"], resolutions={"1K": 30, "2K": 38}, billing="image_resolution", description="官方 MJ；一次请求出 4 张图。", endpoint_types=["image-generation", "openai"]),
    "gpt-image-2-4k": _image("GPT Image 2 4K", 12, resolutions={"4K": 12}, description="GPT Image 2 原生 4K。", endpoint_types=["image-generation", "openai"]),
    "nano_banana_2_special": _image("Nano Banana 2 Special", 21, resolutions={"1K": 21, "2K": 21, "4K": 21}, description="特通版本，原生 1K、2K、4K。"),
    "nano_banana_pro": _image("Nano Banana Pro", 18, resolutions={"1K": 18, "2K": 26, "4K": 26}, billing="image_resolution", description="适合品牌、商品和封面图。", endpoint_types=["image-generation", "openai"]),
    "gpt-image-2.6-flare": _image("GPT Image 2.6 Flare", 2.8, resolutions={"1K": 2.8, "2K": 4, "4K": 4}, billing="image_resolution", endpoint_types=["image-generation", "openai"]),
    "Seedream5.5": _image("Seedream 5.5", 13, billing="image_pixel", description="Seedance 官方图片模型，最高 2K。", endpoint_types=["image-generation", "openai"]),
    "nano_banana_pro_special": _image("Nano Banana Pro Special", 23, resolutions={"1K": 23, "2K": 23, "4K": 23}, description="特通版本，原生 1K、2K、4K。"),
    "gpt-image-2.5-flare-special": _image("GPT Image 2.5 Flare Special", 4, resolutions={"1K": 4, "2K": 4, "4K": 4}, description="支持 1K、2K、4K。", endpoint_types=["image-generation", "openai"]),
    "gpt-image-2": _image("GPT Image 2", 2.8, resolutions={"1K": 2.8, "2K": 2.8, "4K": 2.8}, description="高质量图片生成。", endpoint_types=["image-generation", "openai"]),
    "nano_banana_2": _image("Nano Banana 2", 18, resolutions={"1K": 18, "2K": 26, "4K": 26}, billing="image_resolution", description="适合封面、海报和商品图。", endpoint_types=["image-generation", "openai"]),
}

def _video(label: str, credits: float, *, seconds: int | list[int] | tuple[int, int],
           resolutions: dict[str, float] | None = None, billing: str = "per_second",
           description: str = "", sizes: list[str] | None = None,
           fps: list[int] | None = None,
           input_capabilities: dict[str, Any] | None = None) -> dict[str, Any]:
    seconds_value: list[int] | dict[str, int]
    if isinstance(seconds, tuple):
        seconds_value = {"min": seconds[0], "max": seconds[1]}
    elif isinstance(seconds, int):
        seconds_value = [seconds]
    else:
        seconds_value = seconds
    spec = {
        # "label": label, "family": "seedance" if label.startswith("Seedance") else "video",
        "label": label, "family": _provider_of(label),
        "seconds": seconds_value, "sizes": sizes or ["16:9"],
        "resolutions": list((resolutions or {}).keys()), "fps": fps or [],
        "billing_mode": billing, "endpoint_types": ["openai-video"],
        "description": description, "catalog_updated_at": CATALOG_UPDATED_AT,
        # 视频模型按供应商目录统一声明支持参考图/视频；未给出精确限制时保留
        # 空上限，避免前端误把未知能力解释为无限制。
        "input_capabilities": input_capabilities or _input_capabilities(
            image="declared", video="declared", notes="参考素材参数待接口验证。"
        ),
    }
    unit = "秒" if billing == "per_second" else ("百万 Token" if billing == "video_token" else "次")
    spec.update(_price(credits, unit, resolutions))
    return spec


# 全部 32 个视频模型。没有公开结构化时长的型号按其公开描述设置；供应商拒绝的
# 组合会原样回传错误，避免应用擅自改写请求。
VIDEO_MODELS: dict[str, dict[str, Any]] = {
    "sd-2.0-mini": _video("Seedance 2.0 Mini", 20, seconds=(5, 15), resolutions={"720p": 20}, description="满血 Seedance 2.0 Mini 720p。"),
    "gemini_omni_flash": _video("Gemini Omni Flash", 10, seconds=(10), description="高速多模态视频生成。"),
    "sd-2.0-vip": _video("Seedance 2.0 VIP", 120, seconds=(4, 15), resolutions={"1080p": 120, "720p": 52}, description="支持参考视频与音频，具体限制见供应商文档。"),
    "sd-2.5-30-T": _video("Seedance 2.5 30T", 450, seconds=(30), billing="per_request", description="按条计费，仅支持 30 图。"),
    "SD-2.5-30s": _video("Seedance 2.5 30s", 1340, seconds=(30), resolutions={"720p": 1340}, billing="per_request", sizes=["16:9", "9:16"], description="固定 30 秒、720p。"),
    "sd-2.5-720": _video("Seedance 2.5 720", 80, seconds=(5, 30), resolutions={"720p": 80}, description="最多 30 图、10 视频、10 音频参考。", input_capabilities=_input_capabilities(image="declared", video="declared", audio="declared", max_images=30, max_videos=10, max_audios=10, notes="数量来自供应商目录，传输参数待验证。")),
    "MiniMax-H3-g": _video("MiniMax H3 G", 25, seconds=(4, 15), resolutions={"1080p": 25, "2k": 30, "480p": 8, "4k": 32, "720p": 18, "768p": 18}, description="最多 9 图、3 视频、3 音频参考。", input_capabilities=_input_capabilities(image="declared", video="declared", audio="declared", max_images=9, max_videos=3, max_audios=3, notes="数量来自供应商目录，传输参数待验证。")),
    "sd-2.0-g": _video("Seedance 2.0 G", 5100, seconds=(4, 15), billing="video_token", description="官 Key 直出，最高 4K。"),
    "sd-2.0-fz": _video("Seedance 2.0 FZ", 5100, seconds=(4, 15), billing="video_token", description="Seedance 2.0 官版封装增强。"),
    "sd-2.5-720-gz": _video("Seedance 2.5 720 GZ", 81, seconds=(5, 30), resolutions={"720p": 81}, description="火山官链，支持图、视频和音频参考。"),
    "grok-imagine-video-1.5-preview": _video("Grok Imagine Video 1.5 Preview", 150, seconds=(10, 15), billing="per_request", description="xAI 图生视频模型。"),
    "sd-2.0-T": _video("Seedance 2.0 T", 600, seconds=(15), billing="per_request", description="固定 15 秒。"),
    "wan3.0-video-prime": _video("Wan 3.0 Video Prime", 180, seconds=(2, 30), resolutions={"1080p": 180, "480p": 45, "720p": 90}, description="支持图、视频、音频联合参考。"),
    "sd-2.0-fast-g": _video("Seedance 2.0 Fast G", 3700, seconds=(4, 15), billing="video_token", resolutions={"720p": 3700}, description="官方快速生成。"),
    "muse-video": _video("Muse Video", 7, seconds=(4, 60), resolutions={"720p": 7}, description="720p，支持 4–60 秒。"),
    "sd-2.0-fast-z": _video("Seedance 2.0 Fast Z", 37, seconds=(4, 15), resolutions={"480p": 37, "720p": 80}, description="官转稳定渠道。"),
    "sd2.0-720-900": _video("Seedance 2.0 720 900", 280, seconds=(15), resolutions={"720p": 280}, billing="per_request", sizes=["16:9", "9:16"], description="固定 15 秒 720p。"),
    "sd-2.5-720-s": _video("Seedance 2.5 720 S", 60, seconds=(4, 30), resolutions={"720p": 60}, description="不稳定时可切换 sd-2.5-720。"),
    "sd-2.0-720": _video("Seedance 2.0 720", 550, seconds=(15), resolutions={"720p": 550}, billing="per_request", description="官渠返官链。"),
    "MiniMax-H3": _video("MiniMax H3", 32, seconds=(4, 15), resolutions={"1080p": 32, "2k": 42, "480p": 16, "4k": 44, "720p": 25, "768p": 25}, description="支持 480p–4K 和参考素材。"),
    "MiniMax-H3-OpenSource": _video("MiniMax H3 OpenSource", 5, seconds=(5, 15), resolutions={"480p": 5, "768p": 7.2}, description="开源版，至少 1 张、最多 9 张参考图。", input_capabilities=_input_capabilities(image="declared", video="declared", max_images=9, notes="参考图数量来自供应商目录，最少 1 张；其余参数待验证。")),
    "Gemini Omni 1.2 Flash": _video("Gemini Omni 1.2 Flash", 100, seconds=(5, 15), resolutions={"720p": 100}, billing="per_request", description="最多 6 张参考图。", input_capabilities=_input_capabilities(image="declared", video="declared", max_images=6, notes="参考图数量来自供应商目录；视频参考与传输参数待验证。")),
    "sd-2.5-fz": _video("Seedance 2.5 FZ", 7700, seconds=(4, 30), billing="video_token", description="Seedance 2.5 官版封装增强。"),
    "MAGI-2": _video("MAGI 2", 450, seconds=(4, 40), billing="per_request", resolutions={"1080p": 450}, description="音画同步，支持图、视频、音频参考。"),
    "wan3.0-video": _video("Wan 3.0 Video", 120, seconds=(2, 30), resolutions={"1080p": 120, "480p": 30, "720p": 60}, description="支持参考、编辑、复刻和驱动。"),
    "Wan-3.0-Prime": _video("Wan 3.0 Prime", 65, seconds=(2, 30), resolutions={"1080p": 65, "480p": 31, "720p": 44}, description="官方参考能力与网页/文档素材。"),
    "sd-2.5-flash-g": _video("Seedance 2.5 Flash G", 4600, seconds=(4, 30), billing="video_token", resolutions={"720p": 4600}, description="Seedance 快速模型。"),
    "SD-2.5": _video("Seedance 2.5", 158, seconds=(4, 30), resolutions={"1080p": 158, "480p": 66, "720p": 89}, description="最多 30 图、10 视频、10 音频参考。", input_capabilities=_input_capabilities(image="declared", video="declared", audio="declared", max_images=30, max_videos=10, max_audios=10, notes="数量来自供应商目录，传输参数待验证。")),
    "Wan-3.0": _video("Wan 3.0", 49, seconds=(2, 30), resolutions={"1080p": 49, "480p": 21, "720p": 32}, description="官方超分标准版。"),
    "sd-2.5-g": _video("Seedance 2.5 G", 7700, seconds=(4, 30), billing="video_token", description="官 Key 直出，最高 1080p。"),
    "sd-2.0-mini-g": _video("Seedance 2.0 Mini G", 2300, seconds=(4, 15), billing="video_token", resolutions={"720p": 2300}, description="官 Key 直出，最低 0.08/s 以供应商实际为准。"),
    "sd-2.0-mini-z": _video("Seedance 2.0 Mini Z", 23, seconds=(5, 15), resolutions={"480p": 23, "720p": 50}, description="官转稳定渠道。"),
}


def public_image_models() -> dict[str, dict[str, Any]]:
    return deepcopy(IMAGE_MODELS)


def public_video_models() -> dict[str, dict[str, Any]]:
    return deepcopy(VIDEO_MODELS)
