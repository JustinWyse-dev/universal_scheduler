"""My availability: an instructor or a volunteer says when they can work, in a minute, on a phone.

Top: anything they've been asked for ("Winter session availability · due Fri Dec 18") and where their
answer stands. Then one form: tick the parts of each weekday they can work, pick any dates they can't,
and send. An instructor's goes to a program manager to approve; a volunteer's is saved at once. Only a change
is sent: a day left as it is keeps its exact hours on file (the ticks only round them), Send waits for a
change and for at least one tick, and bookings the new hours would leave out are listed first and need "Send
anyway". "Not available on any of these dates" is its own answer, sent only after a yes. When nothing has
changed, one button says so. Underneath: what they've sent before.

Their usual week is said once, in words, at the top (usual_words: "Your usual week: weekday mornings; Mon, Wed and
Fri afternoons"). The grid has no toolbar; on a phone or with larger text each day is a row of Morning, Afternoon and
Evening buttons (st.pills), so the words stay whole. An instructor's change says "A program manager approves it."

Program managers (and the volunteer team, for volunteers) can open anyone's and fill it in for them; their
picker starts empty, their own programs' people first. A planner reads it in the third person ("Their usual week",
"Dates they can't make", "Save their availability"), and where the store wouldn't let them save it (store.RIGHTS,
store.decides_for) it is read-only. Someone's schedule draws the same view on its Availability tab (person_view).
An instructor or volunteer Roundup can't match to anyone never gets that picker: only UNMATCHED.
No reason is ever asked for or kept for time off.
"""
from __future__ import annotations

import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import avail, icons, planning, people, rules, ui
from .. import config as C
from .. import help as page_help
from . import assign
from .my_schedule import UNMATCHED, narrow_labels, pick_person
from ..store import NotAllowed

PAGE = "my-availability"
OWN_ROLES = ("Staff member", "Volunteer")
PICK = "Pick a person to see their availability."  # a planner's empty picker, said as My schedule says it


def _choices(ctx: ui.Context) -> pd.DataFrame:
    """Whose availability a planner may open, in the picker's order: a program manager's own programs' staff
    first, then volunteers, My programs' first (anyone else: all staff, then volunteers), each group by name. What
    a program manager saves counts at once, so only for the people in My programs (store.decides_for: the form shows
    only for them). The volunteer team picks among volunteers only."""
    staff = ctx.snap.staff
    volunteers = staff[staff["role"] == "volunteer"].sort_values("name")
    if ctx.view.role == "Volunteer team":
        return volunteers
    workers = staff[staff["role"] != "volunteer"]
    if ctx.view.programs:
        workers = workers[workers["department"].isin(ctx.view.programs)]
        volunteers = volunteers.assign(_later=~volunteers["department"].isin(ctx.view.programs)).sort_values(
            ["_later", "name"], kind="stable").drop(columns="_later")
    return pd.concat([workers.sort_values("name"), volunteers])


def _person(ctx: ui.Context) -> dict | None:
    """The person whose availability this is: a staff member's or volunteer's own, or the one a planner picked
    (nobody until they pick: the picker starts empty, never on whoever comes first by name)."""
    staff = ctx.snap.staff
    if ctx.view.role in OWN_ROLES:
        # Their own availability or nothing: never a picker of everyone's.
        row = staff[staff["staff_id"] == ctx.view.staff_id] if ctx.view.staff_id else staff.iloc[0:0]
        return row.iloc[0].to_dict() if not row.empty else None
    pool = _choices(ctx)
    if pool.empty:
        return None
    labels = {r["staff_id"]: (people.short_name(r["name"]) if r["role"] == "volunteer" else r["name"]) + f" · {r['role']}"
              for r in pool.to_dict("records")}
    labels = narrow_labels(labels)
    # A name typed and Enter lists who matches and opens nobody until one is picked (my_schedule.pick_person).
    sid = pick_person(labels, key="ma_person", label="Whose availability",
                      help="Instructors and volunteers open their own here without being asked.")
    if sid is None:
        return None
    return pool[pool["staff_id"] == sid].iloc[0].to_dict()


