"""Staff & hours: weekly hours scheduled on the shared calendars, read at a glance.

Two tabs, Hours and What your staff see (the second only for a role with the privacy right). Hours opens on one
answer line that names who needs a look this week ("2 people need a look this week: Rowan D. is over 40 hours;
Harper C. has no usual week on file."), the filters in one row, then one row per person: name, role and program in
words, an hours bar against their limit ("42 of 40 h", navy; over the limit a navy clock and "Over hours", never
orange or red), plain flags and "Their week", which opens Someone's schedule on that week. HTML that wraps, never
a canvas table or a chart.

Staff only. Volunteers are never a row (no name, hours or pay of one person): one line counts them and their hours
in the week picked."""
from __future__ import annotations

import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import help as page_help
from .. import config as C
from .. import icons, myday, privacy, rules, ui
from .. import avail
from .. import store as rstore
from . import assign

PAGE = "staff"
TABS = ("Hours", "What your staff see")
TAB_KEY = "staff_tabs"
WEEK_MARK = "rb-week:"  # "Their week" carries this, the person's id and a day of the week, never a name
SHOWN_IN_ANSWER = 3     # the answer line names this many people, then "and N more"


def _week_label(wk, complete: set) -> str:
    """"Dec 14 – 20" or "Dec 28 – Jan 3" under the label Week: short enough for the picker at extra-large
    text. A week the data doesn't cover whole is "(partial)" (the picker's help says why)."""
    end = wk + timedelta(days=6)
    last = f"{end.day}" if end.month == wk.month else f"{end:%b} {end.day}"
    return f"{wk:%b} {wk.day} – {last}" + ("" if wk in complete else " (partial)")


def _clear_filters() -> None:
    st.session_state["staff_dept"] = []
    st.session_state["staff_role"] = []


def _show_everyone() -> None:
    st.session_state["staff_idle"] = True


def _week_words(wk) -> str:
    return f"the week of {wk:%b} {wk.day}"


def when_words(wk: date, today: date) -> str:
    """'this week' for today's week (Utah's), else 'in the week of Dec 14'."""
    return "this week" if rules.week_start(today) == wk else f"in {_week_words(wk)}"


def _n(h: float) -> str:
    """Hours as a number to the quarter, never a decimal: '42', '8¾'."""
    return myday.hours_short(h).removesuffix(" h")


# ---------------------------------------------------------------------------
# One person's row (pure)
# ---------------------------------------------------------------------------
def longest_run(days: set) -> int:
    """The most days in a row in `days` (dates)."""
    best = run = 0
    prev = None
    for d in sorted(days):
        run = run + 1 if prev is not None and d - prev == timedelta(days=1) else 1
        best, prev = max(best, run), d
    return best


def flags_of(row: dict, *, has_week: bool, checked: bool = True, run: int = 0) -> list[tuple[str, str]]:
    """What needs a look about one person's week: [(the flag's words, the answer line's words)], the most pressing
    first. Over their limit ("Over 40 hours", "is over 40 hours"), too few days off ("6 days in a row", or "Only 1
    day off" when they aren't in a row), a program specialist outside their range, and no usual week on file
    ("No usual week on file", "has no usual week on file"). The hours and days are checked only for a week the data
    covers whole (`checked`); `run` is the most days in a row they work."""
    out: list[tuple[str, str]] = []
    h = float(row.get("hours") or 0.0)
    limit = row.get("limit")
    limit = None if limit is None or pd.isna(limit) else float(limit)
    over = limit is not None and h > limit + 1e-9
    if checked:
        if over:
            out.append((f"Over {_n(limit)} hours", f"is over {_n(limit)} hours"))
        worked = int(row.get("days_worked") or 0)
        if row.get("role") not in C.NO_DAYS_OFF_RULE_ROLES and worked > 7 - rules.min_days_off():
            if run and run >= worked:
                out.append((f"{run} days in a row", f"works {run} days in a row"))
            else:
                off = rules.days_off_text(7 - worked)
                out.append((off, f"has {off[0].lower()}{off[1:]}"))
        if row.get("role") == "program specialist":
            lo, hi = rules.specialist_range()
            if h < lo:
                out.append((f"Under {lo} hours", f"is under {lo} hours"))
            elif h > hi and not over:
                out.append((f"Over {hi} hours", f"is over {hi} hours"))
    if not has_week:
        out.append(("No usual week on file", "has no usual week on file"))
    return out


