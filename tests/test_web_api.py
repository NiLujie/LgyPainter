import os
import json
import tempfile
import unittest
import zipfile
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image

import app as web_app
from app import BatchCreate, _build_items
from asset_store import AssetStore
from batch_store import BatchStore
from version import APP_VERSION


class BatchPayloadTests(unittest.TestCase):
    def test_prompt_batch_deduplicates_and_expands(self):
        payload = BatchCreate(
            kind="prompt_batch",
            title="test prompts",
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
            title="limit test",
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
        self.asset_store = AssetStore(Path(self.tmp.name) / "assets", Path(self.tmp.name) / "assets.sqlite3")
        self.store_patch = patch.object(web_app, "store", self.store)
        self.manager_patch = patch.object(web_app, "manager")
        self.asset_store_patch = patch.object(web_app, "asset_store", self.asset_store)
        self.store_patch.start()
        self.mock_manager = self.manager_patch.start()
        self.asset_store_patch.start()
        self.client = TestClient(web_app.app)

    def tearDown(self):
        self.client.close()
        self.asset_store_patch.stop()
        self.manager_patch.stop()
        self.store_patch.stop()
        self.tmp.cleanup()

    def test_config_exposes_shared_pool_limits(self):
        response = self.client.get("/api/config")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["version"], APP_VERSION)
        self.assertTrue(response.json()["features"]["task_pagination"])
        self.assertTrue(response.json()["features"]["usage_statistics"])
        limits = response.json()["limits"]
        self.assertEqual(limits["max_active_batches"], web_app.MAX_ACTIVE_BATCHES)
        self.assertEqual(limits["global_generation_concurrency"], 0)
        self.assertIsNone(limits["generation_concurrency_per_batch"])
        self.assertEqual(limits["max_images_per_batch"], 1000)
        self.assertIsNone(limits["video_concurrency_per_batch"])
        self.assertEqual(limits["max_videos_per_batch"], 50)
        self.assertNotIn("max_reference_image_bytes", limits)
        models = response.json()["video_models"]
        self.assertEqual(len(models), 32)
        for retired in ("veo_3_1_fast", "grok-image-video-special", "KlingO3",
                        "sora-2", "sd-fast-special"):
            self.assertNotIn(retired, models)
        self.assertIn("grok-imagine-video-1.5-preview", models)
        self.assertEqual(models["gemini_omni_flash"]["credits"], 10)
        self.assertIn("¥0.1", models["gemini_omni_flash"]["price"])
        self.assertEqual(models["muse-video"]["family"], "Meta")
        self.assertEqual(models["sd-2.0-vip"]["resolution_prices"]["720p"], 52)
        for spec in models.values():
            capabilities = spec["input_capabilities"]
            self.assertEqual(capabilities["schema_version"], "1.0")
            self.assertIn(capabilities["verification_status"], {"declared", "verified", "unknown"})
            self.assertEqual(capabilities["transport"]["status"], "unknown")
            for media_type in ("images", "videos", "audios"):
                self.assertIn(capabilities[media_type]["status"], {
                    "declared", "verified", "unsupported", "unknown",
                })
        self.assertEqual(models["sd-2.5-720"]["input_capabilities"]["images"]["max_items"], 30)
        self.assertEqual(models["MiniMax-H3-g"]["input_capabilities"]["videos"]["max_items"], 3)
        image_models = response.json()["image_models"]
        self.assertEqual(len(image_models), 23)
        self.assertIn("Seedream5.5", image_models)
        self.assertEqual(image_models["gpt-image-2"]["credits"], 2.8)
        self.assertIn("¥0.028", image_models["gpt-image-2"]["price"])
        self.assertEqual(image_models["gpt-image-2"]["family"], "OpenAI")
        self.assertEqual(image_models["gpt-image-2-special"]["credits"], 4)
        for spec in image_models.values():
            self.assertEqual(spec["input_capabilities"]["schema_version"], "1.0")
            self.assertEqual(spec["input_capabilities"]["images"]["status"], "declared")

    def test_local_asset_api_imports_deduplicates_links_and_blocks_delete_when_used(self):
        image = BytesIO()
        Image.new("RGB", (32, 24), "green").save(image, "PNG")
        body = image.getvalue()
        first = self.client.post("/api/assets", files={
            "file": ("product.png", body, "image/png"),
        }, data={"tags": "商品,春季"})
        self.assertEqual(first.status_code, 200)
        asset = first.json()["asset"]
        self.assertEqual(asset["kind"], "image")
        self.assertEqual(asset["tags"], ["商品", "春季"])
        self.assertFalse(first.json()["deduplicated"])
        self.assertEqual(self.client.get(f"/api/assets/{asset['id']}/thumbnail").status_code, 200)

        duplicate = self.client.post("/api/assets", files={
            "file": ("duplicate.png", body, "image/png"),
        }, data={"tags": "复用"})
        self.assertTrue(duplicate.json()["deduplicated"])
        self.assertEqual(duplicate.json()["asset"]["id"], asset["id"])
        self.assertEqual(self.client.post(f"/api/assets/{asset['id']}/links", json={
            "job_id": "job_asset_test", "batch_id": "batch_asset_test",
        }).status_code, 200)
        self.assertEqual(self.client.delete(f"/api/assets/{asset['id']}").status_code, 409)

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
            "model": "gemini_omni_flash",
            "prompt": "a small orange cat",
            "seconds": 10,
            "size": "16:9",
            "reference_videos": ["https://example.com/cat.mp4"],
        })
        self.assertEqual(video_response.status_code, 422)

    def test_zip_prompt_bundle_imports_manifest_without_extracting_media(self):
        bundle = BytesIO()
        with zipfile.ZipFile(bundle, "w") as archive:
            archive.writestr("materials/reference.png", b"not imported by prompt endpoint")
            archive.writestr("jobs.jsonl", '{"prompt":"first image"}\n{"prompt":"second image"}\n')
        response = self.client.post("/api/uploads/prompts", files={
            "file": ("campaign.zip", bundle.getvalue(), "application/zip"),
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["prompts"], ["first image", "second image"])

    def test_image_batch_persists_selected_local_reference(self):
        image = BytesIO()
        Image.new("RGB", (16, 16), "purple").save(image, "PNG")
        imported = self.client.post("/api/assets", files={
            "file": ("reference.png", image.getvalue(), "image/png"),
        })
        self.assertEqual(imported.status_code, 200)
        asset = imported.json()["asset"]
        response = self.client.post("/api/batches", json={
            "kind": "quick", "title": "带参考图", "model": "gpt-image-2",
            "size": "1024x1024", "prompt": "a purple product still life",
            "input_assets": [{"asset_id": asset["id"], "kind": "image", "role": "reference"}],
        })
        self.assertEqual(response.status_code, 200)
        batch = self.store.get_batch(response.json()["id"], include_items=True)
        self.assertEqual(batch["items"][0]["input_assets"], [{
            "asset_id": asset["id"], "kind": "image", "role": "reference",
        }])
        self.assertEqual(self.asset_store.list_links(asset["id"])[0]["job_id"], batch["items"][0]["job_id"])

    def test_create_and_cancel_queued_batch(self):
        response = self.client.post("/api/batches", json={
            "kind": "quick",
            "title": "橘猫测试",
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

    def test_task_name_is_required_and_same_name_uses_one_project_directory(self):
        missing = self.client.post("/api/batches", json={
            "kind": "prompt_batch", "model": "gpt-image-2", "size": "1024x1024",
            "prompts": ["a product"],
        })
        self.assertEqual(missing.status_code, 422)

        response = self.client.post("/api/batches", json={
            "kind": "prompt_batch",
            "title": "秋季 / 产品概念图",
            "model": "gpt-image-2",
            "size": "1024x1024",
            "prompts": ["a warm product still life"],
        })
        self.assertEqual(response.status_code, 200)
        batch = response.json()
        output_dir = Path(batch["output_dir"])
        self.assertEqual(output_dir.parent.name, "秋季 产品概念图")
        self.assertEqual((output_dir / ".lgypainter-batch").read_text(), batch["id"])

        sibling = self.client.post("/api/batches", json={
            "kind": "prompt_batch",
            "title": "秋季 / 产品概念图",
            "model": "gpt-image-2",
            "size": "1024x1024",
            "prompts": ["a second product still life"],
        }).json()
        sibling_dir = Path(sibling["output_dir"])
        self.assertEqual(sibling_dir.parent, output_dir.parent)
        self.assertNotEqual(sibling_dir, output_dir)

    def test_custom_output_root_creates_a_safe_named_subdirectory_and_serves_result(self):
        output_root = Path(self.tmp.name) / "chosen-output"
        response = self.client.post("/api/batches", json={
            "kind": "prompt_batch",
            "title": "产品海报",
            "model": "gpt-image-2",
            "size": "1024x1024",
            "prompts": ["a polished product poster"],
            "output_root": str(output_root),
        })
        self.assertEqual(response.status_code, 200)
        batch = response.json()
        output_dir = Path(batch["output_dir"])
        self.assertEqual(output_dir.parent.parent, output_root.resolve())
        self.assertEqual(output_dir.parent.name, "产品海报")
        self.assertEqual((output_dir / ".lgypainter-batch").read_text(), batch["id"])
        item = self.store.list_items(batch["id"])[0]
        (output_dir / "0001_01.png").write_bytes(b"image-data")
        self.store.finish_item(item["id"], "succeeded", ["0001_01.png"])
        result = self.client.get(
            f"/api/batches/{batch['id']}/items/{item['id']}/results/0")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.content, b"image-data")

    def test_prompt_copy_and_preview_indexes_do_not_load_batch_media(self):
        batch_id = self.store.create_batch(
            "prompt_batch", "复用测试", "gpt-image-2", "1024x1024", self.tmp.name,
            [{"prompt": "first"}, {"prompt": "first"}, {"prompt": "second"}],
        )
        items = self.store.list_items(batch_id)
        self.store.set_item_running(items[0]["id"])
        self.store.finish_item(items[0]["id"], "succeeded", ["first.png"])
        self.store.set_item_running(items[2]["id"])
        self.store.finish_item(items[2]["id"], "succeeded", ["second.png", "second-2.png"])

        prompts = self.client.get(f"/api/batches/{batch_id}/prompts")
        self.assertEqual(prompts.status_code, 200)
        self.assertEqual(prompts.json()["prompts"], ["first", "second"])

        previews = self.client.get(f"/api/batches/{batch_id}/previews")
        self.assertEqual(previews.status_code, 200)
        self.assertEqual(previews.json()["media_type"], "image")
        self.assertEqual([item["position"] for item in previews.json()["items"]], [1, 3])
        self.assertEqual(previews.json()["items"][1]["result_paths"], ["second.png", "second-2.png"])

    def test_resubmit_creates_a_new_image_batch_from_failed_items(self):
        source_id = self.store.create_batch(
            "prompt_batch", "概念图", "gpt-image-2", "1024x1024", self.tmp.name,
            [{"prompt": "same prompt"}, {"prompt": "same prompt"}, {"prompt": "success"}],
        )
        items = self.store.list_items(source_id)
        for item in items[:2]:
            self.store.set_item_running(item["id"])
            self.store.finish_item(item["id"], "failed", error="provider error")
        self.store.set_item_running(items[2]["id"])
        self.store.finish_item(items[2]["id"], "succeeded", ["success.png"])
        self.store.refresh_counts(source_id)
        self.store.set_batch_status(source_id, "partial")

        response = self.client.post(f"/api/batches/{source_id}/resubmit", json={
            "title": "概念图 · 重试", "model": "gpt-image-2-special",
            "size": "1024x1024", "count_per_item": 2,
        })
        self.assertEqual(response.status_code, 200, response.text)
        created = response.json()
        self.assertNotEqual(created["id"], source_id)
        self.assertEqual(created["total"], 4)
        self.assertEqual(created["request"]["source_batch_id"], source_id)
        self.assertEqual(len(created["request"]["source_item_ids"]), 2)
        self.assertEqual(
            [item["prompt"] for item in self.store.list_items(created["id"])],
            ["same prompt", "same prompt", "same prompt", "same prompt"],
        )

    def test_resubmit_video_uses_new_parameters_and_records_source(self):
        source_id = self.store.create_batch(
            "video", "原视频", "gemini_omni_flash", "16:9", self.tmp.name,
            [{"prompt": "a night city", "options": {"seconds": 10, "size": "16:9"}}],
            media_type="video", request={"seconds": 10, "size": "16:9"},
        )
        item = self.store.list_items(source_id)[0]
        self.store.set_item_running(item["id"])
        self.store.finish_item(item["id"], "failed", error="provider error")
        self.store.refresh_counts(source_id)
        self.store.set_batch_status(source_id, "failed")

        response = self.client.post(f"/api/batches/{source_id}/resubmit", json={
            "title": "原视频 · 重试", "model": "sd-2.0-vip", "size": "16:9", "seconds": 7,
            "resolution": "1080p", "count_per_item": 1,
        })
        self.assertEqual(response.status_code, 200, response.text)
        created = response.json()
        self.assertEqual(created["media_type"], "video")
        self.assertEqual(created["request"]["source_batch_id"], source_id)
        self.assertEqual(created["request"]["resolution"], "1080p")
        self.assertIsNone(created["request"]["generate_audio"])

    def test_reveal_output_directory_is_windows_only_and_root_limited(self):
        output_root = Path(self.tmp.name) / "images"
        video_root = Path(self.tmp.name) / "videos"
        target = output_root / "task-output"
        target.mkdir(parents=True)
        batch_id = self.store.create_batch(
            "quick", "local output", "gpt-image-2", "1024x1024", str(target),
            [{"prompt": "one"}],
        )
        with patch.object(web_app, "OUTPUT_ROOT", output_root), \
             patch.object(web_app, "VIDEO_OUTPUT_ROOT", video_root), \
             patch.object(web_app, "ENABLE_REVEAL_OUTPUT_DIR", True), \
             patch.object(web_app.sys, "platform", "win32"), \
             patch.object(web_app.subprocess, "Popen") as popen:
            response = self.client.post(f"/api/batches/{batch_id}/reveal-output")
        self.assertEqual(response.status_code, 200, response.text)
        popen.assert_called_once_with(["explorer.exe", str(target.resolve())])

    def test_create_seedance_video_batch(self):
        response = self.client.post("/api/video-batches", json={
            "title": "雨夜街道",
            "model": "sd-2.0-vip",
            "prompt": "电影感雨夜街道",
            "seconds": 7,
            "resolution": "1080p",
            "size": "16:9",
            "count_per_prompt": 2,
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
            "title": "云海短片",
            "model": "gemini_omni_flash",
            "prompts": prompts,
            "seconds": 10,
            "size": "16:9",
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["total"], 2)

    def test_ordered_reference_rows_remain_distinct(self):
        ids = []
        for color in ("red", "blue"):
            image = BytesIO()
            Image.new("RGB", (8, 8), color).save(image, "PNG")
            result = self.client.post("/api/assets", files={"file": (f"{color}.png", image.getvalue(), "image/png")})
            ids.append(result.json()["asset"]["id"])
        for endpoint, payload in (
            ("/api/batches", {"kind":"prompt_batch", "title":"映射图", "model":"gpt-image-2", "size":"1024x1024"}),
            ("/api/video-batches", {"title":"映射视频", "model":"gemini_omni_flash", "size":"16:9", "seconds":10}),
        ):
            payload["rows"] = [{"prompt":"相同提示词", "images":ids}, {"prompt":"相同提示词", "images":list(reversed(ids))}]
            response = self.client.post(endpoint, json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            items = self.store.list_items(response.json()["id"])
            self.assertEqual([[ref["asset_id"] for ref in item["input_assets"]] for item in items], [ids, list(reversed(ids))])

    def test_preflight_validates_all_rows_without_creating_tasks(self):
        payload = {"kind":"prompt_batch", "title":"检查", "model":"gpt-image-2", "size":"1024x1024", "rows":[{"prompt":"第一条", "images":[]}, {"prompt":"第二条", "images":["asset:missing"]}]}
        result = self.client.post("/api/batches/validate", json=payload)
        self.assertEqual(result.status_code, 400)
        self.mock_manager.submit.assert_not_called()
        payload["rows"][1]["images"] = []
        result = self.client.post("/api/batches/validate", json=payload)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual([item["prompt"] for item in result.json()["items"]], ["第一条", "第二条"])
        self.mock_manager.submit.assert_not_called()

    def test_zip_resolves_ordered_paths_before_batch_creation(self):
        bundle = BytesIO()
        paths = ["pics/a.png", "pics/b.png"]
        rows = [{"prompt": "same", "images": names} for names in (paths, paths[::-1])]
        with zipfile.ZipFile(bundle, "w") as archive:
            archive.writestr("project/jobs.jsonl", "\n".join(map(json.dumps, rows)))
            for name, color in zip(paths, ("green", "blue")):
                buffer = BytesIO()
                Image.new("RGB", (8, 8), color).save(buffer, "PNG")
                archive.writestr("project/" + name, buffer.getvalue())
        imported = self.client.post("/api/uploads/prompts", files={"file": ("x.zip", bundle.getvalue())})
        self.assertEqual(imported.status_code, 200, imported.text)
        mapped = imported.json()["rows"]
        ids = mapped[0]["images"]
        self.assertEqual([self.asset_store.get_asset(i)["filename"] for i in ids], ["a.png", "b.png"])
        self.assertEqual(mapped[1]["images"], ids[::-1])
        for endpoint, payload in (
            ("/api/batches", {"kind":"prompt_batch", "title":"image", "model":"gpt-image-2", "size":"1024x1024"}),
            ("/api/video-batches", {"title":"video", "model":"gemini_omni_flash", "size":"16:9", "seconds":10}),
        ):
            for mode, items in (("reference", mapped), ("text", [{"prompt":"text","images":[]}])):
                result = self.client.post(endpoint, json={**payload, "rows":items})
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(result.json()["total"], len(items))
        for kind in ("image", "video"):
            for mode in ("text", "reference"):
                page = self.client.get(f"/api/batches?media_type={mode}_{kind}&status=queued").json()
                self.assertEqual(page["pagination"]["total"], 1)
                self.assertEqual(page["batches"][0]["media_type"], kind)
                self.assertEqual(page["batches"][0]["has_references"], mode == "reference")
        self.assertEqual(self.client.post("/api/assets/bulk-delete", json={"clear_all":True}).json(), {"deleted":0, "skipped":2})

    def test_bulk_removal_and_missing_zip_path(self):
        ids = []
        for color in ("red", "blue"):
            image = BytesIO()
            Image.new("RGB", (8, 8), color).save(image, "PNG")
            ids.append(self.client.post("/api/assets", files={"file": ("x.png", image.getvalue())}).json()["asset"]["id"])
        self.assertEqual(self.client.post("/api/assets/bulk-delete", json={"ids":ids[:1]}).json()["deleted"], 1)
        self.assertEqual(self.asset_store.asset_ids(), ids[1:])
        self.assertEqual(self.client.post("/api/assets/bulk-delete", json={"clear_all":True}).json()["deleted"], 1)
        bundle = BytesIO()
        with zipfile.ZipFile(bundle, "w") as archive:
            archive.writestr("jobs.jsonl", '{"prompt":"ok","images":["missing.png"]}')
        result = self.client.post("/api/uploads/prompts", files={"file": ("x.zip", bundle.getvalue())})
        self.assertEqual(result.status_code, 400)
        self.assertIn("missing.png", result.json()["detail"])
        self.assertFalse(self.asset_store.asset_ids())

    def test_zip_requires_paths_instead_of_asset_ids(self):
        bundle = BytesIO()
        with zipfile.ZipFile(bundle, "w") as archive:
            archive.writestr("jobs.jsonl", '{"prompt":"x","images":["asset:example"]}\n')
        response = self.client.post("/api/uploads/prompts", files={"file": ("x.zip", bundle.getvalue(), "application/zip")})
        self.assertEqual(response.status_code, 400)
        self.assertIn("直接导入 JSONL", response.json()["detail"])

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

    def test_task_list_and_detail_are_paginated(self):
        batch_ids = [self.store.create_batch(
            "quick", f"task-{index}", "gpt-image-2", "1024x1024", self.tmp.name,
            [{"prompt": f"prompt-{index}"} for _ in range(3)],
        ) for index in range(23)]
        listing = self.client.get("/api/batches?page=2&page_size=5")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(len(listing.json()["batches"]), 5)
        self.assertEqual(listing.json()["pagination"], {
            "page": 2, "page_size": 5, "total": 23, "pages": 5,
        })
        detail = self.client.get(f"/api/batches/{batch_ids[0]}?page=2&page_size=2")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(len(detail.json()["items"]), 1)
        self.assertEqual(detail.json()["items_pagination"]["pages"], 2)

    def test_finished_task_can_be_deleted_but_active_task_cannot(self):
        finished = self.store.create_batch(
            "quick", "done", "gpt-image-2", "1024x1024", self.tmp.name,
            [{"prompt": "done"}],
        )
        self.store.set_batch_status(finished, "completed")
        deleted = self.client.delete(f"/api/batches/{finished}")
        self.assertEqual(deleted.status_code, 200)
        self.assertIsNone(self.store.get_batch(finished))

        active = self.store.create_batch(
            "quick", "active", "gpt-image-2", "1024x1024", self.tmp.name,
            [{"prompt": "active"}],
        )
        blocked = self.client.delete(f"/api/batches/{active}")
        self.assertEqual(blocked.status_code, 409)

    def test_statistics_uses_existing_task_records(self):
        batch_id = self.store.create_batch(
            "quick", "statistics", "gpt-image-2", "1024x1024", self.tmp.name,
            [{"prompt": "one"}, {"prompt": "two"}],
        )
        items = self.store.list_items(batch_id)
        self.store.set_item_running(items[0]["id"])
        self.store.finish_item(items[0]["id"], "succeeded", ["one.png"])
        self.store.set_item_running(items[1]["id"])
        self.store.finish_item(items[1]["id"], "failed", error="failed")
        self.store.refresh_counts(batch_id)
        self.store.set_batch_status(batch_id, "partial")
        stats = self.client.get("/api/statistics?days=7")
        self.assertEqual(stats.status_code, 200)
        self.assertEqual(stats.json()["summary"]["requested"], 2)
        self.assertEqual(stats.json()["summary"]["succeeded"], 1)
        self.assertEqual(stats.json()["summary"]["success_rate"], 50.0)


if __name__ == "__main__":
    unittest.main()
