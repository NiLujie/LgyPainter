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

    def test_reference_batch_expands_each_reference(self):
        payload = BatchCreate(
            kind="reference_batch",
            model="gpt-image-2",
            size="1024x1024",
            prompt="watercolor",
            reference_urls=["https://example.com/a.png", "https://example.com/b.png"],
            count_per_prompt=2,
        )
        items = _build_items(payload)
        self.assertEqual(len(items), 4)
        self.assertEqual(items[0]["references"], ["https://example.com/a.png"])
        self.assertEqual(items[-1]["references"], ["https://example.com/b.png"])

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
        limits = response.json()["limits"]
        self.assertEqual(limits["max_active_batches"], 2)
        self.assertEqual(limits["generation_concurrency_per_batch"], 5)
        self.assertEqual(limits["max_images_per_batch"], 1000)
        self.assertEqual(limits["video_concurrency_per_batch"], 2)
        self.assertEqual(limits["max_videos_per_batch"], 50)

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


if __name__ == "__main__":
    unittest.main()
