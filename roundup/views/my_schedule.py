"""My schedule: one person's next two weeks, their weekly hours and time off.

What a staff member or volunteer opens on their phone: everything they're on (lessons, groups, shifts,
duties, meetings), day by day, each one a tap away from its details, and under each shift whether
they've confirmed it, with Confirm and Can't make it (views/answer.py; a program manager can answer
for someone who phoned in), and Confirm all when two or more wait. A booking during time off they asked
for (or were given) in Roundup asks for no answer: a program manager finds cover. Something they can't
make stays listed, marked so, with "I can make it after all". The week's hours count Monday to Sunday,
spots picked up in Roundup too. Then a calendar file to add to Outlook or a phone; a link to My
availability (where weekly hours are sent) and "Ask for time off", which a program manager approves on
Team availability. Neither time off nor Can't make it asks why.

The dates shown are on the title row ("My schedule · Sun Dec 27 – Sat Jan 9"; on a phone "Dec 27 – Jan 9"), and one
quiet line says the week's hours in words ("35¾ of 41 hours this week · 5 days working"): no tiles. Each row reads in
words (own_title: ui.title_words, "Supervisor, morning and afternoon", "Time off"), a booking with a conflict carries
"⚠︎ Conflict: …" (or "ⓘ Check: …") under it, and a day the center is closed reads "Closed: Christmas Day"
(rules.closed_days). Time off from every source asks for no answer: Roundup's own and any the booking's away mark
names (away.who; the ski sheet's OFF rows, Outlook). "Add these to my calendar" sits first in the side column on a
computer, under the days on a phone; "Waiting for approval" shows only with something waiting.

Other roles pick a person (a manager checking someone's week): the picker starts empty ("Pick a person"),
a program manager's own programs first. It never guesses (pick_person): a name typed and Enter opens nobody and
lists everyone who matches, each a button; on a phone or with larger text its choices are names alone
(narrow_labels). A staff member or volunteer Roundup can't match to anyone sees
nothing personal and never a list of staff: only UNMATCHED. Drafts show only to people who plan.

A link opens someone's schedule for a role that plans: /my?person=<staff id>&day=<date>&span=day|week (the day
panel's "Their day" and "Their week", views/day_panel.py; Staff & hours' "Their week"). The address carries a staff
id, never a name, and stays in the address while that person is shown, so the link reloads. A staff member or
volunteer is always shown their own schedule, whatever the address says. "Show" picks one day, its week (Monday to
Sunday) or two weeks. A fresh visit whose address has a day gone by opens on today and offers that day once
(ui.current_day, ui.had_day_line), as Home does.

Someone's schedule, a role that plans looking at someone: each option in the picker is "Sky L. · Instructor ·
Recreation", and two tabs, Schedule and Availability (?tab=availability). Schedule opens on their week drawn like
Home's Team day (day_panel's grid for each day shown), the week's hours in words ("8¾ of 40 h this week · days off
Sat, Sun") and their answers counted ("✓ 4 confirmed · ? 3 not confirmed yet · ⚠︎ 1 conflict"); under each day's
picture a row per booking (the hours and counts above the days on a computer, after them on a phone, so today's
row is on the first screen) with Confirm for them (answered for them, said "✓ Confirmed for Sky L.: Archery, Wed 10:30
AM" with Undo), Can't make it, Mark Sky L. out (Someone called out) and Find cover (Fill this booking). No calendar
file of someone else's. Availability is their My availability in the third person (my_availability.person_view).
"""
from __future__ import annotations

import html
from datetime import date, datetime, time, timedelta

import pandas as pd
import streamlit as st

from .. import assistant
from .. import config as C
from .. import help as page_help
from .. import away, icons, myday, people, planning, rules, tv, ui
from .. import words as words_mod
from ..ics import to_ics
from .. import store as rstore
from . import answer, assign

PAGE = "my"
PERSONAL = ("Staff member", "Volunteer")
UNMATCHED = "We couldn't match you to a schedule yet; the Roundup administrator can link you."
NOBODY = ("", "")  # _person: a planner hasn't picked anyone yet
PICK = "Pick a person to see their schedule."
# How much the page shows ("Show"), in days; ?span=day|week in the address picks the first two.
DAY, WEEK = "Day", "Week"
TWO_WEEKS = "Two weeks" if C.MY_SCHEDULE_DAYS == 14 else f"{C.MY_SCHEDULE_DAYS} days"
SPANS = {DAY: 1, WEEK: 7, TWO_WEEKS: C.MY_SCHEDULE_DAYS}
SPAN_SLUGS = {"day": DAY, "week": WEEK}
SPAN_KEY = "my_span"
ADDRESS_QP = "_rb_my_qp"  # the last ?person=&day=&span= read: only a new address counts (ui.current_day's way)
STEP_NAMES = {DAY: ("Previous day", "Next day"), WEEK: ("Previous week", "Next week")}  # ui.BUTTON_NAMES: two weeks
TABS = ("Schedule", "Availability")  # Someone's schedule (a role that plans looking at someone)
TAB_KEY = "my_tabs"
CONFIRMED_FOR = "_rb_my_confirmed"  # Confirm for them's last save: (words, answer id, store.saved_row, where)


def pool(ctx: ui.Context) -> pd.DataFrame:
    """Whom a planner may pick: staff (volunteers aren't listed), a program manager's own programs (My programs)
    first, then everyone else, each by name."""
    staff = ctx.snap.staff[ctx.snap.staff["role"] != "volunteer"]
    if staff.empty:
        return staff
    later = ~staff["department"].isin(ctx.view.programs) if ctx.view.programs else False
    return staff.assign(_later=later).sort_values(["_later", "name"], kind="stable").drop(columns="_later")


def _person(ctx: ui.Context) -> tuple[str, str] | None:
    """(staff_id, name) of the person shown; NOBODY while a planner's picker is empty; None when there's nobody
    to show (no staff, or a staff member or volunteer Roundup can't match)."""
    if ctx.view.role in PERSONAL:
        # Their own schedule or nothing: never a picker of everyone's. Picked by number under "View as"
        # (real data, volunteer names off): the calendar file isn't named either.
        if not ctx.view.staff_id:
            return None
        return ctx.view.staff_id, ctx.view.role if ctx.view.hide_name else ctx.view.staff_name
    staff = pool(ctx)
    if staff.empty:
        return None
    names = narrow_labels(option_labels(staff))
    if ui.role_plans(ctx.view.role):
        from_address(names)
    # Starts empty: a planner opens it to look someone up, so it asks whom rather than showing whoever comes
    # first by name. Find fills it in (views/search.py sets "my_person"), and so does a link (from_address). A name
    # typed and Enter never opens a near match: it lists who matches (pick_person).
    sid = pick_person(names, key="my_person", label="Whose schedule",
                      full=dict(zip(staff["staff_id"].astype(str), staff["name"].astype(str))),
                      help="Viewing as a staff member shows your own schedule here without asking.")
    if sid is None:
        return NOBODY
    return sid, ctx.staff_name(sid)


# ---------------------------------------------------------------------------
# A planner's person picker that never guesses (Someone's schedule, Someone's availability)
# ---------------------------------------------------------------------------
MATCHES_SHOWN = 8  # the people listed for a name typed; more say to type more of it
# Streamlit draws a name typed and not on the list as its first choice, "Add: <words>": here Enter on it lists the
# people who match (pick_person), so it says that instead. The words a screen reader hears stay Streamlit's own.
TYPED_CSS = """<style>
[data-testid="stSelectboxVirtualDropdown"] [data-key="__creatable__"] > * { font-size:0 !important; }
[data-testid="stSelectboxVirtualDropdown"] [data-key="__creatable__"] > *::after {
  content:"Press Enter to list everyone who matches"; font-size:.9rem; font-style:italic; }
</style>"""


