"""Engine, session factory, and one-time DB initialization."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import case, create_engine, event, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app import config
from app.db.models import Base, Playlist, Setting, SourceFile

config.ensure_dirs()

# A background worker writes while the web app serves requests. Default SQLite
# would raise "database is locked". WAL lets readers run during a write, and a
# busy timeout makes a writer wait for the lock instead of failing immediately.
engine = create_engine(
    f"sqlite:///{config.DB_PATH}",
    future=True,
    connect_args={"timeout": 30},  # wait up to 30s for a locked DB
)


@event.listens_for(engine, "connect")
def _sqlite_pragmas(dbapi_conn, _record):
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA busy_timeout=30000")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


@contextmanager
def get_session() -> Iterator[Session]:
    """Context-managed session: commits on success, rolls back on error."""
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


# New columns added after the first DB was created; applied to existing DBs on
# startup (SQLite ALTER TABLE ADD COLUMN; ignored if already present).
NORM_KEY_VERSION = "2"  # 2: letters of every script count (names.clean)

_MIGRATIONS = [
    "ALTER TABLE playlists ADD COLUMN total_tracks INTEGER",
    "ALTER TABLE songs ADD COLUMN role VARCHAR(16) DEFAULT 'detected'",
    "ALTER TABLE songs ADD COLUMN variant_of INTEGER",
    "ALTER TABLE suggestion_stats ADD COLUMN bootstrap_count INTEGER DEFAULT 0",
    "ALTER TABLE links ADD COLUMN snoozed_until_ts DATETIME",
    "ALTER TABLE links ADD COLUMN snoozed_until_pick INTEGER",
    "ALTER TABLE llm_cache ADD COLUMN input_json TEXT",
    "ALTER TABLE multisong_runs ADD COLUMN progress_json TEXT",
    "ALTER TABLE playlist_track_cache ADD COLUMN norm_key VARCHAR(600)",
    "CREATE INDEX IF NOT EXISTS ix_ptc_norm_key ON playlist_track_cache (norm_key)",
    # Quick add (D50): one pasted line can count as several sends.
    "ALTER TABLE raw_mentions ADD COLUMN weight INTEGER DEFAULT 1",
    "ALTER TABLE links ADD COLUMN finder_version INTEGER",
    "ALTER TABLE links ADD COLUMN stop_reason VARCHAR(32)",
    "ALTER TABLE links ADD COLUMN retry_at DATETIME",
    "ALTER TABLE links ADD COLUMN fail_tries INTEGER",
    "ALTER TABLE songs ADD COLUMN match_word VARCHAR(16)",
    "ALTER TABLE songs ADD COLUMN match_json TEXT",
    "ALTER TABLE songs ADD COLUMN match_retry_at DATETIME",
    "ALTER TABLE songs ADD COLUMN heard VARCHAR(8)",
    "ALTER TABLE links ADD COLUMN look_again VARCHAR(16)",
    "ALTER TABLE rejection_tags ADD COLUMN means VARCHAR(16)",
    "ALTER TABLE songs ADD COLUMN yt_title VARCHAR(512)",
    "ALTER TABLE songs ADD COLUMN yt_artist VARCHAR(512)",
    "ALTER TABLE detector_scores ADD COLUMN p_text FLOAT",
]


def _migrate() -> None:
    from sqlalchemy import text
    with engine.begin() as conn:
        for stmt in _MIGRATIONS:
            try:
                conn.execute(text(stmt))
            except Exception:
                pass  # column already exists


def init_db() -> None:
    """Create tables, seed default settings and the default source files."""
    Base.metadata.create_all(engine)
    _migrate()
    with get_session() as s:
        _seed_settings(s)
        _seed_sources(s)
        _backfill_norm_keys(s)
        _give_back_artists(s)
        _give_tags_meaning(s)
        from app.resolve import share
        share.give_back(s)
        _fill_known_names(s)


def _backfill_norm_keys(s: Session) -> None:
    """Populate PlaylistTrackCache.norm_key for any rows missing it, and all of them once after the
    way it's made changed (NORM_KEY_VERSION): old and new keys can't be compared."""
    from app.db.models import PlaylistTrackCache
    from app.ytmusic.client import norm_key_for
    q = select(PlaylistTrackCache)
    if get_setting(s, "norm_key_version") == NORM_KEY_VERSION:
        q = q.where(PlaylistTrackCache.norm_key.is_(None))
    else:
        set_setting(s, "norm_key_version", NORM_KEY_VERSION)
    rows = s.scalars(q).all()
    for r in rows:
        r.norm_key = norm_key_for(r.title, r.artist)


def _fill_known_names(s: Session) -> None:
    """Songs from before the real name was kept: take it from the match or a playlist that has the video.
    The others are asked from YouTube, a few a minute (ytmusic/match.fill_names)."""
    import json
    from app.db.models import PlaylistTrackCache, Song
    songs = s.scalars(select(Song).where(Song.yt_title.is_(None), Song.ytmusic_video_id.is_not(None))).all()
    if not songs:
        return
    cached = {v: (t, a) for v, t, a in s.execute(
        select(PlaylistTrackCache.video_id, PlaylistTrackCache.title, PlaylistTrackCache.artist)
        .where(PlaylistTrackCache.title.is_not(None)))}
    for song in songs:
        found = json.loads(song.match_json or "{}").get("found") or {}
        name = ((song.title, song.artist) if song.resolution_method == "manual"
                else (found["title"], found.get("artist")) if found.get("title") else cached.get(song.ytmusic_video_id))
        if name:
            song.yt_title, song.yt_artist = name[0], (name[1] or "").removesuffix(" - Topic") or song.yt_artist


def _give_back_artists(s: Session) -> None:
    """Searches by a title alone used to get the result's artist written in as if it had been searched for.
    Move it to where the result's artist belongs. Changes nothing the second time."""
    from app.db.models import Song
    s.execute(update(Song).where(
        Song.artist.is_not(None), Song.resolution_method.in_(("text", "spotify", "ig_caption", "variant_original")),
        func.coalesce(Song.match_word, "") != "proven",  # a caption proven by sound has the real one
    ).values(yt_artist=case((Song.match_word == "picked", func.coalesce(Song.yt_artist, Song.artist)), else_=Song.artist), artist=None))


