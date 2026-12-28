"""Home: the day at a glance, calm and in order of importance.

Each role opens on its own Home (render routes it): program managers and Leadership on the day, one program at a time
(views/manager_home.py: the title row with Showing, the day as one picture, Needs you today and This week, nothing
under them); a staff member on Now and next (views/my_day.py); a volunteer on the spots the volunteer team asks them to
pick up, or their shift that day (views/volunteer_day.py); Lodge & operations on its resource day, each room, lodge room
and vehicle a lane (views/lodge_home.py); Group reservations on its groups day (views/groups_home.py); the volunteer
team on a short frame (_team_frame): the urgent spots to offer and its coverage board (views/team_home.py), then
"Changed since you looked (N)", folded, only when something changed.

The parts the Homes draw with live here: the title row (_toolbar: the one h1 naming the day, a calendar pop-over that
picks any day, Help, ‹ Today › and an optional picker), To do (Confirm and Can't make it right here for a shift; "Pick
it up" for a shift offered to them, views/offer.py), the conflicts pop-up, Changed since you looked (changed_fold), the
day as a list (day_list) and the day's counts (day_tiles: each count with what it opens; Lodge's count line reads them).
Some helpers stay for the Homes that still call them (lodge_home, groups_home, my_day): _todo_panel, _offered and
_rail_duty.

For a staff member or a volunteer (_personal, with my_day's and volunteer_day's hooks): their own day ("My day")
and what's coming up, each booking a button that opens its details. One they said they can't make stays listed,
muted, with "I can make it after all". With nothing to do and nothing booked, one empty state with the next step
("Tell us when you're free").

The day is shared with Calendar and Program schedules and kept in the address. Ski lessons show once:
from the ski sheet (with the instructor) on days it covers, from Salesforce on days it doesn't yet
(ui.Context.fold_ski).
"""
from __future__ import annotations

import html
import re
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import access
from .. import config as C
from .. import help as page_help
from .. import avail, away, barncat, icons, offers, overview, people, planning, readiness, rules, todo, ui
from .. import needs as needs_mod
from .. import store as rstore
from . import answer, assign, offer
from .my_schedule import UNMATCHED, given_up

PAGE = "home"


# ---------------------------------------------------------------------------
# To do (roundup/todo.py says what's on it; where it comes on each role's Home, the docstring above)
# ---------------------------------------------------------------------------
TODO_ALL = "home_todo_all"
_PAGE_ICONS = {"my-availability": ":material/event_available:", "team": ":material/groups:",
               "assign": ":material/assignment_ind:", "needs": ":material/person_search:",
               "conflicts": ":material/warning:", "prepare": ":material/upload_file:", "my": ":material/person:",
               "programs": ":material/view_timeline:"}


def _toggle_all() -> None:
    st.session_state[TODO_ALL] = not st.session_state.get(TODO_ALL, False)


def _words(text: str) -> str:
    """Plain words as HTML that wraps only where it reads well: a run of names joined by slashes
    ("Camps/Community/Education") at a slash (ui.soft_breaks), never mid-word, and never inside a time, a date
    or a name ("8:30 AM", "Jan 11, 2027", "Sam R.") nor just before a "·" (ui.keep_together)."""
    return ui.soft_breaks(html.escape(ui.keep_together(text)))


def _todo_text(t: todo.Todo, note: str = "") -> str:
    """The words of one row: icon, what to do, and when it's due with one line of detail. HTML. A line wraps
    only where it reads well (_words). `note` (HTML) is a line under them: why an answer given on this row
    didn't go through."""
    when = (f"<span class='rb-todo-when rb-todo-u{t.urgency}'>{_words(t.when)}</span>" if t.when else "")
    info = "<span class='rb-todo-when'>For your information</span>" if t.info else ""
    meta = f"{ui.NBSP}· ".join(x for x in (info, when, _words(t.detail)) if x)  # no line starts with a dot
    # Each count stays with its words: never "your shift and 1" with "lesson" under it (ui.keep_counts).
    return (f"<div class='rb-todo'>{icons.icon(t.icon)}<div class='rb-todo-text'>"
            f"<div class='rb-todo-title'>{ui.soft_breaks(html.escape(ui.keep_counts(t.title)))}</div>"
            + (f"<div class='rb-todo-meta'>{meta}</div>" if meta else "") + note + "</div></div>")


# Home's lists (To do, Shifts you offered) keep each row in its place from one run to the next. Streamlit matches
# what a run draws to what's on screen by place, not by key: a row drawn where another row was shows that row's
# buttons until the run ends, and a list one row shorter moves everything under it into the place of something
# else. So each list is one block of its own, a row that stays keeps its place, an answered row's place shows
# what the answer did, and a place whose row has gone stays, empty (nothing on screen), so nothing else moves.
DONE_AT = "done:"  # a list's place where a row was answered: what the answer did shows there


def placed(prev: list[str], ids: list[str], answered=frozenset()) -> list[str] | None:
    """Where this run draws each row of a list, given where the last run drew them. Pure.

    `prev` has each place's row id, DONE_AT + id where an answer showed, or "" where nothing did; `ids` are this
    run's rows in order; `answered` the ids of rows whose answers still show. Each row still here keeps its
    place; an answered row that has gone keeps its place for its answer (DONE_AT + id); any other place whose row
    has gone stays, empty (""); a new row takes an empty place before the rows it comes before, or goes after
    them all. None when the list should be drawn afresh, in order: rows changed order, a new row comes before
    one already there with no empty place for it, or nothing is the same."""
    here, before = set(ids), set(prev)
    if ids and not before & (here | {DONE_AT + a for a in answered} | set(answered)):
        return None
    out: list[str] = []
    nxt = 0
    for p in prev:
        gone = p.removeprefix(DONE_AT)
        if nxt < len(ids) and p == ids[nxt]:
            out.append(p)
            nxt += 1
        elif p in here:
            return None
        elif gone and gone in answered:
            out.append(DONE_AT + gone)
        elif not p and nxt < len(ids) and ids[nxt] not in before:  # an empty place: a new row may have it
            out.append(ids[nxt])
            nxt += 1
        else:
            out.append("")
    return _trim(out + ids[nxt:], prev)


def _trim(out: list[str], prev: list[str]) -> list[str]:
    """Drop empty places at the end that were empty already (nothing comes after them)."""
    while out and out[-1] == "" and len(out) <= len(prev) and prev[len(out) - 1] == "":
        out.pop()
    return out


def _places(name: str, ids: list[str], kept: dict) -> list[str]:
    """placed() for one of Home's lists, kept for the next run. Drawn afresh, an answer still showing goes back
    to about where it was, and whatever was drawn further down goes at once."""
    key = f"_rb_places_{name}"
    prev = [str(p) for p in st.session_state.get(key) or []]
    out = placed(prev, ids, set(kept))
    if out is None:
        out = list(ids)
        for rid in kept:
            if rid not in ids:
                at = next((n for n, p in enumerate(prev) if p.removeprefix(DONE_AT) == rid), len(out))
                out.insert(min(at, len(out)), DONE_AT + rid)
        out = _trim(out + [""] * (len(prev) - len(out)), prev)
    st.session_state[key] = out
    return out


def _answers(name: str, done: answer.Done | None) -> dict:
    """The answers given on one of Home's lists since the last other click, by the row each was given on: one
    after another, each shows in its row's place and nothing moves; the next click that isn't an answer clears
    them all at once."""
    key = f"_rb_answers_{name}"
    kept = dict(st.session_state.get(key) or {}) if done is not None else {}
    if done is not None and done.row is not None:
        kept[str(done.row)] = done
    st.session_state[key] = kept
    return kept


STAFFING = ("instructor", "staff")


def can_offer_now(ctx: ui.Context, event_id: str) -> bool:
    """Whether Open needs could open this shift's Who could cover (?offer=): it's published and still needs an
    instructor or someone on it, and this role may offer that. Volunteer spots don't count: they'd open the
    volunteer pop-up, with nobody to assign. To do's "Find someone" no longer asks it: for one booking it opens
    the Assign pop-up over Home (views/fill.py), for several Open needs on those bookings (?ids=)."""
    ev = ctx.by_id.get(event_id)
    return ev is not None and any(k in STAFFING and rstore.can_offer(ctx.view.role, k)
                                  for k, _ in offers.offerable(ev))


def _hand_of(ctx: ui.Context, t: todo.Todo) -> str:
    """The one person who said "I can take this" on a To do's booking ("Assign Sky L. to …", todo._hands), picked
    when the Assign pop-up opens; "" for any other row, or with several."""
    if not t.key.startswith("hands-") or ctx.store is None:
        return ""
    from . import callout
    up = callout.hands(ctx.store, t.event_ids[0])
    ev = ctx.by_id.get(t.event_ids[0])
    ids = [] if up.empty or ev is None else [
        s for s in dict.fromkeys(up.loc[up["kind"].isin(STAFFING), "staff_id"].astype(str))
        if s not in planning.declined_by(ev) and not planning.on_it(ev, s)]
    return ids[0] if len(ids) == 1 else ""