def typed_matches(names: dict[str, str], typed: str, full: dict[str, str] | None = None) -> list[str]:
    """The ids, in the picker's order, whose words (or full name) hold every word typed, in any order and case:
    "ellis" finds "Ellis H. · Group facilitator · Groups & Military"; "rowan rec" the Rowan in Recreation."""
    wanted = [w for w in str(typed or "").lower().split() if w]
    if not wanted:
        return []
    found = []
    for sid, label in names.items():
        hay = f"{label} {(full or {}).get(sid, '')}".lower()
        if all(w in hay for w in wanted):
            found.append(sid)
    return found


def _pick(key: str, sid: str) -> None:
    """A match picked (a callback): the picker shows that person."""
    st.session_state[key] = sid


def pick_person(names: dict[str, str], *, key: str, label: str, help: str = "",
                full: dict[str, str] | None = None) -> str | None:
    """A planner's picker: the id picked, or None. It starts empty and opens a person only when one is picked from
    its list (or by Find, a link, or a match below). A name typed and Enter never opens the nearest match (Streamlit's
    own picker would take the first one it lists): it lists everyone who matches, each a button that opens them, and
    says so when nobody does. `full`: the full names to match too (staff only; the list shows first name and
    initial)."""
    st.html(TYPED_CSS)
    value = st.selectbox(label, list(names), format_func=lambda s: names.get(s, str(s)), key=key, index=None,
                         placeholder="Pick a person", accept_new_options=True, filter_mode="contains",
                         width=round(360 * ui.text_scale()), help=help or None,
                         label_visibility="collapsed" if ui.is_phone() else "visible")
    if value is None or value in names:
        return value
    typed = " ".join(str(value).split())
    found = typed_matches(names, typed, full)
    said = f"“{typed}”"
    if not found:
        st.markdown(f"<div class='rb-note'>{icons.icon('search')}<span>Nobody on the list matches "
                    f"{html.escape(said)}. Check the spelling, or open the list and pick a person.</span></div>",
                    unsafe_allow_html=True)
        return None
    shown = found[:MATCHES_SHOWN]
    head = ui.plural(len(found), "person matches", "people match")
    st.markdown(f"<div class='rb-note'>{icons.icon('search')}<span>{html.escape(head)} {html.escape(said)}. "
                f"{'Pick them' if len(found) == 1 else 'Pick one'}:</span></div>", unsafe_allow_html=True)
    with st.container(key=f"rb_pick_{key}", gap="small"):
        for sid in shown:
            st.button(names[sid], key=f"{key}_match_{sid}", icon=":material/person:", on_click=_pick,
                      args=(key, sid))
        if len(found) > len(shown):
            st.caption(f"And {len(found) - len(shown)} more: type more of the name.")
    return None


def option_labels(staff: pd.DataFrame) -> dict[str, str]:
    """{staff id: the picker's words}: "Sky L. · Instructor · Recreation" (first name and initial, role and program
    in words). Two people whose words would read the same get their full names."""
    def words(r: dict, full: bool) -> str:
        role = str(r.get("role") or "")
        bits = [str(r["name"]) if full else people.short_name(r["name"]), role[:1].upper() + role[1:],
                str(r.get("department") or "")]
        return " · ".join(b for b in bits if b and b != C.UNASSIGNED)
    recs = staff.to_dict("records")
    short = [words(r, False) for r in recs]
    twice = {w for w in short if short.count(w) > 1}
    return {str(r["staff_id"]): (words(r, True) if w in twice else w) for r, w in zip(recs, short)}


def narrow_labels(labels: dict[str, str]) -> dict[str, str]:
    """On a phone or with larger text, the picker's words are the name alone ("Ellis H."): the picked one is drawn in
    a box that can't wrap, so the rest would be cut. A name two people share keeps all its words."""
    if not (ui.is_phone() or ui.text_scale() > 1):
        return labels
    first = {sid: words.split(" · ")[0] for sid, words in labels.items()}
    seen = list(first.values())
    return {sid: (first[sid] if seen.count(first[sid]) == 1 else words) for sid, words in labels.items()}


# ---------------------------------------------------------------------------
# Someone's schedule by address: ?person=<staff id>&day=<date>&span=day|week (a role that plans only)
# ---------------------------------------------------------------------------
def _address() -> tuple[str, str, str]:
    q = st.query_params
    return str(q.get("person") or ""), str(q.get("day") or ""), str(q.get("span") or "")


def from_address(names: dict) -> None:
    """Open the person, day and span a link names (the picker, the shared day, "Show"), before the picker is drawn.
    Only a new address counts, so a choice made on the page since isn't undone by the address it left behind; a
    link back to the same person counts again once the picker has been cleared (leaving the page clears it). A
    staff id that isn't on the picker's list (a volunteer, someone gone from the calendars) opens nobody."""
    person, day, span = _address()
    if not person:
        return
    seen = "|".join((person, day, span))
    if seen == st.session_state.get(ADDRESS_QP) and st.session_state.get("my_person"):
        return
    st.session_state[ADDRESS_QP] = seen
    if person not in names:
        return
    st.session_state["my_person"] = person
    # The day is ui.current_day's to read (?day=): a link followed inside the session opens any day; a fresh visit
    # to a day gone by opens on today and offers that day (ui.had_day_line), as Home does.
    if day and day == st.session_state.get("_rb_day_qp"):
        try:
            ui.set_day(date.fromisoformat(day))  # the same address again (a link back): its day, as before
        except ValueError:
            pass
    st.session_state[SPAN_KEY] = SPAN_SLUGS.get(span.lower(), TWO_WEEKS)


def keep_address(staff_id: str, day: date, span: str) -> None:
    """Keep whom, which day and how much the page shows in the address while it's shown, so the link reloads (a
    staff id, never a name)."""
    slug = next((k for k, v in SPAN_SLUGS.items() if v == span), "")
    want = {"person": str(staff_id), "day": day.isoformat()}
    for k, v in want.items():
        if st.query_params.get(k) != v:
            st.query_params[k] = v
    if slug and st.query_params.get("span") != slug:
        st.query_params["span"] = slug
    elif not slug and "span" in st.query_params:
        del st.query_params["span"]
    st.session_state[ADDRESS_QP] = "|".join((want["person"], want["day"], slug))
    st.session_state["_rb_day_qp"] = want["day"]


def shown_range(day: date, span: str) -> tuple[date, date]:
    """(first, last) day shown: the day itself, its week Monday to Sunday, or two weeks from it."""
    if span == DAY:
        return day, day
    if span == WEEK:
        first = rules.week_start(day)
        return first, first + timedelta(days=6)
    return day, day + timedelta(days=SPANS[TWO_WEEKS] - 1)


def span_words(span: str) -> str:
    """'this day', 'this week', 'these two weeks': what the page shows, in a sentence."""
    return {DAY: "this day", WEEK: "this week"}.get(span, "these two weeks" if SPANS[TWO_WEEKS] == 14 else
                                                      f"these {SPANS[TWO_WEEKS]} days")


def range_words(first: date, last: date) -> str:
    """'Wed Dec 16' for one day, 'Mon Dec 14 – Sun Dec 20' for more."""
    one = f"{first:%a %b} {first.day}"
    return one if first == last else f"{one} – {last:%a %b} {last.day}"


