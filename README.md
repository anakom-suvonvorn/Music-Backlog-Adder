# Music Backlog Adder

A personal web app, run on your own computer, for working through a big music backlog: songs and
videos you've sent yourself over the years (LINE chats, iPhone notes, an Obsidian note), from
Instagram reels, YouTube videos, Spotify links and plain text. It reads every source, merges
duplicates, works out which song (or songs) each item is, checks your YouTube Music playlists for
songs you already have, and gives you a quick review loop: listen, pick playlists, add.

It is a single-user tool. Nothing runs in the cloud. The database and your sources stay in `data/`.

## What it does

1. **Reads your sources** (`app/ingest/`): LINE exports, iPhone notes, an Obsidian note. Re-importing a
   newer export only adds what's new. Links are normalised and merged, and the app counts how often you sent each one.
2. **Finds the song** (`app/resolve/`), using plain code first. YouTube: title, chapters, oEmbed.
   Spotify: oEmbed. Text: a search. Instagram reels: the audio is downloaded and recognised with
   Shazam. Items it can't work out go to the **Manual bin**.
3. **Matches it on YouTube Music** (`app/ytmusic/`) and checks a cached copy of your playlists, so
   songs you already have are marked instead of offered again.
4. **Review** (`/review`): one item at a time. You see the item (video, how often you sent it, your
   notes and tags) and decide on its songs: add to playlists, like, reject with a reason, search
   for a better match, skip, keep for later. You can review everything, or choose a pool (a bin,
   dates, sources, kinds, item tags) and an order. Songs play in the page.
5. **Several songs in one video** (`app/multisong/`): a small audio model guesses which videos hold
   more than one song and where they change. For those, a pipeline reads comments, on-screen
   text and Shazam windows, and a language model combines the evidence into a song list. Every
   step is kept and can be inspected on the run's page.
6. **Teaching the detector** (`/train`): mark where each song plays on a timeline; retrain from
   the page.

An add only counts once YouTube confirms it. If the connection is down, adding is switched off
and everything else still works.

## Pages

| | |
|---|---|
| **Review**, **Dashboard** | The review loop; numbers, charts of the review pool, pick odds, Explore with filters |
| **Manual bin**, **Do later**, **Rabbit hole** | Items with no song yet; items you put aside; items to explore further |
| **Rejected**, **Ignored** | Rejected detections (restore, re-detect, find all songs); items hidden from review |
| **Multi-song**, **Train** | Multi-song runs and their full trace; the detector's numbers and the labelling page |
| **Tags**, **AI activity** | Reject reasons and item tags; every language-model call |
| **History**, **Logs** | Every real add; the app's action log |
| **Guide** | A visual, interactive guide to how the whole app works (`docs/guide/`, served at `/guide/`) |
| **Settings** | Look (Tomato or Lime, light or dark, your own colours) and behaviour; connections, sources, playlists and finder settings. Settings save as you change them. |

## Requirements

- **Windows** is the only tested platform (the launchers are `.bat` files; the app itself is plain Python, so
  `python -m uvicorn app.main:app --port 8077` may work elsewhere, untested).
