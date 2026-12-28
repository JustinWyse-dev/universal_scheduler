"""Assignments: what waits to be published, what you changed, and the duties.

Three tabs, found by label, never by place: "Drafts (3)" first whenever a role that publishes has drafts to publish,
then "Your changes", then "Duties". Horses are Equestrian's own tab on Program schedules (views/horses_view.py, Wave
18): the old ?tab=horses opens it there. Drafts opens
on a check ("3 drafts in Recreation · 2 clear · 1 breaks a rule · for Arden B. and Sky L.") with "Publish the 2
that are clear"; another program's drafts are listed apart, read-only for a program manager (their own program
manager publishes them) and publishable for Leadership, whose yes is final. Needs someone moved to Open needs: the
old addresses (?tab=needs, ?ids=) open it there.

Roundup writes only to its own store (store.RIGHTS checks every write, and each lands in the audit log); nothing
here changes Outlook, Salesforce, GoMeddo or HandsOn Connect. The page reuses views/assign.py's pieces (draft_items,
publish_drafts, the duty form and table, Your changes) and never changes them.
"""
from __future__ import annotations

import contextlib
import html
from datetime import date

import pandas as pd
import streamlit as st

from .. import avail, counts, icons, planning, todo, ui, words
from .. import help as page_help
from .. import store as rstore
from ..people import short_name, teach_word
from ..store import DRAFT, DUTY_KINDS, PUBLISHED, NotAllowed
from . import assign, changes_view

PAGE = assign.PAGE  # "assign": the page's address, Help and pop-ups stay the same
TABS = "asg_tabs"
DRAFTS = "Drafts"
CHANGES = assign.CHANGES  # "Your changes"
DUTIES = "Duties"
SLUGS = {"drafts": DRAFTS, "changes": CHANGES, "duties": DUTIES}
HORSES_ADDRESS = {"cal": "equestrian", "tab": "horses"}  # ?tab=horses: Equestrian's Horses on Program schedules
PUBLISHED_LINE = "_asg_published"  # what the last Publish did, with what its Undo takes back
REVIEW = "_asg_review"  # "Review the 1 with a conflict": only the drafts that break a rule are listed
REMOVING = "_asg_removing"  # the duty whose Remove asks "Remove this duty?"
SPANS = ("This week", "Next week")
NAMED = 3  # changes a Publish names before "and N more"
NAMES = 3  # people the check names before "and N others"
OTHERS_NOTE = "Their program manager publishes them."
REMOVE_ASK = "Remove this duty? It comes off the schedule."

# A draft's row: a dotted left edge (a draft reaches nobody yet), as the Calendar draws a draft; on a phone its
# buttons take the row's whole width, and so does "Publish the N that are clear".
CSS = """<style>
[class*="st-key-asgd-assignments-"], [class*="st-key-asgd-duties-"] { border-left: 4px dotted var(--rb-heading) !important; }
.rb-asg-what { display: block; }
.rb-asg-what .rb-status { margin-right: .4rem; }
.rb-asg-break { display: block; margin-top: .25rem; }
@media (max-width: 640px) {
  [class*="st-key-rb_decide_asgd-"], .st-key-asg_bulk { flex-direction: column !important; align-items: stretch !important; }
  [class*="st-key-rb_decide_asgd-"] > div, .st-key-asg_bulk > div { width: 100% !important; }
  [class*="st-key-rb_decide_asgd-"] button, .st-key-asg_bulk button { width: 100% !important; }
}
</style>"""


# ---------------------------------------------------------------------------
# The old addresses
# ---------------------------------------------------------------------------
def needs_address() -> dict | None:
    """Needs someone moved to Open needs: ?tab=needs (with or without ?ids=) and To do's ?ids= alone open it there,
    keeping the ids. The query for Open needs, or None to stay here."""
    tab = str(st.query_params.get("tab") or "").lower()
    ids = str(st.query_params.get(assign.FROM_TODO) or "")
    if tab != "needs" and not ids:
        return None
    return {assign.FROM_TODO: ids} if ids else {}


def _to_open_needs() -> bool:
    """Send an old Needs someone address on to Open needs, and an old Horses one (?tab=horses) on to Equestrian's
    Horses on Program schedules (st.switch_page). True when it went."""
    if str(st.query_params.get("tab") or "").lower() == "horses" and ui.PAGES.get("programs") is not None:
        st.switch_page(ui.PAGES["programs"], query_params=HORSES_ADDRESS)
        return True
    query = needs_address()
    page = ui.PAGES.get("needs")
    if query is None or page is None:
        return False
    st.switch_page(page, query_params=query or None)
    return True