def open_fill(event_id: str, kind: str = "staff", replaces: str = "", why: str = "", *, page: str = "",
              pick: str = "", hit: str = "", back: str = "") -> None:
    """Fill this booking (views/fill.open_fill) over Home; `back` "todo" when To do opened it, so the pop-up ends
    with Back to To do (B6)."""
    from . import fill
    fill.open_fill(event_id, kind, replaces, why, page=page, pick=pick, hit=hit, back=back)


def _todo_actions(ctx: ui.Context, t: todo.Todo, k: str, spot: tuple) -> None:
    """Where to do it: Pick it up, Confirm and Can't make it right here, or a button to the page that does it.
    What an answer did then shows in this row's place (`spot`: the list, the row and its to-do)."""
    if t.action == "offer":
        offer.pick_up(ctx, t, k, spot)
    elif t.action == "confirm" and t.event_ids and t.event_ids[0] in ctx.by_id:
        answer.buttons(ctx, ctx.by_id[t.event_ids[0]], t.staff_id, k, name=t.title, spot=spot)
    elif t.action == "confirm_all":
        answer.confirm_all(ctx, t.event_ids, t.staff_id, f"{k}-all", spot)
        n = sum(1 for i in t.event_ids if i in ctx.by_id)  # as the button counts them: its words start its name
        ui.name_button(f"{k}-all", f"{answer.confirm_all_label(n)}: {t.title}")
    if t.action == "details" or (t.action in ("confirm", "assign", "offer") and t.event_ids):
        label = t.label if t.action == "details" else "Details"
        heading = t.title if len(t.event_ids) > 1 else ""
        st.button(label, key=f"{k}-see", type="tertiary", icon=":material/open_in_new:",
                  on_click=ui.open_details, args=(list(t.event_ids), PAGE, heading))
        ui.name_button(f"{k}-see", f"{label}: {t.title}")
    if t.action == "assign" and len(t.event_ids) == 1 and ctx.can("assignments") and t.event_ids[0] in ctx.by_id:
        # One booking: the Assign pop-up over Home (views/fill.py), on what it needs now, worked out afresh, the
        # best people first (never someone who said they can't make it); one who said they can take it picked.
        # Several bookings link to Open needs on those very bookings (?ids=, todo._no_instructor).
        from . import assign
        label = t.label or "Find someone"
        st.button(label, key=f"{k}-find", icon=_PAGE_ICONS["needs"], on_click=open_fill,
                  args=(str(t.event_ids[0]),), kwargs={"page": PAGE, "pick": _hand_of(ctx, t), "back": "todo"})
        ui.name_button(f"{k}-find", f"{label}: {t.title}")
    elif t.page and ui.PAGES.get(t.page) is not None and t.action not in ("details", "offer"):
        st.page_link(ui.PAGES[t.page], label=t.label or "Open", icon=_PAGE_ICONS.get(t.page, ":material/arrow_forward:"),
                     query_params=t.params or None)


def _todo_row(ctx: ui.Context, t: todo.Todo, k: str, note: str = "", where: str = "todo") -> None:
    """One thing to do, at least 2.5rem tall: the words, then the buttons (beside them on a wide screen,
    under them on a phone). `k` is the row's own key, from the to-do itself and never its place in the list, so
    it is the same row from one run to the next. `note` (HTML) goes under its words. `where` is the list it is on
    ("todo", or a list of its own such as a volunteer's Spots that need you): an answer given on it shows there."""
    spot = (where, k, t)
    # Today's and late ones get the accent edge (rb_todo_u0); something for information never does.
    edge = 2 if t.info else t.urgency
    with st.container(key=f"rb_todo_u{edge}{'i' if t.info else ''}_{k}", border=True):
        if ui.is_phone():
            st.markdown(_todo_text(t, note), unsafe_allow_html=True)
            with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_todo_act_{k}"):
                _todo_actions(ctx, t, k, spot)
            return
        words_col, act_col = st.columns([3, 2], vertical_alignment="center", gap="small")
        with words_col:
            st.markdown(_todo_text(t, note), unsafe_allow_html=True)
        with act_col, st.container(horizontal=True, gap="small", vertical_alignment="center",
                                   horizontal_alignment="right", key=f"rb_todo_act_{k}"):
            _todo_actions(ctx, t, k, spot)


def _todo_done(ctx: ui.Context, done: answer.Done, slot: str) -> None:
    """What an answer did, in the place of the row it was given on (`slot`, that row's key). Done, it is a row
    of the same look and about the same height: the words with a check, the row's own line of detail (its time
    and place) under them, and its Details where its buttons were. So the answer is where the eye already is and
    the rows below hardly move. One that didn't go through is a line there. Never a toast."""
    if not done.ok:
        st.markdown(answer.done_html(False, done.words), unsafe_allow_html=True)
        return
    t = done.item if isinstance(done.item, todo.Todo) else None
    line = (t.settled or t.detail) if t is not None else ""  # "It's yours" never sits over "needs a volunteer"
    detail = _words(line) if line else ""
    text = (f"<div class='rb-todo'>{icons.icon('ok')}<div class='rb-todo-text'>"
            f"<div>{_words(done.words)}</div>"
            + (f"<div class='rb-todo-meta'>{detail}</div>" if detail else "") + "</div></div>")
    ids = [e for e in t.event_ids if e in ctx.by_id] if t is not None else []
    k = ui.wkey("todo-done", slot, done.words)
    # Each part takes the place of the row's own part at once: Streamlit keeps what a replaced block held until
    # the run ends, so a block drawn where the row's buttons were would show them beside its own for a moment.
    with st.container(key=f"rb_todo_ud_{slot}", border=True):
        if ui.is_phone():  # the words, then Details where the row's buttons were
            st.markdown(text, unsafe_allow_html=True)
            if ids:
                _done_details(t, ids, k)
            else:
                st.empty()
            return
        # The row's own frame: its words, then the column its buttons were in, with Details at its right edge.
        words_col, act_col = st.columns([3, 2], vertical_alignment="center", gap="small")
        with words_col:
            st.markdown(text, unsafe_allow_html=True)
        with act_col:
            st.empty()  # where the row's buttons were: they go at once
            if ids:
                with st.container(horizontal=True, horizontal_alignment="right"):
                    _done_details(t, ids, k)


def _done_details(t: todo.Todo, ids: list[str], k: str) -> None:
    """The answered row's Details, as it had them: what was confirmed or picked up stays one click away."""
    heading = t.title if len(ids) > 1 else ""
    st.button("Details", key=f"{k}-see", type="tertiary", icon=":material/open_in_new:",
              on_click=ui.open_details, args=(ids, PAGE, heading))
    ui.name_button(f"{k}-see", f"Details: {t.title}")


def _todo_panel(ctx: ui.Context, found: list[todo.Todo] | None = None, next_up: bool = True,
                empty_day: date | None = None, rows: int = todo.SHOWN) -> None:
    """What this person has to do, most urgent first: the bottom line, then up to `rows` rows ("Show all"):
    todo.SHOWN, or fewer where a Home asks (a staff member's two, my_day.TODO_ROWS).
    An answer just given (Confirm, Can't make it, Pick it up, No thanks) says what it did in its row's place,
    one after another, until the next other click. One block of its own whose rows keep their places
    (placed()), so an answer redraws only its own row and nothing under it moves into another's place.
    With nothing to do, a staff member or volunteer is told what's next on their schedule, unless the page
    already lists it under the day or Coming up (`next_up` False); with nothing booked either (`empty_day`),
    the one empty state with the next step (_nothing_booked)."""
    found = todo.items(ctx, dismissed=ui.dismissed()) if found is None else found
    done = answer.take_done("todo")
    kept = _answers("todo", done)
    with st.container(key="home_todo_list"):
        ui.section("To do")
        if found:
            st.markdown(f"<p class='rb-todo-sum'>{_words(todo.headline(found))}</p>", unsafe_allow_html=True)
        elif empty_day is not None:
            _nothing_booked(ctx, empty_day)
        else:
            nxt = todo.next_up(ctx) if next_up else ""
            st.markdown(f"<div class='rb-empty-state'>{icons.icon('ok')}<span>Nothing to do. You're all set."
                        + (f"<br><span class='rb-muted'>{html.escape(nxt)}</span>" if nxt else "") + "</span>"
                        + barncat.spot("todo_clear") + "</div>",
                        unsafe_allow_html=True)
        # An answer given somewhere else (no row of its own here) shows above the rows; with none, the place
        # stays, empty.
        if done is not None and done.row is None:
            st.markdown(answer.done_html(done.ok, done.words), unsafe_allow_html=True)
        else:
            st.empty()
        show_all = bool(st.session_state.get(TODO_ALL)) or len(found) <= rows + 1
        keyed: dict[str, todo.Todo] = {}
        seen: dict[str, int] = {}
        for t in found if show_all else found[:rows]:
            seen[t.key] = seen.get(t.key, -1) + 1  # a second row with the same to-do gets keys of its own
            keyed[ui.wkey("todo", t.key, seen[t.key])] = t
        for p in _places("todo", list(keyed), kept):
            if p in keyed:
                d = kept.get(p)  # an answer given on a row that is still here: it didn't go through
                _todo_row(ctx, keyed[p], p, answer.done_html(d.ok, d.words) if d else "")
            elif p.startswith(DONE_AT):
                _todo_done(ctx, kept[p.removeprefix(DONE_AT)], p.removeprefix(DONE_AT))
            else:
                st.empty()
        if len(found) > rows + 1:
            # As many as the headline says ("You have 9 things to do" over "Show all 9", cp3a #48).
            many = len(todo.work(found)) or len(found)
            st.button("Show fewer" if st.session_state.get(TODO_ALL) else f"Show all {many}",
                      key="home_todo_more", on_click=_toggle_all, type="tertiary",
                      icon=":material/expand_less:" if st.session_state.get(TODO_ALL) else ":material/expand_more:")


