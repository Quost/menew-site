#!/usr/bin/env python3
"""Where the app repositories' content and releases come from, and the fingerprint of a build.

The build reads, for each platform in platforms.json:
  - its content (site/ of the app repo at main): a shallow, sparse git clone, or a local folder given with
    --content mac=../menew/site (or MENEW_CONTENT_MAC=...), or the site's fallback (Windows only);
  - its latest release (GitHub Releases API): version, link, prerelease flag, and the file people download
    ("asset" in platforms.json: a release without it is skipped);
  - the latest commit on main that touched its content (GitHub commits API), for the fingerprint and the page dates.

The fingerprint is a hash of: this repo's commit + each platform's content commit(s) + release id/tag. The build writes it
to /build.json; the scheduled workflow recomputes it from the API (a few small requests) and skips the build when the
live site already has it:

    python3 scripts/sources.py                      # print the current fingerprint and its inputs
    python3 scripts/sources.py --compare URL        # also compare with URL (the live build.json); sets changed=true|false
                                                    # in $GITHUB_OUTPUT when running in GitHub Actions

Set GITHUB_TOKEN (Actions does) to avoid the API's low anonymous rate limit; locally `gh auth token` is used if present.
"""
import datetime
import fnmatch
import hashlib
import json
import os
import posixpath
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from content import ROOT, load_config

API = "https://api.github.com"
_TOKEN = None


def token():
    global _TOKEN
    if _TOKEN is None:
        _TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
        if not _TOKEN and shutil.which("gh"):
            try:
                _TOKEN = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=10).stdout.strip()
            except (OSError, subprocess.SubprocessError):
                _TOKEN = ""
    return _TOKEN


def http_get(url, accept="application/vnd.github+json", auth=True, timeout=30):
    headers = {"Accept": accept, "User-Agent": "menew-site-build", "X-GitHub-Api-Version": "2022-11-28"}
    if auth and token() and url.startswith(API):
        headers["Authorization"] = f"Bearer {token()}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


MAX_WAIT = 60  # seconds: the longest a rate-limited request waits before its retry


def retry_delay(code, headers, now=None):
    """Seconds to wait before retrying a rate-limited request (HTTP 403/429), capped at MAX_WAIT; None when the response
    is not a rate limit (a plain 403 is a real refusal). Honors Retry-After, then x-ratelimit-reset when nothing is left."""
    if code not in (403, 429):
        return None
    headers = {k.lower(): v for k, v in (headers or {}).items()}
    retry_after = headers.get("retry-after", "").strip()
    if retry_after.isdigit():
        return min(int(retry_after), MAX_WAIT)
    reset = headers.get("x-ratelimit-reset", "").strip()
    if headers.get("x-ratelimit-remaining", "").strip() == "0" and reset.isdigit():
        now = time.time() if now is None else now
        return min(max(int(reset) - int(now), 0) + 1, MAX_WAIT)
    return 5 if code == 429 else None


def api(path, accept="application/vnd.github+json", missing_ok=False, attempts=3):
    for attempt in range(1, attempts + 1):
        wait = 2 * attempt
        try:
            body = http_get(API + path, accept)
            return body if accept.endswith("raw") else json.loads(body)
        except urllib.error.HTTPError as e:
            if missing_ok and e.code == 404:
                return None
            limited = retry_delay(e.code, dict(e.headers or {}))
            if (e.code < 500 and limited is None) or attempt == attempts:
                detail = e.read().decode("utf-8", "replace")[:300]
                raise SystemExit(f"GitHub API {path}: HTTP {e.code} {detail}") from None
            if limited is not None:
                wait = limited
                print(f"GitHub API {path}: rate limited (HTTP {e.code}), retrying in {wait} s", file=sys.stderr)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if attempt == attempts:
                reason = getattr(e, "reason", e)
                raise SystemExit(f"GitHub API {path}: {reason} (use --offline to build without the network)") from None
        time.sleep(wait)


def release_asset(rel, pattern):
    """The uploaded file of a release (GitHub API object) whose name matches `pattern` (fnmatch, e.g. "Menew.dmg" or
    "*_amd64.deb"), as {"name", "url", "size"}; None when the release does not have it (yet)."""
    for a in sorted(rel.get("assets") or [], key=lambda a: a.get("name", "")):
        if a.get("state", "uploaded") == "uploaded" and fnmatch.fnmatchcase(a.get("name", ""), pattern):
            return {"name": a["name"], "url": a["browser_download_url"], "size": a.get("size") or 0}
    return None


