# LgyPainter

一个给小团队使用的 AI 图片与视频批量生成工作台。把 Prompt 或参考素材交给任务中心，LgyPainter 会在后台把任务稳定地分配给 API Key 池；你可以离开页面，稍后回来查看图片、播放视频、停止未提交项，或只重试失败项。

![LgyPainter 工作台](docs/images/dashboard.png)

![LgyPainter Seedance 视频工作台](docs/images/video-studio.png)

## 它适合什么场景

- 5–6 人的小部门，共用约 10 个灵感鸭 API Key。
- 一次创建几十到 1000 张图片，或让长时间视频任务在后台完成。
- 同时最多两个人或两个批次工作，但单批内部需要较高吞吐。
- 需要看到每一张图的状态，并在局部失败后继续重试。
- Key 只能留在服务端，不能出现在浏览器、请求参数或截图里。

当前容量是有意控制过的：**最多 2 个批次同时运行；图片每批最多 5 路、单批最多 1000 张；视频每批默认 2 路、单批最多 50 个**。图片和视频共用同一个 Key 池，每个生成任务从提交到下载始终绑定同一个 Key。

## 五分钟启动（macOS）

项目目录已经可以保留一个 macOS 虚拟环境；在新的电脑上也可以这样重建：

```bash
cd /path/to/LgyPainter
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

复制配置模板：

```bash
cp .env.example .env
```

打开 `.env`，至少替换 Key 池：

```ini
LINGGANYA_API_KEYS=["真实Key-01","真实Key-02","真实Key-03","真实Key-04","真实Key-05","真实Key-06","真实Key-07","真实Key-08","真实Key-09","真实Key-10"]
```

启动应用：

```bash
source .venv/bin/activate
python app.py
```

浏览器打开 [http://127.0.0.1:9527](http://127.0.0.1:9527)。看到左下角 Key 池状态和“系统就绪”，即可开始使用。

停止服务时，在运行服务的终端按 `Control + C`。正常停止不会继续提交新的图片或视频任务。

> `.env` 已被 `.gitignore` 排除。真实 Key 不应写入 `.env.example`、README、源码或 Git 提交。

## 怎么用

### 1. 快速生成

适合用同一个 Prompt 生成 1–1000 张图片。

1. 打开左侧“快速生成”。
2. 填写 Prompt，选择模型、尺寸和生成数量。
3. 如需参考图，可以粘贴一个或多个在线 URL；多个 URL 用英文逗号分隔。
4. 本地参考图会在后端转换为供应商支持的 data URI，不需要额外配置图床；单文件默认最大 10 MB。
5. 点击“开始生成”。页面会打开任务详情，之后可以关掉详情或切换页面，后台仍会继续工作。

快速生成的“数量”代表同一个 Prompt 被独立提交多少次。每次请求生成 1 张，以便每一张都能单独追踪、失败和重试。

### 2. Prompt 批量

适合海报选题、产品概念、分镜或大量不同描述。

1. 打开“批量创作 → Prompt 批量”。
2. 每行输入一条 Prompt。空行与完全相同的重复行会自动去除。
3. 也可以导入 `.txt`、`.csv`、`.xlsx` 或 `.jsonl` 文件。
4. 设置“每条 Prompt 生成”的张数。右上角会实时显示预计总量。
5. 确认总量不超过 1000，点击“创建批量任务”。

计算方式：`去重后的 Prompt 数量 × 每条生成数量 = 批次总图片数`。

文件格式约定：

| 文件 | 读取规则 |
| --- | --- |
| TXT | 每行一条 Prompt，推荐 UTF-8 编码 |
| CSV | 优先读取名为 `prompt` 的列，否则读取第一列 |
| XLSX | 读取第一个工作表；优先 `prompt` 列，否则第一列 |
| JSONL | 每行一个 JSON 对象，读取 `prompt` 字段 |

### 3. 参考图批量

适合把一组产品图、人物图或草图统一转换为同一种风格。

1. 打开“批量创作 → 参考图批量”。
2. 上传一组本地图片，或每行粘贴一个在线图片 URL。
3. 写一条所有参考图共用的 Prompt，例如“保留主体和构图，转换为温暖的手绘水彩风格”。
4. 设置每张参考图生成几张变体并创建批次。

计算方式：`参考图数量 × 每张生成数量 = 批次总图片数`。本地参考图上传最多 50 张；批次最终总量仍不得超过 1000。

### 4. 视频创作

打开“视频创作”，可以选择单条 Prompt 或 Prompt 批量。系统支持 Sora、Gemini Omni、Veo、Grok，以及 Seedance 2 系列模型。

通用操作：

1. 选择模型；时长、尺寸和参考图上限会自动联动。
2. 输入 Prompt；批量模式下每行一条，重复行自动去除。
3. 可粘贴图片 URL，也可上传本地图片。
4. 设置“每条 Prompt 生成”数量，页面会实时计算视频总数。
5. 创建任务后可以关闭页面，Python 服务仍会继续轮询和下载。

Seedance 2 会额外显示：

- `resolution`：按模型选择 1080p、720p 或 480p。
- 4–15 秒整数时长。
- `frame` / `media` 参考方式。
- 是否随视频生成音频。
- 最多 9 张参考图片、3 个参考视频 URL、3 个参考音频 URL。
- 三类素材合计最多 12 个。

参考视频和音频目前使用 HTTPS URL；不把大型本地媒体编码进 JSON。最终视频由后端携带原 API Key 从受保护 `/content` 接口下载，再保存到 `generated_videos/<batch_id>/`。

### 5. 任务中心

任务中心是日常使用的核心页面：

- 可按状态以及“图片 / 视频”快速筛选。
- 点击一个批次可查看总数、成功数、失败数、已停止数和每个子任务的结果。
- “停止未提交任务”只阻止后续任务进入 API；已经提交的任务会继续完成，避免浪费已产生的调用。
- “重试失败项”只重新排队失败或取消的子任务，已成功图片不会重复生成。
- 图片保存在 `generated_images/<batch_id>/`，视频保存在 `generated_videos/<batch_id>/`。

### 6. 系统状态

系统状态页显示池中 Key 的脱敏 ID、占用、成功/失败统计和冷却状态。真实 Key 从不返回浏览器。

- `可用`：可以立即承接任务。
- `忙碌`：正在承担一个完整的生成生命周期。
- `冷却`：遇到余额/限流类响应，暂时不再分配。
- `禁用`：遇到 401/403，通常意味着 Key 无效，需要修正 `.env` 并重启。

## 系统怎么工作

```mermaid
flowchart LR
    U["部门用户"] --> W["FastAPI Web 工作台"]
    W --> DB[("SQLite 任务库")]
    W --> Q["批次调度器<br/>最多 2 个活跃批次"]
    Q --> B1["图片批次<br/>最多 5 路生成"]
    Q --> B2["视频批次<br/>默认 2 路生成"]
    B1 --> KP["10 Key 池<br/>每 Key 并发 1"]
    B2 --> KP
    KP --> API["灵感鸭生成 API"]
    API --> OUT["本地结果目录"]
    OUT --> W
