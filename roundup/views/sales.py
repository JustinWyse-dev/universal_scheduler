"""Sales: groups to follow up, spots there is room to sell, past groups to invite back and open times for groups.

Four tabs, each role's own first: Group reservations opens on Follow-ups, everyone else (Leadership too) on Open
spots. Each tab's count is in its name ("Follow-ups (8)", "Open spots (141 spots)", "Invite back (6)"), and the open
tab stays open when a count changes (it is kept by its name without the count). Only the open tab is worked out.

Every open spot says whether it is staffed, worded for selling ("✕ No instructor yet: staff it before you push it",
"! Needs 1 more staff", "✓ Ready", "? Staffing unknown"): the session's status for the booking (through its Outlook
or sheet twin), and for a Salesforce ski lesson offering the ski sheet's lessons that half day
(skisync.half_day_lessons), since Salesforce never lists an instructor. Chips over the list pick out the last-minute
ones and each staffing kind. Lists are HTML rows that wrap (on a phone each row is a card), never a canvas table that
cuts words; a row's name opens Details.

Everything comes from the snapshot (roundup/sales.py does the sums). Nothing here changes Salesforce: it says where
the room is and who to call. Never a price, a contact or a participant: follow-ups and leads name organizations.
"""
from __future__ import annotations

import html
from datetime import timedelta

import pandas as pd
import streamlit as st

from .. import catalog
from .. import config as C
from .. import data
from .. import help as page_help
from .. import rules, sales, skisync, theme, ui
from .. import words as words_mod
from . import availability, chips

PAGE = "sales"
TEAM_PROGRAMS = ("Competition",)  # team training joined for a season, not sold by the day (TO CONFIRM)
GROUP_KIND = "day group"  # what Open times for groups asks Booking's question for

# The tabs, in order, by their names without counts. Group reservations opens on Follow-ups; everyone else on Open
# spots. TAB_KEY holds the open tab's label; its name (the label without its count) is what stays open.
FOLLOW, SPOTS, LEADS, TIMES = "Follow-ups", "Open spots", "Invite back", "Open times for groups"
TABS = (FOLLOW, SPOTS, LEADS, TIMES)
FIRST_TAB = {"Group reservations": FOLLOW}
TAB_KEY = "sales_tab"

PAGE_ROWS = 25  # open spots shown at first; "Show 25 more" adds as many again
MORE_KEY = "sales_spots_shown"
CHIPS = "sales_chips"  # chips.css styles the staffing pills under its key (st-key-sales_chips_pick)
PICK_KEY = f"{CHIPS}_pick"
SOON_KEY = "sales_soon"
SOON = "soon"
# Open times for groups: each block's answer in words. ✕ means No instructor only, so a block that can't take the
# group is "Not open", in grey.
_CELL = {"Open": "✓ Open", "Request only": "? By request", "Blocked": "Not open"}
NOT_OPEN = _CELL["Blocked"]
# The session's status -> the Sales chip kind.
_KIND_OF = {theme.NO_INSTRUCTOR: sales.NO_INSTRUCTOR, theme.NEEDS: sales.NEED_PEOPLE, theme.READY: sales.READY,
            theme.UNKNOWN: sales.UNKNOWN}
# Each kind as views/chips.py names it (its words and its look).
_CHIP_OF = {sales.NO_INSTRUCTOR: "no_instructor", sales.NEED_PEOPLE: "need_people", sales.UNKNOWN: "staffing_unknown",
            sales.READY: "ready"}
# The pill each kind is drawn in (ui's .rb-st-<name>, the cards' own look).
_PILL = {sales.NO_INSTRUCTOR: "no_instructor", sales.NEED_PEOPLE: "needs", sales.READY: "ready",
         sales.UNKNOWN: "unknown"}