def _own(ctx: ui.Context, person: dict) -> bool:
    """Is this the person's own availability (said to them as "you"), or a planner's look at someone's ("they")?"""
    return ctx.view.role in OWN_ROLES and ctx.view.staff_id == person["staff_id"]


def _name(person: dict) -> str:
    """A planner's words for the person: a volunteer by first name and initial, staff by name."""
    return people.short_name(person["name"]) if person["role"] == "volunteer" else person["name"]


READ_ONLY = "They change it on My availability."
SENDING = "You're sending"
APPROVES = "A program manager approves it. Until then your current availability stands."
_WEEKDAYS, _WEEKEND = (0, 1, 2, 3, 4), (5, 6)


def _days_words(days: list[int]) -> str:
    """'Mon, Wed and Fri' (weekdays by their short names, in week order)."""
    names = [avail.WEEKDAYS[d][:3] for d in sorted(days)]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _part_phrase(days: tuple[int, ...], parts: list[str]) -> str:
    """'weekday mornings', 'Mon, Wed and Fri afternoons', 'mornings and evenings every day', 'weekends, all day'."""
    whole = len(parts) == len(avail.PARTS)
    nouns = " and ".join(p.lower() + "s" for p in parts)
    if days == tuple(range(7)):
        return "every day, all day" if whole else f"{nouns} every day"
    lead = "weekday" if days == _WEEKDAYS else "weekend" if days == _WEEKEND else _days_words(list(days))
    if whole:
        return f"{lead}s, all day" if days in (_WEEKDAYS, _WEEKEND) else f"{lead}, all day"
    return f"{lead} {nouns}"


def _hours_phrase(days: tuple[int, ...], hours: str) -> str:
    """'Wed 8:30 AM–5:00 PM', 'weekdays 9:00 AM–3:00 PM', 'every day 9:00 AM–3:00 PM'."""
    lead = ("every day" if days == tuple(range(7)) else "weekdays" if days == _WEEKDAYS else
            "weekends" if days == _WEEKEND else _days_words(list(days)))
    return f"{lead} {hours}"


def usual_words(spans: dict | None) -> str:
    """The usual week on file in words, said once: "weekday mornings; Mon, Wed and Fri afternoons". A day whose hours
    are exactly some parts of the day is said by its parts, each part with the days it's on, parts on the same days
    together ("weekday mornings and afternoons"); a day with other hours says them, days with the same hours together
    ("Wed 8:30 AM–5:00 PM; Thu, Fri, Sat and Sun 8:30 AM–3:30 PM"). "" with nothing on file or no hours."""
    items: dict[int, list[tuple[str, str]]] = {}
    for wd, a, b in avail.as_list(spans):
        items.setdefault(int(wd), []).append((a, b))
    by_part: dict[str, list[int]] = {}
    by_hours: dict[str, list[int]] = {}
    for wd in sorted(items):
        got = sorted(items[wd])
        parts = [p for p in avail.PARTS if any(a <= C.AVAILABILITY_PARTS[p][0] and C.AVAILABILITY_PARTS[p][1] <= b
                                               for a, b in got)]
        if parts and [(a, b) for _, a, b in avail.grid_to_spans({wd: set(parts)})] == got:
            for p in parts:
                by_part.setdefault(p, []).append(wd)
        else:
            by_hours.setdefault(", ".join(f"{avail._clock(a)}–{avail._clock(b)}" for a, b in got), []).append(wd)
    same: dict[tuple[int, ...], list[str]] = {}
    for p in avail.PARTS:
        if p in by_part:
            same.setdefault(tuple(by_part[p]), []).append(p)
    bits = [_part_phrase(days, parts) for days, parts in same.items()]
    bits += [_hours_phrase(tuple(days), hours) for hours, days in by_hours.items()]
    return "; ".join(bits)


