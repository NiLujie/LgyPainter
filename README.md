# LgyPainter

LgyPainter 是一个基于 FastAPI 的图像与视频生成工作台，用于管理 Prompt、参考素材、批量任务和多个 API Key。服务负责提交任务、轮询状态、下载结果和保存运行记录，浏览器只处理任务配置与结果查看。

![LgyPainter 图片工作台](docs/images/dashboard.png)

![LgyPainter 视频工作台](docs/images/video-studio.png)

## 功能

- API Key 池：轮换使用多个 Key，并记录占用、冷却和禁用状态。
- 图片任务：支持单条 Prompt、Prompt 批量和参考图批量。
- 视频任务：支持 Sora、Gemini Omni、Veo、Grok 和 Seedance 2 系列模型。
- 后台执行：页面关闭后，任务仍由 Python 服务继续处理。
- 任务管理：查看进度、停止未提交项、重试失败项和下载结果。
- 状态持久化：批次、子任务和供应商任务 ID 保存到 SQLite。
- 本地前端：静态 HTML、CSS 和 JavaScript，无需 Node.js 构建步骤。
- 访问保护：可选的访问口令，适用于局域网或反向代理部署。

默认容量上限为 2 个活跃批次、图片每批 5 路并发、视频每批 2 路并发；单批最多创建 1000 张图片或 50 个视频。相关参数可以通过环境变量调低，代码层会限制最大值。

## 工作环境

- Python 3.10 或更高版本
- 一个或多个可用的灵感鸭 API Key
- macOS、Linux 或 Windows

## 快速开始

### 1. 创建虚拟环境

macOS / Linux：

```bash
cd /path/to/LgyPainter
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Windows PowerShell：

```powershell
cd C:\path\to\LgyPainter
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 2. 创建配置

```bash
cp .env.example .env
```

Windows PowerShell：

```powershell
Copy-Item .env.example .env
```

编辑 `.env`，至少填写 Key 池：

```ini
LINGGANYA_API_KEYS=["sk-key-01","sk-key-02","sk-key-03"]
```

Key 数量没有固定要求。只有一个 Key 时也可以运行；配置多个 Key 可以增加可用容量，并在部分 Key 冷却或失效时继续处理任务。

> `.env` 已被 Git 忽略。不要把真实 Key 写入 README、源码、`.env.example` 或 Git 提交。

### 3. 启动

```bash
python app.py
```

