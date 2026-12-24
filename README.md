# LgyPainter 灵感鸭工作台

在本地批量创建图片和视频任务、管理参考素材，并使用创作助手整理提示词。

## 开始使用

需要 Python 3.10 或更高版本以及可用的灵感鸭 API Key。

Windows PowerShell：

```powershell
cd C:\path\to\LgyPainter
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

macOS / Linux：

```bash
cd /path/to/LgyPainter
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
```

打开 `.env`，填入自己的 Key：

```ini
LINGGANYA_API_KEYS=["sk-你的Key"]
```

不要分享 Key 或将其提交到公开仓库。运行 `python app.py`，在浏览器访问 [http://127.0.0.1:9527](http://127.0.0.1:9527)。不要直接打开 `static/index.html`。停止服务时在终端按 Ctrl+C。

## 创建任务

1. 打开“图片创作”或“视频创作”，填写任务名称。
2. 每行输入一条 Prompt；普通文本中重复行会去重。也可以导入 Prompt 文件。
3. 选择模型、尺寸及时长等参数，设置每条 Prompt 的生成数量。
4. 如需参考素材，先在素材库导入，再在创作页选择素材。
5. 选择输出位置或保留默认位置，核对数量及参考价格后提交。
6. 在“任务中心”查看进度、结果和失败原因。

生成请求可能产生费用，实际价格以供应商为准。关闭浏览器不会停止后台任务，但关闭后台服务或电脑后无法继续执行。停止任务不保证撤销已提交给供应商的请求。

## 素材库和参考图片

打开“素材库”，点击“选择文件导入”，选择 PNG、JPG、WebP 图片或 MP4、MOV、WebM、M4V 视频。回到创作页，点击“选择素材”，勾选后应用。每个批次的所有 Prompt 共用所选素材；每个参考文件目前最多 20 MB，模型可能有额外限制。

参考输入接口尚未逐模型实测，请先用少量任务验证；部分模型可能不接受当前传输方式。

## 批量 Prompt 与 ZIP

支持 TXT、CSV、XLSX、JSONL 和 ZIP。TXT 每行一条；CSV / XLSX 优先读取 `prompt` 列；JSONL 每行一个对象，例如：

TXT 示例（UTF-8，保存为 `prompts.txt`）：

```text
窗边的猫
花园中的猫
```

CSV 示例（保存为 UTF-8 的 `prompts.csv`；XLSX 的第一个工作表同样以 `prompt` 作为首行列名）：

```csv
prompt
窗边的猫
花园中的猫
```

JSONL 示例（UTF-8，每行一个对象）：

```jsonl
{"prompt":"参考图片中的猫坐在窗边"}
{"prompt":"参考图片中的猫在花园散步"}
```

制作 ZIP：将每行一条 Prompt 写入 UTF-8 编码的 `prompts.txt`，在 Windows 中右键文件并选择压缩为 ZIP（或“发送到 → 压缩(zipped)文件夹”）；macOS 中右键选择“压缩”。然后在创作页选择“导入 Prompt 文件”。

ZIP 支持 `jobs.jsonl`、`prompts.jsonl`、`prompts.txt`、`prompts.csv` 和 `prompts.xlsx`；多个清单时优先读取 `jobs.jsonl`。最多 2000 个文件，解压后总大小不超过 50 MB。

**提示词和图片可以装进同一个 ZIP，不需要预先计算素材 ID。** 把 `jobs.jsonl` 和 `pics/` 文件夹一起压缩，路径相对于清单，使用正斜杠。示例：

```jsonl
{"prompt":"第一张作主体，第二张作背景","images":["pics/a.png","pics/b.jpg"]}
{"prompt":"同一主体的近景","images":["pics/a.png"]}
```

在图片或视频创作页导入 ZIP，系统将清单引用的图片按内容去重入库，并按数组顺序绑定到各行；核对后再创建任务。未引用的图片不会导入。素材库的「批量管理」可跨页勾选删除，也可清空全库；被已有任务引用的素材会保留。

如果图片已在素材库，也可单独导入 JSONL，使用已有素材 ID：

```jsonl
{"prompt":"参考第一张主体与第二张背景","images":["asset:替换为主体ID","asset:替换为背景ID"]}
{"prompt":"生成另一件商品的海报","images":["asset:替换为商品ID"]}
{"prompt":"一只猫在窗边","images":[]}
```

每行是独立任务，`images` 为有序的图片素材 ID 数组。ID 必须替换为素材库中实际的 ID；使用参考图时请选择参考图模式。相同 Prompt 与相同有序素材列表会去重，不同素材组合会分别生成。图片和视频任务均支持，数量受所选模型限制。独立 JSONL 使用素材 ID，ZIP 清单则使用包内相对路径。

上述前两行在参考图模式提交；空数组的第三行请在文生模式单独提交。当前一个批次不能混合文生和参考图任务。

也可以不手写 ID：在创作页切换“参考图”模式，输入多行 Prompt，在下方逐条点击“选择或排序参考图”；选择器支持搜索、翻页、预览，以及通过上下箭头调整顺序。点击“应用选择”保存，点击“取消”不会改变原有绑定。要让所有行使用同一组图，可点击“选择图片并应用到全部任务”，确认后仍可逐条修改。任务行每页显示 20 条。

切换到文生模式不会删除原有绑定；如果逐条 JSONL 中仍有图片，页面会提醒切回参考图模式，避免忽略素材。提交前会逐条检查素材和模型限制，确认框可展开查看每条任务的 Prompt 与有序素材 ID。普通文本去重，JSONL 按 Prompt 与有序素材列表组合去重。

## 创作助手

点击顶部“创作助手”，描述主体、场景、用途、风格、数量和限制，按提示补充信息并确认需求。助手可以生成和审校提示词，再应用到创作页。需要配置 DeepSeek API Key；对话和需求会发送给 DeepSeek。

## 常见问题

- **Key 池不可用：**检查 `.env` 中的 Key 和网络连接，修改配置后重启服务。
- **页面没有样式：**确认访问的是服务地址，而非本地 HTML 文件，必要时刷新页面。
- **参考素材不可选或任务失败：**检查模型、格式、大小及供应商错误信息；当前参考接口尚未逐模型验证。
- **ZIP 导入后没有图片：**检查 JSONL 的 images 数组是否准确引用包内图片（含文件夹、扩展名和大小写）。TXT 清单不会自动猜测图片配对。

页面左侧“使用指南”包含更详细的操作步骤。