OFFERS_SHOWN = 5


def _offered(ctx: ui.Context) -> None:
    """A manager's offered shifts that haven't happened yet: where each stands and who took it. A Withdraw
    just clicked says what it did in its row's place (with no offers left, in the list's place). One block of
    its own whose rows keep their places (placed()); with nothing to show, an empty place, so nothing under it
    moves into another's place."""
    found = offer.mine(ctx)
    done = answer.take_done("offered")
    kept = _answers("offered", done)
    if not found and not kept:
        st.session_state.pop("_rb_places_offered", None)
        st.empty()
        return
    with st.container(key="home_offered_list"):
        if found:
            ui.section("Shifts you offered")
        else:
            st.empty()
        keyed = {ui.wkey("offered", b["batch"]): (b, ev) for b, ev in found[:OFFERS_SHOWN]}
        for p in _places("offered", list(keyed), kept):
            if p in keyed:
                b, ev = keyed[p]
                d = kept.get(p)  # a Withdraw that didn't go through
                with st.container(key=f"rb_offer_{p}", horizontal=True, gap="small", vertical_alignment="center"):
                    st.markdown(offer.offer_line(ctx, b, ev, answer.done_html(d.ok, d.words) if d else ""),
                                unsafe_allow_html=True, width="stretch")
                    st.button("Details", key=f"{p}-see", type="tertiary", icon=":material/open_in_new:",
                              on_click=ui.open_details, args=([b["event_id"]], PAGE, ev["title"]))
                    ui.name_button(f"{p}-see", f"Details: {ev['title']}")
                    if b["open"]:
                        offer.withdraw_button(ctx, b, ev, f"{p}-wd", ("offered", p))
            elif p.startswith(DONE_AT):
                d = kept[p.removeprefix(DONE_AT)]
                st.markdown(answer.done_html(d.ok, d.words), unsafe_allow_html=True)
            else:
                st.empty()
        if len(found) > OFFERS_SHOWN:
            st.caption(f"{len(found) - OFFERS_SHOWN} more on Open needs.")


# ---------------------------------------------------------------------------
# One line per program under To do (roundup/overview.py; todo.program_lines picks the programs), and the next
# day's counts: words, each count a button that opens what it counts
# ---------------------------------------------------------------------------
# A count's click comes back through the board's click (ui.board_clicks) like a booking's. A count of conflicts
# carries this mark and a token for an id instead of event ids: its conflicts open in a pop-up (_conflicts_clicked),
# and no rule's key (which names bookings and people) is ever written into the page.
CONF_MARK = "rb-conflicts:"
CONF_SETS = "_rb_home_conf_sets"  # this run's conflict counts: token -> {"day", "keys", "program"}
# Each status's mark before its words, as on every card (roundup/readiness.py): never the color alone.
PART_MARKS = {"no_instructor": readiness.ICONS[readiness.NO_INSTRUCTOR], "need_people": readiness.ICONS[readiness.NEEDS],
              "ready": readiness.ICONS[readiness.READY], "staffing_unknown": readiness.ICONS[readiness.UNKNOWN],
              "conflicts": "\u26a0\ufe0e"}
# The lines' looks: a count is a link-like button (as a name in Who's working), and each count keeps the "·"
# after it on its line, so no line starts with one. The No instructor tile's "N on time off" (_away_css) is
# written for each run beside the tiles' tones.
HOME_CSS = """
ul.rb-plines { list-style:none; margin:.4rem 0 1rem 0; padding:0; }
ul.rb-plines li, p.rb-pline { margin:0 0 .3rem 0; padding:0; line-height:1.55; color:var(--rb-ink); }
p.rb-pline.rb-muted { margin:.4rem 0 1rem 0; color:var(--rb-muted); }
.rb-pl-head { font-weight:700; color:var(--rb-heading); }
.rb-pl-item { white-space:nowrap; }
button.rb-pl { background:none; border:0; margin:0; padding:0; font:inherit; color:var(--rb-link); white-space:normal;
  text-align:left; text-decoration:underline; text-underline-offset:.15em; cursor:pointer; line-height:inherit; }
button.rb-pl:hover { text-decoration-thickness:2px; }
"""


def conflict_token(day: date, program: str, keys) -> str:
    """The id a conflicts count carries into the page in place of the conflicts' own keys."""
    return CONF_MARK + ui.wkey("conflicts", day.isoformat(), program, *keys)


def _part(text: str, ids=(), heading: str = "", mark: str = "", conf: str = "") -> str:
    """One count: a button that opens what it counts (its bookings in Details; with `conf`, a token from
    conflict_token, its conflicts), its status's mark before its words. A count with nothing to open is words.
    HTML, ending before the "·" that follows it."""
    inner = (f"<span aria-hidden='true'>{html.escape(mark)}</span>{ui.NBSP}" if mark else "") \
        + html.escape(ui.keep_counts(text))
    if conf or ids:
        return f"<button type='button' class='rb-pl'{ui.open_attr([conf] if conf else list(ids), heading)}>{inner}</button>"
    return f"<span>{inner}</span>"


def _parts_html(parts: list[str]) -> str:
    """Counts in a row: each keeps the "·" after it on its own line (no line starts with one), and the row wraps
    only between counts."""
    return " ".join(f"<span class='rb-pl-item'>{p}{f'{ui.NBSP}·' if n < len(parts) - 1 else ''}</span>"
                    for n, p in enumerate(parts))


def when_words(day: date, today: date) -> str:
    """What a line says after the program's name: "today", "tomorrow", or nothing (the title says the day)."""
    return "today" if day == today else "tomorrow" if day == today + timedelta(days=1) else ""


# ---------------------------------------------------------------------------
# The day being shown (shared with Calendar and Program schedules)
# ---------------------------------------------------------------------------
def _picked() -> None:
    if st.session_state.get("home_pick"):
        ui.set_day(st.session_state["home_pick"])


# The day pop-over's button shows only its calendar icon; its words, "Go to a day", are for a screen reader (as Help's
# label is on a phone). Every control in the row keeps the 44 px touch rule (access.TARGETS_CSS).
TOOLBAR_CSS = (".st-key-home_pick_pop [data-testid='stPopoverButton'] [data-testid='stMarkdownContainer'] { "
               + access.SR_ONLY + " }\n"
               ".st-key-home_pick_pop [data-testid='stPopoverButton'] div[aria-hidden='true'] { display:none !important; }\n"
               "p.rb-showing { margin:0 !important; color:var(--rb-muted); white-space:nowrap; }")


def day_title(day: date, today: date) -> str:
    """The title of a Home with no program: "Today · Tuesday, December 22", "Tomorrow · …", "Yesterday · …", or the
    day alone."""
    label = "Today · " if day == today else ("Tomorrow · " if day == today + timedelta(days=1) else
                                             ("Yesterday · " if day == today - timedelta(days=1) else ""))
    return f"{label}{day:%A, %B} {day.day}"


def _toolbar(ctx: ui.Context, day: date, title: str = "Home", shown: str = "", *, showing=None) -> None:
    """The title row: the one h1 (the day, "Today · Tuesday, December 22", or `shown`, a program manager's and
    Leadership's program and day, manager_home), a calendar pop-over beside it that picks any day, Help, then ‹ Today ›
    and, with `showing` (a function that draws it), the program picker. The page's name (`title`) is in front of the
    h1's words for screen readers. On a phone the title takes its own line and ‹ Today › and the picker share the
    next."""
    today = ui.today(ctx)
    if st.session_state.get("home_pick") != day:
        st.session_state["home_pick"] = day
    st.html(f"<style>{TOOLBAR_CSS}</style>")
    # A row that wraps (st.columns would stack every button on its own line on a phone).
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="home_toolbar"):
        with page_help.title_row("home_title"):
            st.markdown(ui.page_title(title, page_help.title_words(shown or day_title(day, today))),
                        unsafe_allow_html=True, anchors=False)
            with st.popover("Go to a day", icon=":material/calendar_month:", key="home_pick_pop"):
                st.date_input("Go to a day", value=None, key="home_pick", on_change=_picked, format="MM/DD/YYYY",
                              width=round(180 * ui.text_scale()))
            page_help.button(PAGE)
        st.button("", key="home_prev", on_click=ui.shift_day, args=(-1,), icon=":material/chevron_left:",
                  help="Previous day")
        st.button("Today", key="home_today", on_click=ui.set_day, args=(today,),
                  help=f"Go to {today:%A, %B} {today.day}")
        st.button("", key="home_next", on_click=ui.shift_day, args=(1,), icon=":material/chevron_right:",
                  help="Next day")
        if showing is not None:
            showing()
    ui.had_day_line(ctx, PAGE)  # a fresh visit to a day gone by opens on today, and offers that day once


