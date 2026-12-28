"""Groups & holds: Group reservations' board on Program schedules (the Groups & Military calendar).

Three tabs (programs._tabs, only the open one drawn):

- Holds: holds and requests for the next holds.WINDOW_DAYS days, most urgent first (holds.order). First the checks,
  two holds or requests on one room or vehicle ("ⓘ Check: two holds on MPR2, Sat Jan 9 · decide which to confirm",
  holds.two_holds), each opening both bookings; then one row per hold: its words ("◐ On hold 12 days · starts in 10
  days", holds.words), the booking with its day and time, the group and place, the next step in words (where a
  person confirms or releases it: Roundup changes nothing in Salesforce or Outlook) and Details. "Show Salesforce
  estimates too" adds estimates. The booking order is said in words under the list (holds.ORDER_WORDS), never a
  priority number. On a phone (or any frame too narrow for the columns) each hold is a card: its words first, then
  the booking, the next step and a full-width Details.
- Groups this week: each day of the shown week from today on (earlier days folded), Group reservations' Home's own
  table (groups_home.group_rows and table_html: Group, People, the day's plan, Rooms and stay, Status), then the Big
  Picture plan's groups not booked yet, folded.
- Rooms by night: programs.rooms_by_night (Lodge's one table for both roles) when it is there, else the plan against
  the lodge rooms reserved each night (programs._plan_by_night).

programs.render calls ui.board_clicks and ui.show_details, so the rows' Details buttons open the pop-up from there.
Groups by name and head count only: never a contact, a price or a participant.
"""
from __future__ import annotations

import html
from datetime import date

import pandas as pd
import streamlit as st

from .. import groupsplan, holds, icons, rules, ui
from . import groups_home, programs

TABS = ["Holds", "Groups this week", "Rooms by night"]
LEAD = (f"Holds and requests for the next {holds.WINDOW_DAYS} days, most urgent first. Roundup changes nothing in "
        "Salesforce or Outlook: confirm or release each where it was booked.")
NOTHING = f"No holds or requests in the next {holds.WINDOW_DAYS} days."
ESTIMATES = "Show Salesforce estimates too"
HALF, INFO = holds.HALF, holds.INFO
COLUMNS = ("Hold", "Booking", "Group and place", "Next step", "")

# No "<" anywhere in it (Streamlit drops a style block that has one).
CSS = """
.rb-hd-box { container:rb-hd / inline-size; }
.rb-hd.rb-board-wrap { max-height:none; overflow:visible; }
.rb-hd .rb-board .rb-name { white-space:normal; position:static; font-weight:600; }
.rb-hd .rb-hd-when { display:block; font-weight:400; color:var(--rb-muted); }
.rb-hd .rb-hd-line { display:block; }
.rb-hd .rb-hd-step { color:var(--rb-ink); }
.rb-hd-st { display:inline-block; padding:.05rem .45rem; border-radius:6px; color:var(--rb-ink); font-weight:600;
  border:2px solid transparent;
  background:linear-gradient(var(--rb-card), var(--rb-card)) padding-box,
    repeating-linear-gradient(135deg, var(--rb-muted) 0 3px, transparent 3px 6px) border-box; }
.rb-hd-st.rb-hd-est { background:none; border:2px solid var(--rb-border); }
button.rb-hd-go { background:none; border:1px solid var(--rb-border); border-radius:6px; padding:.2rem .6rem;
  font:inherit; color:var(--rb-link); cursor:pointer; white-space:nowrap; }
button.rb-hd-go:hover { background:var(--rb-surface); }
.rb-hd-checks { list-style:none; padding:0; margin:.2rem 0 .8rem 0; }
.rb-hd-checks li { display:flex; flex-wrap:wrap; align-items:center; gap:.3rem .8rem; border-left:5px solid var(--rb-muted);
  background:var(--rb-card); padding:.4rem .8rem; margin:0 0 .35rem 0; border-radius:0 6px 6px 0; color:var(--rb-ink); }
.rb-hd-checks li span { flex:1 1 16rem; }
p.rb-hd-order { color:var(--rb-muted); font-size:.85rem; margin:.6rem 0 0 0; }
p.rb-hd-lead { color:var(--rb-ink); margin:.1rem 0 .4rem 0; }
/* Each hold a card: on a phone, or in a frame too narrow for five columns (a tablet with extra-large text). */
@container rb-hd (max-width: 44rem) {
  .rb-hd .rb-board, .rb-hd .rb-board tbody, .rb-hd .rb-board tr, .rb-hd .rb-board td,
  .rb-hd .rb-board tbody th { display:block; width:100%; }
  .rb-hd .rb-board thead { display:none; }
  .rb-hd.rb-board-wrap { border:none; }
  .rb-hd .rb-board tbody tr { border:1px solid var(--rb-border); border-radius:8px; margin:0 0 .6rem;
    background:var(--rb-card); overflow:hidden; }
  .rb-hd .rb-board td, .rb-hd .rb-board tbody th { border-bottom:none !important; padding:.3rem .6rem .4rem !important; }
  .rb-hd .rb-board td[data-label]::before { content:attr(data-label); display:block; font-size:.72rem;
    font-weight:700; color:var(--rb-muted); letter-spacing:.03em; margin-bottom:.1rem; }
  .rb-hd .rb-board td:empty { display:none; }
  .rb-hd button.rb-hd-go { display:block; width:100%; min-height:2.5rem; text-align:center; }
}
"""


