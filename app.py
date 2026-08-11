"""灵感鸭 (Lingganya) API 绘图工具 — Gradio 入口。"""
import logging
import os
import sys

import gradio as gr

from config import DEFAULT_OUTPUT_DIR
from ui_styles import DESKTOP_CSS, HEADER_HTML
from ui_components import (
    build_image_gen_tab, build_task_mgmt_tab, build_batch_tab,
    build_batch_prompt_tab,
    generate_image, batch_process, batch_prompt_process,
    load_and_query, do_query, do_clear_history,
    select_prompt, save_prompt, delete_prompt, clear_all_prompts,
    update_sizes,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
    stream=sys.stdout,
)


def main():
    with gr.Blocks(title="灵感鸭 API 绘图工具") as demo:
        gr.HTML(HEADER_HTML)

        with gr.Tabs():
            gen = build_image_gen_tab()
            mgmt = build_task_mgmt_tab(gen.api_key)
            batch = build_batch_tab()
            prompt_batch = build_batch_prompt_tab()

        # ===== 事件绑定 =====

        # 模型 → 尺寸联动
        gen.model.change(fn=update_sizes, inputs=gen.model, outputs=gen.size)

        # 单张生成
        gen.btn_generate.click(
            fn=generate_image,
            inputs=[gen.api_key, gen.model, gen.prompt, gen.size,
                    gen.ref_url, gen.ref_file, gen.auto, gen.num_images, gen.save_dir],
            outputs=[gen.gallery, gen.output_text, mgmt.history_dd, gen.prompt_dd]
        )

        # 任务管理：加载历史
        mgmt.btn_load.click(
            fn=load_and_query,
            inputs=[gen.api_key, mgmt.history_dd],
            outputs=[mgmt.gallery, mgmt.output_text]
        )

        # 任务管理：手动查询
        mgmt.btn_query.click(
            fn=do_query,
            inputs=[gen.api_key, mgmt.manual_id],
            outputs=[mgmt.gallery, mgmt.output_text]
        )

        # 任务管理：清空历史
        mgmt.btn_clear.click(
            fn=do_clear_history,
            outputs=[mgmt.history_dd, mgmt.gallery, mgmt.output_text]
        )

        # 提示词历史
        gen.prompt_dd.change(fn=select_prompt, inputs=gen.prompt_dd, outputs=gen.prompt)
        gen.btn_save_prompt.click(fn=save_prompt, inputs=gen.prompt, outputs=gen.prompt_dd)
        gen.btn_delete_prompt.click(fn=delete_prompt, inputs=gen.prompt_dd, outputs=gen.prompt_dd)
        gen.btn_clear_prompts.click(fn=clear_all_prompts, outputs=gen.prompt_dd)

        # 批量处理（参考图）
        batch.btn_start.click(
            fn=batch_process,
            inputs=[batch.folder, batch.api_key, batch.model, batch.size,
                    batch.prompt, batch.num, batch.auto, batch.save_dir],
            outputs=[batch.output]
        )

        # 批量 Prompt
        prompt_batch.model.change(
            fn=update_sizes, inputs=prompt_batch.model, outputs=prompt_batch.size
        )
        prompt_batch.btn_start.click(
            fn=batch_prompt_process,
            inputs=[prompt_batch.model, prompt_batch.size,
                    prompt_batch.num_per_prompt, prompt_batch.auto,
                    prompt_batch.save_dir,
                    prompt_batch.text_input, prompt_batch.file_input],
            outputs=[prompt_batch.output, prompt_batch.gallery,
                     prompt_batch.current_prompt]
        )

    demo.launch(
        server_name="127.0.0.1",
        server_port=9527,
        share=False,
        inbrowser=True,
        css=DESKTOP_CSS,
        theme=gr.themes.Soft(),
        allowed_paths=[os.path.abspath(DEFAULT_OUTPUT_DIR)],
    )


if __name__ == "__main__":
    main()