# ---------------------------------------------------------------------------
# Pieces
# ---------------------------------------------------------------------------


def _items(ctx: ui.Context, conflicts: pd.DataFrame, attention: pd.DataFrame) -> list[dict]:
    """Conflicts first, then things to check: each with a plain cause and a suggested fix."""
    out = []
    if not conflicts.empty:
        rank = {r: i for i, r in enumerate(rules.RULE_URGENCY)}
        conflicts = conflicts.assign(_u=conflicts["rule_id"].map(rank).fillna(99)).sort_values("_u")
    for v in conflicts.to_dict("records"):
        out.append({"kind": "check" if v.get("severity") == "check" else "conflict", "head": v["rule"],
                    "text": v["message"], "fix": v["recommendation"], "ids": list(v["event_ids"]), "key": v["key"],
                    "hit": v})
    for a in attention.to_dict("records"):
        ev = ctx.event(a["event_id"])
        when = "" if ev is None else (" · all day" if ev["all_day"] else f" · {rules.fmt_range(ev['start'], ev['end'])}")
        out.append({"kind": "check", "head": a["reason"], "text": f"{a['title']}{when}",
                    "fix": ui.attention_fix(a["reason"]), "ids": [a["event_id"]], "key": a["event_id"]})
    return out


MORE = "_rb_home_more"  # the day whose "N more on this day" pop-up is open


def on_day(text: str, day: date) -> str:
    """A hit's words without the day already on screen: "(Wed Dec 30, 8:00 AM–3:00 PM)" reads "(8:00 AM–3:00 PM)",
    an all-day booking's "(Wed Dec 30)" reads "(all day)", and "in the Afternoon block on Wed Dec 30; the limit
    is 3" drops "on Wed Dec 30". Another day, and a day in a list of days, stay as they are."""
    label = re.escape(f"{day:%a %b} {day.day}")
    text = re.sub(rf"\({label}, (?=\d{{1,2}}:\d{{2}} [AP]M)", "(", text)
    text = re.sub(rf"\({label}\)", "(all day)", text)
    return re.sub(rf" on {label}(?=;)", "", text)


def _item(it: dict, day: date) -> bool:
    """One thing needing attention in the "more" pop-up: what's wrong, a suggested fix, and Details. Says whether
    Details was clicked: the pop-up then gives way to that booking's details."""
    conflict = it["kind"] == "conflict"
    icon, word, cls = ((icons.icon("warning"), "Conflict", "rb-attn") if conflict
                       else (icons.icon("info"), "To check", "rb-attn rb-attn-check"))
    fix = f"<span class='rb-fix'>Suggested fix: {_words(on_day(it['fix'], day))}</span>" if it["fix"] else ""
    c1, c2 = st.columns([6, 1.3], vertical_alignment="center", gap="small")
    c1.markdown(f"<div class='{cls}'><span class='rb-kind'>{icon} {word}: "
                f"{_words(it['head'])}.</span> {_words(on_day(it['text'], day))}{fix}</div>", unsafe_allow_html=True)
    key = ui.wkey("home-more", it["key"])
    clicked = c2.button("Details", key=key, type="tertiary", icon=":material/open_in_new:")
    ui.name_button(key, f"Details: {it['head']}")
    return clicked


def _close_more() -> None:
    st.session_state.pop(MORE, None)


# The conflicts a count opens (the conflicts tile, a program line's "N conflicts"): {"day": iso, "keys": [...],
# "program": name or ""}. The pop-up lists each one as Needs attention does, so the count is the list's length.
CONFLICTS = "_rb_home_conflicts"


def _open_conflicts(day_iso: str, keys: list[str], program: str = "", title: str = "") -> None:
    """A conflicts count's click: its conflicts in a pop-up (one pop-up at a time). `title`: the pop-up's own words
    over the list, for hits on several days (Lodge's This week); else "N conflicts on <day>". What a click did to
    these hits before (conflicts.JUST) is forgotten, so the pop-up opens on them as they are."""
    from . import conflicts as conflicts_view
    ui._close_details()
    _close_more()
    just = st.session_state.get(conflicts_view.JUST) or {}
    for k in keys:
        just.pop(k, None)
    st.session_state[CONFLICTS] = {"day": day_iso, "keys": list(keys), "program": program, "title": title}


def _close_conflicts() -> None:
    st.session_state.pop(CONFLICTS, None)


def _conflicts_clicked() -> None:
    """A program line's "N conflicts" comes back through the board's click (ui.board_clicks) as a booking would,
    with its token (conflict_token) for an id: it opens its conflicts, never Details."""
    d = st.session_state.get("_rb_dialog")
    ids = list(d.get("ids") or []) if isinstance(d, dict) and d.get("page") == PAGE else []
    if not ids or not str(ids[0]).startswith(CONF_MARK):
        return
    ui._close_details()
    want = (st.session_state.get(CONF_SETS) or {}).get(str(ids[0]).removeprefix(CONF_MARK))
    if want:
        _open_conflicts(want["day"], want["keys"], want.get("program", ""))


def conflicts_heading(n: int, day: date, program: str = "") -> str:
    """The pop-up's heading: '2 conflicts on Thu Dec 24', '1 conflict in Recreation on Thu Dec 24' (counts.conflict_words,
    so Home and Conflicts say a count the same way)."""
    from .. import counts
    return f"{counts.conflict_words(n, program)} on {day:%a %b} {day.day}"


def nothing_left_heading(day: date, title: str = "") -> str:
    """The pop-up's heading once every conflict in it is answered: 'Nothing left to decide on Thu Dec 24' (a list over
    several days, Lodge's This week: 'Nothing left to decide in this list')."""
    return "Nothing left to decide in this list" if title else f"Nothing left to decide on {day:%a %b} {day.day}"


def answered_here(ctx: ui.Context, key: str) -> tuple[dict, dict | None] | None:
    """What a click in the pop-up just did to a hit that has left the list since (decided, fine as booked, or settled
    by a fix), with the hit as it is now (None once a fix settled it): its line is drawn in the hit's place, with Undo,
    Reopen or Withdraw (conflicts._stand_in), so the pop-up never closes under a click. None while the hit is still
    open (its pane says what the click did) or when nothing was clicked."""
    from . import conflicts as conflicts_view
    j = (st.session_state.get(conflicts_view.JUST) or {}).get(key)
    if j is None or j.get("view") != st.session_state.get(conflicts_view.VIEW):
        return None
    v = ctx.violations
    rows = v[v["key"] == key].to_dict("records") if not v.empty else []
    r = conflicts_view._as_item(rows[0], ctx) if rows else None
    if r is not None and r["severity"] not in rules.QUIET and key not in ui.dismissed():
        return None
    return (j, r) if conflicts_view._holds(j, r) else None


@st.dialog("Conflicts", width="large", on_dismiss=_close_conflicts)
def _conflicts_dialog(found: list[dict], day: date, program: str, title: str = "", ctx: ui.Context | None = None
                      ) -> None:
    """Each conflict the count opened, drawn as the Conflicts page draws it (conflicts.hit_pane: what to do, by when
    and who decides, the clash on its strip, the best fix first, then I'm on it and Fine as booked for the roles that
    may give them). One a click took out of the list (answered, or settled by a fix) leaves its line in its place,
    with Undo, Reopen or Withdraw (answered_here); once none is left the heading says so and Close ends it. The
    pop-up is a fragment, so `found` is the last full run's: what each hit is now comes from the fresh Context.
    Without a Context (an old caller), each is a line with Details."""
    if ctx is not None:
        from . import conflicts as conflicts_view
        ctx = ui.fresh(ctx)
        phone = ui.is_phone()
        st.html(conflicts_view.PAGE_CSS)  # the pane's own looks: its by-when, who-decides and rule line spaced apart
        by_key = {it["key"]: it for it in found}
        order = list((st.session_state.get(CONFLICTS) or {}).get("order") or by_key)
        left = {k: a for k in order if (a := answered_here(ctx, k)) is not None}
        shown = [k for k in order if k in left or k in by_key] + [k for k in by_key if k not in order]
        still = sum(1 for k in shown if k not in left)
        ui.subsection(title or conflicts_heading(still, day, program) if still else nothing_left_heading(day, title))
        for n, k in enumerate(shown):
            if n:
                st.divider()
            if k in left:
                conflicts_view._stand_in(*left[k], ctx)
            else:
                it = by_key[k]
                conflicts_view.hit_pane(ctx, it.get("hit") or it, page=PAGE, key=ui.wkey("home-conf", k), phone=phone)
        if not still:
            st.button("Close", key="home-conf-close", on_click=_close_conflicts)
        return
    ui.subsection(title or conflicts_heading(len(found), day, program))
    for it in found:
        if _item(it, day):
            _close_conflicts()  # one pop-up at a time: Details takes its place
            ui.open_details(it["ids"], PAGE, it["head"])
            st.rerun()


