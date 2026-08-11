"""Gradio UI 组件构建。每个 build_* 函数返回组件引用供 app.py 绑定事件。"""
import os
import time
import shutil
import logging
from dataclasses import dataclass

import gradio as gr

from config import MODEL_SIZES, DEFAULT_OUTPUT_DIR, BATCH_PROMPT_DELAY_SECONDS
from generation_service import (
    download_managed_image, generate_and_wait,
    query_managed_task, submit_managed_task,
)
from uploader import upload_to_chevereto, UploadError
from image_utils import is_url, SUPPORTED_EXTENSIONS, parse_prompt_file, prompt_hash
from history import (
    load_task_history, save_task_to_history, clear_task_history,
    load_prompt_history, save_prompt_to_history,
    delete_prompt_from_history, clear_all_prompt_history,
)

logger = logging.getLogger(__name__)


# ========================== 组件引用容器 ==========================

@dataclass
class ImageGenComponents:
    api_key: gr.Textbox
    model: gr.Dropdown
    size: gr.Dropdown
    num_images: gr.Slider
    auto: gr.Checkbox
    save_dir: gr.Textbox
    prompt: gr.Textbox
    ref_url: gr.Textbox
    ref_file: gr.File
    prompt_dd: gr.Dropdown
    btn_generate: gr.Button
    btn_save_prompt: gr.Button
    btn_delete_prompt: gr.Button
    btn_clear_prompts: gr.Button
    gallery: gr.Gallery
    output_text: gr.Markdown


@dataclass
class TaskMgmtComponents:
    history_dd: gr.Dropdown
    btn_load: gr.Button
    btn_clear: gr.Button
    manual_id: gr.Textbox
    btn_query: gr.Button
    gallery: gr.Gallery
    output_text: gr.Markdown


@dataclass
class BatchComponents:
    folder: gr.Textbox
    prompt: gr.Textbox
    num: gr.Number
    api_key: gr.Textbox
    model: gr.Dropdown
    size: gr.Dropdown
    auto: gr.Checkbox
    save_dir: gr.Textbox
    btn_start: gr.Button
    output: gr.Markdown


@dataclass
class BatchPromptComponents:
    model: gr.Dropdown
    size: gr.Dropdown
    num_per_prompt: gr.Slider
    auto: gr.Checkbox
    save_dir: gr.Textbox
    text_input: gr.Textbox
    file_input: gr.File
    btn_start: gr.Button
    output: gr.Markdown
    gallery: gr.Gallery
    current_prompt: gr.Markdown


# ========================== 辅助函数 ==========================

def _format_history_choices(history: list[dict]) -> list[tuple[str, str]]:
    return [
        (f"[{item['time']}] {item['prompt'][:30]}... ({item.get('count', 1)}张)", item['task_id'])
        for item in history
    ]


def _format_prompt_choices(history: list[str]) -> list[tuple[str, str]]:
    return [(f"{p[:45]}..." if len(p) > 45 else p, p) for p in history]


def _upload_references(files) -> list[str]:
    urls: list[str] = []
    for file_obj in files:
        file_path = file_obj if isinstance(file_obj, str) else file_obj.name
        public_url = upload_to_chevereto(file_path)
        urls.append(public_url)
        logger.info("参考图已上传: %s", public_url)
    return urls


# ========================== 单张生成回调 ==========================

