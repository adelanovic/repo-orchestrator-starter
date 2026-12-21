import unittest
from unittest.mock import patch

import agents
import orchestrator as app

SHA = "a" * 40
P = dict(github="org/web", branch="main", required_ci=["test.yml"], deploy="deploy.yml")


def run(number, state):
    return dict(id=number, status="completed", conclusion=state, head_sha=SHA,
                head_branch="main", html_url="url", path=".github/workflows/test.yml")


class Orchestration(unittest.TestCase):
    def report(self, runs):
        with patch("agents.remote_head", return_value=SHA), patch(
                "agents.review_agent", return_value={}), patch(
                "agents.api", return_value={"workflow_runs": runs}):
            return app.inspect_project(P)

    def test_missing_ci_blocks(self):
        self.assertTrue(self.report([])["deployment_blockers"])

    def test_latest_run_wins(self):
        report = self.report([run(1, "success"), run(2, "cancelled")])
        self.assertTrue(report["deployment_blockers"])

    def test_wrong_revision_blocks(self):
        self.assertIn("ci", self.report([dict(run(1, "success"), head_sha="b"*40)])["errors"])

    @patch("agents.command")
    def test_approved_dispatch(self, cmd):
        report = self.report([run(1, "success")])
        with patch("agents.remote_head", return_value=SHA):
            app.dispatch(P, report, SHA)
        cmd.assert_called_once_with("gh", "workflow", "run", "deploy.yml", "--repo",
                                    "github.com/org/web", "--ref", "main", "-f", "sha="+SHA)

    @patch("agents.command")
    def test_stale_or_incomplete_approval(self, cmd):
        report = self.report([run(1, "success")])
        with patch("agents.remote_head", return_value="b"*40):
            for approval in (SHA, SHA[:7], "b"*40):
                with self.assertRaises(ValueError):
                    app.dispatch(P, report, approval)
        cmd.assert_not_called()

    def test_failure_diagnosis(self):
        job = dict(name="build", conclusion="failure",
                   steps=[dict(name="compile", conclusion="failure")])
        with patch("agents.api", side_effect=[{"workflow_runs": [run(1, "failure")]},
                                             {"jobs": [job]}]), patch(
                "agents.advise", return_value="Check compiler") as model:
            data = agents.ci_agent(P, SHA, True)["runs"]["test.yml"]
        self.assertEqual(data["failed_jobs"][0]["steps"], ["compile"])
        model.assert_called_once()

    def test_pr_review(self):
        pr = dict(number=1, title="CI", html_url="url", head={"sha": SHA}, draft=False)
        files = [dict(filename=".github/workflows/test.yml", deletions=2, patch="diff")]
        with patch("agents.api", side_effect=[[pr], files, pr]), patch(
                "agents.advise", return_value="Review triggers"):
            item = agents.review_agent(P, True)["pulls"][0]
        self.assertEqual(item["workflow_changes"], [files[0]["filename"]])
        self.assertEqual(item["advice"], "Review triggers")

    def test_agent_failure_isolated(self):
        with patch("agents.review_agent", side_effect=RuntimeError("offline")), patch(
                "agents.remote_head", return_value=SHA), patch(
                "agents.api", return_value={"workflow_runs": [run(1, "success")]}):
            report = app.inspect_project(P)
        self.assertEqual(report["ci"]["sha"], SHA)
        self.assertTrue(report["deployment_blockers"])

    def test_offline_never_dispatches(self):
        with patch("agents.command") as cmd, self.assertRaises(ValueError):
            app.dispatch(P, app.inspect_project(P, offline=True), SHA)
        cmd.assert_not_called()

    @patch.dict("os.environ", OPENAI_MODEL="example", OPENAI_API_KEY="test")
    @patch("agents.urlopen")
    def test_model_request(self, send):
        import json
        response = {"status": "completed", "output": [{"content": [
            {"type": "output_text", "text": "Check the build"}]}]}
        send.return_value.__enter__.return_value.read.return_value = json.dumps(response)
        self.assertEqual(agents.advise("review", ["diff"]), "Check the build")
        payload = json.loads(send.call_args.args[0].data)
        self.assertFalse(payload["store"])
        self.assertNotIn("tools", payload)
