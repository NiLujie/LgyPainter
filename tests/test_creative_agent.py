import json
import os
import tempfile
import unittest
from collections import Counter
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

import app as web_app
from batch_store import BatchStore
from creative_agent import CreativeAgent, DEEPSEEK_URL
from creative_workflow import digest, plan_variations, snapshot, validate_brief, validate_draft


def image_draft(**overrides):
    return {"title": "超市购物", "media_type": "image", "model": "gpt-image-2",
            "size": "1024x1024", "prompts": [], "target_count": 5, **overrides}


def brief(**overrides):
    return validate_brief({"goal": "超市购物监控图", "layers": {
        "subjects": "顾客和环保袋", "action": "取商品放入袋中", "visibility": "头部、上半身和手可见"},
        "locked": ["正常购物"], "omit_terms": ["面部模糊"],
        "variable_pools": {"场景": ["货架", "冷柜"], "衣着": ["蓝色", "灰色", "绿色"]},
        "task": image_draft(), **overrides})


def successful_role(role, payload):
    if role == "interview":
        return {"reply": "已整理需求，请确认。", "brief": brief()}
    if role == "constructor":
        return {"items": [{"id": a["id"], "prompt": f"第{a['id']}种场景：顾客将商品放进环保袋，头部上半身和手可见。"}
                          for a in payload["assignments"]]}
    return {"clarification": [], "items": [{"id": item["id"], "passed": True, "issues": []} for item in payload["items"]]}


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.agent = CreativeAgent(os.path.join(self.tmp.name, "tasks.sqlite3"))
        self.agent.submit_callback = Mock(return_value={"id": "batch-test"})
        self.env = patch.dict(os.environ, {"DEEPSEEK_API_KEY": "test"})
        self.env.start()

    def tearDown(self):
        self.agent.executor.shutdown(wait=True)
        self.env.stop()
        self.tmp.cleanup()

    def run_job(self, action, role=successful_role):
        with patch.object(self.agent.executor, "submit") as enqueue, patch.object(self.agent, "completion", side_effect=role):
            action()
            self.agent.work(*enqueue.call_args.args[1:])

    def ready_session(self, count=5):
        data = self.agent.create()
        data.update(brief=brief(task=image_draft(target_count=count)), stage="brief_ready", revision=1)
        data["draft"] = deepcopy(data["brief"]["task"])
        self.agent.save(data)
        return data

    def test_unconfigured_does_not_send_requests(self):
        data = self.agent.create()
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""}), patch("creative_agent.requests.post") as post:
            with self.assertRaisesRegex(ValueError, "Key"):
                self.agent.start(data["id"], "做图")
            post.assert_not_called()
        self.assertFalse(self.agent.get(data["id"])["busy"])

    def test_history_paginates_summaries_and_restores_full_session(self):
        first = self.ready_session()
        first["updated_at"] = 10
        first["messages"] = [{"role": "user", "content": "原始需求"}]
        first["draft"]["prompts"] = ["saved prompt"]
        with self.agent.connect() as conn:
            self.agent.write(conn, first)
        second = self.agent.create()
        page = self.agent.history(limit=1)
        self.assertTrue(page["has_more"])
        self.assertEqual(page["items"][0]["id"], second["id"])
        self.assertNotIn("draft", page["items"][0])
        older = self.agent.history(limit=1, offset=1)
        self.assertEqual(older["items"][0]["title"], "超市购物")
        self.assertFalse(older["has_more"])
        self.assertEqual(self.agent.get(first["id"])["draft"]["prompts"], ["saved prompt"])

    def test_history_api_uses_summaries_and_validates_pagination(self):
        data = self.agent.create()
        with patch.object(web_app, "agent", self.agent), patch.object(web_app, "APP_ACCESS_TOKEN", ""):
            client = TestClient(web_app.app)
            response = client.get("/api/agent/sessions?limit=1")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["items"][0]["id"], data["id"])
            self.assertEqual(client.get("/api/agent/sessions?offset=-1").status_code, 422)

    def test_interview_saves_brief_without_generating_prompts(self):
        data = self.agent.create()
        self.run_job(lambda: self.agent.start(data["id"], "做购物图"))
        saved = self.agent.get(data["id"])
        self.assertEqual(saved["stage"], "brief_ready")
        self.assertEqual(saved["draft"]["prompts"], [])
        self.agent.submit_callback.assert_not_called()

    def test_missing_core_information_blocks_confirmation(self):
        data = self.agent.create()
        incomplete = brief(layers={})
        self.run_job(lambda: self.agent.start(data["id"], "帮我画"),
                     lambda *args: {"reply": "请说明对象和状态", "brief": incomplete})
        saved = self.agent.get(data["id"])
        self.assertEqual(saved["stage"], "interview")
        with self.assertRaisesRegex(ValueError, "完整"):
            self.agent.confirm(data["id"], saved["revision"], "auto")

    def test_manual_samples_then_expansion_waits_for_submission(self):
        data = self.ready_session()
        self.run_job(lambda: self.agent.confirm(data["id"], 1, "manual"))
        samples = self.agent.get(data["id"])
        self.assertEqual(samples["stage"], "samples_ready")
        self.assertEqual(len(samples["draft"]["prompts"]), 3)
        self.assertEqual(samples["brief"]["task"]["prompts"], [])
        self.run_job(lambda: self.agent.start(data["id"], expand=True))
        saved = self.agent.get(data["id"])
        self.assertEqual(saved["stage"], "ready")
        self.agent.submit_callback.assert_not_called()
        first = self.agent.submit(data["id"], saved["revision"])
        second = self.agent.submit(data["id"], saved["revision"])
        self.assertEqual(first, second)
        self.agent.submit_callback.assert_called_once()

    def test_auto_mode_submits_only_after_all_reviews(self):
        data = self.ready_session()
        self.run_job(lambda: self.agent.confirm(data["id"], 1, "auto"))
        saved = self.agent.get(data["id"])
        self.assertEqual(saved["stage"], "submitted")
        self.assertTrue(all(r["status"] == "passed" for r in saved["records"].values()))
        self.agent.submit_callback.assert_called_once()
        self.assertIsNone(saved["authorization"])

    def test_failed_items_repair_without_rewriting_passed_items(self):
        data = self.ready_session(count=2)
        calls = []
        review_count = 0

        def role(name, payload):
            nonlocal review_count
            calls.append((name, deepcopy(payload)))
            if name == "reviewer":
                review_count += 1
                if review_count == 1:
                    return {"clarification": [], "items": [
                        {"id": 1, "passed": True, "issues": []},
                        {"id": 2, "passed": False, "issues": ["手部被遮挡"]}]}
            return successful_role(name, payload)

        self.run_job(lambda: self.agent.confirm(data["id"], 1, "manual"), role)
        constructor_calls = [p for n, p in calls if n == "constructor"]
        self.assertEqual([a["id"] for a in constructor_calls[1]["assignments"]], [2])
        self.assertEqual(self.agent.get(data["id"])["stage"], "ready")

    def test_repeated_review_failure_never_submits(self):
        data = self.ready_session(count=1)
        calls = Counter()

        def role(name, payload):
            calls[name] += 1
            if name == "reviewer":
                return {"clarification": [], "items": [{"id": 1, "passed": False, "issues": ["超出场景范围"]}]}
            return successful_role(name, payload)

        self.run_job(lambda: self.agent.confirm(data["id"], 1, "auto"), role)
        saved = self.agent.get(data["id"])
        self.assertEqual(saved["stage"], "review_failed")
        self.assertEqual(calls["constructor"], 3)
        self.agent.submit_callback.assert_not_called()

    def test_reviewer_can_return_to_interview(self):
        data = self.ready_session(count=1)

        def role(name, payload):
            if name == "reviewer":
                return {"clarification": ["是否允许侧后方机位？"], "items": []}
            return successful_role(name, payload)

        self.run_job(lambda: self.agent.confirm(data["id"], 1, "auto"), role)
        saved = self.agent.get(data["id"])
        self.assertEqual(saved["stage"], "interview")
        self.assertIsNone(saved["authorization"])
        self.assertIsNone(saved["confirmed_hash"])
        self.agent.submit_callback.assert_not_called()

    def test_manual_edit_invalidates_review_and_blocks_submit(self):
        data = self.ready_session(count=1)
        self.run_job(lambda: self.agent.confirm(data["id"], 1, "manual"))
        saved = self.agent.get(data["id"])
        changed = self.agent.edit(data["id"], {**saved["draft"], "prompts": ["新购物场景"]}, saved["revision"])
        with self.assertRaisesRegex(ValueError, "审校"):
            self.agent.submit(data["id"], changed["revision"])
        self.run_job(lambda: self.agent.start(data["id"], expand=True))
        self.assertEqual(self.agent.get(data["id"])["stage"], "ready")

    def test_local_omit_rule_cannot_be_overridden_by_reviewer(self):
        data = self.ready_session(count=1)

        def role(name, payload):
            if name == "constructor":
                return {"items": [{"id": 1, "prompt": "面部模糊的顾客购物"}]}
            return successful_role(name, payload)

        self.run_job(lambda: self.agent.confirm(data["id"], 1, "auto"), role)
        self.assertEqual(self.agent.get(data["id"])["stage"], "review_failed")
        self.agent.submit_callback.assert_not_called()

    def test_stopped_request_cannot_overwrite_new_state_or_submit(self):
        data = self.ready_session(count=1)

        def role(name, payload):
            self.agent.stop(data["id"])
            return successful_role(name, payload)

        self.run_job(lambda: self.agent.confirm(data["id"], 1, "auto"), role)
        saved = self.agent.get(data["id"])
        self.assertFalse(saved["busy"])
        self.assertEqual(saved["records"], {})
        self.agent.submit_callback.assert_not_called()

    def test_1000_items_use_bounded_groups_and_stable_plan(self):
        data = self.ready_session(count=1000)
        groups = []

        def role(name, payload):
            if name == "constructor":
                groups.append(len(payload["assignments"]))
            return successful_role(name, payload)

        self.run_job(lambda: self.agent.confirm(data["id"], 1, "auto"), role)
        saved = self.agent.get(data["id"])
        self.assertEqual(len(saved["draft"]["prompts"]), 1000)
        self.assertEqual(groups, [25] * 40)
        self.assertEqual(saved["stage"], "submitted")
        self.assertEqual(Counter(a["variables"]["场景"] for a in saved["plan"]), {"货架": 500, "冷柜": 500})
        self.assertEqual(saved["plan"], plan_variations(saved["brief"], data["id"] + digest(saved["brief"])))

    def test_interrupted_group_preserves_progress_and_revokes_auto(self):
        data = self.ready_session(count=30)
        count = 0

        def role(name, payload):
            nonlocal count
            if name == "constructor":
                count += 1
                if count == 2:
                    raise ValueError("模拟网络失败")
            return successful_role(name, payload)

        self.run_job(lambda: self.agent.confirm(data["id"], 1, "auto"), role)
        saved = self.agent.get(data["id"])
        self.assertEqual(len(saved["draft"]["prompts"]), 25)
        self.assertIsNone(saved["authorization"])
        self.assertEqual(saved["mode"], "manual")
        self.run_job(lambda: self.agent.start(data["id"], expand=True))
        self.assertEqual(self.agent.get(data["id"])["stage"], "ready")
        self.agent.submit_callback.assert_not_called()

    def test_parameter_change_requires_new_confirmation(self):
        data = self.ready_session(count=1)
        self.run_job(lambda: self.agent.confirm(data["id"], 1, "manual"))
        saved = self.agent.get(data["id"])
        changed = self.agent.edit(data["id"], {**saved["draft"], "count_per_prompt": 2}, saved["revision"])
        self.assertIsNone(changed["confirmed_hash"])
        with self.assertRaisesRegex(ValueError, "确认"):
            self.agent.start(data["id"], expand=True)

    def test_unprocessed_new_requirement_cannot_reuse_old_brief(self):
        data = self.ready_session(count=1)
        self.run_job(lambda: self.agent.start(data["id"], "不要原来的场景"),
                     lambda *args: (_ for _ in ()).throw(ValueError("网络失败")))
        saved = self.agent.get(data["id"])
        with self.assertRaisesRegex(ValueError, "完整"):
            self.agent.confirm(data["id"], saved["revision"], "auto")

    def test_shutdown_revokes_authorization_and_preserves_records(self):
        data = self.ready_session(count=1)
        data.update(busy=True, authorization=digest(data["brief"]), mode="auto", operation="old")
        data["records"] = {"1": {"id": 1, "prompt": "已保存", "status": "pending", "issues": []}}
        self.agent.save(data)
        self.agent.shutdown()
        saved = self.agent.get(data["id"])
        self.assertFalse(saved["busy"])
        self.assertIsNone(saved["authorization"])
        self.assertEqual(saved["records"]["1"]["prompt"], "已保存")

    def test_video_workflow_preserves_validated_parameters(self):
        data = self.ready_session(count=1)
        task = image_draft(media_type="video", model="sd-2.0-vip", size="16:9", resolution="720p", target_count=1)
        data.update(brief=brief(task=task), draft=validate_draft(task))
        self.agent.save(data)
        self.run_job(lambda: self.agent.confirm(data["id"], 1, "auto"))
        submitted = self.agent.submit_callback.call_args.args[0]
        self.assertEqual(submitted["resolution"], "720p")
        self.assertEqual(submitted["model"], "sd-2.0-vip")

    def test_config_settings_endpoint_is_access_protected(self):
        with patch.object(web_app, "agent", self.agent), patch.object(web_app, "APP_ACCESS_TOKEN", "secret"):
            client = TestClient(web_app.app)
            response = client.put('/api/agent/config', json={"api_key": "fake-only"})
            self.assertEqual(response.status_code, 401)
            response = client.put('/api/agent/config', headers={"X-Access-Token": "secret"}, json={"api_key": "fake-only"})
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("fake-only", response.text)
            client.close()

    def test_malformed_review_cannot_pass(self):
        data = self.ready_session(count=1)

        def role(name, payload):
            if name == "reviewer":
                return {"clarification": [], "items": []}
            return successful_role(name, payload)

        self.run_job(lambda: self.agent.confirm(data["id"], 1, "auto"), role)
        self.assertIsNotNone(self.agent.get(data["id"])["error"])
        self.agent.submit_callback.assert_not_called()

    def test_provider_is_fixed_and_settings_never_return_key(self):
        self.agent.configure("test-private-key")
        with patch.dict(os.environ, {"DEEPSEEK_BASE_URL": "https://example.com", "DEEPSEEK_MODEL": "custom"}), \
             patch("creative_agent.requests.post") as post:
            post.return_value = Mock(status_code=200)
            post.return_value.json.return_value = {"choices": [{"message": {"content": '{}'}}]}
            self.agent.completion("reviewer", {})
        self.assertEqual(post.call_args.args[0], DEEPSEEK_URL)
        self.assertEqual(post.call_args.kwargs["json"]["model"], "deepseek-flash")
        self.assertNotIn("test-private-key", json.dumps(self.agent.config()))

    def test_limits_and_retired_models_are_rejected(self):
        for draft in (image_draft(model="retired-image-model"), image_draft(target_count=1000, count_per_prompt=2)):
            with self.assertRaises(ValueError):
                validate_draft(draft)

    def test_real_submission_path_is_idempotent(self):
        data = self.ready_session(count=1)
        self.run_job(lambda: self.agent.confirm(data["id"], 1, "manual"))
        saved = self.agent.get(data["id"])
        self.agent.submit_callback = web_app._submit_agent_draft
        store = BatchStore(os.path.join(self.tmp.name, "batches.sqlite3"))
        store.initialize()
        with patch.object(web_app, "agent", self.agent), patch.object(web_app, "store", store), \
             patch.object(web_app, "OUTPUT_ROOT", Path(self.tmp.name)), \
             patch.object(web_app, "APP_ACCESS_TOKEN", ""), patch.object(web_app, "manager") as manager:
            client = TestClient(web_app.app)
            endpoint = f"/api/agent/sessions/{data['id']}/submit"
            self.assertEqual(client.post(endpoint, json={"revision": 0}).status_code, 400)
            first = client.post(endpoint, json={"revision": saved["revision"]})
            second = client.post(endpoint, json={"revision": saved["revision"]})
            self.assertEqual(first.status_code, 200, first.text)
            self.assertEqual(first.json(), second.json())
            manager.submit.assert_called_once()
            client.close()


if __name__ == "__main__":
    unittest.main()
