# menew-site

The website of Menew: **https://menew.pururucos.com.br** (Firebase Hosting, project `menew-prd`).

This repository owns the layout, the overview page, the comparison pages, the shared strings, SEO and the deploy. The
text and screenshots of each platform page live in that platform's own repository, so the people who change an app
also change its page, in the same pull request.

| Part of the site | Lives in |
| --- | --- |
| Layout and look (`site/templates/*.html`), overview `/` `/pt` `/de` `/es` `/zh`, comparisons `/vs` and `/vs/*` | this repo |
| Shared strings (navigation, footer, overview texts) in 5 languages | this repo, `site/i18n/<lang>.json` |
| "More apps by Pururucos" band and footer credit | this repo, `site/family.json` + `static/assets/family/` |
| SEO: canonical, hreflang, `sitemap.xml`, `robots.txt`, `llms.txt`, JSON-LD, og images, IndexNow, the 404 page | this repo |
| Hosting config: `firebase.json`, `.firebaserc`, `hosting-redirect/` | this repo |
| `/mac` texts and screenshots (also the screenshots on the overview) | [Quost/menew](https://github.com/Quost/menew) `site/` |
| `/linux` texts and screenshots | [Quost/menew-linux](https://github.com/Quost/menew-linux) `site/` |
| `/windows` texts (and screenshots, once there are some) | [Quost/menew-windows](https://github.com/Quost/menew-windows) `site/` |
| Versions, download links, preview/stable labels, whether Windows is released | GitHub Releases of each app repo, read at build time |

Generated files are never committed: CI builds the site into `public/` and deploys it.

## How it works

```
 Quost/menew          site/content.json + docs/assets/   ─┐
 Quost/menew-linux    site/content.json + docs/assets/   ─┼─ shallow sparse clone of main ─┐
 Quost/menew-windows  site/content.json (+ assets)       ─┘                                │
 GitHub Releases API  latest release of each repo  ────────────────────────────────────────┤
                                                                                           ▼
 this repo: templates, shared strings, static files ──────────────────────▶ scripts/build.py ─▶ public/ ─▶ checks ─▶ Firebase
```

`scripts/build.py` (Python standard library only):

1. copies `static/` (IndexNow key, og images, Pururucos images) into `public/`, plus the shared stylesheet
   `site/templates/site.css` as `/assets/site.<hash>.css`;
2. for each platform in `platforms.json`, takes the app repo's `site/` folder from `main` (or a local folder, see
   below) and validates it against the content contract (`scripts/content.py`);
3. asks the GitHub Releases API for each app's latest release;
4. renders every page in the 5 languages, plus `404.html`, `sitemap.xml`, `robots.txt`, `llms.txt` and `build.json`,
   writing `width`/`height` on every screenshot (read from the PNG, WebP or GIF header), then publishes only the app
   files the pages, structured data or CSS refer to (a PNG brings its WebP and the other way round);
5. runs `scripts/check.py` on the result. Any problem fails the build, so nothing broken is ever deployed.

## Content contract (for app repositories)

Each app repository has a `site/` folder at its root:

```
site/
  content.json   required: the page texts in 5 languages
  assets/        optional: screenshots (or point "assets" elsewhere in the repo, see below)
  README.md      recommended: a short note for contributors
```

`site/content.json`:

```json
{
  "contract": 1,
  "platform": "linux",
  "assets": "../docs/assets",
  "texts": {
    "en": { "title": "Menew for Linux: …", "h1": "Menew for <span class=\"grad\">Linux</span>", "…": "…" },
    "pt": { "…": "…" },
    "de": { "…": "…" },
    "es": { "…": "…" },
    "zh": { "…": "…" }
  }
}
```

| Field | Meaning |
| --- | --- |
| `contract` | Always `1` for now. A future incompatible change bumps it. |
| `platform` | `mac`, `linux` or `windows` (the key in `platforms.json`). |
| `assets` | Optional. Folder with the screenshots, relative to `site/`, inside the repository. Default `assets` (that is, `site/assets/`). The Mac and Linux repos use `../docs/assets`, the folder their README already uses, so there is a single copy of each image. |
| `texts` | One object per language: `en`, `pt`, `de`, `es`, `zh`, no others. Every language has exactly the keys of `en`. Values are non-empty strings and may contain a little inline HTML: `<b>`, `<strong>`, `<i>`, `<em>`, `<code>`, `<kbd>`, `<span class="…">`, `<br>`, `<small>`, `<sup>`, `<sub>`, `<a href="https://…">` (or a `/path` or `#anchor` on this site, never `//host`). No scripts, styles, iframes or event handlers. Texts also go into attributes (`alt`, `content`), so a plain `"` or a `<` that does not open one of those tags fails: write `&quot;` (or typographic quotes) and `&lt;`. |

Which keys a page needs is decided by its template here: every `{{key}}` in `site/templates/<platform>.html` that is not
filled by the build or taken from the shared strings (`platforms.json` → `shared`), plus the keys the build reads
directly (`platforms.json` → `required`). The validator prints the exact list of what is missing.

Screenshots: English at the top of the assets folder (`palette-dark.png`), other languages in a subfolder named after the
language (`pt/palette-dark.png`). Allowed types: png, webp, jpg, gif, svg, mp4, webm. Other subfolders are ignored. When a
`.webp` sits next to a `.png`, pages use the WebP. Every screenshot a template shows through `{{shots}}/…` must exist for
all 5 languages. They are published under the platform's URL: Mac at `/assets/…` (the overview uses them too), Linux at
`/assets/linux/…`, Windows at `/assets/windows/…`. Only files the site refers to are published; the others stay in the
app repo. An SVG file containing `<script`, an event handler (`onload=` and so on), `javascript:` or `<foreignObject`
fails validation, and the site serves every SVG under `/assets/` with a sandboxing `Content-Security-Policy`.

Validate a content folder (what the app repos' CI runs, by checking out this repo):

```sh
python3 scripts/content.py linux ../menew-linux/site
```

Rules of the contract:

- A malformed `content.json`, a missing language, a missing key or a missing screenshot is reported with a message
  that names the repository, the language and the key. Pull request checks here fail on it. Deploys do not stop: they
  build that platform from the content the live site was built from (the commit recorded in the live `build.json`), show
  the problem as a warning on the run, and deploy everything else. The broken platform's page stays as it was until its
  repository is fixed (see "Last good content" below).
- Windows is the only platform with a fallback: if `Quost/menew-windows` has no `site/content.json` on `main`, the build
  uses `site/fallback/windows/` here (the "coming soon" texts).
- Content is merged into the HTML as written, so review content pull requests like code.

## Versions and releases

Nothing to flip by hand. At build time:

- **Mac**: the latest non-prerelease release of `Quost/menew` that has `Menew.dmg` uploaded gives the version, the DMG
  size and the download link (that release's own `Menew.dmg` URL) on the overview, `/mac`, the structured data and
  `llms.txt`. A newer release whose DMG is still uploading is skipped until the file is there.
- **Linux**: the newest release of `Quost/menew-linux` that has a `*_amd64.deb`, prereleases included. A prerelease shows
  "Preview", a normal release shows "Stable", on `/linux` and on the overview card. The `.deb` and the AppImage of that
  release are linked directly.
- **Windows**: while `Quost/menew-windows` has no published release, `/windows` is the "coming soon" page (`noindex`,
  not in the sitemap). As soon as it has one (draft releases do not count), `/windows` becomes a download page for that
  release, gets `index, follow` and joins the sitemap, the overview card and `/mac` show it as Preview or Stable.
  The texts for both states are in the Windows content (`win_*` and `win_dl_*`).

The file a release must have is `asset` in `platforms.json` (a name or an `fnmatch` pattern; no `asset` means any
published release counts). Versions, sizes, download links and the GitHub star counts are written into the pages at
build time: visitors' browsers never call the GitHub API. The stars are read once per build (they are not part of the
fingerprint, so they refresh with the next build for any other reason).

On Windows and Linux the download buttons point straight at the file: `Menew-win-x64-Setup.exe` (the ARM64 one when the
browser says the processor is ARM), the `.deb`, or the AppImage for visitors whose browser names a distribution that
does not take `.deb` packages.

## SEO details

- **Dates**: each page has its own `lastmod` in the sitemap and `dateModified` in its JSON-LD: the overview follows its
  template, the shared strings, `site/family.json`, the Mac content and the Mac release; `/mac`, `/linux` and `/windows`
  follow their template, their content and their release; `/vs` follows `site/compare.json` and its template.
- **404**: `site/templates/404.html` becomes `public/404.html`, which Firebase Hosting serves for any address that does
  not exist. It is `noindex`, has no canonical and links to `/`, `/mac`, `/linux` and the other languages.
- **No em-dash**: the build fails when `site/i18n/*.json` or `site/compare.json` contains U+2014.
- **Accessibility**: every page has a skip link to `<main id="main">`; the language menu has a translated label, goes
  to the picked language on a mouse or touch pick, and on Enter (or its Go button) from the keyboard; the gallery buttons
  and the demo video's pause button have translated labels, and the video does not play for visitors who ask for less
  motion.

## Automatic sync (no cross-repo tokens)

The app repositories never call this one. `.github/workflows/deploy.yml` runs:

- on every push to `main` and on manual runs: always builds (and deploys, when enabled);
- every 30 minutes (at :13 and :43 past the hour): first computes a **fingerprint** with a handful of API calls (`python3 scripts/sources.py`):
  for each app repo, the SHA of the latest commit on `main` touching `site/` (and the assets folder its `content.json`
  points to) plus its latest release id and tag, and this repo's commit. If it equals the `fingerprint` in
  https://menew.pururucos.com.br/build.json (written by the last build, served with `Cache-Control: no-cache`), the run
  stops there. Otherwise it builds and deploys.

So a merged content change or a new release reaches the site within about 30 minutes, with no secrets in the app repos.
The scheduled poll only runs while `DEPLOY_ENABLED` is `true`. Pushes that only change Markdown files or `LICENSE` do not
trigger a deploy.

GitHub API calls retry on rate limits (HTTP 403/429), waiting as long as `Retry-After` or `x-ratelimit-reset` asks, up to
60 seconds. A failed `git clone` stops the build with git's own error message.

### Last good content

One broken app repository must not block the whole site, so deploys run `scripts/build.py --last-good`:

- when a platform's content on `main` is invalid (or missing), the build reads the live
  https://menew.pururucos.com.br/build.json, clones that platform's repository at the commit recorded there
  (`platforms.<platform>.head`, else its newest `commits` entry), validates it and builds the page from it;
- the run gets a `::warning::` annotation naming the repository and the exact problem (language, key, file);
- the new `build.json` keeps the last good commits (and the broken ones and the error under `last_good`), so later builds
  fall back to the same content; its fingerprint still uses the broken commits, so the scheduled poll does not rebuild
  every 30 minutes, only when the app repository changes again;
- when there is nothing usable (no live `build.json`, or the recorded content fails too), the build fails as before.

Pull request checks here stay strict by default (a broken app repo fails them, so nobody misses it). When a change here
must go in while an app repo is broken, set the repository variable `CI_LAST_GOOD` to `true`: CI then builds like a
deploy. Remove the variable once the app repo is fixed. Locally: `python3 scripts/build.py --last-good` (or
`MENEW_LAST_GOOD=1`).

## Deploy

- Keyless: `google-github-actions/auth` with Workload Identity Federation, using the repo variables `WIF_PROVIDER` and
  `WIF_SERVICE_ACCOUNT` (service account with Firebase Hosting Admin and Service Usage Consumer on `menew-prd`). No JSON key.
- Then `firebase-tools` (pinned) deploys three targets: `menew` → site `menew-pururucos` (menew.pururucos.com.br, folder
  `public/`), `menew-legacy` → site `menew` (menew.web.app) and `menew-legacy-prd` → site `menew-prd` (menew-prd.web.app).
  The two legacy sites only 301 every path to the new domain (`hosting-redirect/`). Firebase allows one site per target.
- After a deploy, `scripts/indexnow.py` pings IndexNow with the sitemap URLs (plus `/llms.txt` and `/sitemap.xml`) whose
  content changed: `build.json` keeps a hash of every page (`pages`), and the workflow saves the live `build.json` before
  deploying to compare. Without previous hashes it sends every URL.
- **Deploying is gated by the repo variable `DEPLOY_ENABLED`**. Anything other than `true` builds, checks and uploads
  the result as the `site` artifact, without deploying.
- Actions are pinned by commit SHA; Dependabot proposes updates weekly.

## Pull requests

`.github/workflows/ci.yml` (job **Build and check site**) builds the whole site from the app repos' current `main` and
the latest releases and runs the same checks as a deploy. The built site is attached as an artifact. It is strict about
app content unless the repository variable `CI_LAST_GOOD` is `true` (see "Last good content").

## Preview locally

Python 3.10+ and git. No packages to install.

```sh
python3 scripts/build.py --serve                        # build from GitHub, then open http://localhost:8000
python3 scripts/build.py --content mac=../menew/site --content linux=../menew-linux/site --serve
python3 scripts/build.py --content windows=fallback     # force the Windows "coming soon" fallback
python3 scripts/build.py --offline --content mac=../menew/site --content linux=../menew-linux/site  # no network
python3 scripts/build.py --last-good                    # broken app content falls back to what the live site uses
```

`--content platform=path` points at a local `site/` folder (an app repo checkout, any branch). The same works with
environment variables: `MENEW_CONTENT_MAC`, `MENEW_CONTENT_LINUX`, `MENEW_CONTENT_WINDOWS`. With `--offline` the versions
show as `dev` and Windows uses the fallback. The GitHub API is used anonymously unless `GITHUB_TOKEN` is set or the
GitHub CLI is logged in (`gh auth token`). On Windows, run with `PYTHONUTF8=1` (`py -3` works too).

## Add a platform

1. In the app repo: add `site/content.json` (and screenshots) following the contract.
2. Here: add an entry to `platforms.json` (`repo`, `page`, `template`, `assets_url`, `release` = `stable` or `any`,
   `asset` (the download a release must have), `fallback`, `shared`, `required`, `screenshots`), a template in `site/templates/`, a `build_<platform>` method in
   `scripts/build.py` (and a call in `Build.run`), the platform in `PAGES` of `scripts/check.py` and in the sitemap
   (`build_seo`), and links to it from the overview.
3. In the app repo's CI, validate the content with this repo's validator (see the Mac or Linux repo for the job).
4. Open a pull request here; CI builds everything and checks every link.

## Other tasks

- **Pururucos band**: `python3 scripts/sync-family.py` refreshes `site/family.json` and `static/assets/family/` from
  https://pururucos.com.br/products.json. Manual on purpose, so the build never depends on that site.
- **Link-preview images** (`static/assets/og/<lang>.png`, 1200×630): `swift scripts/make-og.swift ../menew/docs/assets`
  on a Mac, after changing the overview title or badge, or when the Mac screenshots they show change. Commit the PNGs.
- **IndexNow key**: `static/df850856e8360dcdd128c85eb1c159fd.txt`. Public by design. Do not rename it.
- **Visit counter**: GoatCounter, cookieless (`GOATCOUNTER` in `scripts/build.py`). Never add cookies or another tracker.

## Layout

```
platforms.json            platforms: repo, page, template, asset URL, release channel, fallback, keys
site/templates/           overview.html, mac.html, linux.html, windows.html, compare.html, 404.html, and site.css
                          (the shared stylesheet, published as /assets/site.<hash>.css and cached for a year)
site/i18n/<lang>.json     shared strings and overview texts (5 languages)
site/compare.json         the /vs pages
site/family.json          Pururucos products (scripts/sync-family.py)
site/fallback/windows/    Windows "coming soon" content, used while menew-windows has none
static/                   copied as is: IndexNow key, assets/og, assets/family
scripts/build.py          the build (and --serve)
scripts/content.py        the content contract and its validator
scripts/sources.py        clones, GitHub API, fingerprint
scripts/check.py          output checks
tests/                    unit tests (python3 -m unittest discover -s tests)
scripts/indexnow.py       IndexNow ping
firebase.json .firebaserc hosting-redirect/   Firebase Hosting
```

## License

The code is GPL-3.0 (see [LICENSE](LICENSE)), like the apps. The name, logo, website texts, screenshots and visual
identity are not covered: see [TRADEMARK.md](TRADEMARK.md).