def mine(ctx: ui.Context, staff_id: str, first: date, last: date) -> pd.DataFrame:
    """Everything the person is on from `first` to `last` (both included), cancelled ones left out."""
    ev = ui.in_range(ctx.snap.events, first, last)
    if ev.empty:
        return ev
    ev = ev[planning.on_mask(ev, staff_id) & (ev["status"] != "cancelled")]
    return ev.sort_values(["start", "title"])


def given_up(ctx: ui.Context, staff_id: str, first: date, last: date) -> pd.DataFrame:
    """What the person said they can't make, from `first` to `last`. They're off it now (no hours, not in
    the calendar file), but it stays listed so they can take it back."""
    ev = ui.in_range(ctx.snap.events, first, last)
    if ev.empty or "tags" not in ev.columns:
        return ev.iloc[0:0]
    ev = ev[ev["tags"].apply(lambda t: staff_id in planning.declined_by({"tags": t})).astype(bool)
            & (ev["status"] != "cancelled")]
    return ev.sort_values(["start", "title"])


def _time_off_days(ctx: ui.Context, staff_id: str, first: date, last: date) -> dict[date, str]:
    """Days with time off (approved, or asked for and waiting), in words. Never a reason. A day with both says the
    approved one: a copy still waiting never hides it."""
    out: dict[date, str] = {}
    exc = ctx.plans.availability_exceptions
    if exc.empty:
        return out
    exc = exc[(exc["staff_id"] == staff_id) & (exc["kind"] == "off") & exc["status"].isin(["approved", "proposed"])]
    exc = exc.assign(_ok=exc["status"] == "approved").sort_values("_ok", kind="stable")  # approved last: wins
    for r in exc.to_dict("records"):
        d = date.fromisoformat(str(r["day"])[:10])
        if first <= d <= last:
            span = (f"{assign._t12(r['start_time'])}–{assign._t12(r['end_time'])}" if r.get("start_time")
                    else "all day")
            out[d] = f"Time off, {span}" + (" · waiting for approval" if r["status"] == "proposed" else "")
    return out


# The ski sheet's supervisor halves said: "supervisor AM/PM" reads "Supervisor, morning and afternoon" (own_title; a
# staff member's Home and To do too; words.supervisor).
supervisor_words = words_mod.supervisor


def own_title(ev, ctx: ui.Context) -> str:
    """A booking on a person's own rows in words: its codes named (ui.title_words: "Ski lesson · R.B.", "Bus 05 ·
    Sample School pickup", "Manager on duty"); time off just "Time off" (never the sheet's "Pat Example OFF", never a
    reason); a code Roundup doesn't know left out ("Winter Club", never "PC ALL - Winter Club"); the ski sheet's
    supervisor halves said ("Ski & Snowboard shift · Supervisor, morning and afternoon",
    never "supervisor AM/PM")."""
    if str(ev.get("event_type") or "") == "time off":
        return "Time off"
    # A code Roundup doesn't know leading it is left out ("PC ALL - Winter Club" reads "Winter Club", as on the TV
    # board, tv.no_code): the row's kind ("Camp") and place say the rest.
    words = tv.no_code(ui.title_words(ev, ctx) or str(ev.get("title") or ""))
    return supervisor_words(words)


def closed_days(ctx: ui.Context, first: date, last: date) -> dict[date, str]:
    """{day: "Closed: Christmas Day"} for each day from `first` to `last` the center is closed (rules.closed_days: a
    red day, or a closure on the calendars that names no place), as Booking says it. Bookings on it still show."""
    return {d: rules.closed_reason(kind, name).rstrip(".")
            for d, (kind, name) in rules.closed_days(first, last, ctx.snap.events).items() if kind == rules.CLOSED}


def closed_html(words: str) -> str:
    """Under a closed day's heading: "Closed: Christmas Day", an icon and words, muted as time off is."""
    return f"<div class='rb-cell rb-off rb-closed'>{icons.icon('block')}{html.escape(ui.keep_together(words))}</div>"


def time_off_list(ctx: ui.Context, staff_id: str, first: date, last: date) -> pd.DataFrame:
    """Time off from both places it lives: Outlook entries (read-only) and Roundup (asked for or approved
    here). Never a reason."""
    rows = []
    for d, text in _time_off_days(ctx, staff_id, first, last).items():
        rows.append({"_d": d, "Day": f"{d:%a %b} {d.day}", "Time": text.split(", ", 1)[1].split(" · ")[0],
                     "Status": "Waiting for approval" if "waiting" in text else "Approved", "Kept in": "Roundup"})
    ev = ui.in_range(ctx.snap.events, first, last)
    if not ev.empty:
        ev = ev[(ev["event_type"] == "time off") & ev["staff"].apply(lambda s: staff_id in s)]
        for e in ev.to_dict("records"):
            d = e["start"].date()
            rows.append({"_d": d, "Day": f"{d:%a %b} {d.day}",
                         "Time": "all day" if e["all_day"] else rules.fmt_range(e["start"], e["end"]),
                         "Status": "On the calendar", "Kept in": "Outlook"})
    out = pd.DataFrame(rows, columns=["_d", "Day", "Time", "Status", "Kept in"])
    return out.sort_values("_d").drop(columns="_d").reset_index(drop=True)


def off_words(row: dict) -> str:
    """A row of time_off_list in words: "all day · Waiting for approval in Roundup", "all day · On the Outlook
    calendar". Never a reason."""
    where = "On the Outlook calendar" if row["Kept in"] == "Outlook" else f"{row['Status']} in Roundup"
    return f"{row['Time']} · {where}"


def _hours(ev) -> float:
    return 0.0 if ev["all_day"] else (ev["end"] - ev["start"]).total_seconds() / 3600


def time_off_spans(ctx: ui.Context, staff_id: str, first: date, last: date) -> dict[date, list[tuple]]:
    """The person's time off kept in Roundup, asked for ("proposed") or approved, by day:
    [(start, end, status)], start and end None for all day. Never a reason."""
    out: dict[date, list[tuple]] = {}
    exc = ctx.plans.availability_exceptions
    if exc is None or exc.empty:
        return out
    exc = exc[(exc["staff_id"] == staff_id) & (exc["kind"] == "off") & exc["status"].isin(["approved", "proposed"])]
    for r in exc.to_dict("records"):
        d = date.fromisoformat(str(r["day"])[:10])
        if first <= d <= last:
            start = planning._t(r.get("start_time"))
            span = (start, planning._t(r.get("end_time")) or time.max) if start else (None, None)
            out.setdefault(d, []).append((*span, str(r["status"])))
    return out


def away_from(ev, spans: dict[date, list[tuple]], staff_id: str = "") -> str:
    """'proposed' or 'approved' when the person's time off covers this booking (all day, or hours that overlap
    it; approved wins), '' when it doesn't. With `staff_id`, its away mark counts as approved too (time off on the
    schedule: the ski sheet's OFF, Outlook's, an approved coverage request; as todo.on_time_off reads it)."""
    if staff_id and str(staff_id) in away.who(ev):
        return "approved"
    begin, finish = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    d = begin.date()
    found = ""
    for start, end, status in spans.get(d, ()):
        if start is None or ev.get("all_day") or (datetime.combine(d, start) < finish
                                                  and begin < datetime.combine(d, end)):
            found = "approved" if "approved" in (found, status) else status
    return found


def away_words(status: str, volunteer: bool) -> str:
    """What a booking during time off says in place of Confirm and Can't make it."""
    who = "the volunteer team" if volunteer else "a program manager"
    return f"Time off asked for: {who} will find cover." if status == "proposed" else \
        f"Time off: {who} will find cover."


