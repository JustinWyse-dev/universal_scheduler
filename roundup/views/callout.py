"""Someone called out: from the person to every shift they leave, with who could cover each.

A program manager (or Leadership) picks who called out and the days they'll miss. Roundup lists every booking
they're on then and haven't finished (assign.booked_in: what they're listed on, and a spot picked up in Roundup;
cancelled bookings, time off and day banners left out). "Mark them out" says "can't make it" for each at once
(store.decline_shifts: one transaction, no reason and no note), with time off for those days if asked (approved at
once, as a manager's is). Each shift they're off then shows who could cover it (fixes.cover: rank_people's one
order, the same first person as Details' best fit and Open needs' Who could cover) and why everyone else who
could do it can't (fixes.left_out, from the checks rules.free_staff runs). Assign beside a name opens the check
under that name (views/fill.confirm_under: their day with the shift dotted in, what putting them on it breaks, the
Assign form's buttons), and "Someone else" the whole Assign form (assign.assign_form, a key per shift): Assign and
publish puts them on it everywhere at once, said on the card with the Calendar, their week and Undo. A lesson
on the ski sheet lists only people checked off for it, in the ski lists' order (fixes' ski=, skicover.cover_lists),
and when Roundup can't check its check-offs it says so ("Can't check: no mapping.").

Reached from Open needs (Who's free, and a need someone left) by the roles that assign; app.py keeps it closed to
the rest. Volunteers are never listed: the volunteer team covers their spots.

Also here, for everyone else: "I can take this" (a staff member free for an open shift) and "I can help" (a
volunteer, on a volunteer spot), hand_up. Each is a row in store table help_offers with nothing written in it
(no note, no reason), which tells the program managers (or the volunteer team) on Home's To do (todo.py).
"""
from __future__ import annotations

import html
from datetime import date, datetime, timedelta

import pandas as pd
import streamlit as st

from .. import config as C
from .. import fixes, icons, planning, rules, skicover, ui
from .. import help as page_help
from .. import needs as needs_mod
from .. import store as rstore
from ..store import NotAllowed
from . import answer, assign

PAGE = "callout"
WHO, FROM, TO, OFF = "callout_who", "callout_from", "callout_to", "callout_off"
SAID = "callout-said"   # where "Mark them out" says what it did (assign.note)
MARKED = "callout-marked"  # what Mark them out just did, said on the run its click starts (_say_marked)
STAFFING = ("instructor", "staff")
FREE_SHOWN = 4          # people free for a shift listed before "N more people free"
CHECKED_OFF = "checked off for it"  # who a ski sheet lesson's list holds ("2 people checked off for it are free then")


# ---------------------------------------------------------------------------
# Words and lists (no Streamlit)
# ---------------------------------------------------------------------------
def people_list(ctx: ui.Context) -> dict[str, str]:
    """{staff id: "Pat Ember"} for everyone on staff (never a volunteer: the volunteer team covers their spots),
    the viewer's own programs first, then by name. A name two people share says whose program it is too ("Pat
    Ember · Recreation"); otherwise the name alone, so it fits the box at any text size."""
    staff = ctx.snap.staff
    if staff is None or staff.empty:
        return {}
    staff = staff[staff["role"] != "volunteer"]
    mine = set(ctx.view.programs or [])
    rows = sorted(staff.to_dict("records"), key=lambda p: (p["department"] not in mine, str(p["name"])))
    twice = {n for n, k in pd.Series([str(p["name"]) for p in rows]).value_counts().items() if k > 1}
    return {p["staff_id"]: " · ".join(x for x in (str(p["name"]), str(p["department"] or "") if str(p["name"]) in
                                                  twice else "") if x and x != C.UNASSIGNED) for p in rows}