# No "<" anywhere in it (Streamlit drops a style block that has one).
CSS = """
.rb-sale-box { container:rb-sale / inline-size; }
.rb-sale .rb-board .rb-name { white-space:normal; position:static; box-shadow:none; }
.rb-sale.rb-board-wrap { max-height:none; overflow:visible; }
.rb-sale .rb-st { border-radius:6px; font-size:.84rem; }
.rb-sale .rb-sale-soon { display:inline-block; margin-top:.15rem; font-size:.78rem; font-weight:700;
  color:var(--rb-heading); }
.rb-sale .rb-sale-line { display:block; }
.rb-sale .rb-sale-off { color:var(--rb-muted); }
button.rb-sale-name { background:none; border:0; margin:0; padding:0; font:inherit; font-weight:700;
  color:var(--rb-link); text-align:left; text-decoration:underline; text-underline-offset:.15em; cursor:pointer;
  white-space:normal; }
/* Too narrow for every column (a tablet with extra-large text, a phone): each row a card, its name first, the short
   facts side by side where they fit (each at least 9rem, so extra-large text puts them one to a line). */
@container rb-sale (max-width: 40rem) {
  .rb-sale .rb-board, .rb-sale .rb-board tbody, .rb-sale .rb-board tbody th { display:block; width:100%; }
  .rb-sale .rb-board thead { display:none; }
  .rb-sale .rb-board tbody tr { display:flex; flex-wrap:wrap; border:1px solid var(--rb-border); border-radius:8px;
    margin:0 0 .6rem; background:var(--rb-card); overflow:hidden; }
  .rb-sale .rb-board tbody th { flex:1 1 100%; }
  .rb-sale .rb-board td { display:block; width:auto; min-width:0; flex:1 1 9rem; border-bottom:none !important;
    padding:.3rem .6rem .45rem !important; }
  .rb-sale .rb-board td[data-label='Staffing'], .rb-sale .rb-board td[data-label='Next step'],
  .rb-sale .rb-board td[data-label='Why now'] { flex-basis:100%; }
  .rb-sale .rb-board tbody th { padding:.45rem .6rem .1rem !important; border-bottom:none !important; }
  .rb-sale .rb-board td[data-label]::before { content:attr(data-label); display:block; font-size:.72rem;
    font-weight:700; color:var(--rb-muted); letter-spacing:.03em; margin-bottom:.15rem; }
  .rb-sale .rb-board td:empty { display:none; }
}
"""


@st.cache_data(show_spinner=False, max_entries=4)
def _history(mode: str, stamp: float) -> pd.DataFrame:
    return data.load_group_history(mode)


def _when(ts: pd.Timestamp) -> str:
    return f"{ts:%a %b} {ts.day} · {rules.fmt_time(ts)}"


def _day(ts) -> str:
    ts = pd.Timestamp(ts)
    return f"{ts:%a %b} {ts.day}"


def look_words(days: int, teams: bool) -> str:
    """The phone's folded choices, as they stand: 'Look ahead: next 14 days' (', team programs in' when on)."""
    return f"Look ahead: next {days} days" + (", team programs in" if teams else "")


def _look_further() -> None:
    st.session_state["sales_days"] = max(C.SALES_LOOK_AHEAD_DAYS)


# ---------------------------------------------------------------------------
# Tabs
# ---------------------------------------------------------------------------
def tab_name(label) -> str:
    """'Open spots (141 spots)' -> 'Open spots': a tab's name without its count."""
    text = str(label or "")
    return next((t for t in TABS if text == t or text.startswith(f"{t} (")), "")


def first_tab(role: str) -> str:
    """The tab a role opens on: Group reservations Follow-ups; everyone else (Leadership too) Open spots."""
    return FIRST_TAB.get(role, SPOTS)


def tab_labels(follow: int, spots: int, leads: int | None) -> dict[str, str]:
    """{name: label}: 'Follow-ups (8)', 'Open spots (141 spots)', 'Invite back (6)' (no count while past group
    bookings aren't in the data), 'Open times for groups'."""
    return {FOLLOW: f"{FOLLOW} ({follow})", SPOTS: f"{SPOTS} ({ui.plural(spots, 'spot')})",
            LEADS: LEADS if leads is None else f"{LEADS} ({leads})", TIMES: TIMES}


