import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import repair


class RepairTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / "add.py"
        self.source.write_text("a-b")
        self.config = {"files": ["add.py"]}
        self.edit = json.dumps([{"file": "add.py", "old": "a-b", "new": "a+b"}])

    def loop(self, replies, tests):
        self.ask = Mock(side_effect=replies)
        return repair.repair_loop(self.root, self.config, {}, self.ask, Mock(side_effect=tests))

    def test_baseline_must_fail(self):
        self.assertEqual(self.loop([], [(True, "")])["status"], "not_reproduced")
        self.ask.assert_not_called()

    def test_review_rejection_retries_from_original(self):
        result = self.loop(["diagnosis", self.edit, "Rejected", self.edit, "APPROVE"],
                           [(False, "error"), (True, ""), (True, "")])
        self.assertEqual(result["status"], "verified")
        self.assertEqual(self.ask.call_args_list[3].args[1]["previous_attempt"]["review"],
                         "Rejected")
        self.assertEqual(self.source.read_text(), "a+b")

    def test_test_failure_feedback(self):
        result = self.loop(["diagnosis", self.edit, self.edit, "APPROVE"],
                           [(False, "baseline"), (False, "still failing"), (True, "")])
        self.assertEqual(result["status"], "verified")
        self.assertEqual(self.ask.call_args_list[2].args[1]["previous_attempt"]["result"],
                         "still failing")

    def test_exhaustion_restores_original(self):
        result = self.loop(["diagnosis"] + [self.edit] * 3, [(False, "")] * 4)
        self.assertEqual(result["status"], "exhausted")
        self.assertEqual(self.source.read_text(), "a-b")

    def test_invalid_edits_rejected(self):
        for raw in ("bad json", "[]", self.edit.replace("add.py", "../add.py"),
                    self.edit.replace("a-b", "absent")):
            with self.assertRaises(ValueError):
                repair.candidate({"add.py": "a-b"}, raw)

    def test_paths(self):
        for name in ("../add.py", ".github/workflows/deploy.yml", "/etc/passwd", ".env"):
            with self.assertRaises(ValueError):
                repair.sources(self.root, [name])

    @patch("repair.agents.remote_head", return_value="new")
    @patch("repair.git")
    def test_stale_branch_never_pushed(self, git, head):
        with self.assertRaises(ValueError):
            repair.publish_fix({}, self.root, "repair/test", "old")
        git.assert_not_called()

    @patch("repair.agents.remote_head", return_value="a"*40)
    @patch("repair.agents.ci_agent", return_value={"runs": {"ci": {"state": "failure"}}})
    @patch("repair.agents.api", return_value=[{"ref": "existing"}])
    @patch("repair.agents.command")
    def test_deduplicate(self, command, api, ci, head):
        p = {"github": "org/repo", "required_ci": ["ci.yml"], "repair": {"test": ["test"]}}
        self.assertEqual(repair.repair(p, True)["status"], "branch_exists")
        command.assert_not_called()

    @patch("repair.subprocess.run")
    def test_container_restrictions(self, run):
        run.return_value = Mock(returncode=125, stdout=b"docker unavailable")
        with self.assertRaises(RuntimeError):
            repair.test_agent(self.root, {"image": "python", "test": ["python", "test.py"]})
        args = run.call_args.args[0]
        self.assertIn("--network=none", args)
        self.assertIn("--read-only", args)
        self.assertNotIn("--env", args)

    @patch("repair.agents.remote_head", return_value="a"*40)
    @patch("repair.agents.ci_agent", return_value={"runs": {"ci": {"state": "failure"}}})
    @patch("repair.git")
    @patch("repair.agents.command", return_value="draft-url")
    def test_publication_is_draft_and_create_only(self, command, git, ci, head):
        p = {"github": "org/repo", "branch": "main"}
        url = repair.publish_fix(p, self.root, "repair/test", "a"*40)
        self.assertEqual(url, "draft-url")
        self.assertIn("--force-with-lease=refs/heads/repair/test:", git.call_args.args)
        self.assertIn("--draft", command.call_args.args)

    @patch("repair.agents.remote_head", return_value="a"*40)
    @patch("repair.agents.ci_agent", return_value={"runs": {"ci": {"state": "failure"}}})
    @patch("repair.agents.api", return_value=[])
    @patch("repair.agents.command")
    @patch("repair.git", return_value="a"*40)
    @patch("repair.prepare")
    @patch("repair.repair_loop", return_value={"status": "verified"})
    @patch("repair.publish_fix")
    def test_default_repair_never_publishes(self, publish, *mocks):
        p = {"github": "org/repo", "branch": "main", "required_ci": ["ci.yml"],
             "repair": {"test": ["test"]}}
        self.assertEqual(repair.repair(p)["status"], "verified")
        publish.assert_not_called()