def _answer_row(ctx: ui.Context, ev: dict, staff_id: str, key: str, now, state: str, away: str = "") -> None:
    """Under a shift: whether it's confirmed (words and an icon, never color alone), then Confirm and
    Can't make it, or "I can make it after all" for one they gave up. During time off asked for or approved in
    Roundup (`away`) there's nothing to answer: one line says who finds cover instead."""
    may = answer.can_answer(ctx, staff_id) and answer.answerable(ev, now)
    if not (may or state):
        return
    off = bool(away) and may and state != "declined"
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_myans_{key}"):
        if not (off and not state):  # "Not confirmed yet" would ask for the answer the time off replaces
            st.markdown(answer.state_chip(state), unsafe_allow_html=True, width="content")
        if off:
            st.markdown(f"<span class='rb-muted'>{icons.icon('unavailable')}"
                        f"{html.escape(away_words(away, staff_id in ctx.volunteer_ids))}</span>",
                        unsafe_allow_html=True)
        elif may:
            answer.buttons(ctx, ev, staff_id, key, state=state, name=answer.words(ev))


def unanswered(ctx: ui.Context, events: pd.DataFrame, staff_id: str, first: date, last: date, now) -> list[str]:
    """The bookings on the page that still show Confirm, soonest first: not started (answer.answerable), no
    answer on file, and not during time off (those ask for no answer). Within the next two weeks these are
    todo.to_confirm's, the shifts Home's To do asks about."""
    if events.empty:
        return []
    spans = time_off_spans(ctx, staff_id, first, last)
    return [str(e["event_id"]) for e in events.to_dict("records")
            if answer.answerable(e, now) and not planning.answer_for(ctx.plans, e["event_id"], staff_id)
            and not away_from(e, spans, staff_id)]


def _confirm_all(ctx: ui.Context, events: pd.DataFrame, staff_id: str, first: date, last: date) -> None:
    """Confirm all, above the days, when two or more bookings on the page still wait for a Confirm (the same
    button as Home's To do: answer.confirm_all)."""
    ids = unanswered(ctx, events, staff_id, first, last, answer.now(ctx))
    if len(ids) < 2:
        return
    answer.confirm_all(ctx, ids, staff_id, "my-all")
    n = len(ids)
    ui.name_button("my-all", f"Confirm {'both' if n == 2 else f'all {n}'} shifts not confirmed yet, "
                             f"{first:%a %b} {first.day} to {last:%a %b} {last.day}")


def _agenda(ctx: ui.Context, events: pd.DataFrame, staff_id: str, first: date, last: date,
            gone: pd.DataFrame | None = None) -> None:
    off = _time_off_days(ctx, staff_id, first, last)
    shut = closed_days(ctx, first, last)
    gone = gone if gone is not None and not gone.empty else events.iloc[0:0]
    both = pd.concat([events, gone]) if not gone.empty else events
    days = sorted({d for d in both["start"].dt.date} | set(off) | set(shut)) if not both.empty \
        else sorted(set(off) | set(shut))
    if not days:
        st.info(f"Nothing on the shared calendars for {range_words(first, last)}.")
        return
    now = answer.now(ctx)
    gone_ids = set(gone["event_id"])
    spans = time_off_spans(ctx, staff_id, first, last)
    hits = hits_by_booking(conflict_hits(ctx, events, staff_id))
    for d in days:
        today = d == ui.today(ctx)
        # A date never splits, and no line starts with "·" (ui.keep_together). On a phone the short date, one line.
        ui.subsection(ui.keep_together(day_heading(d, today)))
        hours = usually(ctx, staff_id, d)
        if hours:
            st.caption(hours)
        if d in shut:
            st.markdown(closed_html(shut[d]), unsafe_allow_html=True)
        if d in off:
            st.markdown(f"<div class='rb-cell rb-off'>{html.escape(off[d])}</div>", unsafe_allow_html=True)
        todays = both[both["start"].dt.date == d].sort_values(["start", "title"]) if not both.empty else both
        for n, ev in enumerate(todays.to_dict("records")):
            when = "All day" if ev["all_day"] else rules.fmt_range(ev["start"], ev["end"])
            draft = planning.is_draft(ev)
            dropped = ev["event_id"] in gone_ids
            status = ("Can't make it · " if dropped else "✎ Draft · " if draft else
                      ("" if ev["status"] == "confirmed" else f"{ui.status_text(ev['status'])} · "))
            if not dropped and ui.changes(ctx, ev):  # a published Roundup plan changed it lately (never a draft's)
                status += f"{ui.CHANGED_LABEL} · "
            off_row = ev["event_type"] == "time off"  # "All day · Time off": no place, no kind said twice
            where = "" if off_row else ", ".join(x for x in [ev["location"], *ev["rooms"]] if x)
            # The booking in words ("Ski lesson · R.B.", "Bus 05 · Sample School pickup"), never a code alone.
            label = (f"**{ui._md(when)}** · {status}{ui._md(own_title(ev, ctx))}"
                     + (f" · {ui._md(where)}" if where else "") + ("" if off_row else f" · {ui._md(ui.type_label(ev))}"))
            cal = ev.get("cal") or "other"
            key = ui.wkey("my", d, n, ev["event_id"])
            mine_hits = [] if dropped else hits.get(str(ev["event_id"]), [])
            clash = any(h.get("severity") == "conflict" for h in mine_hits)
            # Given up: struck through (as a cancelled one is), and the words say so too. A conflict: dashed (snk).
            flag = ui.card_flag("cancelled" if dropped else "draft" if draft else ev["status"])
            st.button(label, key=f"evb-{cal}-{flag}-{'snk-' if clash else ''}{key}",
                      on_click=ui.open_details, args=([ev["event_id"]], PAGE, ev["title"]), width="stretch")
            _hit_lines(ctx, mine_hits)
            state = "declined" if dropped else planning.answer_for(ctx.plans, ev["event_id"], staff_id)
            _answer_row(ctx, ev, staff_id, f"my-a-{key}", now, state, away=away_from(ev, spans, staff_id))
    if days[-1] < last:
        st.caption(f"Nothing else on the shared calendars through {last:%a %b} {last.day}.")


def day_heading(d: date, today: bool) -> str:
    """A day's heading: "Sunday, December 27 · today" ("Sun Dec 27 · today" on a phone, on one line)."""
    words = f"{d:%a %b} {d.day}" if ui.is_phone() else f"{d:%A, %B} {d.day}"
    return words + (" · today" if today else "")


def usually(ctx: ui.Context, staff_id: str, d: date) -> str:
    """The hours the person said they can work on `d` (their weekly hours, or a week they sent for a set period;
    planning.hours_on), in words that can't be read as hours worked: "Usually available 9:00 AM–5:00 PM". ""
    with nothing on file, or none that day."""
    spans = [rules.fmt_range(datetime.combine(d, a), datetime.combine(d, b))
             for a, b in planning.hours_on(ctx.plans, staff_id, d) or () if a and b]
    return ui.keep_together("Usually available " + ", ".join(spans)) if spans else ""


def week_hours(ctx: ui.Context, staff_id: str, first: date) -> tuple[date, float, int]:
    """(Monday, hours, days working) for the week `first` falls in, Monday to Sunday whatever day the page opens
    on: every booking the person is on that week (rules.staff_daily_hours: merged, setup and takedown time
    included), a spot they picked up in Roundup too (planning.on_it: it never lists them in `staff`). The day
    panel's week line counts the same way (assistant.week_hours, which this is)."""
    return assistant.week_hours(ctx.snap.events, staff_id, first)


