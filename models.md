# LgyPainter 模型目录

Base URL：`http://www.lingganyaapi.com/v1`  
身份验证：`Authorization: Bearer <API_KEY>`

## 图片生成模型

| 模型 ID | 类型 | 定价 | 默认尺寸 | 调用方式 |
|---|---|---|---|---|
| `gpt-image-2` | 图片生成 | ¥0.04 / 次 | `1024x1024` | `images.generate` |
| `gpt-image-2-4k` | 图片生成 | ¥0.14 / 次 | `1024x1024` | `images.generate` |
| `gpt-image-2-special` | 图片生成 | ¥0.80 / 次 | `1024x1024` | `images.generate` |
| `nano_banana_2` | 图片生成 | 1K ¥0.18 · 2K ¥0.26 · 4K ¥0.26 / 次 | `1024x1024` | `images.generate` |
| `nano_banana_pro` | 图片生成 | 1K ¥0.18 · 2K ¥0.26 · 4K ¥0.26 / 次 | `1024x1024` | `images.generate` |

### 调用示例

```python
from openai import OpenAI

client = OpenAI(
    base_url="http://www.lingganyaapi.com/v1",
    api_key="<YOUR_API_KEY>",
)

response = client.images.generate(
    model="gpt-image-2",
    prompt="A serene koi pond at sunset, ukiyo-e style.",
    size="1024x1024",
    n=1,
)

print(response.data[0].url)
```

### 支持的参数

| 参数 | 类型 | 默认值 / 范围 | 说明 |
|---|---|---|---|
| `prompt` | string | 必填 | 图像文字描述 |
| `size` | enum | 默认 `1024x1024` | 输出图像尺寸 |
| `quality` | enum | `standard` | 生成质量预设 |
| `style` | enum | `vivid` | 画风 |
| `n` | integer | GPT Image：1–10；Nano Banana：≥1 | 生成图片数量 |
| `response_format` | enum | `url` | 图片结果返回方式 |

## 视频生成模型

| 模型 ID | 类型 | 定价 | 时长 | 尺寸 / 分辨率 | 帧率 |
|---|---|---|---|---|---|
| `gemini_omni_flash` | 视频生成 | ¥0.11 / 秒 | 10 秒 | `16:9` / `9:16` | — |
| `veo_3_1_fast` | 视频生成 | ¥0.50 / 次 | 8 秒 | `16:9` / `9:16` | 8–60 fps |
| `KlingO3` | 视频生成 | ¥3.00 / 次 | 1–60 秒 | `16:9` | 8–60 fps |
| `MiniMax-H3` | 视频生成 | 480p ¥0.16 · 720p ¥0.25 · 1080p ¥0.32 · 2K ¥0.42 / 秒 | 10 秒 | `16:9`；480p / 720p / 1080p / 2K | — |
| `SD-2.0-15s` | 视频生成 | 720p ¥3.30 / 秒 | 15 秒 | `16:9`；720p | — |
| `sd-2.0-mini` | 视频生成 | 待补充 | 10 秒 | `16:9` | — |
| `SD-2.5` | 视频生成 | 480p ¥0.74 · 720p ¥1.15 / 秒 | 10 秒 | `16:9`；480p / 720p | — |
| `sora-2` | 视频生成 | 待补充 | 4 / 8 / 12 秒 | `16:9` / `9:16` | — |
| `sora-2-pro` | 视频生成 | 待补充 | 12 秒 | `16:9` / `9:16` | — |
| `sora-2-vip` | 视频生成 | 待补充 | 12 秒 | `16:9` / `9:16` | — |
| `gemini-omni-flash-special` | 视频生成 | 待补充 | 10 秒 | `16:9` / `9:16` | — |
| `veo_3_1_fast_hd` | 视频生成 | 待补充 | 8 秒 | `16:9` / `9:16` | — |
| `grok-image-video-special` | 视频生成 | 待补充 | 10 / 15 秒 | `16:9` / `9:16` / `1:1` | — |
| `sd-2.0-special` | 视频生成 | 待补充 | 5–15 秒 | 16:9 / 9:16 / 1:1；1080p / 720p | — |
| `sd-2.0-T` | 视频生成 | 待补充 | 5–15 秒 | 16:9 / 9:16 / 1:1；720p | — |
| `sd-2.0-vip` | 视频生成 | 待补充 | 5–15 秒 | 16:9 / 9:16 / 1:1；1080p / 720p | — |
| `sd-fast-special` | 视频生成 | 待补充 | 5–15 秒 | 16:9 / 9:16 / 1:1；720p / 480p | — |
| `sd-fast-T` | 视频生成 | 待补充 | 5–15 秒 | 16:9 / 9:16 / 1:1；720p | — |
| `sd-fast-vip` | 视频生成 | 待补充 | 5–15 秒 | 16:9 / 9:16 / 1:1；720p | — |

### 调用示例

```python
import requests

response = requests.post(
    "http://www.lingganyaapi.com/v1/videos",
    headers={
        "Authorization": "Bearer <YOUR_API_KEY>",
        "Content-Type": "application/json",
    },
    json={
        "model": "KlingO3",
        "prompt": "电影感海边日出镜头，画面平稳推进",
        "seconds": 10,
        "size": "16:9",
        "fps": 24,
    },
)
```

### 支持的参数

| 参数 | 类型 | 默认值 / 范围 | 说明 |
|---|---|---|---|
| `model` | string | 必填 | 视频模型 ID |
| `prompt` | string | 必填 | 视频文字描述 |
| `seconds` | integer | 按模型能力限制 | 视频时长，单位秒 |
| `size` | enum | 按模型能力限制 | 输出画面尺寸 / 宽高比 |
| `resolution` | enum | 部分模型支持 | 输出分辨率 |
| `fps` | integer | 部分模型支持 | 输出帧率 |
| `extra.generate_audio` | boolean | Seedance 2 支持 | 是否生成音频 |
