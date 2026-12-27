"""Open needs: everything that still needs an instructor, staff, volunteers or a horse, and who's free.

Staff asked to spot unstaffed programs and offer help, and managers to re-staff fast when someone
calls out. Each need has one button that opens it and, for staffing, one that lists who could cover
it: people already at work and free first, then people who'd be adding hours, each with what they
have just before and after. A program manager assigns someone from there with the Assign button beside
their name: it goes into Roundup's own plans (Assignments page), never into the calendar or system that owns
the booking. Or offers it: it goes to the top of each person's Home with one button to pick it up, and
the first to confirm gets it (views/offer.py). Volunteer spots go out to the volunteers free then only with the
volunteer team's yes: a program manager or Leadership asks the team to offer one (store.Store.ask_to_offer).
A lesson on the ski sheet lists its own Who could cover (views/ski_cover.py: Same resort, Resort change and
Call list, only people checked off for it), and ?cover=<booking key> (the ski Audit's link for a Salesforce ski
booking that isn't on the ski sheet) opens the same lists for that booking, with how to put it on the sheet.

The ranges are the day, this week (to Sunday), next week (Monday to Sunday) and the next 14 days, and one
plain line says where a source's data stops inside them. Who's free opens on the first of My programs, with
that program's own time blocks; a program manager's Assign button beside a name opens the Assign form on that
person for what's booked then. Behind any pop-up opened for one booking, the page names that booking.

The Volunteers tab is the volunteer team's view (it opens first for them): every volunteer spot still to
fill, once (bookings that ask for volunteers, and the ski team's volunteer shifts), how short each is and how
soon, counted and never named.
"""
from __future__ import annotations

import html
from datetime import date, datetime, time, timedelta

import pandas as pd
import streamlit as st

from .. import calendars, data, icons, offers, planning, skiseason
from .. import config as C
from .. import help as page_help
from .. import needs as needs_mod
from .. import rules, ui
from .. import store as rstore
from . import offer, ski_cover

PAGE = "needs"
RANGE_HELP = "From the day picked at the top. This week runs to Sunday; Next week is the Monday to Sunday after it."
STAFFING = ("instructor", "staff")
NEED_KEYS = ("event_id", "title", "start", "end", "program_code", "kind", "count")
OK, WARN = "✔︎", "⚠︎"  # drawn as text marks, never as emoji
FREE_SHOWN = 8              # people listed before "N more people"
ASK = "needs_free_asg"      # Who's free: whose Assign button was pressed, for what time
ASG = "free-asg"            # the keys of the Assign pop-up's form (assign.assign_form) start with this
PRESET = "_rb_free_asg_preset"
# Where the ski team's volunteer shifts are; a shift is changed on the ski sheet itself, which Roundup only reads.
SKI_SHEETS_LINK = ("Ski & Snowboard on Program schedules (Volunteer shifts tab): change a shift on the ski sheet, "
                   "which Roundup only reads")
FREE_ME = "You're free then. Tell your program manager if you can take it."  # Who's free, to a staff member on it
RESORT_CHANGE = f"resort{ui.NBSP}change"  # on a ski lesson's Who could cover row, never split across two lines
BEST_FIT = f"Best{ui.NBSP}fit"  # the first row of every list of who could do a booking (fixes.rank_people)


def _cover(need: dict) -> None:
    ui._close_details()  # one pop-up at a time
    st.session_state.pop(ASK, None)
    _start_over()
    st.session_state["needs_cover"] = need


def _close_cover() -> None:
    st.session_state.pop("needs_cover", None)
    _start_over()


def _start_over() -> None:
    """Who could cover opens and closes with nothing of the last one in it: no Assign pop-up open, no name's check
    open (views/fill.py), no "Filled" from before."""
    from . import assign, fill
    st.session_state.pop(ui.ASSIGN, None)
    st.session_state.pop(assign.FILLED, None)
    st.session_state.pop(fill.UNDER, None)


def _offer_section(ctx: ui.Context, need: dict) -> None:
    ev = ctx.by_id.get(need["event_id"])
    kind = need.get("kind") or "staff"
    if ev is None or not rstore.can_offer(ctx.view.role, kind):
        return
    # A program manager's or Leadership's volunteer spot goes out only with the volunteer team's yes: they ask.
    ui.section("Volunteer spots" if rstore.needs_sign_off(ctx.view.role, kind) else "Offer it to people")
    offer.offer_form(ctx, ev, kind, int(need.get("count") or 1), key=f"offer-{ui.wkey(need['event_id'], kind)}")


def _hand(ctx: ui.Context, ev, kind: str, key: str) -> None:
    """"I can take this" for a staff member free for a booking that still needs someone and hasn't started
    (callout.hand_up): it tells the program managers, on Home. `kind` "" is the booking's own staffing need."""
    from ..todo import now_for
    from . import callout
    if ev is None or ctx.can("assignments"):
        return
    if pd.Timestamp(ev["start"]) <= pd.Timestamp(now_for(ctx.snap.mode, ui.today(ctx))):
        return  # under way or over: too late to say
    kind = kind if kind in STAFFING else callout.staffing_need(ev)
    if kind and ctx.view.staff_id not in planning.declined_by(ev):
        callout.hand_up(ctx, ev, kind, key)


def _open_form_on(ctx: ui.Context, form: str, event_id: str, staff_id: str) -> None:
    """Open an Assign form (assign.assign_form, keys starting with `form`) on one person. Someone free for the
    time asked about but not for the whole booking is still in it: the form then lists everyone, and its
    check says what the choice would break."""
    from . import assign
    ev = ctx.event(event_id)
    listed = assign._staff_options(ctx, ev, False)[0] if ev is not None else []  # the picker's own list
    st.session_state[f"{form}-all"] = staff_id not in set(listed)
    st.session_state[f"{form}-who"] = staff_id


# fixes.rank_people's people, as a table: with their role in words, level and tier, whether they only assist, where
# they are, and their hours against their limit in the booking's week (the rows say them as the Assign pop-up does).
RANKED = [*needs_mod.FREE_COLUMNS, "why", "rank", "best", "level", "tier", "role_words", "assists", "state", "hours",
          "limit", "week_of"]


def ranked_free(ctx: ui.Context, ev, need: str = "staff") -> pd.DataFrame:
    """Who could cover one booking, in the one order every list of them uses (fixes.rank_people: qualified, free
    for the whole booking, at work then, usual hours, fewest hours, My programs), the first marked as the best fit.
    Never who said they can't make it, nor anyone on time off, nor a volunteer. In the place of someone on it who
    is on time off then (fixes.need_of), as Details' Free then and the Assign pop-up rank them."""
    from .. import fixes
    from . import fill
    swap = next((n["replaces"] for n in fill.needs_here(ctx, ev) if n["kind"] in STAFFING and n["replaces"]), "")
    found = fixes.rank_people(dict(ev), ctx.snap.events, ctx.snap.staff, ctx.plans, need=need,
                              mine=ctx.view.programs, instead_of=swap)
    return pd.DataFrame(found, columns=RANKED) if found else pd.DataFrame(columns=RANKED)