def conflicts_opened(ctx: ui.Context, open_conf: pd.DataFrame, keys) -> list[dict]:
    """What a conflicts count opens: each of its conflicts still open, most urgent first (as Needs attention)."""
    v = open_conf[open_conf["key"].isin(set(keys))] if not open_conf.empty else open_conf
    return _items(ctx, v, pd.DataFrame())


def _show_conflicts(ctx: ui.Context, open_conf: pd.DataFrame) -> None:
    """The conflicts pop-up, while it's open and no other pop-up is."""
    want = st.session_state.get(CONFLICTS)
    if not want:
        return
    if ui.pop_up_open() or st.session_state.get(MORE):  # Details or the Assign pop-up: one at a time
        _close_conflicts()
        return
    try:
        day = date.fromisoformat(str(want.get("day")))
    except ValueError:
        _close_conflicts()
        return
    found = conflicts_opened(ctx, open_conf, want.get("keys") or [])
    order = want.setdefault("order", [it["key"] for it in found])  # the pop-up's own order, kept as hits are answered
    if not found and not any(answered_here(ctx, k) for k in order):  # settled since: nothing to show
        _close_conflicts()
        return
    _conflicts_dialog(found, day, str(want.get("program") or ""), str(want.get("title") or ""), ctx=ctx)


DAY_BOX = "rb_hold_home_day"  # the one box the day's picture is drawn in


def day_list(ctx: ui.Context, shown: pd.DataFrame, day: date) -> None:
    """The day as a list (a phone, extra-large text, or "Show schedules as: Lists"), in the day's one box: every
    booking a button you can reach with the Tab key, each opening Details. The box keeps its last height while it is
    drawn again (ui._theme_marker's hold), so nothing under it jumps."""
    with st.container(key=DAY_BOX):
        ui.day_list(shown, day, ctx, PAGE)


def _time_or_days(ev: dict, day: date) -> str:
    if ev["all_day"] or (ev["end"] - ev["start"]) >= pd.Timedelta(hours=14):
        last = (ev["end"] - pd.Timedelta(seconds=1)).date()
        return "all day" if ev["start"].date() == last else f"until {last:%a %b} {last.day}"
    return rules.fmt_range(ev["start"], ev["end"])


def counts_html(tiles: list[dict], day: date, sets: dict) -> str:
    """A day's tiles as one line of counts (the next day's, under the schedule), each opening what it counts as
    its tile does: "Tuesday, December 22: ✕ 1 no instructor, 1 on time off · 2 need people · …". HTML."""
    parts = []
    for t in tiles:
        words = t.get("words") or t["label"]  # a line has room for the long words a tile leaves out
        text, label = f"{t['n']} {words}", f"{words[:1].upper()}{words[1:]}"
        if t.get("keys"):
            keys = list(dict.fromkeys(t["keys"]))
            token = conflict_token(day, "", keys)
            sets[token.removeprefix(CONF_MARK)] = {"day": day.isoformat(), "keys": keys, "program": ""}
            part = _part(text, conf=token)
        else:
            part = _part(text, list(dict.fromkeys(t.get("ids", []))), f"{label} · {day:%a %b} {day.day}")
        away_n = t.get("away") or 0
        parts.append(f"{icons.icon(t['icon'])}{part}" + (f", {away_n}{ui.NBSP}on time off" if away_n else ""))
    return f"<p class='rb-pline'><span class='rb-pl-head'>{day:%A, %B} {day.day}:</span> {_parts_html(parts)}</p>"


def next_day_tiles(ctx: ui.Context, events: pd.DataFrame, nxt: date, open_conf: pd.DataFrame) -> list[dict]:
    """The next day's counts by the same definitions as today's tiles (day_tiles), worked out from the same
    events (`events`: the role's, or the whole center's): each booking once, cancelled ones left out. The approvals
    tile counts what waits today, not a day's, so it isn't one of them."""
    live = rules.active(ctx.fold_ski(ui.on_day(events, nxt)))
    found = needs_mod.open_needs(live, nxt, nxt, needs_for=ctx.needs_of)
    conf = open_conf[open_conf["date"] == nxt] if not open_conf.empty else open_conf
    return day_tiles(ctx, live, conf, found, nxt, events, approvals=False)


# ---------------------------------------------------------------------------
# The numbers for the day (tiles), per role
# ---------------------------------------------------------------------------
def _waiting(ctx: ui.Context) -> dict[str, list]:
    """What waits for this role's yes: the one count To do, Team availability, Assignments and the menu show
    (avail.waiting_for; avail.to_approve is the number), so Home says the same. A role that can't approve
    (store.RIGHTS) has nothing waiting for it."""
    return avail.waiting_for(ctx) if ctx.can("approve") else {}


# What "View as" holds in the sidebar (ui._sidebar_view): kept across the approvals tile's page switch.
_VIEW_KEYS = ("view_role", "view_person", "view_volunteer", ui.MY_PROGRAMS_KEY)


def _go_team(waiting: bool) -> None:
    """The approvals tile's click: open Team availability, on To approve when something waits there. Asked
    for in the click's own callback, the switch happens before Home is drawn again: one run per click.

    A switch carries no widget values to the next page (Streamlit keeps only those the browser sends, and a
    switch sends none), so "View as" fell back to Leadership on the way. Set again here, in the click, they
    carry over."""
    page = ui.PAGES.get("team")
    if page is None:
        return
    for key in _VIEW_KEYS:
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]
    st.switch_page(page, query_params={"tab": "approve"} if waiting else None)


def _tile_button(i: int, t: dict, day: date) -> None:
    """One number of the day, then two or three words (its help says in full what it counts). Clicking it
    opens what it counts: the events (Details), the conflicts (a pop-up listing each), or Team availability for
    the approvals tile (never a dead end)."""
    ids = [str(x) for x in dict.fromkeys(t.get("ids", []))]
    heading = f"{t['label'][:1].upper()}{t['label'][1:]} · {day:%a %b} {day.day}"
    kwargs: dict = {}
    where = ""
    if t.get("page"):
        kwargs, where = {"on_click": _go_team, "args": (bool(t["n"]),)}, "Open Team availability."
    elif t.get("keys"):
        kwargs, where = {"on_click": _open_conflicts, "args": (day.isoformat(), list(t["keys"]))}, "Open the list."
    elif ids:
        kwargs, where = {"on_click": ui.open_details, "args": (ids, PAGE, heading)}, "Open the list."
    # Keyed by its place only: its tone is a rule of its own (ui.tile_tones_css), so a new tone never makes a new tile.
    st.button(f"**{t['n']}** {t['label']}", key=f"rb_kpi_{i}", icon=icons.md(t["icon"]),
              disabled=not kwargs, width="stretch", help=" ".join(x for x in (t.get("help", ""), where) if x) or None,
              **kwargs)


# The most characters a tile's words may take: "vehicles in use", which still fits one line in the narrowest tile
# (four in a row at 1366 px with extra-large text, or at 768 px). Longer words wrap in one tile of the row and not in
# the others, so the row stops lining up. Wide letters count too: "staffing unknown" and "with volunteers" wrapped
# there, so those tiles say "staff unknown" and "filled".
TILE_WORDS_MAX = 15


def _says(n: int, one: str, many: str) -> str:
    """A tile's words after its number, in a real plural: 'vehicle trip' for 1, 'vehicle trips'."""
    return one if n == 1 else many


def _is_lodge(room) -> bool:
    return str(room).lower().startswith("lodge room")


def _booked(rec: dict) -> bool:
    """A booking, never a closure ("CLOSED - MPR2: ..."): a closed room is no room booking or lodge stay."""
    return rec.get("event_type") != rules.CLOSURE


def _lodge_tile(recs: list[dict]) -> dict:
    """Lodge stays on the day, each once; opens them (a stay holding two rooms is one stay, one booking)."""
    lodge_ev = [e for e in recs if _booked(e) and any(_is_lodge(r) for r in e["rooms"])]
    n = len(lodge_ev)
    return {"n": n, "label": _says(n, "lodge stay", "lodge stays"), "icon": "lodge",
            "ids": [e["event_id"] for e in lodge_ev], "help": "Lodge stays on this day (each booking once, however "
                                                             "many rooms it holds)."}


def _them(n: int) -> str:
    """The red tile's help on time off: how many of its lessons have no instructor because of it (never who)."""
    return (f" {n} of them {'has its instructor' if n == 1 else 'have their instructors'} on time off."
            if n else "")