def answer_words(rows: list[dict], when: str) -> tuple[str, bool]:
    """The answer line on top, (words, all clear?): "2 people need a look this week: Rowan D. is over 40 hours;
    Harper C. has no usual week on file." or "Nobody needs a look this week." Each `row` has 'short' (first name
    and initial) and 'flags' (flags_of)."""
    need = [r for r in rows if r["flags"]]
    if not need:
        return f"Nobody needs a look {when}.", True
    parts = [f"{r['short']} {r['flags'][0][1]}" for r in need[:SHOWN_IN_ANSWER]]
    more = len(need) - len(parts)
    head = f"{ui.plural(len(need), 'person', 'people')} {'needs' if len(need) == 1 else 'need'} a look {when}"
    return f"{head}: {'; '.join(parts)}" + (f"; and {more} more" if more else "") + ".", False


def answer_html(text: str, ok: bool) -> str:
    """The answer line as HTML, help.answer's look with a clock in place of its warning sign: a week that needs a
    look isn't a conflict, and ⚠︎ means only a conflict. An icon and words, never color alone."""
    mark = icons.icon("ok" if ok else "time")
    return f"<p style='font-size:1.05rem;font-weight:600;margin:-.2rem 0 .7rem'>{mark}{html.escape(text)}</p>"


def hours_bar_html(hours: float, limit) -> str:
    """The week's hours as a bar against the limit with its words beside it: '42 of 40 h' (navy); over the limit a
    navy clock and 'Over hours', never orange or red. With no limit (salaried) the words alone, '32 h'. HTML, read
    aloud as one sentence."""
    h = float(hours or 0.0)
    limit = None if limit is None or pd.isna(limit) else float(limit)
    if not limit:
        said = f"{myday.hours_spoken(h)} this week, salaried"
        return (f"<span class='rb-sh-hrs' role='img' aria-label=\"{html.escape(said, quote=True)}\">"
                f"<span class='rb-sh-n' aria-hidden='true'>{html.escape(ui.keep_together(myday.hours_short(h)))}"
                "</span><span class='rb-sh-sal' aria-hidden='true'>salaried</span></span>")
    over = h > limit + 1e-9
    share = max(0.0, min(1.0, h / limit)) * 100
    words = f"{_n(h)} of {_n(limit)} h"
    said = f"{myday.hours_spoken(h)} of {myday.hours_spoken(limit)}" + (", over hours" if over else "")
    tail = (f"<span class='rb-sh-over' aria-hidden='true'>{icons.icon('time')}Over hours</span>" if over else "")
    return (f"<span class='rb-sh-hrs{' rb-sh-is-over' if over else ''}' role='img' "
            f"aria-label=\"{html.escape(said, quote=True)}\">"
            f"<span class='rb-sh-bar' aria-hidden='true'><span style='width:{share:.0f}%'></span></span>"
            f"<span class='rb-sh-n' aria-hidden='true'>{html.escape(ui.keep_together(words))}</span>{tail}</span>")


def volunteers_line(n: int, hours: float, when: str, past: bool) -> str:
    """The one line about volunteers: counted with their hours, never a row, a name or one person's hours.
    "18 volunteers worked 64 hours this week." ('are scheduled for' a week still to come)."""
    verb = ("worked" if past else "is scheduled for") if n == 1 else ("worked" if past else "are scheduled for")
    return f"{ui.plural(n, 'volunteer')} {verb} {myday.hours_spoken(hours)} {when}."


