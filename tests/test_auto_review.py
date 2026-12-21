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
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_disabled_by_default(self):
        self.assertIsNone(dashboard.automatic_status({"github": "org/web"}))