def day_tiles(ctx: ui.Context, day_live: pd.DataFrame, conflicts: pd.DataFrame, found: pd.DataFrame,
              day: date, events: pd.DataFrame | None = None, *, approvals: bool = True) -> list[dict]:
    """The day's numbers for this role, each with the words after it ("label") and what it opens: the events
    ("ids"), the conflicts ("keys", one per conflict), or a page ("page"). Each number is the length of what it
    opens. `events` is what the role looks at (ctx.events when None); `approvals` False leaves out the approvals
    tile (it counts what waits now, not a day's: the next day's counts have no such tile)."""
    role = ctx.view.role
    progs = day_live[day_live["event_type"].isin(C.PROGRAM_EVENT_TYPES)]
    keys = list(dict.fromkeys(conflicts["key"])) if not conflicts.empty else []

    def need_ids(*kinds: str) -> list:
        return list(found.loc[found["kind"].isin(kinds), "event_id"]) if not found.empty else []

    # The same statuses as every card: red = a lesson or program nobody is teaching; orange = short of
    # volunteers, staff or a horse, or a duty or shift with nobody on it (it needs someone, but it isn't a lesson).
    # ctx.status: a row that folds a Salesforce twin in counts the more cautious status of the two, as its card.
    recs = {r["event_id"]: r for r in day_live.to_dict("records")}
    sts = {i: ctx.status(r) for i, r in recs.items()}
    no_one = [i for i, s in sts.items() if s.applies and s.key == readiness.NO_INSTRUCTOR]
    no_inst = [i for i in no_one if recs[i]["event_type"] in todo.TEACH_TYPES]
    # Of those, the ones whose instructors are on time off (away.py's mark): a line under the tile, never a tile.
    n_away = sum(1 for i in no_inst if away.who(recs[i]))
    # Staffing unknown: a lesson (as the program lines count one) nobody is listed on, whose source doesn't say
    # whether it needs someone.
    unknown = [i for i, s in sts.items() if s.applies and s.key == readiness.UNKNOWN and overview.is_lesson(recs[i])]
    vol_ids = ([i for i, s in sts.items() if s.applies and s.key == readiness.NEEDS]
               + [i for i in no_one if i not in no_inst]
               if role != "Volunteer team" else list(dict.fromkeys(need_ids("volunteers"))))
    conf = {"n": len(keys), "label": "conflict" if len(keys) == 1 else "conflicts", "icon": "warning", "keys": keys,
            "tone": "k" if keys else "g", "help": "Double-bookings and other rule conflicts on this day."}
    # Each tile is a number and a word or two, short enough for one line in the narrowest tile (TILE_WORDS_MAX);
    # the help says in full what it counts.
    red = {"n": len(no_inst), "label": "no instructor", "icon": "needs", "ids": no_inst, "away": n_away,
           "tone": "r" if no_inst else "g", "help": "Lessons, programs and trainings on this day with nobody to teach "
                                                    "them yet." + _them(n_away)}
    # The tile is short ("staff unknown"); the next day's line, under the program lines' "staffing unknown", says
    # it in the same words ("words").
    staff_unknown = {"n": len(unknown), "label": "staff unknown", "words": "staffing unknown", "icon": "unknown",
                     "ids": unknown, "tone": "n" if unknown else "g",
                     "help": "Staffing unknown: lessons on this day with nobody listed on them, whose source doesn't "
                             "say whether they need someone (Salesforce never lists ski instructors)."}
    if role == "Volunteer team":
        orange = {"n": len(vol_ids), "label": "to fill", "help": "Bookings on this day still short of volunteers."}
    else:
        orange = {"n": len(vol_ids), "label": "needs people" if len(vol_ids) == 1 else "need people",
                  "help": "Bookings on this day still short of staff, volunteers or a horse, and duties or shifts "
                          "with nobody on them."}
    orange.update({"icon": "volunteer", "ids": vol_ids, "tone": "o" if vol_ids else "g"})
    programs = {"n": len(progs), "label": "booking" if len(progs) == 1 else "bookings", "icon": "date",
                "ids": list(progs["event_id"]), "help": "Programs, groups and lessons on this day."}
    rows = list(recs.values())
    if role == "Volunteer team":
        # Bookings, not people, so each tile opens what it counts: filled is a booking with volunteers on it (a
        # volunteer who picked up a spot in Roundup counts) and no spot left to fill; one still short is to fill.
        short = set(vol_ids)
        filled = [e["event_id"] for e in rows if not bool(e["all_day"]) and e["event_type"] != "time off"
                  and e["event_id"] not in short
                  and ({str(s) for s in e["staff"]} & ctx.volunteer_ids or planning.volunteers_added(e))]
        tiles = [{"n": len(filled), "label": "filled", "icon": "people", "ids": filled,
                  "help": "Bookings on this day with volunteers on them and no volunteer spot left to fill."},
                 orange, programs, conf]
    elif role == "Lodge & operations":
        # Bookings, each once however many vehicles or rooms it holds: each tile opens the bookings it counts.
        veh_ev = [e for e in rows if e["vehicles"]]
        room_ev = [e for e in rows if _booked(e) and any(not _is_lodge(r) for r in e["rooms"])]
        tiles = [_lodge_tile(rows),
                 {"n": len(veh_ev), "label": _says(len(veh_ev), "vehicle trip", "vehicle trips"), "icon": "vehicle",
                  "ids": [e["event_id"] for e in veh_ev], "help": "Bookings on this day that use a vehicle."},
                 {"n": len(room_ev), "label": _says(len(room_ev), "room booking", "room bookings"), "icon": "room",
                  "ids": [e["event_id"] for e in room_ev], "help": "Bookings on this day that use a room outside the "
                                                                   "lodge."},
                 conf]
    elif role == "Group reservations":
        groups = day_live[day_live["event_type"].isin(C.GROUP_EVENT_TYPES)]
        # On hold or requested from this day through the next two weeks: what To do asks them to follow up on.
        held = todo.on_hold(ctx.events if events is None else events, day)
        tiles = [{"n": len(groups), "label": _says(len(groups), "group", "groups"), "icon": "group",
                  "ids": list(groups["event_id"]), "help": "Group bookings on this day."},
                 {"n": len(held), "label": "to follow up", "icon": "waiting",
                  "ids": list(held["event_id"]) if not held.empty else [],
                  "help": f"Bookings on hold or requested from this day through the next {todo.HOLD_DAYS} days: "
                          "the ones To do asks you to follow up on."},
                 _lodge_tile(rows), conf]
    else:
        # A program manager and Leadership: what's wrong first, in the order every card says it, then what waits for
        # their yes (Leadership approves too, Dec 21, 2026). How many lessons each program has is in its line.
        tiles = [red, orange, conf, staff_unknown]
        if approvals:
            asks = _waiting(ctx)
            waiting = avail.to_approve(asks)
            # "3 to approve" whatever it is; which kinds ("1 availability answer and 2 time-off requests") is in
            # its help, and in the line in the rail.
            tiles.append({"n": waiting, "icon": "approve", "label": "to approve",
                          "help": f"{avail.label(asks)}." if waiting else "Nothing is waiting for your approval.",
                          "tone": "a" if waiting else "n", "page": "team" if ui.PAGES.get("team") is not None else ""})
    return tiles


def _away_css(tiles: list[dict]) -> str:
    """"N on time off" under the No instructor tile's words, never a tile of its own (it would count the same
    lessons twice): a rule for the tile's place in the row, written for each run as its tone is, so the tile's
    words stay a number and two words."""
    return "".join(f'.st-key-rb_kpis .st-key-rb_kpi_{i} button p::after {{ content:"{int(t["away"])} on time off"; '
                   "display:block; margin-top:.15rem; font-weight:600; }"
                   for i, t in enumerate(tiles) if t.get("away"))


def _styles(tiles: list[dict]) -> None:
    """Home's own looks for this run, first and in a block of their own that takes no room: the program lines',
    and each tile's tone and line under it, by its place in the row (so each tile is drawn in its tone)."""
    st.html(f"<style>{HOME_CSS}{ui.tile_tones_css([t.get('tone', 'n') for t in tiles], ui.settings().contrast)}"
            f"{_away_css(tiles)}</style>")


def _tiles(tiles: list[dict], day: date) -> None:
    with st.container(key="rb_kpis", horizontal=True):
        for i, t in enumerate(tiles):
            _tile_button(i, t, day)


# ---------------------------------------------------------------------------
# The rail beside the schedule
# ---------------------------------------------------------------------------
def _people_looked_at(ctx: ui.Context) -> set[str] | None:
    """Whose time off the rail counts, as the calendars' time-off entries reach this role (ui.View.scope): My
    programs' staff, the volunteers for the volunteer team, nobody for the lodge and group reservations (their
    pages are rooms, vehicles and groups), everyone (None) otherwise."""
    staff = ctx.snap.staff
    if ctx.view.programs:
        return set(staff.loc[staff["department"].isin(ctx.view.programs), "staff_id"])
    if ctx.view.role == "Volunteer team":
        return set(ctx.volunteer_ids)
    if ctx.view.role in ("Lodge & operations", "Group reservations"):
        return set()
    return None