CSS = """
.rb-sh { list-style:none; margin:.3rem 0 .6rem 0; padding:0; border:1px solid var(--rb-border); border-radius:8px;
  background:var(--rb-card); container:rb-sh / inline-size; }
.rb-sh-row { display:flex; flex-wrap:wrap; align-items:center; gap:.35rem 1.1rem; padding:.55rem .75rem;
  border-bottom:1px solid var(--rb-grid); }
.rb-sh-row:last-child { border-bottom:0; }
[data-testid="stMarkdownContainer"] ul.rb-sh { padding-left:0; margin-left:0; }
[data-testid="stMarkdownContainer"] ul.rb-sh li.rb-sh-row { margin:0; padding:.55rem .75rem; list-style:none; }
.rb-sh-who { flex:1 1 13rem; min-width:0; display:flex; flex-direction:column; gap:.1rem; }
.rb-sh-name { font-weight:700; color:var(--rb-ink); }
.rb-sh-sub { color:var(--rb-muted); font-size:.85rem; }
.rb-sh-hrs { flex:0 1 auto; display:inline-flex; flex-wrap:wrap; align-items:center; gap:.3rem .45rem;
  color:var(--rb-ink); font-size:.9rem; }
.rb-sh-bar { flex:none; display:inline-block; width:5rem; height:.5rem; border:1px solid var(--rb-heading);
  border-radius:3px; background:var(--rb-card); overflow:hidden; }
.rb-sh-bar > span { display:block; height:100%; background:var(--rb-heading); }
.rb-sh-n { white-space:nowrap; }
.rb-sh-sal { color:var(--rb-muted); font-size:.85rem; }
.rb-sh-over { display:inline-flex; align-items:center; gap:.2rem; color:var(--rb-heading); font-weight:700;
  white-space:nowrap; }
.rb-sh-flags { flex:1 1 12rem; display:flex; flex-wrap:wrap; gap:.25rem .35rem; min-width:0; }
.rb-sh-flag { border:1px solid var(--rb-border); border-radius:999px; padding:.05rem .55rem; font-size:.82rem;
  color:var(--rb-ink); background:var(--rb-card); }
.rb-sh-none { color:var(--rb-muted); font-size:.85rem; }
.rb-sh-go { flex:none; }
button.rb-sh-week { font:inherit; font-size:.9rem; cursor:pointer; color:var(--rb-heading); background:transparent;
  border:1px solid var(--rb-border); border-radius:6px; padding:.2rem .6rem; display:inline-flex; align-items:center;
  gap:.25rem; white-space:nowrap; }
button.rb-sh-week:hover { text-decoration:underline; }
button.rb-sh-week:focus-visible { outline:2px solid var(--rb-heading); outline-offset:2px; }
@container rb-sh (min-width: 46rem) {
  .rb-sh-row { display:grid; grid-template-columns:minmax(11rem, 1.2fr) minmax(12rem, auto) minmax(9rem, 1fr) auto; }
}
"""


def week_token(staff_id: str, day: date) -> str:
    """The id "Their week" carries into the page (ui.open_attr) in place of booking ids: a staff id and a date,
    never a name. week_clicked opens Someone's schedule on that week."""
    return f"{WEEK_MARK}{staff_id}|{pd.Timestamp(day).date().isoformat()}"


def rows_html(rows: list[dict], label: str) -> str:
    """One row per person, as HTML that wraps (no canvas table): name, role and program, the hours bar, the flags
    and Their week."""
    items = []
    for r in rows:
        flags = "".join(f"<span class='rb-sh-flag'>{html.escape(f)}</span>" for f, _ in r["flags"])
        flags = flags or "<span class='rb-sh-none'>Nothing to flag</span>"
        go = ""
        if r.get("token"):
            whose = f"{r['short']}'s week"
            go = (f"<button type='button' class='rb-sh-week'{ui.open_attr([r['token']], whose)}"
                  f" aria-label=\"{html.escape(whose, quote=True)}\">{icons.icon('date')}Their week</button>")
        items.append(f"<li class='rb-sh-row'><div class='rb-sh-who'><span class='rb-sh-name'>"
                     f"{html.escape(ui.keep_together(r['short']))}</span><span class='rb-sh-sub'>"
                     f"{html.escape(r['sub'])}</span></div>{r['bar']}<div class='rb-sh-flags'>{flags}</div>"
                     f"<div class='rb-sh-go'>{go}</div></li>")
    return f"<ul class='rb-sh' aria-label=\"{html.escape(label, quote=True)}\">{''.join(items)}</ul>"


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def shown_week(ctx: ui.Context, weeks: list) -> date | None:
    """The week the page shows: the one picked (the Week filter's), else the week of the day open (Utah's today),
    else the first week with anyone on the calendars; None with none."""
    if not weeks:
        return None
    picked = st.session_state.get("staff_week")
    if picked in weeks:
        return picked
    default_wk = rules.week_start(ctx.default_day)
    return default_wk if default_wk in weeks else weeks[0]


