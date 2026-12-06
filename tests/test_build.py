"""Tests for the pure parts of the build: release asset pick, page dates, IndexNow selection. Standard library only:

    python3 -m unittest discover -s tests
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build  # noqa: E402
import indexnow  # noqa: E402
import sources  # noqa: E402


def release(tag, prerelease=False, draft=False, assets=()):
    return {"tag_name": tag, "id": hash(tag) & 0xFFFF, "prerelease": prerelease, "draft": draft,
            "html_url": f"https://github.com/o/r/releases/tag/{tag}", "published_at": "2026-12-01T10:00:00Z",
            "assets": [{"name": n, "browser_download_url": f"https://github.com/o/r/releases/download/{tag}/{n}",
                        "size": size, "state": state} for n, size, state in assets]}


class ChooseReleaseTest(unittest.TestCase):
    def test_skips_release_without_the_asset(self):
        # newest release still uploading its DMG: the previous one is used, with its concrete download URL
        rels = [release("v2", assets=[("Menew.zip", 10, "uploaded")]),
                release("v1", assets=[("Menew.dmg", 12_000_000, "uploaded")])]
        picked = sources.choose_release(rels, "stable", "Menew.dmg")
        self.assertEqual(picked["tag"], "v1")
        self.assertEqual(picked["asset"], {"name": "Menew.dmg", "size": 12_000_000,
                                           "url": "https://github.com/o/r/releases/download/v1/Menew.dmg"})

    def test_asset_not_uploaded_yet(self):
        rels = [release("v2", assets=[("Menew.dmg", 1, "starter")]), release("v1", assets=[("Menew.dmg", 5, "uploaded")])]
        self.assertEqual(sources.choose_release(rels, "stable", "Menew.dmg")["tag"], "v1")

    def test_pattern_and_channel(self):
        rels = [release("v0.2.0-alpha.1", prerelease=True, assets=[("menew_0.2.0-alpha.1_amd64.deb", 3, "uploaded")]),
                release("v0.1.0", assets=[("menew_0.1.0_amd64.deb", 2, "uploaded")])]
        self.assertEqual(sources.choose_release(rels, "any", "*_amd64.deb")["asset"]["name"], "menew_0.2.0-alpha.1_amd64.deb")
        self.assertEqual(sources.choose_release(rels, "stable", "*_amd64.deb")["tag"], "v0.1.0")

    def test_no_asset_configured_and_drafts(self):
        rels = [release("v3", draft=True), release("v2")]
        picked = sources.choose_release(rels, "any")
        self.assertEqual(picked["tag"], "v2")
        self.assertIsNone(picked["asset"])
        self.assertIsNone(sources.choose_release([release("v1")], "any", "Menew.dmg"))
        self.assertIsNone(sources.choose_release(None, "any"))


class DatesTest(unittest.TestCase):
    def test_lastmod(self):
        self.assertEqual(build.lastmod("2026-11-01", None, "", "2026-12-02", "2026-01-05"), "2026-12-02")
        self.assertIsNone(build.lastmod(None, ""))

    def test_page_date(self):
        state = {"commits": [{"sha": "a", "date": "2026-11-23"}], "release": {"published": "2026-11-21"}}
        self.assertEqual(build.page_date("2026-10-01", state), "2026-11-23")
        self.assertEqual(build.page_date("2026-12-04", state), "2026-12-04")
        self.assertEqual(build.page_date("2026-10-01", {"commits": [], "release": {"published": "2026-11-30"}}), "2026-11-30")
        self.assertEqual(build.page_date("2026-10-01", {"commits": [], "release": None}), "2026-10-01")

    def test_page_date_after_fallback_uses_the_good_content(self):
        state = {"commits": [{"sha": "b", "date": "2026-12-05"}], "release": None,
                 "last_good": {"commits": [{"sha": "a", "date": "2026-11-02"}]}}
        self.assertEqual(build.page_date("2026-10-01", state), "2026-11-02")


class SmallHelpersTest(unittest.TestCase):
    def test_count_label(self):
        self.assertEqual([build.count_label(n) for n in (0, 41, 999, 1000, 1234, 12_000, 12_345)],
                         ["0", "41", "999", "1k", "1.2k", "12k", "12.3k"])

    def test_page_url(self):
        self.assertEqual(build.page_url("index.html"), build.SITE + "/")
        self.assertEqual(build.page_url("pt/mac/index.html"), build.SITE + "/pt/mac")
        self.assertEqual(build.page_url("llms.txt"), build.SITE + "/llms.txt")


class IndexNowTest(unittest.TestCase):
    urls = ["https://x/", "https://x/pt", "https://x/mac"]

    def test_only_changed(self):
        now = {"https://x/": "1", "https://x/pt": "2", "https://x/mac": "3"}
        before = {"https://x/": "1", "https://x/pt": "0"}
        self.assertEqual(indexnow.changed_urls(self.urls, now, before), ["https://x/pt", "https://x/mac"])
        self.assertEqual(indexnow.changed_urls(self.urls, now, dict(now)), [])

    def test_everything_without_previous_hashes(self):
        self.assertEqual(indexnow.changed_urls(self.urls, {"https://x/": "1"}, None), self.urls)
        self.assertEqual(indexnow.changed_urls(self.urls, {"https://x/": "1"}, {}), self.urls)


if __name__ == "__main__":
    unittest.main()