```

每个子任务会获得一个 Key 租约。从“提交 → 状态轮询 → 获取结果 → 下载图片或视频”的完整生命周期都固定使用同一个 Key；`task_id` 与脱敏后的 `key_id` 会写入 SQLite。供应商的 `image_url` 和 `video_url` 都是受保护内容地址，浏览器不会直接接触 Key。

```mermaid
sequenceDiagram
    participant Worker as 生成 Worker
    participant Pool as Key 池
    participant API as 生成 API
    participant DB as SQLite
    Worker->>Pool: 获取一个可用 Key 租约
    Pool-->>Worker: Key-7（内部持有真实凭据）
    Worker->>API: 用 Key-7 提交任务
    API-->>Worker: task_id
    Worker->>DB: 保存 task_id ↔ 脱敏 key_id
    loop 直到完成
        Worker->>API: 仍用 Key-7 查询状态
    end
    Worker->>API: 仍用 Key-7 获取结果
    Worker->>Pool: 释放租约并记录成功或失败
```

### 为什么图片 5 路、视频 2 路

“1000 张”是队列长度，不是瞬时并发。调度器每个批次只取最多 5 项执行；某项完成后，再补下一项。因此内存、线程和供应商压力始终可控。

当两个批次同时运行时，最多是 `2 × 5 = 10` 个生成任务。如果只有 6 个可用 Key，其余 worker 会等待 Key；它们不会绕开池，也不会让某个 Key 超过 `KEY_MAX_CONCURRENCY=1`。

视频生成时间更长、费用更高，默认每批只运行 2 路。它和图片共用 Key 池，不会额外创建一套凭据或绕过全局容量。

### 失败、限流与重启

- 401/403：Key 会在本次进程中禁用，不再接新任务。
- 402/429：Key 进入冷却，默认 60 秒后再参与调度；API 返回 `Retry-After` 时优先采用它。
- 网络超时：提交阶段不会盲目换 Key 重试，因为请求可能已在供应商侧成功创建，重复提交可能造成重复计费。
- 应用重启：图片等待项会标记为失败供人工检查；已经获得 `task_id` 的视频会使用原 `key_id` 继续查询原任务，不重新提交和重复计费。

## 部门局域网共享

默认只允许本机访问。要让同一局域网的同事使用，修改 `.env`：

```ini
APP_HOST=0.0.0.0
APP_PORT=9527
APP_ACCESS_TOKEN=请换成一段足够长且随机的部门口令
```

重启后，同事访问 `http://你的Mac局域网IP:9527`，页面会要求输入访问口令。