def _give_tags_meaning(s: Session) -> None:
    """Tags from before they carried a meaning get it by name, once ("" = the owner chose "nothing").
    A brand-new install starts with those tags, so rejecting leads somewhere from the first day."""
    from app.db.models import Link, RejectionTag
    from app.resolve.why import KNOWN
    tags = s.scalars(select(RejectionTag)).all()
    if not tags and not s.scalar(select(Link.id).limit(1)):
        s.add_all(RejectionTag(name=name, means=means) for name, means in KNOWN.items())
    for tag in tags:
        if tag.means is None:
            tag.means = KNOWN.get(tag.name.strip().lower(), "")


def _seed_settings(s: Session) -> None:
    existing = {row.key for row in s.scalars(select(Setting)).all()}
    for key, value in config.DEFAULT_SETTINGS.items():
        if key not in existing:
            s.add(Setting(key=key, value=value))


def _seed_sources(s: Session) -> None:
    existing = {row.path for row in s.scalars(select(SourceFile)).all()}
    for src in config.DEFAULT_SOURCES:
        if src["path"] not in existing:
            s.add(SourceFile(name=src["name"], kind=src["kind"], path=src["path"]))


# --- Settings helpers -----------------------------------------------------

def get_setting(s: Session, key: str, default: str | None = None) -> str | None:
    row = s.get(Setting, key)
    return row.value if row else default


def set_setting(s: Session, key: str, value: str) -> None:
    row = s.get(Setting, key)
    if row:
        row.value = value
    else:
        s.add(Setting(key=key, value=value))
