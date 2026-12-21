import os
from pathlib import Path
import unittest
from unittest.mock import patch

import orchestrator as app

ROOT = Path(__file__).resolve().parents[1]


class StarterTests(unittest.TestCase):
    @patch("agents.command")
    def test_offline_needs_no_github(self, command):
        p = app.load(ROOT / "projects.json", offline=True)["starter"]
        self.assertNotIn("github", p)
        self.assertEqual(Path(p["path"]), ROOT)
        command.assert_not_called()

    @patch.dict(os.environ, GITHUB_ACTIONS="true", GITHUB_REPOSITORY="example/copy")
    def test_template_uses_own_repository(self):
        p = app.load(ROOT / "projects.json")["starter"]
        self.assertEqual(p["github"], "example/copy")
        self.assertFalse(p.get("deploy") or p.get("repair"))

    @patch.dict(os.environ, GITHUB_ACTIONS="false")
    @patch("agents.command", return_value="example/local")
    def test_local_resolution_uses_config_folder(self, command):
        p = app.load(ROOT / "projects.json")["starter"]
        self.assertEqual(p["github"], "example/local")
        self.assertEqual(command.call_args.kwargs["cwd"], ROOT)

    def test_example_config(self):
        projects = app.load(ROOT / "examples/projects.json")
        self.assertEqual(set(projects), {"web", "library"})

    @patch("sys.argv", ["orchestrator.py", "repair", "--ai", "--publish"])
    @patch("sys.stderr")
    @patch("repair.repair")
    def test_no_bulk_publish(self, repair, stderr):
        with self.assertRaises(SystemExit):
            app.main()
        repair.assert_not_called()