# ---------------------------------------------------------------------------
# Drafts: the check, the rows, Publish and its Undo
# ---------------------------------------------------------------------------
def _who(ctx: ui.Context, staff_id) -> str:
    """A person a draft puts on or takes off, first name and initial ("Arden B."); a volunteer is never named."""
    sid = "" if planning.blank(staff_id) else str(staff_id)
    if not sid:
        return ""
    if sid in ctx.volunteer_ids:
        return "A volunteer"
    return short_name(ctx.staff_name(sid))


def _row(ctx: ui.Context, it: dict) -> dict | None:
    """The store row behind a draft item (assignments or duties), from the plans this run read."""
    frame = ctx.plans.assignments if it["table"] == "assignments" else ctx.plans.duties
    if frame is None or frame.empty:
        return None
    hit = frame[frame["id"].astype(int) == int(it["id"])]
    return None if hit.empty else hit.iloc[0].to_dict()


def touches(ctx: ui.Context, items: list[dict]) -> list[str]:
    """The people these drafts put on or take off, each once, in the drafts' order (first name and initial):
    the person a staff assignment puts on and the one it takes the place of, someone taken off, a duty's person.
    Never a volunteer."""
    out: list[str] = []
    for it in items:
        r = _row(ctx, it) or {}
        ids = []
        if it["table"] == "duties":
            ids = [r.get("staff_id")]
        elif r.get("kind") == "staff":
            ids = [r.get("value"), r.get("replaces")]
        elif planning.taken_off(str(r.get("kind") or "")) == "staff":
            ids = [r.get("value")]
        for sid in ids:
            if planning.blank(sid) or str(sid) in ctx.volunteer_ids:
                continue
            name = _who(ctx, sid)
            if name and name not in out:
                out.append(name)
    return out


def _and(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1] if parts else ""


def _names(names: list[str]) -> str:
    """"Arden B. and Sky L.", or the first NAMES and "and 2 others"."""
    if len(names) <= NAMES + 1:
        return _and(names)
    rest = len(names) - NAMES
    return ", ".join(names[:NAMES]) + f" and {ui.plural(rest, 'other')}"


def check_line(ctx: ui.Context, items: list[dict]) -> str:
    """'3 drafts in Recreation · 2 clear · 1 breaks a rule · for Arden B. and Sky L.': the drafts that count
    for this role (My programs, from today on: the ones assign.publish_drafts publishes all at once), how many
    are clear (no conflict of their own, planning.caused_by), how many break a rule, and whom they are for (the
    people they put on or take off, touches)."""
    n = len(items)
    where = f" in {ui.programs_phrase(ctx.view.programs)}" if ctx.view.programs else ""
    broke = sum(1 for it in items if it["conflicts"])
    parts = [f"{ui.plural(n, 'draft')}{where}"]
    if n - broke:
        parts.append(f"{n - broke} clear")
    if broke:
        parts.append(f"{broke} {'breaks' if broke == 1 else 'break'} a rule")
    people = touches(ctx, items)
    if people:
        parts.append(f"for {_names(people)}")
    return " · ".join(parts)


def _day(ev) -> str:
    start = pd.Timestamp(ev["start"])
    return f"{start:%a %b} {start.day}"


def _program(ev) -> str:
    """The booking's program in words ("Archery"), else its title with its codes said in words."""
    return words.program(ev.get("program_code")) or words.title(ev) or str(ev.get("title") or "")


def change_words(ctx: ui.Context, it: dict) -> str:
    """The change a draft makes, in words: "Arden B. teaches Archery · Sample Charter Academy, Wed Dec 30, 10:00 AM–
    12:00 PM, in place of Indy T.", "Van 12 on …", "Sky L. comes off …", "… moves to Thu Dec 31, …", or a duty's
    "Pat E. on Barn chores, Mon Dec 28, 7:00 AM–8:00 AM"."""
    ev = ctx.by_id.get(str(it["event_id"]))
    r = _row(ctx, it)
    if ev is None or r is None:
        return str(it.get("text") or "")
    title, when_ = words.title(ev) or str(ev["title"]), assign.when(ev)
    if it["table"] == "duties":
        who = _who(ctx, r.get("staff_id"))
        return f"{who} on {title}, {when_}" if who else f"{title}, {when_}: nobody on it yet"
    kind, value = str(r["kind"]), r.get("value")
    old = "" if planning.blank(r.get("replaces")) else str(r["replaces"])
    if kind == planning.MOVE or kind == planning.VOLUNTEERS_NEEDED:
        return assign.draft_text(ctx, r, {**ev, "title": title})
    off = planning.taken_off(kind)
    if off:
        what = _who(ctx, value) if off == "staff" else ctx.resource_name(str(value))
        return f"{what} comes off {title}, {when_}"
    if kind == planning.VOLUNTEER:  # a volunteer's spot: counted, never named
        return f"A volunteer on {title}, {when_}"
    if kind == "staff":
        verb = "teaches" if teach_word(ev.get("event_type")) == "Teaching" else "is on"
        said = f"{_who(ctx, value)} {verb} {title}, {when_}"
        return said + (f", in place of {_who(ctx, old)}" if old else "")
    said = f"{ctx.resource_name(str(value))} on {title}, {when_}"
    return said + (f", in place of {ctx.resource_name(old)}" if old else "")