@st.dialog("Who could cover", width="large", on_dismiss=_close_cover)
def _cover_dialog(ctx: ui.Context, need: dict) -> None:
    ctx = ui.fresh(ctx)  # after an assignment or an offer saved here, the pop-up shows it
    start, end = pd.Timestamp(need["start"]), pd.Timestamp(need["end"])
    ui.subsection(ui.keep_together(f"{need['title']} · {start:%a %b} {start.day}, {rules.fmt_range(start, end)}"))
    if need.get("booking_key"):  # a Salesforce ski booking that isn't on the ski sheet (?cover=): no buttons
        ski_cover.panel(ctx, ski_cover.spec_of_booking(ctx, need["booking_key"]), None, heading=False)
        return
    ev = ctx.by_id.get(need["event_id"])
    if ski_cover.is_sheet_lesson(ctx, ev):
        _ski_cover(ctx, need, ev)
        return
    code = str(need.get("program_code") or "").split("/")[0]  # whose team it draws on (needs.who_words)
    free = ranked_free(ctx, ev, need.get("kind") or "staff") if ev is not None else \
        needs_mod.who_is_free(ctx.snap.events, ctx.snap.staff, start, end, code, ctx.plans)
    can = ctx.can("assignments")
    form = f"cover-asg-{need['event_id']}"
    if can and _filled_here(ctx, ev):  # filled here: "Filled" and what was done, never "N people are free then"
        _offer_section(ctx, need)
        return
    if can and not free.empty:  # who said "I can take this", marked so (callout.hand_up), never moved up the list
        from . import callout
        up = callout.hands(ctx.store, need["event_id"])
        up = set(up.loc[up["kind"].isin(STAFFING), "staff_id"]) if not up.empty else set()
        free = free.assign(hand=free["staff_id"].isin(up))
    # Assign beside a name opens the check under that name, with their day and the Assign form's buttons.
    on_assign, under = _assign_under(ctx, ev, f"cover-{need['event_id']}") if can else (None, None)
    _free_table(free, f"cover-{need['event_id']}", code, can, ctx.levels, target=need["title"],
                on_assign=on_assign, me=ctx.view.staff_id,
                me_then=lambda: _hand(ctx, ev, need.get("kind") or "staff", "cover"), under=under)
    if can:
        from . import assign
        ui.section("Assign someone")
        assign.assign_form(ctx, need["event_id"], "staff", key=form)
    _offer_section(ctx, need)


def _assign_under(ctx: ui.Context, ev, list_key: str):
    """(Assign beside a name, what is drawn under each name) for a list of who could cover `ev`: Assign opens the
    check under that name (views/fill.confirm_under: their day with this booking dotted in, what putting them on it
    breaks, Assign and publish and Save as a draft), taking the place of someone on it on time off then
    (fixes.need_of). (None, None) without the booking."""
    from . import fill
    if ev is None:
        return None, None
    need = next((n for n in fill.needs_here(ctx, ev) if n["kind"] in STAFFING), None)
    repl = need["replaces"] if need is not None else ""

    def under(staff_id: str) -> None:
        if fill.under_for(list_key) == staff_id:
            fill.confirm_under(ctx, ev, staff_id, list_key, replaces=repl)
    return (lambda sid: fill.open_under(list_key, sid)), under


def _filled_here(ctx: ui.Context, ev) -> bool:
    """What a save under a name in this pop-up did (views/fill.filled_block: the done line and Undo, or Undo's own
    line). True when the booking needs no one now: "Filled" then stands in the list's place."""
    from . import fill
    if ev is None:
        return False
    still = any(k in STAFFING for k, _, _ in ctx.needs_of(ctx.by_id.get(ev["event_id"], ev)))
    # Undo only: a link to another page would leave this pop-up open behind it, to come back to.
    return fill.filled_block(ctx, ev, PAGE, heading=not still, links=False) and not still


def _ski_cover(ctx: ui.Context, need: dict, ev: dict) -> None:
    """Who could cover a lesson on the ski sheet: its three lists (views/ski_cover.panel), Assign beside each name
    opening the check under that name (views/fill.confirm_under), then the Assign form and the offer, to the same
    people."""
    eid = str(need["event_id"])
    can = ctx.can("assignments")
    form = f"cover-asg-{eid}"
    if can and _filled_here(ctx, ev):  # filled here: "Filled" and what was done, never the lists again
        _offer_section(ctx, need)
        return
    on_assign, under = _assign_under(ctx, ev, f"cover-{eid}") if can else (None, None)
    ski_cover.panel(ctx, ski_cover.spec_of(ctx, ev), ev, key=f"cover-{eid}", heading=False,
                    on_assign=on_assign, under=under,
                    me=ctx.view.staff_id, me_then=lambda: _hand(ctx, ev, need.get("kind") or "staff", "cover"))
    if can:
        from . import assign
        ui.section("Assign someone")
        assign.assign_form(ctx, eid, "staff", key=form)
    _offer_section(ctx, need)


@st.dialog("Offer to volunteers", width="large", on_dismiss=_close_cover)
def _volunteer_dialog(ctx: ui.Context, need: dict) -> None:
    _volunteer_body(ctx, need)


@st.dialog("Ask the volunteer team", width="large", on_dismiss=_close_cover)
def _ask_team_dialog(ctx: ui.Context, need: dict) -> None:
    """The same pop-up for a role whose volunteer offer waits for the volunteer team's yes (store.needs_sign_off):
    a program manager or Leadership asks the team, so its title says so."""
    _volunteer_body(ctx, need)


def _volunteer_body(ctx: ui.Context, need: dict) -> None:
    ctx = ui.fresh(ctx)  # after an offer saved here, the pop-up shows it
    start, end = pd.Timestamp(need["start"]), pd.Timestamp(need["end"])
    n = int(need.get("count") or 1)
    ui.subsection(ui.keep_together(f"{need['title']} · {start:%a %b} {start.day}, {rules.fmt_range(start, end)}"))
    if rstore.needs_sign_off(ctx.view.role, "volunteers"):  # the volunteer team decides what goes out (offer.py)
        # The pop-up's title and the button under it ask the team, and the ask says who decides (offer._ask_form):
        # this only counts the spots.
        st.caption(f"{ui.plural(n, 'spot')} open. HandsOn Connect stays the place volunteers sign up for everything "
                   "else.")
    else:
        st.caption(f"{ui.plural(n, 'more volunteer')} needed. Volunteers free then (nothing else on, no time off) "
                   "can be asked here; HandsOn Connect stays the place volunteers sign up for everything else.")
    _helpers_offer(ctx, need, n)
    _offer_section(ctx, need)