局域网部署注意事项：

- 不要把 9527 端口暴露到公网；该工具定位是受信任内网的小团队应用。
- 使用系统防火墙限制来源网段。
- 访问口令只是轻量保护；如果跨网络使用，应放在带 HTTPS 和正式身份认证的反向代理后面。
- 修改 `.env` 后必须重启进程才会生效。

## 配置参考

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `LINGGANYA_API_KEYS` | `[]` | 推荐使用的 Key 池，JSON 数组或逗号分隔文本 |
| `LINGGANYA_API_KEY` | 空 | 兼容旧版单 Key，会自动去重后加入池 |
| `KEY_MAX_CONCURRENCY` | `1` | 单 Key 同时承载的完整任务数 |
| `KEY_ACQUIRE_TIMEOUT_SECONDS` | `600` | 等待可用 Key 的最长秒数，避免长任务占用时过早失败 |
| `KEY_COOLDOWN_SECONDS` | `60` | 余额/限流 Key 默认冷却时间 |
| `MAX_ACTIVE_BATCHES` | `2` | 活跃批次数，代码层最大 2 |
| `BATCH_GENERATION_CONCURRENCY` | `5` | 每批生成并发，代码层最大 5 |
| `MAX_IMAGES_PER_BATCH` | `1000` | 单批图片数，代码层最大 1000 |
| `VIDEO_GENERATION_CONCURRENCY` | `2` | 单视频批次并发，代码层最大 5 |
| `MAX_VIDEOS_PER_BATCH` | `50` | 单视频批次任务上限 |
| `VIDEO_POLL_INTERVAL_SECONDS` | `30` | 视频任务查询间隔 |
| `VIDEO_POLL_MAX_RETRIES` | `120` | 视频最大查询次数，默认约一小时 |
| `APP_HOST` | `127.0.0.1` | Web 监听地址；局域网使用 `0.0.0.0` |
| `APP_PORT` | `9527` | Web 端口 |
| `APP_ACCESS_TOKEN` | 空 | 可选的部门访问口令 |
| `TASK_DB_FILE` | `task_registry.sqlite3` | Key 绑定与批次任务 SQLite 数据库 |
| `UPLOAD_DIR` | `runtime_uploads` | 本地参考图临时目录 |
| `MAX_REFERENCE_IMAGE_BYTES` | `10485760` | 单张本地参考图最大字节数，默认 10 MB |
| `LINGGANYA_BASE_URL` | 灵感鸭接口 | 供应商 API 基地址 |
| `LINGGANYA_VIDEO_BASE_URL` | `/v1/videos` | 统一视频任务 API 地址 |

## 数据与目录

```text
LgyPainter/
├── app.py                 # FastAPI 路由、上传与 Web 服务入口
├── batch_manager.py       # 2 批次 × 5 worker 调度器
├── batch_store.py         # 批次与子任务 SQLite 持久化
├── generation_service.py  # Key 租约、任务绑定与完整生成生命周期
├── key_pool.py            # 轮换、容量、冷却与禁用
├── task_store.py          # provider task_id 与 key_id 绑定
├── api_client.py          # 灵感鸭 API 请求与轮询
├── video_client.py        # 统一视频提交、查询与受保护下载
├── video_models.py        # Sora/Gemini/Veo/Grok/Seedance 能力和校验
├── image_utils.py         # 图片下载和 Prompt 文件解析
├── static/                # 无构建步骤的响应式前端
├── tests/                 # 后端、调度与 Web API 测试
├── generated_images/      # 最终结果，按 batch_id 分目录（Git 忽略）
├── generated_videos/      # 视频结果，按 batch_id 分目录（Git 忽略）
├── runtime_uploads/       # 临时参考图（Git 忽略）
└── task_registry.sqlite3  # 运行状态数据库（Git 忽略）
```

`task_registry.sqlite3`、两个生成结果目录和 `runtime_uploads/` 都属于本地运行数据。迁移电脑时，如果需要保留历史，请在应用停止后同时备份数据库和结果目录。

## Web API