def usual_html(person: dict, spans: dict | None, own: bool) -> str:
    """"Your usual week: weekday mornings; Mon, Wed and Fri afternoons." (to a planner "Their usual week: …"), once on
    the page; with nothing on file it says Roundup doesn't judge when they're free until there is."""
    who = "Your" if own else "Their"
    found = usual_words(spans) if spans is not None else ""
    if spans is None:
        text = (f"nothing on file yet. Until there is, Roundup doesn't judge when "
                f"{'you are' if own else 'they are'} free.")
    else:
        text = assign.full_stop(found) if found else "not available on any day."
    return (f"<div class='rb-summary rb-usual'>{icons.icon('schedule')}<span><strong>{who} usual week:</strong> "
            f"{html.escape(ui.keep_together(text))}</span></div>")


def _may_send(ctx: ui.Context, person: dict) -> bool:
    """Their own, or a planner's for someone whose availability it decides (assign.decides: My programs)."""
    own = ctx.view.role in OWN_ROLES and ctx.view.staff_id == person["staff_id"]
    return own or (ctx.can("availability") and assign.decides(ctx, person["staff_id"]))


def _status_chip(status: str) -> str:
    icon = {"approved": "ok", "proposed": "waiting", "declined": "warning", "missing": "info"}[status]
    return f"<span class='rb-chip-status rb-chip-{status}'>{icons.icon(icon)}{html.escape(avail.STATUS_WORDS[status])}</span>"


def _requests(ctx: ui.Context, person: dict, today: date) -> list[dict]:
    reqs = avail.requests_for(ctx.plans, person, today)
    if not reqs:
        return []
    ui.section("Asked for")
    for r in reqs:
        resp = avail.latest_response(ctx.plans, person["staff_id"], int(r["id"]))
        status = resp["status"] if resp else "missing"
        due = avail.due_text(r, today)
        soon = status in ("missing", "declined") and (planning._d(r["due_day"]) - today).days <= C.AVAILABILITY_REMIND_DAYS
        st.markdown(
            f"<div class='rb-card{' rb-card-alert' if soon else ''}'><div class='rb-card-head'>"
            f"<strong>{html.escape(r['title'])}</strong>{_status_chip(status)}</div>"
            f"<div class='rb-muted'>{icons.icon('date')}{html.escape(ui.keep_together(avail.period_text(r)))} · "
            f"{icons.icon('time')}{html.escape(ui.keep_together(due))}</div></div>", unsafe_allow_html=True)
    return reqs


def _target(reqs: list[dict], person: dict, ctx: ui.Context, today: date) -> tuple[dict | None, date, date | None]:
    """What this answer is for: an open request (its dates) or "from a date, until changed"."""
    options = {f"req-{r['id']}": f"{r['title']} ({ui.keep_together(avail.period_text(r))})" for r in reqs}
    options["open"] = ("My usual week, from a date until I change it" if _own(ctx, person) else
                       "Their usual week, from a date until it's changed")
    first_open = next((k for k, r in zip(options, reqs)
                       if (avail.latest_response(ctx.plans, person["staff_id"], int(r["id"])) or {}).get("status")
                       not in ("approved", "proposed")), next(iter(options)))
    pick = st.radio("This is for", list(options), format_func=options.get, key=f"ma_for_{person['staff_id']}",
                    index=list(options).index(first_open))
    if pick == "open":
        start = st.date_input("Starting", value=today, min_value=today - timedelta(days=7),
                              key=f"ma_start_{person['staff_id']}", format="MM/DD/YYYY", width=round(200 * ui.text_scale()))
        return None, start, None
    req = next(r for r in reqs if f"req-{r['id']}" == pick)
    return req, planning._d(req["first_day"]), planning._d(req["last_day"])


def _prefill(ctx: ui.Context, sid: str, start: date) -> tuple[dict, dict[int, set[str]]]:
    """What's on file for the week from `start` (exact hours by weekday, {} for none) and the ticks the grid
    starts with: a part is ticked when its middle is covered, so the ticks are only those hours rounded."""
    spans = avail.week_spans(ctx.plans, sid, start) or {}
    ticks = avail.spans_to_grid(spans)
    return spans, {i: set(ticks.get(i, ())) for i in range(len(avail.WEEKDAYS))}


