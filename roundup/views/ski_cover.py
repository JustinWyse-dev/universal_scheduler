"""Who could cover a ski lesson, wherever Roundup suggests people for one: Details (ui.status_panel's ski hook
calls `details`), Open needs' Who could cover pop-up (`panel`), and its ?cover=<booking key> address, the
Audit's link for a Salesforce ski booking that isn't on the ski sheet (AUD-01).

What it shows comes from roundup/skicover.py (pure): the three lists (Same resort, Resort change, Call list:
checked off for the lesson, free for all of it within the staff rules, never a volunteer), the must-rule
problems on a lesson (AUD-08, AUD-09) and its preference checks (SKI-PREF-01, 02) in words, the Deer Valley line
and the other lessons that half-day, as facts. Drawing it writes nothing: a person goes on a lesson only when
someone who may assign presses one of the Assign form's own buttons (assign.save_buttons), Leadership's
published at once as everywhere else. Roundup only reads the ski sheet: a booking that isn't on it is added to
the day's grid there.

Marks as everywhere in Details: a conflict "⚠︎ Conflict:" (rb-attn), a check "ⓘ Check:" (rb-attn-check), and what
Roundup can't check the neutral Unknown chip ("?"). Never a discipline, never a reason for time off.
"""
from __future__ import annotations

import html
from datetime import date, datetime, time

import pandas as pd
import streamlit as st

from .. import config as C
from .. import catalog, fixes, icons, people, rules, skicover, skidays, ui
from ..sources.ski import resort_code
from . import assign

HEAD = "Who could cover"
LIST_WORDS = {"same_resort": "Same resort", "resort_change": "Resort change", "call_list": "Call list"}
LIST_HELP = {
    "same_resort": "On that day's grid, with no lesson at another resort that day.",
    "resort_change": "On that day's grid, with a lesson at another resort that day.",
    "call_list": "Not on that day's grid, with nothing else that day: call to ask.",
}
NOT_ON_SHEET = "Add it to the day's grid on the ski sheet with a checked-off instructor."
SAME_HALF = "Other lessons this half-day"
NOBODY = "No one checked off for this lesson is free for all of it without breaking a ski or staff rule."
CANT_TAIL = " Roundup lists people only when it can check their check-offs."
INTRO = "Checked off for this lesson and free for all of it, within the staff rules. Volunteers aren't listed."
ASSIGN_WORDS = " Assign beside a name shows their day and what putting them on it breaks; nothing changes until you " \
               "press Assign and publish or Save as a draft."
OFFER_WORDS = "Roundup offers a ski lesson only to people checked off for it."
# Details' "How to fix:" when no best fit is shown (how_to_fix): what Who could cover under it leaves to do.
FIX_PEOPLE = "put one of the people under Who could cover on it, or move the lesson."
FIX_NOBODY = "ask a flex or on-call instructor, or move the lesson."
FIX_CANT = "find an instructor checked off for it on the check-off sheet, or move the lesson."
STAFFING = ("need_instructor", "need_staff")
KIND_WORDS = {"conflict": "Conflict", "check": "Check"}
MARKS = {"conflict": "⚠︎", "check": "ⓘ"}
UNKNOWN_CHIP = ("<span class='rb-st rb-st-unknown'><span aria-hidden='true'>?</span>Unknown</span>")


# ---------------------------------------------------------------------------
# What a lesson is, worked out once per run
# ---------------------------------------------------------------------------
def _memo(ctx: ui.Context, name: str, keys: tuple, make):
    """A value worked out once for this run's context (a pop-up's ui.fresh gives a new one after a save)."""
    kept = ctx.__dict__.setdefault("_rb_ski_cover", {})
    k = (name, *keys)
    if k not in kept:
        kept[k] = make()
    return kept[k]


def _inputs(ctx: ui.Context):
    """The snapshot's ski sheets (skicover.Inputs), or None without a ski sheet."""
    return _memo(ctx, "inputs", (), lambda: skicover.inputs(ctx.snap))


