# LgyPainter

LgyPainter 是一个基于 FastAPI 的文生图与文生视频工作台，用于管理 Prompt、批量任务和多个 API Key。服务负责提交任务、轮询状态、下载结果和保存运行记录，浏览器只处理任务配置与结果查看。

![LgyPainter 图片工作台](docs/images/dashboard.png)

![LgyPainter 视频工作台](docs/images/video-studio.png)

## 功能

- API Key 池：轮换使用多个 Key，并记录占用、冷却和禁用状态。
- 图片任务：支持单条 Prompt 和 Prompt 批量。
- 模型目录：图片与视频模型统一由能力表管理，创作页会显示当前模型的参考价格与可用参数。
- 视频任务：使用统一异步视频接口，支持 Sora、Gemini Omni、Veo、Grok、Seedance 2、Kling、MiniMax 和 SD 模型。
- 后台执行：页面关闭后，任务仍由 Python 服务继续处理。
- 任务管理：查看进度、停止未提交项、重试失败项和下载结果。
- 状态持久化：批次、子任务和供应商任务 ID 保存到 SQLite。
- 本地前端：静态 HTML、CSS 和 JavaScript，无需 Node.js 构建步骤。
- 访问保护：可选的访问口令，适用于局域网或反向代理部署。

默认最多 5 个活跃批次共享 Key 池；单个批次可使用全部实时可用 Key 容量，多个批次则自动尽量均分，第 6 个批次排队。单批最多创建 1000 张图片或 50 个视频。相关参数可以通过环境变量调低。

## 版本变更记录

版本号采用 `主版本号.次版本号.修订号`：不兼容调整递增主版本号，向后兼容的新功能递增次版本号，问题修复和小幅优化递增修订号。

### v5.6.0（2026-08-28）

版本变化：`v5.5.0 → v5.6.0`

- 新增统一模型目录 [`models.md`](models.md)，集中记录图片与视频模型 ID、价格、调用方式和参数。
- 图片创作新增 `nano_banana_2` 与 `nano_banana_pro`；模型选择后展示参考价格。
- 视频创作新增 Kling、MiniMax 和 SD 系列模型能力配置，继续复用统一的异步视频提交、查询与下载链路。
- 视频模型可按能力配置显示分辨率和帧率；任务重提同样支持这些参数。
- 图片和视频模型均在创作页显示参考价格，价格只用于展示，不参与本地计费。

### v5.5.0（2026-08-26）

版本变化：`v5.4.0 → v5.5.0`

- 将调度容量改为实时共享 Key 池：只有一个批次时可使用全部可用 Key 容量；最多 5 个活跃批次按可用容量尽量均分，第 6 个批次排队。
- 新增可选的 `GLOBAL_GENERATION_CONCURRENCY` 安全上限；值为 `0` 时自动采用实时可用 Key 容量。
- Key 被禁用或冷却时，全局可用并发会自动收缩；恢复后自动重新分配。
- 提交失败不再立即连续扫描全部 Key：最多尝试 3 个不同 Key，采用指数退避、随机错峰与全局最小重试间隔；`429` 优先遵守服务端的 `Retry-After`。

### v5.4.0（2026-08-25）

版本变化：`v5.3.0 → v5.4.0`

- 创建图片或视频任务成功后，创作表单自动恢复为初始状态，便于连续填写下一组 Prompt。
- 用户填写的任务名称现在直接作为结果目录的最后一级名称；若同级已有同名目录，自动使用 `任务名称 (2)` 等自然序号，避免覆盖旧结果。
- 图片与视频创作页均可填写自定义绝对输出路径。桌面版提供系统文件夹选择器；浏览器版支持直接输入运行服务所在设备的绝对路径。
- 任务详情中的预览、下载、打开结果目录和清理逻辑均兼容自定义输出位置；应用只删除带有本批次标记的任务子目录。
- 任务中心和顶部刷新操作增加进行中状态与完成提示，避免点击后缺少反馈。

### v5.3.0（2026-08-20）

版本变化：`v5.2.0 → v5.3.0`

- 图片与视频创作统一使用每行一条的 Prompt 输入方式；填写一行即可完成单条生成，同时保留 TXT、CSV、XLSX、JSONL 导入。
- 用户填写任务名称时，图片和视频结果会保存至以任务名称命名、并附短任务 ID 的输出目录；未命名任务仍使用任务 ID。
- 任务详情新增结果大图/视频预览和单项 Prompt 复制，方便查看成品与复用有效提示词。
- 任务详情支持以新模型、尺寸或视频参数重新提交失败/已停止项；新任务保留来源任务关联，不修改原任务历史。
- Windows 本机服务支持从任务详情直接打开受应用管理的结果目录，并可复制输出路径。

### v5.2.0（2026-08-18）

版本变化：`v5.1.1 → v5.2.0`