def breaks_html(it: dict, ctx: ui.Context | None = None) -> str:
    """What a draft breaks, in words: "⚠︎ Breaks: …" for a conflict (the first one's words, then "and N more"),
    "ⓘ Check: …" for a check only; '' when it breaks nothing. With `ctx`, each booking it names is named in words
    (details.named_words: "Snowshoeing · Sample Transition Program", never "SS - Sample Transition Program")."""
    found = it.get("problems")
    if found is None or found.empty:
        return ""
    conflicts = found[found["severity"] == "conflict"]
    shown = conflicts if not conflicts.empty else found
    first = str(shown.iloc[0]["message"])
    if ctx is not None:
        from . import details
        first = details.named_words(ctx, first, shown.iloc[0].to_dict())
    more = f" (and {ui.plural(len(shown) - 1, 'more')})" if len(shown) > 1 else ""
    if conflicts.empty:
        return (f"<span class='rb-asg-break rb-attn rb-attn-check'>ⓘ Check: "
                f"{html.escape(ui.keep_together(first))}{html.escape(more)}</span>")
    return (f"<span class='rb-asg-break rb-attn'>⚠︎ Breaks: {html.escape(ui.keep_together(first))}"
            f"{html.escape(more)}</span>")


def short_words(ctx: ui.Context, it: dict) -> str:
    """One draft in a Publish line: "Arden B. on Archery (Wed)", "Van 12 on Archery (Wed)", "Archery moves to Thu
    Dec 31, …", "Barn chores (Mon)"."""
    ev = ctx.by_id.get(str(it["event_id"]))
    r = _row(ctx, it)
    if ev is None or r is None:
        return str(it.get("text") or "")
    wd = f"{pd.Timestamp(ev['start']):%a}"
    if it["table"] == "duties":
        who = _who(ctx, r.get("staff_id"))
        title = str(r.get("title") or ev["title"])
        return f"{who} on {title} ({wd})" if who else f"{title} ({wd})"
    kind, value = str(r["kind"]), r.get("value")
    prog = _program(ev)
    if kind == planning.MOVE:
        span = planning.span_of(value)
        return f"{prog} moves to {assign.when({'start': span[0], 'end': span[1]})}" if span else f"{prog} moves"
    if kind == planning.VOLUNTEERS_NEEDED:
        return f"{prog} asks for {ui.plural(int(float(value)), 'volunteer')} ({wd})"
    off = planning.taken_off(kind)
    if off:
        what = _who(ctx, value) if off == "staff" else _thing(ctx, off, value)
        return f"{what} off {prog} ({wd})"
    if kind == planning.VOLUNTEER:
        return f"A volunteer on {prog} ({wd})"
    what = _who(ctx, value) if kind == "staff" else _thing(ctx, kind, value)
    return f"{what} on {prog} ({wd})"


def _thing(ctx: ui.Context, kind: str, value) -> str:
    """A room, vehicle or horse by its name; a horse says so ("Bramble (horse)", cp3a #56), as a name alone could be
    anyone's."""
    name = str(ctx.resource_name(str(value)))
    return f"{name} (horse)" if kind == "horse" and "horse" not in name.casefold() else name


def _puts_people_on(ctx: ui.Context, items: list[dict]) -> int:
    """How many people these drafts put on a booking or a duty (who'll see it on Home to confirm)."""
    found = set()
    for it in items:
        r = _row(ctx, it) or {}
        sid = r.get("staff_id") if it["table"] == "duties" else (r.get("value") if r.get("kind") == "staff" else None)
        if not planning.blank(sid) and str(sid) not in ctx.volunteer_ids:
            found.add(str(sid))
    return len(found)


