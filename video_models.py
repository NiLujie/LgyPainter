"""视频模型能力表与请求构建器。"""
from __future__ import annotations

from copy import deepcopy
from typing import Any


SEEDANCE_SIZES = ["16:9", "9:16", "1:1", "4:3", "3:4"]


def _fixed_model(label: str, family: str, seconds: list[int] | dict[str, int],
                 sizes: list[str], *, price: str = "价格待补充", fps: list[int] | None = None,
                 resolutions: list[str] | None = None) -> dict[str, Any]:
    return {
        "label": label,
        "family": family,
        "seconds": seconds,
        "sizes": sizes,
        "resolutions": resolutions or [],
        "fps": fps or [],
        "price": price,
    }


VIDEO_MODELS: dict[str, dict[str, Any]] = {
    "sora-2": _fixed_model(
        "Sora 2", "sora", [4, 8, 12],
        ["16:9", "9:16", "1280x720", "720x1280"]),
    "sora-2-pro": _fixed_model(
        "Sora 2 Pro", "sora", [12],
        ["16:9", "9:16", "1792x1024", "1024x1792"]),
    "sora-2-vip": _fixed_model(
        "Sora 2 VIP", "sora", [12],
        ["16:9", "9:16", "19:6", "1280x720", "720x1280"]),
    "gemini_omni_flash": _fixed_model(
        "Gemini Omni Flash", "gemini", [10],
        ["16:9", "9:16", "1920x1080", "1080x1920"], price="¥0.11 / 秒"),
    "gemini-omni-flash-special": _fixed_model(
        "Gemini Omni Flash Special", "gemini", [10],
        ["16:9", "9:16", "1920x1080", "1080x1920"]),
    "veo_3_1_fast": _fixed_model(
        "Veo 3.1 Fast", "veo", [8],
        ["16:9", "9:16", "1920x1080", "1080x1920"], price="¥0.50 / 次",
        fps=list(range(8, 61))),
    "veo_3_1_fast_hd": _fixed_model(
        "Veo 3.1 Fast HD", "veo", [8],
        ["16:9", "9:16", "1920x1080", "1080x1920"]),
    "grok-image-video-special": _fixed_model(
        "Grok Image Video Special", "grok", [10, 15],
        ["16:9", "9:16", "1:1", "1280x720", "720x1280", "1024x1024"]),
    "KlingO3": _fixed_model(
        "Kling O3", "kling", {"min": 1, "max": 60}, ["16:9"],
        price="¥3.00 / 次", fps=list(range(8, 61))),
    "MiniMax-H3": _fixed_model(
        "MiniMax H3", "minimax", [10], ["16:9"],
        price="480p ¥0.16 · 720p ¥0.25 · 1080p ¥0.32 · 2K ¥0.42 / 秒",
        resolutions=["480p", "720p", "1080p", "2K"]),
    "SD-2.0-15s": _fixed_model(
        "SD 2.0 15s", "sd", [15], ["16:9"], price="720p ¥3.30 / 秒",
        resolutions=["720p"]),
    "sd-2.0-mini": _fixed_model(
        "SD 2.0 Mini", "sd", [10], ["16:9"]),
    "SD-2.5": _fixed_model(
        "SD 2.5", "sd", [10], ["16:9"],
        price="480p ¥0.74 · 720p ¥1.15 / 秒", resolutions=["480p", "720p"]),
}


def _add_seedance(model: str, label: str, resolutions: list[str]) -> None:
    VIDEO_MODELS[model] = {
        "label": label,
        "family": "seedance2",
        "seconds": {"min": 5, "max": 15},
        "sizes": SEEDANCE_SIZES,
        "default_size": "16:9",
        "resolutions": resolutions,
        "fps": [],
        "price": "价格待补充",
    }


_add_seedance("sd-2.0-special", "Seedance 2.0 Special", ["1080p", "720p"])
_add_seedance("sd-2.0-T", "Seedance 2.0 T", ["720p"])
_add_seedance("sd-2.0-vip", "Seedance 2.0 VIP", ["1080p", "720p"])
_add_seedance("sd-fast-special", "Seedance Fast Special", ["720p", "480p"])
_add_seedance("sd-fast-T", "Seedance Fast T", ["720p"])
_add_seedance("sd-fast-vip", "Seedance Fast VIP", ["720p"])


def public_video_models() -> dict[str, dict[str, Any]]:
    """返回可安全发送给前端的模型能力副本。"""
    return deepcopy(VIDEO_MODELS)


def build_video_payload(
    *, model: str, prompt: str, seconds: int | str, size: str = "",
    resolution: str = "", generate_audio: bool | None = None, fps: int | None = None,
) -> dict[str, Any]:
    """校验模型能力并构建供应商视频请求。"""
    capability = VIDEO_MODELS.get(model)
    if not capability:
        raise ValueError("不支持的视频模型")
    prompt = prompt.strip()
    if not prompt:
        raise ValueError("视频 Prompt 不能为空")
    try:
        seconds_value = int(seconds)
    except (TypeError, ValueError) as exc:
        raise ValueError("视频时长必须是整数") from exc

    seconds_rule = capability["seconds"]
    if isinstance(seconds_rule, list):
        if seconds_value not in seconds_rule:
            raise ValueError(f"该模型仅支持时长: {', '.join(map(str, seconds_rule))} 秒")
    elif not seconds_rule["min"] <= seconds_value <= seconds_rule["max"]:
        raise ValueError(
            f"该模型时长必须为 {seconds_rule['min']}–{seconds_rule['max']} 秒")

    size_value = size.strip() or capability.get("default_size") or capability["sizes"][0]
    if size_value not in capability["sizes"]:
        raise ValueError("该视频模型不支持所选画面尺寸")

    payload: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "seconds": seconds_value,
        "size": size_value,
    }
    resolutions = capability["resolutions"]
    if resolutions:
        resolution_value = resolution.strip()
        if resolution_value not in resolutions:
            raise ValueError("请选择该模型支持的分辨率")
        payload["resolution"] = resolution_value
    elif resolution:
        raise ValueError("所选模型不支持分辨率参数")

    allowed_fps = capability.get("fps", [])
    if allowed_fps:
        if fps not in allowed_fps:
            raise ValueError("请选择该模型支持的帧率")
        payload["fps"] = fps
    elif fps is not None:
        raise ValueError("所选模型不支持帧率参数")

    if capability["family"] != "seedance2":
        if generate_audio:
            raise ValueError("所选模型不支持 Seedance 生成音频参数")
        return payload

    extra: dict[str, Any] = {}
    if generate_audio is not None:
        if not isinstance(generate_audio, bool):
            raise ValueError("generate_audio 必须是布尔值")
        extra["generate_audio"] = generate_audio
    if extra:
        payload["extra"] = extra
    return payload
