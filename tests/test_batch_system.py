import os
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import batch_manager
from batch_manager import BatchManager
from batch_store import BatchStore
from config import MAX_ACTIVE_BATCHES
from key_pool import KeyPool


class BatchStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = BatchStore(os.path.join(self.tmp.name, "batches.sqlite3"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_batch_lifecycle_and_retry(self):
        batch_id = self.store.create_batch(
            "quick", "test", "model", "size", self.tmp.name,
            [{"prompt": "one"}, {"prompt": "two"}],
        )
        items = self.store.list_items(batch_id)
        self.store.set_batch_status(batch_id, "running")
        self.store.set_item_running(items[0]["id"])
        self.store.finish_item(items[0]["id"], "succeeded", ["one.png"])
        self.store.set_item_running(items[1]["id"])
        self.store.finish_item(items[1]["id"], "failed", error="boom")
        counts = self.store.refresh_counts(batch_id)
        self.assertEqual(counts, {"succeeded": 1, "failed": 1, "cancelled": 0})
        self.assertEqual(self.store.retry_failed(batch_id), 1)
        retried = self.store.list_items(batch_id, ["pending"])
        self.assertEqual(len(retried), 1)
        self.assertEqual(retried[0]["prompt"], "two")

    def test_cancel_only_marks_pending_items(self):
        batch_id = self.store.create_batch(
            "quick", "test", "model", "size", self.tmp.name,
            [{"prompt": "one"}, {"prompt": "two"}],
        )
        running, _pending = self.store.list_items(batch_id)
        self.store.set_batch_status(batch_id, "running")
        self.store.set_item_running(running["id"])
        self.assertTrue(self.store.request_cancel(batch_id))
        self.store.cancel_pending_items(batch_id)
        statuses = [item["status"] for item in self.store.list_items(batch_id)]
        self.assertEqual(statuses, ["running", "cancelled"])

    def test_cancelled_pending_item_cannot_be_started_by_stale_worker(self):
        batch_id = self.store.create_batch("quick", "stop", "model", "size", self.tmp.name,
                                          [{"prompt": "one"}])
        item = self.store.list_items(batch_id)[0]
        self.store.request_cancel(batch_id)
        self.assertFalse(self.store.set_item_running(item["id"]))
        self.store.cancel_pending_items(batch_id)
        self.assertFalse(self.store.set_item_running(item["id"]))
        self.assertEqual(self.store.list_items(batch_id)[0]["status"], "cancelled")

    def test_interrupted_video_resumes_existing_provider_task(self):
        batch_id = self.store.create_batch(
            "video", "resume", "gemini_omni_flash", "16:9", self.tmp.name,
            [{"prompt": "video", "options": {"seconds": 10}}],
            media_type="video", request={"seconds": 10},
        )
        item = self.store.list_items(batch_id)[0]
        self.store.set_batch_status(batch_id, "running")
        self.store.set_item_running(item["id"])
        self.store.bind_provider_task(item["id"], "provider-video", "key-bound")

        self.store.recover_interrupted()

        batch = self.store.get_batch(batch_id, include_items=True)
        self.assertEqual(batch["status"], "queued")
        self.assertEqual(batch["items"][0]["status"], "pending")
        self.assertEqual(batch["items"][0]["provider_task_id"], "provider-video")
        self.assertEqual(batch["items"][0]["key_id"], "key-bound")


class BatchConcurrencyTests(unittest.TestCase):
    def test_key_lease_remains_busy_until_submitted_request_finishes_after_cancel(self):
        import generation_service
        from task_store import TaskStore
        with tempfile.TemporaryDirectory() as tmp:
            store = BatchStore(os.path.join(tmp, "batches.sqlite3"))
            bid = store.create_batch("quick", "stop", "model", "size", tmp,
                                     [{"prompt": "one"}, {"prompt": "two"}])
            pool = KeyPool(["fake-test-key"])
            manager = BatchManager(store)
            def poll(*args):
                store.request_cancel(bid)
                store.cancel_pending_items(bid)
                self.assertEqual(pool.snapshot()[0]["inflight"], 1)
            try:
                with patch.object(batch_manager, "key_pool", pool), \
                     patch.object(generation_service, "key_pool", pool), \
                     patch.object(generation_service, "task_store", TaskStore(os.path.join(tmp, "tasks.sqlite3"))), \
                     patch.object(generation_service, "submit_task", return_value="provider-test"), \
                     patch.object(generation_service, "poll_task", side_effect=poll), \
                     patch.object(generation_service, "fetch_results", return_value=(["test-result"], "ok")), \
                     patch.object(manager, "_materialize_results", return_value=["test.png"]):
                    manager._run_batch(bid)
                self.assertEqual(pool.snapshot()[0]["inflight"], 0)
                self.assertEqual(pool.snapshot()[0]["successes"], 1)
                self.assertEqual(store.get_batch(bid)["succeeded"], 1)
                self.assertEqual(store.get_batch(bid)["cancelled"], 1)
            finally:
                manager.shutdown()

    def test_cancel_during_slot_wait_marks_remaining_items_and_releases_slots(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = BatchStore(os.path.join(tmp, "batches.sqlite3"))
            bid = store.create_batch("quick", "stop", "model", "size", tmp,
                                     [{"prompt": "one"}, {"prompt": "two"}])
            manager = BatchManager(store)
            def cancel_while_acquiring(*args, **kwargs):
                store.request_cancel(bid)
                return False
            try:
                with patch.object(manager._slots, "acquire", side_effect=cancel_while_acquiring):
                    manager._run_batch(bid)
                self.assertEqual(store.get_batch(bid)["cancelled"], 2)
                self.assertEqual(store.get_batch(bid)["status"], "cancelled")
                self.assertEqual(manager.status()["global_running"], 0)
            finally:
                manager.shutdown()

    def test_configured_capacity_allows_five_shared_batches(self):
        self.assertGreaterEqual(MAX_ACTIVE_BATCHES, 1)
        self.assertLessEqual(MAX_ACTIVE_BATCHES, 5)

    def test_one_batch_can_use_all_available_key_capacity(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = BatchStore(os.path.join(tmp, "batches.sqlite3"))
            batch_id = store.create_batch(
                "quick", "concurrency", "model", "size", tmp,
                [{"prompt": f"prompt {index}"} for index in range(12)],
            )
            manager = BatchManager(store)
            active = 0
            peak = 0
            lock = threading.Lock()
            first_wave_ready = threading.Event()

            def fake_generate(_model, _prompt, _size, _save_dir,
                              on_submitted=None, **_kwargs):
                nonlocal active, peak
                with lock:
                    active += 1
                    peak = max(peak, active)
                    if active == 10:
                        first_wave_ready.set()
                if on_submitted:
                    on_submitted(f"provider-{threading.get_ident()}", "key-test")
                self.assertTrue(first_wave_ready.wait(10), "scheduler did not fill ten slots")
                with lock:
                    active -= 1
                return "provider", ["fake-result"], "ok"

            with patch.object(batch_manager, "key_pool", KeyPool([f"key-{i}" for i in range(10)])), \
                 patch.object(batch_manager, "generate_and_wait", side_effect=fake_generate), \
                 patch.object(BatchManager, "_materialize_results", return_value=["result.png"]):
                manager.submit(batch_id)
                deadline = time.time() + 15
                while time.time() < deadline:
                    status = store.get_batch(batch_id)["status"]
                    if status in {"completed", "failed", "partial"}:
                        break
                    time.sleep(0.02)
                else:
                    self.fail("batch did not finish")

            manager.shutdown()
            self.assertEqual(store.get_batch(batch_id)["status"], "completed")
            self.assertLessEqual(peak, 10)
            self.assertEqual(peak, 10)

    def test_legacy_reference_task_fails_without_submission(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = BatchStore(os.path.join(tmp, "legacy.sqlite3"))
            batch_id = store.create_batch(
                "quick", "legacy", "model", "size", tmp,
                [{"prompt": "old task", "references": ["old-reference.png"]}],
            )
            manager = BatchManager(store)
            with patch.object(batch_manager, "key_pool", KeyPool(["key-1"])), \
                 patch.object(batch_manager, "generate_and_wait") as generate:
                manager.submit(batch_id)
                deadline = time.time() + 5
                while time.time() < deadline:
                    if store.get_batch(batch_id)["status"] in {"failed", "partial"}:
                        break
                    time.sleep(0.02)
                else:
                    self.fail("legacy batch did not finish")

            manager.shutdown()
            generate.assert_not_called()
            item = store.list_items(batch_id)[0]
            self.assertEqual(item["status"], "failed")
            self.assertIn("取消参考素材", item["error"])

    def test_submitted_legacy_video_can_finish_without_resubmission(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = BatchStore(os.path.join(tmp, "legacy-video.sqlite3"))
            batch_id = store.create_batch(
                "video", "legacy video", "gemini_omni_flash", "16:9", tmp,
                [{
                    "prompt": "old submitted video",
                    "references": ["old-reference.png"],
                    "options": {"seconds": 10},
                }],
                media_type="video", request={"seconds": 10},
            )
            item = store.list_items(batch_id)[0]
            store.bind_provider_task(item["id"], "provider-video", "key-bound")
            manager = BatchManager(store)

            # The scheduler needs capacity even when the provider call is mocked.
            # Never rely on the developer's .env Key pool (CI has no credentials).
            with patch.object(batch_manager, "key_pool", KeyPool(["test-resume-key"])), \
                 patch.object(batch_manager, "resume_video_and_wait",
                              return_value=("provider-video", ["remote.mp4"], "ok")) as resume, \
                 patch.object(batch_manager, "generate_video_and_wait") as submit, \
                 patch.object(BatchManager, "_materialize_results",
                              return_value=["result.mp4"]):
                manager.submit(batch_id)
                deadline = time.time() + 5
                while time.time() < deadline:
                    if store.get_batch(batch_id)["status"] in {"completed", "failed", "partial"}:
                        break
                    time.sleep(0.02)
                else:
                    self.fail("legacy video batch did not finish")

            manager.shutdown()
            resume.assert_called_once()
            submit.assert_not_called()
            self.assertEqual(store.get_batch(batch_id)["status"], "completed")

    def test_video_batch_uses_available_key_capacity(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = BatchStore(os.path.join(tmp, "video.sqlite3"))
            batch_id = store.create_batch(
                "video", "video concurrency", "gemini_omni_flash", "16:9", tmp,
                [{"prompt": f"video {index}", "options": {"seconds": 10}}
                 for index in range(6)],
                media_type="video", request={"seconds": 10},
            )
            manager = BatchManager(store)
            active = 0
            peak = 0
            lock = threading.Lock()
            first_wave_ready = threading.Barrier(6, timeout=10)

            def fake_video(_payload, _save_dir, on_submitted=None):
                nonlocal active, peak
                with lock:
                    active += 1
                    peak = max(peak, active)
                if on_submitted:
                    on_submitted(f"video-{threading.get_ident()}", "key-test")
                first_wave_ready.wait()
                with lock:
                    active -= 1
                return "video", [os.path.join(tmp, "result.mp4")], "ok"

            with patch.object(batch_manager, "key_pool", KeyPool([f"key-{i}" for i in range(10)])), \
                 patch.object(batch_manager, "generate_video_and_wait", side_effect=fake_video), \
                 patch.object(BatchManager, "_materialize_results", return_value=["result.mp4"]):
                manager.submit(batch_id)
                deadline = time.time() + 15
                while time.time() < deadline:
                    if store.get_batch(batch_id)["status"] in {"completed", "failed", "partial"}:
                        break
                    time.sleep(0.02)
                else:
                    self.fail("video batch did not finish")

            manager.shutdown()
            self.assertEqual(store.get_batch(batch_id)["status"], "completed")
            self.assertEqual(peak, 6)


if __name__ == "__main__":
    unittest.main()
