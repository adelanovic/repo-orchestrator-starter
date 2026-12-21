import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import auto_review
import dashboard


class AutomaticReviews(unittest.TestCase):
    @patch("auto_review.review_pr.review")
    @patch("auto_review.agents.api")
    def test_cache_and_revision_changes(self, api, review):
        pr = dict(number=1, draft=True, html_url="url", head=dict(sha="a"), base=dict(sha="b"))
        api.return_value = [pr]
        project = dict(github="org/web", branch="main")
        review.side_effect = lambda p, n: dict(repo=p["github"], number=n, head=pr["head"]["sha"],
            base=pr["base"]["sha"], provider="claude-cli", model="sonnet", advice="ok")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.assertEqual(auto_review.scan(project, folder)["reviewed"], 1)
            self.assertEqual(auto_review.scan(project, folder)["cached"], 1)
            pr["head"]["sha"] = "c"
            self.assertEqual(auto_review.scan(project, folder)["reviewed"], 1)
            pr["base"]["sha"] = "d"
            self.assertEqual(auto_review.scan(project, folder)["reviewed"], 1)
            self.assertEqual(review.call_count, 3)
            api.return_value = []
            self.assertEqual(auto_review.scan(project, folder)["pulls"], [])

    @patch("auto_review.review_pr.review", side_effect=RuntimeError("failed"))
    @patch("auto_review.agents.api")
    def test_failure_isolated(self, api, review):
        api.return_value = [dict(number=n, html_url="url", head=dict(sha="a"),
                                 base=dict(sha="b")) for n in (1, 2)]
        with tempfile.TemporaryDirectory() as tmp:
            result = auto_review.scan(dict(github="org/project", branch="main"), Path(tmp))
            self.assertEqual(result["failed"], 2)
            self.assertFalse(list(Path(tmp).glob("*.json")))

    def test_disabled_by_default(self):
        self.assertIsNone(dashboard.automatic_status({"github": "org/web"}))

    def test_budget_is_shared_and_per_pr(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for _ in range(3):
                self.assertTrue(auto_review.reserve(folder, "org/web", 1))
            self.assertFalse(auto_review.reserve(folder, "org/web", 1))
            for n in range(9):
                self.assertTrue(auto_review.reserve(folder, "org/library", n+1))
            self.assertFalse(auto_review.reserve(folder, "org/new", 1))

    @patch("auto_review.review_pr.review")
    @patch("auto_review.agents.api")
    def test_deferred_does_not_call_model(self, api, review):
        api.return_value = [dict(number=1, html_url="url", head=dict(sha="a"), base=dict(sha="b"))]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for _ in range(3):
                auto_review.reserve(folder, "org/web", 1)
            result = auto_review.scan(dict(github="org/web", branch="main"), folder)
            self.assertEqual(result["deferred"], 1)
            review.assert_not_called()