def helpers_up(ctx: ui.Context, ev) -> list[str]:
    """The volunteers who said "I can help" on this booking's volunteer spots (callout.hand_up), still free then
    and not asked yet: ids, never shown."""
    from . import callout
    up = callout.hands(ctx.store, ev["event_id"])
    up = list(dict.fromkeys(up.loc[up["kind"] == "volunteers", "staff_id"])) if not up.empty else []
    if not up:
        return []
    free = set(offers.free_volunteers(ctx.snap.events, ctx.snap.staff, ev["start"], ev["end"], ctx.plans,
                                      skip=offers.decliners(ev, ctx.plans)))
    asked = set(offers.asked(ctx.plans, ev["event_id"], "volunteers"))
    return [s for s in up if s in free and s not in asked]


def _offer_helpers(ctx: ui.Context, event_id: str, ids: list[str], spots: int, words: str) -> None:
    """The volunteer team offers the spot to the volunteers who said they can help (its yes, store.sign_off): it's
    at the top of their Home, to pick up."""
    from . import answer
    try:
        batch = ctx.store.sign_off(ctx.view.role, event_id, ids, kind="volunteers", spots=spots,
                                   summary=f"Offered {words} to {ui.plural(len(ids), 'volunteer')} who can help")
    except rstore.NotAllowed as e:
        answer.say(False, str(e))
        return
    if batch:
        answer.say(True, f"Offered {words} to {ui.plural(len(ids), 'volunteer')} who said they can help. It's at "
                         "the top of their Home now; the first to confirm gets it.")


def _helpers_offer(ctx: ui.Context, need: dict, n: int) -> None:
    """How many volunteers said they can help with this spot (counted, never named) and, for the volunteer team,
    one button to offer it to them. A role whose volunteer offer waits for the team (rstore.needs_sign_off) gets
    the count only: its one button, "Ask the volunteer team to offer it", is under it (offer.offer_form), and the
    team sees who can help when it decides."""
    ev = ctx.by_id.get(need["event_id"])
    if ev is None or not rstore.can_offer(ctx.view.role, "volunteers") or offers.is_draft(ev):
        return
    up = helpers_up(ctx, ev)
    if not up:
        return
    them = ("the volunteer who said they can help" if len(up) == 1
            else f"the {len(up)} volunteers who said they can help")
    st.markdown(f"<div class='rb-note'>{icons.icon('volunteer')}<span>"
                f"{html.escape(ui.plural(len(up), 'volunteer') + (' says' if len(up) == 1 else ' say'))} they can "
                "help, and nothing else is on for them then.</span></div>", unsafe_allow_html=True)
    if not ctx.can("sign_off"):
        return
    k = f"helpers-{ui.wkey(need['event_id'])}"
    words = f"{ev['title']}, {pd.Timestamp(ev['start']):%a %b} {pd.Timestamp(ev['start']).day}"
    st.button(f"Offer it to {them}", key=k, type="primary", icon=":material/campaign:", on_click=_offer_helpers,
              args=(ctx, str(ev["event_id"]), up, max(1, int(n or 1)), words))
    ui.name_button(k, f"Offer {words} to {them}")


def _offer_from_address(ctx: ui.Context) -> None:
    """?offer=<event id> (the "Offer this shift" link in an event's details) opens its offer pop-up once. The
    link is followed from Details, which may have been opened on this page: it closes, so only the offer is open."""
    want = st.query_params.get("offer")
    if not want:
        return
    del st.query_params["offer"]
    ev = ctx.by_id.get(want)
    kinds = [(k, n) for k, n in offers.offerable(ev) if rstore.can_offer(ctx.view.role, k)] if ev is not None else []
    if kinds:
        _cover({"event_id": ev["event_id"], "title": ev["title"], "start": ev["start"], "end": ev["end"],
                "program_code": offers.code_of(ev), "kind": kinds[0][0], "count": kinds[0][1]})


def _cover_from_address(ctx: ui.Context) -> None:
    """?cover=<booking key> (the ski Audit's link for a Salesforce ski booking that isn't on the ski sheet) opens
    Who could cover for that booking once, as ?offer= opens its pop-up: Details, if open, closes first."""
    want = st.query_params.get("cover")
    if not want:
        return
    del st.query_params["cover"]
    need = ski_cover.booking_need(ctx, want)
    if need is not None:
        _cover(need)


# ---------------------------------------------------------------------------
# Who's free: assign from the list
# ---------------------------------------------------------------------------
def _ask_assign(staff_id: str, start, end, choice: str) -> None:
    """An Assign button beside a name in Who's free: the Assign pop-up opens on that person."""
    ui._close_details()  # one pop-up at a time
    st.session_state.pop(ui.ASSIGN, None)
    st.session_state.pop("needs_cover", None)
    for k in [k for k in st.session_state if isinstance(k, str) and (k.startswith(ASG + "-") or k == PRESET)]:
        del st.session_state[k]  # an earlier pick in the pop-up would override this one
    st.session_state[ASK] = {"staff_id": staff_id, "start": start, "end": end, "choice": choice}


def _close_assign() -> None:
    st.session_state.pop(ASK, None)
    st.session_state.pop(PRESET, None)


def _preset(ctx: ui.Context, event_id: str, staff_id: str) -> None:
    """Open the pop-up's Assign form on the person picked, once per booking (after that the choice is the
    planner's)."""
    if st.session_state.get(PRESET) == (event_id, staff_id):
        return
    st.session_state[PRESET] = (event_id, staff_id)
    _open_form_on(ctx, ASG, event_id, staff_id)


NOTHING_THEN = "Nothing then needs anyone"  # Who's free > Assign, when what's booked then has everyone it needs


def _in_choice(found: pd.DataFrame, choice: str) -> pd.DataFrame:
    """Open needs in the program or department picked on Who's free (any program: all of them)."""
    if found.empty or not choice:
        return found
    if choice in C.PROGRAMS:
        return found[found["program_code"].fillna("").astype(str).str.split("/").apply(lambda codes: choice in codes)]
    return found[found["department"] == choice] if choice in C.DEPARTMENTS else found


def next_need(ctx: ui.Context, start, choice: str, skip=()) -> dict | None:
    """The next booking that day, from `start` on, in the program picked, that still needs an instructor or staff
    and can be offered (Who could cover opens on it from Open needs' ?offer=), or None."""
    start = pd.Timestamp(start)
    day = start.date()
    found = needs_mod.open_needs(ctx.fold_ski(ui.in_range(ctx.snap.events, day, day)), day, day,
                                 needs_for=ctx.needs_of)
    found = _in_choice(found[found["kind"].isin(STAFFING) & (found["start"] >= start)
                             & ~found["event_id"].isin(list(skip))], choice)
    for need in found.to_dict("records"):
        ev = ctx.by_id.get(need["event_id"])
        if ev is not None and any(k in STAFFING and rstore.can_offer(ctx.view.role, k) for k, _ in offers.offerable(ev)):
            return need
    return None