前端使用同源 JSON API，便于以后替换为 React/Vue 或接入其他内部系统：

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/api/config` | 模型、功能开关和容量上限 |
| GET | `/api/status` | Key 池与调度器状态 |
| GET | `/api/batches` | 批次列表与状态筛选 |
| POST | `/api/batches` | 创建快速/Prompt/参考图批次 |
| POST | `/api/video-batches` | 创建单条或批量视频任务 |
| GET | `/api/batches/{id}` | 批次及子任务详情 |
| POST | `/api/batches/{id}/cancel` | 停止尚未提交的子任务 |
| POST | `/api/batches/{id}/retry` | 重试失败或取消项 |
| POST | `/api/uploads/prompts` | 导入 Prompt 文件 |
| POST | `/api/uploads/references` | 上传本地参考图 |

启用 `APP_ACCESS_TOKEN` 后，除首页和公开配置外，API 请求必须带 `X-Access-Token` 请求头。浏览器会把部门口令保存在当前浏览器的 `localStorage`，不会写入服务端日志。

## 开发与验证

每次修改后建议运行：

```bash
source .venv/bin/activate
python -m py_compile *.py tests/*.py
python -m unittest discover -s tests -v
node --check static/app.js
git diff --check
```

测试不会调用真实生成 API；它会用模拟任务验证 Key 生命周期、图片 5 路与视频 2 路并发、Seedance 参数、受保护视频下载、SQLite 恢复、停止/重试和批次上限。

本地版本管理建议：

```bash
git status
git add app.py batch_manager.py batch_store.py config.py generation_service.py \
  key_pool.py task_store.py api_client.py video_client.py video_models.py image_utils.py \
  static tests README.md .env.example requirements.txt .gitignore
git commit -m "feat: build pooled batch generation workspace"
```

推送前务必执行 `git status --ignored`，确认 `.env`、数据库、结果图与虚拟环境没有进入版本库。

## 常见问题

### 页面显示 Key 池为 0

检查 `.env` 中 `LINGGANYA_API_KEYS` 是否为合法 JSON，字符串必须使用双引号；修改后重启服务。

### 有 10 个 Key，为什么一个批次只同时跑 5 张

这是设计上限。它给第二位使用者或第二个批次保留容量，也降低供应商瞬时压力。两个活跃批次可以合计使用 10 个 Key。

### 任务一直排队或提示等待 Key 超时

查看“系统状态”。可能所有 Key 正忙、冷却或已禁用。确认 Key 有效和余额充足，再重试失败项；不要简单提高 `KEY_MAX_CONCURRENCY`。

### 本地参考图无法使用

确认图片格式为 JPG、PNG、BMP、GIF 或 WEBP，且单文件不超过 `MAX_REFERENCE_IMAGE_BYTES`。本地图片会转换为 data URI；也可以直接使用公网可访问的 HTTPS 图片 URL。

### 为什么参考视频和音频不能直接上传

统一接口文档只明确了图片可使用 Base64。大型视频或音频也不适合塞进 JSON；当前版本使用 HTTPS URL。如需本地媒体上传，应后续接入部门对象存储。

### Seedance 提示 resolution 错误

不同 Seedance 模型支持的分辨率不同，前端会自动联动。`sd-2.0` 系列不能使用 480p，`sd-fast` 系列不能使用 1080p；不要把 `resolution` 放进 `extra`。

### macOS 打开页面出现 502，或请求被代理软件接管

应用会自动把 `127.0.0.1` 与 `localhost` 加入 `NO_PROXY/no_proxy`。如果浏览器仍被 Clash 等代理工具接管，请在代理软件中把这两个主机加入直连规则，然后重启浏览器。

### 关闭浏览器会不会停止任务

不会。任务在 Python 服务进程中运行；只要终端里的 `python app.py` 仍在运行，批次就会继续。关闭终端或让电脑睡眠会中断当前等待，重启后可在任务中心处理失败项。

### 如何彻底停止

在启动服务的终端按 `Control + C`。应用不会提供“强杀供应商任务”的假象：已经提交到供应商的图片或视频仍可能在对方服务上完成。视频的 `task_id` 和原 Key 绑定会保留，重启后可恢复查询。

## 当前边界

这是面向一个小部门的单进程工具，不是多节点任务平台：

- 不建议同时启动多个 `app.py` 进程共享同一数据库。
- 不包含部门账号体系、对象存储、消息队列或跨主机 worker。
- 不主动取消已经提交到供应商的任务，只停止后续提交。
- 系统状态统计随当前 Python 进程重置，但任务与结果会持久化。

这些边界让部署和维护保持简单，也足以覆盖“约 10 个 Key、最多两位同时使用、图片单批 1000 张、视频单批 50 个”的目标规模。
