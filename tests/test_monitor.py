import unittest
from unittest.mock import patch

import agents
import orchestrator as app


P = dict(github="org/web", branch="main", required_ci=["build.yml"],
         deploy="deploy.yml", monitor={"build.yml": ["schedule", "workflow_dispatch"]},
         schedule_max_hours=36)
RUN = dict(id=42, event="schedule", status="completed", conclusion="success",
           created_at="2020-01-01T00:00:00Z", head_branch="main", head_sha="b"*40,
           html_url="https://github.com/org/web/actions/runs/42")


class Monitoring(unittest.TestCase):
    def test_independent_events_and_gate(self):
        def api(project, endpoint):
            if "event=push" in endpoint:
                return {"workflow_runs": []}
            self.assertNotIn("head_sha", endpoint)
            if "event=schedule" in endpoint:
                return {"workflow_runs": [RUN]}
            if "event=workflow_dispatch" in endpoint:
                return {"workflow_runs": [dict(RUN, event="workflow_dispatch")]}
            raise RuntimeError(endpoint)

        with patch("agents.remote_head", return_value="a"*40), patch(
                "agents.review_agent", return_value=dict(pulls=[], more=False)), patch(
                "agents.api", side_effect=api):
            report = app.inspect_project(P, remote_only=True)
        self.assertFalse(report["errors"])
        self.assertTrue(report["deployment_blockers"])
        self.assertTrue(app.scan_failed(report))
        self.assertNotIn("overdue", report["monitor"]["build.yml/workflow_dispatch"])
        summary = app.summary({"web": report}, {"web": P})
        self.assertIn("OVERDUE", summary)
        self.assertIn(RUN["html_url"], summary)

    def test_never_started(self):
        for year, overdue in [(2020, True), (2099, False)]:
            with patch("agents.api", side_effect=[{"workflow_runs": []},
                       {"created_at": f"{year}-01-01T00:00:00Z"}]):
                result = agents.monitor_run(P, "build.yml", "schedule", False)
            self.assertEqual(result, {"state": "no history", "overdue": overdue})

    def test_failed_steps(self):
        job = dict(name="update", conclusion="failure",
                   steps=[dict(name="fetch", conclusion="failure")])
        with patch("agents.api", side_effect=[
                {"workflow_runs": [dict(RUN, conclusion="failure")]}, {"jobs": [job]}]):
            result = agents.monitor_run(P, "build.yml", "schedule", False)
        self.assertEqual(result["failed_jobs"][0]["steps"], ["fetch"])

    def test_wrong_event_rejected(self):
        with patch("agents.api", return_value={"workflow_runs": [RUN]}):
            with self.assertRaises(ValueError):
                agents.ci_agent(P, RUN["head_sha"], False)
            with self.assertRaises(ValueError):
                agents.monitor_run(P, "build.yml", "workflow_dispatch", False)

    def test_monitor_failure_exit(self):
        for state in ("failure", "timed_out", "cancelled", "action_required", "stale"):
            self.assertTrue(app.scan_failed({"errors": {}, "monitor": {"x": {"state": state}}}))