def _nothing_then(ctx: ui.Context, start, choice: str, skip) -> None:
    """Who's free > Assign when nothing booked then needs anyone: say so, and open the next need that day in the
    program (its Who could cover, through Open needs' ?offer=), so the click isn't a dead end."""
    st.markdown(f"<div class='rb-ok'>{OK} {html.escape(NOTHING_THEN)}: what's booked then has everyone it needs."
                "</div>", unsafe_allow_html=True)
    need = next_need(ctx, start, choice, skip)
    where = "" if choice in ("", needs_mod.ANY_PROGRAM) else f" in {needs_mod.program_label(choice)}"
    if need is None or ui.PAGES.get(PAGE) is None:
        st.caption(f"Nothing later that day{where} needs anyone either.")
        return
    at = pd.Timestamp(need["start"])
    st.page_link(ui.PAGES[PAGE], icon=":material/person_search:",
                 label=ui.keep_together(f"Next that day{where}: {need['title']} at {rules.fmt_time(at)}, "
                                        f"{needs_mod.KINDS[need['kind']]['one']}. Who could cover it"),
                 query_params={"offer": str(need["event_id"]), "day": at.date().isoformat()})


@st.dialog("Assign", width="large", on_dismiss=_close_assign)
def _assign_dialog(ctx: ui.Context, asked: dict) -> None:
    """Who's free > Assign: the Assign form on the person picked, for a booking then that still needs an instructor
    or staff (what's booked then with everyone it needs isn't offered); with none, NOTHING_THEN and the next need."""
    from . import assign
    ctx = ui.fresh(ctx)  # after a save here, the pop-up shows the schedule with it in
    sid = asked["staff_id"]
    name = ctx.staff_name(sid)
    start, end = pd.Timestamp(asked["start"]), pd.Timestamp(asked["end"])
    when = f"{start:%a %b} {start.day}, {rules.fmt_range(start, end)}"
    choice = asked.get("choice") or ""
    booked = needs_mod.bookings_at(ctx.fold_ski(ctx.snap.events), start, end, choice, needs_for=ctx.needs_of)
    # Never a booking they said they can't make: put back on it, they'd come straight off again.
    said_no = [e for e in booked["event_id"] if sid in offers.decliners(ctx.by_id.get(e, {"event_id": e}), ctx.plans)]
    needing = booked[booked["need"] != ""]
    targets = needing[~needing["event_id"].isin(said_no)]
    # The booking the form is on stays while the pop-up is open: just filled here, it needs no one now, and its
    # form says what the click did where the buttons were.
    preset = st.session_state.get(PRESET)
    kept = str(preset[0]) if preset and preset[1] == sid else ""
    if kept and kept not in set(targets["event_id"]) and kept in set(booked["event_id"]) and kept not in said_no:
        targets = pd.concat([booked[booked["event_id"] == kept], targets], ignore_index=True)
    if targets.empty:
        if booked.empty:
            st.info(f"Nothing is booked {when} any more, so there's nothing to assign {name} to.")
        elif not needing.empty:
            st.info(f"{name} said they can't make what still needs someone {when}, so there's nothing to assign "
                    "them to then.")
        else:
            _nothing_then(ctx, start, choice, set(booked["event_id"]))
        return
    labels = {r["event_id"]: " · ".join(x for x in (r["title"], rules.fmt_range(r["start"], r["end"]), r["need"]) if x)
              for r in targets.to_dict("records")}
    ids = list(labels)
    eid = ids[0] if len(ids) == 1 else st.selectbox(
        f"Assign {name} to", ids, format_func=labels.get, key=f"{ASG}-to",
        help=f"What's booked {when} in the program picked that still needs someone.")
    _preset(ctx, eid, sid)
    assign.assign_form(ctx, eid, "staff", key=ASG)


def person_html(p: dict, levels: dict | None = None, brief: bool = False) -> str:
    """One person's words: name and level, where they are (in words), role, hours this week, what's just before
    and after. HTML. Lines wrap where they read well (ui.soft_breaks: after a slash between names, never inside
    a time), so nothing runs off a phone's screen or splits a word. `brief` (a role that doesn't plan): the name
    and "Already at work" or "Free then" only, never a colleague's hours, level or other bookings. Someone on a
    ski lesson's Who could cover (views/ski_cover) also has their week's lessons ("1 equipment lesson · 4 lessons
    this week"), and "resort change" when taking it means one."""
    if brief:
        return (f"<div class='rb-todo'>{icons.icon('ok' if p['status'] == needs_mod.AT_WORK else 'time')}"
                f"<div class='rb-todo-text'><div class='rb-todo-title'>{ui.soft_breaks(html.escape(p['name']))}</div>"
                f"<div class='rb-todo-meta'><span class='rb-todo-when'>"
                f"{'Already at work' if p['status'] == needs_mod.AT_WORK else 'Free then'}</span></div></div></div>")
    from .. import fixes
    level = (levels or {}).get(p["staff_id"], "")
    head = " · ".join(x for x in (p["name"], level) if x)
    role = str(p["role"] or "").capitalize()
    role = f"{role}{ui.NBSP}· assists" if p.get("assists") in (True,) else role  # an intern on a lesson assists
    who = ", ".join(x for x in (role, str(p["department"] or "")) if x)
    dot = f"{ui.NBSP}· "  # each "·" stays with the words before it: no line of a row starts with one
    week_of = p.get("week_of")
    hours = (fixes.hours_words(p) if week_of is not None and not (isinstance(week_of, float) and pd.isna(week_of))
             else f"{p['hours_this_week']:g} h this week")  # the booking's week named, as the Assign pop-up says it
    facts = dot.join(x for x in (who, hours, p["usual"]) if x)
    around = dot.join(x for x in (f"Before: {p['before']}" if p["before"] else "",
                                  f"After: {p['after']}" if p["after"] else "") if x)
    marks = [w for w, on in ((BEST_FIT, p.get("best") in (True,)), ("Said they can take it", p.get("hand") in (True,)))
             if on]  # the first of fixes.rank_people's one order; a hand up (callout.hand_up)
    hand = ("<div class='rb-todo-meta'>" + dot.join(f"<span class='rb-todo-when'>{w}</span>" for w in marks)
            + "</div>" if marks else "")
    ski = (dot.join(x for x in (str(p.get("words") or ""), RESORT_CHANGE if p["list"] == "resort_change" else "")
                      if x) if p.get("list") in ski_cover.LIST_WORDS else "")
    return (f"<div class='rb-todo'>{icons.icon('ok' if p['status'] == needs_mod.AT_WORK else 'time')}"
            f"<div class='rb-todo-text'><div class='rb-todo-title'>{ui.soft_breaks(html.escape(head))}</div>{hand}"
            f"<div class='rb-todo-meta'><span class='rb-todo-when'>{html.escape(p['status'])}</span>{dot}"
            f"{ui.soft_breaks(html.escape(facts))}</div>"
            + (f"<div class='rb-todo-meta'>{html.escape(ui.keep_counts(ski))}</div>" if ski else "")
            + (f"<div class='rb-todo-meta'>{ui.soft_breaks(html.escape(around))}</div>" if around else "")
            + "</div></div>")


