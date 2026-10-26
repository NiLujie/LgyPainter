"""首次启动时的本地 API Key 图形化配置窗口。"""
from __future__ import annotations

from desktop_runtime import DEFAULT_CONFIG, DesktopConfigError, config_path, save_config


def parse_keys(raw: str) -> list[str]:
    keys = list(dict.fromkeys(line.strip() for line in raw.splitlines() if line.strip()))
    if not keys:
        raise DesktopConfigError("请至少填写一个 API Key")
    if len(keys) > 10:
        raise DesktopConfigError("最多可填写 10 个 API Key")
    return keys


def run_setup(initial_keys: list[str] | None = None) -> None:
    """打开配置窗口。Tkinter 属于 Python 标准库，无需额外 GUI 依赖。"""
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.title("LgyPainter Desktop · 初始配置")
    root.geometry("640x430")
    root.minsize(560, 380)
    root.configure(padx=28, pady=24)

    tk.Label(root, text="配置 API Key", font=("Segoe UI", 18, "bold")).pack(anchor="w")
    tk.Label(
        root,
        text="每行填写一个 Key（最多 10 个）。配置仅保存在当前 Windows 用户的数据目录中。",
        justify="left", wraplength=570,
    ).pack(anchor="w", pady=(8, 14))
    input_box = tk.Text(root, height=12, font=("Consolas", 11), undo=True)
    input_box.pack(fill="both", expand=True)
    if initial_keys:
        input_box.insert("1.0", "\n".join(initial_keys))
    hint = tk.Label(root, text="", fg="#b42318")
    hint.pack(anchor="w", pady=(8, 0))

    def confirm() -> None:
        try:
            keys = parse_keys(input_box.get("1.0", "end"))
            config = {
                "api": {"keys": keys},
                "runtime": dict(DEFAULT_CONFIG["runtime"]),
            }
            target = save_config(config)
        except DesktopConfigError as exc:
            hint.config(text=str(exc))
            return
        messagebox.showinfo("配置已保存", f"已保存 {len(keys)} 个 API Key。\n{target}")
        root.destroy()

    buttons = tk.Frame(root)
    buttons.pack(fill="x", pady=(14, 0))
    tk.Button(buttons, text="保存并启动", command=confirm, padx=18, pady=7).pack(side="right")
    root.protocol("WM_DELETE_WINDOW", root.destroy)
    root.mainloop()

    if not config_path().exists():
        raise DesktopConfigError("未完成初始配置，桌面版未启动")


def run_first_run_setup() -> None:
    run_setup()