def _lessons(ctx: ui.Context) -> pd.DataFrame:
    ski = _inputs(ctx)
    return _memo(ctx, "lessons", (), lambda: skidays.lessons(ctx.snap.events, ski.ski_rows, staff=ctx.snap.staff)
                 if ski is not None else pd.DataFrame(columns=skidays.COLUMNS))


def _eid(ev) -> str:
    return str(ev["event_id"]) if ev is not None else ""


def is_sheet_lesson(ctx: ui.Context, ev) -> bool:
    """One of the ski sheet's lessons on its grid (skicover.is_sheet_lesson): Who could cover, the must-rules and
    the preference checks are worked out for it. Any other booking is told apart by its own source and type first,
    so its Details never works out the ski sheet."""
    if ev is None or not skicover.is_sheet_lesson(ev):
        return False
    ski = _inputs(ctx)
    return ski is not None and skicover.is_sheet_lesson(ev, ski)


def problems(ctx: ui.Context, ev) -> list:
    """The must-rule problems on one sheet lesson (skicover.must_problems: AUD-08 and AUD-09), as skicover.Problem."""
    if not is_sheet_lesson(ctx, ev):
        return []
    eid = _eid(ev)
    return _memo(ctx, "must", (eid,), lambda: skicover.must_problems(
        {"event_id": eid}, ctx.snap.events, ctx.snap.staff, _inputs(ctx)))


# What the Assign form's check says to do about a pick that breaks a must-rule (pick_problems).
PICK_FIX = {
    "ski_aud_08": "Pick someone checked off for it: with “Show everyone” off, the Person list has only them.",
    "ski_aud_09": "Pick someone on that day's grid and free then, or add them to the grid on the ski sheet first.",
}


def _staff_with(on, staff_id: str, instead: str) -> list:
    """A lesson's staff with `staff_id` on it, in place of `instead` when that is given."""
    kept = [s for s in (list(on) if isinstance(on, (list, tuple)) else []) if str(s) not in (staff_id, instead)]
    return [*kept, staff_id]


def pick_problems(ctx: ui.Context, ev, staff_id: str, instead: str = "",
                  beside: pd.DataFrame | None = None) -> pd.DataFrame:
    """The must-rules putting `staff_id` on one sheet lesson (in place of `instead`) would break there, AUD-08 (not
    checked off for it) and AUD-09 (can't teach it then), as rules.violations_frame rows for the Assign form's
    check and the best fit's (assign._with_ski_rules, _best_fit): skicover.must_problems on that day with them on
    it, less what is broken there already. No rule in rules.run_all_checks runs them, so planning.preview can't
    say them. What Roundup can't check isn't one (Details says so), and their time off isn't when `beside`
    (planning.preview's hits) says it already."""
    if not staff_id or not is_sheet_lesson(ctx, ev):
        return rules.violations_frame([])
    eid, day, ski = _eid(ev), pd.Timestamp(ev["start"]).date(), _inputs(ctx)
    base = _memo(ctx, "day", (day,), lambda: ui.on_day(ctx.snap.events, day))
    seen = {(p.rule, p.words) for p in _memo(ctx, "must-day", (eid,), lambda: skicover.must_problems(
        {"event_id": eid}, base, ctx.snap.staff, ski))}
    then = base.copy()
    then["staff"] = [_staff_with(on, staff_id, instead) if str(i) == eid else on
                     for i, on in zip(then["event_id"], then["staff"])]
    said = beside is not None and not beside.empty and any(  # Roundup's time off, or the schedule's
        r["rule_id"] == "on_time_off"
        or any(ctx.by_id.get(i, {}).get("event_type") == "time off" for i in r["event_ids"])
        for r in beside.to_dict("records"))
    name = ctx.staff_name(staff_id)
    out = []
    for p in skicover.must_problems({"event_id": eid}, then, ctx.snap.staff, ski):
        if p.cant_check or p.severity not in ("conflict", "check") or (p.rule, p.words) in seen:
            continue
        if said and p.rule == "ski_aud_09" and "time off" in p.words:
            continue  # the staff rules' own time-off hit says it
        words = f"{name} has an approved cover request then." if p.words == skicover.SUB_WORDS else p.words
        rule = getattr(catalog.rule(p.rule), "name", "") or p.label
        # Off the day's grid (the Call list's people): the words Who could cover says beside their name.
        fix = f"{skicover.CALL_FIRST}." if words.endswith(skicover.NOT_ON_GRID) else PICK_FIX.get(p.rule, "")
        out.append(rules.Violation(p.rule, rule, day, (eid,), name, words, fix, severity=p.severity))
    return rules.violations_frame(out)


