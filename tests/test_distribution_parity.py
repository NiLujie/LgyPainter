"""All distributions must serve the same product assets and model catalog."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from version import APP_VERSION

ROOT = Path(__file__).resolve().parents[1]


class DistributionParityTests(unittest.TestCase):
    def test_asset_cache_versions_match_release(self):
        html = (ROOT / "static/index.html").read_text(encoding="utf-8")
        versions = re.findall(r"/assets/[^\"?]+\?v=([^\"]+)", html)
        self.assertEqual(versions, [APP_VERSION] * 4)

    def test_windows_bundle_includes_assistant_methods(self):
        script = (ROOT / "scripts/build_windows.ps1").read_text(encoding="utf-8")
        self.assertIn('"creative_skills;creative_skills"', script)
        self.assertIn("from version import APP_VERSION", script)
        self.assertIn('"/DAppVersion=$AppVersion"', script)
        self.assertIn("LgyPainter-Desktop-Setup-$AppVersion.exe", script)
        self.assertIn("--self-test", script)
        self.assertIn("Get-FileHash -Algorithm SHA256", script)

    def test_local_cloud_desktop_serve_identical_product(self):
        script = '''
import hashlib, json, os
from pathlib import Path
if os.environ["PARITY_PROFILE"] == "desktop":
    from desktop_runtime import apply_environment
    apply_environment({"api": {"keys": []}}, Path(os.environ["PARITY_DATA"]), port=19528)
import app
from fastapi.testclient import TestClient
client = TestClient(app.app)
config = client.get("/api/config").json()
assert config["features"]["output_directory_picker"] == app._can_select_output_directory()
if os.environ["PARITY_PROFILE"] == "cloud":
    assert config["features"]["output_directory_picker"] is False
assets = {}
for path in ("/", "/assets/app.js", "/assets/styles.css", "/assets/creative-agent.js", "/assets/creative-agent.css"):
    response = client.get(path)
    assert response.status_code == 200, path
    assets[path] = hashlib.sha256(response.content).hexdigest()
from creative_agent import ROLE_ROOT
assert all((ROLE_ROOT / role / "SKILL.md").is_file() for role in ("interview", "constructor", "reviewer"))
assert client.get("/api/agent/config").json()["configured"] is False
assert app.OUTPUT_ROOT.resolve() == Path(os.environ["DEFAULT_OUTPUT_DIR"]).resolve()
print(json.dumps({"version": config["version"], "images": config["image_models"], "videos": config["video_models"], "assets": assets, "picker": config["features"]["output_directory_picker"]}))
client.close()
app.agent.shutdown()
'''
        outputs = []
        with tempfile.TemporaryDirectory() as temporary:
            for profile in ("local", "cloud", "desktop"):
                with self.subTest(profile=profile):
                    data = Path(temporary) / profile
                    data.mkdir()
                    environment = dict(os.environ, PYTHONPATH=str(ROOT),
                        PARITY_PROFILE=profile, PARITY_DATA=str(data),
                        TASK_DB_FILE=str(data / "tasks.sqlite3"), UPLOAD_DIR=str(data / "uploads"),
                        DEFAULT_OUTPUT_DIR=str(data / "images"), DEFAULT_VIDEO_OUTPUT_DIR=str(data / "videos"),
                        LGP_DESKTOP_DOCUMENTS_DIR=str(data / "Documents"), LGP_DESKTOP_MODE="",
                        LINGGANYA_API_KEY="", LINGGANYA_API_KEYS="[]", DEEPSEEK_API_KEY="",
                        APP_ACCESS_TOKEN="", ENABLE_REVEAL_OUTPUT_DIR="false",
                        APP_DEPLOYMENT_MODE="cloud" if profile == "cloud" else "local")
                    result = subprocess.run([sys.executable, "-c", script], cwd=data,
                        env=environment, text=True, capture_output=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    output = json.loads(result.stdout.splitlines()[-1])
                    output.pop("picker")
                    self.assertEqual(output["version"], APP_VERSION)
                    outputs.append(output)
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(outputs[0], outputs[2])