def generate_image(api_key: str, model: str, prompt: str, size: str,
                   reference_urls: str, reference_files, auto_mode: bool,
                   num_images: int, save_dir: str):
    if not prompt:
        yield None, "提示词不能为空。", gr.update(), gr.update()
        return

    save_dir = save_dir.strip() or DEFAULT_OUTPUT_DIR

    ref_urls: list[str] = []
    if reference_urls and reference_urls.strip():
        ref_urls = [url.strip() for url in reference_urls.split(",") if url.strip()]
    elif reference_files:
        try:
            ref_urls = _upload_references(reference_files)
        except UploadError as e:
            yield None, f"上传参考图失败: {e}", gr.update(), gr.update()
            return

    new_prompt_history = save_prompt_to_history(prompt)
    prompt_dd = gr.Dropdown(
        choices=_format_prompt_choices(new_prompt_history),
        value=prompt, interactive=True
    )

    all_images: list[str] = []
    first_task_id = ""
    failed_count = 0

    for i in range(num_images):
        if i > 0:
            time.sleep(1)
        logger.info("提交第 %d/%d 次请求...", i + 1, num_images)

        try:
            if auto_mode:
                task_id, img_list, msg = generate_and_wait(
                    model, prompt, size, ref_urls, save_dir, api_key
                )
                if img_list:
                    all_images.extend(img_list)
                    if not first_task_id:
                        first_task_id = task_id
                else:
                    failed_count += 1
                    logger.warning("第 %d 次获取图片失败: %s", i + 1, msg)
            else:
                task_id = submit_managed_task(model, prompt, size, ref_urls, api_key)
                if not first_task_id:
                    first_task_id = task_id
        except Exception as e:
            failed_count += 1
            logger.error("第 %d 次处理失败: %s", i + 1, e)
            continue

    if all_images:
        if not first_task_id:
            first_task_id = f"batch_{int(time.time())}"
        total = len(all_images)
        new_history = save_task_to_history(first_task_id, prompt, total)
        history_dd = gr.Dropdown(
            choices=_format_history_choices(new_history),
            value=first_task_id, interactive=True
        )
        yield all_images, f"成功生成 {total} 张图片 | Task ID: `{first_task_id}`（失败 {failed_count} 次）", history_dd, prompt_dd
    elif not auto_mode and first_task_id:
        yield None, f"任务已提交，Task ID: {first_task_id}（请手动查询）", gr.update(), prompt_dd
    else:
        yield None, f"未能生成任何图片（失败 {failed_count} 次）", gr.update(), prompt_dd


# ========================== 批量处理回调 ==========================

def batch_process(folder_path: str, api_key: str, model: str, size: str,
                  prompt: str, num_per_image: int, auto_mode: bool, save_dir: str):
    if not os.path.isdir(folder_path):
        yield "文件夹不存在"
        return
    if not prompt:
        yield "请输入提示词"
        return

    image_files = [f for f in os.listdir(folder_path)
                   if f.lower().endswith(SUPPORTED_EXTENSIONS)]
    if not image_files:
        yield "文件夹中没有支持的图片文件"
        return

    total_images = len(image_files)
    total_gen = total_images * num_per_image
    yield f"找到 **{total_images}** 个图片，每个生成 **{num_per_image}** 张，总计 **{total_gen}** 张图片\n"

    save_dir = save_dir.strip() or DEFAULT_OUTPUT_DIR
    os.makedirs(save_dir, exist_ok=True)

    success_count = 0
    fail_count = 0

    for idx, img_file in enumerate(image_files, 1):
        img_path = os.path.join(folder_path, img_file)
        yield f"\n---\n**[{idx}/{total_images}] 处理原图：`{img_file}`**\n"

        try:
            ref_url = upload_to_chevereto(img_path)
            yield f"上传成功：`{ref_url}`\n"
        except UploadError as e:
            yield f"上传失败：{e}，跳过此图片\n"
            fail_count += num_per_image
            continue

        base_name = os.path.splitext(img_file)[0]
        sub_dir = os.path.join(save_dir, base_name)
        os.makedirs(sub_dir, exist_ok=True)

        for j in range(1, num_per_image + 1):
            yield f"  ⏳ 生成第 {j}/{num_per_image} 张..."

            try:
                if auto_mode:
                    task_id, img_list, _ = generate_and_wait(
                        model, prompt, size, [ref_url], save_dir, api_key
                    )
                else:
                    task_id = submit_managed_task(
                        model, prompt, size, [ref_url], api_key
                    )
                    img_list = []
            except Exception as e:
                fail_count += 1
                yield f" 生成失败：{e}"
                continue

            saved = 0
            for img_data in img_list:
                try:
                    if is_url(img_data):
                        local = download_managed_image(
                            task_id, img_data, sub_dir, f"{base_name}_{j}.png", api_key
                        )
                        if local:
                            saved += 1
                    else:
                        dest = os.path.join(sub_dir, os.path.basename(img_data))
                        if os.path.dirname(img_data) != sub_dir:
                            shutil.move(img_data, dest)
                        saved += 1
                except Exception as e:
                    yield f" 保存异常: {e}"

            if saved > 0:
                success_count += saved
                yield f" 成功保存 {saved} 张到 `{sub_dir}`"
            else:
                fail_count += 1
                yield f" 保存失败"

        time.sleep(0.5)

    yield f"\n---\n**批量处理完成！** 成功生成 **{success_count}** 张，失败 **{fail_count}** 张。"
    gr.Info(f"批量处理完成！成功 {success_count} 张，失败 {fail_count} 张", duration=8)


# ========================== 批量 Prompt 回调 ==========================

def _status_ready() -> str:
    return "*等待开始...*"