def _person_row(p: dict, key: str, levels: dict | None, on_assign, target: str, brief: bool = False,
                under=None) -> None:
    """One person (person_html), with Assign beside them when `on_assign` is given, and `under(staff_id)` drawn
    right under them (views/fill.confirm_under, when their Assign is open)."""
    text = person_html(p, levels, brief)
    if on_assign is None:
        st.markdown(text, unsafe_allow_html=True)
        return
    c1, c2 = st.columns([5, 1.25], vertical_alignment="center", gap="small")
    c1.markdown(text, unsafe_allow_html=True)
    k = ui.wkey(key, "assign", p["staff_id"])
    c2.button("Assign", key=k, icon=":material/person_add:", on_click=on_assign, args=(p["staff_id"],))
    ui.name_button(k, f"Assign {p['name']}" + (f" to {target}" if target else ""))
    if under is not None:
        under(str(p["staff_id"]))


def free_words(n: int, who: str, at_work: int) -> str:
    """The answer above Who's free: how many are free, and whom to ask first. "1 already at work. Ask them
    first", never "0 already at work. Ask them first"."""
    if at_work:
        first = f"{at_work} already at work. Ask them first: it adds no hours"
    elif n == 1:
        first = "they aren't at work already, so it would add hours"
    else:
        first = "none of them is at work already, so any of them would add hours"
    return f"{ui.plural(n, 'person', 'people')} {who} {'is' if n == 1 else 'are'} free then; {first}."


def _free_table(free: pd.DataFrame, key: str, code: str = "", can_assign: bool = False,
                levels: dict | None = None, on_assign=None, target: str = "", me: str = "", me_then=None,
                under=None) -> None:
    """Who's free, one row per person (people already at work first), in words that fit any screen. With
    `on_assign`, each row has an Assign button (it gets the person's staff_id). A role that doesn't assign sees
    names only (person_html's `brief`), and `me`, the person viewing, is told first when they're free then, with
    `me_then` drawn right under it (their "I can take this")."""
    who = needs_mod.who_words(code)
    if free.empty:
        st.markdown(f"<div class='rb-attn'>No one {html.escape(who)} is free then without breaking a staff rule "
                    "(hours, days off, or another booking).</div>", unsafe_allow_html=True)
        return
    if not can_assign and me and me in set(free["staff_id"]):
        st.markdown(f"<div class='rb-note'>{icons.icon('info')}<span>{html.escape(FREE_ME)}</span></div>",
                    unsafe_allow_html=True)
        if me_then is not None:
            me_then()
    at_work = int((free["status"] == needs_mod.AT_WORK).sum())
    n = len(free)
    head = (free_words(n, who, at_work) if can_assign
            else f"{ui.plural(n, 'person', 'people')} {who} {'is' if n == 1 else 'are'} free then.")
    st.caption(head + " Volunteers aren't listed: the volunteer team finds volunteer "
               "cover in HandsOn Connect. "
               + (("Assign beside a name shows their day and what putting them on it breaks, right under them: "
                   if under is not None else "Assign beside a name opens the Assign form on them: ")
                  + "Assign and publish puts them on everyone's Home and the TV board at once, or save it as a draft "
                    "to publish later. Neither changes Outlook or Salesforce."
                  if on_assign else "" if can_assign else "Program managers and Leadership can assign someone in "
                                                          "Roundup; Outlook and Salesforce change only in those "
                                                          "systems."))
    rows = free.to_dict("records")
    for p in rows[:FREE_SHOWN]:
        _person_row(p, key, levels, on_assign, target, brief=not can_assign, under=under)
    if len(rows) > FREE_SHOWN:
        with st.expander(ui.plural(len(rows) - FREE_SHOWN, "more person", "more people")):
            for p in rows[FREE_SHOWN:]:
                _person_row(p, key, levels, on_assign, target, brief=not can_assign, under=under)


def _span(first: date, last: date) -> str:
    """'Wed Dec 16' or 'Wed Dec 16 to Sun Dec 20'."""
    one = f"{first:%a %b} {first.day}"
    return one if first == last else f"{one} to {last:%a %b} {last.day}"


def _stops_line(ctx: ui.Context, keys: tuple[str, ...], last: date) -> None:
    """One plain line when the days shown reach past where one of these sources' data stops, in the words
    Program schedules uses (data.where_data_stops)."""
    line = data.where_data_stops(ctx.snap, keys, last)
    if line:
        st.markdown(f"<div class='rb-note'>{icons.icon('info')}<span>{html.escape(line)}</span></div>",
                    unsafe_allow_html=True)


def _need_row(ctx: ui.Context, need: dict, i: int) -> None:
    k = needs_mod.KINDS[need["kind"]]
    start, end = need["start"], need["end"]
    when = "all day" if (end - start) >= pd.Timedelta(hours=14) else rules.fmt_range(start, end)
    cal = ctx.event(need["event_id"])
    chip = ui.cal_chip(cal["cal"]) if cal is not None and cal.get("cal") else ""
    c1, c2, c3 = st.columns([6, 1.3, 1.6], vertical_alignment="center", gap="small")
    waiting = offers.asked(ctx.plans, need["event_id"], need["kind"])
    offered = f" · Offered to {ui.plural(len(waiting), 'person', 'people')}, waiting" if waiting else ""
    c1.markdown(f"<div class='rb-attn {'rb-attn-needs' if need['kind'] in STAFFING else 'rb-attn-check'}'>"
                f"<span class='rb-kind'>{icons.icon(k['icon'])} {html.escape(k['head'])}:</span> "
                f"{html.escape(need['title'])} · {html.escape(when)} {chip}"
                f"<span class='rb-fix'>{html.escape(need['detail'] + offered)}</span></div>", unsafe_allow_html=True)
    left = [s for s in planning.declined_by(cal) if s not in ctx.volunteer_ids] if cal is not None else []
    if left and need["kind"] in STAFFING and ctx.can("assignments") and ui.PAGES.get("callout") is not None:
        # Someone called out: every shift of theirs from that day, to mark them out of and cover (views/callout.py).
        who = ui.name_or_someone(ctx, left[0])
        c1.page_link(ui.PAGES["callout"], label=f"{who[:1].upper() + who[1:]}'s other shifts",
                     icon=":material/person_off:", query_params={"person": left[0], "day": start.date().isoformat()})
    key = ui.wkey("need-d", need["event_id"], need["kind"], i)
    c2.button("Details", key=key, type="tertiary", icon=":material/open_in_new:",
              on_click=ui.open_details, args=([need["event_id"]], PAGE, need["title"]))
    ui.name_button(key, f"Details: {need['title']}")
    # The need's own kind and count go along, so an instructor need is offered as one.
    args = ({k2: need[k2] for k2 in NEED_KEYS},)
    if need["kind"] in STAFFING:
        key = ui.wkey("need-c", need["event_id"], i)
        c3.button("Who could cover", key=key, type="tertiary", icon=":material/person_search:",
                  on_click=_cover, args=args)
        ui.name_button(key, f"Who could cover: {need['title']}")
    elif need["kind"] == "horse" and ctx.can("assignments") and cal is not None:
        from . import assign
        key = ui.wkey("need-h", need["event_id"], i)
        c3.button("Assign", key=key, type="tertiary", icon=":material/pets:", on_click=assign._open_assign,
                  args=(need["event_id"], "horse"), kwargs={"page": PAGE})
        ui.name_button(key, f"Assign a horse: {need['title']}")
    elif need["kind"] == "volunteers" and rstore.can_offer(ctx.view.role, "volunteers"):
        key = ui.wkey("need-o", need["event_id"], i)
        # A program manager or Leadership asks the volunteer team, whose yes sends a spot out (views/offer.py).
        ask = rstore.needs_sign_off(ctx.view.role, "volunteers")
        c3.button("Ask the volunteer team" if ask else "Offer this shift", key=key, type="tertiary",
                  icon=":material/campaign:", on_click=_cover, args=args)
        ui.name_button(key, f"{rstore.ASK_TEAM if ask else 'Offer this shift to volunteers'}: {need['title']}")


