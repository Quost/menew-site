#!/usr/bin/env python3
"""Tells IndexNow (Bing, Yandex, Naver, Seznam…) that pages changed, so they are recrawled in hours, not weeks.
Bing also feeds ChatGPT search. Run only after a successful deploy:

    python3 scripts/indexnow.py public                                  # every URL of the sitemap
    python3 scripts/indexnow.py public --previous live-build.json       # only the pages that changed since that build

Sends the URLs of public/sitemap.xml plus /llms.txt and /sitemap.xml. With --previous (the build.json that was live
before the deploy), only those whose content hash ("pages" in build.json) differs, so search engines are not asked to
recrawl pages that did not change; without it, or when that file has no hashes, all of them. The key is public by design:
it is served at https://menew.pururucos.com.br/df850856e8360dcdd128c85eb1c159fd.txt (static/). Never fails the
workflow: a ping that does not go through only prints a warning.
"""
import json
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

HOST = "menew.pururucos.com.br"
KEY = "df850856e8360dcdd128c85eb1c159fd"


def changed_urls(urls, pages, previous):
    """The URLs whose hash in `pages` differs from `previous` (both {url: hash}); all of them without previous hashes."""
    if not isinstance(previous, dict) or not previous:
        return list(urls)
    return [u for u in urls if not pages.get(u) or previous.get(u) != pages.get(u)]


def read_pages(path):
    try:
        pages = json.loads(Path(path).read_text(encoding="utf-8")).get("pages")
        return pages if isinstance(pages, dict) else None
    except (OSError, ValueError, AttributeError):
        return None


def main(argv):
    args = argv[1:]
    previous_file = None
    if "--previous" in args:
        i = args.index("--previous")
        previous_file = args[i + 1] if i + 1 < len(args) else None
        del args[i:i + 2]
    out = Path(args[0] if args else "public")
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    urls = [e.text for e in ET.parse(out / "sitemap.xml").getroot().findall("s:url/s:loc", ns)]
    urls += [f"https://{HOST}/llms.txt", f"https://{HOST}/sitemap.xml"]
    previous = read_pages(previous_file) if previous_file else None
    urls = changed_urls(urls, read_pages(out / "build.json") or {}, previous)
    if previous is None:
        print("IndexNow: no previous page hashes, sending every URL")
    if not urls:
        print("IndexNow: no page changed, nothing to send")
        return 0
    body = json.dumps({"host": HOST, "key": KEY, "keyLocation": f"https://{HOST}/{KEY}.txt", "urlList": urls}).encode()
    req = urllib.request.Request("https://api.indexnow.org/indexnow", data=body, method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "menew-site-build"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            print(f"IndexNow: HTTP {r.status} ({len(urls)} URLs)")
            print("\n".join(f"  {u}" for u in urls))
    except urllib.error.HTTPError as e:
        print(f"::warning::IndexNow: HTTP {e.code} {e.read()[:200]!r}")
    except (urllib.error.URLError, TimeoutError) as e:
        print(f"::warning::IndexNow: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