def _status(prompt_idx: int, prompt_total: int, img_idx: int, img_total: int,
            global_idx: int, global_total: int, prompt: str) -> str:
    bar_w = 20
    filled = int(global_idx / global_total * bar_w) if global_total else 0
    bar = "█" * filled + "░" * (bar_w - filled)
    snippet = prompt[:60] + "..." if len(prompt) > 60 else prompt
    return (
        f"### [{bar}] {global_idx}/{global_total}\n\n"
        f"**Prompt {prompt_idx}/{prompt_total}** | "
        f"图片 {img_idx}/{img_total}\n\n"
        f"> {snippet}"
    )


def batch_prompt_process(model: str, size: str, num_per_prompt: int,
                         auto_mode: bool, save_dir: str,
                         text_input: str, file_input):
    """yield (日志, 图片预览列表, 当前进度文本) 三元组。"""
    gallery_images: list[str] = []
    current = _status_ready()

    # 解析 prompt 来源
    if file_input:
        file_path = file_input if isinstance(file_input, str) else file_input.name
        try:
            prompts = parse_prompt_file(file_path)
            yield f"从文件 `{os.path.basename(file_path)}` 解析到 **{len(prompts)}** 条 prompt\n", gallery_images, current
        except Exception as e:
            yield f"文件解析失败: {e}", gallery_images, current
            return
    elif text_input and text_input.strip():
        raw_lines = [line.strip() for line in text_input.split("\n") if line.strip()]
        seen: set[str] = set()
        prompts = []
        for line in raw_lines:
            if line not in seen:
                seen.add(line)
                prompts.append(line)
        yield f"从文本输入解析到 **{len(prompts)}** 条 prompt\n", gallery_images, current
    else:
        yield "请提供 prompt（文本输入或上传文件）", gallery_images, current
        return

    save_dir = save_dir.strip() or DEFAULT_OUTPUT_DIR
    os.makedirs(save_dir, exist_ok=True)

    total_prompts = len(prompts)
    total_images = total_prompts * num_per_prompt
    yield f"共 **{total_prompts}** 条 prompt，每条生成 **{num_per_prompt}** 张，预计 **{total_images}** 张图片\n", gallery_images, current

    success_count = 0
    fail_count = 0

    for idx, prompt in enumerate(prompts, 1):
        short_hash = prompt_hash(prompt)
        file_prefix = f"{idx:03d}_{short_hash}"

        snippet = prompt[:50] + "..." if len(prompt) > 50 else prompt
        yield f"\n---\n**[Prompt {idx}/{total_prompts}]** `{snippet}`", gallery_images, current

        for j in range(1, num_per_prompt + 1):
            global_idx = (idx - 1) * num_per_prompt + j
            current = _status(idx, total_prompts, j, num_per_prompt,
                            global_idx, total_images, prompt)
            yield f"  ⏳ 生成中... ({global_idx}/{total_images})", gallery_images, current

            try:
                if auto_mode:
                    task_id, img_list, _ = generate_and_wait(
                        model, prompt, size, save_dir=save_dir
                    )
                else:
                    task_id = submit_managed_task(model, prompt, size)
                    img_list = []
            except Exception as e:
                fail_count += 1
                yield f" 生成失败: {e}", gallery_images, current
                continue

            if not img_list:
                fail_count += 1
                logger.warning("fetch_results 返回空列表, task_id=%s", task_id)
                yield f" 获取失败: API 未返回图片数据", gallery_images, current
                continue

            saved = 0
            for img_data in img_list:
                try:
                    fname = f"{file_prefix}_{j:03d}.png"
                    if is_url(img_data):
                        dest = os.path.join(save_dir, fname)
                        local = download_managed_image(task_id, img_data, save_dir, fname)
                        if local and os.path.exists(local):
                            gallery_images.append(local)
                            saved += 1
                            logger.info("磁盘保存成功: %s", local)
                        else:
                            logger.warning("磁盘保存失败: %s -> %s", img_data, dest)
                    else:
                        dest = os.path.join(save_dir, fname)
                        if os.path.normpath(img_data) != os.path.normpath(dest):
                            shutil.move(img_data, dest)
                        if os.path.exists(dest):
                            gallery_images.append(dest)
                            saved += 1
                        else:
                            logger.warning("重命名后文件不存在: %s -> %s", img_data, dest)
                except Exception as e:
                    logger.error("保存图片异常: %s", e)
                    yield f" 保存异常: {e}", gallery_images, current

            if saved > 0:
                success_count += saved
                yield f" 保存成功 {saved} 张", gallery_images, current
            else:
                fail_count += 1
                yield f" 保存失败", gallery_images, current

        if idx < total_prompts:
            yield f"  ⏸️ 等待 {BATCH_PROMPT_DELAY_SECONDS}s...", gallery_images, current
            time.sleep(BATCH_PROMPT_DELAY_SECONDS)

    current = "### ✅ 全部完成！\n\n成功 **{}** 张，失败 **{}** 次\n\n输出目录: `{}`".format(
        success_count, fail_count, save_dir)
    yield f"\n---\n**批量 Prompt 完成！** 成功 **{success_count}** 张，失败 **{fail_count}** 次 | 输出目录: `{save_dir}`", gallery_images, current
    gr.Info(f"批量 Prompt 完成！成功 {success_count} 张，失败 {fail_count} 次", duration=8)