def _ski_spots_note(ctx: ui.Context, first: date, last: date) -> None:
    """The ski team's short front- and back-of-house shifts aren't bookings: say how many, and where they are."""
    short = skiseason.short(ctx.snap.ski_volunteers, first, last)
    n = int(short["short"].sum()) if not short.empty else 0
    if n:
        st.caption(f"Also {ui.plural(n, 'ski volunteer spot')} to fill on the ski team's front- and back-of-house "
                   "sheets: they're on the Volunteers tab.")


def _needs_tab(ctx: ui.Context, day: date, focus: dict | None = None) -> None:
    with st.container(horizontal=True, gap="small", vertical_alignment="bottom", key="needs_filters"):
        # Next 14 days, as on the Volunteers tab: "This week" would be the day alone on a Sunday.
        span = st.segmented_control("Show", list(needs_mod.RANGES), default="Next 14 days", key="needs_span",
                                    help=RANGE_HELP, required=True) or "Next 14 days"
        kinds = st.pills("Kinds of need", [needs_mod.KINDS[k]["head"] for k in needs_mod.KINDS],
                         selection_mode="multi", default=[needs_mod.KINDS[k]["head"] for k in needs_mod.KINDS],
                         key="needs_kinds")
    shown = ui.program_choice(ctx, "needs_dept", help="Staff looking for somewhere to help can see every program.",
                              width=round(360 * ui.text_scale()))
    first, last = needs_mod.range_days(span, day)
    st.caption(f"{span}: {_span(first, last)}.")
    events = ctx.fold_ski(ui.in_range(ctx.snap.events, first, last))
    if shown is not None:
        events = events[events["department"].isin(shown)]
    found = needs_mod.open_needs(events, first, last, needs_for=ctx.needs_of)  # with a hidden twin's needs
    want = {k for k, v in needs_mod.KINDS.items() if v["head"] in (kinds or [])}
    found = found[found["kind"].isin(want)] if not found.empty else found
    counts = needs_mod.counts(found)
    pills = [f'<span class="rb-stat{" rb-stat-alert" if n and k in STAFFING else ""}">'
             f'{icons.icon(needs_mod.KINDS[k]["icon"])}<b>{n}</b> {html.escape(needs_mod.KINDS[k]["one" if n == 1 else "many"])}'
             f'</span>' for k, n in counts.items() if k in want]
    st.markdown(f'<div class="rb-stats">{"".join(pills)}</div>', unsafe_allow_html=True)
    _stops_line(ctx, needs_mod.sources_for(needs_mod.NEEDS_SOURCES, shown), last)
    if "volunteers" in want and (shown is None or C.PROGRAM_DEPARTMENTS["SKI"] in shown):
        _ski_spots_note(ctx, first, last)
    if found.empty:
        # With a pop-up open for one booking (named above the tabs), "nothing needs anyone" would be untrue; with
        # programs or kinds of need left out, so would "every program has its instructor".
        words = needs_mod.nothing_open(behind=bool(focus), filtered=shown is not None or want != set(needs_mod.KINDS))
        st.markdown(f"<div class='rb-ok'>{OK} {html.escape(words)}</div>", unsafe_allow_html=True)
        return
    today = ui.today(ctx)
    for d, grp in found.groupby("date", sort=True):
        n = grp["event_id"].nunique()
        is_today = " rb-is-today" if d == today else ""
        st.markdown(f"<div class='rb-agenda-day{is_today}'>{d:%A, %B} {d.day}"
                    f"{' · today' if d == today else ''} <span class='rb-muted'>· {ui.plural(n, 'booking')}</span></div>",
                    unsafe_allow_html=True)
        for i, need in enumerate(grp.to_dict("records")):
            _need_row(ctx, need, i)


def _default_time(ctx: ui.Context, day: date, blocks: list[dict]) -> time:
    """Today, the first program block still to start (Utah's clock, in sample mode too: todo.now_for); another
    day, the first block."""
    if day == ui.today(ctx):
        from ..todo import now_for
        now = now_for(ctx.snap.mode, day)
        for b in blocks:
            if b["kind"] == "program" and b["start"] >= now.time():
                return b["start"]
    return blocks[0]["start"]