def _tabs(ctx: ui.Context, labels: dict[str, str]) -> dict[str, object]:
    """The four tabs, the open one kept by its name: a count that changed since the last run (a longer look ahead)
    names the same tab with its new count before the tabs draw, so the tab stays open."""
    name = tab_name(st.session_state.get(TAB_KEY)) or first_tab(ctx.view.role)
    st.session_state[TAB_KEY] = labels[name]
    drawn = st.tabs(list(labels.values()), key=TAB_KEY, on_change="rerun")
    return dict(zip(labels, drawn))


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------
def render(ctx: ui.Context) -> None:
    page_help.title(PAGE, "Sales")
    st.caption("Which groups to call, where there's room to sell and what to push. From the Salesforce offerings "
               "and group bookings in the latest data; nothing here changes Salesforce.")
    today = ui.today(ctx)
    start = availability._now(ctx)  # what has already started can't be sold
    if ui.is_phone():  # the choices fold away, so the first spots are on the first screen
        days_now, teams_now = st.session_state.get("sales_days") or 14, bool(st.session_state.get("sales_teams"))
        box = st.expander(look_words(days_now, teams_now), key="sales_look_box")
        top = (box, box)
    else:
        top = st.columns([3, 2], vertical_alignment="bottom")
    days = top[0].segmented_control("Look ahead", C.SALES_LOOK_AHEAD_DAYS, default=14, key="sales_days",
                                    format_func=lambda d: f"Next {d} days", required=True) or 14
    teams = top[1].toggle("Include team programs", key="sales_teams",
                          help="Competition team training is joined for a season, not sold by the day, so it's left "
                               "out of open spots and classes to push unless this is on.")
    end = pd.Timestamp(today) + timedelta(days=days)
    events = ctx.snap.events  # every team's: sales looks at all of it, whatever "View as" says
    offerings = sales.upcoming_offerings(events, start, end)
    if not teams:
        offerings = offerings[~offerings["program"].isin(TEAM_PROGRAMS)]
    spots = sales.open_spots(offerings)
    follow = sales.group_followups(events, start)
    history = _history(ctx.snap.mode, data.snapshot_stamp(ctx.snap.mode))
    leads = sales.group_leads(history, events, today)

    labels = tab_labels(len(follow), int(spots["spots_remaining"].clip(lower=0).sum()),
                        None if history.empty else len(leads))
    tabs = _tabs(ctx, labels)
    with tabs[FOLLOW]:
        if tabs[FOLLOW].open:
            _followups(follow)
    with tabs[SPOTS]:
        if tabs[SPOTS].open:
            _open_spots(ctx, spots, days)
            classes = sales.by_class(offerings)
            with st.expander(f"Classes to push ({len(classes)})"):
                _classes(classes)
            with st.expander("Where the room is"):
                _where(offerings)
    with tabs[LEADS]:
        if tabs[LEADS].open:
            _leads(history, leads, events, today)
    with tabs[TIMES]:
        if tabs[TIMES].open:
            _group_times(ctx, today, days, start)
    ui.board_clicks(PAGE)  # once: a row's name (and a person's day in the Assign pop-up) opens Details
    ui.show_details(ctx, PAGE)


# ---------------------------------------------------------------------------
# HTML rows that wrap
# ---------------------------------------------------------------------------
def _name_button(text: str, ids, heading: str) -> str:
    return (f"<button type='button' class='rb-sale-name'{ui.open_attr(ids, heading)}>"
            f"{html.escape(ui.keep_together(text))}</button>")


def rows_html(label: str, heads: tuple[str, ...], rows: list[list[str]]) -> str:
    """An HTML table that wraps (an rb-board): the first cell of each row names it (already HTML), every other cell
    keeps its column's name for the card layout (a phone, or a box too narrow for every column)."""
    body = []
    for cells in rows:
        first, rest = cells[0], cells[1:]
        body.append(f"<tr><th scope='row' class='rb-name'>{first}</th>"
                    + "".join(f"<td data-label='{html.escape(h)}'>{c}</td>" for h, c in zip(heads[1:], rest))
                    + "</tr>")
    # Its styles ride with it, so a board is never drawn for a moment without them (as a table wider than a phone).
    return (f"<style>{CSS}</style><div class='rb-sale-box'><div class='rb-board-wrap rb-sale' role='region' "
            f"aria-label=\"{html.escape(label)}\" tabindex='0'><table class='rb-board'>"
            f"<caption class='rb-sr'>{html.escape(label)}</caption><thead><tr>"
            + "".join(f"<th scope='col'>{html.escape(h)}</th>" for h in heads)
            + f"</tr></thead><tbody>{''.join(body)}</tbody></table></div></div>")