# ========================== 查询回调 ==========================

def load_and_query(api_key: str, task_id: str):
    if not task_id:
        return None, "请先从下拉框选择一个历史记录"
    return query_managed_task(task_id, api_key)


def do_query(api_key: str, task_id: str):
    if not task_id:
        return None, "请输入 Task ID"
    return query_managed_task(task_id, api_key)


def do_clear_history():
    clear_task_history()
    return gr.Dropdown(choices=[], label="历史记录已清空", interactive=False), None, "历史记录已清空"


# ========================== 提示词回调 ==========================

def select_prompt(selected: str) -> str:
    return selected or ""


def save_prompt(prompt: str):
    updated = save_prompt_to_history(prompt)
    return gr.Dropdown(choices=_format_prompt_choices(updated), value=prompt, interactive=True)


def delete_prompt(selected: str):
    updated = delete_prompt_from_history(selected)
    choices = _format_prompt_choices(updated)
    if not choices:
        return gr.Dropdown(choices=[], label="提示词历史 (暂无)", interactive=False)
    return gr.Dropdown(choices=choices, label="提示词历史 (点击选择)", interactive=True)


def clear_all_prompts():
    clear_all_prompt_history()
    return gr.Dropdown(choices=[], label="提示词历史已清空", interactive=False)


# ========================== 模型尺寸联动 ==========================

def update_sizes(model_name: str):
    return gr.Dropdown(choices=MODEL_SIZES[model_name], value=MODEL_SIZES[model_name][0])


# ========================== 界面构建函数 ==========================