def _free_tab(ctx: ui.Context, day: date) -> None:
    st.caption("Someone called out? Pick the program and the time: Roundup lists who could take it without "
               "breaking a staff rule (hours, days off, or another booking).")
    if ctx.can("assignments") and ui.PAGES.get("callout") is not None:
        st.page_link(ui.PAGES["callout"], label="Mark someone out of all their shifts at once",
                     icon=":material/person_off:", query_params={"day": day.isoformat()})
    choices, first = needs_mod.program_choices(ctx.view.programs)
    # It opens on the first of My programs, and on the new first one when My programs change (set as a value,
    # so the box on screen changes too).
    seen, mine = "_rb_free_programs", list(ctx.view.programs)
    if st.session_state.get(seen) != mine or st.session_state.get("free_code") not in choices:
        st.session_state[seen] = mine
        st.session_state["free_code"] = choices[first]
    with st.container(horizontal=True, gap="small", vertical_alignment="bottom", key="free_filters"):
        choice = st.selectbox("Program", choices, key="free_code", format_func=needs_mod.program_label)
        blocks = needs_mod.time_blocks(choice)
        labels = [b["label"] for b in blocks] + ["Another time"]
        default = _default_time(ctx, day, blocks)
        idx = next((i for i, b in enumerate(blocks) if b["start"] == default), 0)
        pick = st.selectbox("Time block", labels, index=idx, key="free_block",
                            help="The program's own time blocks. Another time picks any.")
    if pick == "Another time":
        c1, c2 = st.columns(2)
        t1 = c1.time_input("From", value=time(9, 0), key="free_from", step=900)
        t2 = c2.time_input("To", value=time(11, 0), key="free_to", step=900)
    else:
        b = blocks[labels.index(pick)]
        t1, t2 = b["start"], b["end"]
    if t2 <= t1:
        st.warning("The end time is before the start time.")
        return
    start, end = pd.Timestamp(datetime.combine(day, t1)), pd.Timestamp(datetime.combine(day, t2))
    free = needs_mod.who_is_free(ctx.snap.events, ctx.snap.staff, start, end, needs_mod.pool_code(choice), ctx.plans)
    # What's booked then in the program picked. Someone who said they can't make it isn't free for it, as in Who
    # could cover: put back on, they'd come straight off again (planning._apply_declines) until they confirm.
    targets = needs_mod.bookings_at(ctx.fold_ski(ctx.snap.events), start, end, choice)
    no = offers.declined_all([ctx.by_id.get(e, {"event_id": e}) for e in targets["event_id"]], ctx.plans)
    free = free[~free["staff_id"].isin(no)] if no and not free.empty else free
    ui.subsection(f"Free {day:%a %b} {day.day}, {rules.fmt_range(start, end)}")
    _stops_line(ctx, needs_mod.sources_for(needs_mod.FREE_SOURCES, needs_mod.departments_of(choice)), day)
    can = ctx.can("assignments")
    on_assign = (lambda sid: _ask_assign(sid, start, end, choice)) if can and not targets.empty else None
    target = targets.iloc[0]["title"] if len(targets) == 1 else "a booking then"
    open_ = targets[targets["need"] != ""] if not targets.empty else targets
    one = ctx.by_id.get(open_.iloc[0]["event_id"]) if len(open_) == 1 else None  # one booking then needs someone
    _free_table(free, "free-now", choice, can, ctx.levels, on_assign=on_assign, target=target, me=ctx.view.staff_id,
                me_then=(lambda: _hand(ctx, one, "", "free")) if one is not None else None)
    if can and targets.empty and not free.empty:
        scope = "" if choice == needs_mod.ANY_PROGRAM else f" for {needs_mod.program_label(choice)}"
        st.caption(f"Nothing is booked then{scope}, so there's no booking to assign anyone to.")


def _days_out(d: date, today: date) -> str:
    n = (d - today).days
    return "today" if n == 0 else "tomorrow" if n == 1 else f"in {n} days" if n > 1 else f"{-n} days ago"


def _spot_need(ctx: ui.Context, r: dict) -> dict:
    """A booking's volunteer spots as the offer pop-up takes them."""
    ev = ctx.by_id.get(r["event_id"]) or {}
    return {"event_id": r["event_id"], "title": r["what"], "start": r["start"], "end": r["end"],
            "program_code": ev.get("program_code", "") or "", "kind": "volunteers", "count": int(r["spots"])}


def _volunteers_tab(ctx: ui.Context, day: date, focus: dict | None = None) -> None:
    """Every volunteer spot still to fill, once, soonest first: bookings that ask for volunteers and the ski
    team's front- and back-of-house shifts. Bookings and shifts already over are left out. The volunteer team's
    urgent spots to sign off come first (views/signoff.py; nobody else's)."""
    today = ui.today(ctx)
    from . import signoff
    signoff.panel(ctx, key="needs")
    span = st.segmented_control("Show", list(needs_mod.RANGES), default="Next 14 days", key="vol_span",
                                help=RANGE_HELP + " Bookings and shifts already over are left out.",
                                required=True) or "Next 14 days"
    # My programs first, as on What needs people; the volunteer team (no programs of its own) sees every program.
    shown = ui.program_choice(ctx, "needs_vol_dept", help="The volunteer team sees every program's spots.",
                              width=round(360 * ui.text_scale()))
    first, last = needs_mod.range_days(span, max(day, today))
    # "Within N days" counts what Home's To do counts (needs.spots_soon): the same days, and nothing already over.
    soon = needs_mod.soon_days()
    from ..todo import now_for
    spots = needs_mod.volunteer_spots(ctx.fold_ski(ui.in_range(ctx.snap.events, first, last)),
                                      ctx.snap.ski_volunteers, first, last, now=now_for(ctx.snap.mode, today))
    if shown is not None and not spots.empty:
        spots = spots[spots["program"].isin(shown)]  # a ski shift's program is Ski & Snowboard
    ski = shown is None or C.PROGRAM_DEPARTMENTS["SKI"] in shown
    ui.subsection(f"Volunteer spots to fill · {_span(first, last)}")
    _stops_line(ctx, needs_mod.sources_for(needs_mod.SPOT_SOURCES, shown), last)
    if ski and ctx.snap.ski_volunteers is None and first <= C.SKI_SEASON[1] and last >= C.SKI_SEASON[0]:
        st.caption("Ski front- and back-of-house shifts aren't counted here yet: the ski team's volunteer sheet "
                   "hasn't been imported.")
    if spots.empty:
        words = needs_mod.no_spots((focus or {}).get("kind") or "")
        if shown is not None:  # only what was checked: "No volunteer spots to fill in Recreation then."
            words = words.replace(" then.", f" in {ui.programs_phrase(shown)} then.")
        st.markdown(f"<div class='rb-ok'>{OK} {html.escape(words)}</div>", unsafe_allow_html=True)
        return
    booked = spots[spots["event_id"] != ""]
    n_book, n_ski = int(booked["event_id"].nunique()), int((spots["event_id"] == "").sum())
    n_spots = int(spots["spots"].sum())
    near = int(spots.loc[spots["date"] <= today + timedelta(days=soon), "spots"].sum())
    pills = [f"<span class='rb-stat'><b>{n_spots}</b> {'spot' if n_spots == 1 else 'spots'} to fill</span>"]
    if n_book:
        pills.append(f"<span class='rb-stat'><b>{n_book}</b> "
                     f"{'booking needs' if n_book == 1 else 'bookings need'} volunteers</span>")
    if n_ski:
        pills.append(f"<span class='rb-stat'><b>{n_ski}</b> ski {'shift' if n_ski == 1 else 'shifts'} short</span>")
    pills.append(f"<span class='rb-stat{' rb-stat-alert' if near else ''}'><b>{near}</b> "
                 f"{'spot' if near == 1 else 'spots'} within {ui.plural(soon, 'day')}</span>")
    st.markdown(f"<div class='rb-stats'>{''.join(pills)}</div>", unsafe_allow_html=True)
    table = pd.DataFrame({
        "Day": [f"{d:%a %b} {d.day}" for d in spots["date"]],
        "Time": spots["when"],
        "What": spots["what"],
        "Program": spots["program"],
        "Spots to fill": spots["spots"],
        "How soon": [(f"{WARN} " if d <= today + timedelta(days=soon) else "") + _days_out(d, today)
                     for d in spots["date"]]})
    ui.event_table(table, [e if e else [] for e in spots["event_id"]], "needs-vol", PAGE, width="stretch",
                   hint="Tick a booking to open it. " + ("Ski shifts come from the ski team's front- and back-of-house "
                                                         "sheets (Program schedules, Ski & Snowboard). " if ski else "")
                        + f"A booking short within {soon} days also shows "
                        "as a check on Conflicts. Volunteers are counted from the program's notes, the session sheet, "
                        "the ski sheets and HandsOn Connect; never named.")
    # Offer a booking's spot to the volunteers free then: it goes to the top of their Home ("Pick it up"). Only
    # bookings in My programs (every program for the volunteer team and Leadership, who have none of their own).
    mine = booked[booked["program"].isin(ctx.view.programs)] if ctx.view.programs else booked
    if rstore.can_offer(ctx.view.role, "volunteers") and not booked.empty and mine.empty:
        st.caption(f"Spots in My programs ({ui.programs_phrase(ctx.view.programs)}) can be asked for here; the "
                   "volunteer team decides on the rest.")
    if rstore.can_offer(ctx.view.role, "volunteers") and not mine.empty:
        rows = mine.drop_duplicates("event_id").to_dict("records")
        labels = {r["event_id"]: f"{r['what']} · {r['date']:%a %b} {r['date'].day}, {r['when']}" for r in rows}
        # A program manager or Leadership asks the volunteer team, whose yes sends a spot out (views/offer.py).
        ask = rstore.needs_sign_off(ctx.view.role, "volunteers")
        with st.container(horizontal=True, gap="small", vertical_alignment="bottom", key="needs_vol_offer"):
            pick = st.selectbox("Ask the volunteer team to offer a spot" if ask else "Offer a spot to volunteers",
                                list(labels), format_func=labels.get, key="needs_vol_pick",
                                width=round(420 * ui.text_scale()))
            r = next((x for x in rows if x["event_id"] == pick), None)
            need = _spot_need(ctx, r) if r else None
            st.button("Ask the volunteer team" if ask else "Offer this shift", key="needs_vol_go",
                      icon=":material/campaign:", disabled=need is None, on_click=_cover, args=(need,) if need else ())
        ui.name_button("needs_vol_go", "Ask the volunteer team to offer the spot picked" if ask
                       else "Offer the spot picked to volunteers")
    if n_ski and ui.PAGES.get("programs") is not None:
        # Named as where it lands: Ski & Snowboard's Volunteer shifts tab (Program schedules keeps its tab in the
        # address; the old front-of-house address still opens it).
        st.page_link(ui.PAGES["programs"], label=SKI_SHEETS_LINK, icon=":material/view_timeline:",
                     query_params={"cal": "ski", "tab": "volunteer-shifts"})
    if (ui.PAGES.get("prepare") is not None and "prepare" not in ui.MENU_HIDE.get(ctx.view.role, set())
            and (shown is None or C.PROGRAM_DEPARTMENTS["EAL"] in shown)):
        st.page_link(ui.PAGES["prepare"], label="Make the HandsOn Connect file for the Equestrian session sheet "
                                                "(Prepare files)", icon=":material/upload_file:")


