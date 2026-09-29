# LgyPainter 模型目录

本目录仅包含当前前端展示且服务端允许调用的模型。价格按灵感鸭价格页的 `100 积分 = ¥1` 换算。

## 图片生成模型

| 模型 ID | 定价 | 当前可选尺寸 | 请求限制 |
|---|---:|---|---|
| `gpt-image-2` | ¥0.028 / 次 | `1024x1024` | 110 RPM · 1.8K RPD |
| `gpt-image-2-special` | ¥0.04 / 次 | `1024x1024` | 80 RPM · 1.4K RPD |
| `gpt-image-2.5` | ¥0.028 / 次 | `1024x1024` | 110 RPM · 1.8K RPD |

三者均使用 OpenAI Images API：`prompt` 必填；`quality` 默认 `standard`；`style` 默认 `vivid`；`n` 为 1–10；`response_format` 默认 `url`。

## 视频生成模型

| 模型 ID | 前端名称 | 定价 | 时长 | 分辨率 / 参数 | 请求限制 |
|---|---|---|---|---|---|
| `gemini_omni_flash` | Gemini Omni Flash | ¥0.10 / 秒 | 10 秒 | `16:9` | 370 RPM · 148K TPM · 7.4K RPD |
| `KlingO3` | Kling O3 | ¥3.00 / 次 | 3–15 秒 | `16:9`；8–60 fps | 50 RPM · 900 RPD |
| `MiniMax-H3` | MiniMax H3 | 480p ¥0.16 · 720p / 768p ¥0.25 · 1080p ¥0.32 · 2K ¥0.42 / 秒 | 5–15 秒 | `16:9`；480p / 720p / 768p / 1080p / 2K | 830 RPM · 330K TPM · 17K RPD |
| `sd-2.0-g` | Seedance 2.0 G | 按 Token 计费；720p 图生视频约 ¥0.78 / 秒 | 1–60 秒 | `16:9`；480p / 720p / 1080p / 4K | 960 RPM · 384K TPM · 19K RPD |
| `sd-2.0-vip` | Seedance 2.0 VIP | 720p ¥0.52 · 1080p ¥1.20 / 秒 | 5–15 秒 | `16:9`；720p / 1080p | 650 RPM · 260K TPM · 13K RPD |
| `SD-2.5` | Seedance 2.5 | 480p ¥0.65 · 720p ¥0.95 · 1080p ¥1.88 / 秒 | 10 秒 | `16:9`；480p / 720p / 1080p | 710 RPM · 284K TPM · 14K RPD |

视频任务统一使用 `POST /v1/videos` 提交、`GET /v1/videos/{task_id}` 查询、`GET /v1/videos/{task_id}/content` 获取成品。模型价格仅用于前端参考展示，不参与本地计费。