def _when(r: dict) -> str:
    """'Sat Jan 9, 10:00 AM–12:00 PM', 'Sat Jan 9 · all day', 'Sat Jan 9 – Mon Jan 11'."""
    start, end = r["start"], r["end"]
    if r.get("all_day"):
        last = (end - pd.Timedelta(days=1)).date()
        if last <= start.date():
            return f"{start:%a %b} {start.day} · all day"
        return f"{start:%a %b} {start.day} – {last:%a %b} {last.day}"
    return f"{start:%a %b} {start.day}, {rules.fmt_range(start, end)}"


def hold_rows(ctx: ui.Context, today: date, estimates: bool = False) -> list[dict]:
    """The holds, each booking once (ctx.fold_ski), most urgent first."""
    return holds.order(holds.rows(ctx.fold_ski(ctx.events), today, estimates=estimates))


def checks(ctx: ui.Context, today: date) -> list[dict]:
    """Two holds or requests on one room or vehicle, from this run's hits, soonest first (bookings in view only)."""
    shown = set(ctx.events["event_id"]) if not ctx.events.empty else set()
    return [c for c in holds.two_holds(ctx.violations, ctx.by_id, today=today) if set(c["event_ids"]) & shown]


def checks_html(found: list[dict]) -> str:
    items = []
    for c in found:
        heading = c["words"].removeprefix(INFO).strip()
        items.append(f"<li><span>{html.escape(ui.keep_together(c['words']))}</span>"
                     f"<button type='button' class='rb-hd-go'{ui.open_attr(c['event_ids'], heading)}"
                     f" aria-label=\"Details: {html.escape(heading)}\">Details</button></li>")
    return f"<ul class='rb-hd-checks' aria-label='Checks'>{''.join(items)}</ul>"


def table_html(found: list[dict]) -> str:
    """One row per hold (a card on a phone): its words, the booking and when, the group and place, the next step,
    Details."""
    body = []
    for r in found:
        est = r["status"] == "estimate"
        said = r["words"]
        chip = (f"<span class='rb-hd-st{' rb-hd-est' if est else ''}'>{html.escape(ui.keep_together(said))}</span>")
        heading = f"{r['title']} · {r['day']:%a %b} {r['day'].day}"
        booking = (f"{html.escape(ui.keep_together(r['title']))}"
                   f"<span class='rb-hd-when'>{html.escape(ui.keep_together(_when(r)))}</span>")
        where = "".join(f"<span class='rb-hd-line'>{html.escape(ui.keep_together(x))}</span>"
                        for x in (r["group"], r["place"]) if x) or "<span class='rb-muted'>None given</span>"
        step = f"<span class='rb-hd-step'>{html.escape(r['next_step'])}.</span>"
        go = (f"<button type='button' class='rb-hd-go'{ui.open_attr([r['event_id']], heading)}"
              f" aria-label=\"Details: {html.escape(heading)}\">Details</button>")
        body.append(f"<tr><td data-label='{COLUMNS[0]}'>{chip}</td>"
                    f"<th scope='row' class='rb-name' data-label='{COLUMNS[1]}'>{booking}</th>"
                    f"<td data-label='{COLUMNS[2]}'>{where}</td><td data-label='{COLUMNS[3]}'>{step}</td>"
                    f"<td>{go}</td></tr>")
    label = "Holds and requests, most urgent first"
    heads = "".join(f"<th scope='col'>{h}</th>" if h else "<th scope='col'><span class='rb-sr'>Details</span></th>"
                    for h in COLUMNS)
    return (f"<div class='rb-hd-box'><div class='rb-board-wrap rb-hd' role='region'"
            f" aria-label=\"{label}\" tabindex='0'><table class='rb-board'><caption class='rb-sr'>{label}</caption>"
            f"<thead><tr>{heads}</tr></thead><tbody>{''.join(body)}</tbody></table></div></div>")


