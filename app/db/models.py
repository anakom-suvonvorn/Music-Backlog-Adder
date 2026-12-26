"""SQLAlchemy models.

Generic backlog skeleton: source -> raw mention -> normalized link ->
resolved song -> playlist action. Designed so the same shape can be reused
for other "backlog -> do something" projects.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    case,
    func,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


# --- Effort tiers used by resolution + escalating retry -------------------
TIER_PURE = 0       # pure-code resolvers (oembed, title parse, chapters, search)
TIER_LOCAL = 1      # local LLM / audio fingerprint
TIER_API = 2        # API LLM + web search (top tier)
TIER_MAX = TIER_API

TIER_LABELS = {
    -1: "not tried",
    0: "pure code (oEmbed / title parse / chapters / search)",
    1: "local LLM + audio fingerprint (Shazam)",
    2: "API LLM + web search",
}


def tier_label(n: int) -> str:
    return TIER_LABELS.get(n, f"tier {n}")


class SourceFile(Base):
    __tablename__ = "source_files"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(32))  # line | obsidian | iphone | other
    path: Mapped[str] = mapped_column(String(1024))
    last_imported_at: Mapped[datetime | None] = mapped_column(DateTime)

    mentions: Mapped[list["RawMention"]] = relationship(back_populates="source_file")


class RawMention(Base):
    """One individual occurrence (a single line / entry / message)."""

    __tablename__ = "raw_mentions"
    __table_args__ = (UniqueConstraint("content_hash", name="uq_mention_hash"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_file_id: Mapped[int] = mapped_column(ForeignKey("source_files.id"))
    raw_text: Mapped[str] = mapped_column(Text)
    extracted_url: Mapped[str | None] = mapped_column(String(2048))
    msg_timestamp: Mapped[str | None] = mapped_column(String(32))  # source-local, free-form
    line_ref: Mapped[int | None] = mapped_column(Integer)
    content_hash: Mapped[str] = mapped_column(String(64))  # idempotent re-import key
    # How many sends this entry counts as: 1 for every imported line; Quick add's "Want" can make
    # one pasted line count as several (D50). Link.times_mentioned is the sum of these.
    weight: Mapped[int] = mapped_column(Integer, default=1)
    link_id: Mapped[int | None] = mapped_column(ForeignKey("links.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    source_file: Mapped[SourceFile] = relationship(back_populates="mentions")
    link: Mapped["Link | None"] = relationship(back_populates="mentions")


class Link(Base):
    """One unique normalized item (canonical URL, or text_key for plain text)."""

    __tablename__ = "links"
    __table_args__ = (
        UniqueConstraint("dedup_key", name="uq_link_dedupkey"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))  # yt_video|yt_shorts|yt_music|spotify|ig_reel|ig_post|text|other
    canonical_url: Mapped[str | None] = mapped_column(String(2048))
    text_key: Mapped[str | None] = mapped_column(String(1024))
    dedup_key: Mapped[str] = mapped_column(String(1024))  # canonical_url or text_key, unique

    times_mentioned: Mapped[int] = mapped_column(Integer, default=1)
    priority_score: Mapped[float] = mapped_column(Float, default=0.0)

    fetch_status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|fetched|failed|not_music
    classification: Mapped[str] = mapped_column(String(16), default="unknown")  # music|tip|unknown
    metadata_json: Mapped[str | None] = mapped_column(Text)  # title, channel, caption, chapters, comments...

    max_effort_tried: Mapped[int] = mapped_column(Integer, default=-1)  # highest TIER_* attempted
    resolution_exhausted: Mapped[bool] = mapped_column(Boolean, default=False)

    # Snooze (Skip / Do-later): hide from the picker until a time passes or N more
    # items have been shown, so a high-frequency item doesn't immediately reappear.
    snoozed_until_ts: Mapped[datetime | None] = mapped_column(DateTime)
    snoozed_until_pick: Mapped[int | None] = mapped_column(Integer)

    user_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    # The song finder's own state (2026-12-24). None everywhere = handled by the finder before that.
    finder_version: Mapped[int | None] = mapped_column(Integer)
    stop_reason: Mapped[str | None] = mapped_column(String(32))  # resolve/reasons.py code
    retry_at: Mapped[datetime | None] = mapped_column(DateTime)  # tried again by itself from then on
    fail_tries: Mapped[int | None] = mapped_column(Integer)  # failures that were the item's own
    look_again: Mapped[str | None] = mapped_column(String(16))  # look|original|version|search|mix|multi (resolve/again.py)

    mentions: Mapped[list[RawMention]] = relationship(back_populates="link")
    link_songs: Mapped[list["LinkSong"]] = relationship(back_populates="link")


class ItemStep(Base):
    """One thing the finder did for an item, and how it went. Only ever added to, never changed:
    it's what "what was tried" and carrying on after a rejection are built from."""

    __tablename__ = "item_steps"

    id: Mapped[int] = mapped_column(primary_key=True)
    link_id: Mapped[int] = mapped_column(ForeignKey("links.id"), index=True)
    finder_version: Mapped[int] = mapped_column(Integer)
    step: Mapped[str] = mapped_column(String(24))    # download|sound|shazam|caption|title|chapters|text|ai|...
    result: Mapped[str] = mapped_column(String(16))  # ok|song|none|failed
    reason: Mapped[str | None] = mapped_column(String(32))
    data_json: Mapped[str | None] = mapped_column(Text)  # where, the answer, how long it took...
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Song(Base):
    __tablename__ = "songs"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str | None] = mapped_column(String(512))
    artist: Mapped[str | None] = mapped_column(String(512))
    album: Mapped[str | None] = mapped_column(String(512))
    context: Mapped[str | None] = mapped_column(String(512))  # anime/game/series

    ytmusic_video_id: Mapped[str | None] = mapped_column(String(32))
    ytmusic_url: Mapped[str | None] = mapped_column(String(512))

    # What YouTube calls that video. `title`/`artist` above are what was SEARCHED for (Shazam, a label, a
    # video title), so they can name another song. None = not asked yet, "" = YouTube doesn't say (D62).
    yt_title: Mapped[str | None] = mapped_column(String(512))
    yt_artist: Mapped[str | None] = mapped_column(String(512))

    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    resolution_method: Mapped[str | None] = mapped_column(String(32))  # oembed|spotify|text|chapters|shazam|llm|manual
    status: Mapped[str] = mapped_column(String(16), default="unresolved")  # unresolved|resolved|needs_manual|manual_only|rejected

    max_effort_tried: Mapped[int] = mapped_column(Integer, default=-1)
    resolution_exhausted: Mapped[bool] = mapped_column(Boolean, default=False)

    # How sure the YouTube Music pick is (ytmusic/match.py): proven|name_fits|check|picked, None = before that
    # existed. The rest (points, which parts of the item it covers, the other results) is in match_json.
    heard: Mapped[str | None] = mapped_column(String(8))  # twice|once: how Shazam's answer held up (listen.py)
    match_word: Mapped[str | None] = mapped_column(String(16))
    match_json: Mapped[str | None] = mapped_column(Text)
    match_retry_at: Mapped[datetime | None] = mapped_column(DateTime)  # the search broke: not before this

    mention_count: Mapped[int] = mapped_column(Integer, default=1)
    user_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    # For remix/cover handling: a video's song can be the "detected" version while
    # a derived "original" sibling is added on the same link. role: detected|original.
    role: Mapped[str] = mapped_column(String(16), default="detected")
    variant_of: Mapped[int | None] = mapped_column(Integer)  # song id this derives from

    link_songs: Mapped[list["LinkSong"]] = relationship(back_populates="song")
    playlists: Mapped[list["SongPlaylist"]] = relationship(back_populates="song")

    @property
    def name(self) -> str | None:
        """The song you'd actually add: what people should see. The searched text only until it's known."""
        return self.yt_title or self.title

    @property
    def by(self) -> str | None:
        return self.yt_artist if self.yt_title else self.artist or self.yt_artist

    @property
    def singer(self) -> str | None:
        """The artist to compare and learn by: the one that was searched for, else the one YouTube Music gave.
        `artist` alone is only what was searched for: a typed note has none."""
        return self.artist or self.yt_artist

    @property
    def other_name(self) -> bool:
        """YouTube Music's result has another name than what was searched for: maybe the wrong song,
        maybe only a translation or another spelling."""
        from app.ytmusic import names
        return bool(self.yt_title and self.title and not names.near(self.title, self.yt_title))