def title_words(wk: date | None) -> str:
    """The title row's words: "Staff & hours · Dec 28 – Jan 3" (the week shown, Monday to Sunday), or the page's
    name alone with no week to show."""
    if wk is None:
        return "Staff & hours"
    end = wk + timedelta(days=6)
    last = f"{end.day}" if end.month == wk.month else f"{end:%b} {end.day}"
    return f"Staff & hours · {wk:%b}\u00a0{wk.day} – {last.replace(' ', chr(160))}"  # "Dec 21" never splits


def filters_on(default_wk: date | None) -> int:
    """How many of the Hours filters are off their opening choice, for a phone's "Filters (N on)": another week, a
    program, a role, or people with nothing scheduled shown."""
    ss = st.session_state
    week = ss.get("staff_week")
    return (int(week is not None and default_wk is not None and week != default_wk) + int(bool(ss.get("staff_dept")))
            + int(bool(ss.get("staff_role"))) + int(bool(ss.get("staff_idle"))))


def render(ctx: ui.Context) -> None:
    weeks = rules.staffed_weeks(ctx.snap.events)
    # The page's own title row (help.title's key, rb_title_<page>): Help shrinks to its icon and the title to fit where
    # the row is narrow (access.PAGE_TITLE_ROW), so a long word is never broken.
    with page_help.title_row("rb_title_staff"):
        # One h1 that starts with the page's name, said once ("Staff & hours · Dec 21 – 27"), its "&" plain.
        words = html.escape(title_words(shown_week(ctx, weeks)), quote=False).replace("&amp;", "&")
        st.markdown(f"<h1>{page_help.title_words(words)}</h1>", unsafe_allow_html=True, anchors=False)
        page_help.button(PAGE)
    if ctx.can("privacy") and ctx.store is not None:
        # Only the open tab is worked out (picking the other reruns the page). ?tab=privacy opens the second.
        hours_tab, privacy_tab = st.tabs(list(TABS), key=TAB_KEY, on_change="rerun",
                                         default=TABS[1] if st.query_params.get("tab") == "privacy" else None)
        with hours_tab:
            if hours_tab.open:
                _hours_page(ctx, weeks=weeks)
        with privacy_tab:
            if privacy_tab.open:
                _privacy_section(ctx)
    else:
        _hours_page(ctx, weeks=weeks)
    ui.board_clicks(PAGE)  # once: "Their week", and a person's day in the Assign pop-up (day_panel) opens Details
    if not week_clicked(PAGE):
        ui.show_details(ctx, PAGE)  # the Needs attention strip opens its lists here too


def week_clicked(page: str) -> bool:
    """After ui.board_clicks(page): "Their week" opens Someone's schedule on that person's week
    (/my?person=&day=&span=week), never Details. "View as" goes along in the address (as=, sign-in off). True when
    it switched."""
    d = st.session_state.get("_rb_dialog")
    ids = list(d.get("ids") or []) if isinstance(d, dict) and d.get("page") == page else []
    token = str(ids[0]) if ids else ""
    if not token.startswith(WEEK_MARK) or "|" not in token:
        return False
    st.session_state.pop("_rb_dialog", None)  # never Details
    target = ui.PAGES.get("my")
    if target is None:
        return False
    sid, _, iso = token.removeprefix(WEEK_MARK).rpartition("|")
    query = {"person": sid, "day": iso, "span": "week"}
    from .. import auth
    role = str(st.session_state.get("view_role") or "")
    if auth.auth_mode() != auth.AZURE and role and ui.role_slug(role):
        query["as"] = ui.role_slug(role)
    st.switch_page(target, query_params=query)
    return True


