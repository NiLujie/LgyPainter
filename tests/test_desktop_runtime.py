import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from desktop_runtime import (
    DESKTOP_VERSION,
    DesktopConfigError,
    apply_environment,
    load_config,
    normalize_config,
    save_config,
)
from desktop_setup import parse_keys


class DesktopRuntimeTests(unittest.TestCase):
    def test_normalize_config_deduplicates_keys_and_bounds_runtime(self):
        config = normalize_config({
            "api": {"keys": [" key-a ", "key-a", "key-b", ""]},
            "runtime": {
                "max_active_batches": 99,
                "global_generation_concurrency": 999,
            },
        })
        self.assertEqual(config["api"]["keys"], ["key-a", "key-b"])
        self.assertEqual(config["runtime"], {
            "max_active_batches": 5,
            "global_generation_concurrency": 100,
        })

    def test_normalize_config_rejects_non_list_keys(self):
        with self.assertRaises(DesktopConfigError):
            normalize_config({"api": {"keys": "key-a"}})

    def test_save_and_load_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "config.yaml"
            saved = save_config({"api": {"keys": ["key-a"]}}, target)
            self.assertEqual(saved, target)
            self.assertEqual(load_config(target)["api"]["keys"], ["key-a"])

    def test_apply_environment_uses_user_data_paths(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
                os.environ, {"LGP_DESKTOP_DOCUMENTS_DIR": str(Path(tmp) / "Documents")}, clear=False):
            values = apply_environment({"api": {"keys": ["key-a"]}}, Path(tmp), port=19876)
            self.assertEqual(values["LGP_DESKTOP_VERSION"], DESKTOP_VERSION)
            self.assertEqual(values["APP_PORT"], "19876")
            self.assertEqual(values["LINGGANYA_API_KEYS"], '["key-a"]')
            self.assertEqual(values["TASK_DB_FILE"], str(Path(tmp) / "task_registry.sqlite3"))
            self.assertEqual(values["ASSET_DB_FILE"], str(Path(tmp) / "asset_registry.sqlite3"))
            self.assertEqual(values["ASSET_ROOT"], str(Path(tmp) / "assets"))
            self.assertEqual(values["DEFAULT_OUTPUT_DIR"], str(Path(tmp) / "Documents" / "LgyPainter" / "图片"))
            self.assertEqual(values["MAX_ACTIVE_BATCHES"], "5")
            self.assertEqual(values["GLOBAL_GENERATION_CONCURRENCY"], "0")

    def test_first_run_key_parser(self):
        self.assertEqual(parse_keys(" key-a\nkey-a\nkey-b \n"), ["key-a", "key-b"])
        with self.assertRaises(DesktopConfigError):
            parse_keys("\n")