def published_line(ctx: ui.Context, items: list[dict]) -> str:
    """"Published 2: Arden B. on Archery (Wed), Sky L. on Pickleball (Thu). They'll see them on Home to confirm."
    (one: "Published: …"; more than NAMED: the first NAMED "and N more")."""
    said = [short_words(ctx, it) for it in items]
    shown = said[:NAMED]
    rest = len(said) - len(shown)
    body = _and([*shown, f"{rest} more"] if rest else shown)
    head = "Published: " if len(items) == 1 else f"Published {len(items)}: "
    line = head + assign.full_stop(body)
    people = _puts_people_on(ctx, items)
    if people and people == len(items):
        line += f" They’ll see {'it' if len(items) == 1 else 'them'} on Home to confirm."
    elif people:  # a horse, a room or a van confirms nothing: only the people put on are asked (cp3a #56)
        line += (f" The {people} people put on will see it on Home to confirm." if people > 1
                 else " The person put on will see it on Home to confirm.")
    return line


def publish(ctx: ui.Context, items: list[dict]) -> None:
    """Publish these drafts (a callback, so a click is one run): each with its own words in the audit log
    (assign.each_said: Your changes lists each), through assign.publish_drafts (the store checks the right; offers a
    published change fills close; a published duty change becomes the duty's own). Said at the top of Drafts, with
    Undo while every row is still as it was published and no offer was closed (Undo couldn't open it again)."""
    if not items:
        return
    st.session_state.pop(PUBLISHED_LINE, None)
    line = published_line(ctx, items)  # read before publishing: a published duty change becomes the duty's own
    pairs = [(it["table"], int(it["id"])) for it in items]
    said = assign.each_said(ctx, pairs)
    _, events, people_ = assign.published_parts(ctx, pairs)
    closed = 0
    batch = getattr(ctx.store, "batch", None)  # one click, one change in Your changes (Store.batch, Wave 17)
    try:
        with (batch() if callable(batch) else contextlib.nullcontext()):
            for table, i in pairs:
                closed += assign.publish_drafts(ctx, table, [i], said[(table, i)])
    except NotAllowed as e:
        assign.note(str(e), "asg-drafts", ok=False)
        return
    rows = []
    for table, i in pairs:
        row = ctx.store.get(table, i)
        rows.append((table, i, rstore.saved_row(row) if row else {}, (row or {}).get("staff_id"), said[(table, i)]))
    st.session_state[PUBLISHED_LINE] = {"line": line, "rows": rows, "closed": closed,
                                        "shows": (events, people_, False)}
    st.session_state.pop(REVIEW, None)


def _still_published(store, rows) -> bool:
    """Is every row a Publish published still there, published, as it was? (Undo then puts each back.)"""
    if not rows:
        return False
    for table, i, expect, staff_id, _ in rows:
        row = store.get(table, int(i))
        if row is None or row.get("status") != PUBLISHED or not expect or not rstore.same_row(row, expect):
            return False
        if table == "duties" and str(row.get("staff_id") or "") != str(staff_id or ""):
            return False
    return True


def undo_publish(ctx: ui.Context) -> None:
    """Undo beside "Published …" (a callback): the drafts it published are drafts again, seen only by people who
    plan. Only while every row is still as it was published; anything changed since is left alone, and it says
    there's nothing left to undo."""
    state = st.session_state.pop(PUBLISHED_LINE, None)
    if not state:
        return
    rows = state["rows"]
    if not _still_published(ctx.store, rows):
        assign.note(assign.NOTHING_TO_UNDO, "asg-drafts", ok=False)
        return
    # Each row back to a draft, here, in one click (Store.batch when the store has it). Not Store.undo_batch: it would
    # take a draft published within a minute of being made off altogether, and it refuses a duty.
    batch = getattr(ctx.store, "batch", None)
    try:
        with (batch() if callable(batch) else contextlib.nullcontext()):
            for table, i, _, _, words_ in rows:  # in the audit log in the words it was published with
                what = str(words_).removeprefix("Published: ").removeprefix("Published ")
                ctx.store.update(table, int(i), ctx.view.role, f"Undone: back to a draft: {what}", action="changed",
                                 status=DRAFT)
    except NotAllowed as e:
        assign.note(str(e), "asg-drafts", ok=False)
        return
    n = len(rows)
    assign.note(f"Undone: {'it’s a draft' if n == 1 else f'the {n} are drafts'} again, seen only by people who "
                "plan.", "asg-drafts")


def _published_here(ctx: ui.Context) -> None:
    """The last Publish's line, with links to where it shows and Undo, until the next Publish or Undo."""
    state = st.session_state.get(PUBLISHED_LINE)
    if not state:
        return
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key="asg_published"):
        st.markdown(assign.done_html(state["line"]), unsafe_allow_html=True)
        if not state["closed"] and ctx.can("publish") and _still_published(ctx.store, state["rows"]):
            ui.action_button("undo", "Undo", "asg_pub_undo", f"Undo: {state['line']}", on_click=undo_publish,
                             args=(ctx,))
    ui.draw_links(ui.where_it_shows(ctx, *state["shows"]), "asg-published")


