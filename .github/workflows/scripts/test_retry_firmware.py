import json
import os
import unittest
from unittest.mock import call, patch

import release_assets
import retry_firmware as retry


APT = b"E: Failed to fetch https://packages.microsoft.com/ubuntu/26.04/prod/InRelease  403 Forbidden [IP: 13.107.213.70 443]"


class RetryTests(unittest.TestCase):
    def test_classification(self):
        for log in (APT.decode(), "curl: (28) Operation timed out", "HTTP/2 503",
                    "GnuTLS handshake failed", "Temporary failure resolving 'mirror'"):
            self.assertTrue(retry.transient(log), log)
        for log in ("HTTP 403 Forbidden", "403 Resource not accessible by integration",
                    "curl: (22) 403 https://api.github.com", "NO_PUBKEY",
                    "HTTP 502\nHash Sum mismatch", "HTTP 502\nHunk #1 FAILED",
                    "HTTP 502\nfoo.c:42:3: error: undeclared"):
            self.assertFalse(retry.transient(log), log)

    def simulate(self, logs, attempt=1, latest=42, conclusion="failure", current=None):
        run = dict(id=42, workflow_id=10, run_attempt=attempt, conclusion=conclusion)
        failed = [dict(id=i, conclusion="failure") for i in range(1, len(logs)+1)]
        with patch.dict(os.environ, GITHUB_REPOSITORY="owner/repo"), \
                patch.object(retry, "api") as api, patch.object(retry.time, "sleep") as sleep, \
                patch.object(retry.subprocess, "check_output", side_effect=logs):
            api.side_effect = [{"jobs": failed + [dict(id=9, conclusion="success")]},
                               {**run, "status": "completed", "run_attempt": current or attempt},
                               {"workflow_runs": [{"id": latest}]}, {}]
            retry.retry(run)
            return [c for c in api.call_args_list if "POST" in c.args], sleep.call_args_list

    def test_single_and_batch(self):
        self.assertEqual(self.simulate([APT]), ([call("jobs/1/rerun", "POST")], [call(60)]))
        self.assertEqual(self.simulate([APT, b"HTTP 429"], 2),
                         ([call("runs/42/rerun-failed-jobs", "POST")], [call(180)]))
        self.assertEqual(self.simulate([b"compile error", APT])[0], [call("jobs/2/rerun", "POST")])

    def test_stops(self):
        for options in (dict(attempt=3), dict(conclusion="cancelled"), dict(latest=43), dict(current=2)):
            self.assertFalse(self.simulate([APT], **options)[0])
        self.assertEqual(self.simulate([b"compilation failed"]), ([], []))

    @patch.dict(os.environ, GITHUB_RUN_ATTEMPT="2", GITHUB_RUN_ID="42")
    def test_publication(self):
        step = {"name": "Publish GitHub Release", "conclusion": "success"}
        job = dict(name="Publish (x86_64)", started_at="2026-01-01T10:00:00Z",
                   conclusion="success", steps=[step])
        with patch.object(release_assets, "api", side_effect=lambda _: json.dumps({"jobs": [job]})):
            old = dict(created_at="2026-01-01T09:00:00Z")
            self.assertTrue(release_assets.already_published("x86_64", old))
            self.assertFalse(release_assets.already_published("other", old))
            self.assertFalse(release_assets.already_published("x86_64", dict(created_at="2026-01-01T11:00:00Z")))
            step["conclusion"] = "skipped"
            self.assertFalse(release_assets.already_published("x86_64", old))