def checks(ctx: ui.Context, ev) -> list:
    """The preference checks on one sheet lesson (skicover.preference_checks: SKI-PREF-01 and 02), over the days the
    sheet is posted for from today."""
    if not is_sheet_lesson(ctx, ev):
        return []
    eid = _eid(ev)
    first, last = skidays.posted_window(ui.today(ctx))
    return _memo(ctx, "checks", (eid,), lambda: skicover.preference_checks(eid, _lessons(ctx), first, last))


def spec_of(ctx: ui.Context, ev) -> dict | None:
    """The lesson a cover is for (skicover.spec_of), or None for anything that isn't a sheet lesson."""
    if not is_sheet_lesson(ctx, ev):
        return None
    eid = _eid(ev)
    return _memo(ctx, "spec", (eid,), lambda: skicover.spec_of(ev, _inputs(ctx)))


def _booking(ctx: ui.Context, booking_key: str) -> dict | None:
    rows = getattr(ctx.snap, "ski_bookings", None)
    if not isinstance(rows, pd.DataFrame) or rows.empty or "booking_key" not in rows.columns or not booking_key:
        return None
    hit = rows[rows["booking_key"].astype(str) == str(booking_key)]
    return None if hit.empty else hit.iloc[0].to_dict()


def _text(value) -> str:
    return "" if value is None or (isinstance(value, float) and pd.isna(value)) else str(value).strip()


def _clock(value) -> time | None:
    """'13:00' -> 1:00 PM; None when there is no time."""
    text = _text(value)
    parts = text.split(":")
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1][:2].isdigit():
        return None
    hour, minute = int(parts[0]), int(parts[1][:2])
    return time(hour, minute) if hour < 24 and minute < 60 else None


def spec_of_booking(ctx: ui.Context, booking_key: str) -> dict | None:
    """The lesson a Salesforce ski booking that isn't on the ski sheet asks for (snapshot.ski_bookings), as
    skicover.spec_of has a sheet lesson: its day and half-day, its start (the booking's, else the half-day's) to the
    end of the half-day, its resort, section, discipline (only where Salesforce gives it) and whether it is an
    equipment lesson; event_id "" and its booking_key. None when there's no such booking or it has no day."""
    r = _booking(ctx, booking_key)
    if r is None:
        return None
    try:
        day = pd.Timestamp(_text(r.get("date"))).date()
    except (TypeError, ValueError):
        return None
    fields = getattr(ctx.snap, "ski_bookings_fields", frozenset()) or frozenset()
    at = _clock(r.get("start")) if "start" in fields or not fields else None
    half = _text(r.get("half")).upper()
    if half not in C.SKI_HALF_DAYS:
        half = ("AM" if at < time(12, 0) else "PM") if at is not None else ""
    if half not in C.SKI_HALF_DAYS:
        return None
    first, last = C.SKI_HALF_DAYS[half]
    start = pd.Timestamp(datetime.combine(day, at or first))
    end = max(pd.Timestamp(datetime.combine(day, last)), start + pd.Timedelta(minutes=30))
    resort = resort_code(r.get("resort")) if "resort" in fields or not fields else ""
    discipline = _text(r.get("discipline")) if "discipline" in fields or not fields else ""
    return {"day": day, "half": half, "start": start, "end": end, "resort": resort,
            "section": _text(r.get("section")), "discipline": discipline,
            "equipment": _text(r.get("equipment")).casefold() in ("1", "1.0", "true", "yes"),
            "event_id": "", "booking_key": str(booking_key)}


