# Plan: the comment tool ("comment-tree")

_Written 2026-12-20 for the owner's idea D (`docs/PLAN_2026-12-18_IDEAS.md`). Plan only: nothing built yet.
Read this whole file before starting; section 9 is the order of work, section 10 the choices still open._

---

## 1. What it is, in one paragraph

A small, standalone Python tool that takes a YouTube or Instagram link and returns its comments **as a tree**
(comments, their replies, replies to those), with **you** deciding how wide each level is ("the top 50 comments,
the top 10 replies of each, the top 3 replies of those"). It lives in **its own folder and git repo** so any
future project can use it, and this app plugs it in where it fetches comments today. "Done" means: on your real
links, it returns the comments you asked for, quickly and reliably, from both platforms, and the multi-song
finder's AI step and run page use the tree.

---

## 2. Why: what happens today (checked in the code 2026-12-20)

| | YouTube | Instagram |
|---|---|---|
| Code | `app/multisong/tools.py` `fetch_comments` → yt-dlp, `max_comments = 25` | same file, `_ig_comments`: one call to `instagram.com/api/v1/media/<id>/comments/` with your cookies |
| What comes back | the first 25 comments **counting replies**, in YouTube's order, **text only** (who replied to whom, likes, pinned: all thrown away) | nothing: **failed in all 166 runs**, the last 40 all with "Expecting value" (Instagram answered with a web page, not data) |
| Used by | only the multi-song finder (`pipeline.py` → `evidence["comments"]` → the AI prompt's "Viewer comments") | same |

Facts that shape the plan:
- **Your Instagram cookies are fine.** `data/instagram_cookies.txt` was exported 2026-12-18 and its login cookie
  (`sessionid`) is valid until 2027-06-14. So the failure is **not** expired cookies. The likely causes, to be
  checked first: (a) the request doesn't look enough like Instagram's own page (missing headers it now expects,
  such as `X-ASBD-ID`, `X-IG-WWW-Claim`, the `Sec-Fetch-*` set); (b) Instagram recognises a Python HTTP client by
  how it opens the secure connection (its "TLS fingerprint") and serves it the login page, which a client that
  copies Chrome's handshake (`curl_cffi`) gets past; (c) the endpoint wants different parameters now.
- **yt-dlp already does most of the YouTube work.** The installed version (2026.10.26) accepts
  `max_comments = "total, top-level, replies, replies-per-thread, depth"` and `comment_sort = top | new`, and every
  comment it returns names its `parent`, so the tree can be rebuilt. What it can't do: a different width per level
  (its reply limit is the same at every depth). We fetch a little wider and trim per level ourselves.
- **How deep the platforms go:** YouTube nests replies up to **3 levels** since late 2025 (comment → reply → reply
  to a reply; anything deeper is flattened onto level 3). Instagram has **2** (comment → replies); a reply to a
  reply stays at level 2 and starts with "@name".
- Single-song finding (`app/resolve/fetch.py`) could ask yt-dlp for comments (`with_comments`) but nothing does.

---

## 3. Where it lives

- **Folder:** `C:\path\to\comment-tree\` (next to this app).
- **Git:** its own repo, `git init` there; **local only** (same rule as everywhere: Claude commits, never pushes;
  you publish it if and when you want). No AI attribution in commits (the global hook enforces it).
- **Python 3.12**, a normal package (`pyproject.toml`, `src/comment_tree/`), its own `.venv` for its tests.
- **This app uses it** by installing it into the app's `.venv` in "editable" mode
  (`.venv/Scripts/python.exe -m pip install -e "../comment-tree"`): the app always runs the tool's current code,
  no copying. A missing tool must not break the app: `tools.fetch_comments` falls back to today's code.
- **Its own memory files**, like this app's: `README.md` (what it is, how to use it), `CLAUDE.md` (rules for
  sessions: local git only, no attribution, the politeness rules below), `docs/NEXT_SESSION.md`, `docs/SPIKE.md`
  (the measurements from step 1), `docs/DECISIONS.md`.

```
comment-tree/
  pyproject.toml            name "comment-tree", deps: yt-dlp, httpx (+ curl_cffi if the spike needs it)
  README.md  CLAUDE.md  docs/
  src/comment_tree/
    __init__.py             fetch(), Thread, Comment, the error types
    model.py                Comment / Thread dataclasses, to_json / from_json
    levels.py               turning "50,10,3" or "top 50, depth 3, last 2" into per-level widths
    trim.py                 cutting a fetched tree down to the widths, counting what was cut
    youtube.py              backend A: yt-dlp; backend B: our own client (only if the spike says so)
    instagram.py            backend A: the web API; fallbacks per the spike
    browser.py              (optional) the headless-browser fallback
    cache.py                optional on-disk cache
    cli.py                  the command line
  tests/                    level maths, trimming, tree building from saved real responses
  scripts/spike.py          the step-1 measurement script
```

---

## 4. What it gives you

### 4.1 Choosing how many comments (the "breadth per level" part)
Width is **per parent**: level 1 = how many top comments; level 2 = how many replies under **each** of those;
level 3 = how many under **each** level-2 reply. Three ways to say it, all ending as a list of widths:

| You write | Widths | Meaning |
|---|---|---|
| `--levels 50,10,3` | 50, 10, 3 | exactly these |
| `--top 50 --depth 3 --last 2` | 50, 10, 2 | shrink evenly (each level the same fraction of the one above: 50 × (2/50)^(i/2)) |
| `--top 50 --depth 3 --keep 0.2` | 50, 10, 2 | each level keeps 20% of the one above (never below 1) |
| `--levels all,all,all` | everything | for small videos or curiosity |

Plus an optional **overall cap** (`--max 400`) so a viral video can't take minutes, and **order**:
`--sort top` (default: most liked / YouTube's "Top") or `--sort new`. Replies come in the platform's order (YouTube:
oldest first; Instagram: top first); the tool re-sorts each level by likes when `--sort top`. Depth is capped at
what the platform has (asking for 3 on Instagram gives 2, and says so).

### 4.2 What comes out
Python: `fetch(url, levels=[50, 10, 3], sort="top", max_total=None, cookies=None) -> Thread`.
JSON (also what the command line prints):
```json
{
  "platform": "youtube", "url": "...", "fetched_at": "2026-12-20T10:00:00Z", "method": "yt-dlp",
  "sort": "top", "levels": [50, 10, 3], "reported_total": 1834,
  "comments": [
    {"id": "Ugx…", "author": "@someone", "text": "song at 1:20?", "likes": 312, "time": "2026-11-02T…",
     "pinned": false, "by_creator": false, "reply_count": 4, "reply_to": null,
     "replies": [ {"id": "…", "author": "@other", "text": "it's Idol by YOASOBI", "likes": 90, "replies": []} ]}
  ],
  "cut_short": {"1": 1784, "2": 37, "3": 5},
  "notes": ["Instagram has 2 levels; level 3 ignored"]
}
```
`cut_short` says how many were left out at each level, so you (and the AI) know it's a sample. Instagram's
"@name" replies keep `reply_to` = the comment they answer when it can be worked out.

### 4.3 Command line
```
comment-tree <url> --levels 50,10,3 --sort top            # prints the tree, indented
comment-tree <url> --top 50 --depth 3 --last 2 --json      # the JSON above
comment-tree <url> ... --cookies path/to/cookies.txt       # Instagram (default: the env var or ./cookies.txt)
```

### 4.4 When something goes wrong
Clear error types instead of a silent empty list: `CookiesExpired` ("your Instagram cookies expired: export them
again"), `Blocked` (the platform refused, with when to retry), `RateLimited` (backed off and gave up),
`CommentsOff`, `NotFound`, `Unsupported` (not a YouTube or Instagram link). The app shows these words on the run
page instead of "Expecting value".

---

## 5. How it gets the comments (methods, in order of preference)

The rule: **the simplest method that works on your real links, with the next one as an automatic fallback.**
Which methods stay is decided by step 1's measurements, not guessed.

### YouTube
- **A. yt-dlp** (preferred: installed, maintained, follows YouTube's changes). Ask it for a bit more than needed
  (`max_comments = "<cap>,<level 1>,all,<max(level 2, level 3) + a margin>,<depth>"`, `comment_sort` = top/new),
  rebuild the tree from each comment's `parent`, then trim each level to its width. To check in the spike: that
  3-level replies really come back nested, how long 50/10/3 takes, how many requests it makes.
- **B. our own small client** for the same internal YouTube API yt-dlp uses (`youtubei/v1/next` with continuation
  tokens), only if A over-fetches badly (slow) or loses the nesting. It fetches exactly the widths asked for.
- **Not used:** Google's official API (needs a key, a daily quota, and only shows 5 replies per thread inline).

### Instagram
1. **Find why today's call fails** (one request, look at the status, where it redirects, what kind of page comes
   back), then fix it in the cheapest way: (a) add the headers Instagram's own page sends; if not enough,
   (b) `curl_cffi` impersonating Chrome; if not enough, (c) the new parameters/endpoint.
2. **The web API, with replies:** `/api/v1/media/<id>/comments/?can_support_threading=true&permalink_enabled=false`
   (paged with `min_id`), and for each comment we keep, `/api/v1/media/<id>/comments/<comment_id>/child_comments/`
   (paged with `max_id`). Lightest and fastest: a few requests per reel.
3. **The GraphQL queries Instagram's page uses**, if 2 is closed off.
4. **A hidden headless browser** (Playwright + Chromium, logged in with your cookies): opens the reel like a
   person, scrolls, opens replies, and reads the data the page itself receives (not the HTML), so it survives
   Instagram renaming things. Near-certain but heavy: ~300 MB to install, ~10 s and a few hundred MB of memory per
   reel. **On this borrowed laptop, only if 1–3 all fail**; otherwise kept for later.
5. **`instaloader`**, if its comment support still works (check in the spike; it has been unreliable).
- **Not used:** paid scraping services (cost, and your links would go to a third party).

### Later, maybe: TikTok (open question in section 10). The design leaves room: one file per platform.

---

## 6. Ground rules (politeness and safety)
- Your own Instagram login only; cookies are read from your file, never copied anywhere, never logged.
- Slow and polite: about 1–2 s between Instagram calls, backing off (and stopping) when told to; the YouTube side
  keeps yt-dlp's own pacing. A run asks for a few hundred comments at most.
- Instagram's terms forbid automated collection; at your personal scale with your own account the realistic risk is
  a temporary block or a "was this you?" check, which the pacing and backing off are for. If Instagram starts
  asking for checks, the tool stops and says so rather than pushing on.
- **Cache** (optional, on by default): the JSON for a link + settings is kept for a day in
  `%LOCALAPPDATA%\comment-tree\cache` (or a folder the caller gives), so re-running a multi-song run doesn't fetch
  the same comments again.

---

## 7. Plugging it into this app
1. **Fetching:** `app/multisong/tools.py` `fetch_comments` calls `comment_tree.fetch` (Instagram with
   `config.IG_COOKIES_PATH`); if the package is missing or errors, today's code runs and the error is recorded.
2. **Settings** (Setup → Multi-song finder): "Comments to read" with the widths (default to decide, e.g. 50, 10, 3),
   "Order: top / newest". New keys in `config.DEFAULT_SETTINGS` + `settings_spec.py` + a `data-setting` row.
3. **The run's trace** keeps the whole tree (it's the run's evidence; D7 says every step is recorded).
4. **The run page** shows the comments nested, folded after the first few, with likes, "pinned" and "by the
   uploader" marks, and the `cut_short` counts ("+1,784 more comments not read").
5. **The AI prompt** gets the tree as indented lines (`- [312 likes] song at 1:20?` / `  - [90] it's Idol by
   YOASOBI`), most liked first, within a character budget so a huge thread can't crowd out the rest of the
   evidence. Replies matter: they're often where someone answers "what's the song?".
6. **Later, optional:** single-song finding could read comments when the title and description find nothing
   (`resolve/fetch.py` already has the switch). Separate decision.
7. Docs: a D# entry, ARCHITECTURE (multi-song evidence), the guide's multi-song page (where comments come from,
   how the widths work), PROJECT_STATE, guide data rebuilt.

---

## 8. How we'll know it works
- **Unit tests** (in the tool's repo): the level maths (50 → 10 → 2 cases, `all`, minimum 1), trimming (widths
  respected per parent, `cut_short` right), tree building from **saved real responses** (one YouTube video with
  3-level replies, one Instagram reel with replies), the error types.
- **Live check** (`scripts/spike.py`, reused later as a smoke test): ~10 of your YouTube links and ~10 of your
  Instagram reels from the backlog (videos with comments; some multi-song). For each method: did it work, comments
  and levels returned, seconds, requests made, memory. Written to `docs/SPIKE.md`.
- **In this app:** a multi-song run on an Instagram reel shows its comments for the first time; the AI step's
  prompt contains the tree; old runs' pages still open.

---

## 9. The order of work (each step ends in something you can check)

| # | Step | Ends with |
|---|---|---|
| 0 | Make the folder, `git init`, the package skeleton, README / CLAUDE.md / NEXT_SESSION | an empty tool that installs and runs `comment-tree --help` |
| 1 | **Spike** (`scripts/spike.py`): YouTube via yt-dlp on 10 links; Instagram: diagnose today's failure, then try the fixes in order (headers → curl_cffi → endpoint), then replies | `docs/SPIKE.md` with numbers; the methods chosen (you see it before step 3) |
| 2 | The model, level maths, trimming, JSON, error types + their tests | tests pass on saved responses |
| 3 | YouTube backend (A; B only if the spike said so) | `comment-tree <youtube link> --levels 50,10,3` prints a correct tree |
| 4 | Instagram backend (the method the spike picked, plus its fallback) | same for a reel, with replies |
| 5 | Command line polish, cache, pacing / back-off | the README's examples all work |
| 6 | Plug into this app (section 7: fetching, settings, trace, run page, AI prompt) | a real multi-song run shows a nested comment tree from Instagram |
| 7 | Docs here (D#, ARCHITECTURE, guide, PROJECT_STATE) and there | guide explains it; status files current |

Steps 0–1 don't depend on any open choice below, so they can start straight away. Rough size: 0–1 one session;
2–5 one or two; 6–7 one.

---

## 10. Your choices (needed before step 2 or 6; the plan's suggestion in bold)
1. **Name:** **comment-tree**? (folder, package and command all share it)
2. **Default widths in this app:** **50, 10, 3** (about 50 + 500 + 1,500 at most, usually far fewer since most
   comments have no replies), or smaller (30, 5, 2) for speed?
3. **Width per parent** (each comment gets up to N replies) **— suggested —** or a total per level (N replies
   across the whole level)?
4. **Default order:** **top** (most liked first) or newest?
5. **Headless browser** (300 MB, heavy) as Instagram's last resort: **only if nothing lighter works**, and maybe
   not on this borrowed laptop?
6. **Cache** comments for a day: **yes**?
7. **TikTok** later: yes / no / decide later?

---

## 11. Risks and what we do about them
| Risk | What we do |
|---|---|
| Instagram blocks or changes its API | the fallback chain (section 5); clear errors; the browser as the last resort |
| Your Instagram account gets a check or a short block | pacing, back-off, stop on the first check; your login is the only one used |
| YouTube changes its internals | yt-dlp follows them (update it); our own client only if needed |
| A viral video takes forever | the overall cap and per-level widths; YouTube "Top" order puts the useful ones first |
| The app breaks if the tool is missing | `fetch_comments` keeps today's code as the fallback |
| The AI prompt gets too long | the character budget, most liked first |