def duty_off(ctx: ui.Context, day: date, events: pd.DataFrame | None = None, whole: bool = False) -> set[str]:
    """Who the rail counts as off this day (staff ids, never shown; never why): time-off entries in the programs on
    screen (`events`: My programs, or the whole center), time off approved in Roundup for the people this role looks
    at (everyone with "Whole center" on), and anyone a booking on screen counts as away (away.py), so the rail
    agrees with "1 instructor on time off" on a card."""
    shown = ui.on_day(ctx.events if events is None else events, day)
    off = rules.explode_staff(rules.active(shown))
    off = off[off["event_type"] == "time off"] if not off.empty else off
    off_ids = set(off["staff_id"]) if not off.empty else set()
    pool = None if whole else _people_looked_at(ctx)
    off_ids |= {s for s in planning.off_on(ctx.plans, day) if pool is None or s in pool}
    return off_ids | {s for ev in shown.to_dict("records") for s in away.who(ev)}


def manager_words(titles) -> str:
    """The managers on duty as one list in words, each once: "Avery, Casey" (never "Avery; Casey", cp3a #22)."""
    return ", ".join(dict.fromkeys(n for n in (str(t).replace("MOD:", "").strip() for t in titles) if n))


def _rail_duty(ctx: ui.Context, day: date, events: pd.DataFrame | None = None, whole: bool = False) -> None:
    """The manager on duty (for the whole center), who is off, and who is on call, in the programs on screen
    (`events`: My programs, or the whole center): a Recreation manager isn't told about ski flex instructors. For a
    role that assigns, the two ways to cover a gap: Who's free, and Someone called out."""
    everyone = ui.on_day(ctx.snap.events, day)
    mod = everyone[everyone["event_type"] == "MOD"]
    managers = manager_words(mod["title"]) if not mod.empty else ""
    shown = ui.on_day(ctx.events if events is None else events, day)
    n_off = len(duty_off(ctx, day, events, whole))
    oncall = shown[shown["event_type"] == "on call"]
    n_call = len({s for ids in oncall["staff"] for s in ids})
    st.markdown(f"<div class='rb-rail-head'>{icons.icon('staff')}On duty</div>", unsafe_allow_html=True)
    st.markdown(ui._kv([("Manager", managers or "None listed"),
                        ("Time off", ui.plural(n_off, "person", "people") if n_off else "No one"),
                        *([("On call", ui.plural(n_call, "ski flex instructor"))] if n_call else [])]),
                unsafe_allow_html=True)
    for page, label, icon, params in duty_links(ctx, day):
        st.page_link(ui.PAGES[page], label=label, icon=icon, query_params=params)


def duty_links(ctx: ui.Context, day: date) -> list[tuple[str, str, str, dict]]:
    """Under On duty, for a role that assigns (a program manager, Leadership): Who's free on Open needs (?tab=free)
    and Someone called out, both on the day on screen. (page key, label, icon, address)"""
    if not ctx.can("assignments"):
        return []
    found = [("needs", "Who's free", ":material/person_search:", {"tab": "free", "day": day.isoformat()}),
             ("callout", "Someone called out", ":material/person_off:", {"day": day.isoformat()})]
    return [link for link in found if ui.PAGES.get(link[0]) is not None]


def changes_today(ctx: ui.Context) -> int:
    """How many changes you made in Roundup today, one per click: the lines Assignments' Your changes lists under
    Today (views/changes_view.lines_for on changes.mine: the signed-in person's, or with sign-in off this role's in
    My programs). 0 for a role that doesn't plan, with no store, or when the Assignments page isn't there."""
    if not ui.role_plans(ctx.view.role) or ctx.store is None or ui.PAGES.get("assign") is None:
        return 0
    from . import changes_view
    return len(changes_view.lines_for(ctx, changes_view.SPANS[0]))


# ---------------------------------------------------------------------------
# Filters
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# A staff member's or volunteer's own day
# ---------------------------------------------------------------------------
SOON_SHOWN = 8  # Coming up rows before "N more on My schedule"
MINE = "mine"   # the list an answer given on a person's own rows belongs to (answer.take_done)
# A status mark and the word after it ("✓ Ready", "⚠︎ Conflict", "! Needs 2 volunteers"), at the start of a piece.
_MARK_WORD = re.compile(r"(^|(?<=\s))([✕!✓?–]|\u26a0\ufe0e?) ")


def row_label(*parts: str) -> str:
    """A person's row as a button label (Markdown): its parts joined by " · " so that no line starts with the dot,
    nothing is broken inside a time, a date or a name (ui.keep_together), and a status mark stays on the line of
    its word. The same rules as the rows drawn as HTML (_words)."""
    text = ui.keep_together(f"{ui.NBSP}· ".join(p for p in parts if p))
    return _MARK_WORD.sub(lambda m: f"{m.group(1)}{m.group(2)}{ui.NBSP}", text)


def _my_items(ctx: ui.Context, evs: pd.DataFrame, day: date, *, dated: bool = False,
              gone: set[str] | frozenset = frozenset(), done: answer.Done | None = None,
              off: set[str] | frozenset = frozenset(), off_line: str = "", names: bool = True) -> None:
    """Everything a person is on (shifts too), each a button that opens its details; under Coming up
    (`dated`) each starts with its day. Each card shows its status the same way as the Calendar
    (roundup/readiness.py). One they said they can't make (an id in `gone`) stays, muted, saying so, with
    "I can make it after all" while it hasn't started: a tap by mistake is easy to take back. What that answer
    did (`done`) shows in the place its button was, under the row it was given on, as a To do row shows its own.
    A booking in `off` (the person's own time off) carries `off_line` under it ("On your time off: …")."""
    from .my_schedule import supervisor_words
    now = answer.now(ctx) if gone else None
    sid = ctx.view.staff_id
    for n, e in enumerate(evs.to_dict("records")):
        start = pd.Timestamp(e["start"])
        when = _time_or_days(e, start.date() if dated else day)
        when = f"{start:%a %b} {start.day} · {when}" if dated else when
        k = ui.wkey("soon" if dated else "my", day, n, e["event_id"])
        row = f"{'soon' if dated else 'my'}-{e['event_id']}"  # the same row from one run to the next
        said = answer.done_html(done.ok, done.words) if done is not None and done.row == row else ""
        cal = e.get("cal") or "other"
        if e["event_id"] in gone:
            # Grey (the "-sx-" card) and the words say why: never the color alone. Its title in words, as the
            # rows beside it say theirs.
            st.button(row_label(f"**{ui._md(when)}**", "You said you can't make it",
                                ui._md(supervisor_words(ui.title_words(e, ctx)))),
                      key=f"evb-{cal}-c-sx-{k}", on_click=ui.open_details, args=([e["event_id"]], PAGE, e["title"]),
                      width="stretch")
            can = answer.can_answer(ctx, sid) and answer.answerable(e, now)
            if can or said:
                with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_gone_{k}"):
                    if said:  # it didn't go through: why, beside the button to try again (if it hasn't started)
                        st.markdown(said, unsafe_allow_html=True)
                    if can:
                        answer.buttons(ctx, e, sid, f"home-gone-{k}", state="declined", name=answer.words(e),
                                       spot=(MINE, row))
            continue
        status = "" if e["status"] in ("confirmed", "cancelled") else ui.status_text(e["status"])
        # Their own time off just says so, as My schedule does (my_schedule.own_title): never the sheet's own title
        # ("Pat Example OFF"), never a reason.
        text = ("Time off" if str(e.get("event_type") or "") == "time off"
                else supervisor_words(ui.card_text(e, ctx, names=names, named=True)))
        label = row_label(f"**{ui._md(when)}**", status, ui._md(text))
        flag = ui.status_flag(ctx.status(e), e["event_id"] in ctx.conflict_ids)
        st.button(label, key=f"evb-{cal}-{ui.card_flag(e['status'])}-{flag}-{k}",
                  on_click=ui.open_details, args=([e["event_id"]], PAGE, e["title"]), width="stretch")
        if off_line and str(e["event_id"]) in off:
            st.markdown(f"<div class='rb-todo-meta'>{_words(off_line)}</div>", unsafe_allow_html=True)
        if said:
            # "I can make it after all" just now: what it did, where its button was (the same block, so nothing
            # under it moves into another's place).
            with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_gone_{k}"):
                st.markdown(said, unsafe_allow_html=True, width="stretch")


def _with_given_up(evs: pd.DataFrame, gone: pd.DataFrame) -> pd.DataFrame:
    """A person's bookings and the ones they said they can't make, in time order (each once)."""
    if gone.empty:
        return evs.sort_values(["start", "title"])
    both = pd.concat([evs, gone[~gone["event_id"].isin(set(evs["event_id"]))]], ignore_index=True)
    return both.sort_values(["start", "title"])


def _nothing_booked(ctx: ui.Context, day: date) -> None:
    """The one empty state for a person with nothing to do and nothing booked this day or the next 7, with
    the next step: telling Roundup when they're free."""
    nxt = todo.next_up(ctx)
    later = nxt.startswith("Next on your schedule")
    last = day + timedelta(days=7)
    title = f"Nothing booked through {last:%a %b} {last.day}." if later else "Nothing booked yet."
    line = nxt if later else "When you're booked on a lesson or shift, it shows here."
    st.markdown(f"<div class='rb-empty-state'>{icons.icon('date')}<span>{html.escape(title)}"
                f"<br><span class='rb-muted'>{html.escape(line)}</span></span></div>", unsafe_allow_html=True)
    if ui.PAGES.get("my-availability") is not None:
        st.page_link(ui.PAGES["my-availability"], label="Tell us when you're free",
                     icon=_PAGE_ICONS["my-availability"])


