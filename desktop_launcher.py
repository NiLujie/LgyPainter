"""LgyPainter Desktop 启动入口：本地 FastAPI 服务 + pywebview 窗口。"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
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


def run_self_test(report_file: str) -> int:
    """Exercise the packaged server/assets without keys, GUI interaction or paid calls."""
    _ensure_stdio()
    report = {"ok": False}
    try:
        with tempfile.TemporaryDirectory(prefix="lgypainter-smoke-") as temporary:
            root = Path(temporary)
            os.environ.update(LGP_DESKTOP_DOCUMENTS_DIR=str(root / "Documents"),
                DEEPSEEK_API_KEY="", LINGGANYA_API_KEY="")
            port = find_available_port()
            apply_environment({"api": {"keys": []}}, root, port=port)
            from app import app
            from creative_agent import ROLE_ROOT
            from version import APP_VERSION
            if sys.platform == "win32":
                import webview  # noqa: F401 - verifies frozen native-window dependencies
            for role in ("interview", "constructor", "reviewer"):
                if not (ROLE_ROOT / role / "SKILL.md").read_text(encoding="utf-8").strip():
                    raise RuntimeError(f"Missing method: {role}")
            server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                log_config=None, access_log=False))
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                _wait_for_server(base, timeout_seconds=30)
                with urlopen(base + "/api/config", timeout=5) as response:
                    config = json.load(response)
                if config["version"] != APP_VERSION or not config["features"]["output_directory_picker"]:
                    raise RuntimeError("Packaged version or folder-picker capability is incorrect")
                for asset in ("app.js", "styles.css", "creative-agent.js", "creative-agent.css", "logo-goose.png"):
                    with urlopen(base + "/assets/" + asset, timeout=5) as response:
                        if not response.read():
                            raise RuntimeError(f"Empty asset: {asset}")
                report = {"ok": True, "version": APP_VERSION, "assets": 5, "methods": 3}
            finally:
                server.should_exit = True
                thread.join(timeout=10)
                if thread.is_alive():
                    raise RuntimeError("Self-test server did not stop")
    except Exception as exc:
        report = {"ok": False, "error": str(exc)}
    Path(report_file).write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    return 0 if report["ok"] else 1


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
        parser.add_argument("--pick-output-directory", metavar="RESULT_FILE", help=argparse.SUPPRESS)
        parser.add_argument("--self-test", metavar="REPORT_FILE", help=argparse.SUPPRESS)
        args = parser.parse_args()
        if args.self_test:
            raise SystemExit(run_self_test(args.self_test))
        elif args.pick_output_directory:
            from folder_picker import run_dialog
            raise SystemExit(run_dialog(args.pick_output_directory))
        elif args.configure:
            existing = load_config()["api"]["keys"] if config_path().exists() else []
            run_setup(existing)
        else:
            main()
    except DesktopConfigError as exc:
        raise SystemExit(f"LgyPainter Desktop 未启动：{exc}") from exc