def _grid_editor(ctx: ui.Context, person: dict, start: date,
                 key: str) -> tuple[dict, dict[int, set[str]], dict[int, set[str]]]:
    """The weekly grid. Returns what's on file, the ticks it started with and the ticks as they are now; above
    it, the exact hours on file, which a day left as it is keeps."""
    on_file, before = _prefill(ctx, person["staff_id"], start)
    hours = " · ".join(f"{p} {rules.fmt_time(pd.Timestamp('2000-01-01 ' + a))}–"
                       f"{rules.fmt_time(pd.Timestamp('2000-01-01 ' + b))}" for p, (a, b) in C.AVAILABILITY_PARTS.items())
    own = _own(ctx, person)
    # The usual week is said once, at the top of the page (usual_html); here only hours on file for these dates
    # that differ from it (a week sent for a set period).
    usual = avail.week_spans(ctx.plans, person["staff_id"], ui.today(ctx))
    if on_file and avail.as_list(on_file) != avail.as_list(usual):
        st.caption(ui.keep_together(f"On file for these dates: {assign.full_stop(usual_words(on_file))}"))
    keeps = (" A day you leave as it is keeps its exact hours." if own else
             " A day left as it is keeps its exact hours.") if on_file else ""
    st.caption(ui.keep_together(f"Tick when {'you' if own else 'they'} can work. {hours}.") + keeps)  # never "5:00 / PM"
    if parts_as_rows():
        return on_file, before, _grid_rows(before, key)
    df = pd.DataFrame([{"Day": wd, **{p: p in before[i] for p in avail.PARTS}} for i, wd in enumerate(avail.WEEKDAYS)])
    st.html(f"<style>.st-key-{key} [data-testid='stElementToolbar'] {{ display:none !important; }}</style>")
    edited = st.data_editor(
        df, key=key, hide_index=True, width="stretch", disabled=["Day"], num_rows="fixed",
        column_config={"Day": st.column_config.TextColumn("Day", width="small"),
                       **{p: st.column_config.CheckboxColumn(p, width="small") for p in avail.PARTS}})
    after = {i: {p for p in avail.PARTS if bool(row[p])} for i, row in enumerate(edited.to_dict("records"))}
    return on_file, before, after


def parts_as_rows() -> bool:
    """On a phone or with larger text the grid is a row per day of the parts' own words ("Morning", "Afternoon",
    "Evening", whole and wrapping), not the table: a canvas, whose narrow columns cut "Afternoon" off there."""
    return ui.is_phone() or ui.text_scale() > 1


def _row_key(key: str, wd: int) -> str:
    return f"{key}_d{wd}"


def _grid_rows(before: dict[int, set[str]], key: str) -> dict[int, set[str]]:
    """The week as a row per day: the day's name, then its parts to pick (st.pills, several at once), each in words.
    Starts from what's on file (`before`); returns the ticks as they are now."""
    after: dict[int, set[str]] = {}
    with st.container(key=f"rb_parts_{key}", gap="small"):
        for wd, name in enumerate(avail.WEEKDAYS):
            k = _row_key(key, wd)
            if k not in st.session_state:
                st.session_state[k] = [p for p in avail.PARTS if p in before.get(wd, ())]
            picked = st.pills(name, avail.PARTS, selection_mode="multi", key=k)
            after[wd] = {p for p in avail.PARTS if p in (picked or ())}
    return after


def _last_day(start: date, end: date | None) -> date:
    """The last day whose bookings are checked against what's sent: the request's last day, or 60 days on."""
    return min(end, start + timedelta(days=59)) if end else start + timedelta(days=59)


def _why_not(changed: bool, spans: list, anyway: bool, req: dict | None, own: bool = True) -> str:
    """Why Send can't be pressed yet, in a few words ('' when it can): nothing ticked (an answer that says "not
    available at all" needs its own button and a yes), nothing changed, or bookings it would leave outside the
    hours sent, with "Send anyway" not ticked. `own` False: said of someone else ("they")."""
    if not spans:
        if not own:
            return ("Tick when they can work, or use “They can't help on any of these dates”." if req else
                    "Tick when they can work to save it.")
        return ("Tick when you can work, or use “I can't help on any of these dates”." if req else
                "Tick when you can work to send.")
    if not changed:
        return "Change a tick or pick a date to send." if own else "Change a tick or pick a date to save it."
    return "" if anyway else ("Tick “Send anyway” to send it." if own else "Tick “Save anyway” to save it.")


