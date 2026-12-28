"""Your changes: what you changed in Roundup today or this week, newest first, one line per click, with Undo on every
line Roundup can take back (an assignment, a move, a "can't make it" said for someone, time off a planner added, a
whole mark-out, an offer, a hand up, an ask to the volunteer team).

"Yours" is the signed-in person (the audit log's by_key, a one-way tag: Store.as_person); with nobody signed in, this
role's changes in My programs (changes.mine). Leadership may also look at Everyone's changes (changes.everyone): every
role's, with no Undo, and never a note or a reason. Home's "Changed since you looked" (views/changed.py) is a different
list: everyone's changes since this browser last looked, never an Undo.

Each line's "See it" opens the booking in Details (ui.open_attr: the page that draws this calls ui.board_clicks and
ui.show_details). Undo is drawn only where Store.undo would do it (changes.may_undo asks the store's own test), and
says what it did under its line ("Undone: Indy T. is off Archery again."). One run per click: Undo is a callback.
Tests: tests/test_changes_undo.py.
"""
from __future__ import annotations

import html
from datetime import datetime, time, timedelta

import pandas as pd
import streamlit as st

from .. import changes, data
from .. import store as rstore
from .. import ui
from . import assign

SPANS = ("Today", "This week")
WHOSE = ("Yours", "Everyone's")
SHOWN = 30  # lines before "Show more"
MORE = "_rb_chv_shown"
# Under the list: only what holds.
NOTE = ("Volunteers are never named here, and no reason for time off is kept. The words are the ones saved with each "
        "change.")
EVERYONE_NOTE = "Every role's changes, newest first. Undo is only on your own, under Yours."
# The store rows Undo reads (changes.attach): what each line is about, and the offers that may have closed.
READ_TABLES = tuple(dict.fromkeys((*rstore.UNDOABLE, *changes.EVENT_TABLES, *changes.OFFER_TABLES)))
# A line with Undo beside it (ui.decision_row) keeps the list's rule under the whole row, as Assignments' list does.
CSS = """<style>
[class*="st-key-rb_chv_list_"] [data-testid="stHorizontalBlock"]:has(.rb-yc) { border-bottom:1px solid var(--rb-border); }
[class*="st-key-rb_chv_list_"] [data-testid="stHorizontalBlock"] .rb-yc { border-bottom:0; }
[class*="st-key-rb_chv_list_"] [data-testid="stHorizontalBlock"] [data-testid="stMarkdownContainer"]:has(> .rb-yc) {
  margin-bottom:0 !important; }
</style>"""


def my_key(ctx: ui.Context) -> str:
    """The signed-in person's one-way tag this store writes with (Store.as_person), or "" for nobody."""
    return str(getattr(type(ctx.store), "BY_KEY", "") or "") if ctx.store is not None else ""


def read_log(ctx: ui.Context, since=None) -> pd.DataFrame:
    """The audit log (from `since` on, when given) with what each line is about (changes.attach)."""
    if ctx.store is None:
        return pd.DataFrame(columns=rstore.columns("audit_log"))
    with ctx.store.reading():
        log = ctx.store.rows("audit_log")
        rows = {t: ctx.store.rows(t) for t in READ_TABLES}
    if since is not None and not log.empty:
        log = log[pd.to_datetime(log["at"], errors="coerce") >= pd.Timestamp(since)]
    return changes.attach(log, rows)


def first_of(span: str, now: datetime) -> datetime:
    """Midnight today, or Monday's midnight for This week, on Utah's clock."""
    days = now.weekday() if span == SPANS[1] else 0
    return datetime.combine(now.date() - timedelta(days=days), time(0, 0))


def lines_for(ctx: ui.Context, span: str = SPANS[0], now: datetime | None = None, whose: str = WHOSE[0]) -> list[dict]:
    """The lines drawn (changes.lines), newest first: yours (changes.mine), or every role's for Leadership."""
    now = now or data.mountain_now()
    first = first_of(span, now)
    log = read_log(ctx, first)
    if whose == WHOSE[1] and ctx.view.role == changes.LEADERSHIP:
        rows = changes.everyone(log, since=first, now=now)
    else:
        rows = changes.mine(log, role=ctx.view.role, by_key=my_key(ctx), programs=ctx.view.programs,
                            events_by_id=ctx.by_id, since=first, now=now)
    return changes.lines(rows)


def can_undo(ctx: ui.Context, line: dict, now: datetime | None = None) -> bool:
    return ctx.store is not None and changes.may_undo(line, ctx.view.role, my_key(ctx), now or data.mountain_now(),
                                                      ctx.by_id, own_staff_id=str(ctx.view.staff_id or ""))


def _title(ctx: ui.Context, eid: str) -> str:
    """The booking's title with its codes said in words ("Archery · Morning Group", ui.title_words), or "the
    booking" once Roundup no longer has it."""
    ev = ctx.by_id.get(str(eid)) if eid else None
    return (ui.title_words(ev, ctx) or str(ev["title"])) if ev is not None else "the booking"