def choose_release(releases, channel, asset=None):
    """Newest published release of a list (GitHub API, newest first): "stable" skips prereleases, "any" takes them too;
    with `asset`, a release without that file (e.g. still uploading) is skipped. None when there is none."""
    for rel in releases or []:
        if rel.get("draft"):
            continue
        if channel == "stable" and rel.get("prerelease"):
            continue
        picked = release_asset(rel, asset) if asset else None
        if asset and not picked:
            continue
        # the files people download (the Linux page links the .deb and the AppImage directly)
        files = {a["name"]: a["browser_download_url"] for a in rel.get("assets") or [] if a.get("state", "uploaded") == "uploaded"}
        return {"tag": rel["tag_name"], "id": rel["id"], "prerelease": bool(rel["prerelease"]),
                "url": rel["html_url"], "published": (rel.get("published_at") or "")[:10], "files": files, "asset": picked}
    return None


def pick_release(repo, channel, asset=None):
    """choose_release() over the repo's 20 newest releases."""
    return choose_release(api(f"/repos/{repo}/releases?per_page=20"), channel, asset)


def stars(repo):
    """Stargazer count of a repo, or None when the API does not answer (the pages then show no count)."""
    try:
        return int((api(f"/repos/{repo}") or {})["stargazers_count"])
    except (SystemExit, KeyError, TypeError, ValueError) as e:
        print(f"stars of {repo} not available ({e})", file=sys.stderr)
        return None


def assets_path(doc):
    """Repo-relative folder of the screenshots declared by a content.json (default site/assets)."""
    p = posixpath.normpath(posixpath.join("site", doc.get("assets") or "assets"))
    return None if p.startswith("..") else p


def last_commit(repo, path):
    commits = api(f"/repos/{repo}/commits?sha=main&path={path}&per_page=1")
    if not commits:
        return None
    c = commits[0]
    return {"sha": c["sha"], "date": c["commit"]["committer"]["date"][:10]}


def remote_state(platform, cfg):
    """What the fingerprint needs for one platform, from the API only (no clone)."""
    repo = cfg["repo"]
    raw = api(f"/repos/{repo}/contents/site/content.json?ref=main", "application/vnd.github.raw", missing_ok=True)
    state = {"repo": repo, "release": pick_release(repo, cfg["release"], cfg.get("asset"))}
    if raw is None:
        # without a fallback this is a content problem: the build reports it (or uses the last good content)
        state.update(content="fallback" if cfg.get("fallback") else "missing", commits=[])
        return state
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError:
        doc = {}
    paths = ["site"]
    ap = assets_path(doc)
    if ap and not (ap == "site" or ap.startswith("site/")):
        paths.append(ap)
    commits = [c for c in (last_commit(repo, p) for p in paths) if c]
    state.update(content="repo", paths=paths, commits=commits)
    return state


def local_state(platform, cfg, site_dir, offline=False):
    """Same as remote_state, for a local content folder (--content): commit info from its git history if any."""
    site_dir = Path(site_dir).resolve()
    commits = []
    try:
        top = subprocess.run(["git", "-C", str(site_dir), "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                             check=True).stdout.strip()
        doc = json.loads((site_dir / "content.json").read_text(encoding="utf-8")) if (site_dir / "content.json").exists() else {}
        ap = posixpath.relpath(posixpath.normpath(posixpath.join(site_dir.as_posix(), doc.get("assets") or "assets")),
                               Path(top).resolve().as_posix())
        out = subprocess.run(["git", "-C", top, "log", "-1", "--format=%H %cs", "--", site_dir.as_posix(), ap],
                             capture_output=True, text=True).stdout.split()
        dirty = subprocess.run(["git", "-C", top, "status", "--porcelain", "--", site_dir.as_posix(), ap],
                               capture_output=True, text=True).stdout.strip()
        if out:
            commits.append({"sha": out[0] + ("-dirty" if dirty else ""),
                            "date": datetime.date.today().isoformat() if dirty else out[1]})
    except (subprocess.CalledProcessError, OSError, ValueError):
        pass
    if not commits:
        commits.append({"sha": "local", "date": datetime.date.today().isoformat()})
    release = None if offline else pick_release(cfg["repo"], cfg["release"], cfg.get("asset"))
    return {"repo": cfg["repo"], "release": release, "content": f"local:{site_dir.name}", "commits": commits}


def site_commit():
    sha = os.environ.get("GITHUB_SHA") or subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True,
                                                         text=True).stdout.strip() or "unknown"
    dirty = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "--", "site", "static", "scripts", "platforms.json",
                            "firebase.json", "hosting-redirect"], capture_output=True, text=True).stdout.strip()
    return sha + ("-dirty" if dirty and not os.environ.get("GITHUB_ACTIONS") else "")


