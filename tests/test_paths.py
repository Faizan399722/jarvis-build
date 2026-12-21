"""Frozen-exe path tests: user data must survive PyInstaller temp cleanup."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jarvis.paths import app_root, resource_root  # noqa: E402


class TestPaths(unittest.TestCase):
    def test_source_app_root_is_project_root(self):
        self.assertEqual(app_root(frozen=False), ROOT)

    def test_frozen_app_root_is_exe_folder_not_temp(self):
        exe = Path(Path.cwd().anchor) / "faizan" / "Desktop" / "JARVIS" / "JARVIS.exe"
        self.assertEqual(
            app_root(frozen=True, executable=exe),
            Path(Path.cwd().anchor) / "faizan" / "Desktop" / "JARVIS",
        )

    def test_resource_root_uses_meipass_when_bundled(self):
        self.assertEqual(
            resource_root(meipass=str(Path(Path.cwd().anchor) / "tmp" / "_MEI123")),
            Path(Path.cwd().anchor) / "tmp" / "_MEI123",
        )

    def test_resource_root_source_is_project_root(self):
        self.assertEqual(resource_root(meipass=""), ROOT)

    def test_config_and_db_roots_follow_app_root(self):
        from jarvis import config, db

        self.assertEqual(config.ROOT, app_root())
        self.assertEqual(config.CONFIG_PATH, app_root() / "config.json")
        self.assertEqual(db.ROOT, app_root())

    def test_hud_path_resolves_from_resource_root(self):
        from jarvis.ui.html_app import HUD_PATH

        self.assertEqual(HUD_PATH, resource_root() / "jarvis" / "ui" / "jarvis-hud.html")
        self.assertTrue(HUD_PATH.exists())


if __name__ == "__main__":
    unittest.main()
