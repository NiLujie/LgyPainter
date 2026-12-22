import os
import tempfile
import unittest
from unittest.mock import Mock, patch

import generation_service
import api_client
from api_client import APIError
from key_pool import KeyPool, KeyPoolError
from task_store import TaskStore


class KeyPoolTests(unittest.TestCase):
    def test_rotates_by_least_acquired(self):
        pool = KeyPool(["key-a", "key-b"])
        first = pool.acquire()
        first_id = first.key_id
        first.release()
        second = pool.acquire()
        self.assertNotEqual(first_id, second.key_id)
        second.release()

    def test_unauthorized_key_is_disabled(self):
        pool = KeyPool(["key-a", "key-b"])
        lease = pool.acquire()
        disabled_id = lease.key_id
        lease.release(False, APIError("unauthorized", status_code=401))
        states = {item["key_id"]: item for item in pool.snapshot()}
        self.assertFalse(states[disabled_id]["enabled"])

    def test_unknown_bound_key_fails_immediately(self):
        pool = KeyPool(["key-a"])
        with self.assertRaises(KeyPoolError):
            pool.acquire(timeout=10, key_id="key-missing")

    def test_usable_capacity_excludes_cooled_and_disabled_keys(self):
        pool = KeyPool(["key-a", "key-b"])
        self.assertEqual(pool.usable_capacity(), 2)
        lease = pool.acquire()
        lease.release(False, APIError("limited", status_code=429, retry_after=60))
        self.assertEqual(pool.usable_capacity(), 1)


class TaskStoreTests(unittest.TestCase):
    def test_binding_survives_new_store_instance(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "tasks.sqlite3")
            TaskStore(path).bind("task-1", "key-1")
            self.assertEqual(TaskStore(path).get_key_id("task-1"), "key-1")


class ImageApiContractTests(unittest.TestCase):
    def test_reference_is_uploaded_with_same_key_and_sent_as_file_id(self):
        upload = Mock(status_code=200)
        upload.json.return_value = {"file_id": "file_reference"}
        response = Mock(status_code=200)
        response.json.return_value = {"task_id": "provider-image"}
        with patch.object(api_client.requests, "post", side_effect=[upload, response]) as request:
            result = api_client.submit_task(
                "secret", "gpt-image-2", "a studio product photo", "1024x1024",
                references=["data:image/png;base64,AA=="],
            )
        self.assertEqual(result.task_id, "provider-image")
        self.assertTrue(request.call_args_list[0].args[0].endswith("/v1/files"))
        self.assertEqual(request.call_args_list[0].kwargs["headers"]["Authorization"], "Bearer secret")
        self.assertEqual(request.call_args_list[0].kwargs["data"]["file"], "data:image/png;base64,AA==")
        self.assertEqual(request.call_args_list[1].kwargs["json"]["images"], ["file_reference"])


class GenerationServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_pool = generation_service.key_pool
        self.old_store = generation_service.task_store
        generation_service.key_pool = KeyPool(["key-a", "key-b"])
        generation_service.task_store = TaskStore(
            os.path.join(self.tmp.name, "tasks.sqlite3")
        )
        generation_service._next_retry_at = 0.0

    def tearDown(self):
        generation_service.key_pool = self.old_pool
        generation_service.task_store = self.old_store
        self.tmp.cleanup()

    def test_generation_uses_one_key_for_full_lifecycle(self):
        used_keys = []

        def submit(key, *_args, **_kwargs):
            used_keys.append(("submit", key))
            return "task-1"

        def poll(key, _task_id):
            used_keys.append(("poll", key))
            return {"status": "completed"}

        def fetch(key, _task_id, _save_dir):
            used_keys.append(("fetch", key))
            return ["https://example.test/image.png"], "ok"

        with patch.object(generation_service, "submit_task", side_effect=submit), \
             patch.object(generation_service, "poll_task", side_effect=poll), \
             patch.object(generation_service, "fetch_results", side_effect=fetch):
            task_id, images, _ = generation_service.generate_and_wait(
                "model", "prompt", "1024x1024"
            )

        self.assertEqual(task_id, "task-1")
        self.assertEqual(len(images), 1)
        self.assertEqual({key for _, key in used_keys}, {"key-a"})
        self.assertIsNotNone(generation_service.task_store.get_key_id("task-1"))

    def test_submit_retries_with_another_key_after_401(self):
        attempted = []

        def submit(key, *_args, **_kwargs):
            attempted.append(key)
            if key == "key-a":
                raise APIError("unauthorized", status_code=401)
            return "task-2"

        with patch.object(generation_service, "submit_task", side_effect=submit), \
             patch.object(generation_service.time, "sleep") as sleep, \
             patch.object(generation_service.random, "uniform", return_value=0):
            task_id = generation_service.submit_managed_task(
                "model", "prompt", "1024x1024"
            )

        self.assertEqual(task_id, "task-2")
        self.assertEqual(attempted, ["key-a", "key-b"])
        self.assertFalse(generation_service.key_pool.snapshot()[0]["enabled"])
        sleep.assert_called_once()
        self.assertGreaterEqual(sleep.call_args.args[0], 1.9)

    def test_submission_callback_failure_releases_key(self):
        def fail_callback(*_args):
            raise RuntimeError("local persistence failed")

        with patch.object(generation_service, "submit_task", return_value="task-3"):
            with self.assertRaisesRegex(RuntimeError, "local persistence failed"):
                generation_service.generate_and_wait(
                    "model", "prompt", "1024x1024",
                    on_submitted=fail_callback,
                )

        state = generation_service.key_pool.snapshot()[0]
        self.assertEqual(state["inflight"], 0)
        self.assertEqual(state["failures"], 1)

    def test_synchronous_image_response_skips_polling(self):
        with patch.object(generation_service, "submit_task", return_value=api_client.ImageSubmission(
                data=[{"url": "https://example.test/image.png"}])) as submit, \
             patch.object(generation_service, "poll_task") as poll, \
             patch.object(generation_service, "fetch_results") as fetch:
            task_id, images, message = generation_service.generate_and_wait(
                "model", "prompt", "1024x1024")
        self.assertTrue(task_id.startswith("sync_"))
        self.assertEqual(images, ["https://example.test/image.png"])
        self.assertIn("同步", message)
        submit.assert_called_once()
        poll.assert_not_called()
        fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
