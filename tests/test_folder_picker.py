import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import app
import folder_picker


class FolderPickerTests(unittest.TestCase):
    def _result(self, command, **kwargs):
        Path(command[-1]).write_text(json.dumps({"path": self.selection}), encoding="utf-8")
        return subprocess.CompletedProcess(command, 0)

    def test_source_selection_uses_private_child_result_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.selection = tmp
            with patch.object(folder_picker.subprocess, "run", side_effect=self._result) as run:
                self.assertEqual(folder_picker.select_directory(), tmp)
                command = run.call_args.args[0]
                self.assertIn("--result-file", command)
                self.assertFalse(Path(command[-1]).exists())
                self.assertNotIn("shell", run.call_args.kwargs)

    def test_frozen_selection_uses_executable_helper(self):
        self.selection = ""
        with patch.object(sys, "frozen", True, create=True), \
             patch.object(folder_picker.subprocess, "run", side_effect=self._result) as run:
            self.assertEqual(folder_picker.select_directory(), "")
            self.assertEqual(run.call_args.args[0][1], "--pick-output-directory")

    def test_timeout_releases_dialog_lock(self):
        with patch.object(folder_picker.subprocess, "run", side_effect=subprocess.TimeoutExpired("dialog", 300)):
            with self.assertRaises(folder_picker.FolderPickerError):
                folder_picker.select_directory()
        self.assertTrue(folder_picker._dialog_lock.acquire(blocking=False))
        folder_picker._dialog_lock.release()

    def test_api_is_local_only_and_preserves_cancellation(self):
        with patch.object(app, "APP_ACCESS_TOKEN", ""), \
             patch.object(app, "_can_select_output_directory", return_value=True), \
             patch.object(app, "select_directory", return_value="") as select:
            client = TestClient(app.app, client=("127.0.0.1", 1234), base_url="http://localhost")
            try:
                self.assertEqual(client.post("/api/output-directory/select").json(), {"path": ""})
                self.assertEqual(client.post("/api/output-directory/select", headers={"Origin": "https://evil.example"}).status_code, 403)
            finally:
                client.close()
            client = TestClient(app.app, client=("192.0.2.1", 1234))
            try:
                self.assertEqual(client.post("/api/output-directory/select").status_code, 403)
            finally:
                client.close()
            select.assert_called_once()

    def test_cloud_never_opens_native_window(self):
        with patch.dict(os.environ, {"APP_DEPLOYMENT_MODE": "cloud"}), \
             patch.object(app, "select_directory") as select:
            self.assertFalse(app._can_select_output_directory())
            # No lifespan: do not start real queued work from a developer's database.
            client = TestClient(app.app, client=("127.0.0.1", 1234))
            with patch.object(app, "APP_ACCESS_TOKEN", ""):
                self.assertEqual(client.post("/api/output-directory/select").status_code, 409)
            client.close()
            select.assert_not_called()