def _todo_answer_waiting() -> bool:
    """An answer given on To do (or nowhere in particular) that To do has yet to show: To do is then drawn, so the
    answer shows in its row's place even when nothing is left on the list."""
    found = st.session_state.get(answer.DONE)
    if not found:
        return False
    rest = found[2:]
    spot = rest[0] if rest else None
    return (spot[0] if spot else "todo") == "todo"


def _personal(ctx: ui.Context, *, top=None, keep=None, after_day=None, details: bool = True) -> None:
    """A staff member's or volunteer's own Home: To do, their day, what's coming up. Three hooks (views/my_day.py,
    views/volunteer_day.py), each None by default, when this is drawn exactly as before:
    - top(ctx, day, found) -> bool: drawn after the title (and the check that the person is matched), before To
      do; `found` is the To do list worked out here. True when it drew something.
    - keep(todo) -> bool: which of `found` To do lists (the rest are top's to show).
    - after_day(ctx, day): drawn after the day's rows, before Coming up.
    With hooks, the one "nothing booked" empty state needs nothing kept and nothing drawn by top; when top drew
    something and To do has nothing left to list, To do isn't drawn. With `details` False the caller shows Details
    itself (ui.show_details), after this."""
    day = ui.current_day(ctx)
    today = ui.today(ctx)
    person = ctx.snap.staff[ctx.snap.staff["staff_id"] == ctx.view.staff_id]
    # Not greeted by name when "View as" picked them by number (real data with volunteer names off).
    name = person.iloc[0]["name"] if not person.empty and not ctx.view.hide_name else ""
    first = name.split()[0] if name else ""
    _toolbar(ctx, day, title="My day")
    if not ctx.view.staff_id:
        st.info(UNMATCHED, icon=":material/link_off:")
        return
    sid = ctx.view.staff_id
    mine = rules.active(ui.on_day(ctx.events, day))
    mine = mine[planning.on_mask(mine, sid)]
    soon = rules.active(ui.in_range(ctx.events, day + timedelta(days=1), day + timedelta(days=7)))
    soon = soon[planning.on_mask(soon, sid)].sort_values("start")
    # What they said they can't make: off it now, but still listed (muted) so they can take it back.
    gone = given_up(ctx, sid, day, day + timedelta(days=7))
    gone_day = gone[gone["start"].dt.date <= day] if not gone.empty else gone
    gone_soon = gone[gone["start"].dt.date > day] if not gone.empty else gone
    found = todo.items(ctx, dismissed=ui.dismissed())
    # What "I can make it after all" just did: under the row it was given on, never at the top of To do.
    done = answer.take_done(MINE)
    drew = bool(top(ctx, day, found)) if top is not None else False
    listing = [t for t in found if keep(t)] if keep is not None else found
    if not listing and not drew and mine.empty and soon.empty and gone.empty:
        # Nothing to do and nothing booked: one empty state with the next step, not three in a row.
        _todo_panel(ctx, listing, empty_day=day)
    else:
        later = _with_given_up(soon, gone_soon)
        # What's waiting on them comes first: availability they've been asked for, shifts to confirm. What's
        # next on their schedule is said there only when the page doesn't list it below (under the day, later
        # today, or under Coming up), nor on a card top drew.
        nxt = todo.next_event(ctx)
        listed = set(mine["event_id"]) | set(later.head(SOON_SHOWN)["event_id"])
        if listing or not drew or _todo_answer_waiting():
            _todo_panel(ctx, listing, next_up=not drew and (nxt is None or nxt["event_id"] not in listed))
        else:
            st.empty()  # To do's place, with nothing to list under top's card
        ui.section(f"{'Today' if day == today else f'{day:%A}'}" + (f", {first}" if first and day == today else ""))
        if mine.empty and gone_day.empty:
            st.markdown(f"<div class='rb-empty-state'>{icons.icon('date')}<span>Nothing on your schedule this day."
                        "</span></div>", unsafe_allow_html=True)
        else:
            _my_items(ctx, _with_given_up(mine, gone_day), day, gone=set(gone_day["event_id"]), done=done)
        if after_day is not None:
            after_day(ctx, day)
        ui.section("Coming up")
        if later.empty:
            st.caption("Nothing on your schedule in the next 7 days.")
        else:
            _my_items(ctx, later.head(SOON_SHOWN), day, dated=True, gone=set(gone_soon["event_id"]), done=done)
            if len(later) > SOON_SHOWN:
                st.caption(f"{len(later) - SOON_SHOWN} more on My schedule.")
    if ui.PAGES.get("my") is not None:
        st.page_link(ui.PAGES["my"], label="My schedule", icon=":material/arrow_forward:")
    ui.keep_day_in_address(day)
    if details:
        ui.show_details(ctx, PAGE)


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def home_conflicts(ctx: ui.Context, whole: bool) -> pd.DataFrame:
    """The conflicts still open that Home lists, every day: the role's (ui.active_violations), or with "Whole
    center" on, every program's."""
    if whole and not ctx.violations.empty:
        v = ctx.violations
        return v[(v["severity"] == "conflict") & ~v["key"].isin(ui.dismissed())]
    return ui.active_violations(ctx)


def render(ctx: ui.Context) -> None:
    """Each role to its own Home: a staff member to Now and next (my_day), a volunteer to the spots the volunteer team
    asks them to pick up (volunteer_day), a program manager and Leadership to one program's day (manager_home), Lodge &
    operations to its resource day (lodge_home), Group reservations to its groups day (groups_home), and the volunteer
    team, like any other role, to its own short frame (_team_frame)."""
    role = ctx.view.role
    if role == "Staff member":
        from . import my_day  # it draws with this module's parts, so it imports this one
        my_day.render(ctx)  # Now and next first, then To do, their day and who else is working
        return
    if role == "Volunteer":
        from . import volunteer_day
        volunteer_day.render(ctx)  # the spots the volunteer team asks them to pick up, then their next shift
        return
    from . import manager_home  # manager_home draws with this module's parts, so it imports this one
    if role in manager_home.ROLES:
        manager_home.render(ctx)  # one program at a time, with the Program switcher
        return
    if role == "Lodge & operations":
        from . import lodge_home
        lodge_home.render(ctx)  # rooms, lodge rooms and vehicles as lanes, with This week and Tomorrow beside them
        return
    if role == "Group reservations":
        from . import groups_home
        groups_home.render(ctx)  # each group on site that day, and the holds to follow up
        return
    _team_frame(ctx)


CHANGED_HEAD = "Changed since you looked"


def changed_fold(ctx: ui.Context, day: date, *, key: str, scope_ids=None) -> int:
    """One folded line, "Changed since you looked (N)", only when N > 0 (views/changed.py: Roundup's own changes to
    these bookings, `scope_ids`, every booking when None, since this browser last opened Home); open, the changes as
    the rail listed them, each opening its booking in Details. Nothing when nothing changed. Saves this browser's look
    (seen.mark) either way. In one box that keeps its height while drawn again (rb_hold_changed_<key>). Returns N."""
    from .. import data, seen
    from . import changed  # changed imports nothing from home; imported here as the other Homes are
    since = seen.since(ctx)
    found = changed.changes(ctx, since, scope_ids=scope_ids, now=changed.local(data.mountain_now()).to_pydatetime())
    with st.container(key=f"rb_hold_changed_{key}"):
        if found:
            with st.expander(f"{CHANGED_HEAD} ({len(found)})", icon=":material/history:"):
                body = changed.body_html(ctx, day, since=since, first=seen.first_visit(), scope_ids=scope_ids)
                st.markdown(body.split("</div>", 1)[-1], unsafe_allow_html=True)  # its rail head is the fold's label
        seen.mark(ctx)
    return len(found)


TEAM_SPOTS_ROW = "vol-spots"  # To do's volunteer spots row (todo._volunteer_spots): the team's board lists them


def _team_frame(ctx: ui.Context) -> None:
    """The volunteer team's Home (and any role without one of its own): the title row, the urgent spots to offer and
    its coverage board (team_home.top), then only "Changed since you looked (N)", folded, when something changed.
    Team availability has the team's week and Open needs Who's free: no On duty or Availability here. No tiles."""
    from . import team_home
    day = ui.current_day(ctx)
    _toolbar(ctx, day)
    team_home.top(ctx, day)
    if not (ctx.first_day <= day <= ctx.last_day):
        st.warning(f"The snapshot covers {ctx.first_day:%b} {ctx.first_day.day} – {ctx.last_day:%b} "
                   f"{ctx.last_day.day}, {ctx.last_day.year}; this day may be incomplete.")
    st.html(f"<style>{HOME_CSS}</style>")
    changed_fold(ctx, day, key="team")
    ui.keep_day_in_address(day)
    ui.board_clicks(PAGE)  # once: anything on the boards above opens Details through it
    _conflicts_clicked()
    ui.show_details(ctx, PAGE)