浏览器访问 [http://127.0.0.1:9527](http://127.0.0.1:9527)。停止服务时，在终端按 `Control + C`。

## 使用说明

### 图片生成

“快速生成”使用同一个 Prompt 创建一组独立任务。每张图片都可以单独跟踪和重试。

1. 填写 Prompt。
2. 选择模型、画布尺寸和生成数量。
3. 可选：添加在线图片 URL 或上传本地参考图。
4. 提交后在最近任务或任务中心查看进度。

本地参考图会由服务端转换为接口支持的数据格式，默认单文件上限为 10 MB。

### Prompt 批量

“批量创作 → Prompt 批量”支持直接输入多行 Prompt，也可以导入文件：

| 格式 | 读取规则 |
| --- | --- |
| TXT | 每行一条 Prompt，推荐 UTF-8 |
| CSV | 优先读取 `prompt` 列，否则读取第一列 |
| XLSX | 读取第一个工作表；优先读取 `prompt` 列 |
| JSONL | 每行一个对象，读取 `prompt` 字段 |

空行和完全相同的重复项会自动移除。任务总数的计算方式为：

```text
去重后的 Prompt 数量 × 每条生成数量
```

### 参考图批量

“批量创作 → 参考图批量”可以对一组图片应用同一条 Prompt。参考图可以来自本地文件或 HTTPS URL。

```text
参考图数量 × 每张生成数量
```

本地参考图单次最多上传 50 张，最终任务数量仍受单批上限限制。

### 视频生成

“视频创作”支持单条 Prompt 和 Prompt 批量。模型切换后，页面会根据模型能力更新时长、画面尺寸、分辨率和参考图数量。

Seedance 2 系列还支持：

- `resolution` 分辨率选择；
- `frame` 和 `media` 参考方式；
- 可选的音频生成；
- 最多 9 张参考图片；
- 最多 3 个参考视频 URL 和 3 个参考音频 URL；
- 三类参考素材合计最多 12 个。

参考视频和音频目前使用 HTTPS URL。视频完成后由服务端携带原任务使用的 Key 下载，并保存到 `generated_videos/<batch_id>/`。

### 任务中心

任务中心统一展示图片和视频批次，支持：

- 按媒介类型和状态筛选；
- 查看批次与子任务进度；
- 停止尚未提交到供应商的任务；
- 只重试失败或已取消的子任务；
- 查看图片或播放、下载视频。

停止批次不会撤销已经提交给供应商的任务，避免对已产生的请求状态作出错误判断。

### 系统状态

系统状态页显示 Key 的脱敏标识和当前状态。真实 Key 不会返回浏览器。

| 状态 | 含义 |
| --- | --- |
| 可用 | 可以接收任务 |
| 忙碌 | 正在处理一个完整任务生命周期 |
| 冷却 | 遇到余额或限流响应，暂时停止分配 |
| 禁用 | 遇到 401/403，通常需要检查 Key 配置 |

## 调度方式

```mermaid
flowchart LR
    U["浏览器"] --> W["FastAPI 服务"]
    W --> DB[("SQLite")]
    W --> Q["批次调度器"]
    Q --> BI["图片任务"]
    Q --> BV["视频任务"]
    BI --> KP["API Key 池"]
    BV --> KP
    KP --> API["生成 API"]
    API --> OUT["本地结果目录"]
    OUT --> W
```

每个子任务会申请一个 Key 租约。从提交、状态查询、获取结果到下载文件，整个生命周期固定使用同一个 Key。供应商返回的 `task_id` 与脱敏后的 `key_id` 会写入 SQLite，便于服务重启后恢复视频查询。

“1000 张”表示队列长度，不表示同时发送 1000 个请求。调度器只执行配置数量的 worker；某项完成后再从队列中取下一项。Key 数量少于 worker 数量时，worker 会等待可用 Key。

### 错误处理

- `401/403`：当前进程中禁用对应 Key。
- `402/429`：对应 Key 进入冷却，默认 60 秒；存在 `Retry-After` 时优先采用接口返回值。
- 网络超时：提交阶段不会自动换 Key 重复提交，以降低重复任务和重复计费风险。
- 服务重启：已经保存 `task_id` 的视频任务会继续使用原 `key_id` 查询，不会重新提交。

## 配置

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `LINGGANYA_API_KEYS` | `[]` | Key 池，支持 JSON 数组或逗号分隔文本 |
| `LINGGANYA_API_KEY` | 空 | 兼容单 Key 配置 |
| `KEY_MAX_CONCURRENCY` | `1` | 单 Key 同时处理的任务数 |
| `KEY_ACQUIRE_TIMEOUT_SECONDS` | `600` | 等待可用 Key 的最长时间 |
| `KEY_COOLDOWN_SECONDS` | `60` | 限流或余额响应后的默认冷却时间 |
| `MAX_ACTIVE_BATCHES` | `2` | 同时运行的批次数，最大 2 |
| `BATCH_GENERATION_CONCURRENCY` | `5` | 每个图片批次的并发数，最大 5 |
| `MAX_IMAGES_PER_BATCH` | `1000` | 单个图片批次的任务上限 |
| `VIDEO_GENERATION_CONCURRENCY` | `2` | 每个视频批次的并发数，最大 5 |
| `MAX_VIDEOS_PER_BATCH` | `50` | 单个视频批次的任务上限 |
| `VIDEO_POLL_INTERVAL_SECONDS` | `30` | 视频状态查询间隔 |
| `VIDEO_POLL_MAX_RETRIES` | `120` | 视频状态最大查询次数 |
| `APP_HOST` | `127.0.0.1` | Web 服务监听地址 |
| `APP_PORT` | `9527` | Web 服务端口 |
| `APP_ACCESS_TOKEN` | 空 | 可选的页面与 API 访问口令 |
| `TASK_DB_FILE` | `task_registry.sqlite3` | SQLite 数据库路径 |
| `UPLOAD_DIR` | `runtime_uploads` | 临时上传目录 |
| `MAX_REFERENCE_IMAGE_BYTES` | `10485760` | 单张参考图的字节上限 |
| `LINGGANYA_BASE_URL` | 灵感鸭图片接口 | 图片 API 地址 |
| `LINGGANYA_VIDEO_BASE_URL` | 灵感鸭视频接口 | 视频 API 地址 |

完整模板见 [.env.example](.env.example)。

## 网络访问

默认配置只监听本机。需要从其他设备访问时：

```ini
APP_HOST=0.0.0.0
APP_PORT=9527
APP_ACCESS_TOKEN=replace-with-a-long-random-password
```

修改配置后需要重启服务。内置访问口令只提供基础保护；跨网络部署时，建议使用防火墙限制来源，并通过带 HTTPS 和身份认证的反向代理提供访问。

## 数据目录

```text
LgyPainter/
├── app.py                 # Web 服务与 API 路由
├── batch_manager.py       # 批次调度
├── batch_store.py         # 批次与子任务持久化
├── generation_service.py  # 图片任务生命周期
├── video_client.py        # 视频提交、查询与下载
├── video_models.py        # 视频模型能力与参数校验
├── key_pool.py            # Key 轮换、冷却与禁用
├── static/                # 前端资源
├── tests/                 # 自动化测试
├── generated_images/      # 图片结果，Git 忽略
├── generated_videos/      # 视频结果，Git 忽略
├── runtime_uploads/       # 临时参考图，Git 忽略
└── task_registry.sqlite3  # 任务数据库，Git 忽略
```

迁移或备份时，应先停止服务，再复制数据库和结果目录。

## Web API

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| `GET` | `/api/config` | 模型、功能和容量配置 |
| `GET` | `/api/status` | Key 池与调度状态 |
| `GET` | `/api/batches` | 批次列表与筛选 |
| `POST` | `/api/batches` | 创建图片批次 |
| `POST` | `/api/video-batches` | 创建视频批次 |
| `GET` | `/api/batches/{id}` | 批次与子任务详情 |
| `POST` | `/api/batches/{id}/cancel` | 停止未提交项 |
| `POST` | `/api/batches/{id}/retry` | 重试失败或取消项 |
| `POST` | `/api/uploads/prompts` | 导入 Prompt 文件 |
| `POST` | `/api/uploads/references` | 上传本地参考图 |

启用 `APP_ACCESS_TOKEN` 后，受保护的 API 请求需要携带 `X-Access-Token` 请求头。

## 开发与测试

```bash
source .venv/bin/activate
python -m py_compile *.py tests/*.py
python -m unittest discover -s tests -v
node --check static/app.js
git diff --check
```

自动化测试使用模拟接口，不会发起真实生成任务。覆盖范围包括 Key 生命周期、并发上限、批次停止与重试、SQLite 恢复、Seedance 参数和受保护的视频下载。

## 常见问题

### Key 池显示为 0

检查 `.env` 中的 `LINGGANYA_API_KEYS`。JSON 数组中的字符串必须使用双引号；修改后重启服务。

### 任务长时间排队

在系统状态页检查 Key 是否全部忙碌、冷却或禁用。也可以调整 Key 获取超时，但不建议在不了解供应商限制的情况下提高单 Key 并发。

### 本地参考图无法使用

确认文件格式受支持且没有超过 `MAX_REFERENCE_IMAGE_BYTES`。也可以改用公网可访问的 HTTPS 图片 URL。

### Seedance 报告分辨率错误

不同模型支持的分辨率不同。页面会根据模型更新可选项；`resolution` 必须位于请求顶层，不能放入 `extra`。

### 本地地址被代理软件接管

应用会把 `127.0.0.1` 和 `localhost` 加入 `NO_PROXY/no_proxy`。如果浏览器仍无法连接，请在代理软件中添加本地直连规则并重启浏览器。

### 关闭页面是否会停止任务

不会。任务运行在 Python 进程中。关闭终端、停止进程或让电脑休眠可能中断尚未完成的处理。

## 限制

- 当前实现面向单进程部署，不应让多个进程共享同一个 SQLite 文件。
- 结果文件保存在本地，不包含对象存储同步。
- 访问口令不是完整的用户与权限系统。
- 只能停止尚未提交的任务，不能撤销供应商已经接收的请求。
- Key 的实时统计随 Python 进程重置，批次、子任务和结果会保留。