- 新增任务中心的服务端分页：任务列表默认每页显示 10 个任务，并可切换至每页 20 或 50 个；批次详情中的结果默认每页显示 24 项。
- 将“部分失败”调整为低饱和琥珀色，“生成失败”保持红色，便于区分仍有可用结果和完全失败的任务。
- 已结束超过 90 天的任务默认归档隐藏，可主动显示；运行中和排队任务始终保留在列表中。
- 已结束任务可在详情中主动删除，删除操作同时移除任务记录和该任务的本地生成结果；运行中任务不允许删除。
- 新增使用统计页面，展示任务量、请求生成量、成功率、带横纵坐标的平滑创建与完成趋势、媒介分布和常用模型。统计直接聚合 SQLite 既有字段，不增加额外埋点。
- 创建图片或视频任务后保留在当前创作页面，方便连续提交；任务中心会在用户主动进入时刷新。
- 已将模拟的图片、视频、成功、失败、部分失败、已停止和历史归档任务写入默认 SQLite 数据库，方便首次体验任务中心与统计页面。

### v5.1.1（2026-08-14）

版本变化：`v5.1.0 → v5.1.1`

- 将主导航图标更新为兼容主流桌面和移动系统的基础 Unicode Emoji。
- 图片创作、视频创作、任务中心和系统状态分别使用 `📷`、`🎬`、`📋`、`💻`。
- 增加 Apple、Windows、Android 和 Linux 常见 Emoji 字体回退。

### v5.1.0（2026-08-14）

版本变化：`v5.0.0 → v5.1.0`

- 将图片的单条生成与 Prompt 批量整合到同一个“图片创作”页面。
- 统一图片与视频创作页面的 Prompt 输入区、模式切换和参数区布局。
- 视频批量模式新增 TXT、CSV、XLSX、JSONL Prompt 文件导入。
- 图片和视频批量导入共用相同的解析、去空及去重规则。

### v5.0.0（2026-08-13）

版本变化：`v4.0.0 → v5.0.0`

- 将产品能力收敛为纯文生图与纯文生视频。
- 移除参考图片上传、在线图片 URL、参考视频、参考音频及相关请求字段。
- 移除本地图床转换链路和不再需要的图片处理依赖。
- 从视频列表移除必须依赖参考素材的模型。
- 为旧任务增加兼容处理：已提交的视频可以继续查询和下载，未提交的参考素材任务不再执行。
- Seedance 2 时长范围校正为 5–15 秒。

### v4.0.0（2026-08-11）

版本变化：`v3.0.0 → v4.0.0`

- 集成统一视频生成 API，加入提交、状态查询和成品下载流程。
- 新增视频模型能力表以及 Sora、Gemini Omni、Veo、Grok、Seedance 2 参数校验。
- 新增视频创作页面、视频批次调度、结果播放与下载。
- 视频任务保存供应商 `task_id` 与原 Key 绑定，服务重启后可以继续查询。

### v3.0.0（2026-08-11）

Git 历史中的首个明确版本基线：

- 建立多 API Key 池，支持轮换、占用、冷却和禁用状态。
- 建立图片批次队列、并发控制、SQLite 持久化和任务恢复。
- 提供任务停止、失败项重试、系统状态和访问口令能力。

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

## Windows 桌面版（Beta，封装准备中）

桌面版保留现有工作台界面，但会在独立窗口中运行，不要求用户手动打开浏览器。当前开发版本号为 `desktop-v1.3.0-beta.1`，目标为 Windows 11 x64、当前用户安装；正式安装包将在桌面版验证后提供。

桌面程序与 Windows 快捷方式使用 [logo-goose-desktop.ico](static/logo-goose-desktop.ico)；同名 PNG 是基于现有 `logo-goose.png` 制作的透明圆角版本，图案内容保持一致。

从源码体验桌面运行时：

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-desktop.txt
python desktop_launcher.py
```

首次启动会打开一个简洁的配置窗口。每行填入一个 API Key（最多 10 个）并保存后，应用才会启动。配置与运行数据独立保存在：

```text
%LOCALAPPDATA%\LgyPainter\
├── config.yaml             # API Key 与并发配置
└── task_registry.sqlite3   # 任务记录

%USERPROFILE%\Documents\LgyPainter\
├── 图片\                    # 默认图片结果
└── 视频\                    # 默认视频结果
```

`config.yaml` 以明文保存 API Key，仅适合受信任的当前 Windows 用户环境；请勿把该文件分享或提交至 Git。将来使用安装包时仍会沿用这个数据目录，因此更新程序不会覆盖已有 Key、任务记录和结果文件。

需要调整 Key 时，可再次运行：

```powershell
python desktop_launcher.py --configure
```

### 构建 Windows 安装程序

Windows 安装包必须在 Windows 上构建，不能由 macOS 交叉生成。请在一台 Windows 11 x64 机器上完成以下一次性准备：

1. 安装 64 位 Python 3.10 或更高版本，并勾选加入 `PATH`。
2. 安装 [Inno Setup 6](https://jrsoftware.org/isinfo.php)。
3. 将本项目完整复制到 Windows 本地磁盘后，在项目根目录打开 PowerShell，执行：

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\build_windows.ps1
```

