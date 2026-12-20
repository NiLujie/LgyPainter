import tempfile
import unittest

from pydantic import ValidationError

from batch_store import BatchStore
from task_schema import AssetReference, GenerationJob, build_generation_job


class TaskSchemaTests(unittest.TestCase):
    def test_text_only_job_has_stable_schema_and_generated_job_id(self):
        job = build_generation_job(
            media_type="image", model="gpt-image-2", prompt="  studio cat  ",
            parameters={"size": "1024x1024"}, output={"count": 1},
        )
        self.assertEqual(job["schema_version"], "1.0")
        self.assertTrue(job["job_id"].startswith("job_"))
        self.assertEqual(job["prompt"], "studio cat")
        self.assertEqual(job["input_assets"], [])

    def test_asset_reference_rejects_paths_and_duplicate_roles(self):
        with self.assertRaises(ValidationError):
            AssetReference(asset_id="../../picture.png", kind="image")
        reference = AssetReference(asset_id="asset:product-01", kind="image")
        with self.assertRaises(ValidationError):
            GenerationJob(
                media_type="video", model="muse-video", prompt="animate it",
                input_assets=[reference, reference],
            )

    def test_store_preserves_versioned_job_and_asset_references(self):
        with tempfile.TemporaryDirectory() as directory:
            store = BatchStore(f"{directory}/tasks.sqlite3")
            job = build_generation_job(
                media_type="video", model="muse-video", prompt="slow pan",
                parameters={"seconds": 5},
                input_assets=[AssetReference(asset_id="asset:shoe-01", kind="image")],
            )
            batch_id = store.create_batch(
                "video", "reference test", "muse-video", "16:9", directory,
                [{
                    "job_id": job["job_id"], "job": job, "prompt": job["prompt"],
                    "options": job["parameters"], "input_assets": job["input_assets"],
                }],
                media_type="video",
            )
            item = store.list_items(batch_id)[0]
            self.assertEqual(item["id"], job["job_id"])
            self.assertEqual(item["job_id"], job["job_id"])
            self.assertEqual(item["job"]["schema_version"], "1.0")
            self.assertEqual(item["input_assets"][0]["asset_id"], "asset:shoe-01")
