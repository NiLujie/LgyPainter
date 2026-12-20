import tempfile
import unittest
from pathlib import Path

from PIL import Image

from asset_store import AssetInUseError, AssetNotFoundError, AssetStore


class AssetStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = AssetStore(self.root / "assets", self.root / "assets.sqlite3")

    def tearDown(self):
        self.tmp.cleanup()

    def _stage_image(self, name: str = "shoe.png", color: str = "red") -> Path:
        path = self.store.staging_path(name)
        Image.new("RGB", (640, 480), color).save(path, "PNG")
        return path

    def test_import_generates_metadata_thumbnail_and_deduplicates(self):
        first, deduplicated = self.store.import_staged_file(
            self._stage_image(), "shoe.png", ["商品", "冬季"])
        self.assertFalse(deduplicated)
        self.assertEqual(first["kind"], "image")
        self.assertEqual((first["width"], first["height"]), (640, 480))
        self.assertEqual(first["thumbnail_status"], "generated")
        self.assertTrue(self.store.file_path(first["id"]).is_file())
        self.assertTrue(self.store.file_path(first["id"], thumbnail=True).is_file())

        second, deduplicated = self.store.import_staged_file(
            self._stage_image("same.png"), "same.png", ["新品"])
        self.assertTrue(deduplicated)
        self.assertEqual(second["id"], first["id"])
        self.assertEqual(second["tags"], ["商品", "冬季", "新品"])

    def test_list_filters_and_safe_deletion_respects_links(self):
        red, _ = self.store.import_staged_file(self._stage_image("red.png", "red"), "red.png", ["红色"])
        blue, _ = self.store.import_staged_file(self._stage_image("blue.png", "blue"), "blue.png", ["蓝色"])
        self.assertEqual(self.store.list_assets(tag="红色")["items"][0]["id"], red["id"])
        self.assertEqual(self.store.list_assets(query="blue")["items"][0]["id"], blue["id"])

        self.store.link_assets(job_id="job_abc123", batch_id="batch_01", asset_ids=[red["id"]])
        self.assertEqual(self.store.list_links(red["id"])[0]["job_id"], "job_abc123")
        with self.assertRaises(AssetInUseError):
            self.store.delete_asset(red["id"])
        self.store.delete_asset(blue["id"])
        with self.assertRaises(AssetNotFoundError):
            self.store.get_asset(blue["id"])

    def test_video_import_has_a_fast_placeholder_when_ffmpeg_is_unavailable(self):
        staged = self.store.staging_path("clip.mp4")
        staged.write_bytes(b"not-a-real-video")
        asset, _ = self.store.import_staged_file(staged, "clip.mp4")
        self.assertEqual(asset["kind"], "video")
        self.assertIn(asset["thumbnail_status"], {"generated", "placeholder"})
        self.assertTrue(self.store.file_path(asset["id"], thumbnail=True).is_file())

    def test_invalid_extension_is_rejected_without_retaining_staged_file(self):
        staged = self.store.staging_path("notes.txt")
        staged.write_text("not media", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "不支持的素材格式"):
            self.store.import_staged_file(staged, "notes.txt")
        self.assertTrue(staged.exists())
