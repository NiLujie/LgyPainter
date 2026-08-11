# 灵感鸭 (Lingganya) API 绘图工具

基于 Gradio 的 AI 图像生成工具，通过灵感鸭 API 实现文生图、批量 Prompt 生成、参考图变体等功能。

## 功能

- **图片生成** — 单 prompt 生成，支持参考图（URL 或本地上传），可配置模型、尺寸、生成数量
- **批量 Prompt** — 导入多个 prompt（文本 / TXT / CSV / XLSX / JSONL），批量生成并实时预览
- **批量处理** — 指定图片文件夹，对每张图按统一 prompt 生成变体
- **任务管理** — 历史记录查询，手动 task_id 查询

## 快速开始

### 1. 环境准备

```bash
pip install -r requirements.txt
```

### 2. 配置 API Key

```bash
cp .env.example .env
```

编辑 `.env`，填入服务端 API Key 池：

```ini
LINGGANYA_API_KEYS=["sk-key-01","sk-key-02","sk-key-03"]
```

Key 只保存在服务端。每个生成任务从提交、轮询到获取结果都会固定使用
同一个 Key；任务绑定保存在本地 SQLite 中，程序重启后仍可查询。

### 3. 启动

```bash
python app.py
```

浏览器打开 `http://127.0.0.1:9527`。

## 项目结构

```
lingganya_painter/
├── app.py              # Gradio 入口，UI 组装 + 事件绑定
├── config.py           # 配置管理（.env 加载 + 常量）
├── api_client.py       # API 客户端（提交/轮询/获取）
├── uploader.py         # Chevereto 图床上传
├── image_utils.py      # 图片保存/下载 + 文件解析
├── history.py          # JSON 格式历史记录
├── ui_components.py    # Gradio UI 组件构建 + 回调
├── ui_styles.py        # CSS 样式
├── .env.example        # 环境变量模板
└── requirements.txt    # 依赖
```

## Prompt 文件格式

批量 Prompt 功能支持以下格式：

| 格式 | 说明 |
|------|------|
| `.txt` | 每行一个 prompt，UTF-8 编码 |
| `.csv` | 取 `prompt` 列或第一列 |
| `.xlsx` | 同 CSV 逻辑 |
| `.jsonl` | 每行一个 JSON，取 `prompt` 字段 |

## 环境变量

| 变量 | 必填 | 默认值 |
|------|------|--------|
| `LINGGANYA_API_KEYS` | 推荐 | `[]`，JSON 数组或逗号分隔 |
| `LINGGANYA_API_KEY` | 兼容 | 旧版单 Key，会自动加入池 |
| `KEY_MAX_CONCURRENCY` | 否 | `1` |
| `KEY_ACQUIRE_TIMEOUT_SECONDS` | 否 | `30` |
| `KEY_COOLDOWN_SECONDS` | 否 | `60` |
| `TASK_DB_FILE` | 否 | `task_registry.sqlite3` |
| `CHEVERETO_API_KEY` | 否 | - |
| `CHEVERETO_API_URL` | 否 | `https://www.picgo.net/api/1/upload` |
| `LINGGANYA_BASE_URL` | 否 | `https://www.lingganyaapi.com/v1/images` |

## 许可

MIT