def _clash_html(found: pd.DataFrame, own: bool = True) -> str:
    """The bookings the hours being sent would leave out, soonest first (five, then how many more)."""
    lines = [ui.keep_together(f"{pd.Timestamp(e['start']):%a %b} {pd.Timestamp(e['start']).day} · "
                              f"{rules.fmt_range(pd.Timestamp(e['start']), pd.Timestamp(e['end']))} · {e['title']}")
             for e in found.head(5).to_dict("records")]
    more = len(found) - len(lines)
    items = "".join(f"<li>{html.escape(x)}</li>" for x in lines) + (f"<li>and {more} more</li>" if more else "")
    head = ui.plural(len(found), "booking falls", "bookings fall")
    what = "what you're sending" if own else "the hours being saved"
    return (f"<div class='rb-attn rb-attn-check'>{icons.icon('warning')}<span><strong>{head} outside {what}:"
            f"</strong><ul style='margin:.3rem 0 0'>{items}</ul></span></div>")


def _form(ctx: ui.Context, person: dict, reqs: list[dict], today: date) -> None:
    sid = person["staff_id"]
    volunteer = person["role"] == "volunteer"
    approves = not (volunteer or ctx.can("availability"))
    own = _own(ctx, person)
    ui.section("Send your availability" if own else f"{_name(person)}'s availability")
    req, start, end = _target(reqs, person, ctx, today)
    tag = f"{sid}_{req['id'] if req else 'open'}"
    on_file, before, after = _grid_editor(ctx, person, start, key=f"ma_grid_{tag}")
    lo, hi = start, end or (start + timedelta(days=90))
    days = [lo + timedelta(days=i) for i in range((hi - lo).days + 1)]
    off = st.multiselect("Dates you can't make it (optional)" if own else "Dates they can't make (optional)", days,
                         format_func=lambda d: f"{d:%a %b} {d.day}",
                         key=f"ma_off_{tag}", select_all=False, placeholder="Pick dates",
                         help="No reason is asked for or kept: it shows as “Time off”.")
    # Only what changed is sent: untouched days keep their exact hours (avail.merge_spans).
    spans = avail.merge_spans(on_file, before, after)
    moved = avail.changed_days(before, after)
    changed = bool(moved or off)
    if changed:
        said = (f"<strong>{SENDING if own else 'Saving'}:</strong> "
                f"{html.escape(ui.keep_together(avail.week_summary(spans, off)))}")
    else:
        said = ("<strong>No changes yet.</strong> Tick or untick a part of a day, or pick a date "
                + ("you can't make it." if own else "they can't make."))
    st.markdown(f"<div class='rb-summary'>{icons.icon('available')}<span>{said}</span></div>", unsafe_allow_html=True)
    found = (avail.outside_hours(ctx.snap.events, sid, spans, moved, off, start, _last_day(start, end))
             if changed and spans else pd.DataFrame())
    anyway = True
    if not found.empty:
        st.markdown(_clash_html(found, own), unsafe_allow_html=True)
        anyway = st.checkbox("Send anyway: I've checked these bookings" if own else
                             "Save anyway: I've checked these bookings", key=f"ma_anyway_{tag}")
    known = avail.week_spans(ctx.plans, sid, start) is not None
    keys = (f"ma_grid_{tag}", f"ma_off_{tag}", f"ma_anyway_{tag}")
    why = _why_not(changed, spans, anyway, req, own)
    yours = "your" if own else "their"
    with st.container(horizontal=True, gap="small", key=f"ma_buttons_{sid}"):
        st.button("Send for approval" if approves else ("Save my availability" if own else "Save their availability"),
                  type="primary", icon=":material/send:", key=f"ma_send_{sid}", disabled=bool(why), help=why or None,
                  on_click=_send, args=(ctx, person, req, start, end, approves, keys, (after, off)))
        # Only while the grid is as on file: with a tick changed or a date picked, it would send "No change" and
        # drop what was just ticked (the change is sent with Send, or untick it first).
        st.button("Nothing has changed", icon=":material/task_alt:", key=f"ma_same_{sid}",
                  disabled=not known or changed, on_click=_same, args=(ctx, person, req, start, end, keys),
                  help=("A tick or a date was changed: send that, or put it back first." if changed else
                        f"Sends what's already on file as {yours} answer." if req else
                        "Keeps the hours on file as they are; nothing is sent.") if known else
                       f"There's nothing on file yet: tick when {'you' if own else 'they'} can work and "
                       f"{'send' if own else 'save'} that.")
        if req:
            _none_popover(ctx, person, req, start, end, approves, tag)
    assign.show_done(f"ma-{sid}")
    if approves and own:
        st.caption(APPROVES)