def _set_review(on: bool) -> None:
    if on:
        st.session_state[REVIEW] = True
    else:
        st.session_state.pop(REVIEW, None)


def _draft_row(ctx: ui.Context, it: dict, spot: str, can_publish: bool, note: str = "") -> None:
    """One draft: "✎ Draft", the change in words, what it breaks, then Publish · Discard · Details. A draft that
    breaks a rule reads "Publish anyway" (its "⚠︎ Breaks:" line beside it). `can_publish` False: read-only, with
    `note` in place of the buttons."""
    assign.show_done(spot, ctx)
    text = change_words(ctx, it)
    body = (f"<span class='rb-asg-what'>{ui.status_badge('draft')}{html.escape(ui.keep_together(text))}</span>"
            f"{breaks_html(it, ctx)}")
    with st.container(border=True, key=f"asgd-{it['table']}-{it['id']}"):
        acts = ui.decision_row(body, f"asgd-{it['table']}-{it['id']}")
        with acts:
            if not can_publish:
                if note:
                    st.markdown(f"<span class='rb-muted'>{html.escape(note)}</span>", unsafe_allow_html=True)
            else:
                ui.action_button("publish", "Publish anyway" if it["conflicts"] else "Publish",
                                 ui.wkey("pub", it["table"], it["id"]), f"Publish: {text}", on_click=publish,
                                 args=(ctx, [it]))
                ui.action_button("discard", "Discard", ui.wkey("discard", it["table"], it["id"]),
                                 f"Discard: {text}", disabled=not ctx.can(assign.planning_right(it["table"])),
                                 on_click=assign._discard,
                                 args=(ctx, it["table"], it["id"], it["text"], it["when"], spot))
            k = ui.wkey("open", it["table"], it["id"])
            st.button("Details", key=k, icon=":material/open_in_new:", type="tertiary",
                      on_click=ui.open_details, args=([it["event_id"]], PAGE, it["text"]))
            ui.name_button(k, f"Details: {text}")


def split_drafts(ctx: ui.Context, items: list[dict], counted: set[tuple[str, int]]) -> tuple[list, list, list]:
    """(the drafts that count for this role, other programs' drafts, this role's own programs' drafts on a day
    gone by). Counted: avail.waiting's drafts (My programs, from today on), as Home's To do and the menu count."""
    if ctx.view.programs:
        scope = avail.scope(ctx.snap.events, ctx.snap.staff, ctx.view.programs)
        ours = set(scope["event_id"]) if scope is not None and not scope.empty else set()
    else:
        ours = None
    mine = [it for it in items if (it["table"], int(it["id"])) in counted]
    rest = [it for it in items if (it["table"], int(it["id"])) not in counted]
    others = [it for it in rest if ours is not None and it["event_id"] not in ours]
    past = [it for it in rest if it not in others]
    return mine, others, past


def drafts_tab(ctx: ui.Context, mine: list[dict], others: list[dict], past: list[dict]) -> None:
    """Drafts: the check line, "Publish the 2 that are clear" and "Review the 1 with a conflict", a row per draft;
    then other programs' drafts (closed; read-only for a program manager, publishable for Leadership) and this
    role's own drafts on a day gone by."""
    _published_here(ctx)
    assign.show_done("asg-drafts", ctx)
    if not (mine or others or past):
        assign.show_rest("asgd", 0, ctx)
        st.markdown("<div class='rb-ok'>✔︎ No drafts. Everything planned in Roundup is published.</div>",
                    unsafe_allow_html=True)
        return
    can_publish = ctx.can("publish")
    if mine:
        clear = [it for it in mine if not it["conflicts"]]
        broke = [it for it in mine if it["conflicts"]]
        st.markdown(f"<div class='rb-note'>{icons.icon('waiting')}<span>{html.escape(check_line(ctx, mine))}"
                    "</span></div>", unsafe_allow_html=True)
        reviewing = bool(st.session_state.get(REVIEW)) and bool(broke)
        with st.container(horizontal=True, gap="small", vertical_alignment="center", key="asg_bulk"):
            if can_publish and clear and (len(clear) > 1 or broke):
                label = ("Publish the 1 that is clear" if len(clear) == 1
                         else f"Publish the {len(clear)} that are clear")
                ui.action_button("publish", label, "pub_clean", label, on_click=publish, args=(ctx, clear))
            if broke and not reviewing:
                st.button(f"Review the {len(broke)} with a conflict", key="asg_review", type="tertiary",
                          icon=":material/filter_list:", on_click=_set_review, args=(True,),
                          help="Lists only the drafts that break a rule.")
            elif reviewing:
                st.button(f"Show all {len(mine)}", key="asg_review_all", type="tertiary", icon=":material/close:",
                          on_click=_set_review, args=(False,))
        shown = broke if reviewing else mine
        for n, it in enumerate(shown):
            _draft_row(ctx, it, f"asgd-{n}", can_publish)
        assign.show_rest("asgd", len(shown), ctx)
    elif not others and not past:
        pass
    else:
        assign.show_rest("asgd", 0, ctx)
        st.markdown("<div class='rb-ok'>✔︎ No drafts to publish"
                    + (f" in {html.escape(ui.programs_phrase(ctx.view.programs))}" if ctx.view.programs else "")
                    + ".</div>", unsafe_allow_html=True)
    if others:
        lead = ctx.view.role == "Leadership" or rstore.publishes_at_once(ctx.view.role)
        with st.expander(f"Other programs’ drafts ({len(others)})", icon=":material/folder_open:"):
            if not lead:
                st.caption(OTHERS_NOTE)
            for n, it in enumerate(others):
                _draft_row(ctx, it, f"asgo-{n}", can_publish and lead)
            assign.show_rest("asgo", len(others), ctx)
    if past:
        with st.expander(f"Drafts on a day gone by ({len(past)})", icon=":material/history:"):
            st.caption("Home’s To do doesn’t count them. Publish or discard each one.")
            for n, it in enumerate(past):
                _draft_row(ctx, it, f"asgp-{n}", can_publish)
            assign.show_rest("asgp", len(past), ctx)