- **Python 3.12**.
- **ffmpeg** on `PATH` (audio and frames).
- **Node.js** on `PATH`. yt-dlp needs it to download from YouTube, and the database browser uses it.
- Optional: an **Anthropic API key** (the multi-song pipeline's final step; without it a local model or plain Shazam results are used), **Ollama** (local language model).

## Install

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install --no-deps tokenizers==0.23.3
npm install
```

The second install is the caption model's tokenizer. Use `--no-deps`: its other dependency is only for downloading, which the app never does. `npm install` is only needed for the database browser.

### Secret files (not in git)

Credentials and your backlog never go into the repo (see `.gitignore`). Each secret file has a
committed `*.example.*` template: copy it and fill in your own values.

| File (gitignored) | Template | What it is |
|---|---|---|
| `oauth_client.json` | `oauth_client.example.json` | Google OAuth client (YouTube Data API v3) |
| `dataapi_token.json` | `dataapi_token.example.json` | Your YouTube login token, written by Settings's reconnect (or `scripts/setup_dataapi.py`) |
| `browser_auth.json` | `browser_auth.example.json` | YouTube Music browser cookies (only for the cookie modes) |
| `instagram_cookies.txt` | `instagram_cookies.example.txt` | Instagram cookies for yt-dlp (needed for reels) |
| `anthropic_key.txt` | `anthropic_key.example.txt` | Anthropic API key (optional) |

`data/` (database, logs, downloaded audio, the detector's files, your source files in
`data/sources/`) is gitignored too and is created when the app first runs.

## Run

- **`Start Music Backlog Adder.bat`**: starts the app without a window (if it isn't running yet) and
  opens http://localhost:8077.
- **Stop:** Settings → App → **Stop the app**. There is no console window to close. After updating the
  Python code, use **Restart the app** there; page and style changes only need a reload.
- **`Stop Music Backlog Adder.bat`**: stops it when the page itself can't be reached (it hangs, or shows "Internal Server Error").
- **`Open DB Studio.bat`**: Drizzle Studio, a browser view of the database (port 4983).
- By hand: `.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8077`.
- **Preview copy** for working on pages: `.\.venv\Scripts\python.exe scripts\run_preview.py` runs on port
  8079 with its own copy of the database (`scripts/preview_db.py` refreshes it), without logins or background work.

### First run
A new install starts empty: no sources, no songs. Trained models come with it (`models/`, see below).
1. **Settings → Connections:** connect (see "Connect YouTube Music" below).
2. **Settings → Playlists:** tick the playlists you add songs to.
3. **Settings → Your files:** add your files: a **LINE chat export** (PC or phone app, any language's dates; "BE"
   Buddhist years are converted), **iPhone notes / plain text** (one thing per line) or an **Obsidian /
   markdown** note. LINE files hold everyone's messages: only yours become items. The app works out who you
   are (whoever sent the most, never the person a phone export says the chat is "with") and shows it; set
   **Your name in LINE** there if it guessed wrong. Or skip files and type things in **Tools → Quick add**.
4. **Review.** Songs are looked up in the background as items come in.

Good to know:
- **The multi-song models come with the app** (`models/`, described in `models/MODELS.md`): the song-change
  detector, the no-music detector and the caption model's trained part, all running on the CPU. They were
  trained on the project owner's videos (mostly Instagram reels and edits), so they may be less sharp on yours;
  when unsure the app still sweeps the whole video with Shazam. Labelling videos and retraining (Tools → Train,
  needs an NVIDIA GPU, see "Training the detector") makes your own, which then replaces the shipped one.
- **The caption model's text encoder** (135 MB, too big for git) is a one-time download: Settings → Multi-song
  finder → **Download**, or `.\.venv\Scripts\python.exe scripts\get_models.py`. Without it only the caption
  check is skipped.
- **Comments** for the multi-song finder come as a tree (top comments, their replies, replies to those) from the
  separate [CommentTree-Fetcher](https://github.com/anakom-suvonvorn/CommentTree-Fetcher) tool, which
  `requirements.txt` installs (pinned to a tested version). If it's ever missing, a simpler built-in reader is
  used (25 YouTube comments, Instagram top comments).
- Instagram needs your browser's cookies in `instagram_cookies.txt` (see "Secret files").

### Command line

```powershell
.\.venv\Scripts\python.exe manage.py import        # read all sources
.\.venv\Scripts\python.exe manage.py resolve 300   # resolve up to 300 pending items
.\.venv\Scripts\python.exe manage.py stats
.\.venv\Scripts\python.exe manage.py ytmusic-test  # check the YouTube Music connection
```

## Connect YouTube Music

Pick a mode in **Settings → Connections** (setting `ytm_auth_mode`). Song search always uses
`ytmusicapi` without logging in, which is free and has no quota. The modes differ in how playlists are read and added to.

| Mode | How | Lasts | Notes |
|---|---|---|---|
| **hybrid** (recommended, in use) | official YouTube Data API for playlists and adds | about a week per login (Google "testing" apps), then reconnect in Settings | adds cost quota (~200 a day) |
| **oauth** | Data API for everything | same | uses more quota |
| **cookie_manual** | pasted browser cookies | until Google rotates them | no quota |
| **cookie_auto** | Playwright fetches cookies | best effort | `pip install playwright`, `playwright install chromium`, `scripts/setup_auto_cookie.py` |

For hybrid/oauth, do this once in Google Cloud: enable **YouTube Data API v3**, set up an OAuth
consent screen (External, with yourself as a test user) and create an OAuth client of type "TVs and
Limited Input". Put its id and secret in `oauth_client.json`. Then use **Settings → Connections →
Reconnect**: it shows a code to approve in your browser and saves the token. Do the same when
the login expires.

## Training the detector (optional)

Training uses its own environment with PyTorch, kept apart from the app's:

```powershell
uv venv .venv-train --python 3.12
uv pip install --python .venv-train -r requirements-train.txt
```

`requirements-train.txt` gives the extra command that swaps in the GPU build of torch. The **Retrain** buttons on `/train`
run `scripts/detector_train.py` / `scripts/gap_train.py` in that environment and show the log live.

## Project layout

```
app/
  main.py          starts the app: middleware, startup, file mounts, plugs in the routes
  web/routes/      every URL, one file per area (review, bins, dashboard, multisong, train, tags, settings, system)
  web/templates/   the pages (Jinja); _ui/ holds shared pieces
  web/static/      css/ (themes, base, components) and js/ (one file per shared part, pages/ per page)
  web/             page helpers: side menu + theme (nav.py), list rows (items.py), run steps (runs.py)
  ingest/          source parsers (LINE, iPhone, Obsidian) and the import runner
  normalize/       URL clean-up and link kinds
  resolve/         finding the song: one resolver per kind, Instagram download + Shazam, retries
  ytmusic/         search, matching, playlist cache, adding, liking, login backends, connection health
  multisong/       the multi-song pipeline; detector/ = the audio model, gap model, screener
  llm/             the one language-model entry point (local / API / cache)
  db/              tables (models.py), connection, migrations, settings helpers (session.py)
  review.py picker.py review_pool.py analytics.py workers.py settings_spec.py ...
scripts/           detector training and harvest, auth setup, preview mode, the guide's data builder, experiments
docs/              the project's memory (below); docs/guide/ = the interactive guide
manage.py          command line
run_server.py      windowless start (used by the launcher)
```

## Documentation

- **`docs/guide/`**: the interactive guide, also at http://localhost:8077/guide/. Start here to understand the app.
- `docs/NEXT_SESSION.md`: current state and next steps.
- `docs/PROJECT_STATE.md`: features, components, database, data scale.
- `docs/ARCHITECTURE.md`: how every flow works.
- `docs/DECISIONS.md` (D1…) and `docs/BUG_HISTORY.md` (B1…): why it's built this way, and every bug solved.
- `docs/DETECTOR_EXPLAINED.md`: the multi-song detector in plain language.
- `docs/design/`: the approved UI design (Figma) and the surveys behind it.
- `CLAUDE.md`: working rules for AI coding sessions on this project.
