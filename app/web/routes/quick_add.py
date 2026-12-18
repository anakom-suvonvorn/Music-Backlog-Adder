"""Tools > Quick add (D50): type or paste things straight into the backlog. Logic: app/quick_add.py."""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from app import quick_add, workers
from app.db.session import get_session
from app.logsetup import log as _log
from app.web.routes.shared import TEMPLATES

router = APIRouter()


def _state_html(link_id: int, state: str) -> str:
    """The row's state pill + action, from the same macro the page uses (one source of truth)."""
    macro = TEMPLATES.env.get_template("_ui/quick_state.html").module.state_cell
    return str(macro(link_id, state, quick_add.STATES))


@router.get("/quick-add", response_class=HTMLResponse)
def quick_add_page(request: Request, msg: str | None = None, err: str | None = None, just: str = ""):
    from app.web.items import item_views
    fresh = {int(x) for x in just.split(",") if x.isdigit()}
    with get_session() as s:
        entries = quick_add.recent(s)
        links = {e.link_id: e.link for e in entries if e.link}
        views = item_views(s, list(links.values()))
        states = {lid: quick_add.item_state(s, lk) for lid, lk in links.items()}
        # A typed song name reads as typed, not as the lowercased key it's matched by.
        rows = [{"e": e, "v": dict(views[e.link_id], title=e.raw_text) if views[e.link_id]["is_text"]
                 else views[e.link_id], "state": states[e.link_id], "fresh": e.id in fresh}
                for e in entries if e.link_id in views]
        return TEMPLATES.TemplateResponse(request, "quick_add.html", {
            "rows": rows, "msg": msg, "err": err, "STATES": quick_add.STATES,
            "max_want": quick_add.MAX_WANT,
            "spread": quick_add.send_spread(s),
        })


@router.post("/quick-add")
def quick_add_post(text: str = Form(""), want: int = Form(1), note: str = Form("")):
    if not quick_add.split_lines(text):
        return RedirectResponse(f"/quick-add?err={quote('Nothing to add: type or paste something first.')}",
                                status_code=303)
    with get_session() as s:
        added = quick_add.add(s, text, want, note)
        s.flush()
        entry_ids = [e.id for e in quick_add.recent(s, len(added))]
        s.commit()
    _log().info("quick add: %d line(s), want %d", len(added), want)
    workers.kick()  # start finding their songs now, like after an import
    from app.web.nav import forget_counts
    forget_counts()
    new = sum(a["new"] for a in added)
    had = len(added) - new
    parts = [f"{new} new"] if new else []
    if had:
        parts.append(f"{had} you already had (sent again)")
    times = f", each counted as {want} sends" if want > 1 else ""
    msg = f"Added {len(added)}: {' and '.join(parts)}{times}. Finding their songs now."
    if len(quick_add.split_lines(text)) > quick_add.MAX_LINES:
        msg += f" Only the first {quick_add.MAX_LINES} lines were added: paste the rest in another go."
    return RedirectResponse(f"/quick-add?msg={quote(msg)}&just={','.join(map(str, entry_ids))}",
                            status_code=303)


@router.get("/quick-add/states")
def quick_add_states(ids: str = ""):
    """{link_id: {state, html}} for rows still being looked up; the page polls this."""
    wanted = [int(x) for x in ids.split(",") if x.isdigit()][:100]
    with get_session() as s:
        st = quick_add.states(s, wanted)
    return JSONResponse({lid: {"state": v, "html": _state_html(lid, v)} for lid, v in st.items()})