def _text(value) -> str:
    if value is None or value == "" or (not isinstance(value, str) and pd.isna(value)):
        return ""
    return html.escape(ui.keep_counts(str(value)))


# ---------------------------------------------------------------------------
# Open spots
# ---------------------------------------------------------------------------
def staffing(ctx: ui.Context, ev, sheet: pd.DataFrame, table=None) -> tuple[str, str]:
    """(kind, words) for an open spot. A Salesforce ski lesson offering: the ski sheet's lessons that half day
    (skisync.half_day_lessons; `table`, skisync.half_day_table's answer, works the sheet out once for the page).
    Anything else: the session's status, through its twin (the Outlook or sheet row that shows it: ctx.twin_of),
    worded for selling."""
    if skisync.is_lesson_offering(ev):
        return sales.ski_staffing(skisync.half_day_lessons(ev, sheet, table=table), skisync.key_for(ev)[1])
    kept = ctx.kept_ids([ev["event_id"]])[0]
    status = ctx.status(ctx.by_id.get(kept) or ev)
    kind = _KIND_OF.get(status.key, sales.UNKNOWN) if status.applies else sales.UNKNOWN
    return kind, sales.staffing_words(kind, status.label)


def staffing_html(kind: str, text: str) -> str:
    """The staffing in its cards' pill: the mark, then the words (never color alone)."""
    return (f"<span class='rb-st rb-st-{_PILL[kind]}'><span aria-hidden='true'>{sales.STAFFING_MARKS[kind]}</span>"
            f" {html.escape(text)}</span>")


def spot_rows(ctx: ui.Context, spots: pd.DataFrame) -> pd.DataFrame:
    """The open spots with their staffing: columns kind and staffing (words) added, soonest first."""
    if spots.empty:
        return spots.assign(kind=pd.Series(dtype=str), staffing=pd.Series(dtype=str))
    sheet = ctx.snap.events[ctx.snap.events["source"] == "ski_schedule"]
    ski = (spots["department"] == skisync.SKI_DEPARTMENT).any()  # the sheet worked out once, if needed
    table = skisync.half_day_table(sheet) if ski else None
    found = [staffing(ctx, ev, sheet, table) for ev in spots.to_dict("records")]
    return spots.assign(kind=[k for k, _w in found], staffing=[w for _k, w in found])


def _spots_html(ctx: ui.Context, shown: pd.DataFrame, soon: pd.Timestamp) -> str:
    rows = []
    for ev in shown.to_dict("records"):
        name = words_mod.title(ev) or str(ev.get("title") or "")
        when = _when(pd.Timestamp(ev["start"]))
        heading = f"{name} · {when}"
        cap, left = ev.get("capacity"), ev.get("spots_remaining")
        spots_left = (f"{int(left)} of {int(cap)} left" if pd.notna(cap) and cap else
                      f"{ui.plural(int(left), 'spot')} left")
        when_html = html.escape(ui.keep_together(when))
        if pd.Timestamp(ev["start"]) < soon:
            when_html += "<span class='rb-sale-line rb-sale-soon'>Last-minute</span>"
        rows.append([_name_button(name, [ev["event_id"]], heading), when_html, _text(spots_left),
                     staffing_html(ev["kind"], ev["staffing"]), _text(ev.get("program"))])
    return rows_html("Open spots", ("Class", "When", "Spots left", "Staffing", "Program"), rows)


def _show_more() -> None:
    st.session_state[MORE_KEY] = int(st.session_state.get(MORE_KEY, PAGE_ROWS)) + PAGE_ROWS


def _show_all_spots() -> None:
    st.session_state[PICK_KEY] = []
    st.session_state[SOON_KEY] = []


