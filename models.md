# LgyPainter 模型目录

本目录对应 v5.10.1 前端可展示、后端可提交的模型快照，采集自灵感鸭公开 `/api/pricing` 与统一接口文档（2026-11-30）。实际可调用模型仍取决于 API Key 的授权范围。

- 图片统一提交：`POST /v1/images/generations`
- 视频统一提交：`POST /v1/videos`
- 图片基础字段：`model`、`prompt`、`size`；模型支持时另传 `resolution`。
- 视频基础字段：`model`、`prompt`、`seconds`、`size`；模型支持时另传 `resolution`、`fps`。
- 价格原始单位为 🦆。按本版本产品约定 `100 🦆 = ¥1` 仅作前端参考；最终以供应商任务回执 `usage` 为准。

完整、机器可读的参数和价格表位于 [`model_catalog.py`](model_catalog.py)。该文件是前端、请求校验与本目录的单一数据源，包含每个模型的原始 ID、端点类型、计费模式、🦆 原始价格、分辨率价格、时长、尺寸和描述。

## 图片模型（23）

| 模型 ID | 计费（🦆） | 主要参数 |
|---|---:|---|
| `gpt-image-2.5-sunburst` / `gpt-image-2.5` / `gpt-image-2.5-flare` | 2.8 / 次 | `size` |
| `gpt-image-2.5-sunburst-special` / `gpt-image-2-special` / `gpt-image-2.5-flare-special` | 4 / 次 | `size`, `resolution` 1K/2K/4K |
| `nano_banana_2.1` | 12 / 次 | `size`, `resolution` 4K |
| `gpt-image-2.6` / `gpt-image-2.6-sunburst` / `gpt-image-2.6-flare` | 2.8–4 / 张 | `size`, `resolution` 1K/2K/4K |
| `Midjourney-N` | 28 / 次 | `size` 1:1/16:9/9:16 |
| `Midjourney` | 30–38 / 张 | `size` 1:1/16:9/9:16, `resolution` 1K/2K |
| `gpt-image-2.5-flare-adobe` / `gpt-image-2.6-flare-adobe` / `gpt-image-2.6-sunburst-adobe` / `gpt-image-2.5-sunburst-adobe` | 18 / 次 | `size`, `resolution` 1K/2K/4K |
| `gpt-image-2-4k` | 12 / 次 | `size`, `resolution` 4K |
| `nano_banana_2_special` / `nano_banana_pro_special` | 21 / 23 次 | `size`, `resolution` 1K/2K/4K |
| `nano_banana_pro` / `nano_banana_2` | 18–26 / 张 | `size`, `resolution` 1K/2K/4K |
| `Seedream5.5` | 13 / 张 | `size` |
| `gpt-image-2` | 2.8 / 次 | `size`, `resolution` 1K/2K/4K |

## 视频模型（32）

| 类型 | 模型 ID |
|---|---|
| Seedance 系列 | `sd-2.0-mini`, `sd-2.0-vip`, `sd-2.5-30-T`, `SD-2.5-30s`, `sd-2.5-720`, `sd-2.0-g`, `sd-2.0-fz`, `sd-2.5-720-gz`, `sd-2.0-T`, `sd-2.0-fast-g`, `sd-2.0-fast-z`, `sd2.0-720-900`, `sd-2.5-720-s`, `sd-2.0-720`, `sd-2.5-fz`, `sd-2.5-flash-g`, `SD-2.5`, `sd-2.5-g`, `sd-2.0-mini-g`, `sd-2.0-mini-z` |
| MiniMax | `MiniMax-H3-g`, `MiniMax-H3`, `MiniMax-H3-OpenSource` |
| Wan | `wan3.0-video-prime`, `wan3.0-video`, `Wan-3.0-Prime`, `Wan-3.0` |
| 其他 | `gemini_omni_flash`, `Gemini Omni 1.2 Flash`, `grok-imagine-video-1.5-preview`, `muse-video`, `MAGI-2` |

每个视频模型的精确时长、清晰度、每秒/每次/百万 Token 的价格，以及是否允许素材参考，均由 `model_catalog.py` 传递到前端选择器和后端校验器。供应商随时可能调整授权、参数组合和实际扣费，提交失败时请以 API 返回错误为准。
