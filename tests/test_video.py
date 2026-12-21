import os
import tempfile
import unittest
from unittest.mock import Mock, patch

import generation_service
import video_client
from key_pool import KeyPool
from task_store import TaskStore
from video_models import build_video_payload


class VideoModelTests(unittest.TestCase):
    def test_seedance_payload_places_resolution_at_top_level(self):
        payload = build_video_payload(
            model="sd-2.0-vip", prompt="slow camera push", seconds=7,
            resolution="1080p", size="16:9",
        )
        self.assertEqual(payload["resolution"], "1080p")
        self.assertNotIn("extra", payload)
        self.assertNotIn("images", payload)

    def test_seedance_duration_uses_current_catalog_range(self):
        with self.assertRaisesRegex(ValueError, "4–15"):
            build_video_payload(
                model="sd-2.0-vip", prompt="test", seconds=3,
                resolution="720p", size="16:9",
            )

    def test_retired_models_are_not_available(self):
        for model in (
            "veo_3_1_fast_fl_hd",
            "KlingO3",
            "sora-2",
        ):
            with self.assertRaisesRegex(ValueError, "不支持"):
                build_video_payload(
                    model=model, prompt="test", seconds=10, size="16:9")

    def test_standard_model_rejects_seedance_options(self):
        with self.assertRaisesRegex(ValueError, "Seedance"):
            build_video_payload(
                model="gemini_omni_flash", prompt="test", seconds=10, size="16:9",
                generate_audio=True,
            )

    def test_current_catalog_model_payload(self):
        payload = build_video_payload(
            model="muse-video", prompt="test", seconds=12, size="16:9", resolution="720p",
        )
        self.assertEqual(payload["resolution"], "720p")
        self.assertEqual(payload["seconds"], 12)

    def test_reference_media_is_preserved_for_standard_video_models(self):
        payload = build_video_payload(
            model="gemini_omni_flash", prompt="test", seconds=10, size="16:9",
            images=["data:image/png;base64,AA=="], videos=["data:video/mp4;base64,AA=="],
        )
        self.assertEqual(payload["images"], ["data:image/png;base64,AA=="])
        self.assertEqual(payload["videos"], ["data:video/mp4;base64,AA=="])

    def test_resolution_priced_model_requires_resolution(self):
        with self.assertRaisesRegex(ValueError, "分辨率"):
            build_video_payload(
                model="SD-2.5", prompt="test", seconds=10, size="16:9")

    def test_token_priced_seedance_model_accepts_documented_base_parameters(self):
        payload = build_video_payload(
            model="sd-2.0-g", prompt="test", seconds=10, size="16:9")
        self.assertEqual(payload["model"], "sd-2.0-g")

class VideoClientTests(unittest.TestCase):
    def test_submit_reads_task_id(self):
        response = Mock(status_code=200)
        response.json.return_value = {"task_id": "task-video", "status": "queued"}
        with patch.object(video_client.requests, "post", return_value=response) as request:
            task_id = video_client.submit_video_task(
                "secret", {"model": "gemini_omni_flash", "prompt": "test"})
        self.assertEqual(task_id, "task-video")
        self.assertEqual(request.call_args.kwargs["headers"]["Authorization"], "Bearer secret")

    def test_poll_uses_documented_statuses(self):
        with patch.object(video_client, "query_video_task", side_effect=[
            {"status": "queued", "progress": 0},
            {"status": "in_progress", "progress": 50},
            {"status": "completed", "progress": 100},
        ]), patch.object(video_client.time, "sleep"):
            result = video_client.poll_video_task("secret", "task-video")
        self.assertEqual(result["status"], "completed")


class ManagedVideoLifecycleTests(unittest.TestCase):
    def test_video_uses_same_key_for_submit_poll_and_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            pool = KeyPool(["video-key"])
            store = TaskStore(os.path.join(tmp, "tasks.sqlite3"))
            used = []

            def submit(key, _payload):
                used.append(("submit", key))
                return "task-video"

            def poll(key, _task_id):
                used.append(("poll", key))
                return {"status": "completed"}

            def fetch(key, _task_id, _save_dir):
                used.append(("fetch", key))
                return os.path.join(tmp, "video.mp4")

            with patch.object(generation_service, "key_pool", pool), \
                 patch.object(generation_service, "task_store", store), \
                 patch.object(generation_service, "submit_video_task", side_effect=submit), \
                 patch.object(generation_service, "poll_video_task", side_effect=poll), \
                 patch.object(generation_service, "fetch_video_result", side_effect=fetch):
                task_id, results, _ = generation_service.generate_video_and_wait(
                    {"model": "gemini_omni_flash", "prompt": "test"}, tmp)

            self.assertEqual(task_id, "task-video")
            self.assertEqual(len(results), 1)
            self.assertEqual({key for _, key in used}, {"video-key"})
            self.assertEqual(pool.snapshot()[0]["inflight"], 0)


if __name__ == "__main__":
    unittest.main()