def _chip_label(kind: str, n: int) -> str:
    """'✕ 1 needs an instructor', '! 3 need people', '? 2 staffing unknown', '✓ 4 ready' (the chips' own words)."""
    return chips.label(_CHIP_OF[kind], n)


def _open_spots(ctx: ui.Context, spots: pd.DataFrame, days: int) -> None:
    today = ui.today(ctx)
    if spots.empty:
        # upcoming_offerings keeps starts before today + days, so the last day looked at is the day before.
        page_help.empty(f"No open spots from {page_help.dates(today, today + timedelta(days=days - 1))}.",
                        "Every Salesforce session then is full, or none is on. Look further ahead for room to sell.")
        if days < max(C.SALES_LOOK_AHEAD_DAYS):
            st.button(f"Look {max(C.SALES_LOOK_AHEAD_DAYS)} days ahead", key="sales_further", on_click=_look_further,
                      icon=":material/date_range:")
        return
    programs = sorted(spots["program"].replace("", pd.NA).dropna().unique())
    picked = st.pills("Programs", programs, selection_mode="multi", key="sales_progs",
                      help="Pick programs to narrow the list; none picked shows all") or programs
    spots = spot_rows(ctx, spots[spots["program"].isin(picked) | (spots["program"] == "")])
    soon = pd.Timestamp(today) + timedelta(days=C.SALES_LAST_MINUTE_DAYS)
    last_minute = spots["start"] < soon
    counts = spots["kind"].value_counts().to_dict()
    kinds = [k for k in sales.STAFFING_KINDS if counts.get(k)]
    st.session_state[PICK_KEY] = [k for k in (st.session_state.get(PICK_KEY) or []) if k in kinds]
    st.html(chips.css(CHIPS, [_CHIP_OF[k] for k in kinds], phone=ui.is_phone()))
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key=f"{CHIPS}_row"):
        st.pills("Last-minute", [SOON], selection_mode="multi", key=SOON_KEY, label_visibility="collapsed",
                 format_func=lambda _s: f"Last-minute (next {ui.plural(C.SALES_LAST_MINUTE_DAYS, 'day')}) · "
                                        f"{int(last_minute.sum())}",
                 help="Sessions in the next few days: worth a quick push.")
        st.pills("Staffing", kinds, selection_mode="multi", key=PICK_KEY, label_visibility="collapsed",
                 format_func=lambda k: _chip_label(k, int(counts.get(k, 0))))
        if st.session_state.get(PICK_KEY) or st.session_state.get(SOON_KEY):
            st.button("Show all", key="sales_chips_all", type="tertiary", on_click=_show_all_spots,
                      icon=":material/close:", help="Show every open spot again.")
    shown = spots
    if st.session_state.get(SOON_KEY):
        shown = shown[last_minute]
    if st.session_state.get(PICK_KEY):
        shown = shown[shown["kind"].isin(st.session_state[PICK_KEY])]
    if shown.empty:
        st.info("No open spot matches the chips picked.")
        return
    limit = max(PAGE_ROWS, int(st.session_state.get(MORE_KEY, PAGE_ROWS)))
    st.markdown(_spots_html(ctx, shown.head(limit), soon), unsafe_allow_html=True)
    if len(shown) > limit:
        st.button(f"Show {min(PAGE_ROWS, len(shown) - limit)} more", key="sales_spots_more", on_click=_show_more,
                  icon=":material/expand_more:",
                  help=f"{ui.plural(len(shown) - limit, 'more open session')} after these.")
    ui.downloads(shown.drop(columns=["kind", "staffing"]), ctx, "open-spots", "sales_spots")


# ---------------------------------------------------------------------------
# Classes to push and where the room is (closed parts at the end of Open spots)
# ---------------------------------------------------------------------------
_ADVICE_ICONS = {sales.PUSH: "campaign", sales.ADD: "add_circle", sales.ON_TRACK: "check_circle"}


