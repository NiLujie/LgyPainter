"""采访、构造、独立审校工作流。角色调用独立，程序负责授权及任务执行。"""
from __future__ import annotations
import json
import os
import threading
import time
import uuid
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import requests
from config import IMAGE_MODELS, MAX_IMAGES_PER_BATCH, MAX_VIDEOS_PER_BATCH
from creative_workflow import (LAYER_LABELS, METHOD_VERSION, digest, local_issues,
    missing_information, plan_variations, snapshot, validate_brief, validate_draft)
from video_models import public_video_models
from sqlite_utils import database_connection

DEEPSEEK_URL = "https://api.deepseek.com/chat/completions"
DEEPSEEK_MODEL = "deepseek-flash"
ROLE_ROOT = Path(__file__).parent / "creative_skills"


class OperationStopped(Exception):
    pass


class CreativeAgent:
    def __init__(self, db_path: str, settings_path: str | None = None):
        self.db_path = db_path
        self.settings_path = Path(settings_path or Path(db_path).parent / "runtime_uploads/deepseek-settings.json")
        self.lock = threading.RLock()
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="creative-agent")
        self.slots = threading.BoundedSemaphore(2)
        self.submit_callback = None
        Path(db_path).resolve().parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS creative_sessions (id TEXT PRIMARY KEY, data TEXT NOT NULL)")
            for row in conn.execute("SELECT id, data FROM creative_sessions").fetchall():
                data = json.loads(row[1])
                if data.get("busy"):
                    data.update(busy=False, mode="manual", error="上次操作已中断，已保留进度；请手动继续",
                                authorization=None, operation=uuid.uuid4().hex)
                    self.write(conn, data)

    def connect(self):
        return database_connection(self.db_path, timeout=20)

    @staticmethod
    def write(conn, data):
        conn.execute("INSERT OR REPLACE INTO creative_sessions VALUES (?, ?)",
                     (data["id"], json.dumps(data, ensure_ascii=False)))

    def get(self, sid):
        with self.connect() as conn:
            row = conn.execute("SELECT data FROM creative_sessions WHERE id=?", (sid,)).fetchone()
        if not row:
            raise KeyError("对话不存在")
        defaults = dict(brief=None, stage="interview", records={}, plan=[], audit=[],
            reviewed_hash=None, confirmed_hash=None, authorization=None, mode="manual", method_version=METHOD_VERSION)
        return {**defaults, **json.loads(row[0])}

    def save(self, data):
        data["updated_at"] = time.time()
        with self.connect() as conn:
            self.write(conn, data)

    def shutdown(self):
        with self.lock:
            with self.connect() as conn:
                for row in conn.execute("SELECT data FROM creative_sessions").fetchall():
                    data = json.loads(row[0])
                    if data.get("busy"):
                        data.update(busy=False, authorization=None, mode="manual", operation=uuid.uuid4().hex,
                                    error="服务已停止，已保留进度；重启后请手动继续")
                        self.write(conn, data)
        self.executor.shutdown(wait=False, cancel_futures=True)

    def history(self, limit=30, offset=0):
        """只返回摘要，不加载批量提示词；按最近活动分页。"""
        limit = max(1, min(int(limit), 100))
        offset = max(0, int(offset))
        with self.connect() as conn:
            rows = conn.execute(
                """SELECT id, json_extract(data, '$.updated_at'),
                   COALESCE(json_extract(data, '$.brief.task.title'),
                            json_extract(data, '$.messages[0].content'), '新对话'),
                   COALESCE(json_extract(data, '$.stage'), 'interview'),
                   json_extract(data, '$.busy'), json_extract(data, '$.batch_id')
                   FROM creative_sessions
                   ORDER BY json_extract(data, '$.updated_at') DESC, id
                   LIMIT ? OFFSET ?""", (limit + 1, offset)).fetchall()
        return {"items": [dict(id=r[0], updated_at=r[1], title=str(r[2])[:80],
                               stage=r[3], busy=bool(r[4]), batch_id=r[5])
                          for r in rows[:limit]], "has_more": len(rows) > limit}

    def create(self):
        data = dict(id=uuid.uuid4().hex, messages=[], draft=None, revision=0, busy=False,
                    error="", batch_id=None, submitting=False)
        self.save(data)
        return self.get(data["id"])

    def api_key(self):
        if self.settings_path.is_file():
            try:
                key = json.loads(self.settings_path.read_text(encoding="utf-8"))["api_key"].strip()
                if key:
                    return key
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                pass
        return os.getenv("DEEPSEEK_API_KEY", "").strip()

    def configure(self, key):
        key = key.strip()
        if not key or len(key) > 512 or any(c.isspace() for c in key):
            raise ValueError("请输入有效的 DeepSeek API Key")
        with self.lock:
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.settings_path.with_suffix(".tmp")
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as handle:
                json.dump({"api_key": key}, handle)
            os.chmod(temporary, 0o600)
            temporary.replace(self.settings_path)
        return self.config()

    def config(self):
        return {"configured": bool(self.api_key()), "model": DEEPSEEK_MODEL, "provider": "DeepSeek",
                "url": DEEPSEEK_URL, "chunk_size": 25, "method_version": METHOD_VERSION, "layers": LAYER_LABELS}

    def completion(self, role, payload):
        key = self.api_key()
        if not key:
            raise ValueError("请先配置 DeepSeek API Key")
        if role not in ("interview", "constructor", "reviewer"):
            raise ValueError("未知的创作角色")
        system = (ROLE_ROOT / role / "SKILL.md").read_text(encoding="utf-8")
        try:
            response = requests.post(DEEPSEEK_URL, headers={"Authorization": f"Bearer {key}"},
                json={"model": DEEPSEEK_MODEL, "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
                    "response_format": {"type": "json_object"}, "thinking": {"type": "disabled"},
                    "max_tokens": 10000, "stream": False}, timeout=(10, 120))
            if response.status_code != 200:
                raise ValueError(f"DeepSeek请求失败（HTTP {response.status_code}），请检查Key及额度后重试")
            choice = response.json()["choices"][0]
            if choice.get("finish_reason") == "length":
                raise ValueError("回复超过长度限制，请缩小生成范围后重试")
            result = json.loads(choice["message"]["content"])
            if not isinstance(result, dict):
                raise ValueError("DeepSeek回复需要是JSON对象")
            return result
        except (requests.RequestException, KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("DeepSeek暂时不可用或回复格式不正确；已保存的进度仍然保留") from exc

    @staticmethod
    def idle(data):
        if data["busy"] or data.get("submitting"):
            raise ValueError("当前对话正在处理或提交结果待核对，请稍候或查看任务中心")

    def current(self, sid, operation):
        data = self.get(sid)
        if not data["busy"] or data.get("operation") != operation:
            raise OperationStopped()
        return data

    def persist(self, data, operation):
        with self.lock:
            self.current(data["id"], operation)
            self.save(data)

    def launch(self, data, job):
        if not self.config()["configured"]:
            raise ValueError("请先配置 DeepSeek API Key")
        if not self.slots.acquire(blocking=False):
            raise ValueError("已有两个助手任务正在处理，请稍后再试")
        data.update(busy=True, error="", operation=uuid.uuid4().hex)
        try:
            self.save(data)
            self.executor.submit(self.work, data["id"], job, data["operation"])
        except Exception:
            self.slots.release()
            data["busy"] = False
            self.save(data)
            raise
        return data

    def start(self, sid, message=None, expand=False):
        with self.lock:
            data = self.get(sid)
            self.idle(data)
            if expand:
                self.require_confirmed(data)
                return self.launch(data, "expand")
            if not message or not message.strip():
                raise ValueError("请输入需求")
            if len(data["messages"]) >= 100:
                raise ValueError("对话已达100条，请新建对话")
            data["messages"].append({"role": "user", "content": message.strip()})
            data.update(authorization=None, reviewed_hash=None, confirmed_hash=None,
                        stage="interview", batch_id=None, records={}, plan=[])
            data["revision"] += 1
            return self.launch(data, "interview")

    def interview(self, data, operation):
        result = self.completion("interview", {"messages": data["messages"][-16:], "current_brief": data["brief"],
            "catalog": {"image": IMAGE_MODELS, "video": public_video_models(),
                        "image_limit": MAX_IMAGES_PER_BATCH, "video_limit": MAX_VIDEOS_PER_BATCH}})
        reply = result.get("reply")
        if not isinstance(reply, str) or not reply.strip():
            raise ValueError("采访回复缺少有效说明，请重试")
        brief = validate_brief(result["brief"])
        questions = missing_information(brief)
        brief["questions"] = questions
        data.update(brief=brief, draft=deepcopy(brief["task"]), stage="interview" if questions else "brief_ready")
        data["revision"] += 1
        data["messages"].append({"role": "assistant", "speaker": "interview", "content": reply[:12000]})
        data["busy"] = False
        self.persist(data, operation)

    @staticmethod
    def require_confirmed(data):
        if not data["brief"] or not data["draft"]:
            raise ValueError("请先完成需求采访")
        if missing_information(data["brief"]) or data["confirmed_hash"] != digest(data["brief"]):
            raise ValueError("需求尚未完整或已经修改，请重新确认需求单")

    def confirm(self, sid, revision, mode):
        with self.lock:
            data = self.get(sid)
            self.idle(data)
            if data["revision"] != revision:
                raise ValueError("需求单已经更新，请刷新并重新确认")
            if data["stage"] == "interview" or not data["brief"] or missing_information(data["brief"]):
                raise ValueError("需求尚未完整，请先回答待澄清的问题")
            if mode not in ("manual", "auto"):
                raise ValueError("请选择人工核验或审校后自动生成")
            data.update(mode=mode, confirmed_hash=digest(data["brief"]),
                        authorization=digest(data["brief"]) if mode == "auto" else None)
            if not data["plan"]:
                data["plan"] = plan_variations(data["brief"], data["id"] + data["confirmed_hash"])
            return self.launch(data, "full" if mode == "auto" else "samples")

    def work(self, sid, job, operation):
        try:
            data = self.current(sid, operation)
            if job == "interview":
                self.interview(data, operation)
                return
            self.require_confirmed(data)
            self.pipeline(data, operation, sample_only=job == "samples")
        except OperationStopped:
            pass
        except Exception as exc:
            with self.lock:
                try:
                    data = self.current(sid, operation)
                except OperationStopped:
                    return
                data.update(busy=False, authorization=None, mode="manual",
                    error=str(exc) if isinstance(exc, ValueError) else "助手处理失败，已保存进度，请重试")
                self.save(data)
        finally:
            self.slots.release()

    @staticmethod
    def parse_items(result, ids, reviewer=False):
        items = result.get("items")
        if not isinstance(items, list) or len(items) != len(ids):
            raise ValueError("角色回复条数不符，已停止本组处理")
        if any(not isinstance(item, dict) or type(item.get("id")) is not int for item in items):
            raise ValueError("角色回复缺少有效条目ID")
        if {item["id"] for item in items} != set(ids):
            raise ValueError("角色回复ID不完整或重复，已停止本组处理")
        for item in items:
            if reviewer:
                if type(item.get("passed")) is not bool or not isinstance(item.get("issues"), list):
                    raise ValueError("审校结论格式不正确")
                if any(not isinstance(s, str) or not s.strip() or len(s) > 2000 for s in item["issues"]):
                    raise ValueError("审校问题格式不正确")
                if item["passed"] == bool(item["issues"]):
                    raise ValueError("审校结论与问题列表矛盾")
            elif not isinstance(item.get("prompt"), str):
                raise ValueError("构造回复缺少提示词")
        return items

    def pipeline(self, data, operation, sample_only=False):
        brief = data["brief"]
        count = min(3, data["draft"]["target_count"]) if sample_only else data["draft"]["target_count"]
        if not data["plan"]:
            data["plan"] = plan_variations(brief, data["id"] + digest(brief))
        for start in range(0, count, 25):
            self.current(data["id"], operation)
            assignments = data["plan"][start:min(start + 25, count)]
            pending = [a for a in assignments if data["records"].get(str(a["id"]), {}).get("status") != "passed"]
            if not pending:
                continue
            for attempt in range(3):
                self.current(data["id"], operation)
                existing = [r["prompt"] for r in data["records"].values() if r["status"] == "passed"]
                data["stage"] = "constructing"
                self.persist(data, operation)
                to_construct = [a for a in pending if str(a["id"]) not in data["records"] or data["records"][str(a["id"])]["issues"]]
                if to_construct:
                    result = self.completion("constructor", {"brief": brief, "assignments": to_construct,
                        "samples": existing[:3], "recent": existing[-25:],
                        "corrections": {str(a["id"]): data["records"].get(str(a["id"])) for a in to_construct}})
                    for item in self.parse_items(result, [a["id"] for a in to_construct]):
                        prompt = " ".join(item["prompt"].split())
                        issues = local_issues(prompt, brief, existing)
                        if prompt in [r["prompt"] for key, r in data["records"].items() if key != str(item["id"])]:
                            issues.append("与本批其它提示词完全重复")
                        data["records"][str(item["id"])] = {"id": item["id"], "prompt": prompt,
                            "status": "failed" if issues else "pending", "issues": issues}
                    self.sync_draft(data)
                    data["revision"] += 1
                    self.persist(data, operation)
                data["stage"] = "reviewing"
                self.persist(data, operation)
                candidates = [data["records"][str(a["id"])] for a in pending]
                for record in candidates:
                    record["issues"] = local_issues(record["prompt"], brief, existing)
                    if record["prompt"] in [r["prompt"] for r in candidates if r["id"] != record["id"]]:
                        record["issues"].append("与本组其它提示词完全重复")
                result = self.completion("reviewer", {"brief": brief, "assignments": pending,
                    "items": [{"id": r["id"], "prompt": r["prompt"]} for r in candidates], "recent_approved": existing[-25:]})
                clarification = result.get("clarification")
                if not isinstance(clarification, list) or any(not isinstance(q, str) or not q.strip() or len(q) > 2000 for q in clarification):
                    raise ValueError("审校澄清问题格式不正确")
                if clarification:
                    data["brief"]["questions"] = clarification[:8]
                    data.update(stage="interview", authorization=None, confirmed_hash=None, reviewed_hash=None, busy=False, mode="manual")
                    data["revision"] += 1
                    data["messages"].append({"role": "assistant", "content": "审校发现需求需要澄清：\n" + "\n".join(clarification[:2])})
                    self.persist(data, operation)
                    return
                for verdict in self.parse_items(result, [a["id"] for a in pending], reviewer=True):
                    record = data["records"][str(verdict["id"])]
                    issues = list(dict.fromkeys(record["issues"] + verdict["issues"]))
                    record.update(status="passed" if verdict["passed"] and not issues else "failed", issues=issues)
                data["audit"].append({"role": "reviewer", "ids": [a["id"] for a in pending], "attempt": attempt + 1,
                                      "issues": sum(r["status"] != "passed" for r in candidates)})
                data["audit"] = data["audit"][-200:]
                self.persist(data, operation)
                pending = [a for a in pending if data["records"][str(a["id"])]["status"] != "passed"]
                if not pending:
                    break
            if pending:
                data.update(stage="review_failed", busy=False, authorization=None, reviewed_hash=None, mode="manual")
                data["messages"].append({"role": "assistant", "content": "部分提示词修订后仍未通过审校。请查看问题并修改，或补充需求后重新生成。"})
                self.persist(data, operation)
                return
        self.sync_draft(data)
        all_passed = all(record["status"] == "passed" for record in data["records"].values())
        data["reviewed_hash"] = snapshot(data) if all_passed else None
        data["stage"] = ("review_pending" if not all_passed else "samples_ready"
                         if len(data["draft"]["prompts"]) < data["draft"]["target_count"] else "ready")
        self.persist(data, operation)
        if data["mode"] == "auto" and data["stage"] == "ready":
            self.submit(data["id"], data["revision"], operation=operation)
            return
        data["busy"] = False
        data["messages"].append({"role": "assistant", "content": f"已完成并审校 {len(data['draft']['prompts'])} 条提示词。" +
            ("确认样例方向后可继续扩写。" if data["stage"] == "samples_ready" else "请核验后提交生成任务。")})
        self.persist(data, operation)

    @staticmethod
    def sync_draft(data):
        data["draft"]["prompts"] = [data["records"][key]["prompt"] for key in sorted(data["records"], key=int)]

    def edit(self, sid, draft, revision):
        with self.lock:
            data = self.get(sid)
            self.idle(data)
            if data["revision"] != revision:
                raise ValueError("草稿版本已更新，请刷新后再修改")
            if not data["brief"]:
                raise ValueError("请先完成需求采访")
            draft = validate_draft(draft)
            if draft == data["draft"]:
                return data
            previous_hash = digest(data["brief"])
            data["brief"]["task"] = {**draft, "prompts": []}
            params_changed = digest(data["brief"]) != previous_hash
            data.update(draft=draft, revision=revision + 1, batch_id=None, error="", reviewed_hash=None,
                        authorization=None, mode="manual", stage="brief_ready" if params_changed else "review_pending")
            if params_changed:
                data["confirmed_hash"] = None
            data["records"] = {str(i + 1): {"id": i + 1, "prompt": p, "status": "pending", "issues": []}
                               for i, p in enumerate(draft["prompts"])}
            data["plan"] = plan_variations(data["brief"], data["id"] + digest(data["brief"]))
            self.save(data)
            return data

    def stop(self, sid):
        with self.lock:
            data = self.get(sid)
            if data.get("submitting"):
                raise ValueError("任务正在提交，请在任务中心核对结果")
            data.update(busy=False, operation=uuid.uuid4().hex, authorization=None, mode="manual",
                        error="已停止后续调用；当前已发出的请求可能仍会计费")
            self.save(data)
            return data

    def submit(self, sid, revision, operation=None):
        with self.lock:
            data = self.current(sid, operation) if operation else self.get(sid)
            if data["revision"] != revision:
                raise ValueError("草稿已经更新，请重新确认")
            if data.get("batch_id"):
                return {"batch_id": data["batch_id"]}
            if not operation:
                self.idle(data)
            if data.get("submitting"):
                raise ValueError("提交结果待核对，请先查看任务中心")
            self.require_confirmed(data)
            draft = validate_draft(data["draft"])
            if len(draft["prompts"]) != draft["target_count"]:
                raise ValueError("提示词尚未达到确认的目标条数")
            if data["reviewed_hash"] != snapshot(data) or not data["records"] or any(r["status"] != "passed" for r in data["records"].values()):
                raise ValueError("当前草稿未通过审校，请先审校后提交")
            if operation and data["authorization"] != digest(data["brief"]):
                raise ValueError("自动提交授权已失效，请重新确认需求单")
            if not self.submit_callback:
                raise ValueError("任务提交服务尚未就绪")
            data["submitting"] = True
            self.save(data)
            # 若进程在回写批次ID前中断，保留标记，禁止盲目重复收费。
            batch = self.submit_callback(draft)
            data.update(batch_id=batch["id"], submitting=False, busy=False, stage="submitted", authorization=None)
            self.save(data)
            return {"batch_id": batch["id"]}