# ---------------------------------------------------------------------------
# Duties
# ---------------------------------------------------------------------------
def duty_range(span: str, today: date) -> tuple[date, date]:
    """This week (today to Sunday) or next week (Monday to Sunday): counts.this_week, counts.next_week."""
    return counts.next_week(today) if span == SPANS[1] else counts.this_week(today)


def duty_kind(kind) -> str:
    """A duty's kind in words: "Manager on duty" (words.kind), "Barn chores", "Opening"."""
    k = str(kind or "")
    return words.kind("MOD") if k == "mod" else DUTY_KINDS.get(k, k.capitalize())


def duties_in(ctx: ui.Context, first: date, last: date) -> tuple[pd.DataFrame, int]:
    """(the duties from `first` to `last` in My programs, soonest first; how many in other programs aren't shown)."""
    duties = ctx.plans.duties
    if duties is None or duties.empty:
        return pd.DataFrame(columns=["id", "day", "start_time", "department"]), 0
    d = duties["day"].astype(str).str[:10]
    duties = duties[(d >= first.isoformat()) & (d <= last.isoformat())].sort_values(["day", "start_time", "id"])
    hidden = 0
    if ctx.view.programs:
        ours = duties["department"].isin(ctx.view.programs)
        hidden, duties = int((~ours).sum()), duties[ours]
    return duties, hidden


def _ask_remove(duty_id: int | None) -> None:
    if duty_id is None:
        st.session_state.pop(REMOVING, None)
    else:
        st.session_state[REMOVING] = int(duty_id)


def remove_duty(ctx: ui.Context, duty_id: int, spot: str) -> None:
    """Remove one duty (a callback, after "Remove this duty?"): a change waiting on it goes with it. Said where
    its row was."""
    st.session_state.pop(REMOVING, None)
    row = ctx.store.get("duties", int(duty_id))
    if row is None:
        assign.note("That duty was already removed.", spot, ok=False)
        return
    d = date.fromisoformat(str(row["day"])[:10])
    what = f"{row['title']}, {d:%a %b} {d.day}"
    try:
        for c in assign._duty_changes(ctx.store, [int(duty_id)]):
            ctx.store.remove("assignments", c, ctx.view.role, f"Removed with its duty: {row['title']}, {row['day']}")
        ctx.store.remove("duties", int(duty_id), ctx.view.role, f"Removed duty: {row['title']}, {row['day']}")
    except NotAllowed as e:
        assign.note(str(e), spot, ok=False)
        return
    assign.note(f"Removed: {assign.full_stop(what)} It’s off the schedule.", spot)