def _holds_tab(ctx: ui.Context, today: date) -> None:
    st.markdown(f"<p class='rb-hd-lead'>{html.escape(LEAD)}</p>", unsafe_allow_html=True)
    st.toggle(ESTIMATES, key="grp_estimates",
              help="Future group opportunities from Salesforce (estimated from group size and days), not bookings.")
    found = checks(ctx, today)
    if found:
        st.markdown(checks_html(found), unsafe_allow_html=True)
    rows = hold_rows(ctx, today, bool(st.session_state.get("grp_estimates")))
    if not rows:
        st.markdown(f"<div class='rb-ok'>{icons.icon('ok')}{html.escape(NOTHING)}</div>", unsafe_allow_html=True)
    else:
        st.markdown(table_html(rows), unsafe_allow_html=True)  # cards on a phone (CSS)
    st.markdown(f"<p class='rb-hd-order'>{html.escape(holds.ORDER_WORDS)}</p>", unsafe_allow_html=True)


def _day_heading(d: date, today: date) -> str:
    return f"{d:%A, %B} {d.day}" + (" · today" if d == today else "")


def _days_said(days: list[date]) -> str:
    said = [f"{d:%a %b} {d.day}" for d in days]
    return said[0] if len(said) == 1 else ", ".join(said[:-1]) + f" and {said[-1]}"


def _week_days(ctx: ui.Context, days: list[date], today: date) -> None:
    empty = []
    for d in days:
        rows = groups_home.group_rows(ctx, d)
        if not rows:
            empty.append(d)
            continue
        ui.subsection(_day_heading(d, today))
        st.markdown(groups_home.table_html(rows, d, today), unsafe_allow_html=True)
    if empty:
        st.markdown(f"<p class='rb-muted'>{html.escape(ui.keep_together('No groups on ' + _days_said(empty)))}.</p>",
                    unsafe_allow_html=True)


def not_booked_yet(ctx: ui.Context, today: date) -> list[dict]:
    """The Big Picture plan's groups not booked yet, from today on, soonest first."""
    plan = getattr(ctx.snap, "big_picture", None)
    if plan is None or plan.empty:
        return []
    found = groupsplan.by_group(plan, ctx.snap.events)
    if found.empty:
        return []
    found = found[(found["status"] == groupsplan.NOT_YET) & (found["last_day"] >= today)]
    return found.sort_values(["first_day", "group"]).to_dict("records")


def _not_yet_line(g: dict) -> str:
    dates = programs._span(g["first_day"], g["last_day"])
    people = g.get("planned_people")
    n = int(people) if people is not None and pd.notna(people) else None
    bits = [f"{INFO} Not booked yet", str(g["group"]), dates]
    if n:
        bits.append(f"{n} {'person' if n == 1 else 'people'} on the plan")
    return " · ".join(bits)


def _groups_tab(ctx: ui.Context, days: list[date], today: date) -> None:
    st.html(f"<style>{groups_home.CSS}</style>")
    ahead = [d for d in days if d >= today] or list(days)
    before = [d for d in days if d not in ahead]
    _week_days(ctx, ahead, today)
    if before:
        with st.expander(f"Earlier this week ({_days_said(before)})"):
            _week_days(ctx, before, today)
    later = not_booked_yet(ctx, today)
    if later:
        with st.expander(f"On the Big Picture plan, not booked yet ({len(later)})"):
            st.markdown("<ul class='rb-key'>" + "".join(f"<li>{html.escape(ui.keep_together(_not_yet_line(g)))}</li>"
                                                        for g in later) + "</ul>", unsafe_allow_html=True)


def _rooms_tab(ctx: ui.Context, days: list[date], today: date) -> None:
    shared = getattr(programs, "rooms_by_night", None)
    if shared is not None:
        shared(ctx, days, today, key="grp")
    else:
        programs._plan_by_night(ctx, days, today)


def view(ctx: ui.Context, cal: str, days: list[date], today: date) -> None:
    """Groups & holds (programs.VIEWS' signature): Holds · Groups this week · Rooms by night."""
    st.html(f"<style>{CSS}</style>")
    tabs = dict(zip(TABS, programs._tabs("groups", TABS)))
    with tabs["Holds"]:
        if tabs["Holds"].open:
            with st.container(key="rb_grp_holds"):
                _holds_tab(ctx, today)
    with tabs["Groups this week"]:
        if tabs["Groups this week"].open:
            with st.container(key="rb_grp_week"):
                _groups_tab(ctx, days, today)
    with tabs["Rooms by night"]:
        if tabs["Rooms by night"].open:
            with st.container(key="rb_grp_nights"):
                _rooms_tab(ctx, days, today)