def shifts(ctx: ui.Context, staff_id: str, days: list[date], now: datetime) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(on, off): the bookings this person is on in these days and hasn't finished yet, and the ones they're
    already off then (they said they can't make it, or were marked out here), each soonest first."""
    on = assign.booked_in(ctx, staff_id, days)
    on = on[on["end"] > pd.Timestamp(now)] if not on.empty else on
    evs = ctx.snap.events
    if evs.empty or not days:
        return on, evs.iloc[0:0]
    act = rules.active(ui.in_range(evs, days[0], days[-1]))
    tag = f"{planning.DECLINED_TAG}:{staff_id}"
    off = act[act["tags"].apply(lambda t: tag in t).astype(bool) & (act["end"] > pd.Timestamp(now))]
    return on, off.sort_values("start")


def staffing_need(ev) -> str:
    """The person a booking still needs ("instructor" or "staff"), or "" when it has them."""
    return next((k for k, _, _ in needs_mod.needs_of(ev) if k in STAFFING), "")


def marked_words(who: str, need: int, covered: int = 0, off_days: int = 0, spare: int = 0,
                 outside: bool = False) -> str:
    """What Mark them out says it did, counted as each shift's card below says it (staffing_need, covered_words):
    `need` shifts now need someone, `covered` still have someone on them, `spare` need nobody else (nobody is left
    on them, and none was needed: a meeting). "Marked Pat E. out of 4 shifts. 2 need someone: find cover below. 2
    still have someone on them." One shift is "It", every one alike "Each". With time off, how many days of it."""
    n = need + covered + spare

    def say(k: int, one: str, each: str, some: str) -> str:
        return one if n == 1 else each if k == n else some
    parts = []
    if need:
        parts.append(say(need, "It now needs", "Each now needs", f"{need} {'needs' if need == 1 else 'need'}")
                     + " someone: find cover below.")
    if covered:
        parts.append(say(covered, "It still has someone on it.", "Each still has someone on it.",
                         f"{covered} still has someone on it." if covered == 1
                         else f"{covered} still have someone on them."))
    if spare:
        parts.append(say(spare, "Nobody else is needed on it.", "Nobody else is needed on them.",
                         f"{spare} {'needs' if spare == 1 else 'need'} nobody else."))
    said = " ".join([f"Marked {who} out of {ui.plural(n, 'shift')}.", *parts])
    return said + (f" {assign.time_off_done(not outside, off_days, outside)}" if off_days else "")


def marked_counts(ctx: ui.Context, event_ids) -> tuple[int, int, int]:
    """(need, covered, spare) for marked_words: these shifts as the schedule has them now, each as its card says
    it: needing someone (staffing_need), someone still on it, or nobody needed."""
    need = covered = spare = 0
    for eid in event_ids:
        ev = ctx.by_id.get(str(eid))
        if ev is None:
            continue
        if staffing_need(ev):
            need += 1
        elif ui.who(ev, ctx, short=True)["teach"]:
            covered += 1
        else:
            spare += 1
    return need, covered, spare


def days_words(days: list[date]) -> str:
    """'Wed Dec 30', 'Wed Dec 30 and Thu Dec 31', 'Mon Dec 28, Tue Dec 29 and Wed Dec 30': each day kept whole."""
    said = [ui.keep_together(f"{d:%a %b} {d.day}") for d in days]
    return said[0] if len(said) == 1 else ", ".join(said[:-1]) + " and " + said[-1]


def off_already(ctx: ui.Context, staff_id: str, days: list[date]) -> list[date]:
    """The days picked the person already has time off on (approved in Roundup: what add_time_off skips)."""
    if ctx.plans is None:
        return []
    return [d for d in days if planning.time_off(ctx.plans, staff_id, d)]


def off_label(days: list[date], already: list[date], asked: bool = False) -> str:
    """The time off box's words: the days it would add, leaving out those already off ("" when none is left).
    `asked`: someone outside My programs, whose time off is asked for, not added (assign.for_someone_else)."""
    rest = [d for d in days if d not in already]
    verb = "ask for" if asked else "add"
    if not already:
        return f"Also {verb} time off for these days"
    if not rest:
        return ""
    if len(rest) == 1:
        return f"Also {verb} time off for {ui.keep_together(f'{rest[0]:%a %b} {rest[0].day}')}"
    return f"Also {verb} time off for the other {len(rest)} days"


def covered_words(names: list[str]) -> str:
    """'Covered: Sam R. is on it.' / 'Covered: Sam R. and Sky L. are on it.'"""
    if not names:
        return "Nobody else is needed on it."
    who = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return f"Covered: {who} {'is' if len(names) == 1 else 'are'} on it."


def when(ev) -> str:
    """'Wed Dec 23, 1:00 PM–2:15 PM', or 'Wed Dec 23, all day' for a booking that takes the day (an all-day duty
    such as manager on duty), never '12:00 AM–12:00 AM'."""
    s, e = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    if bool(ev.get("all_day")) or e - s >= pd.Timedelta(hours=14):
        return f"{s:%a %b} {s.day}, all day"
    return assign.when(ev)


def _span(days: list[date]) -> str:
    first, last = days[0], days[-1]
    one = f"{first:%a %b} {first.day}"
    return one if first == last else f"{one} to {last:%a %b} {last.day}"


# ---------------------------------------------------------------------------
# What a click does (callbacks: a click is one run)
# ---------------------------------------------------------------------------
def _mark_out(ctx: ui.Context, staff_id: str, event_ids: list[str], days: list[date]) -> None:
    """Mark them out: "can't make it" for each shift in one go (store.decline_shifts), then time off for each
    day if asked. Never a reason. Said under the button, on the run the click starts (_say_marked): what each
    shift needs then is read from the schedule with the answers in it, as the cards below it read it."""
    who = ui.name_or_someone(ctx, staff_id)
    who = who[:1].upper() + who[1:]
    said = {eid: f"{who} can't make it: {answer.words(ctx.by_id[eid])}" for eid in event_ids if eid in ctx.by_id}
    try:
        done = ctx.store.decline_shifts(ctx.view.role, ctx.view.staff_id, staff_id, event_ids, summaries=said,
                                        volunteer=False)
        off = add_time_off(ctx, staff_id, days) if st.session_state.get(OFF) else 0
    except NotAllowed as e:
        assign.note(str(e), SAID, ok=False)
        return
    st.session_state[OFF] = False
    if not done:
        assign.note(f"{who} was already marked out of these shifts.", SAID)
        return
    answers = ctx.store.rows("confirmations")
    marked = [str(e) for e in answers.loc[answers["id"].isin(done), "event_id"]]
    st.session_state[MARKED] = (who, marked, off, str(staff_id))


def _say_marked(ctx: ui.Context) -> None:
    """What Mark them out just did (_mark_out), counted from the schedule as this run has it (the answers in it),
    said where the click was (assign.note, drawn by show_done), with links to where it shows: the Calendar on the
    first shift's day, the person's week, and Open needs while a shift needs someone (ui.where_it_shows)."""
    found = st.session_state.pop(MARKED, None)
    if found:
        who, marked, off, *rest = found
        need, covered, spare = marked_counts(ctx, marked)
        outside = bool(rest) and assign.for_someone_else(ctx, rest[0])  # time off asked for, not added
        assign.note(marked_words(who, need, covered, off, spare, outside), SAID, shows=(marked, rest[:1], False))


def add_time_off(ctx: ui.Context, staff_id: str, days: list[date]) -> int:
    """Time off for each of these days the person has none yet, approved or asked for (all day; approved at once, as
    a manager's is, for someone in My programs; for anyone else asked for, waiting for Leadership or their own program
    manager: assign.for_someone_else). It shows as "Time off": no reason is asked for or kept. Returns how many days
    were added."""
    n = 0
    outside = assign.for_someone_else(ctx, staff_id)
    for d in days:
        if ((ctx.plans is not None and planning.time_off(ctx.plans, staff_id, d))
                or assign.already_off(ctx, staff_id, d)):
            continue
        ctx.store.propose_availability(ctx.view.role, ctx.view.staff_id, staff_id,
                                       f"{'Asked for' if outside else 'Added'} {ctx.staff_name(staff_id)}: time off, "
                                       f"{d:%a %b} {d.day}, all day",
                                       "availability_exceptions", team=assign.team_of(ctx), day=d.isoformat(),
                                       kind="off", start_time=None, end_time=None,
                                       **({"status": "proposed"} if outside else {}))
        n += 1
    return n


def _open_form(ctx: ui.Context, form: str, event_id: str, staff_id: str = "") -> None:
    """Assign beside a name (or "Someone else"): the shift's Assign form opens under its list, on that person."""
    st.session_state[f"{form}-open"] = True
    if staff_id:
        from . import needs as needs_view
        needs_view._open_form_on(ctx, form, event_id, staff_id)


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def _from_address(people: dict[str, str], today: date) -> None:
    """?person=<staff id>&day=<date> (Open needs' links) picks the person and the first day, once."""
    sid, day = st.query_params.get("person"), st.query_params.get("day")
    if sid:
        del st.query_params["person"]
        if sid in people:
            st.session_state[WHO] = sid
    if day:
        del st.query_params["day"]  # once: From is the planner's from then on
        try:
            st.session_state[FROM] = date.fromisoformat(day)
        except ValueError:
            pass
    st.session_state.setdefault(FROM, today)


def _pickers(ctx: ui.Context, people: dict[str, str]) -> tuple[str | None, list[date]]:
    wide = round(170 * ui.text_scale())
    with st.container(horizontal=True, gap="small", vertical_alignment="bottom", key="callout_pick"):
        # Starts empty (it asks whom); Open needs' links fill it in (_from_address).
        sid = st.selectbox("Who called out", list(people), format_func=people.get, key=WHO, index=None,
                           placeholder="Pick a person", width=round(320 * ui.text_scale()))
        first = st.date_input("From", key=FROM, format="MM/DD/YYYY", width=wide)
        last = st.session_state.get(TO)
        if last is None or last < first or (last - first).days >= assign.TIME_OFF_DAYS:
            st.session_state[TO] = first  # To opens on From, and goes back to it when From moves past it
        last = st.date_input("To", key=TO, min_value=first,
                             max_value=first + timedelta(days=assign.TIME_OFF_DAYS - 1),
                             format="MM/DD/YYYY", width=wide,
                             help=f"The last day they'll miss. Up to {assign.TIME_OFF_DAYS} days at a time.")
    return sid, assign._days(first, last or first)


def _shift_rows(on: pd.DataFrame, off: pd.DataFrame) -> str:
    """Their shifts, soonest first: each a line (day, hours, title, program), the ones they're off marked so in
    an icon and words. HTML."""
    rows = [(r, False) for r in on.to_dict("records")] + [(r, True) for r in off.to_dict("records")]
    rows.sort(key=lambda x: pd.Timestamp(x[0]["start"]))
    items = []
    for r, gone in rows:
        dept = str(r.get("department") or "")
        tail = f"{ui.NBSP}· {html.escape(dept)}" if dept and dept != C.UNASSIGNED else ""
        chip = f" {answer.state_chip('declined')}" if gone else ""
        items.append(f"<div class='rb-fix'>{assign._booking_line(r)}{tail}{chip}</div>")
    return f"<div class='rb-cover'>{''.join(items)}</div>"


def _left_html(left: list[tuple[dict, str]]) -> str:
    return "".join(f"<div class='rb-fix'><strong>{html.escape(str(p['name']))}</strong>: "
                   f"{html.escape(ui.keep_together(why))}</div>" for p, why in left)


def _cover_card(ctx: ui.Context, ev: dict, staff_id: str) -> None:
    """One shift they're off: who could cover it, why the others can't, the check under the name whose Assign was
    pressed (views/fill.confirm_under) and the Assign form for anyone else. Covered, it says who is on it now, and
    what Assign and publish did (with the Calendar, their week and Undo) stays in its place."""
    from . import fill
    eid = str(ev["event_id"])
    form = f"callout-asg-{ui.wkey(eid)}"
    with st.container(border=True, key=f"callout_card_{ui.wkey(eid)}"):
        ui.subsection(ui.keep_together(f"{ev['title']} · {when(ev)}"))  # never "3:00 / PM–3:50 PM"
        kind = staffing_need(ev)
        if not kind:
            if fill.filled(eid) is None:  # covered before: who is on it now (a save here says it in its done line)
                names = ui.who(ev, ctx, short=True)["teach"]
                st.markdown(f"<div class='rb-ok'>{icons.icon('ok')}"
                            f"{html.escape(ui.keep_together(covered_words(names)))}</div>", unsafe_allow_html=True)
            fill.filled_block(ctx, ev, PAGE, heading=False)  # what a check under a name did, with Undo
            assign.show_said(ctx, form)
            return
        who = ui.name_or_someone(ctx, staff_id)
        st.markdown(f"<div class='rb-attn rb-attn-needs'><span class='rb-kind'>{icons.icon(needs_mod.KINDS[kind]['icon'])} "
                    f"{html.escape(needs_mod.KINDS[kind]['head'])}:</span> "
                    f"{html.escape(who[:1].upper() + who[1:])} can't make it</div>", unsafe_allow_html=True)
        free, left = fixes.cover(ev, ctx.snap.events, ctx.snap.staff, ctx.plans, mine=ctx.view.programs,
                                 instead_of=staff_id, ski=skicover.inputs(ctx.snap))
        from . import needs as needs_view
        from . import ski_cover
        fill.filled_block(ctx, ev, PAGE, heading=False)  # one of two filled: what was done, the other still open

        def on_assign(sid: str) -> None:
            fill.open_under(form, sid)

        def under(sid: str) -> None:  # the check under the name whose Assign is open: they are off it, so an add
            if fill.under_for(form) == sid:
                fill.confirm_under(ctx, ev, sid, form)
        if free:  # in the one order (fixes.rank_people), where My programs only break a tie
            who_can = CHECKED_OFF if ski_cover.is_sheet_lesson(ctx, ev) else "who could do it"
            st.caption(f"{ui.plural(len(free), 'person', 'people')} {who_can} "
                       f"{'is' if len(free) == 1 else 'are'} free then, with no other booking and within their hours "
                       "and days off. Assign beside a name shows their day and what putting them on it breaks, right "
                       "under them.")
            for p in free[:FREE_SHOWN]:
                needs_view._person_row(p, form, ctx.levels, on_assign, str(ev["title"]), under=under)
            if len(free) > FREE_SHOWN:
                with st.expander(ui.plural(len(free) - FREE_SHOWN, "more person free", "more people free")):
                    for p in free[FREE_SHOWN:]:
                        needs_view._person_row(p, form, ctx.levels, on_assign, str(ev["title"]), under=under)
        else:
            cant = ski_cover.cant_words(ctx, ev)  # a ski lesson whose check-offs Roundup can't check: not "no one"
            st.markdown(f"<div class='rb-note'>{ski_cover.UNKNOWN_CHIP}<span>{html.escape(cant + ski_cover.CANT_TAIL)}"
                        "</span></div>" if cant else
                        "<div class='rb-attn rb-attn-check'>No one who could do it is free then without breaking a "
                        "staff rule. Pick from everyone in the Assign form, or move the booking.</div>",
                        unsafe_allow_html=True)
        if left:
            with st.expander(f"Not free then: {ui.plural(len(left), 'person', 'people')}"):
                st.markdown(f"<div class='rb-cover'>{_left_html(left)}</div>", unsafe_allow_html=True)
        if st.session_state.get(f"{form}-open"):
            assign.assign_form(ctx, eid, "staff", key=form, heading=False)
        else:
            k = f"{form}-else"
            st.button("Someone else", key=k, type="tertiary", icon=":material/person_add:",
                      on_click=_open_form, args=(ctx, form, eid))
            ui.name_button(k, f"Assign someone else to {ev['title']}")


def render(ctx: ui.Context) -> None:
    page_help.title(PAGE, "Someone called out")
    if not ctx.can("assignments"):  # app.py keeps the page closed to them: this is the backstop
        page_help.empty("This page is for the people who plan schedules.", "Your shifts are on Home.")
        return
    today = ui.today(ctx)
    people = people_list(ctx)
    _from_address(people, today)
    sid, days = _pickers(ctx, people)
    if not sid:
        page_help.empty("Pick who called out.", "Roundup lists every shift they're on in those days, marks them out "
                                                "of all of them at once, and finds who could cover each.")
        return
    already = off_already(ctx, sid, days)
    if already:  # time off there already: the box below adds none on those days (add_time_off skips them)
        st.caption(f"Already on time off: {days_words(already)}.")
    from ..todo import now_for
    on, off = shifts(ctx, sid, days, now_for(ctx.snap.mode, today))
    name = ctx.staff_name(sid)
    ui.section(f"{name}'s shifts")
    _say_marked(ctx)
    if on.empty and off.empty:
        page_help.empty(f"{name} isn't on anything from {_span(days)} that's still to come.",
                        "Pick other days, or someone else.")
        return
    st.markdown(_shift_rows(on, off), unsafe_allow_html=True)
    if not on.empty:
        ids = [str(e) for e in on["event_id"]]
        asked = assign.for_someone_else(ctx, sid)
        add_off = off_label(days, already, asked)
        if add_off:
            st.checkbox(add_off, key=OFF,
                        help=("All day, waiting for Leadership or their own program manager to approve it: they're "
                              "not in My programs." if asked else "All day, approved at once.")
                        + " It shows as “Time off”: no reason is asked for or kept.")
        who = ui.name_or_someone(ctx, sid)
        st.button(f"Mark {who} out of {ui.plural(len(ids), 'shift')}", key="callout_mark", type="primary",
                  icon=":material/event_busy:", on_click=_mark_out, args=(ctx, sid, ids, days),
                  help="Says they can't make each one, as they would on Home. Nobody is asked why.")
    assign.show_done(SAID, ctx)
    if off.empty:
        return
    ui.section("Find cover")
    for ev in off.to_dict("records"):
        _cover_card(ctx, ev, sid)
    ui.board_clicks(PAGE)  # once: a booking in the person's day under a name (fill.confirm_under) opens Details
    ui.show_details(ctx, PAGE)


# ---------------------------------------------------------------------------
# "I can take this" and "I can help": a hand up for an open need
# ---------------------------------------------------------------------------
def hands(store, event_id: str | None = None) -> pd.DataFrame:
    """The hands still up (store table help_offers), for one booking or all."""
    if store is None:
        return pd.DataFrame(columns=rstore.columns("help_offers"))
    found = store.rows("help_offers", status=rstore.HELP_OPEN)
    return found[found["event_id"] == str(event_id)] if event_id is not None and not found.empty else found


def _mine(ctx: ui.Context, ev, kind: str) -> dict | None:
    found = hands(ctx.store, str(ev["event_id"]))
    found = found[(found["staff_id"] == str(ctx.view.staff_id)) & (found["kind"] == kind)] if not found.empty else found
    return found.iloc[-1].to_dict() if not found.empty else None


def hand_words(kind: str) -> tuple[str, str]:
    """(the button, what it says once pressed) for a staff member's or a volunteer's hand."""
    if kind == "volunteers":
        return "I can help", "You said you can help. The volunteer team sees it and will let you know."
    return "I can take this", "You said you can take it. Your program manager sees it on Home."


def _raise(ctx: ui.Context, ev: dict, kind: str, where: str) -> None:
    volunteer = kind == "volunteers"
    who = "A volunteer" if volunteer else ui.name_or_someone(ctx, ctx.view.staff_id)
    who = who[:1].upper() + who[1:]
    try:
        ctx.store.offer_help(ctx.view.role, ctx.view.staff_id, str(ev["event_id"]), kind,
                             f"{who} {'can help with' if volunteer else 'can take'} {answer.words(ev)}",
                             volunteer=volunteer)
    except NotAllowed as e:
        assign.note(str(e), where, ok=False)


def _lower(ctx: ui.Context, row_id: int, ev: dict, where: str) -> None:
    try:
        ctx.store.withdraw_help(ctx.view.role, ctx.view.staff_id, int(row_id), f"Took back: {answer.words(ev)}")
    except NotAllowed as e:
        assign.note(str(e), where, ok=False)
        return
    assign.note("Taken back.", where)


def hand_up(ctx: ui.Context, ev: dict, kind: str, key: str) -> None:
    """"I can take this" (a staff member, for an instructor's or staff spot) or "I can help" (a volunteer, for a
    volunteer spot) on one booking, for the person viewing; once pressed, that it's said, with Withdraw beside it.
    Only their own hand, and nothing to write: no note, no reason. The caller says they could take it (free then,
    not on it, the need still open); this checks only that they may answer for their own shifts."""
    if ctx.store is None or not ctx.view.staff_id or not ctx.can("confirm"):
        return
    where = f"hand-{ui.wkey(key, ev['event_id'], kind)}"
    label, said = hand_words(kind)
    mine = _mine(ctx, ev, kind)
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_{where}"):
        if mine is None:
            st.button(label, key=where, icon=":material/pan_tool:", on_click=_raise, args=(ctx, ev, kind, where))
            ui.name_button(where, f"{label}: {ev['title']}")
        else:
            st.markdown(f"<div class='rb-ok'>{icons.icon('ok')}{html.escape(said)}</div>", unsafe_allow_html=True)
            ui.action_button("undo", "Withdraw", f"{where}-back", f"Withdraw: {ev['title']}", on_click=_lower,
                             args=(ctx, int(mine["id"]), ev, where))
    assign.show_done(where)
