"""视频模型能力表与请求构建器。"""
from __future__ import annotations

from typing import Any
from model_catalog import VIDEO_MODELS, public_video_models


def build_video_payload(
    *, model: str, prompt: str, seconds: int | str, size: str = "",
    resolution: str = "", generate_audio: bool | None = None, fps: int | None = None,
    images: list[str] | None = None, videos: list[str] | None = None,
    audios: list[str] | None = None,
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

    # 统一视频接口以 images / videos / audios 接收参考素材。数据仅在提交阶段
    # 存在，持久层仍保留 asset_id。必须先加入，不能被音频能力的早返回吞掉。
    for field, values in (("images", images), ("videos", videos), ("audios", audios)):
        cleaned = [value for value in (values or []) if isinstance(value, str) and value]
        if cleaned:
            payload[field] = cleaned

    if not capability.get("supports_generate_audio", False):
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