def _one_click(line: dict, target: dict) -> bool:
    """Does Undo take this assignment off (it was added by this line, or published within store.ONE_CLICK of being
    added by the same role), rather than put it back to a draft? As Store.undo decides."""
    if line.get("action") == "added":
        return True
    at, made = pd.Timestamp(line.get("at")), pd.to_datetime(target.get("created_at"), errors="coerce")
    return (not pd.isna(made) and timedelta(0) <= at - made <= rstore.ONE_CLICK
            and str(target.get("created_by_role") or "") == str(line.get("role") or ""))


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def undo_words(ctx: ui.Context, line: dict) -> str:
    """What Undo on this line will have done, in words: "Undone: Indy T. is off AR - Archery again.", "Undone: Pat E.
    is back on 3 shifts, and 2 days of time off are gone.". A volunteer is never named. Ends with one period."""
    kind, value = line.get("undo") or (None, None)
    rows = ([r for r in line["rows"] if int(r["id"]) == int(value)] if kind == "row"
            else rstore.undo_rows(line["rows"]))
    targets = [(r, r.get("target")) for r in rows if r.get("target") is not None]
    parts: list[str] = []
    later = [t for r, t in targets if r.get("table_name") == "assignments" and not _one_click(r, t)]
    if later:  # a draft published later goes back to being a draft
        eids = {str(t.get("event_id")) for t in later}
        parts.append(f"the change to {_title(ctx, next(iter(eids)))} is a draft again" if len(later) == 1
                     else f"{len(later)} changes are drafts again")
    asg = [t for r, t in targets if r.get("table_name") == "assignments" and _one_click(r, t)]
    eids = list(dict.fromkeys(str(t.get("event_id")) for t in asg))
    if asg and (len(asg) == 1 or len(eids) == len(asg) <= changes.NAMED_EACH):  # each named: all it takes back
        parts += [ui.undo_words(ctx, t, _title(ctx, str(t.get("event_id")))).removeprefix("Undone: ")
                  .removesuffix(".") for t in asg]
    elif asg:
        parts.append(f"{_title(ctx, eids[0])} is back as it was" if len(eids) == 1
                     else f"{len(asg)} assignments are off again")
    answers = [t for r, t in targets if r.get("table_name") == "confirmations"]
    if answers:
        who = {str(t.get("staff_id")) for t in answers}
        one = next(iter(who))
        name = ("they" if len(who) > 1 else "a volunteer" if one in set(ctx.volunteer_ids)
                else ui.name_or_someone(ctx, one))
        name = name[:1].upper() + name[1:]
        what = _title(ctx, str(answers[0].get("event_id"))) if len(answers) == 1 else _count(len(answers), "shift",
                                                                                               "shifts")
        parts.append(f"{name} {'is' if len(who) == 1 else 'are'} back on {what}")
    off = [t for r, t in targets if r.get("table_name") == "availability_exceptions"]
    if off:
        if len(off) == 1:
            d = pd.Timestamp(off[0].get("day"))
            parts.append(f"time off on {d:%a %b} {d.day} is gone")
        else:
            parts.append(f"{_count(len(off), 'day', 'days')} of time off are gone")
    for table, words in (("shift_offers", "the offer of {} is withdrawn"), ("help_offers", "your hand is down on {}"),
                         ("offer_asks", "the ask to offer {} is withdrawn")):
        for r, t in targets:
            if r.get("table_name") == table:
                parts.append(words.format(_title(ctx, str(t.get("event_id")))))
    if not parts:
        return ""
    said = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + f", and {parts[-1]}"
    said = said[:1].upper() + said[1:]
    return assign.full_stop(f"Undone: {said}")


def each_words(ctx: ui.Context, line: dict) -> dict[int, str]:
    """What Undo takes back on each row of one click, in words, by its audit line's id (Store.undo_batch's `each`):
    the log then says, on each booking's History, only what changed on it ("Undone: Wren G. is off Fat Tire Biking ·
    I.L. again."), never another row's words."""
    out = {}
    for r in rstore.undo_rows(line.get("rows") or []):
        said = undo_words(ctx, {**line, "undo": ("row", int(r["id"]))})
        if said:
            out[int(r["id"])] = said
    return out


def named(ctx: ui.Context, text, ids=()) -> str:
    """Saved words with each booking they're about named as Home and Details name it ("Pickleball · Q.G.", never "PB -
    Q.G."; ui.title_words): the log keeps the words as they were saved, codes and all."""
    out = str(text or "")
    pairs = []
    for i in dict.fromkeys(str(x) for x in ids or () if x):
        ev = ctx.by_id.get(i)
        if ev is not None:
            raw, said = str(ev.get("title") or ""), ui.title_words(ev, ctx)
            if raw and said and raw != said:
                pairs.append((raw, said))
    for raw, said in sorted(pairs, key=lambda p: -len(p[0])):  # a longer title first: never half of one
        out = out.replace(raw, said)
    return out


def _assignment_ids(line: dict) -> list[int]:
    return [int(float(r["record_id"])) for r in line["rows"]
            if r.get("table_name") == "assignments" and not changes._blank(r.get("record_id"))]