def _picked() -> None:
    if st.session_state.get("needs_pick"):
        ui.set_day(st.session_state["needs_pick"])


def render(ctx: ui.Context) -> None:
    day = ui.current_day(ctx)
    today = ui.today(ctx)
    if "_rb_assign_done" in st.session_state:
        # A draft was just added in an Assign form on this page: close its pop-up and say what happened.
        from . import assign
        st.session_state.pop(ASK, None)
        st.session_state.pop("needs_cover", None)
        assign.show_done()
    if st.session_state.get("needs_pick") != day:
        st.session_state["needs_pick"] = day
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="needs_toolbar"):
        st.button("Today", key="needs_today", on_click=ui.set_day, args=(today,), help=f"Go to {today:%A, %B} {today.day}")
        st.button("", key="needs_prev", on_click=ui.shift_day, args=(-1,), icon=":material/chevron_left:",
                  help="Previous day")
        st.button("", key="needs_next", on_click=ui.shift_day, args=(1,), icon=":material/chevron_right:",
                  help="Next day")
        with page_help.title_row("needs_title"):
            page_help.title_beside(PAGE, "Open needs", f"Open needs · {day:%A, %B} {day.day}")
        st.date_input("Go to a day", value=None, key="needs_pick", on_change=_picked, format="MM/DD/YYYY",
                      label_visibility="collapsed", width=round(180 * ui.text_scale()))
    # Before anything is drawn, so the page behind a pop-up opened from an event's details names its booking.
    _offer_from_address(ctx)
    _cover_from_address(ctx)
    focus = st.session_state.get("needs_cover")
    # Its own box, always drawn (rb_hold_: its height is kept while it is drawn again), so the tabs under it don't
    # move when a pop-up opens and closes.
    with st.container(key="rb_hold_needs_focus"):
        if focus:
            st.markdown(f"<div class='rb-note'>{icons.icon('needs')}<span>{html.escape(needs_mod.focus_line(focus))}"
                        "</span></div>", unsafe_allow_html=True)
        else:
            st.empty()
    tabs = ["What needs people", "Who's free", "Volunteers"]
    # The volunteer team's own view opens first for them (and for anyone coming from Home's To do with
    # ?tab=volunteers), Who's free for anyone coming from Home's On duty with ?tab=free; the labels never change,
    # so a tab is always found where it was.
    wanted = st.query_params.get("tab")
    first = ("Volunteers" if ctx.view.role == "Volunteer team" or wanted == "volunteers"
             else "Who's free" if wanted == "free" else tabs[0])
    # Keyed: the line naming a booking (above) comes and goes as a pop-up opens and closes, and an unkeyed tab
    # bar would then start over on its first tab behind the pop-up.
    need_tab, free_tab, vol_tab = st.tabs(tabs, default=first, key="needs_tabs")
    with need_tab:
        _needs_tab(ctx, day, focus)
    with free_tab:
        _free_tab(ctx, day)
    with vol_tab:
        _volunteers_tab(ctx, day, focus)
    ui.keep_day_in_address(day)
    # One pop-up at a time: Streamlit refuses a second in one run. The Assign pop-up (views/fill.py: Details'
    # buttons, a horse row's Assign) goes through ui.show_details, the one router.
    clicked = ui.board_clicks(PAGE)  # once: a person's day in a pop-up (day_panel) opens Details through it
    asked = st.session_state.get(ASK)
    if clicked and (focus or asked):
        # A booking clicked in a person's day under a name in Who could cover (fill.confirm_under): Details takes
        # the pop-up's place now, rather than waiting behind it until it closes.
        _close_cover()
        st.session_state.pop(ASK, None)
        focus = asked = None
    if st.session_state.get(ui.ASSIGN):
        ui.show_details(ctx, PAGE)
    elif asked:
        _assign_dialog(ctx, asked)
    elif focus:
        # A volunteer spot: "Ask the volunteer team" for a role whose offer waits for the team's yes.
        volunteers = _ask_team_dialog if rstore.needs_sign_off(ctx.view.role, "volunteers") else _volunteer_dialog
        (volunteers if focus.get("kind") == "volunteers" else _cover_dialog)(ctx, focus)
    else:
        ui.show_details(ctx, PAGE)