def booking_title(ctx: ui.Context, booking_key: str) -> str:
    """'Ski lesson · B.G.': a booking named as the ski sheet names its lessons (initials only)."""
    r = _booking(ctx, booking_key) or {}
    section, discipline = _text(r.get("section")).casefold(), _text(r.get("discipline")).casefold()
    kind = ("Session lesson" if section == "session" else "Snowboard lesson" if "snowboard" in discipline
            else "Ski lesson")
    initials = _text(r.get("initials"))
    return f"{kind} · {initials}" if initials else kind


def booking_need(ctx: ui.Context, booking_key: str) -> dict | None:
    """What Open needs' Who could cover pop-up opens for a booking that isn't on the ski sheet (its ?cover=)."""
    spec = spec_of_booking(ctx, booking_key)
    if spec is None:
        return None
    return {"event_id": "", "booking_key": str(booking_key), "title": booking_title(ctx, booking_key),
            "start": spec["start"], "end": spec["end"], "program_code": "SKI", "kind": "instructor", "count": 1}


def _now(ctx: ui.Context) -> datetime:
    from ..todo import now_for
    return now_for(ctx.snap.mode, ui.today(ctx))


def dv_words(ctx: ui.Context, spec: dict | None) -> str:
    """'Changing this instructor means a call to Deer Valley.' for a lesson at Deer Valley starting soon
    (skicover.dv_line, on Utah's clock), else ""."""
    return skicover.dv_line(spec, _now(ctx)) if spec else ""


def _cover(ctx: ui.Context, spec: dict):
    key = (spec.get("event_id") or "", spec.get("booking_key") or "")
    return _memo(ctx, "cover", key, lambda: skicover.cover_lists(spec, ctx.snap.events, ctx.snap.staff, ctx.plans,
                                                                 _inputs(ctx)))


def cant_words(ctx: ui.Context, ev) -> str:
    """Why Roundup can't list anyone for a sheet lesson ("Can't check: no mapping.", "Can't check yet: needs
    check-offs."), or "" when it can (or it isn't a sheet lesson)."""
    spec = spec_of(ctx, ev)
    if spec is None or skicover.checked_off("", spec.get("discipline", ""), _inputs(ctx)) is not None:
        return ""
    return _cover(ctx, spec).cant_check


# ---------------------------------------------------------------------------
# Lines
# ---------------------------------------------------------------------------
def _line(p) -> str:
    """One problem or check in words, as Details writes a rule's hit: its mark and kind, the rule, then what."""
    rule = getattr(catalog.rule(p.rule), "name", "") or ""
    head = f"{rule}. " if rule else ""
    if p.cant_check or p.severity == skicover.UNKNOWN:
        return (f"<div class='rb-note'>{UNKNOWN_CHIP}<span>{html.escape(head)}"
                f"{html.escape(ui.keep_together(p.words))}</span></div>")
    kind = "conflict" if p.severity == "conflict" else "check"
    cls = "rb-attn" if kind == "conflict" else "rb-attn rb-attn-check"
    return (f"<div class='{cls}'><span class='rb-kind'>{MARKS[kind]} {KIND_WORDS[kind]}:</span> {html.escape(head)}"
            f"{html.escape(ui.keep_together(p.words))}</div>")


def problem_lines(ctx: ui.Context, ev) -> str:
    """The must-rule problems, then the preference checks, of one sheet lesson. HTML ("" with none)."""
    found = problems(ctx, ev)
    order = {"conflict": 0, skicover.UNKNOWN: 1, "check": 2}
    found = sorted(found, key=lambda p: order.get(p.severity, 3))
    return "".join(_line(p) for p in [*found, *checks(ctx, ev)])