def build_image_gen_tab() -> ImageGenComponents:
    """构建「图片生成」标签页，返回所有组件引用。"""
    with gr.TabItem("图片生成", id=0):
        with gr.Row():
            with gr.Column(scale=1, min_width=350):
                gr.HTML('<div class="section-header">参数配置</div>')
                with gr.Group(elem_classes="param-group"):
                    api_key_input = gr.Textbox(
                        label="临时 API Key（仅兼容旧配置）",
                        placeholder="服务端已配置 Key 池时无需填写",
                        type="password", container=False
                    )
                    model_input = gr.Dropdown(
                        label="选择模型", choices=list(MODEL_SIZES.keys()),
                        value="gpt-image-2", container=False
                    )
                    size_input = gr.Dropdown(
                        label="图片尺寸", choices=MODEL_SIZES["gpt-image-2"],
                        value="1024x1024", container=False
                    )
                    num_images_slider = gr.Slider(
                        minimum=1, maximum=100, value=1, step=1,
                        label="生成数量", info="将按此数量依次请求生成（每次一张）",
                        container=False
                    )
                    auto_checkbox = gr.Checkbox(
                        label="自动轮询结果", value=True,
                        info="关闭后可手动查询结果", container=False
                    )
                    save_dir_input = gr.Textbox(
                        label="保存目录", value=DEFAULT_OUTPUT_DIR,
                        placeholder="图片本地保存路径", container=False
                    )

                gr.HTML('<div class="section-header">提示词历史</div>')
                with gr.Group(elem_classes="history-group"):
                    history = load_prompt_history()
                    if history:
                        prompt_history_dd = gr.Dropdown(
                            choices=_format_prompt_choices(history),
                            label="提示词历史 (点击选择)", interactive=True
                        )
                    else:
                        prompt_history_dd = gr.Dropdown(
                            choices=[], label="提示词历史 (暂无)", interactive=False
                        )
                    with gr.Row():
                        btn_save_prompt = gr.Button("保存", elem_classes="btn-secondary", scale=1)
                        btn_delete_prompt = gr.Button("删除", elem_classes="btn-danger", scale=1)
                    btn_clear_prompts = gr.Button("清空全部", elem_classes="btn-danger", size="sm")

            with gr.Column(scale=2):
                gr.HTML('<div class="section-header">创作中心</div>')
                with gr.Group(elem_classes="prompt-group"):
                    prompt_input = gr.Textbox(
                        label="提示词 (Prompt)", lines=5,
                        placeholder="描述你想要生成的画面，越详细效果越好...\n例如：一只可爱的卡通猫咪，坐在彩虹上，背景是星空，梦幻风格，4K高清"
                    )
                    gr.Markdown("**参考图设置 (可选，二选一)**")
                    with gr.Row():
                        with gr.Column():
                            ref_url_input = gr.Textbox(
                                label="参考图 URL", lines=2,
                                placeholder="多个URL用英文逗号分隔"
                            )
                        with gr.Column():
                            ref_file_input = gr.File(
                                label="上传本地图片", file_count="multiple",
                                file_types=["image"], type="filepath"
                            )
                    btn_generate = gr.Button(
                        "提交生成任务", variant="primary",
                        elem_classes="btn-primary", size="lg"
                    )

                gr.HTML('<div class="section-header">生成结果</div>')
                output_gallery = gr.Gallery(
                    label="生成结果", show_label=False, columns=3, rows=2,
                    height=500, object_fit="contain", elem_classes="gallery-item"
                )
                output_text = gr.Markdown(label="状态信息", value="*等待生成...*")

    return ImageGenComponents(
        api_key=api_key_input,
        model=model_input,
        size=size_input,
        num_images=num_images_slider,
        auto=auto_checkbox,
        save_dir=save_dir_input,
        prompt=prompt_input,
        ref_url=ref_url_input,
        ref_file=ref_file_input,
        prompt_dd=prompt_history_dd,
        btn_generate=btn_generate,
        btn_save_prompt=btn_save_prompt,
        btn_delete_prompt=btn_delete_prompt,
        btn_clear_prompts=btn_clear_prompts,
        gallery=output_gallery,
        output_text=output_text,
    )


def build_task_mgmt_tab(gen_api_key: gr.Textbox) -> TaskMgmtComponents:
    """构建「任务管理」标签页，接收图片生成页的 api_key 组件用于跨标签页查询。"""
    with gr.TabItem("任务管理", id=1):
        with gr.Row():
            with gr.Column(scale=1):
                gr.HTML('<div class="section-header">任务历史</div>')
                with gr.Group(elem_classes="history-group"):
                    task_history = load_task_history()
                    if task_history:
                        history_dd = gr.Dropdown(
                            choices=_format_history_choices(task_history),
                            label="历史记录 (点击加载)", interactive=True
                        )
                    else:
                        history_dd = gr.Dropdown(
                            choices=[], label="历史记录 (暂无)", interactive=False
                        )
                    with gr.Row():
                        btn_load = gr.Button("加载选中记录", elem_classes="btn-secondary", scale=2)
                        btn_clear = gr.Button("清空历史", elem_classes="btn-danger", scale=1)
                    gr.Markdown("*点击历史记录可查看生成结果*", elem_classes="text-sm text-gray-600")

                gr.HTML('<div class="section-header">手动查询</div>')
                with gr.Group(elem_classes="param-group"):
                    manual_task_id = gr.Textbox(
                        label="输入 Task ID", placeholder="在此粘贴你的 Task ID..."
                    )
                    btn_query = gr.Button("查询任务结果", variant="primary", elem_classes="btn-primary")

            with gr.Column(scale=2):
                gr.HTML('<div class="section-header">查询结果</div>')
                history_gallery = gr.Gallery(
                    label="查询结果展示", columns=3, rows=2,
                    height=500, object_fit="contain", elem_classes="gallery-item"
                )
                history_text = gr.Markdown(
                    label="查询状态", value="*请选择历史记录或输入Task ID进行查询*"
                )

    return TaskMgmtComponents(
        history_dd=history_dd,
        btn_load=btn_load,
        btn_clear=btn_clear,
        manual_id=manual_task_id,
        btn_query=btn_query,
        gallery=history_gallery,
        output_text=history_text,
    )