def _none_popover(ctx: ui.Context, person: dict, req: dict, start: date, end: date | None, approves: bool,
                  tag: str) -> None:
    """"I can't help on any of these dates": an answer of no hours at all, sent only after a yes. A volunteer's
    counts at once (store.SELF_APPROVED), so the yes is what keeps it from being sent by accident."""
    ok = f"ma_none_ok_{tag}"
    own = _own(ctx, person)
    with st.popover("I can't help on any of these dates" if own else "They can't help on any of these dates",
                    icon=":material/event_busy:", key=f"ma_none_{tag}"):
        st.markdown(f"**{ui._md(req['title'])}** · {ui._md(avail.period_text(req))}")
        st.caption("This answers the request with no hours at all. No reason is asked for or kept."
                   + (" A program manager approves it." if approves else ""))
        sure = st.checkbox("Yes, not available on every date", key=ok)
        st.button("Send for approval" if approves else "Send", type="primary", icon=":material/send:",
                  key=f"ma_none_send_{tag}", disabled=not sure, on_click=_none,
                  args=(ctx, person, req, start, end, approves, ok))


def _grid_now(before: dict[int, set[str]], key: str, drawn: dict[int, set[str]]) -> dict[int, set[str]]:
    """The grid as ticked at the click: the ticks it started with (`before`, from what's on file) with the
    editor's changes laid over them, so a box ticked just before Send counts. The grid drawn last run if the
    changes can't be read."""
    rows = [_row_key(key, wd) for wd in range(len(avail.WEEKDAYS))]
    if any(k in st.session_state for k in rows):  # the row per day (parts_as_rows): each day's picks as they are
        return {wd: {p for p in avail.PARTS if p in (st.session_state.get(k, sorted(before.get(wd, ()))) or ())}
                for wd, k in enumerate(rows)}
    state = st.session_state.get(key)
    if not isinstance(state, dict):
        return drawn
    try:
        grid = {i: set(before.get(i, ())) for i in range(len(avail.WEEKDAYS))}
        for row, change in (state.get("edited_rows") or {}).items():
            for part, on in change.items():
                if part in avail.PARTS:
                    (grid[int(row)].add if on else grid[int(row)].discard)(part)
    except (KeyError, TypeError, ValueError):
        return drawn
    return grid


def _send(ctx: ui.Context, person: dict, req: dict | None, start: date, end: date | None, approves: bool,
          keys: tuple[str, str, str], drawn: tuple) -> None:
    """Send (a callback): the grid and dates off as they are at the click; said under the buttons. Only the days
    changed are sent as ticked; the rest keep their exact hours on file. Nothing changed, nothing ticked, or
    bookings left outside without "Send anyway": nothing is sent, and it says why."""
    sid = person["staff_id"]
    on_file, before = _prefill(ctx, sid, start)
    after = _grid_now(before, keys[0], drawn[0])
    off = sorted(st.session_state.get(keys[1], drawn[1]) or [])
    spans = avail.merge_spans(on_file, before, after)
    moved = avail.changed_days(before, after)
    found = (avail.outside_hours(ctx.snap.events, sid, spans, moved, off, start, _last_day(start, end))
             if (moved or off) and spans else pd.DataFrame())
    own = _own(ctx, person)
    why = _why_not(bool(moved or off), spans, found.empty or bool(st.session_state.get(keys[2])), req, own)
    if why:
        assign.note(f"Not sent: {why[0].lower()}{why[1:]}", f"ma-{sid}", ok=False)
        return
    try:
        ctx.store.submit_availability(ctx.view.role, ctx.view.staff_id, sid, spans=spans,
                                      off_days=off, effective_from=start, effective_to=end,
                                      request_id=int(req["id"]) if req else None,
                                      summary=avail.week_summary(spans, off), team=assign.team_of(ctx))
    except NotAllowed as e:
        assign.note(str(e), f"ma-{sid}", ok=False)
        return
    _start_over(keys)
    assign.note("Sent: a program manager will approve it." if approves else
                "Saved: thank you." if own else f"Saved: {_name(person)}'s availability.", f"ma-{sid}")