# The same in SQL.
SONG_NAME = func.coalesce(func.nullif(Song.yt_title, ""), Song.title)
SONG_BY = case((func.coalesce(Song.yt_title, "") != "", Song.yt_artist), else_=func.coalesce(Song.artist, Song.yt_artist))


class LinkSong(Base):
    """M:N between links and songs (a multi-song link -> many songs; a song -> many links)."""

    __tablename__ = "link_songs"
    __table_args__ = (UniqueConstraint("link_id", "song_id", name="uq_link_song"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    link_id: Mapped[int] = mapped_column(ForeignKey("links.id"))
    song_id: Mapped[int] = mapped_column(ForeignKey("songs.id"))

    link: Mapped[Link] = relationship(back_populates="link_songs")
    song: Mapped[Song] = relationship(back_populates="link_songs")


class Playlist(Base):
    __tablename__ = "playlists"

    id: Mapped[int] = mapped_column(primary_key=True)
    ytmusic_playlist_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(512))
    is_selected: Mapped[bool] = mapped_column(Boolean, default=False)
    total_tracks: Mapped[int | None] = mapped_column(Integer)  # itemCount, for progress
    track_cache_updated_at: Mapped[datetime | None] = mapped_column(DateTime)


class PlaylistTrackCache(Base):
    """Snapshot of existing playlist contents, for fast dedup / 'already have'."""

    __tablename__ = "playlist_track_cache"
    __table_args__ = (UniqueConstraint("playlist_id", "video_id", name="uq_pl_track"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    playlist_id: Mapped[int] = mapped_column(ForeignKey("playlists.id"))
    video_id: Mapped[str] = mapped_column(String(32))
    title: Mapped[str | None] = mapped_column(String(512))
    artist: Mapped[str | None] = mapped_column(String(512))
    # Normalized "title|artist" key for robust dedup when the same song resolves to a
    # different videoId than the one in the playlist. Indexed.
    norm_key: Mapped[str | None] = mapped_column(String(600), index=True)


class SongPlaylist(Base):
    __tablename__ = "song_playlists"
    __table_args__ = (UniqueConstraint("song_id", "playlist_id", name="uq_song_pl"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    song_id: Mapped[int] = mapped_column(ForeignKey("songs.id"))
    playlist_id: Mapped[int] = mapped_column(ForeignKey("playlists.id"))
    status: Mapped[str] = mapped_column(String(16), default="suggested")  # suggested|added|already_present|rejected|auto_added
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    added_at: Mapped[datetime | None] = mapped_column(DateTime)
    reverted_at: Mapped[datetime | None] = mapped_column(DateTime)

    song: Mapped[Song] = relationship(back_populates="playlists")


class AddHistory(Base):
    """Append-only log of every add / auto-add / revert (powers revert UI)."""

    __tablename__ = "add_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    song_id: Mapped[int] = mapped_column(ForeignKey("songs.id"))
    playlist_id: Mapped[int] = mapped_column(ForeignKey("playlists.id"))
    mode: Mapped[str] = mapped_column(String(8))  # manual|auto
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    action: Mapped[str] = mapped_column(String(8))  # added|reverted
    timestamp: Mapped[datetime] = mapped_column(DateTime, default=_now)


class Bin(Base):
    __tablename__ = "bins"

    id: Mapped[int] = mapped_column(primary_key=True)
    link_id: Mapped[int | None] = mapped_column(ForeignKey("links.id"))
    song_id: Mapped[int | None] = mapped_column(ForeignKey("songs.id"))
    kind: Mapped[str] = mapped_column(String(16))  # do_later | rabbit_hole
    priority: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | done
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class SuggestionStat(Base):
    """feature -> playlist counts for the learned playlist ranking (pure code)."""

    __tablename__ = "suggestion_stats"
    __table_args__ = (
        UniqueConstraint("feature_type", "feature_value", "playlist_id", name="uq_sugg"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    feature_type: Mapped[str] = mapped_column(String(16))  # artist|context|genre|source
    feature_value: Mapped[str] = mapped_column(String(512))
    playlist_id: Mapped[int] = mapped_column(ForeignKey("playlists.id"))
    # One row per (feature_type, feature_value, playlist_id). Baseline learned from
    # existing playlist contents is kept separate from live add/reject decisions so
    # re-bootstrapping is idempotent and never clobbers learned data.
    bootstrap_count: Mapped[int] = mapped_column(Integer, default=0)
    add_count: Mapped[int] = mapped_column(Integer, default=0)
    reject_count: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(String(16), default="live")  # legacy, unused


class LlmCache(Base):
    """Memoizes fuzzy LLM results so the same input is never re-inferred."""

    __tablename__ = "llm_cache"
    __table_args__ = (UniqueConstraint("input_hash", name="uq_llm_hash"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    input_hash: Mapped[str] = mapped_column(String(64))
    task_type: Mapped[str] = mapped_column(String(32))
    input_json: Mapped[str | None] = mapped_column(Text)  # the prompt payload, for the monitor
    result_json: Mapped[str] = mapped_column(Text)
    mode_used: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class RejectionTag(Base):
    """A reusable, named reason for rejecting a detection (with a description).
    Future resolution/escalation logic can branch on these."""

    __tablename__ = "rejection_tags"
    __table_args__ = (UniqueConstraint("name", name="uq_rejtag_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    means: Mapped[str | None] = mapped_column(String(16))  # resolve/why.py: what it leads to
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class SongRejectionTag(Base):
    __tablename__ = "song_rejection_tags"
    __table_args__ = (UniqueConstraint("song_id", "tag_id", name="uq_song_rejtag"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    song_id: Mapped[int] = mapped_column(ForeignKey("songs.id"))
    tag_id: Mapped[int] = mapped_column(ForeignKey("rejection_tags.id"))


class ItemTag(Base):
    """A general label on an item (D43), e.g. "live version", "ask a friend". Unlike a
    RejectionTag it says nothing about a detection being wrong, and lives on the link."""

    __tablename__ = "item_tags"
    __table_args__ = (UniqueConstraint("name", name="uq_itemtag_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class LinkItemTag(Base):
    __tablename__ = "link_item_tags"
    __table_args__ = (UniqueConstraint("link_id", "tag_id", name="uq_link_itemtag"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    link_id: Mapped[int] = mapped_column(ForeignKey("links.id"), index=True)
    tag_id: Mapped[int] = mapped_column(ForeignKey("item_tags.id"))


class MultiSongRun(Base):
    """One run of the multi-song detection pipeline over a link, with the full
    step-by-step trace (tool I/O, LLM I/O, OCR frames, Shazam windows) for the
    debug screen."""

    __tablename__ = "multisong_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    link_id: Mapped[int] = mapped_column(ForeignKey("links.id"))
    status: Mapped[str] = mapped_column(String(16), default="running")  # running|done|failed
    summary: Mapped[str | None] = mapped_column(Text)            # short result summary
    trace_json: Mapped[str | None] = mapped_column(Text)         # full step-by-step trace
    result_json: Mapped[str | None] = mapped_column(Text)        # final song list
    progress_json: Mapped[str | None] = mapped_column(Text)      # live {phase,done,total,label}
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class DetectorScore(Base):
    """The multi-song detector's latest opinion of a link, plus when it auto-ran."""

    __tablename__ = "detector_scores"

    id: Mapped[int] = mapped_column(primary_key=True)
    link_id: Mapped[int] = mapped_column(ForeignKey("links.id"), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(16), default="scored")  # scored|failed
    p_multi: Mapped[float | None] = mapped_column(Float)      # final (stacked) probability
    p_clip: Mapped[float | None] = mapped_column(Float)       # clip head alone
    p_boundary: Mapped[float | None] = mapped_column(Float)   # boundary head alone
    p_text: Mapped[float | None] = mapped_column(Float)       # the title + caption model alone (D64)
    is_multi: Mapped[bool | None] = mapped_column(Boolean)    # at the model's own threshold
    cuts_json: Mapped[str | None] = mapped_column(Text)       # predicted cut times (seconds)
    model_version: Mapped[str | None] = mapped_column(String(32))
    auto_at: Mapped[datetime | None] = mapped_column(DateTime)  # when the pipeline auto-started on it
    scored_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)


class TrainingLabel(Base):
    """A label given on the /train page. `task` keeps the table open to other models."""

    __tablename__ = "training_labels"
    __table_args__ = (UniqueConstraint("task", "link_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    task: Mapped[str] = mapped_column(String(32), default="multisong")
    link_id: Mapped[int] = mapped_column(ForeignKey("links.id"), index=True)
    label: Mapped[str] = mapped_column(String(16))            # multi|single|unsure
    data_json: Mapped[str | None] = mapped_column(Text)       # {"cuts": [seconds, ...]}
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class AudioFacts(Base):
    """Cheap facts about a video's audio, recorded whenever its spectrogram is at hand, so the
    labelling queue can filter and sort by length and talk without loading thousands of
    feature files (51 s for 2,248). Covers harvested and labelled videos that have no
    DetectorScore row too."""

    __tablename__ = "audio_facts"

    id: Mapped[int] = mapped_column(primary_key=True)
    link_id: Mapped[int] = mapped_column(ForeignKey("links.id"), unique=True, index=True)
    duration_s: Mapped[float] = mapped_column(Float)          # analysed audio (first 10 min at most)
    nomusic_share: Mapped[float | None] = mapped_column(Float)  # seconds the gap model calls no music (or silent)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
