from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import agents
import operations
import orchestrator
import outcomes
import repair


class Outcomes(unittest.TestCase):
    def check(self, spec, body):
        return outcomes.evaluate(spec, body, datetime(2026, 1, 2, tzinfo=timezone.utc))["state"]

    def test_age(self):
        spec = {"field": "data.time", "max_age_hours": 24}
        for stamp, state in [("2026-01-01T00:00:00Z", "success"),
                             ("2026-01-01T01:00:00+02:00", "failure"),
                             ("2026-01-03T00:00:00Z", "failure"),
                             ("2026-01-01", "failure"), (None, "failure")]:
            self.assertEqual(self.check(spec, json.dumps({"data": {"time": stamp}})), state)

    def test_minimum(self):
        spec = {"field": "rows", "minimum": 2}
        for body in ('{"rows":[1,2]}', '{"rows":3}'):
            self.assertEqual(self.check(spec, body), "success")
        for body in ("not JSON", "{}", '{"rows":true}', '{"rows":[]}', '{"rows":NaN}'):
            self.assertEqual(self.check(spec, body), "failure")

    def test_text(self):
        self.assertEqual(self.check({"contains": "Welcome"}, "Error"), "failure")
        self.assertEqual(self.check({"contains": "Welcome"}, "Welcome!"), "success")

    def test_validation(self):
        for cfg in ({"url": "http://example.org"}, {"url": "https://secret@example.org"},
                    {"url": "https://example.org", "minimum": 5},
                    {"url": "https://example.org", "field": "time", "max_age_hours": -1}):
            with self.assertRaises(ValueError):
                outcomes.validate({"check": cfg})

    @patch("outcomes.probe", return_value={"state": "failure", "detail": "stale"})
    def test_green_ci_does_not_mask_stale_data(self, probe):
        p = dict(github="org/project", branch="main", required_ci=["ci.yml"],
                 deploy="deploy.yml", outcomes={"freshness": {}})
        ci = {"runs": {"ci.yml": {"state": "success"}}}
        with patch("agents.ci_agent", return_value=ci), patch("agents.remote_head"), patch(
                "agents.review_agent", return_value={"pulls": [], "more": False}):
            report = orchestrator.inspect_project(p)
        self.assertTrue(orchestrator.scan_failed(report))
        self.assertIn("Outcome freshness unverified or failed", report["deployment_blockers"])
        self.assertIn("upstream", report["triage"]["actions"][0])
        self.assertIn("Outcome / freshness", orchestrator.summary({"x": report}, {"x": p}))
        orchestrator.inspect_project(p, offline=True)
        probe.assert_called_once()

    @patch("outcomes.build_opener")
    def test_bounded_payload(self, build):
        build.return_value.open.return_value.__enter__.return_value.read.return_value = b"x"*1048577
        self.assertEqual(outcomes.probe({"url": "https://example.org"})["state"], "failure")


class History(unittest.TestCase):
    def test_no_false_green(self):
        self.assertEqual(operations.supervise({"errors": {}})["status"], "unknown")
        data = {"errors": {}, "monitor": {"check": {"state": "no history"}}}
        self.assertEqual(operations.supervise(data)["status"], "waiting")

    def test_recurrence_and_redaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.db"
            for state in ["failure", "failure", "success", "failure"]:
                operations.record(path, "demo", {"errors": {}, "advice": "private text",
                                  "outcomes": {"site": {"state": state}}})
            operations.record(path, "demo", {"status": "verified", "patch": "private text"}, "repair")
            data = operations.timeline(path, ["demo"])["demo"]
            self.assertEqual(data["recurring"]["Outcome / site"], 2)
            self.assertEqual(data["history"][0]["kind"], "repair")
            self.assertNotIn(b"private text", path.read_bytes())
            self.assertEqual(operations.timeline(path, ["other"]), {})


class Models(unittest.TestCase):
    @patch.dict("os.environ", AI_MODEL="test", ANTHROPIC_API_KEY="a", GEMINI_API_KEY="g")
    @patch("agents.urlopen")
    def test_providers(self, send):
        cases = [
            ("anthropic", "api.anthropic.com", {"stop_reason": "end_turn",
                                                "content": [{"type": "text", "text": "ok"}]}),
            ("gemini", "generativelanguage.googleapis.com",
             {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "ok"}]}}]}),
            ("ollama", "127.0.0.1:11434", {"done": True, "done_reason": "stop",
                                           "message": {"content": "ok"}})]
        for provider, host, result in cases:
            with patch.dict("os.environ", AI_PROVIDER=provider):
                send.return_value.__enter__.return_value.read.return_value = json.dumps(result)
                self.assertEqual(agents.advise("Review", {}), "ok")
                req = send.call_args.args[0]
                self.assertEqual(req.host, host)
                if provider == "ollama":
                    self.assertNotIn("Authorization", req.headers)

    @patch.dict("os.environ", AI_PROVIDER="openai", AI_MODEL="writer", OPENAI_API_KEY="a",
                REVIEW_PROVIDER="ollama", REVIEW_MODEL="reader")
    def test_independent_review(self):
        self.assertEqual(agents.model_config(True), ("ollama", "reader", None))
        self.assertEqual(agents.model_config(False)[1], "writer")

    def test_reviewer_can_veto(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "add.py").write_text("a-b")
            edit = json.dumps([dict(file="add.py", old="a-b", new="a+b")])
            reviewer = Mock(return_value="reject")
            writer = Mock(side_effect=["diagnosis", edit, edit, edit])
            tests = Mock(side_effect=[(False, "baseline")] + [(True, "verified")] * 3)
            result = repair.repair_loop(root, {"files": ["add.py"]}, {}, writer, tests, reviewer)
            self.assertEqual(result["status"], "exhausted")
            self.assertEqual(reviewer.call_args.args[1]["retest"], "verified")
            self.assertEqual((root / "add.py").read_text(), "a-b")
