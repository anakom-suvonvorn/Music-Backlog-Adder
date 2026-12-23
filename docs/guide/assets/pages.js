// The guide's table of contents: the ONLY list of pages. The sidebar, the prev/next links and
// the start page's map all come from here. To add a page: copy an existing .html file, then add
// a line here in reading order. `part` picks the colour (see --c-* in guide.css).
window.GUIDE = window.GUIDE || {};
GUIDE.groups = [
  { name: "Start here", pages: [
    { file: "index.html", title: "Start here", part: "web", blurb: "What this guide is, how to read it, the 60-second version, and your questions mapped to answers." },
    { file: "big-picture.html", title: "The big picture", part: "web", blurb: "The whole app on one page, and the journey of one link from a LINE message to a song in your playlist." },
    { file: "stack.html", title: "The tech stack, from zero", part: "web", blurb: "Every tool and library the app is built from: what it is, an everyday analogy, and what it does here." },
    { file: "code-map.html", title: "How the code is organised", part: "web", blurb: "Every file in the project, what it's for, and what's inside it. Generated from the code itself." },
  ]},
  { name: "The app, part by part", pages: [
    { file: "web.html", title: "How a click becomes a page", part: "web", blurb: "The web layer: routes, templates, forms that redirect, the few JSON endpoints, and the request log." },
    { file: "database.html", title: "The database", part: "db", blurb: "Every table, how they connect, the status values things move through, and today's real counts." },
    { file: "sources.html", title: "Getting items in", part: "sources", blurb: "Reading LINE, iPhone notes and Obsidian, or typing things in (Quick add); why re-importing never duplicates; how messy links become one key." },
    { file: "resolve.html", title: "Working out the song", part: "resolve", blurb: "Turning a link into songs: the per-kind resolvers, Shazam, the effort tiers, remix originals." },
    { file: "youtube.html", title: "Talking to YouTube Music", part: "yt", blurb: "Search, playlists, adding, likes, the four ways of logging in, health checks and the 'already have it' check." },
    { file: "review.html", title: "Review and the picker", part: "review", blurb: "How the next item is chosen (with a live odds simulator), the review card, every button, bins and snoozes." },
    { file: "background.html", title: "Background work", part: "bg", blurb: "The threads that work while you click: the resolver loop, the screener, progress bars, training processes." },
  ]},
  { name: "Multi-song videos and the model", pages: [
    { file: "multisong.html", title: "The multi-song pipeline", part: "multi", blurb: "Download, comments, OCR, Shazam, one LLM pass, the guard for automatic runs, and the debug screen." },
    { file: "detector.html", title: "The detector: sound to verdict", part: "det", blurb: "Spectrograms, the neural network layer by layer, peaks, the verdict and the gap model, on real videos." },
    { file: "training.html", title: "The detector: how it learns", part: "det", blurb: "Labels, synthetic splicing, the loss, honest scoring, thresholds you can drag, and the lab notebook of every run." },
    { file: "experiments.html", title: "The detector experiments, explained", part: "det", blurb: "Every detector test of Dec 2026 in one table, the network and the final formula drawn part by part, how the fingerprint learns, the formula and caption searches, and what each test taught us." },
  ]},
  { name: "The planned song finder", pages: [
    { file: "plan-overview.html", title: "The whole plan on one map", part: "resolve", blurb: "PLANNED, not built: an item's whole path on one picture, what changes, the words for how sure it is, the owner's choices, the build order." },
    { file: "plan-finding.html", title: "Finding the song, step by step", part: "resolve", blurb: "PLANNED: every step from link to song name, with a simulator: pick a situation and see what would happen." },
    { file: "plan-sound.html", title: "Matching it on YouTube Music", part: "yt", blurb: "PLANNED: search, names, and comparing the sound itself, with a slider over the real test results." },
    { file: "plan-life.html", title: "The item's whole life", part: "review", blurb: "PLANNED: waiting, Review, every reason for rejecting, retrying, the Manual bin, coming back, and all the ways it ends." },
    { file: "plan-tests.html", title: "The tests behind the plan", part: "db", blurb: "Every test, what it showed, what it decided and how far to trust it, plus the ideas that were dropped." },
  ]},
  { name: "Living with it", pages: [
    { file: "running.html", title: "Running and operating it", part: "bg", blurb: "Starting and stopping, the two Python environments, files on disk, logs, the DB browser, secrets." },
    { file: "troubleshooting.html", title: "When something goes wrong", part: "yt", blurb: "Symptom → cause → fix, for everything that has gone wrong before." },
    { file: "cookbook.html", title: "Changing things", part: "review", blurb: "I want to… → edit these files → then do this. Plus the rules that must never be broken." },
    { file: "history.html", title: "Why it's like this", part: "db", blurb: "Every design decision and every solved bug, searchable, plus the commit timeline." },
  ]},
  { name: "Reference", pages: [
    { file: "glossary.html", title: "Glossary", part: "web", blurb: "Every term in this guide, in plain words. Dotted-underlined words anywhere open these." },
    { file: "reference.html", title: "Routes, tables, settings", part: "db", blurb: "Generated lists of every URL, every database column and every setting, searchable." },
  ]},
];