def do_undo(ctx: ui.Context, line: dict, where: str) -> None:
    """Undo (a callback): Store.undo_batch for one click's lines, Store.undo for one line; refusals in plain words,
    said under the line (assign.note). Lines elsewhere that said they saved one of its assignments lose their Undo
    (assign.forget_undone)."""
    kind, value = line.get("undo") or (None, None)
    if ctx.store is None or kind is None:
        return
    words = undo_words(ctx, line)
    kwargs = dict(by_key=my_key(ctx), now=data.mountain_now(), events_by_id=ctx.by_id,
                  own_staff_id=str(ctx.view.staff_id or ""), words=words)
    try:
        if kind == "batch":
            said = ctx.store.undo_batch(ctx.view.role, str(value), each=each_words(ctx, line), **kwargs)
        else:
            said = ctx.store.undo(ctx.view.role, int(value), **kwargs)
    except rstore.NotAllowed as e:
        assign.note(str(e), where, ok=False)
        return
    assign.forget_undone(_assignment_ids(line))
    assign.note(said, where)


def _more(key: str, n: int) -> None:
    st.session_state[f"{MORE}_{key}"] = n


def line_html(ctx: ui.Context, line: dict, now: datetime, *, role: bool = False) -> str:
    """One line: when ("10:12 AM", "Yesterday 4:05 PM"), what changed, and "See it", a button that opens the booking in
    Details while Roundup has it. A volunteer is "A volunteer". `role`: the role it was made as goes first (Everyone's
    changes), never a person."""
    from .changed import _volunteer_free, when_words
    said = named(ctx, _volunteer_free(line.get("summary") or "", ctx), line.get("event_ids") or ()).strip()
    said = said or "A change"
    words = html.escape(ui.keep_together(said))
    eids = [e for e in line.get("event_ids") or [] if e in ctx.by_id]
    see = ""
    if eids:
        heading = _title(ctx, eids[0]) if len(eids) == 1 else "Bookings in this change"
        see = f"<button type='button' class='rb-who rb-yc-kind'{ui.open_attr(eids, heading)}>See it</button>"
    words = f"<span class='rb-yc-what'>{words}</span>"
    when_ = html.escape(ui.keep_together(when_words(line["at"], now.date())))
    made = (f"<span class='rb-yc-when'>{html.escape(ui.keep_together(str(line.get('role') or '')))}</span>"
            if role else "")
    return f"<div class='rb-yc'><span class='rb-yc-when'>{when_}</span>{made}{words}{see}</div>"


def render(ctx: ui.Context, *, key: str, span: str = SPANS[0]) -> None:
    """Your changes, drawn: Today or This week, the lines newest first, each with See it and, where it works, Undo.
    Leadership also gets Everyone's changes (no Undo). `key` keeps its widgets apart from another copy's."""
    now = data.mountain_now()
    st.markdown(CSS, unsafe_allow_html=True)
    leader = ctx.view.role == changes.LEADERSHIP
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key=f"rb_chv_bar_{key}"):
        span = st.segmented_control("Show", SPANS, default=span if span in SPANS else SPANS[0], key=f"{key}_span",
                                    required=True, label_visibility="collapsed") or SPANS[0]
        whose = WHOSE[0]
        if leader:
            whose = st.segmented_control("Whose changes", WHOSE, default=WHOSE[0], key=f"{key}_whose", required=True,
                                         label_visibility="collapsed") or WHOSE[0]
    everyone = whose == WHOSE[1]
    found = lines_for(ctx, span, now, whose)
    if everyone:
        st.markdown(f"<div class='rb-muted'>{html.escape(EVERYONE_NOTE)}</div>", unsafe_allow_html=True)
    if not found:
        when = "today" if span == SPANS[0] else "this week"
        st.markdown(f"<div class='rb-muted'>No changes {when}.</div>", unsafe_allow_html=True)
        return
    shown = max(SHOWN, int(st.session_state.get(f"{MORE}_{key}", SHOWN)))
    with st.container(key=f"rb_chv_list_{key}"):
        for line in found[:shown]:
            aid = int(line["id"])
            where = f"{key}-chv-{aid}"
            html_ = line_html(ctx, line, now, role=everyone)
            if everyone or not can_undo(ctx, line, now):
                st.markdown(html_, unsafe_allow_html=True)
            else:
                spoken = named(ctx, line.get("summary"), line.get("event_ids") or ()) or _title(ctx, line.get("event_id"))
                with ui.decision_row(html_, f"{key}-chv-row-{aid}"):
                    ui.action_button("undo", "Undo", f"{key}-chv-undo-{aid}", f"Undo: {spoken}",
                                     on_click=do_undo, args=(ctx, line, where))
            assign.show_done(where)  # what its Undo did, under it
    if len(found) > shown:
        st.button(f"Show {min(SHOWN, len(found) - shown)} more", key=f"{key}_more", type="tertiary",
                  icon=":material/expand_more:", on_click=_more, args=(key, shown + SHOWN))
    st.caption(NOTE)