def _nobody(ctx: ui.Context, wk, filtered: bool) -> None:
    """Nobody to list: the page's own filters, or My programs (which these filters can't undo)."""
    if filtered:
        page_help.empty(f"Nobody matches these filters in {_week_words(wk)}.",
                        "Clear the Program and Role filters to see everyone.", kind=page_help.FILTERS)
        st.button("Clear filters", key="staff_clear", on_click=_clear_filters, icon=":material/filter_alt_off:")
    elif ctx.view.programs:
        page_help.empty(f"Nobody on the shared calendars works in {ui.programs_phrase(ctx.view.programs)} in "
                        f"{_week_words(wk)}.",
                        "Pick other programs under My programs in the sidebar, or clear it to see every program.")
    else:
        page_help.empty(f"Nobody is on the shared calendars in {_week_words(wk)}.", "Pick another week.",
                        kind=page_help.DATES)


def _role_words(role: str) -> str:
    return str(role)[:1].upper() + str(role)[1:]


def _hours_page(ctx: ui.Context, weeks: list | None = None) -> None:
    from . import team_day
    answer = st.container()  # filled once the week is known: the answer line comes first
    events = ctx.snap.events
    weeks = rules.staffed_weeks(events) if weeks is None else weeks
    if not weeks:
        first, last = ui.covered_dates(ctx)
        page_help.empty(f"Nobody is on the shared calendars from {page_help.dates(first, last)}.",
                        "The calendars may not have been read yet: About the data shows when each one was.",
                        kind=page_help.YET)
        if "health" in ui.PAGES:
            st.page_link(ui.PAGES["health"], label="About the data", icon=":material/info:")
        return
    complete = set(rules.snapshot_weeks(events, ctx.snap.window))
    today = ui.today(ctx)
    default_wk = rules.week_start(ctx.default_day)
    # The filters in one row that wraps where it must (a narrow screen or larger text puts the toggle under the
    # pickers, never squeezed until a word breaks). On a phone they fold into one "Filters (N on)" pop-over (the week
    # is on the title row), so the answer line and the first person are on the first screen.
    if ui.is_phone():
        n = filters_on(default_wk if default_wk in weeks else weeks[0])
        with st.container(key="staff_filters_box"):
            c = st.popover(f"Filters ({n} on)" if n else "Filters", icon=":material/filter_list:")
    else:
        c = st.container(horizontal=True, gap="small", vertical_alignment="bottom", key="staff_filters")
    width = "stretch" if ui.is_phone() else int(200 * ui.text_scale())
    wk = c.selectbox("Week", weeks, index=weeks.index(default_wk) if default_wk in weeks else 0,
                     format_func=lambda w: _week_label(w, complete), key="staff_week", width=width,
                     help="Monday to Sunday. A week marked partial runs past the edge of the data, so its hours "
                          "aren't complete and aren't checked.")
    staff = ctx.snap.staff
    if ctx.view.programs:
        staff = staff[staff["department"].isin(ctx.view.programs)]
    elif ctx.view.role == "Staff member" and ctx.view.staff_id:
        staff = staff[staff["staff_id"] == ctx.view.staff_id]
    # Staff only: volunteers are left out of the filters, the answer, the rows and the CSV, and counted in one
    # line instead.
    vols, staff = staff[staff["role"] == "volunteer"], staff[staff["role"] != "volunteer"]
    depts = c.multiselect("Program", sorted(staff["department"].unique()), key="staff_dept",
                          placeholder="All programs", width=width)
    roles = c.multiselect("Role", sorted(staff["role"].unique()), key="staff_role", placeholder="All roles",
                          format_func=_role_words, width=width)
    if depts:
        staff = staff[staff["department"].isin(depts)]
        vols = vols[vols["department"].isin(depts)]
    if roles:
        staff = staff[staff["role"].isin(roles)]
        vols = vols.iloc[0:0]  # the Role filter picks staff roles
    when = when_words(wk, today)
    # One pass over the week for both; then the volunteers are only counted.
    summary = rules.staff_week_summary(events, pd.concat([staff, vols]) if not vols.empty else staff, [wk])
    idle_n, busy_vols = 0, summary.iloc[0:0]
    if not summary.empty:
        is_vol = summary["role"] == "volunteer"
        busy_vols = summary[is_vol & (summary["hours"] > 0)]
        summary = summary[~is_vol].reset_index(drop=True)
        idle_n = int((summary["hours"] <= 0).sum())
    show_idle = c.toggle(f"Show people with nothing scheduled ({idle_n})", value=False, key="staff_idle",
                         help="They may work from calendars Roundup doesn't read, so their open hours aren't "
                              "real availability.")
    if len(busy_vols):
        st.caption(volunteers_line(len(busy_vols), float(busy_vols["hours"].sum()), when,
                                   past=wk + timedelta(days=6) < today))
    if summary.empty:
        _nobody(ctx, wk, bool(depts or roles))
        return
    checked = wk in complete
    if not checked:
        st.caption("This week runs past the edge of the data, so its hours and days off are incomplete and aren't "
                   "checked against the rules.")
    if not show_idle:
        summary = summary[summary["hours"] > 0]
    if summary.empty:
        page_help.empty(f"Nobody has time on the shared calendars in {_week_words(wk)}.",
                        "Show everyone, including people with nothing scheduled, or pick another week.")
        st.button("Show everyone", key="staff_everyone", on_click=_show_everyone, icon=":material/group:")
        return
    daily = rules.staff_daily_hours(ui.in_range(events, wk, wk + timedelta(days=6)))
    if not daily.empty:
        daily = daily[(daily["date"] >= wk) & (daily["date"] <= wk + timedelta(days=6)) & (daily["hours"] > 0)]
    worked = daily.groupby("staff_id")["date"].apply(set).to_dict() if not daily.empty else {}
    open_day = today if rules.week_start(today) == wk else wk
    planner = ui.plans_here(ctx) and ui.PAGES.get("my") is not None  # Their week: Someone's schedule
    rows = []
    for r in summary.to_dict("records"):
        sid = str(r["staff_id"])
        flags = flags_of(r, has_week=avail.week_spans(ctx.plans, sid, wk) is not None, checked=checked,
                         run=longest_run(worked.get(sid, set())))
        sub = " · ".join(x for x in (team_day.role_line(ctx, sid) or _role_words(r["role"]), str(r["department"] or ""))
                         if x)
        rows.append({"sid": sid, "short": ui.name_or_someone(ctx, sid), "sub": sub, "flags": flags,
                     "hours": float(r["hours"]), "bar": hours_bar_html(r["hours"], r["limit"]),
                     "token": week_token(sid, open_day) if planner else ""})
    # Who needs a look first (most flags), then the busiest, then by name.
    rows.sort(key=lambda x: (-len(x["flags"]), -x["hours"], x["short"]))
    text, ok = answer_words(rows, when)
    answer.markdown(answer_html(text, ok), unsafe_allow_html=True)
    total = float(summary["hours"].sum())
    open_h = summary["open_hours"].dropna()
    spare = float(open_h[open_h > 0].sum())
    st.caption(f"{ui.plural(len(rows), 'person', 'people')} · {myday.hours_spoken(total)} on the shared calendars"
               + (f" · {myday.hours_spoken(spare)} open before hourly staff reach their limit" if spare else "")
               + ". Calendar time plus setup and takedown, overlaps counted once: not timesheets or payroll.")
    st.html(f"<style>{CSS}</style>")
    st.markdown(rows_html(rows, f"Hours, {_week_words(wk)}"), unsafe_allow_html=True)
    flagged = {r["sid"]: ", ".join(f for f, _ in r["flags"]) for r in rows}
    table = pd.DataFrame({
        "Name": summary["name"], "Role": summary["role"],
        **({"Level": summary["staff_id"].map(lambda sid: ctx.levels.get(sid, ""))} if ctx.levels else {}),
        "Program": summary["department"],
        "Pay": summary["hourly"].map({True: "Hourly", False: "Salaried"}),
        "Hours": summary["hours"], "Limit": summary["limit"], "Open hours": summary["open_hours"],
        "Days worked": summary["days_worked"], "Days off": summary["days_off"],
        "Flags": summary["staff_id"].astype(str).map(flagged),
    })
    st.download_button("Download hours (CSV)", table.to_csv(index=False).encode("utf-8"),
                       file_name=f"roundup-hours-{wk:%Y%m%d}.csv", mime="text/csv", key="hours_csv",
                       on_click="ignore", icon=":material/download:")


