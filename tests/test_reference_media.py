import tempfile
import unittest
from pathlib import Path

from PIL import Image

from asset_store import AssetStore
from reference_media import resolve_reference_assets


class ReferenceMediaTests(unittest.TestCase):
    def test_resolves_managed_image_to_data_uri_without_persisting_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = AssetStore(Path(tmp) / "assets", Path(tmp) / "assets.sqlite3")
            staged = store.staging_path("reference.png")
            Image.new("RGB", (8, 8), "orange").save(staged, "PNG")
            asset, _ = store.import_staged_file(staged, "reference.png")
            media = resolve_reference_assets(store, [{
                "asset_id": asset["id"], "kind": "image", "role": "reference",
            }])
            self.assertTrue(media["images"][0].startswith("data:image/png;base64,"))
            self.assertEqual(media["videos"], [])