HOURS_TIP = "Monday to Sunday: everything on your schedule that week, setup and takedown time included."


def own_week_words(ctx: ui.Context, staff_id: str, first: date) -> str:
    """My schedule's week in one line, in words (no tiles): "35¾ of 40 hours this week · 5 days working" (no limit on
    file: "6½ hours this week · 2 days working"; another week: "in the week of Mon Dec 28"; nothing:
    "Nothing booked this week"). Monday to Sunday of the week `first` falls in (week_hours), hours to the quarter."""
    week, hours, days = week_hours(ctx, staff_id, first)
    when = "this week" if rules.week_start(ui.today(ctx)) == week else f"in the week of {week:%a %b} {week.day}"
    if not days:
        return f"Nothing booked {when}"
    w = assistant.week_numbers(ctx.snap.events, ctx.snap.staff, ctx.plans, staff_id, first)
    count = (f"{myday.hours_short(hours).removesuffix(' h')} of {myday.hours_spoken(w.limit)} {when}"
             if w.limit is not None else f"{myday.hours_spoken(hours)} {when}")
    return f"{count} · {ui.plural(days, 'day')} working"


def _summary(ctx: ui.Context, events: pd.DataFrame, staff_id: str, first: date,
             words: str = "these two weeks") -> None:
    """The week's hours in one line of words (own_week_words), never tiles; a conflict shows on its booking's row
    (_hit_lines), not as a count up here."""
    st.markdown(f"<p class='rb-dp-week' title='{html.escape(HOURS_TIP)}'>{icons.icon('time')}<span>"
                f"{html.escape(ui.keep_together(own_week_words(ctx, staff_id, first)))}</span></p>",
                unsafe_allow_html=True)


def _hit_words(ctx: ui.Context, hit: dict) -> str:
    """A hit on the person's booking in words, as Conflicts says it: their own outside-hours hit to them ("Check you
    can do …"), else its one thing to do (clash.headline), each booking by its name (details.named_words)."""
    from .. import clash
    from . import conflicts, details
    text = (conflicts._to_you(hit, ctx)[0] if conflicts._own(hit, ctx) else
            clash.headline(hit, ctx.by_id, names=clash.staff_names(ctx.snap.staff), resources=ctx.snap.resources))
    return details.named_words(ctx, text, hit)


def hits_by_booking(hits: pd.DataFrame) -> dict[str, list[dict]]:
    """{event id: the hits on it}, conflicts before checks (conflict_hits' rows)."""
    out: dict[str, list[dict]] = {}
    if hits is None or hits.empty:
        return out
    for h in sorted(hits.to_dict("records"), key=lambda h: h.get("severity") != "conflict"):
        for i in dict.fromkeys(str(x) for x in (h.get("event_ids") or [])):
            out.setdefault(i, []).append(h)
    return out


def _hit_lines(ctx: ui.Context, hits: list[dict]) -> None:
    """Under a booking: each conflict on it, "⚠︎ Conflict: Move one of Pat E.'s two bookings at 10:30 AM", and each
    check, "ⓘ Check: …" (a mark and words, never color alone)."""
    if not hits:
        return
    lines = []
    for h in hits:
        conflict = h.get("severity") == "conflict"
        kind, cls = ("\u26a0\ufe0e Conflict", "rb-attn") if conflict else ("\u24d8 Check", "rb-note")
        lines.append(f"<div class='{cls} rb-my-hit'><span><strong>{kind}:</strong> "
                     f"{html.escape(ui.keep_together(_hit_words(ctx, h)))}</span></div>")
    st.markdown("".join(lines), unsafe_allow_html=True)


def _weekly_hours(ctx: ui.Context, staff_id: str, on: date) -> None:
    pat = planning.pattern_text(ctx.plans, staff_id, on)
    if not pat:
        st.caption("No weekly hours on file yet. Until there are, Roundup doesn't judge when this person is available.")
    else:
        # A list whose words wrap in the narrow side column (a canvas table cut them off there).
        st.markdown(ui._kv([(wd, ui.keep_together(pat.get(i, "Off"))) for i, wd in enumerate(assign.WEEKDAYS)]),
                    unsafe_allow_html=True)
    later = ctx.plans.availability_patterns
    if not later.empty:
        later = later[(later["staff_id"] == staff_id) & (later["status"] == "approved")
                      & (later["effective_from"].astype(str).str[:10] > on.isoformat())]
        for r in later.sort_values(["effective_from", "weekday"]).to_dict("records"):
            start = date.fromisoformat(str(r["effective_from"])[:10])
            st.caption(f"From {start:%a %b} {start.day}: {assign.WEEKDAYS[int(r['weekday'])]}s, "
                       f"{assign._t12(r['start_time'])}–{assign._t12(r['end_time'])}")


def render(ctx: ui.Context) -> None:
    assign.show_done()
    answer.show_done()
    head = st.container()  # the page's h1 goes first, above the person picker
    picked = _person(ctx)
    if picked is None:
        with head:
            page_help.title(PAGE, "My schedule")
        if ctx.view.role in PERSONAL:
            st.info(UNMATCHED, icon=":material/link_off:")
        else:
            st.info("No staff found on the shared calendars.")
        return
    staff_id, name = picked
    if not staff_id:  # a planner's picker, still empty
        with head:
            page_help.title(PAGE, "My schedule", shown="Someone's schedule")
        st.info(PICK, icon=":material/person_search:")
        return
    planner = ctx.view.role not in PERSONAL  # Someone's schedule: a role that plans looking at someone
    day = ui.current_day(ctx)
    # "Show", below: read first, it sets the dates. Someone's schedule opens on their week; a staff member's or
    # volunteer's own on two weeks.
    span = st.session_state.setdefault(SPAN_KEY, WEEK if planner else TWO_WEEKS)
    span = span if span in SPANS else TWO_WEEKS
    first, last = shown_range(day, span)
    if ui.role_plans(ctx.view.role):
        keep_address(staff_id, day, span)
    if planner:
        sched, avail_tab = _tabs()
        with head:  # drawn above the tabs: the dates shown are on the title row while the Schedule tab is open
            page_help.title(PAGE, "My schedule", shown=title_words(f"{name}'s schedule", first, last, sched.open))
            ui.had_day_line(ctx, PAGE)  # a fresh visit to a day gone by opened on today: that day, once
        with avail_tab:
            if avail_tab.open:
                _availability_tab(ctx, staff_id)
        with sched:
            if sched.open:
                _toolbar(ctx, span, first, last)
                _someone(ctx, staff_id, name, first, last, span)
        ui.board_clicks(PAGE)  # once: a booking on the pictures (day_panel) opens Details
        ui.show_details(ctx, PAGE)
        return
    with head:
        page_help.title(PAGE, "My schedule", shown=title_words("My schedule", first, last))
        ui.had_day_line(ctx, PAGE)  # a fresh visit to a day gone by opened on today: that day, once
    _toolbar(ctx, span, first, last)
    events = mine(ctx, staff_id, first, last)
    # On a phone the first booking comes first, on the first screen: the week's hours follow the days there.
    phone = ui.is_phone()
    if not phone:
        _summary(ctx, events, staff_id, first, span_words(span))
    # On a phone, or with extra-large text, the side column goes under the days: beside them it's too narrow
    # for its words and the time-off form's dates.
    stacked = phone or ui.text_scale() >= 1.5
    main, side = (st.container(), st.container()) if stacked else st.columns([2.1, 1], gap="large")
    with main:
        ui.section("Day by day")
        if answer.can_answer(ctx, staff_id):
            planner_words = "the volunteer team" if staff_id in ctx.volunteer_ids else "your program manager"
            st.caption(("Confirm each shift. Can't make one? Say so here, no need to say why." if phone else
                        f"Confirm each shift so {planner_words} knows you'll be there. Can't make one? Say so here, "
                        "no need to say why.") if ctx.view.staff_id == staff_id else
                       "Mark a shift confirmed, or can't make it, for someone who phoned in.")
            _confirm_all(ctx, events, staff_id, first, last)
        _agenda(ctx, events, staff_id, first, last, gone=given_up(ctx, staff_id, first, last))
        if phone:
            _summary(ctx, events, staff_id, first, span_words(span))
        if stacked:  # on a phone, under the week; beside the days on a computer (the side column's first part)
            _calendar_file(ctx, events, name, first, span)
    with side:
        if not stacked:
            _calendar_file(ctx, events, name, first, span)
        _side(ctx, staff_id, first)
    ui.board_clicks(PAGE)  # once: a person's day in the Assign pop-up (day_panel) opens Details
    ui.show_details(ctx, PAGE)


