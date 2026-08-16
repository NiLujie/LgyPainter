import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

import app as web_app
from app import BatchCreate, _build_items
from batch_store import BatchStore


class BatchPayloadTests(unittest.TestCase):
    def test_prompt_batch_deduplicates_and_expands(self):
        payload = BatchCreate(
            kind="prompt_batch",
            model="gpt-image-2",
            size="1024x1024",
            prompts=["alpha", "alpha", " beta "],
            count_per_prompt=3,
        )
        items = _build_items(payload)
        self.assertEqual(len(items), 6)
        self.assertEqual([item["prompt"] for item in items], [
            "alpha", "alpha", "alpha", "beta", "beta", "beta",
        ])

    def test_batch_limit_is_enforced(self):
        payload = BatchCreate(
            kind="prompt_batch",
            model="gpt-image-2",
            size="1024x1024",
            prompts=[f"prompt-{index}" for index in range(501)],
            count_per_prompt=2,
        )
        with self.assertRaises(HTTPException) as context:
            _build_items(payload)
        self.assertEqual(context.exception.status_code, 400)
        self.assertIn("1000", context.exception.detail)


class WebApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = BatchStore(os.path.join(self.tmp.name, "web.sqlite3"))
        self.store.initialize()
        self.store_patch = patch.object(web_app, "store", self.store)
        self.manager_patch = patch.object(web_app, "manager")
        self.store_patch.start()
        self.mock_manager = self.manager_patch.start()
        self.client = TestClient(web_app.app)

    def tearDown(self):
        self.client.close()
        self.manager_patch.stop()
        self.store_patch.stop()
        self.tmp.cleanup()

    def test_config_exposes_fixed_capacity(self):
        response = self.client.get("/api/config")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["version"], "5.2.0-beta.1")
        self.assertTrue(response.json()["features"]["prompt_assistant"])
        limits = response.json()["limits"]
        self.assertEqual(limits["max_active_batches"], 2)
        self.assertEqual(limits["generation_concurrency_per_batch"], 5)
        self.assertEqual(limits["max_images_per_batch"], 1000)
        self.assertEqual(limits["video_concurrency_per_batch"], 2)
        self.assertEqual(limits["max_videos_per_batch"], 50)
        self.assertNotIn("max_reference_image_bytes", limits)
        models = response.json()["video_models"]
        self.assertNotIn("veo_3_1_fast_fl_hd", models)
        self.assertNotIn("grok-imagine-video-1.5-preview", models)
        self.assertNotIn("grok-video-1.5-special", models)

    def test_reference_fields_are_rejected(self):
        image_response = self.client.post("/api/batches", json={
            "kind": "quick",
            "model": "gpt-image-2",
            "size": "1024x1024",
            "prompt": "a small orange cat",
            "reference_urls": ["https://example.com/cat.png"],
        })
        self.assertEqual(image_response.status_code, 422)

        video_response = self.client.post("/api/video-batches", json={
            "model": "sora-2",
            "prompt": "a small orange cat",
            "seconds": 4,
            "size": "16:9",
            "reference_videos": ["https://example.com/cat.mp4"],
        })
        self.assertEqual(video_response.status_code, 422)

    def test_create_and_cancel_queued_batch(self):
        response = self.client.post("/api/batches", json={
            "kind": "quick",
            "model": "gpt-image-2",
            "size": "1024x1024",
            "prompt": "a small orange cat",
            "count_per_prompt": 3,
        })
        self.assertEqual(response.status_code, 200)
        batch = response.json()
        self.assertEqual(batch["total"], 3)
        self.assertEqual(batch["status"], "queued")
        self.mock_manager.submit.assert_called_once_with(batch["id"])

        cancelled = self.client.post(f"/api/batches/{batch['id']}/cancel")
        self.assertEqual(cancelled.status_code, 200)
        stored = self.store.get_batch(batch["id"], include_items=True)
        self.assertEqual(stored["status"], "cancelled")
        self.assertTrue(all(item["status"] == "cancelled" for item in stored["items"]))

    def test_create_seedance_video_batch(self):
        response = self.client.post("/api/video-batches", json={
            "model": "sd-2.0-special",
            "prompt": "电影感雨夜街道",
            "seconds": 7,
            "resolution": "1080p",
            "size": "16:9",
            "count_per_prompt": 2,
            "generate_audio": True,
        })
        self.assertEqual(response.status_code, 200, response.text)
        batch = response.json()
        self.assertEqual(batch["media_type"], "video")
        self.assertEqual(batch["total"], 2)
        self.assertEqual(batch["request"]["resolution"], "1080p")
        self.mock_manager.submit.assert_called_once_with(batch["id"])

        filtered = self.client.get("/api/batches?media_type=video")
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(len(filtered.json()["batches"]), 1)
        self.assertEqual(filtered.json()["batches"][0]["media_type"], "video")

    def test_prompt_file_import_can_feed_video_batch(self):
        imported = self.client.post(
            "/api/uploads/prompts",
            files={"file": (
                "video-prompts.txt",
                "云海中的帆船\n雨夜霓虹街道\n云海中的帆船\n",
                "text/plain",
            )},
        )
        self.assertEqual(imported.status_code, 200, imported.text)
        prompts = imported.json()["prompts"]
        self.assertEqual(prompts, ["云海中的帆船", "雨夜霓虹街道"])

        response = self.client.post("/api/video-batches", json={
            "model": "sora-2",
            "prompts": prompts,
            "seconds": 4,
            "size": "16:9",
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["total"], 2)

    def test_legacy_reference_batch_cannot_be_retried(self):
        batch_id = self.store.create_batch(
            "quick", "legacy", "gpt-image-2", "1024x1024",
            self.tmp.name,
            [{"prompt": "legacy", "references": ["old-reference.png"]}],
        )
        item = self.store.list_items(batch_id)[0]
        self.store.set_item_running(item["id"])
        self.store.finish_item(item["id"], "failed", error="legacy")
        self.store.refresh_counts(batch_id)
        self.store.set_batch_status(batch_id, "failed")

        response = self.client.post(f"/api/batches/{batch_id}/retry")
        self.assertEqual(response.status_code, 409)
        self.assertIn("取消参考素材", response.json()["detail"])
        self.mock_manager.submit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
