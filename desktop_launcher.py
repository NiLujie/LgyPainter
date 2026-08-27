"""LgyPainter Desktop 启动入口：本地 FastAPI 服务 + pywebview 窗口。"""
from __future__ import annotations

import argparse
import os
import sys
import threading
import time
from urllib.request import urlopen

import uvicorn

from desktop_runtime import DesktopConfigError, apply_environment, config_path, find_available_port, load_config
from desktop_setup import run_first_run_setup, run_setup


def _ensure_stdio() -> None:
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def _ensure_config() -> dict:
    if not config_path().exists():
        run_first_run_setup()
    config = load_config()
    if not config["api"]["keys"]:
        raise DesktopConfigError("未配置 API Key；请删除或编辑 config.yaml 后重新启动")
    return config


def _wait_for_server(url: str, timeout_seconds: float = 15) -> None:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        try:
            with urlopen(url, timeout=1) as response:
                if response.status < 500:
                    return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("本地服务启动超时")


def main() -> None:
    _ensure_stdio()
    config = _ensure_config()
    port = find_available_port()
    apply_environment(config, port=port)

    # 必须在 apply_environment 之后导入，确保 app 读取的是 YAML 映射后的路径和 Key 池。
    from app import app

    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            log_level="info",
            log_config=None,
            access_log=False,
        )
    )
    thread = threading.Thread(target=server.run, name="lgyptainter-server", daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}"
    _wait_for_server(url)

    try:
        import webview
    except ImportError as exc:
        server.should_exit = True
        raise RuntimeError("缺少桌面窗口依赖，请执行 pip install -r requirements-desktop.txt") from exc

    window = webview.create_window("LgyPainter Desktop", url, min_size=(1100, 720))

    def stop_server() -> None:
        server.should_exit = True

    window.events.closed += stop_server
    webview.start()


if __name__ == "__main__":
    try:
        parser = argparse.ArgumentParser(description="启动 LgyPainter Desktop")
        parser.add_argument("--configure", action="store_true", help="打开 API Key 图形化配置窗口后退出")
        args = parser.parse_args()
        if args.configure:
            existing = load_config()["api"]["keys"] if config_path().exists() else []
            run_setup(existing)
        else:
            main()
    except DesktopConfigError as exc:
        raise SystemExit(f"LgyPainter Desktop 未启动：{exc}") from exc
