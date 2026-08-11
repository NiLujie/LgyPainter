"""视频模型能力表与请求构建器。"""
from __future__ import annotations

from copy import deepcopy
from typing import Any
from urllib.parse import urlparse


COMMON_VIDEO_SIZES = ["16:9", "9:16"]
SEEDANCE_SIZES = ["16:9", "9:16", "1:1", "4:3", "3:4"]


def _fixed_model(label: str, family: str, seconds: list[int], sizes: list[str],
                 min_images: int = 0, max_images: int = 1) -> dict[str, Any]:
    return {
        "label": label,
        "family": family,
        "seconds": seconds,
        "sizes": sizes,
        "min_images": min_images,
        "max_images": max_images,
        "resolutions": [],
        "supports_seedance_extra": False,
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
        ["16:9", "9:16", "1920x1080", "1080x1920"], max_images=7),
    "gemini-omni-flash-special": _fixed_model(
        "Gemini Omni Flash Special", "gemini", [10],
        ["16:9", "9:16", "1920x1080", "1080x1920"], max_images=7),
    "veo_3_1_fast": _fixed_model(
        "Veo 3.1 Fast", "veo", [8],
        ["16:9", "9:16", "1920x1080", "1080x1920"], max_images=3),
    "veo_3_1_fast_hd": _fixed_model(
        "Veo 3.1 Fast HD", "veo", [8],
        ["16:9", "9:16", "1920x1080", "1080x1920"], max_images=3),
    "veo_3_1_fast_fl_hd": _fixed_model(
        "Veo 3.1 首尾帧 HD", "veo", [8],
        ["16:9", "9:16", "1920x1080", "1080x1920"],
        min_images=1, max_images=2),
    "grok-imagine-video-1.5-preview": _fixed_model(
        "Grok Imagine Video 1.5", "grok", [10, 15],
        ["1024x1024", "1024x1792", "1792x1024", "1280x720", "720x1280"],
        min_images=1, max_images=1),
    "grok-image-video-special": _fixed_model(
        "Grok Image Video Special", "grok", [10, 15],
        ["16:9", "9:16", "1:1", "1280x720", "720x1280", "1024x1024"],
        max_images=7),
    "grok-video-1.5-special": _fixed_model(
        "Grok Video 1.5 Special", "grok", [10, 15],
        ["16:9", "9:16", "1:1", "1280x720", "720x1280", "1024x1024"],
        min_images=1, max_images=1),
}


def _add_seedance(model: str, label: str, resolutions: list[str]) -> None:
    VIDEO_MODELS[model] = {
        "label": label,
        "family": "seedance2",
        "seconds": {"min": 4, "max": 15},
        "sizes": SEEDANCE_SIZES,
        "default_size": "16:9",
        "min_images": 0,
        "max_images": 9,
        "resolutions": resolutions,
        "max_reference_videos": 3,
        "max_reference_audios": 3,
        "max_reference_assets": 12,
        "supports_seedance_extra": True,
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


def _clean_list(values: list[str] | None) -> list[str]:
    return list(dict.fromkeys(value.strip() for value in (values or []) if value.strip()))


def _require_https(values: list[str], label: str) -> None:
    if any(urlparse(value).scheme != "https" or not urlparse(value).netloc for value in values):
        raise ValueError(f"{label}必须使用可访问的 HTTPS URL")


def build_video_payload(
    *, model: str, prompt: str, seconds: int | str, size: str = "",
    resolution: str = "", images: list[str] | None = None,
    reference_mode: str = "", reference_videos: list[str] | None = None,
    reference_audios: list[str] | None = None,
    generate_audio: bool | None = None,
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

    image_values = _clean_list(images)
    if len(image_values) < capability["min_images"]:
        raise ValueError(f"该模型至少需要 {capability['min_images']} 张参考图")
    if len(image_values) > capability["max_images"]:
        raise ValueError(f"该模型最多支持 {capability['max_images']} 张参考图")

    payload: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "seconds": seconds_value,
        "size": size_value,
    }
    if image_values:
        payload["images"] = image_values

    if capability["family"] != "seedance2":
        if resolution or reference_mode or reference_videos or reference_audios \
                or generate_audio is not None:
            raise ValueError("所选模型不支持 Seedance 专属参数")
        return payload

    resolution_value = resolution.strip()
    if resolution_value not in capability["resolutions"]:
        raise ValueError("请选择该 Seedance 模型支持的分辨率")
    payload["resolution"] = resolution_value

    video_values = _clean_list(reference_videos)
    audio_values = _clean_list(reference_audios)
    _require_https(video_values, "参考视频")
    _require_https(audio_values, "参考音频")
    if len(video_values) > capability["max_reference_videos"]:
        raise ValueError("参考视频最多 3 个")
    if len(audio_values) > capability["max_reference_audios"]:
        raise ValueError("参考音频最多 3 个")
    if len(image_values) + len(video_values) + len(audio_values) > capability["max_reference_assets"]:
        raise ValueError("图片、视频与音频参考素材合计最多 12 个")
    if reference_mode and reference_mode not in {"frame", "media"}:
        raise ValueError("reference_mode 只能是 frame 或 media")

    extra: dict[str, Any] = {}
    if reference_mode:
        extra["reference_mode"] = reference_mode
    if video_values:
        extra["reference_videos"] = video_values
    if audio_values:
        extra["reference_audios"] = audio_values
    if generate_audio is not None:
        if not isinstance(generate_audio, bool):
            raise ValueError("generate_audio 必须是布尔值")
        extra["generate_audio"] = generate_audio
    if extra:
        payload["extra"] = extra
    return payload
