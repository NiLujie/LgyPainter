"""JSON 文件历史记录管理。"""
import os
import json
import time
import logging

from config import HISTORY_FILE, PROMPT_HISTORY_FILE

logger = logging.getLogger(__name__)
MAX_ENTRIES = 50


# ========================== 任务历史 ==========================

def load_task_history() -> list[dict]:
    if not os.path.exists(HISTORY_FILE):
        return []
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("读取任务历史失败: %s", e)
        return []


def save_task_to_history(task_id: str, prompt: str, count: int) -> list[dict]:
    history = load_task_history()
    if not any(item.get('task_id') == task_id for item in history):
        history.insert(0, {
            "task_id": task_id,
            "prompt": prompt,
            "count": count,
            "time": time.strftime("%Y-%m-%d %H:%M")
        })
    history = history[:MAX_ENTRIES]
    try:
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False, indent=2)
    except OSError as e:
        logger.error("写入任务历史失败: %s", e)
    return history


def clear_task_history() -> None:
    if os.path.exists(HISTORY_FILE):
        try:
            os.remove(HISTORY_FILE)
        except OSError as e:
            logger.error("清空任务历史失败: %s", e)


# ========================== 提示词历史 ==========================

def load_prompt_history() -> list[str]:
    if not os.path.exists(PROMPT_HISTORY_FILE):
        return []
    try:
        with open(PROMPT_HISTORY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("读取提示词历史失败: %s", e)
        return []


def save_prompt_to_history(prompt: str) -> list[str]:
    if not prompt or not prompt.strip():
        return load_prompt_history()
    prompt = prompt.strip()
    history = load_prompt_history()
    history = [p for p in history if p != prompt]
    history.insert(0, prompt)
    history = history[:MAX_ENTRIES]
    try:
        with open(PROMPT_HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False, indent=2)
    except OSError as e:
        logger.error("写入提示词历史失败: %s", e)
    return history


def delete_prompt_from_history(prompt: str) -> list[str]:
    history = load_prompt_history()
    history = [p for p in history if p != prompt]
    try:
        with open(PROMPT_HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(history, f, ensure_ascii=False, indent=2)
    except OSError as e:
        logger.error("删除提示词失败: %s", e)
    return history


def clear_all_prompt_history() -> None:
    if os.path.exists(PROMPT_HISTORY_FILE):
        try:
            os.remove(PROMPT_HISTORY_FILE)
        except OSError as e:
            logger.error("清空提示词历史失败: %s", e)