def fingerprint(site, states):
    """Stable hash of everything that changes the generated site."""
    essence = {"site": site, "platforms": {
        p: {"content": s["content"], "commits": [c["sha"] for c in s.get("commits", [])],
            "release": s["release"] and {"id": s["release"]["id"], "tag": s["release"]["tag"],
                                         "prerelease": s["release"]["prerelease"],
                                         # files are uploaded after the release is created: a build in between must not stick
                                         "files": sorted(s["release"].get("files") or {})}}
        for p, s in sorted(states.items())}}
    return hashlib.sha256(json.dumps(essence, sort_keys=True).encode()).hexdigest()


def git(*args, repo=""):
    """Runs git; a failure stops the build with git's own message instead of a traceback."""
    try:
        return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout
    except subprocess.CalledProcessError as e:
        raise SystemExit(f"git {' '.join(args)} failed for {repo or 'this repo'} (exit {e.returncode}):\n"
                         f"{(e.stderr or e.stdout or '').strip()[:1000]}") from None
    except OSError as e:
        raise SystemExit(f"git is not available ({e})") from None


def clone(repo, workdir, ref=None):
    """Shallow, sparse clone with only site/ (plus the assets folder that content.json points to): main, or the commit
    `ref` (the last good content of a platform, see build.py --last-good)."""
    dest = Path(workdir) / (repo.replace("/", "__") + (f"@{ref[:12]}" if ref else ""))
    url = os.environ.get("MENEW_GIT_BASE", "https://github.com/") + repo + ".git"
    run = lambda *a: git(*a, repo=repo + (f"@{ref[:12]}" if ref else ""))
    if ref:
        run("init", "--quiet", str(dest))
        run("-C", str(dest), "remote", "add", "origin", url)
        run("-C", str(dest), "sparse-checkout", "set", "site")
        run("-C", str(dest), "fetch", "--quiet", "--depth", "1", "--filter=blob:none", "origin", ref)
        run("-C", str(dest), "checkout", "--quiet", "FETCH_HEAD")
    else:
        run("clone", "--quiet", "--depth", "1", "--filter=blob:none", "--sparse", "--branch", "main", url, str(dest))
        run("-C", str(dest), "sparse-checkout", "set", "site")
    doc_path = dest / "site/content.json"
    if doc_path.exists():
        try:
            ap = assets_path(json.loads(doc_path.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            ap = None  # content.load() reports the broken JSON
        if ap and ap != "site" and not ap.startswith("site/"):
            run("-C", str(dest), "sparse-checkout", "add", ap)
    return dest / "site"


def head(site_dir):
    """Commit of a clone made by clone() (recorded in build.json as the platform's exact content snapshot)."""
    return git("-C", str(Path(site_dir).parent), "rev-parse", "HEAD").strip()


def last_good_candidates(entry):
    """Commits to rebuild a platform from, newest first, given its entry in the live build.json ("platforms.<p>"):
    the exact snapshot ("head") when recorded, then each content commit (the newest content commit holds every content
    path as it was, since the others are its ancestors). Local or dirty builds are skipped: they are not on GitHub."""
    shas = []
    if isinstance(entry, dict):
        if isinstance(entry.get("head"), str):
            shas.append(entry["head"])
        commits = [c for c in entry.get("commits") or [] if isinstance(c, dict) and isinstance(c.get("sha"), str)]
        shas += [c["sha"] for c in sorted(commits, key=lambda c: str(c.get("date", "")), reverse=True)]
    seen, out = set(), []
    for sha in shas:
        if len(sha) == 40 and all(ch in "0123456789abcdef" for ch in sha) and sha not in seen:
            seen.add(sha)
            out.append(sha)
    return out


def live_build(url):
    """The live build.json (dict), or None when it cannot be read."""
    try:
        data = json.loads(http_get(f"{url}?t={int(time.time())}", "application/json", auth=False))
        return data if isinstance(data, dict) else None
    except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError, ValueError) as e:
        print(f"live build.json not available ({e})", file=sys.stderr)
        return None


def workdir():
    tmp = tempfile.mkdtemp(prefix="menew-site-")
    import atexit
    atexit.register(shutil.rmtree, tmp, True)
    return tmp


def main(argv):
    compare = None
    if "--compare" in argv:
        compare = argv[argv.index("--compare") + 1]
    config = load_config()
    states = {p: remote_state(p, cfg) for p, cfg in config["platforms"].items()}
    fp = fingerprint(site_commit(), states)
    print(json.dumps({"fingerprint": fp, "platforms": states}, indent=2))
    if compare:
        live = (live_build(compare) or {}).get("fingerprint")
        if live is None:
            print("no live fingerprint: rebuilding")
        changed = live != fp
        print(f"live: {live}\nnow:  {fp}\nchanged: {str(changed).lower()}")
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
                f.write(f"changed={str(changed).lower()}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
