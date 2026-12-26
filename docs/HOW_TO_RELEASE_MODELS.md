# How to publish the caption model download (GitHub release `models-v1`)

_Last updated: 2026-12-21 (D54). For the owner: done once, in the browser, about 10 minutes._

## What a "release" is, and why we need one
A GitHub **release** is a page on your repository that has files attached to it (for example "Models v1",
with two files). Anyone who can see the repository can download those files from a fixed address. Git itself
is meant for code and small files. The caption model's text encoder is 135 MB, so it goes in a release instead
of in git. Releases are free, and each file can be up to 2 GB.

The app downloads from this address (it's written in `app/config.py`, `MODELS_RELEASE_URL`):

    https://github.com/anakom-suvonvorn/Music-Backlog-Adder/releases/download/models-v1/encoder.onnx
    https://github.com/anakom-suvonvorn/Music-Backlog-Adder/releases/download/models-v1/tokenizer.json

So the release's **tag must be exactly `models-v1`**, and the files must keep **exactly those names**.

**The repository must be public** for other people (and the app) to download them. A private repository's
release files need a GitHub login, so the app's download would fail with "isn't there yet".

## Your steps
1. **Push first** (you do the pushing): the commits with `models/`, the download button and this guide.
2. Open https://github.com/anakom-suvonvorn/Music-Backlog-Adder in your browser.
3. In the right-hand column, click **Releases** (or **Create a new release** if there are none yet). Then
   click **Draft a new release**. You can also go straight to
   https://github.com/anakom-suvonvorn/Music-Backlog-Adder/releases/new
4. **Choose a tag** → type `models-v1` → click **Create new tag: models-v1 on publish**. Leave the target as
   `main`.
5. **Release title:** `Models v1`.
6. **Description:** paste this:

   > The caption model's text encoder for Music Backlog Adder: `intfloat/multilingual-e5-small` (MIT licence)
   > exported to int8 ONNX, plus its tokenizer. The app downloads these itself (Setup → Multi-song finder →
   > Download); you don't need to download them by hand.

7. **Attach the files:** drag these two from File Explorer into the box "Attach binaries by dropping them
   here":
   - `C:\path\to\music-backlog-adder\data\detector\caption\encoder.onnx` (118 MB)
   - `...\data\detector\caption\tokenizer.json` (17 MB)

   Wait until both show as fully uploaded (no progress bar left). **Don't rename them**, and attach nothing
   else from that folder: `caption_lr.json` is already in git, and `emb_cache.npz` and `oof.json` hold data
   from your own videos.
8. Leave **Set as a pre-release** unticked. **Set as the latest release** can stay ticked.
9. Click **Publish release**.

## Check it worked
- Open the `tokenizer.json` address above in your browser. A download should start. (Cancel it.)
- Or ask me to check: I'll start the empty test install (`scripts/run_fresh.py`) and press Download there. It
  should fill a progress bar and then say "Downloaded". Your own install won't show the button, because you
  already have the files.

## What the user sees
1. They clone and install. The song-change and no-music models already work, from `models/` in git.
2. Setup → Multi-song finder shows **"Download the caption model (135 MB, once)"** with a **Download** button.
   They press it. A progress bar fills, the app checks the file's fingerprint and the page reloads with
   "Downloaded and in use". If the download is damaged or changed, nothing is installed and they see why.
3. Train says **"Model in use · the one that came with the app"** until they train their own.

## Later
- **A better trained model** (after a retrain on your real laptop) needs **no new release**. Run
  `.venv/Scripts/python.exe scripts/ship_models.py` (it shows what it would copy), then again with `--write`,
  and commit `models/`. The small models live in git.
- A new release (`models-v2`) is only needed if the **encoder itself** ever changes. That would also mean a new
  address and new fingerprints in `app/config.py`. Keep `models-v1` up so older copies of the app still work.

**After rewriting the history:** a release's tag stays on the old commit and keeps the whole old history readable. Move it too: `git push --force origin <new commit>:refs/tags/models-v1`. The release and its files stay.