脚本会创建隔离的构建虚拟环境、安装依赖、运行自动化测试、用 PyInstaller 生成桌面程序，再用 Inno Setup 生成当前用户安装包。最终文件固定在：

```text
release\windows\LgyPainter-Desktop-Setup-desktop-v1.3.0-beta.1.exe
```

安装程序不会要求管理员权限，程序安装到 `%LOCALAPPDATA%\Programs\LgyPainter`；Key 与任务记录保留在 `%LOCALAPPDATA%\LgyPainter`，默认生成结果保留在 `%USERPROFILE%\Documents\LgyPainter`。卸载程序不会删除这些数据。

## 使用说明

### 图片创作

“图片创作”将单条生成和批量生成放在同一页，通过“单条 Prompt / Prompt 批量”切换。每张图片都可以单独跟踪和重试。

1. 填写 Prompt。
2. 选择模型、画布尺寸和生成数量。
3. 提交后在任务中心查看进度。

#### Prompt 批量

批量模式支持直接输入多行 Prompt，也可以导入文件：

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

### 视频生成

“视频创作”支持单条 Prompt 和 Prompt 批量，布局与图片创作保持一致。批量模式可以直接输入多行，也可以导入 TXT、CSV、XLSX 或 JSONL 文件。模型切换后，页面会根据模型能力更新时长、画面尺寸和分辨率。依赖首帧、尾帧或其他参考素材的模型不会出现在列表中。

Seedance 2 系列还支持：

- `resolution` 分辨率选择；
- 可选的音频生成。

视频完成后由服务端携带原任务使用的 Key 下载，并保存到 `generated_videos/<batch_id>/`。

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
| `MAX_ACTIVE_BATCHES` | `5` | 同时参与 Key 池分配的批次数，最大 5 |
| `GLOBAL_GENERATION_CONCURRENCY` | `0` | `0` 为自动采用 Key 池实时容量；正整数为额外安全上限 |
| `SUBMISSION_RETRY_MAX_ATTEMPTS` | `3` | 单项提交最多尝试不同 Key 的总次数 |
| `SUBMISSION_RETRY_BASE_DELAY_SECONDS` | `2` | 换 Key 重试的初始退避秒数，后续指数增长 |
| `SUBMISSION_RETRY_MIN_SPACING_SECONDS` | `1` | 所有换 Key 重试之间的最小全局间隔秒数 |
| `MAX_IMAGES_PER_BATCH` | `1000` | 单个图片批次的任务上限 |
| `MAX_VIDEOS_PER_BATCH` | `50` | 单个视频批次的任务上限 |
| `VIDEO_POLL_INTERVAL_SECONDS` | `30` | 视频状态查询间隔 |
| `VIDEO_POLL_MAX_RETRIES` | `120` | 视频状态最大查询次数 |
| `APP_HOST` | `127.0.0.1` | Web 服务监听地址 |
| `APP_PORT` | `9527` | Web 服务端口 |
| `APP_ACCESS_TOKEN` | 空 | 可选的页面与 API 访问口令 |
| `TASK_DB_FILE` | `task_registry.sqlite3` | SQLite 数据库路径 |
| `UPLOAD_DIR` | `runtime_uploads` | Prompt 文件的临时目录 |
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
├── runtime_uploads/       # Prompt 文件临时目录，Git 忽略
└── task_registry.sqlite3  # 任务数据库，Git 忽略
```

迁移或备份时，应先停止服务，再复制数据库和结果目录。

## Web API

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| `GET` | `/api/config` | 模型、功能和容量配置 |
| `GET` | `/api/status` | Key 池与调度状态 |
| `GET` | `/api/batches` | 批次列表与筛选 |
| `GET` | `/api/statistics` | 使用统计（可指定 `days`） |
| `POST` | `/api/batches` | 创建图片批次 |
| `POST` | `/api/video-batches` | 创建视频批次 |
| `GET` | `/api/batches/{id}` | 批次与子任务详情 |
| `DELETE` | `/api/batches/{id}` | 删除已结束任务及本地结果 |
| `POST` | `/api/batches/{id}/cancel` | 停止未提交项 |
| `POST` | `/api/batches/{id}/retry` | 重试失败或取消项 |
| `POST` | `/api/uploads/prompts` | 导入 Prompt 文件 |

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
- 升级前创建且尚未完成的参考素材任务会被标记为失败；请使用纯文本 Prompt 重新创建。