def duty_html(ctx: ui.Context, row: dict, d: dict) -> str:
    """One duty, in words that wrap: its name (and kind when the name differs), day and time, who, program,
    where, status."""
    kind = duty_kind(d.get("kind"))
    name = html.escape(ui.keep_together(str(row["Duty"])))
    kind_html = (f" <span class='rb-muted'>· {html.escape(kind)}</span>" if kind and kind != str(row["Duty"])
                 else "")
    who = str(row["Who"])
    if who.startswith("⚠"):  # nobody on it: it needs people (!); ⚠︎ is a conflict's own mark
        who = "! Needs someone"
    bits = [f"{row['Day']}, {row['Time']}", who, str(row["Program"])]
    if row.get("Where"):
        bits.append(str(row["Where"]))
    status = str(row["Status"])
    if status.startswith("✔"):  # published, the usual: said only when a draft change waits on it
        status = status.partition(" · ")[2]
    if status:
        bits.append(status)
    rest = " · ".join(html.escape(ui.keep_together(b)).replace(" ", ui.NBSP, 1) if b[:1] in "✎!" else
                      html.escape(ui.keep_together(b)) for b in bits if b)
    return f"<span class='rb-asg-what'><strong>{name}</strong>{kind_html}</span><span class='rb-muted'>{rest}</span>"


def duties_tab(ctx: ui.Context) -> None:
    """Duties: This week · Next week, the Add a duty form, then a row per duty (the rows assign._duty_table lists)
    with Change (Change this booking), Remove (asks once) and Details. No tick boxes."""
    today = ui.today(ctx)
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key="asg_duty_bar"):
        span = st.segmented_control("Show", SPANS, default=SPANS[0], key="asg_duty_span", required=True,
                                    label_visibility="collapsed") or SPANS[0]
        first, last = duty_range(span, today)
        duties, hidden = duties_in(ctx, first, last)
        where = f" in {ui.programs_phrase(ctx.view.programs)}" if ctx.view.programs else ""
        dates = f"{first:%a %b} {first.day}" + (f" – {last:%a %b} {last.day}" if last != first else "")
        if not duties.empty:  # none: the empty state below says so
            st.markdown(f"<div class='rb-muted'>{html.escape(ui.keep_together(ui.plural(len(duties), 'duty', 'duties')))}"
                        f"{html.escape(where)}, {html.escape(ui.keep_together(dates))}</div>", unsafe_allow_html=True)
    if ctx.can("duties"):
        with st.expander("Add a duty", icon=":material/add_task:", expanded=False):
            assign._duty_form(ctx, max(first, today))
    if hidden:
        verb = "isn't" if hidden == 1 else "aren't"
        st.caption(f"{ui.plural(hidden, 'duty', 'duties')} in other programs {verb} shown (My programs, in the side "
                   "menu).")
    if duties.empty:
        assign.show_rest("asgdu", 0, ctx)
        page_help.empty(f"No duties planned{where}, {dates}.",
                        "Barn chores, opening and closing, schooling and trainings show here once they're added.")
        return
    table = assign._duty_table(ctx, duties)
    asking = st.session_state.get(REMOVING)
    for n, (row, d) in enumerate(zip(table.to_dict("records"), duties.to_dict("records"))):
        did, spot = int(d["id"]), f"asgdu-{n}"
        assign.show_done(spot, ctx)
        eid = f"duty-{did}"
        with st.container(border=True, key=f"asgdu-row-{did}"):
            acts = ui.decision_row(duty_html(ctx, row, d), f"asgdu-{did}")
            with acts:
                if asking == did and ctx.can("duties"):
                    st.markdown(f"<div class='rb-attn rb-attn-check'>{html.escape(REMOVE_ASK)}</div>",
                                unsafe_allow_html=True)
                    st.button("Remove", key=f"asgdu-yes-{did}", type="secondary", icon=":material/delete:",
                              on_click=remove_duty, args=(ctx, did, spot))
                    ui.name_button(f"asgdu-yes-{did}", f"Remove: {row['Duty']}, {row['Day']}")
                    st.button("Keep it", key=f"asgdu-no-{did}", type="tertiary", icon=":material/close:",
                              on_click=_ask_remove, args=(None,))
                    continue
                if ctx.can("assignments"):
                    from . import edit
                    st.button("Change", key=f"asgdu-chg-{did}", icon=":material/edit_calendar:", type="tertiary",
                              on_click=edit.open_edit, args=(eid,), kwargs={"page": PAGE})
                    ui.name_button(f"asgdu-chg-{did}", f"Change: {row['Duty']}, {row['Day']}")
                if ctx.can("duties"):
                    st.button("Remove", key=f"asgdu-rm-{did}", icon=":material/delete:", type="tertiary",
                              on_click=_ask_remove, args=(did,))
                    ui.name_button(f"asgdu-rm-{did}", f"Remove: {row['Duty']}, {row['Day']}")
                st.button("Details", key=f"asgdu-open-{did}", icon=":material/open_in_new:", type="tertiary",
                          on_click=ui.open_details, args=([eid], PAGE, str(row["Duty"])))
                ui.name_button(f"asgdu-open-{did}", f"Details: {row['Duty']}, {row['Day']}")
    assign.show_rest("asgdu", len(table), ctx)


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def tab_labels(ctx: ui.Context, n_drafts: int) -> list[str]:
    """'Drafts (N)' first for a role that publishes when it has drafts to publish (else 'Drafts' last), then 'Your
    changes' and 'Duties'."""
    labels = [CHANGES, DUTIES]
    if ctx.can("publish"):
        labels = [f"{DRAFTS} ({n_drafts})", *labels] if n_drafts else [*labels, DRAFTS]
    return labels


