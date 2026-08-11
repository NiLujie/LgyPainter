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
            model="sd-2.0-special", prompt="slow camera push", seconds=7,
            resolution="1080p", size="9:16", images=["data:image/png;base64,abc"],
            reference_mode="media",
            reference_videos=["https://example.com/reference.mp4"],
            reference_audios=["https://example.com/reference.mp3"],
            generate_audio=True,
        )
        self.assertEqual(payload["resolution"], "1080p")
        self.assertNotIn("resolution", payload["extra"])
        self.assertTrue(payload["extra"]["generate_audio"])

    def test_seedance_rejects_more_than_twelve_total_references(self):
        with self.assertRaisesRegex(ValueError, "合计最多 12"):
            build_video_payload(
                model="sd-fast-special", prompt="test", seconds=4,
                resolution="720p", images=[f"image-{i}" for i in range(8)],
                reference_videos=[f"https://example.com/{i}.mp4" for i in range(3)],
                reference_audios=[f"https://example.com/{i}.mp3" for i in range(2)],
            )

    def test_grok_preview_requires_exactly_one_image(self):
        with self.assertRaisesRegex(ValueError, "至少需要 1"):
            build_video_payload(
                model="grok-imagine-video-1.5-preview", prompt="test",
                seconds=10, size="1280x720",
            )

    def test_standard_model_rejects_seedance_options(self):
        with self.assertRaisesRegex(ValueError, "Seedance"):
            build_video_payload(
                model="sora-2", prompt="test", seconds=4, size="16:9",
                generate_audio=True,
            )

    def test_seedance_reference_media_requires_https(self):
        with self.assertRaisesRegex(ValueError, "HTTPS URL"):
            build_video_payload(
                model="sd-2.0-special", prompt="test", seconds=4,
                resolution="720p", reference_videos=["http://example.com/video.mp4"],
            )


class VideoClientTests(unittest.TestCase):
    def test_submit_reads_task_id(self):
        response = Mock(status_code=200)
        response.json.return_value = {"task_id": "task-video", "status": "queued"}
        with patch.object(video_client.requests, "post", return_value=response) as request:
            task_id = video_client.submit_video_task(
                "secret", {"model": "sora-2", "prompt": "test"})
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
                    {"model": "sora-2", "prompt": "test"}, tmp)

            self.assertEqual(task_id, "task-video")
            self.assertEqual(len(results), 1)
            self.assertEqual({key for _, key in used}, {"video-key"})
            self.assertEqual(pool.snapshot()[0]["inflight"], 0)


if __name__ == "__main__":
    unittest.main()