def _none(ctx: ui.Context, person: dict, req: dict, start: date, end: date | None, approves: bool, ok: str) -> None:
    """I can't help on any of these dates (a callback): no hours for the request's dates, only with the yes
    ticked at the click; said under the buttons."""
    sid = person["staff_id"]
    if not st.session_state.get(ok):
        assign.note("Not sent: tick “Yes, not available on every date” first.", f"ma-{sid}", ok=False)
        return
    try:
        ctx.store.submit_availability(ctx.view.role, ctx.view.staff_id, sid, spans=[], off_days=[],
                                      effective_from=start, effective_to=end, request_id=int(req["id"]),
                                      summary=avail.week_summary([]), team=assign.team_of(ctx))
    except NotAllowed as e:
        assign.note(str(e), f"ma-{sid}", ok=False)
        return
    st.session_state[ok] = False
    assign.note("Sent: not available on any of these dates. A program manager will approve it." if approves else
                "Saved: not available on any of these dates.", f"ma-{sid}")


def _start_over(keys: tuple) -> None:
    """After an answer is sent: the grid, the dates and "Send anyway" start again from what is now on file, so
    nothing above the buttons still says what was just sent (a callback's own run)."""
    for k in keys:
        st.session_state.pop(k, None)
    for wd in range(len(avail.WEEKDAYS)):  # the row per day's picks too (parts_as_rows)
        st.session_state.pop(_row_key(keys[0], wd), None)


def _same(ctx: ui.Context, person: dict, req: dict | None, start: date, end: date | None,
          keys: tuple = ()) -> None:
    """Nothing has changed (a callback): what's on file is the answer to a request; for the regular week nothing
    is written. Said under the buttons."""
    sid = person["staff_id"]
    own = _own(ctx, person)
    if req is None:
        assign.note("Your hours on file stand." if own else "Their hours on file stand.", f"ma-{sid}")
        return
    try:
        ctx.store.submit_availability(ctx.view.role, ctx.view.staff_id, sid, spans=[], off_days=[],
                                      effective_from=start, effective_to=end, request_id=int(req["id"]),
                                      kind="no_change", summary="No change", team=assign.team_of(ctx))
    except NotAllowed as e:
        assign.note(str(e), f"ma-{sid}", ok=False)
        return
    _start_over(keys)
    assign.note("Sent: no change from what's on file.", f"ma-{sid}")