def title_words(lead: str, first: date, last: date, dated: bool = True) -> str:
    """The title with the dates shown on its row: "My schedule · Sun Dec 27 – Sat Jan 9", "Ellis Heron's schedule ·
    Wed Dec 30" (each date whole; help.title keeps the page's name in front for screen readers). `dated` False: the
    title alone (Someone's schedule's Availability tab)."""
    if not dated:
        return lead
    one = ui.keep_together(f"{first:%a %b} {first.day}")
    if first == last:
        return f"{lead} · {one}"
    # On a phone a range drops its weekdays ("Dec 27 – Jan 9"), so the title takes a line less above the days.
    fmt = "%b" if ui.is_phone() else "%a %b"
    return f"{lead} · {ui.keep_together(f'{first:{fmt}} {first.day}')} – {ui.keep_together(f'{last:{fmt}} {last.day}')}"


def _toolbar(ctx: ui.Context, span: str, first: date, last: date) -> None:
    """Today, the arrows (by what "Show" shows) and "Show"; the dates are on the title row (title_words)."""
    step = SPANS[span]
    for key, words in zip(("my_prev", "my_next"), STEP_NAMES.get(span, ())):
        ui.name_button(key, words)  # the arrows' spoken names follow "Show" (ui.BUTTON_NAMES has two weeks)
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="my_toolbar"):
        st.button("Today", key="my_today", on_click=ui.set_day, args=(ui.today(ctx),))
        st.button("", key="my_prev", on_click=ui.shift_day, args=(-step,), icon=":material/chevron_left:")
        st.button("", key="my_next", on_click=ui.shift_day, args=(step,), icon=":material/chevron_right:")
        # On a phone "2 weeks", so the three fit one row even with extra-large text.
        st.segmented_control("Show", list(SPANS), key=SPAN_KEY, required=True, label_visibility="collapsed",
                             format_func=lambda s: "2 weeks" if s == "Two weeks" and ui.is_phone() else s)


def _calendar_file(ctx: ui.Context, events: pd.DataFrame, name: str, first: date, span: str) -> None:
    """Add to my calendar: what the page shows as a calendar file (.ics), a copy, not a live feed. Nothing when
    nothing is booked. Staff only, volunteers counted (ics.to_ics(roster=, plans=))."""
    if events.empty:
        return
    st.download_button(
        "Add these to my calendar (.ics)",
        to_ics(events, f"{C.APP_NAME} – {name}", roster=ctx.roster, plans=ctx.plans).encode("utf-8"),
        file_name=f"roundup-my-schedule-{first:%Y%m%d}.ics", mime="text/calendar", key="my_ics",
        on_click="ignore", icon=":material/download:",
        help="Opens in Outlook, Google Calendar or a phone. It's a copy: download it again after changes.")
    st.caption(f"A copy of {span_words(span)}, not a live feed: download it again when the schedule changes.")


def _side(ctx: ui.Context, staff_id: str, first: date) -> None:
    """The side column: weekly hours (and changing them), time off (and asking for or adding it), what waits for
    approval."""
    ui.section("Weekly hours")
    _weekly_hours(ctx, staff_id, first)
    own = ctx.view.role in PERSONAL and ctx.view.staff_id == staff_id
    if own and ui.PAGES.get("my-availability") is not None:
        st.page_link(ui.PAGES["my-availability"], label="Send my availability", icon=":material/event_available:")
    elif ctx.can("availability") and assign.decides(ctx, staff_id):
        with st.expander("Change weekly hours", icon=":material/schedule:"):
            assign.hours_form(ctx, staff_id, "my-h", first)
    elif ctx.can("availability"):  # the store refuses it too (store.decides_for)
        st.caption("Not in My programs: Leadership or their own program manager changes their weekly hours.")
    ui.section("Time off")
    off = time_off_list(ctx, staff_id, first, first + timedelta(days=60))
    if off.empty:
        st.caption("No time off in Outlook or Roundup in the next 60 days.")
    else:
        st.markdown(ui._kv([(r["Day"], ui.keep_together(off_words(r))) for r in off.to_dict("records")]),
                    unsafe_allow_html=True)
    if ctx.can("availability") or own:
        with st.expander("Add time off" if assign.time_off_at_once(ctx, staff_id) else "Ask for time off",
                         icon=":material/event_busy:"):
            assign.time_off_form(ctx, staff_id, "my-o", first)
    if waiting_shown(ctx, staff_id):  # never an empty "Waiting for approval"
        ui.section("Waiting for approval")
        assign.pending_list(ctx, {staff_id}, key="my-pend")
    if not (ctx.can("availability") or own):
        st.caption(f"Viewing as {ctx.view.role}: staff send their own availability and ask for time off; "
                   "program managers approve them.")


def waiting_shown(ctx: ui.Context, staff_id: str) -> bool:
    """Whether the side column draws "Waiting for approval": something of theirs waits (assign._pending), or what an
    Approve or Decline there just did is still to be said (its line stays where the row was)."""
    if assign._pending(ctx, {staff_id}):
        return True
    return any(str(w).startswith("my-pend-") for w in st.session_state.get(assign.NOTES, {}))


# ---------------------------------------------------------------------------
# Someone's schedule: a role that plans looking at someone
# ---------------------------------------------------------------------------
def _tabs():
    """Schedule and Availability; ?tab=availability opens the second (and stays in the address while it's open).
    Only the open tab is worked out."""
    asked = str(st.query_params.get("tab") or "").lower()
    if asked == "availability" and asked != st.session_state.get("_rb_my_tab_qp"):
        st.session_state[TAB_KEY] = TABS[1]  # a link or a reload names the tab
    st.session_state["_rb_my_tab_qp"] = asked
    shown = st.tabs(list(TABS), key=TAB_KEY, on_change="rerun")
    now = st.session_state.get(TAB_KEY)
    slug = "availability" if now == TABS[1] else ""
    st.session_state["_rb_my_tab_qp"] = slug
    if slug and st.query_params.get("tab") != slug:
        st.query_params["tab"] = slug
    elif not slug and "tab" in st.query_params:
        del st.query_params["tab"]
    return shown


def _availability_tab(ctx: ui.Context, staff_id: str) -> None:
    """Their My availability, in the third person (my_availability.person_view); read-only where the store
    wouldn't let this role save it."""
    from . import my_availability
    found = ctx.snap.staff[ctx.snap.staff["staff_id"].astype(str) == str(staff_id)]
    if found.empty:
        st.info("They aren't on the staff list any more.")
        return
    my_availability.person_view(ctx, found.iloc[0].to_dict())


