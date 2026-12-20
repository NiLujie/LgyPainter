import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from asset_store import AssetStore
from pipeline_preflight import PipelinePreflightError, preflight_jobs


class PipelinePreflightTests(unittest.TestCase):
    def test_reference_plan_validates_assets_but_blocks_unverified_transport(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "reference.png"
            store = AssetStore(root / "assets", root / "assets.sqlite3")
            Image.new("RGB", (1, 1), "white").save(source)
            asset, _ = store.import_staged_file(source, "reference.png")
            job = {
                "schema_version": "1.0", "job_id": "job_pipeline_reference_001",
                "media_type": "image", "model": "image-model", "prompt": "a cat",
                "input_assets": [{"asset_id": asset["id"], "kind": "image", "role": "reference"}],
                "parameters": {}, "output": {}, "tags": [], "source": "pipeline",
            }
            result = preflight_jobs(
                json.dumps(job), image_models={"image-model": {
                    "label": "Image Model", "input_capabilities": {
                        "transport": {"status": "unknown"},
                        "images": {"status": "declared", "max_items": 1},
                        "videos": {"status": "unsupported"}, "audios": {"status": "unsupported"},
                    },
                }}, video_models={}, get_asset=store.get_asset)
            self.assertEqual(result["job_count"], 1)
            self.assertFalse(result["ready_for_submission"])
            self.assertTrue(result["blocked"])

    def test_jsonl_rejects_duplicate_jobs(self):
        row = {"schema_version": "1.0", "job_id": "job_duplicate_001", "media_type": "image",
               "model": "model", "prompt": "a cat", "input_assets": [], "parameters": {},
               "output": {}, "tags": [], "source": "pipeline"}
        with self.assertRaises(PipelinePreflightError):
            preflight_jobs(json.dumps(row) + "\n" + json.dumps(row), image_models={}, video_models={}, get_asset=lambda _: {})
