"""Native folder selection in a short-lived GUI process, never in a web thread."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

_dialog_lock = threading.Lock()


class FolderPickerError(RuntimeError):
    pass


def available() -> bool:
    if sys.platform not in {"win32", "darwin"} and not os.environ.get("DISPLAY"):
        return False
    return importlib.util.find_spec("_tkinter") is not None


def select_directory() -> str:
    if not _dialog_lock.acquire(blocking=False):
        raise FolderPickerError("文件夹选择窗口已打开，请先完成选择")
    try:
        with tempfile.TemporaryDirectory(prefix="lgypainter-folder-") as temporary:
            result_file = Path(temporary) / "selection.json"
            if getattr(sys, "frozen", False):
                command = [sys.executable, "--pick-output-directory", str(result_file)]
            else:
                command = [sys.executable, str(Path(__file__).resolve()),
                           "--result-file", str(result_file)]
            options = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
            try:
                result = subprocess.run(command, stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                    timeout=300, check=False, **options)
            except subprocess.TimeoutExpired as exc:
                raise FolderPickerError("选择窗口等待超时，请重试") from exc
            if not result_file.is_file():
                raise FolderPickerError("无法打开系统目录窗口，请确认 Python 已安装 Tk 图形组件")
            try:
                data = json.loads(result_file.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise FolderPickerError("无法读取目录选择结果，请重试") from exc
            if result.returncode or data.get("error"):
                raise FolderPickerError("无法打开系统目录窗口，请检查图形桌面环境")
            path = data.get("path")
            if not isinstance(path, str) or (path and (not Path(path).is_absolute() or not Path(path).is_dir())):
                raise FolderPickerError("系统未返回有效的文件夹")
            return path
    finally:
        _dialog_lock.release()


def run_dialog(result_file: str) -> int:
    """Run on the child process's main thread; cancellation is a successful no-op."""
    window = None
    data = {"path": ""}
    status = 0
    try:
        import tkinter as tk
        from tkinter import filedialog
        window = tk.Tk()
        window.withdraw()
        window.attributes("-topmost", True)
        data["path"] = filedialog.askdirectory(parent=window, title="选择 LgyPainter 输出文件夹", mustexist=True) or ""
    except Exception:
        data = {"error": "native_dialog_unavailable"}
        status = 1
    finally:
        if window is not None:
            try:
                window.destroy()
            except Exception:
                pass
        target = Path(result_file)
        target.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        target.chmod(0o600)
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--result-file", required=True)
    raise SystemExit(run_dialog(parser.parse_args().result_file))
