import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import agents
import dashboard
import review_pr


class Reviews(unittest.TestCase):
    @patch.dict(os.environ, AI_PROVIDER="claude-cli", AI_MODEL="sonnet")
    @patch("agents.subprocess.run")
    def test_tool_free_cli(self, run):
        run.return_value.returncode = 0
        run.return_value.stdout = json.dumps({"result": "advice"})
        self.assertEqual(agents.advise("Review", ["evidence"]), "advice")
        args = run.call_args.args[0]
        self.assertEqual(args[args.index("--tools")+1], "")
        self.assertIn("--safe-mode", args)
        self.assertNotIn("GH_TOKEN", run.call_args.kwargs["env"])

    @patch("agents.model_config", return_value=("provider", "model", None))
    @patch("agents.advise", return_value="advice")
    @patch("agents.api")
    def test_stale_result_discarded(self, api, advise, config):
        pr = dict(state="open", base=dict(ref="main", sha="a"), head=dict(sha="b"))
        api.side_effect = [pr, [dict(filename="a.py", patch="diff")], pr, dict(pr, head=dict(sha="c"))]
        with self.assertRaises(ValueError):
            review_pr.review(dict(github="org/web", branch="main"), 1)
        advise.assert_called_once()

    def test_display_requires_both_revisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            repo = "org/web"
            pr = dict(number=1, sha="b", base="a", url="url")
            item = dict(repo=repo, number=1, head="b", base="a", model="mock", advice="ok")
            (folder / review_pr.filename(repo, 1)).write_text(json.dumps(item))
            self.assertEqual(dashboard.advice_for(repo, [pr], folder)[0]["advice"], "ok")
            for changed in (dict(pr, sha="c"), dict(pr, base="c")):
                self.assertFalse(dashboard.advice_for(repo, [changed], folder))
