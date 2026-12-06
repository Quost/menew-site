"""Tests for the pure parts of scripts/sources.py and the last good fallback of scripts/build.py. Standard library only:

    python3 -m unittest discover -s tests
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build  # noqa: E402
import sources  # noqa: E402

A = "a" * 40
B = "b" * 40
C = "c" * 40


class RetryDelayTest(unittest.TestCase):
    def test_not_rate_limited(self):
        self.assertIsNone(sources.retry_delay(404, {}))
        self.assertIsNone(sources.retry_delay(500, {"Retry-After": "3"}))
        # a 403 without rate limit headers is a real refusal: no retry
        self.assertIsNone(sources.retry_delay(403, {"X-RateLimit-Remaining": "12"}))

    def test_retry_after(self):
        self.assertEqual(sources.retry_delay(429, {"Retry-After": "7"}), 7)
        self.assertEqual(sources.retry_delay(403, {"retry-after": "30"}), 30)
        self.assertEqual(sources.retry_delay(429, {"Retry-After": "3600"}), sources.MAX_WAIT)

    def test_rate_limit_reset(self):
        headers = {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1010"}
        self.assertEqual(sources.retry_delay(403, headers, now=1000), 11)
        self.assertEqual(sources.retry_delay(403, headers, now=2000), 1)  # already reset: retry right away
        self.assertEqual(sources.retry_delay(403, {**headers, "X-RateLimit-Reset": "99999"}, now=1000), sources.MAX_WAIT)

    def test_429_without_headers(self):
        self.assertEqual(sources.retry_delay(429, {}), 5)


class LastGoodCandidatesTest(unittest.TestCase):
    def test_head_first_then_newest_commit(self):
        entry = {"head": C, "commits": [{"sha": B, "date": "2026-11-18"}, {"sha": A, "date": "2026-12-02"}]}
        self.assertEqual(sources.last_good_candidates(entry), [C, A, B])

    def test_without_head_and_duplicates(self):
        entry = {"commits": [{"sha": A, "date": "2026-11-23"}, {"sha": A, "date": "2026-11-23"}]}
        self.assertEqual(sources.last_good_candidates(entry), [A])

    def test_skips_local_and_dirty(self):
        entry = {"commits": [{"sha": "local", "date": "2026-12-01"}, {"sha": A + "-dirty", "date": "2026-12-01"},
                             {"sha": B, "date": "2026-11-01"}]}
        self.assertEqual(sources.last_good_candidates(entry), [B])

    def test_nothing_usable(self):
        for entry in (None, {}, {"commits": []}, {"commits": "x"}, {"head": 3}, []):
            self.assertEqual(sources.last_good_candidates(entry), [])


class RecordTest(unittest.TestCase):
    release = {"tag": "v1", "id": 1, "prerelease": False, "url": "u", "published": "2026-01-01", "files": {}}

    def test_normal(self):
        state = {"repo": "Quost/menew", "content": "repo", "commits": [{"sha": A, "date": "2026-12-01"}],
                 "release": self.release, "head": C}
        rec = build.Build.record(state)
        self.assertEqual(rec["commits"], state["commits"])
        self.assertEqual(rec["head"], C)
        self.assertNotIn("last_good", rec)

    def test_last_good_records_the_good_commits(self):
        broken = [{"sha": B, "date": "2026-12-05"}]
        good = [{"sha": A, "date": "2026-12-01"}]
        state = {"repo": "Quost/menew-linux", "content": "repo", "commits": broken, "release": None, "head": B,
                 "last_good": {"content": "repo", "head": A, "commits": good, "error": "texts.de is missing h1"}}
        rec = build.Build.record(state)
        # the next fallback reads these: they must be the good ones, never the broken ones
        self.assertEqual(rec["commits"], good)
        self.assertEqual(rec["head"], A)
        self.assertEqual(rec["last_good"]["broken_commits"], broken)
        self.assertEqual(sources.last_good_candidates(rec), [A])
        # the page dates follow the content that was actually used
        self.assertEqual(build.content_commits(state), good)

    def test_last_good_fallback_folder(self):
        state = {"repo": "Quost/menew-windows", "content": "repo", "commits": [{"sha": B, "date": "2026-12-05"}],
                 "release": None, "head": B,
                 "last_good": {"content": "fallback", "head": None, "commits": [], "error": "broken"}}
        rec = build.Build.record(state)
        self.assertEqual(rec["content"], "fallback")
        self.assertNotIn("head", rec)

    def test_fingerprint_keeps_the_broken_commits(self):
        # the scheduled poll computes the fingerprint from main: a fallback build must match it, or it rebuilds forever
        broken = {"repo": "r", "content": "repo", "commits": [{"sha": B, "date": "d"}], "release": None}
        fallen = dict(broken, last_good={"content": "repo", "head": A, "commits": [{"sha": A, "date": "d"}], "error": "e"},
                      head=B)
        self.assertEqual(sources.fingerprint("s", {"linux": broken}), sources.fingerprint("s", {"linux": fallen}))


if __name__ == "__main__":
    unittest.main()
