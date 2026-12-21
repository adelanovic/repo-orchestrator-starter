import unittest

import inbox


class IncidentTests(unittest.TestCase):
    def setUp(self):
        self.projects = {"app": {"github": "org/web", "branch": "main"}}
        self.run = {"state": "failure", "url": "https://github.com/org/web/actions/runs/42",
                    "attempt": 1, "failed_jobs": [{"job": "test", "steps": ["compile"]}]}
        self.report = {"errors": {}, "ci": {"sha": "a"*40, "runs": {"ci.yml": self.run}}}
        self.reports = {"app": self.report}
        self.state = inbox.update({}, self.projects, self.reports, "today")
        self.ticket = next(iter(self.state["active"].values()))["id"]

    def decide(self, state, decision="approve"):
        return inbox.update(state, self.projects, self.reports, "later", decision, self.ticket, "reviewer")

    def test_record_and_replay(self):
        state = self.decide(self.state)
        refreshed = inbox.update(state, self.projects, self.reports, "tomorrow")
        self.assertEqual(next(iter(refreshed["active"].values()))["actor"], "reviewer")
        with self.assertRaises(ValueError):
            self.decide(refreshed, "decline")

    def test_reject_stale(self):
        self.run["attempt"] = 2
        with self.assertRaises(ValueError):
            self.decide(self.state)
        self.run["attempt"] = 1
        self.report["ci"]["sha"] = "b"*40
        with self.assertRaises(ValueError):
            self.decide(self.state)

    def test_recovery_reopens_with_new_id(self):
        self.run["state"] = "success"
        closed = inbox.update(self.state, self.projects, self.reports, "later")
        self.assertFalse(closed["active"])
        self.run["state"] = "failure"
        with self.assertRaises(ValueError):
            self.decide(closed)
        reopened = inbox.update(closed, self.projects, self.reports, "later")
        self.assertNotEqual(next(iter(reopened["active"].values()))["id"], self.ticket)

    def test_decline_and_safe_output(self):
        state = self.decide(self.state, "decline")
        self.run["failed_jobs"][0]["job"] = "[x](https://evil.example)"
        page = inbox.render(state, self.projects, self.reports, "org/control", "123")
        self.assertIn("decline", page)
        self.assertIn("compile", page)
        self.assertNotIn("[x]", page)

    def test_partial_reports_block_publication(self):
        with self.assertRaises(ValueError):
            inbox.update(self.state, self.projects, {}, "later")

    def test_unverified_revision(self):
        self.report.pop("ci")
        self.report["errors"]["ci"] = "secret error"
        state = inbox.update({}, self.projects, self.reports, "later")
        self.ticket = next(iter(state["active"].values()))["id"]
        with self.assertRaises(ValueError):
            self.decide(state)
        self.assertNotIn("secret error", str(state))