def _history(ctx: ui.Context, person: dict) -> None:
    r = ctx.plans.availability_responses
    mine = r[r["staff_id"] == person["staff_id"]] if r is not None and not r.empty else pd.DataFrame()
    ui.section("What you've sent" if _own(ctx, person) else "What's been sent")
    if mine.empty:
        st.caption("Nothing yet.")
        return
    reqs = ctx.plans.availability_requests
    titles = dict(zip(reqs["id"], reqs["title"])) if reqs is not None and not reqs.empty else {}
    cards = []
    for m in mine.sort_values("id", ascending=False).head(6).to_dict("records"):
        sent = pd.Timestamp(m["created_at"])
        a = planning._d(m["effective_from"])
        to = "" if planning._blank(m.get("effective_to")) else planning._d(m["effective_to"])
        rid = pd.to_numeric(m.get("request_id"), errors="coerce")
        title = titles.get(int(rid), "") if pd.notna(rid) else "Usual week"
        dates = f"{a:%b} {a.day} – {to:%b} {to.day}" if to else f"From {a:%b} {a.day}"
        status = m["status"] if m["status"] in avail.STATUS_WORDS else "replaced"
        cards.append(f"<div class='rb-card'><div class='rb-card-head'><span>{html.escape(title or 'Availability')}"
                     f"</span><span class='rb-chip-status rb-chip-{status}'>"
                     f"{html.escape(avail.STATUS_WORDS.get(m['status'], m['status']))}</span></div>"
                     f"<span class='rb-muted'>{html.escape(dates)} · sent {sent:%a %b} {sent.day}</span><br>"
                     f"{html.escape(m.get('details') or '')}</div>")
    st.markdown("".join(cards), unsafe_allow_html=True)
    if len(mine) > 6:
        st.caption(f"{len(mine) - 6} older not shown.")


def person_view(ctx: ui.Context, person: dict) -> None:
    """One person's availability: anything they were asked for, the form (their own, or a planner's for someone
    the store lets them save) and, beside it, the usual week on file and what has been sent. Said to the person
    ("Your regular week") or, to a planner, of them ("Their usual week"). Someone's schedule draws it on its
    Availability tab."""
    today = ui.today(ctx)
    own = _own(ctx, person)
    narrow = ui.is_phone()
    main, side = (st.container(), st.container()) if narrow else st.columns([1.6, 1], gap="large")
    with main:
        # The usual week on file, said once and first (never again as "On file" over the grid).
        st.markdown(usual_html(person, avail.week_spans(ctx.plans, person["staff_id"], today), own),
                    unsafe_allow_html=True)
        reqs = _requests(ctx, person, today)
        if _may_send(ctx, person):
            _form(ctx, person, reqs, today)
        elif ctx.can("availability"):  # outside My programs: the store refuses it too (store.decides_for)
            st.markdown(f"<div class='rb-attn rb-attn-check'>{icons.icon('info')}<span>Not in My programs: they send "
                        "their own, or Leadership or their own program manager fills it in.</span></div>",
                        unsafe_allow_html=True)
        else:  # a role that can't save someone else's (store.RIGHTS): read-only
            st.markdown(f"<div class='rb-attn rb-attn-check'>{icons.icon('info')}<span>{html.escape(READ_ONLY)}"
                        "</span></div>", unsafe_allow_html=True)
    with side:
        _history(ctx, person)


def to_their_schedule(ctx: ui.Context) -> bool:
    """A planner's /my-availability?person=<staff id> opens Someone's schedule on its Availability tab (Wave 18:
    Someone's availability is a tab there now). True when it went."""
    sid = str(st.query_params.get("person") or "")
    if not sid or ctx.view.role in OWN_ROLES or not ui.role_plans(ctx.view.role) or ui.PAGES.get("my") is None:
        return False
    st.switch_page(ui.PAGES["my"], query_params={"person": sid, "tab": "availability"})
    return True


def render(ctx: ui.Context) -> None:
    if to_their_schedule(ctx):
        return
    assign.show_done()
    head = st.container()
    person = _person(ctx)
    own = ctx.view.role in OWN_ROLES
    with head:
        if own:
            page_help.title(PAGE, "My availability")
        else:  # a planner: "Someone's availability" until they pick a person, as their menu says
            name = ("Someone" if person is None else
                    people.short_name(person["name"]) if person["role"] == "volunteer" else person["name"])
            page_help.title(PAGE, "My availability", shown=f"{name}'s availability")
    if person is None:
        if own:
            st.info(UNMATCHED, icon=":material/link_off:")
        elif _choices(ctx).empty:
            st.info("No staff found on the shared calendars.")
        else:
            st.info(PICK, icon=":material/person_search:")
        return
    person_view(ctx, person)
    ui.board_clicks(PAGE)  # once: a person's day in the Assign pop-up (day_panel) opens Details
    ui.show_details(ctx, PAGE)