def _check_line(words: str) -> str:
    return (f"<div class='rb-attn rb-attn-check'><span class='rb-kind'>{MARKS['check']} {KIND_WORDS['check']}:"
            f"</span> {html.escape(ui.keep_together(words))}</div>")


def _note(words: str, icon: str = "info") -> str:
    return f"<div class='rb-note'>{icons.icon(icon)}<span>{html.escape(ui.keep_together(words))}</span></div>"


def _head(words: str, n: int, unit: tuple[str, str] = ("person", "people")) -> str:
    """'Same resort · 2 people': the "·" stays with the word before it and the count with its noun, so a narrow
    pop-up or extra-large text wraps after the "·" ("Same resort ·" over "2 people"), never leaving a line that
    starts with "·" or a count without its noun."""
    return (f"<div class='rb-agenda-day'>{html.escape(words)}{ui.NBSP}<span class='rb-muted'>· "
            f"{html.escape(ui.keep_counts(ui.plural(n, *unit)))}</span></div>")


def _same_half(ctx: ui.Context, spec: dict) -> None:
    """The other lessons that day, half-day, resort and section, as facts: time, section, initials, instructor."""
    found = skicover.same_half(spec, _lessons(ctx))
    if found.empty:
        return
    st.markdown(_head(SAME_HALF, len(found), ("lesson", "lessons"))
                + "".join(f"<div>{html.escape(ui.keep_together(w))}</div>" for w in found["words"]),
                unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# The panel
# ---------------------------------------------------------------------------
def _hands(ctx: ui.Context, event_id: str) -> set[str]:
    """Who said "I can take this" on the lesson (callout.hand_up): marked so, never moved up the lists."""
    if not event_id or ctx.store is None:
        return set()
    from . import callout
    up = callout.hands(ctx.store, event_id)
    return set(up.loc[up["kind"].isin(("instructor", "staff")), "staff_id"]) if not up.empty else set()


def _pick_in_pop_up(event_id: str, replaces: str, why: str, staff_id: str) -> None:
    """Assign beside a name in Details (a callback): Fill this booking on that person (views/fill.open_fill), their
    day beside the lesson, "Instead of" set to whom they'd replace; Details closes (one pop-up at a time). Its picks
    come from the same three lists (Same resort, Resort change, Call list), each card naming its list, and its done
    line ends "Write it on the ski sheet too."."""
    from . import fill
    fill.open_fill(event_id, "staff", replaces, why, pick=staff_id)


CALL_FIRST_HTML = "<div class='rb-todo-meta rb-call-first'>{icon}<span>{words}</span></div>"


def person_words(p: dict, levels: dict | None, *, brief: bool = False, call: bool = False) -> str:
    """One person on Who could cover (views/needs.person_html; `brief` for a role that doesn't plan), and for someone
    on the Call list "Call first, then add them to the ski sheet's grid" under their name: the words the Assign
    check says for them too (pick_problems), so nobody Assign would flag is listed without them."""
    from . import needs as needs_view
    text = needs_view.person_html(p, levels, brief)
    if not call:
        return text
    line = CALL_FIRST_HTML.format(icon=icons.icon("info"), words=html.escape(skicover.CALL_FIRST))
    head, sep, tail = text.rpartition("</div></div>")  # inside the row's words, after its last line
    return f"{head}{line}{sep}{tail}" if sep else text + line


def _to_come(ctx: ui.Context, ev) -> bool:
    return ev is not None and pd.Timestamp(ev["start"]) >= pd.Timestamp(ui.today(ctx))


def panel(ctx: ui.Context, spec: dict | None, ev=None, *, key: str = "cover", heading: bool = True,
          on_assign=None, form: str = "", replaces: str = "", me: str = "", me_then=None, under=None) -> None:
    """Who could cover one lesson: a sheet lesson (`ev`, its event) or a Salesforce booking that isn't on the ski
    sheet (`ev` None: no buttons, only how to put it on the sheet). Under "Who could cover" (ui.subsection, unless
    `heading` is False: a pop-up named so): the Deer Valley line when it applies; "Can't check: …" in place of the
    lists when a check-off can't be checked; else the three lists, each with its count, each person with their
    week's lessons. `on_assign(staff_id)`: what Assign beside a name does (only for a sheet lesson still to come,
    for someone who may assign); `form`: the Assign form opened under the lists (Details), with "Instead of" on
    `replaces`; `under(staff_id)`: drawn right under each name (Open needs: the check under the name whose Assign
    is open, views/fill.confirm_under). A role that doesn't assign sees names only, and `me`, the person viewing, is
    told first when they're on the lists, with `me_then` under it. Then the other lessons that half-day, as facts."""
    from . import needs as needs_view
    if heading:
        ui.subsection(HEAD)
    if spec is None:
        st.markdown(_note("This lesson isn't in the ski sheet or Salesforce's ski bookings any more."),
                    unsafe_allow_html=True)
        return
    line = dv_words(ctx, spec)
    if line:
        st.markdown(_check_line(line), unsafe_allow_html=True)
    sheet = ev is not None
    if not sheet:
        st.markdown(_note(NOT_ON_SHEET), unsafe_allow_html=True)
    cover = _cover(ctx, spec)
    everyone = skicover.people(cover)
    can = ctx.can("assignments")
    if cover.cant_check:
        st.markdown(f"<div class='rb-note'>{UNKNOWN_CHIP}<span>{html.escape(cover.cant_check + CANT_TAIL)}</span>"
                    "</div>", unsafe_allow_html=True)
    elif not everyone:
        st.markdown(f"<div class='rb-attn'>{html.escape(NOBODY)}</div>", unsafe_allow_html=True)
    else:
        if not can and me and me in {p["staff_id"] for p in everyone}:
            st.markdown(_note(needs_view.FREE_ME), unsafe_allow_html=True)
            if me_then is not None:
                me_then()
        assign_here = on_assign if (sheet and can and _to_come(ctx, ev)) else None
        st.caption(INTRO + (ASSIGN_WORDS if assign_here is not None else ""))
        up = _hands(ctx, _eid(ev)) if sheet and can else set()
        title = str(ev["title"]) if sheet else ""
        best = everyone[0]["staff_id"]  # the first of the lists, as fixes.rank_people has them: "Best fit"
        for name in skicover.LISTS:
            found = getattr(cover, name)
            if not found:  # a list with nobody on it isn't drawn: no "0 people" on the cards (G22)
                continue
            st.markdown(_head(LIST_WORDS[name], len(found))
                        + f"<div class='rb-fix'>{html.escape(LIST_HELP[name])}</div>", unsafe_allow_html=True)
            call = name == "call_list"
            for p in found:
                row = {**p, "hand": p["staff_id"] in up, "best": p["staff_id"] == best}
                needs_view._person_row(row, key, ctx.levels, assign_here, title, brief=False,
                                       under=under if assign_here is not None else None,
                                       row_html=lambda r, call=call: person_words(r, ctx.levels, brief=not can,
                                                                                 call=call))
    if sheet and form and can and st.session_state.get(f"{form}-open"):
        assign.assign_form(ctx, _eid(ev), "staff", key=form, replaces=replaces, heading=False)
    _same_half(ctx, spec)


# ---------------------------------------------------------------------------
# Details
# ---------------------------------------------------------------------------
def form_key(key: str, ev) -> str:
    """The keys of the Assign form Details opens under the lists start with this."""
    return ui.wkey("ski-asg", key, _eid(ev))


def _wants_cover(ctx: ui.Context, ev) -> bool:
    """Does Details show Who could cover for this lesson: it needs an instructor, or a must-rule is broken."""
    return ctx.status(ev).rule_id in STAFFING or any(not p.cant_check for p in problems(ctx, ev))


def _may_assign(ctx: ui.Context, ev, fit: bool) -> bool:
    """Assign beside each name, and the best fit: a lesson shown on its own, still to come, to someone who assigns."""
    return fit and ctx.can("assignments") and ctx.store is not None and _to_come(ctx, ev)


def said(ctx: ui.Context, ev, key: str = "", fit: bool = True) -> None:
    """What the Assign form under Details' lists just did (assign.save_assignment), with Undo beside it, even once
    the lesson needs no one (ui.status_panel's hook may call this beside its best fit's). While that form is still
    drawn, the form says it itself, in its place."""
    if ev is None or not is_sheet_lesson(ctx, ev):
        return
    form = form_key(key, ev)
    if st.session_state.get(f"{form}-open") and _wants_cover(ctx, ev) and _may_assign(ctx, ev, fit):
        sheet_tail(ui._fit_key(key, ev))
        return  # the form is drawn this run: assign.assign_form says it at its top
    assign.show_said(ctx, form)
    sheet_tail(ui._fit_key(key, ev), form)


SHEET_TAIL = "Write it on the ski sheet too."


def sheet_tail(*wheres: str) -> None:
    """After a save on a ski sheet lesson (its best fit's buttons, or the Assign form under Who could cover) put
    someone on it: the sheet is where instructors look, and Roundup never writes to it, so one quiet line says to
    write it there too. Drawn once, whichever of `wheres` (show_said keys) said the save."""
    notes = st.session_state.get(assign.NOTES, {})
    for where in wheres:
        found = notes.get(f"{where}{assign.SAID}")
        ok = found[0] if isinstance(found, tuple) else bool(found)
        if found and ok:
            st.markdown(f"<p class='rb-note'>{html.escape(SHEET_TAIL)}</p>", unsafe_allow_html=True)
            return


def _swap_out(ctx: ui.Context, ev, spec: dict) -> str:
    """The instructor on a lesson the ski rules say can't teach it (not checked off, on time off, booked elsewhere),
    who the Assign form's "Instead of" starts on; "" when there is none."""
    ski = _inputs(ctx)
    vols = set(ctx.volunteer_ids)
    for sid in ev.get("staff") or []:
        if sid not in vols and skicover.left_out_reason(sid, spec, ctx.snap.events, ski):
            return str(sid)
    return ""


def _instead(ctx: ui.Context, ev) -> tuple[str, str]:
    """(whom a pick takes the place of, why) for a lesson whose need comes from someone on it who is on time off
    then (fixes.need_of, views/fill.needs_here); ("", "") when the pick is an add."""
    from . import fill
    need = next((n for n in fill.needs_here(ctx, ev) if n["kind"] in ("instructor", "staff")), None)
    return (str(need["replaces"]), str(need["why"])) if need is not None and need["replaces"] else ("", "")


def _best_fit(ctx: ui.Context, ev, key: str) -> bool:
    """How to fix, first, as Details has it for every booking (ui._best_fit), from the ski lists: the first of
    them whose adding breaks no conflict (else the fewest rules), why, what adding them breaks, and the Assign form's
    own buttons. When the lesson needs an instructor because the one on it is on time off then, the best fit takes
    their place (a swap), so that conflict settles too. False when nobody is on the lists."""
    evd = ev.to_dict() if hasattr(ev, "to_dict") else dict(ev)
    instead, why = _instead(ctx, evd)
    found = fixes.best_add(evd, ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans, ski=_inputs(ctx),
                           instead_of=instead)
    if found is None:
        return False
    f, new, person = found
    name = ctx.staff_name(person["staff_id"])
    first = fixes.first_name(name)
    who = people.short_name(ui.name_or_someone(ctx, instead, short=False)) if instead else ""
    swap = f" {first} takes {who}'s place: {why}" if instead else ""
    st.markdown(f"<strong>How to fix:</strong> {html.escape(ui.keep_together(name))} is the best fit: checked off "
                f"for this lesson and free for all of it. {html.escape(ui.keep_counts(fixes.about(person)))}."
                f"{html.escape(ui.keep_together(swap))}",
                unsafe_allow_html=True)  # "has 1 equipment lesson · 7 lessons": each count with its noun
    # As the Assign form checks the same pick: the ski must-rules too (a Call list name isn't on the day's grid).
    more = pick_problems(ctx, ev, str(person["staff_id"]), instead=instead, beside=new)
    new = new if more.empty else more if new.empty else pd.concat([new, more], ignore_index=True)
    st.markdown(assign.problems_html(new, (f"Putting {first} in {who}'s place" if instead else f"Adding {first}")
                                     + " breaks no rule Roundup checks."), unsafe_allow_html=True)
    asg = {"event_id": str(ev["event_id"]), "kind": "staff", "value": person["staff_id"], "replaces": instead}
    what = name + (f" instead of {ui.name_or_someone(ctx, instead, short=False)}" if instead else "")
    title = ui.title_words(ev, ctx) or str(ev["title"])  # in words, as Your changes reads it back
    summary = f"{what} on {title} ({assign.when(ev)})"
    conflicts = int(f.breaks_conflict) + (int((more["severity"] == "conflict").sum()) if not more.empty else 0)
    assign.save_buttons(ctx, asg, summary, what, title, ui._fit_key(key, ev), conflicts)
    return True


def how_to_fix(ctx: ui.Context, spec: dict | None) -> str:
    """Details' "How to fix:" for a sheet lesson that needs an instructor and has no best fit shown (one in the
    past, one in a list of bookings, or nobody free): what the lists under it leave to do."""
    if spec is None:
        return "move the lesson, or put it back on the ski sheet's grid."
    cover = _cover(ctx, spec)
    if cover.cant_check:
        return FIX_CANT
    return FIX_PEOPLE if skicover.people(cover) else FIX_NOBODY


def details(ctx: ui.Context, ev, key: str = "", fit: bool = False, *, link: bool | None = None) -> None:
    """A ski sheet lesson in Details, for a role that plans (ui.status_panel's ski hook): its must-rule problems
    and preference checks in words, then, when it needs an instructor or a must-rule is broken, Who could cover
    (with the best fit first for a lesson still to come, and Assign beside each name, when it is shown on its own,
    `fit`, to someone who may assign; a lesson that needs an instructor and has no best fit shown gets a "How to
    fix:" line instead, how_to_fix), then the ski sheet link. `link`: draw the sheet link; by default only when
    ui.status_panel won't (it draws its own after its fix box)."""
    if not is_sheet_lesson(ctx, ev):
        return
    if fit:
        assign.show_said(ctx, ui._fit_key(key, ev))  # the best fit's (shown already when status_panel called it)
        said(ctx, ev, key, fit)
    lines = problem_lines(ctx, ev)
    if lines:
        st.markdown(lines, unsafe_allow_html=True)
    status = ctx.status(ev)
    need = status.rule_id in STAFFING
    if _wants_cover(ctx, ev):
        spec = spec_of(ctx, ev)
        can = _may_assign(ctx, ev, fit)
        best = need and can and _best_fit(ctx, ev, key)  # How to fix: the best fit, with its buttons
        if need and not best:
            st.markdown(f"<strong>How to fix:</strong> {html.escape(how_to_fix(ctx, spec))}", unsafe_allow_html=True)
        form = form_key(key, ev)
        repl, why = _instead(ctx, ev) if need else (_swap_out(ctx, ev, spec), "")
        panel(ctx, spec, ev, key=ui.wkey("ski-cover", key, _eid(ev)), form=form, replaces=repl,
              on_assign=(lambda sid: _pick_in_pop_up(_eid(ev), repl, why, sid)) if can else None)
    if link is None:
        link = not (status.applies or _eid(ev) in ctx.conflict_ids)
    label, url = ui.sheet_link(ev)
    if link and url:
        st.link_button(label, url, icon=":material/open_in_new:", key=ui.wkey("ski-sheet", key, _eid(ev)))