def conflict_hits(ctx: ui.Context, events: pd.DataFrame, staff_id: str) -> pd.DataFrame:
    """The open hits on anything the person is on (allowed and "not a problem" left out), a staff rule only when
    it's about them: what My schedule counts."""
    v = ctx.violations
    v = v[~v["severity"].isin(rules.QUIET)] if not v.empty else v
    if v.empty or events.empty:
        return v.iloc[0:0]
    ids = set(events["event_id"])
    probs = v[v["event_ids"].apply(lambda e: bool(set(e) & ids))]
    return probs[(~probs["rule_id"].isin(rules.STAFF_RULES)) | (probs["subject"] == ctx.staff_name(staff_id))] \
        if not probs.empty else probs


def answer_counts(ctx: ui.Context, events: pd.DataFrame, staff_id: str, first: date, last: date,
                  now) -> tuple[int, int, int]:
    """(confirmed, not confirmed yet, conflicts) for the person's bookings shown: answered "confirmed" (started or
    not), still asking for a Confirm (unanswered: not started, no answer, not during time off), and the conflicts
    on them (conflict_hits, severity "conflict")."""
    if events.empty:
        return 0, 0, 0
    yes = sum(1 for e in events.to_dict("records")
              if e["event_type"] in planning.CONFIRM_TYPES and not planning.is_draft(e)
              and planning.answer_for(ctx.plans, e["event_id"], staff_id) == "confirmed")
    waiting = len(unanswered(ctx, events, staff_id, first, last, now))
    hits = conflict_hits(ctx, events, staff_id)
    clashes = int((hits["severity"] == "conflict").sum()) if not hits.empty else 0
    return yes, waiting, clashes


def counts_words(confirmed: int, waiting: int, conflicts: int) -> str:
    """'✓ 4 confirmed · ? 3 not confirmed yet · ⚠︎ 1 conflict' (the conflicts only when there are some)."""
    parts = [f"\u2713 {confirmed} confirmed", f"? {waiting} not confirmed yet"]
    if conflicts:
        parts.append(f"\u26a0\ufe0e {ui.plural(conflicts, 'conflict')}")
    return " · ".join(parts)


def week_words(ctx: ui.Context, staff_id: str, day: date) -> str:
    """Their week in one line, hours to the quarter: '8¾ of 40 h this week · days off Sat, Sun' (salaried: '32 h
    this week'), with 'over the limit' and 'fewer than 2 days off' when the rules would flag it. The numbers are
    assistant.week_line's; 'this week' is Utah's, else 'in the week of Mon Dec 28'."""
    w = assistant.week_numbers(ctx.snap.events, ctx.snap.staff, ctx.plans, staff_id, day)
    today = ui.today(ctx)
    when = ("this week" if rules.week_start(today) == w.monday else f"in the week of {w.monday:%a %b} {w.monday.day}")
    hours = myday.hours_short(w.hours)
    count = (f"{hours.removesuffix(' h')} of {myday.hours_short(w.limit)} {when}" if w.limit is not None
             else f"{hours} {when}")
    parts = [count, assistant._days_off_words(w.days_off)]
    if w.over:
        parts.append("over the limit")
    if w.short:
        parts.append(f"fewer than {w.min_off} days off")
    return " · ".join(parts)


def _booking_words(ctx: ui.Context, ev) -> str:
    """'Archery · Morning Group, Wed 10:30 AM': the booking in words for a done line (never a code)."""
    start = pd.Timestamp(ev["start"])
    at = "all day" if ev.get("all_day") else rules.fmt_time(start)
    return f"{ui.title_words(ev, ctx)}, {start:%a} {at}"


def _confirm_for(ctx: ui.Context, staff_id: str, event_id: str, words: str, where: str) -> None:
    """Confirm for them (a callback): answer "confirmed" for the person (the planner's confirmations right), and
    say so with Undo: '✓ Confirmed for Sky L.: Archery, Wed 10:30 AM'. Offers still open for it close, as a
    confirm does anywhere (offer.close_filled)."""
    who = answer._who(ctx, staff_id)
    named = "A volunteer" if staff_id in ctx.volunteer_ids else who[:1].upper() + who[1:]
    st.session_state.pop(CONFIRMED_FOR, None)
    try:
        row_id = ctx.store.confirm_shift(ctx.view.role, ctx.view.staff_id, staff_id, event_id, "confirmed",
                                         summary=f"{named} confirmed: {words}",
                                         volunteer=staff_id in ctx.volunteer_ids)
    except rstore.NotAllowed as e:
        assign.note(str(e), where, ok=False)
        return
    from . import offer
    offer.close_filled(ctx.store, ctx.view.role, ctx.snap.mode, [event_id])
    st.session_state[CONFIRMED_FOR] = (f"Confirmed for {who}: {words}", int(row_id),
                                       rstore.saved_row(ctx.store.get("confirmations", int(row_id))), where)


def _undo_confirm(ctx: ui.Context, row_id: int, expect: dict, words: str, where: str) -> None:
    """Undo (a callback): take back the answer Confirm for them saved, only while it's still the one it saved."""
    st.session_state.pop(CONFIRMED_FOR, None)
    try:
        gone = bool(expect) and ctx.store.remove("confirmations", int(row_id), ctx.view.role,
                                                 f"Undone: {words}", expect=expect)
    except rstore.NotAllowed as e:
        assign.note(str(e), where, ok=False)
        return
    assign.note(f"Undone: {words} is waiting for a confirm again." if gone else assign.NOTHING_TO_UNDO, where,
                ok=gone)


def _confirmed_line(ctx: ui.Context) -> None:
    """What Confirm for them did, with Undo, until the next click."""
    found = st.session_state.get(CONFIRMED_FOR)
    if not found:
        return
    words, row_id, expect, where = found
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key="rb_my_confirmed"):
        st.markdown(answer.done_html(True, words), unsafe_allow_html=True, width="content")
        ui.action_button("undo", "Undo", "my-confirmed-undo", f"Undo: {words}", on_click=_undo_confirm,
                         args=(ctx, row_id, expect, words.removeprefix("Confirmed for "), where))


def _someone(ctx: ui.Context, staff_id: str, name: str, first: date, last: date, span: str) -> None:
    """Someone's schedule's Schedule tab: the week's hours and answers counted, then each day drawn (day_panel's
    grid) with a row per booking under it, and the side column."""
    events = mine(ctx, staff_id, first, last)
    gone = given_up(ctx, staff_id, first, last)
    now = answer.now(ctx)
    short = ui.name_or_someone(ctx, staff_id)
    _confirmed_line(ctx)
    assign.show_done("my-someone")
    yes, waiting, clashes = answer_counts(ctx, events, staff_id, first, last, now)

    def summary() -> None:
        st.markdown(f"<p class='rb-dp-week'>{icons.icon('time')}<span>"
                    f"{html.escape(ui.keep_together(week_words(ctx, staff_id, first)))}</span></p>"
                    f"<p class='rb-my-counts'>{html.escape(ui.keep_together(counts_words(yes, waiting, clashes)))}</p>",
                    unsafe_allow_html=True)
        if answer.can_answer(ctx, staff_id):
            _confirm_all(ctx, events, staff_id, first, last)

    # On a phone today's picture comes first, on the first screen: the week's line, the answers counted and
    # Confirm all follow the days there. On a computer they lead.
    phone = ui.is_phone()
    if not phone:
        summary()
    stacked = phone or ui.text_scale() >= 1.5
    main, side = (st.container(), st.container()) if stacked else st.columns([2.1, 1], gap="large")
    with main:
        _week_drawn(ctx, events, gone, staff_id, short, first, last, now)
        if phone:
            summary()
    with side:
        _side(ctx, staff_id, first)