def _pick_tab(labels: list[str]) -> str:
    """The tab to open: a ?tab= (drafts, changes, duties), followed once and then taken out of the address
    (so "1 draft to publish", a link to ?tab=drafts, works every time); the drafts tab under its new count after a
    publish; else the one picked; else the first. Set in the widget's state before it is drawn."""
    drafts = next((x for x in labels if x.startswith(DRAFTS)), None)
    if TABS not in st.session_state:  # just opened
        st.session_state.pop(PUBLISHED_LINE, None)
        st.session_state.pop(REVIEW, None)
    asked = str(st.query_params.get("tab") or "").lower()
    want = None
    if asked in SLUGS:
        del st.query_params["tab"]
        want = drafts if SLUGS[asked] == DRAFTS else SLUGS[asked]
    now = st.session_state.get(TABS)
    if want is None and isinstance(now, str) and now.startswith(DRAFTS) and now not in labels:
        want = drafts  # "Drafts (3)" is "Drafts (2)" now: still the drafts
    if want in labels:
        st.session_state[TABS] = want
    elif now is not None and now not in labels:
        st.session_state[TABS] = labels[0]
    return st.session_state.get(TABS) or labels[0]


def render(ctx: ui.Context) -> None:
    if _to_open_needs():  # Needs someone is Open needs' now
        return
    assign.from_address()  # ?event=: the Assign pop-up (ui.show_details draws it)
    assign.show_done()  # the duty form's line (assign.done)
    page_help.title(PAGE, "Assignments")
    st.html(CSS)
    can_any = any(ctx.can(r) for r in ("assignments", "duties", "availability"))
    if not can_any:
        st.markdown(f"<div class='rb-attn rb-attn-check'>You're viewing as <strong>{html.escape(ctx.view.role)}"
                    "</strong>: you can see published plans here but not change them.</div>", unsafe_allow_html=True)
    items = assign.draft_items(ctx) if ctx.can("publish") else []
    found = avail.waiting_for(ctx, todo.now_for(ctx.snap.mode, ui.today(ctx)))
    counted = {(t, int(r["id"])) for t, r in found["drafts"]}
    mine, others, past = split_drafts(ctx, items, counted)
    labels = tab_labels(ctx, len(mine))
    opened = _pick_tab(labels)
    drafts_label = next((x for x in labels if x.startswith(DRAFTS)), None)
    approvals = avail.to_approve(found) and ctx.can("approve") and ui.PAGES.get("team") is not None
    # "3 drafts to publish" only while the drafts aren't open: a greyed link to the tab on screen said nothing (cp3a #21)
    to_drafts = bool(mine and drafts_label) and ui.PAGES.get(PAGE) is not None and opened != drafts_label
    if to_drafts or approvals:
        with st.container(horizontal=True, gap="small", vertical_alignment="center", key="asg_links"):
            if to_drafts:
                # A link, as Home's "1 draft to publish" is (a button would read like a decision): ?tab=drafts
                st.page_link(ui.PAGES[PAGE], label=f"{ui.plural(len(mine), 'draft')} to publish",
                             icon=":material/edit_note:", query_params={"tab": "drafts"})
            if approvals:
                # Short, so the tabs stay on a phone's first screen; the kinds are in its hover text.
                st.page_link(ui.PAGES["team"], label=f"{avail.to_approve(found)} waiting for approval",
                             icon=":material/hourglass_top:", query_params={"tab": "approve"},
                             help=avail.label(found, "waiting for approval"))
    assign.stale_moves_box(ctx)
    shown = dict(zip(labels, st.tabs(labels, key=TABS, on_change="rerun")))
    if drafts_label:
        with shown[drafts_label]:
            if shown[drafts_label].open:
                drafts_tab(ctx, mine, others, past)
    with shown[CHANGES]:
        if shown[CHANGES].open:
            changes_view.render(ctx, key="asg")
    with shown[DUTIES]:
        if shown[DUTIES].open:
            duties_tab(ctx)
    if can_any:
        st.caption(assign.mode_note(ctx))
    ui.board_clicks(PAGE)  # once: a line of Your changes opens its booking in Details through it
    ui.show_details(ctx, PAGE)  # the one pop-up: Details, Assign (views/fill.py) or Change this booking