def build_batch_tab() -> BatchComponents:
    """构建「批量处理」标签页。"""
    with gr.TabItem("批量处理", id=2):
        with gr.Row():
            with gr.Column(scale=1):
                gr.HTML('<div class="section-header">批量参数</div>')
                with gr.Group():
                    batch_folder = gr.Textbox(
                        label="图片文件夹路径",
                        placeholder="例如：C:/my_images 或 /home/user/pics"
                    )
                    batch_prompt = gr.Textbox(
                        label="共用提示词", lines=3,
                        placeholder="描述想要的变体风格，例如：将该图转为水彩风格，增加柔和光线"
                    )
                    batch_num = gr.Number(
                        label="每张图片生成数量", value=2,
                        precision=0, minimum=1, maximum=20
                    )
                    batch_api_key = gr.Textbox(
                        label="临时 API Key（仅兼容旧配置）", type="password",
                        placeholder="服务端已配置 Key 池时无需填写"
                    )
                with gr.Group():
                    batch_model = gr.Dropdown(
                        label="模型", choices=list(MODEL_SIZES.keys()),
                        value="gpt-image-2"
                    )
                    batch_size = gr.Dropdown(
                        label="尺寸", choices=MODEL_SIZES["gpt-image-2"],
                        value="1024x1024"
                    )
                    batch_auto = gr.Checkbox(label="自动轮询结果", value=True)
                    batch_save_dir = gr.Textbox(label="保存根目录", value=DEFAULT_OUTPUT_DIR)
                btn_batch = gr.Button("开始批量处理", variant="primary", size="lg")

            with gr.Column(scale=2):
                gr.HTML('<div class="section-header">处理进度</div>')
                batch_output = gr.Markdown(label="实时日志", value="*等待开始...*")

    return BatchComponents(
        folder=batch_folder,
        prompt=batch_prompt,
        num=batch_num,
        api_key=batch_api_key,
        model=batch_model,
        size=batch_size,
        auto=batch_auto,
        save_dir=batch_save_dir,
        btn_start=btn_batch,
        output=batch_output,
    )


def build_batch_prompt_tab() -> BatchPromptComponents:
    """构建「批量 Prompt」标签页。"""
    with gr.TabItem("批量 Prompt", id=3):
        with gr.Row():
            with gr.Column(scale=1, min_width=380):
                gr.HTML('<div class="section-header">生成参数</div>')
                with gr.Group(elem_classes="param-group"):
                    model_input = gr.Dropdown(
                        label="选择模型", choices=list(MODEL_SIZES.keys()),
                        value="gpt-image-2", container=False
                    )
                    size_input = gr.Dropdown(
                        label="图片尺寸", choices=MODEL_SIZES["gpt-image-2"],
                        value="1024x1024", container=False
                    )
                    num_slider = gr.Slider(
                        minimum=1, maximum=20, value=1, step=1,
                        label="每个提示词生成几张图",
                        info="对每条 prompt 独立调用 API，生成指定数量的变体图片",
                        container=False
                    )
                    auto_checkbox = gr.Checkbox(
                        label="自动轮询结果", value=True, container=False
                    )
                    save_dir_input = gr.Textbox(
                        label="输出目录", value=DEFAULT_OUTPUT_DIR,
                        placeholder="图片输出路径", container=False
                    )

                gr.HTML('<div class="section-header">Prompt 来源（二选一）</div>')
                with gr.Group():
                    text_input = gr.Textbox(
                        label="文本输入", lines=8,
                        placeholder="每行一个 prompt，自动去重去空..."
                    )
                    file_input = gr.File(
                        label="上传文件",
                        file_types=[".txt", ".csv", ".xlsx", ".xls", ".jsonl"],
                        type="filepath"
                    )

                btn_start = gr.Button(
                    "开始批量生成", variant="primary",
                    elem_classes="btn-primary", size="lg"
                )

            with gr.Column(scale=2):
                gr.HTML('<div class="section-header">正在处理</div>')
                current_prompt_md = gr.Markdown(
                    label="当前状态",
                    value="*等待开始...*"
                )
                gr.HTML('<div class="section-header">已生成预览</div>')
                preview_gallery = gr.Gallery(
                    label="实时预览", show_label=False, columns=3, rows=2,
                    height=400, object_fit="contain", elem_classes="gallery-item"
                )
                gr.HTML('<div class="section-header">处理进度</div>')
                output_md = gr.Markdown(label="实时日志", value="*等待开始...*")

    return BatchPromptComponents(
        model=model_input,
        size=size_input,
        num_per_prompt=num_slider,
        auto=auto_checkbox,
        save_dir=save_dir_input,
        text_input=text_input,
        file_input=file_input,
        btn_start=btn_start,
        output=output_md,
        gallery=preview_gallery,
        current_prompt=current_prompt_md,
    )
