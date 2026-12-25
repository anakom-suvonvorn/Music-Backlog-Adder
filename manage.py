"""Small CLI for running the pipeline without the web server.

Usage (from project root, with the venv active):
    python manage.py init            # create DB + seed settings/sources
    python manage.py import          # parse all sources -> mentions/links
    python manage.py resolve [N]     # resolve up to N pending links (default 300)
    python manage.py stats           # print a quick status summary
    python manage.py ytmusic-test    # verify YT Music auth (search + playlists)
"""
from __future__ import annotations

import sys

from sqlalchemy import func, select

from app.db.models import Link, Song
from app.db.session import get_session, init_db


def cmd_init() -> None:
    init_db()
    print("DB initialized.")


def cmd_import() -> None:
    from app.ingest.runner import import_all

    init_db()
    with get_session() as s:
        res = import_all(s)
    for name, counts in res.items():
        print(f"{name}: +{counts['new_mentions']} mentions, +{counts['new_links']} links")


def cmd_resolve(limit: int = 300) -> None:
    from app.resolve.runner import resolve_pending

    with get_session() as s:
        counts = resolve_pending(s, limit=limit, pass_s=None)
    print("resolved:", counts)


def cmd_stats() -> None:
    with get_session() as s:
        for st in ["pending", "fetched", "needs_manual", "not_music", "failed"]:
            n = s.scalar(select(func.count()).select_from(Link).where(Link.fetch_status == st))
            print(f"  {st:14} {n}")
        print("  songs         ", s.scalar(select(func.count()).select_from(Song)))


def cmd_ytmusic_test() -> None:
    from app.ytmusic import client

    if not client.is_configured():
        print("Not configured for the current ytm_auth_mode (see README / Settings).")
        return
    backend = client.get_backend()
    print("active backend:", backend.name)
    print("search 'Bad Apple':", client.search_song("Bad Apple"))
    pls = backend.list_library_playlists()
    print(f"library playlists ({len(pls)}):", [p["title"] for p in pls[:8]])


def main() -> None:
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return
    cmd, *rest = args
    if cmd == "init":
        cmd_init()
    elif cmd == "import":
        cmd_import()
    elif cmd == "resolve":
        cmd_resolve(int(rest[0]) if rest else 300)
    elif cmd == "stats":
        cmd_stats()
    elif cmd == "ytmusic-test":
        cmd_ytmusic_test()
    else:
        print(f"unknown command: {cmd}\n")
        print(__doc__)


if __name__ == "__main__":
    main()