EARLY_KEY = "_rb_my_early"  # Someone's schedule: the days before today shown (a toggle, kept for the session)


def earlier_days(days: list[date], today: date) -> list[date]:
    """The days shown before today, when today is one of them and not the first: they fold, so today's picture is
    on the first screen (as the program week boards fold "Earlier this week"); a toggle shows them."""
    return [d for d in days if d < today] if today in days else []


def early_words(earlier: list[date], shown: bool) -> str:
    """'Before today: Mon Dec 21 – Sat Dec 26 · Show' ('· Hide' while they show; one day: 'Mon Dec 21')."""
    a, b = earlier[0], earlier[-1]
    when = f"{a:%a %b} {a.day}" + ("" if a == b else f" – {b:%a %b} {b.day}")
    # A date never splits, and no line starts with "·" or "–" (ui.keep_together).
    return ui.keep_together(f"Before today: {when} · {'Hide' if shown else 'Show'}")


def _toggle_early() -> None:
    st.session_state[EARLY_KEY] = not st.session_state.get(EARLY_KEY)


def _week_drawn(ctx: ui.Context, events: pd.DataFrame, gone: pd.DataFrame, staff_id: str, short: str, first: date,
                last: date, now) -> None:
    """Each day shown: its heading, the person's day on the Team day's grid (day_panel: usual hours, time off, each
    booking a bar that opens Details), then a row per booking with what a planner can do about it."""
    from . import day_panel
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    earlier = earlier_days(days, ui.today(ctx))
    if earlier:  # today on the first screen: the days before it fold under one quiet toggle
        shown = bool(st.session_state.get(EARLY_KEY))
        st.button(early_words(earlier, shown), key="my_early", type="tertiary", on_click=_toggle_early,
                  icon=":material/expand_less:" if shown else ":material/expand_more:")
        if not shown:
            days = [d for d in days if d not in earlier]
    parts = {d: day_panel._person_parts(ctx, staff_id, d) for d in days}
    widths = sorted({n for _, n in parts.values() if n})
    st.html("<style>" + day_panel.CSS + "\n".join(day_panel._cols_css(n) for n in widths) + "</style>")
    off = _time_off_days(ctx, staff_id, first, last)
    shut = closed_days(ctx, first, last)
    spans = time_off_spans(ctx, staff_id, first, last)
    hits = hits_by_booking(conflict_hits(ctx, events, staff_id))
    both = pd.concat([events, gone]) if not gone.empty else events
    gone_ids = set(gone["event_id"]) if not gone.empty else set()
    for d in days:
        today = d == ui.today(ctx)
        # A date never splits, and no line starts with "·" (ui.keep_together).
        ui.subsection(ui.keep_together(day_heading(d, today)))
        if d in shut:
            st.markdown(closed_html(shut[d]), unsafe_allow_html=True)
        if d in off:
            st.markdown(f"<div class='rb-cell rb-off'>{html.escape(off[d])}</div>", unsafe_allow_html=True)
        body = parts[d][0]
        if body:
            st.markdown(body, unsafe_allow_html=True)
        todays = both[both["start"].dt.date == d].sort_values(["start", "title"]) if not both.empty else both
        recs = todays.to_dict("records") if not todays.empty else []
        asks = set(unanswered(ctx, todays, staff_id, d, d, now)) if recs else set()
        waiting = [str(e["event_id"]) for e in recs if e["event_id"] not in gone_ids and str(e["event_id"]) in asks]
        if len(waiting) >= 2 and answer.can_answer(ctx, staff_id):
            answer.confirm_day(ctx, waiting, staff_id, f"my-day-{d.isoformat()}", day=d,
                               what=f"{ui.plural(len(waiting), 'booking')} for {short}")
        for n, ev in enumerate(recs):
            dropped = ev["event_id"] in gone_ids
            _booking_row(ctx, ev, staff_id, short, d, n, now, dropped=dropped,
                         away=away_from(ev, spans, staff_id), hits=[] if dropped else hits.get(str(ev["event_id"]), []))


def _booking_row(ctx: ui.Context, ev: dict, staff_id: str, short: str, d: date, n: int, now, *, dropped: bool,
                 away: str, hits: list[dict] | None = None) -> None:
    """One booking under the day's picture: the booking (it opens Details), its answer, then Confirm for them and
    Can't make it (or "I can make it after all"), Mark <name> out and Find cover."""
    from . import fill
    when = "All day" if ev["all_day"] else rules.fmt_range(ev["start"], ev["end"])
    draft = planning.is_draft(ev)
    status = ("Can't make it · " if dropped else "✎ Draft · " if draft else
              ("" if ev["status"] == "confirmed" else f"{ui.status_text(ev['status'])} · "))
    if not dropped and ui.changes(ctx, ev):
        status += f"{ui.CHANGED_LABEL} · "
    label = f"**{ui._md(when)}** · {status}{ui._md(own_title(ev, ctx))}"
    cal = ev.get("cal") or "other"
    key = ui.wkey("my-s", d, n, ev["event_id"])
    flag = ui.card_flag("cancelled" if dropped else "draft" if draft else ev["status"])
    clash = any(h.get("severity") == "conflict" for h in hits or ())
    st.button(label, key=f"evb-{cal}-{flag}-{'snk-' if clash else ''}{key}", on_click=ui.open_details,
              args=([ev["event_id"]], PAGE, ev["title"]), width="stretch")
    _hit_lines(ctx, hits or [])
    state ="declined" if dropped else planning.answer_for(ctx.plans, ev["event_id"], staff_id)
    may = answer.can_answer(ctx, staff_id) and answer.answerable(ev, now)
    eid = str(ev["event_id"])
    on_it = not dropped and staff_id in (ev.get("staff") or [])
    mark_out = on_it and ui.PAGES.get("callout") is not None and staff_id in ui.mark_out_ids(ctx, ev)
    cover = fill.fillable(ctx, ev) and pd.Timestamp(ev["end"]) > pd.Timestamp(now) and (on_it or dropped)
    if not (may or state or mark_out or cover):
        return
    words = _booking_words(ctx, ev)
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key=f"rb_mys_{key}"):
        if away and may and state != "declined":
            st.markdown(f"<span class='rb-muted'>{icons.icon('unavailable')}"
                        f"{html.escape(away_words(away, staff_id in ctx.volunteer_ids))}</span>",
                        unsafe_allow_html=True, width="content")
        else:
            if state or may:
                st.markdown(answer.state_chip(state), unsafe_allow_html=True, width="content")
            if may and not state:
                ui.action_button("confirm", "Confirm for them", f"my-s-yes-{key}", f"Confirm for {short}: {words}",
                                 on_click=_confirm_for, args=(ctx, staff_id, eid, words, "my-someone"))
            if may:
                answer.buttons(ctx, ev, staff_id, f"my-s-a-{key}", state=state, name=words, confirm=False)
        if mark_out:
            st.page_link(ui.PAGES["callout"], label=f"Mark {short} out", icon=":material/person_off:",
                         query_params={"person": staff_id, "day": max(pd.Timestamp(ev["start"]).date(),
                                                                       ui.today(ctx)).isoformat()})
        if cover:
            k = f"my-s-cover-{key}"
            st.button("Find cover", key=k, icon=":material/person_search:", on_click=fill.open_fill,
                      args=(eid, "staff", staff_id if on_it else "", f"Cover for {short}"), kwargs={"page": PAGE})
            ui.name_button(k, f"Find cover for {short}: {words}")