# What staff see of their co-workers on Home (owner answer 3, Dec 22, 2026: every name for now, with settings program
# managers can use for privacy). Only for a role with the "privacy" right: program managers and Leadership.
PRIVACY_PROGRAM = "privacy_program"
PRIVACY_DONE = "privacy"
NEVER_SHOWN = ("Hours, availability, levels and time off are never shown to staff; volunteers' names follow their "
               "own rule.")
# What a setting lets staff see, at the end of "Saved: Recreation staff now see ..." (privacy.SETTINGS in a sentence).
SAVED_WORDS = {"coworkers": "who else is working today", "shift_partners": "who is on their bookings with them"}


def saved_words(program: str, setting: str, on: bool) -> str:
    """'Saved: Recreation staff now see who else is working today.' ('no longer see' when turned off)."""
    what = SAVED_WORDS.get(setting) or privacy.SETTINGS[setting].removeprefix("Staff see ")
    return f"Saved: {program} staff {'now see' if on else 'no longer see'} {what}."


def _privacy_key(program: str, setting: str) -> str:
    return f"privacy_{program}_{setting}"


def _set_privacy(db, role: str, program: str, setting: str, mine: list[str]) -> None:
    """A toggle's callback: save what it now says for this program, and say so in place (one run, no toast)."""
    on = bool(st.session_state.get(_privacy_key(program, setting)))
    try:
        db.set_privacy(role, program, setting, on, mine=mine)
    except (rstore.NotAllowed, ValueError) as e:
        assign.note(str(e), PRIVACY_DONE, ok=False)
        return
    assign.note(saved_words(program, setting, on), PRIVACY_DONE)