def _classes(classes: pd.DataFrame) -> None:
    if classes.empty:
        st.info("No Salesforce sessions in this period.")
        return
    st.caption(f":material/campaign: **Push**: under {C.SALES_PUSH_BELOW:.0%} booked with room left. "
               ":material/add_circle: **Add a session**: a waitlist, or most sessions full. "
               ":material/check_circle: **On track**: the rest.")
    rows = []
    for c in classes.to_dict("records"):
        name = words_mod.title({"title": c["title"]}) or str(c["title"])
        nxt = _day(c["next_open"]) if pd.notna(c["next_open"]) else "Full"
        rows.append([_name_button(name, c["event_ids"], f"{name} · {ui.plural(c['sessions'], 'session')}"),
                     _text(c["advice"]), _text(f"{c['left']} of {c['spots']} left"),
                     _text(f"{c['fill']:.0%} booked"), _text(c["sessions"]),
                     _text(c["waitlisted"] if c["waitlisted"] else "None"), _text(nxt)])
    st.markdown(rows_html("Classes to push", ("Class", "Advice", "Spots left", "Booked", "Sessions", "Waitlisted",
                                              "Next open"), rows), unsafe_allow_html=True)


def _where(offerings: pd.DataFrame) -> None:
    st.caption("Spots left in every class, by weekday: the half days to advertise.")
    room = sales.room_by_half_day(offerings)
    if room.empty:
        st.info("No spots left in this period.")
        return
    st.markdown(ui.table_html(room.rename(columns={"Morning": "Morning spots", "Afternoon": "Afternoon spots"}),
                              "Where the room is"), unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Follow-ups and Invite back
# ---------------------------------------------------------------------------
def _followups(follow: pd.DataFrame) -> None:
    if follow.empty:
        st.info("No group booking ahead is waiting on a step from sales.")
        return
    rows = []
    for g in follow.to_dict("records"):
        name = str(g.get("group_name") or "")
        date_words = _day(g["start"])
        people = f"about {int(g['booked'])}" if pd.notna(g.get("booked")) else ""
        rows.append([_name_button(name, [g["event_id"]], f"{name} · {date_words}"), _text(date_words),
                     _text(g.get("stage")), html.escape(str(g.get("step") or "")), _text(people),
                     _text(g.get("program"))])
    st.markdown(rows_html("Groups to follow up", ("Group", "Date", "Stage", "Next step", "People", "Program"), rows),
                unsafe_allow_html=True)
    st.caption("The stage is the Salesforce opportunity's. Next steps are suggestions, to be confirmed with the "
               "group reservations team.")


def _leads(history: pd.DataFrame, leads: pd.DataFrame, events: pd.DataFrame, today) -> None:
    if history.empty:
        st.info("Past group bookings aren't in the data yet. The Roundup administrator brings them in with the next "
                "refresh: two years of Salesforce group bookings (the organization, date, program and group size; "
                "no revenue, contacts or participants).")
        return
    back, total = sales.returning(history, events, today)
    st.caption(f"{back} of {ui.plural(total, 'group')} from the last {C.SALES_LEAD_YEARS} years "
               f"{'has' if back == 1 else 'have'} something booked again. These haven't, likeliest first. "
               "Groups are matched by name.")
    if leads.empty:
        st.success("Every past group has something booked.")
        return
    table = pd.DataFrame({
        "Group": leads["group_name"],
        "Why now": leads["why"],
        "Usually books": leads["programs"],
        "Usual size": leads["usual_size"],
        "Last came": leads["last_visit"].apply(lambda t: f"{_day(t)}, {pd.Timestamp(t).year}"),
        "Visits": leads["visits"],
    })
    rows = [[f"<strong>{html.escape(str(r['Group']))}</strong>", html.escape(str(r["Why now"])),
             html.escape(str(r["Usually books"])),
             _text(int(r["Usual size"])) if pd.notna(r["Usual size"]) else "",
             _text(r["Last came"]), _text(r["Visits"])] for r in table.to_dict("records")]
    st.markdown(rows_html("Past groups to invite back", tuple(table.columns), rows), unsafe_allow_html=True)
    st.download_button("Download CSV", table.to_csv(index=False).encode("utf-8"), file_name="roundup-invite-back.csv",
                       mime="text/csv", key="sales_leads_csv", on_click="ignore")


# ---------------------------------------------------------------------------
# Open times for groups
# ---------------------------------------------------------------------------
def block_order(found: pd.DataFrame) -> list[str]:
    """The time blocks in the order of the day (by their start's time of day), whatever day lists them first: today's
    morning blocks, already started, are left out, so the first day shown may hold only the afternoon's."""
    starts = pd.to_datetime(found["start"])
    minutes = starts.dt.hour * 60 + starts.dt.minute
    return list(minutes.groupby(found["block"]).min().sort_values(kind="stable").index)


def _grey_not_open(value) -> str:
    return f"color: {ui.pal()['muted']}" if value == NOT_OPEN else ""


def _group_times(ctx: ui.Context, today, days: int, now: pd.Timestamp) -> None:
    st.caption(f"Time blocks where a new group could go ({words_mod.kind(GROUP_KIND).lower()}): staff, rooms and "
               "equipment checked the same way as on Booking. It only suggests times; nothing is booked.")
    codes = list(C.PROGRAMS)
    # The support level gets the room for its words ("Level II · some support") with extra-large text too.
    c = st.columns([2, 1, 2]) if not ui.is_phone() else (st.container(), st.container(), st.container())
    code = c[0].selectbox("Program", codes, index=codes.index("IC") if "IC" in codes else 0, key="sales_gt_prog",
                          format_func=lambda k: f"{C.PROGRAMS[k]['name']} ({k})")
    size = c[1].number_input("Group size", min_value=1, max_value=200, value=10, step=1, key="sales_gt_size")
    support = c[2].selectbox("Support level", C.SUPPORT_LEVELS, index=min(1, len(C.SUPPORT_LEVELS) - 1),
                             key="sales_gt_support", format_func=words_mod.support)
    lo, hi = ui.covered_dates(ctx)
    first, last = max(today, lo), min(today + timedelta(days=days - 1), hi)
    if first > last:
        st.info("The latest data doesn't cover these days.")
        return
    key, snap, plans = availability._schedule(ctx)  # Roundup's plans in, as on Booking
    found = availability._find(ctx.snap.mode, data.snapshot_stamp(ctx.snap.mode), key, first, last, code, int(size),
                               support, GROUP_KIND, catalog.overrides_key(), _snap=snap, _plans=plans)
    if not found.empty:
        found = found[found["start"] >= now]  # a block that has already started can't be offered
    if found.empty:
        st.info(f"{C.PROGRAMS[code]['name']} has no time blocks to offer in these days (season or weekdays).")
        return
    if season := availability._out_of_season(code, found["date"]):
        st.info(ui.keep_together(f"{season} Pick another program."))
        return
    n_open = int((found["status"] == "Open").sum())
    st.caption(f"{ui.plural(n_open, 'open block')} for {C.PROGRAMS[code]['name']} in these days. ✓ open, "
               "? by request, Not open (in grey): Booking → Find a time says why.")
    grid_html = getattr(availability, "grid_html", None)  # Booking's one picture, once it has it
    drawn = False
    if callable(grid_html):
        try:
            st.markdown(grid_html(found, key="Open times for groups", size=int(size), booking_type=GROUP_KIND,
                                  code=code), unsafe_allow_html=True)
            drawn = True
        except TypeError:  # another shape than this page asks for: its own grid below
            drawn = False
    if not drawn:
        grid = found.assign(Day=found["date"].apply(_day), cell=found["status"].map(_CELL))
        order = block_order(found)
        pivot = grid.pivot_table(index=["date", "Day"], columns="block", values="cell", aggfunc="first").reset_index()
        pivot = pivot.sort_values("date").drop(columns="date")[["Day", *[b for b in order if b in pivot.columns]]]
        pivot = pivot.fillna("")
        st.dataframe(pivot.style.map(_grey_not_open), hide_index=True, height=min(520, 38 + 35 * len(pivot)))
    if "availability" in ui.PAGES:
        st.page_link(ui.PAGES["availability"], label="Plan a group on Booking", icon=":material/event_available:")
