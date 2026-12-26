"""The Settings page as a list (D60): which section and group every setting is in, its name, its
explanation and the extra words the search finds it by. The page (templates/settings.html), its search
and the guide are all drawn from this.

Adding a setting: its default in config.DEFAULT_SETTINGS, what it may hold in settings_spec.SPEC, and a
Row here, where someone would look for it (by what it changes, not by which code reads it). `fine=True`
puts it under the group's "Fine-tuning" fold. A setting without a place stops the app from starting
(`_check`), so none can end up in a random corner.

Parts that aren't a plain setting (connect, files, progress...) are blocks: templates/_settings/<name>.html.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.settings_spec import BOOL, SPEC


@dataclass(frozen=True)
class Row:
    key: str
    name: str
    hint: str = ""
    words: str = ""                    # more words to find it by
    options: tuple = ()                # ((value, label), ...) for a choice that isn't on/off
    step: str = "1"                    # number boxes
    placeholder: str = ""
    fine: bool = False
    when: str = ""                     # "pick_model=tiers|other": only shown for that choice

    @property
    def control(self) -> str:
        spec = SPEC[self.key]
        if spec[0] == "choice":
            return "toggle" if spec[1] == BOOL else "seg"
        return "num" if spec[0] in ("number", "whole") else "text"

    @property
    def limits(self) -> tuple:
        return SPEC[self.key][1:3] if self.control == "num" else (None, None)


@dataclass(frozen=True)
class Group:
    title: str
    rows: tuple = ()
    note: str = ""
    before: str = ""                   # a block above the rows
    after: str = ""                    # a block below them
    fine_block: str = ""               # a block inside "Fine-tuning"
    words: str = ""

    @property
    def main(self) -> list[Row]:
        return [r for r in self.rows if not r.fine]

    @property
    def fine(self) -> list[Row]:
        return [r for r in self.rows if r.fine]


@dataclass(frozen=True)
class Section:
    id: str
    name: str
    intro: str
    groups: tuple = field(default_factory=tuple)


SECTIONS = (
    Section("connections", "Connections", "The accounts and helpers the app works with.", (
        Group("YouTube Music", before="ytm", words="google login account reconnect sign in sync auth mode cookies"),
        Group("Instagram", before="instagram", words="cookies login reels"),
        Group("AI helper", (
            Row("llm_mode", "Use AI", "For messy text and videos with several songs.", "llm claude ollama anthropic online",
                (("pure_only", "Off"), ("local", "On this computer"), ("api", "Online"), ("auto", "Both, automatically"))),
            Row("llm_local_model", "Model on this computer", "The name Ollama knows it by.", "llm ollama llama", fine=True),
            Row("llm_difficulty_threshold", "Go online above this difficulty", "Only for \"Both, automatically\".", "llm", step="0.05", fine=True),
        ), after="ai"),
    )),
    Section("files", "Your files", "The files your backlog comes from. Updating with a newer export keeps everything and only adds new items.", (
        Group("Your files", before="files", words="source import export update line iphone notes obsidian"),
        Group("Add a new file", before="add_file", words="source import export"),
        Group("LINE", (
            Row("line_sender_name", "Your name in LINE", "LINE files hold everyone's messages; only yours become items. Leave empty to use whoever sent the most messages in the file (never the person a phone export says the chat is with). Update the file again after changing it.", "sender chat person", placeholder="Worked out from the file"),
        )),
    )),
    Section("finding", "Finding the song", "How the app works out which song is in an item.", (
        Group("Progress", (
            Row("stuck_min", "Warn when nothing finishes for, in minutes", "Here and on the Dashboard, only while items are waiting that could be done now. 0 = never.", "stuck stands still stopped warning"),
        ), before="tries", words="progress so far waiting try again retry failed no song instagram reels shorts youtube"),
        Group("Song label", (
            Row("read_labels", "Read the song label", "The song Instagram and YouTube show under reels and Shorts. Nearly always right. For photo posts it's always read, there's nothing to listen to.", "instagram shorts"),
            Row("ig_label_gap_s", "Seconds between two label reads", "On Instagram, up to almost double at random.", "speed slow wait instagram", fine=True),
            Row("ig_label_quiet_min", "If Instagram objects, stop for", "In minutes. No labels are read during that time: photo posts wait, reels go on without.", "blocked rate limit pause", step="10", fine=True),
        )),
        Group("Listening", (
            Row("listen_max", "Most places to listen", "How many 10-second pieces of one item Shazam may hear before the app gives up. It stops at the first song.", "shazam pieces tries"),
            Row("long_video_min", "Longest video, in minutes", "Up to this length the sound is downloaded. In a longer one, the multi-song finder listens every 15 seconds instead.", "length download long"),
            Row("listen_gap_s", "Smallest gap to listen in, in seconds", "Between the places already heard. Lower finds more, and takes longer.", "shazam", fine=True),
            Row("shazam_gap_s", "Seconds between two Shazam calls", "For everything that listens, the multi-song finder too. 4 has held up for hours; asked faster for long, Shazam stops answering. If it answers slowly, the app waits longer by itself.", "speed slow wait rate limit", step="0.5", fine=True),
        )),
        Group("Kept sound", (
            Row("keep_sound", "Sound of finished items", "The app keeps each item's sound (about 1 MB), so trying again never downloads it twice. Sound of videos you labelled always stays.", "storage space disk audio delete", (("all", "Keep everything"), ("30days", "Delete after 30 days"))),
        )),
    )),
    Section("several", "Several songs", "Videos with more than one song. The check uses the model on Train: the one that came with the app, or your own.", (
        Group("What happens by itself", (
            Row("predict_several", "Notice several songs", "Every new item is checked right after its song is found. It takes a few seconds and only marks the item in Review.", "predict detect multi model check screen"),
            Row("ms_auto_run", "Find all of them by itself", "Runs the multi-song finder on marked items. A run takes a few minutes and keeps the processor busy. Off: you start it in Review with \"Find all songs\".", "automatic run multi finder flagged"),
            Row("after_multiple", "When you reject a song because there are more", "The finder then looks for all of them, within the daily limit.", "reject multiple", (("run", "Look by itself"), ("ask", "Only when I press it")), when="ms_auto_run=true"),
            Row("ms_auto_daily_limit", "At most this many runs a day", "Each run can use one AI call.", "limit automatic"),
            Row("ms_screen_enabled", "Also check older items", "Goes through items from before the check existed, and all of them again after a new model.", "background check new videos screen"),
            Row("listen_rest_s", "Look for a second song after, in seconds", "When the found song leaves a part this long uncovered, the app listens there too.", "shazam uncovered", fine=True),
            Row("ms_auto_run_marked", "Run the ones you marked first", "Automatic runs also take videos you marked as multiple songs that were never run, before the model's picks.", "train label", fine=True),
            Row("ms_auto_min_hit_rate", "Leave it alone below this Shazam hit rate", "Below this, matches are likely chance, so the item stays as it is.", "", step="0.05", fine=True),
            Row("ms_screen_gap_s", "Seconds between checked older items", "A check can be an Instagram request on your account; keep it gentle.", "speed wait", fine=True),
        )),
        Group("How the finder listens", (
            Row("ms_shazam_mode", "How to listen", "Smart falls back to everything if it finds nothing.", "shazam exhaustive", (("smart", "Smart (around likely changes)"), ("exhaustive", "Everything"))),
            Row("ms_use_marks", "Use my marked song parts", "A video you marked on \"Where is each song?\" is listened to where you marked each song, not where the model guesses. No model needed.", "train label timeline"),
            Row("ms_gap_skip", "Skip parts with no music", "Smart only; needs the gap model from Train.", "silence talking", fine=True),
            Row("ms_clip_in_part", "Keep each clip inside its part", "Smart: a part shorter than 10 s is sent as itself instead of a 10 s clip that also hears the songs either side.", "", fine=True),
        ), fine_block="passes", words="listening passes clip step overlap"),
        Group("Reading comments", (
            Row("ms_comment_levels", "How many comments to read", "Per comment, top level first: 50,10,3 = the top 50 comments, up to 10 replies under each, up to 3 replies under each of those. YouTube has 3 levels, Instagram 2. \"all\" works too.", "replies"),
            Row("ms_comment_sort", "Which come first", "", "comments order", (("top", "Most liked"), ("new", "Newest"))),
            Row("ms_comment_chars", "Most characters of comments the AI gets", "The rest are still kept in the run; most liked go first.", "", step="500", fine=True),
        )),
        Group("Reading on-screen text", (
            Row("ms_ocr_fps", "Frames looked at per second", "Higher catches quick captions but is slower. This is the slowest part of a run.", "ocr speed picture", step="0.5"),
            Row("ms_ocr_max_frames", "At most this many frames", "Longer videos are sampled evenly down to this.", "ocr speed"),
        )),
        Group("Caption model", before="caption", words="download model"),
    )),
    Section("match", "YouTube Music match", "Finding the song on YouTube Music, and making sure it's the same recording.", (
        Group("Comparing the sound", (
            Row("sound_check", "Compare with the item's own sound", "Downloads the first results (about 2 MB each) and checks whether it's the same recording. Off: only names are compared.", "proven same version"),
            Row("search_first", "Results to take from a search", "The names of these are read first.", "first 5 five", fine=True),
            Row("search_wide", "Results to look through when none of those fits", "If none of the first ones has the right name, it reads names this far down the list. Always used after \"right name, wrong YouTube Music result\".", "wider", fine=True),
            Row("sound_try_songs", "Results to compare by sound, at most", "Downloads them one by one, right names first. It stops at the first one where name and sound agree.", "", fine=True),
            Row("redo_try_songs", "The same, when only the search was wrong", "After you reject with \"right name, wrong YouTube Music result\". A few seconds each.", "retry again search", fine=True),
            Row("names_per_min", "Older songs: real names to look up per minute", "What YouTube calls the video that was found, for songs from before this was kept. 0 = off.", "title artist", fine=True),
            Row("sound_points", "Points for \"same recording\"", "How many sound points must line up. In the tests, wrong songs reached 14 at most and right ones usually hundreds.", "strict proven", fine=True),
            Row("sound_points_jump", "Points after a jump", "For edits that jump inside a song: enough to find the proven song again further on.", "", fine=True),
        )),
        Group("Look songs up again", before="matching", words="redo rematch retry"),
    )),
    Section("playlists", "Playlists", "Where songs go, and spotting the ones you already have.", (
        Group("Playlists to sort into", before="playlists", words="select choose"),
        Group("Songs you already have", (
            Row("dedup_match_mode", "Count it as \"already in\" when…", "", "duplicate dedup", (("videoid", "Same video only"), ("videoid_name", "Same video, or same title + artist"))),
        ), after="copies", words="refresh playlist copies re-check added"),
        Group("Adding without asking", (
            Row("auto_add_enabled", "Add songs automatically when sure", "Not working yet: nothing in the app adds automatically so far.", ""),
            Row("auto_add_threshold", "Only when at least this sure", "", "", step="0.05", fine=True),
        )),
    )),
    Section("review", "Review", "What Review shows you, and what comes next.", (
        Group("What it shows", (
            Row("already_in_behavior", "Songs already in a playlist", "", "duplicate hide", (("confirm", "Show, marked \"already in\""), ("skip", "Don't show"))),
            Row("unsure_songs", "Songs marked \"Check this one\"", "Neither the name nor the sound fits. Hidden ones still show up when you filter for them.", "unsure low", (("mixed", "Mixed in"), ("hidden", "Hide until I ask"))),
            Row("skip_delay_mode", "Skip and Do later hide an item for", "", "snooze come back", (("items", "Items shown"), ("minutes", "Minutes"), ("off", "Off"))),
            Row("skip_delay_value", "How many", "Items shown, or minutes, before it can come back.", "skip snooze hide", when="skip_delay_mode=items|minutes"),
        )),
        Group("After you reject a song", (
            Row("after_wrong", "When it was the wrong song", "It listens where it hasn't yet and compares other results. What you rejected is never offered for that item again.", "reject again retry redetect", (("look", "Keep looking by itself"), ("ask", "Only when I press \"Keep looking\""))),
            Row("retry_batch", "\"Try the next\" in the Manual bin takes", "Items at a time, about a minute each.", "retry again"),
        )),
        Group("What comes next", (
            Row("pick_send_power", "How much sends count", "0 = not at all, 1 = sent 5 times is 5× as likely, 2 = 25×. Quick add's Want adds sends, so this sets its strength too.", "odds chance random times sent", step="0.1", when="pick_model=multiply"),
            Row("picker_stepdown", "Favour items sent many times", "0 to 0.99: higher = most-sent items come up more often.", "odds chance", step="0.05", when="pick_model=tiers"),
            Row("pick_age_by", "\"Random leans to\" measures age by", "Time: how long ago it was first sent (a quiet stretch counts as much as a busy one). Order: each item one step.", "older newer", (("time", "Time"), ("order", "Order")), fine=True, when="pick_model=multiply"),
            Row("pick_dup_bonus", "Boost for songs in several items", "Extra weight for each other item with the same song.", "odds chance", step="0.1", fine=True),
            Row("pick_already_in_factor", "Already-added songs come up", "Under 1 = less often (0.5 = half as often); never 0.", "odds chance duplicate", step="0.05", fine=True),
            Row("pick_model", "How the chance is worked out", "New: every item's chance is age × sends × the rest, multiplied. Old: items in groups by times sent, each group a share of the one above.", "odds picker", (("multiply", "Multiply (new)"), ("tiers", "Send groups (old)")), fine=True),
        ), after="lean", words="older newer random leans"),
        Group("Labelling", (
            Row("label_skip_after", "\"Skip for now\" brings a video back after", "This many more labelled videos.", "train"),
            Row("text_scores_per_min", "Titles and captions to read per minute", "For videos scored before this was kept, so \"Titles and captions\" can sort them. Each takes a moment of computer time. 0 = off.", "label goal text model train", fine=True),
        )),
    )),
    Section("look", "Look", "Colours, and the Dashboard's chart.", (
        Group("Light or dark", (
            Row("ui_mode", "Colours", "\"Same as my computer\" follows your computer's light or dark setting.", "theme night", (("light", "Light"), ("dark", "Dark"), ("system", "Same as my computer"))),
        )),
        Group("Colour theme", before="themes", words="tomato lime"),
        Group("Your own colours", before="colours", words="custom background accent button text"),
        Group("Dashboard's odds chart", (
            Row("others_mode", "Fold small items into \"Others\"", "", "pie slices", (("threshold", "Below a share"), ("coverage", "Show about X of the chart"))),
            Row("others_threshold", "Share", "0.01 = items under 1% go into Others.", "pie others", step="0.005", when="others_mode=threshold"),
            Row("others_coverage", "How much of the chart to show", "0.5 = the biggest items until they cover about half.", "pie others", step="0.05", when="others_mode=coverage"),
            Row("others_buffer", "How much over is fine", "The last group of equal items may go this far past; if more, it goes into Others.", "pie others", step="0.05", when="others_mode=coverage"),
        )),
    )),
    Section("app", "App", "Restarting, stopping and looking inside.", (
        Group("The app", before="app", words="restart stop close quit reload"),
        Group("Look inside", before="inside", words="database logs studio"),
    )),
)

# Settings changed somewhere else: where, so nobody hunts for them here.
ELSEWHERE = {"ui_theme": "the Colour theme cards", "pick_age_bias": "the \"Random leans to\" slider on the Dashboard and in Review"}


def rows() -> list[Row]:
    return [r for sec in SECTIONS for g in sec.groups for r in g.rows]


def _check() -> None:
    placed = [r.key for r in rows()]
    wrong = {k for k in placed if placed.count(k) > 1} | (set(SPEC) - set(placed) - set(ELSEWHERE)) | (set(placed) - set(SPEC))
    if wrong:
        raise RuntimeError(f"settings_page: give each of these exactly one place: {sorted(wrong)}")
    for r in rows():
        if r.control == "seg" and {v for v, _ in r.options} != set(SPEC[r.key][1]):
            raise RuntimeError(f"settings_page: {r.key} needs a label for each of its options")


_check()