def _privacy_section(ctx: ui.Context) -> None:
    """'What your staff see': for one program, a toggle per privacy setting (both on unless a program manager or
    Leadership turned one off). Each change is saved at once, for everyone, in Roundup's own store."""
    if not ctx.can("privacy") or ctx.store is None:
        return
    depts = [d for d in C.DEPARTMENTS if d != C.UNASSIGNED]
    mine = [d for d in ctx.view.programs if d in depts]
    # A program manager changes My programs (every program when none are picked); Leadership any program.
    options = mine or depts
    ui.section("What your staff see")
    if st.session_state.get(PRIVACY_PROGRAM) not in options:
        st.session_state.pop(PRIVACY_PROGRAM, None)
    program = st.selectbox("Program", options, key=PRIVACY_PROGRAM,
                           help="Whose settings to change: My programs first.")
    now = privacy.settings_of(ctx.plans, program)
    for setting, words in privacy.SETTINGS.items():
        key = _privacy_key(program, setting)
        st.session_state[key] = now[setting]  # what the store says, also after someone else changed it
        st.toggle(words, key=key, on_change=_set_privacy,
                  args=(ctx.store, ctx.view.role, program, setting, list(ctx.view.programs)),
                  help=f"On: names show. Off: counted instead, as in 3 others working in {program} today.")
    assign.show_done(PRIVACY_DONE)
    st.caption(privacy.REACH)
    st.caption(assign.mode_note(ctx))
    st.caption(NEVER_SHOWN)
