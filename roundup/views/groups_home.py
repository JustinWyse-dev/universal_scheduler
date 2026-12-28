"""Group reservations' Home: the groups day (home.render sends the role here).

From the top: the title with Help (home._toolbar), one count line ("Groups today: 5 groups · 3 holds to follow up, the
first tomorrow"), each count opening its bookings in Details; then the groups table, one row per group on site that
day (its name opening its bookings, its head count, what it does that day with each booking's time and program, its
rooms and any lodge stay, and whether it is confirmed, solid, or on hold, requested or an estimate, striped, with
Follow up); then Holds to follow up (todo.on_hold: bookings on hold or requested over the next todo.HOLD_DAYS days,
soonest first), a link to Open times for groups on Sales, this week's conflicts on group bookings, and To do (open:
for Group reservations it is the work list). On a phone the table's rows are cards.

Never a contact, a price or a participant's name: head counts only.
"""
from __future__ import annotations

import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import config as C
from .. import groupsplan, icons, readiness, rules, todo, ui
from . import home

PAGE = home.PAGE
COUNT_BOX = "rb_hold_groups_counts"
COUNT_KEY = "groups-count-"
HOLDS_BOX = "rb_hold_groups_holds"
WARN = "\u26a0\ufe0e"
HALF = "\u25d0"  # ◐: on hold, requested or an estimate (with a striped edge), never a color alone
HELD = {"hold": "On hold", "request": "Requested", "estimate": "Estimate only"}
COLUMNS = ("Group", "People", "Today", "Rooms and stay", "Status")

# No "<" anywhere in it (Streamlit drops a style block that has one).
CSS = """
.rb-gh .rb-board .rb-name { white-space:normal; }
.rb-gh-box { container:rb-gh / inline-size; }
/* Too narrow for five columns (a tablet with extra-large text): each group a card, as on a phone. */
@container rb-gh (max-width: 40rem) {
  .rb-gh.rb-board-wrap { max-height:none !important; overflow:visible !important; border:none !important; }
  .rb-gh .rb-board, .rb-gh .rb-board tbody, .rb-gh .rb-board tr, .rb-gh .rb-board td,
  .rb-gh .rb-board tbody th { display:block; width:100%; }
  .rb-gh .rb-board thead { display:none; }
  .rb-gh .rb-board tbody tr { border:1px solid var(--rb-border); border-radius:8px; margin:0 0 .6rem;
    background:var(--rb-card); overflow:hidden; }
  .rb-gh .rb-board .rb-name { position:static !important; box-shadow:none !important; }
  .rb-gh .rb-board td { border-bottom:none !important; padding:.3rem .6rem .45rem !important; }
  .rb-gh .rb-board td[data-label]::before { content:attr(data-label); display:block; font-size:.72rem;
    font-weight:700; color:var(--rb-muted); letter-spacing:.03em; margin-bottom:.15rem; }
  .rb-gh .rb-board td:empty { display:none; }
}
.rb-gh-st { display:inline-flex; align-items:baseline; gap:.3rem; padding:.05rem .45rem; border-radius:6px;
  border:2px solid var(--rb-border); color:var(--rb-ink); font-weight:600; }
.rb-gh-st.rb-gh-ok { border-color:var(--st-ready-border); }
/* On hold, requested or an estimate: a striped edge (dashed means a conflict, D2b), the words and ◐ inside. */
.rb-gh-st.rb-gh-held { border:2px solid transparent;
  background:linear-gradient(var(--rb-card), var(--rb-card)) padding-box,
    repeating-linear-gradient(135deg, var(--rb-muted) 0 3px, transparent 3px 6px) border-box; }
.rb-gh-line { display:block; }
button.rb-gh-go { background:none; border:0; margin:.2rem 0 0 0; padding:0; font:inherit; color:var(--rb-link);
  text-decoration:underline; text-underline-offset:.15em; cursor:pointer; display:block; }
button.rb-gh-name { background:none; border:0; margin:0; padding:0; font:inherit; font-weight:700; color:var(--rb-link);
  text-align:left; text-decoration:underline; text-underline-offset:.15em; cursor:pointer; white-space:normal; }
p.rb-gh-hold { margin:0; color:var(--rb-ink); }
.st-key-rb_hold_groups_counts [data-testid="stBaseButton-tertiary"] { padding:.25rem .2rem !important; }
"""


def named(ev) -> str:
    """The booking's title, its program named in full (readiness.named_title: "Archery · Morning Group")."""
    return str(readiness.named_title(ev))


def program_of(ev) -> str:
    """The program a group booking is for, in full ("Indoor Climbing"), else its named title."""
    for code in str(ev.get("program_code") or "").replace(",", "/").split("/"):
        code = C.PROGRAM_CODE_ALIASES.get(code.strip(), code.strip())
        if code in C.PROGRAMS:
            return str(C.PROGRAMS[code]["name"])
    return named(ev)


def group_of(ev) -> str:
    """Whose booking it is: its group's name, else its named title."""
    return str(ev.get("group_name") or "").strip() or named(ev)


def _people(evs: list[dict]) -> str:
    """The head count only: '12', 'about 30' for an estimate, '' when no source gives one."""
    counts = [(int(e["booked"]), e.get("status") == "estimate") for e in evs
              if e.get("booked") is not None and pd.notna(e.get("booked")) and e.get("booked") > 0]
    if not counts:
        return ""
    n, guess = max(counts)
    return f"about {n}" if guess and all(g for _, g in counts) else str(n)


def _when(ev, day: date) -> str:
    start, end = pd.Timestamp(ev["start"]), pd.Timestamp(ev["end"])
    if bool(ev.get("all_day")) or (start <= pd.Timestamp(day) and end >= pd.Timestamp(day) + pd.Timedelta(days=1)):
        return "All day"
    return rules.fmt_time(start)


def starts_words(first: date, today: date) -> str:
    """'starts today', 'starts tomorrow', 'starts in 4 days' (counted from today), 'started Mon Dec 14'."""
    n = (first - today).days
    if n < 0:
        return f"started {first:%a %b} {first.day}"
    return "starts today" if n == 0 else "starts tomorrow" if n == 1 else f"starts in {n} days"


def group_rows(ctx: ui.Context, day: date) -> list[dict]:
    """One row per group with a booking that day (C.GROUP_EVENT_TYPES, cancelled left out), by its first start:
    name, ids (its bookings that day), people, today ([(time, program)]), rooms, stay ('Lodge · 3 rooms · 2 nights'
    when a lodge stay names the group), status ('confirmed', 'hold', 'request' or 'estimate': the least settled of
    its bookings) and first (its first booking's day)."""
    events = ctx.events
    live = rules.active(ui.on_day(events, day))
    groups = live[live["event_type"].isin(C.GROUP_EVENT_TYPES)] if not live.empty else live
    if groups.empty:
        return []
    stays = groupsplan.lodge_stays(ui.on_day(events, day), program_only=False)
    rows: dict[str, dict] = {}
    for ev in groups.sort_values(["start", "title"]).to_dict("records"):
        name = group_of(ev)
        row = rows.setdefault(name, {"name": name, "evs": []})
        row["evs"].append(ev)
    out = []
    order = {"estimate": 0, "request": 1, "hold": 2}
    for name, row in rows.items():
        evs = row["evs"]
        rooms = list(dict.fromkeys(r for e in evs for r in (e.get("rooms") or [])))
        mine = stays[stays.apply(lambda s: groupsplan.same_group(name, s["title"]), axis=1)] if not stays.empty \
            else stays
        stay = ""
        if not mine.empty:
            n_rooms = len({r for rs in mine["rooms"] for r in rs}) or len(mine)
            nights = max(1, (mine["end"].max().normalize() - mine["start"].min().normalize()).days)
            stay = f"Lodge · {ui.plural(n_rooms, 'room')} · {ui.plural(nights, 'night')}"
        held = [str(e.get("status")) for e in evs if str(e.get("status")) in order]
        status = min(held, key=lambda s: order[s]) if held else "confirmed"
        out.append({"name": name, "ids": [e["event_id"] for e in evs], "people": _people(evs),
                    "today": [(_when(e, day), program_of(e)) for e in evs], "rooms": rooms, "stay": stay,
                    "status": status, "first": min(pd.Timestamp(e["start"]).date() for e in evs)})
    return out


def status_html(row: dict, today: date, heading: str) -> str:
    """'Confirmed' in a solid border (no ✓: ✓ means Ready only, D2a), or '◐ On hold · starts in 2 days' in a striped
    one with Follow up."""
    if row["status"] == "confirmed":
        return "<span class='rb-gh-st rb-gh-ok'>Confirmed</span>"
    words = HELD[row["status"]]
    tail = "" if row["status"] == "estimate" else f" · {starts_words(row['first'], today)}"
    return (f"<span class='rb-gh-st rb-gh-held'><span aria-hidden='true'>{HALF}</span>"
            f"{html.escape(ui.keep_together(words + tail))}</span>"
            f"<button type='button' class='rb-gh-go'{ui.open_attr(row['ids'], heading)}>Follow up</button>")


def day_column(day: date, today: date) -> str:
    """The plan column's heading: "Today", or the day shown when it isn't today ("Wed Dec 30", cp3a #7)."""
    return COLUMNS[2] if day == today else ui.keep_together(f"{day:%a %b} {day.day}")


def table_html(rows: list[dict], day: date, today: date) -> str:
    """The groups as an HTML table that wraps (an rb-board: on a phone each row is a card)."""
    label = f"Groups on {day:%A, %B} {day.day}"
    when = day_column(day, today)
    body = []
    for r in rows:
        heading = f"{r['name']} · {day:%a %b} {day.day}"
        attr = ui.open_attr(r["ids"], heading)
        plan = "".join(f"<span class='rb-gh-line'>{html.escape(ui.keep_together(t))}{ui.NBSP}{html.escape(p)}</span>"
                       for t, p in r["today"])
        rooms = " · ".join(html.escape(ui.keep_together(x)) for x in r["rooms"])
        place = "".join(f"<span class='rb-gh-line'>{x}</span>" for x in (rooms, html.escape(r["stay"])) if x) \
            or "<span class='rb-muted'>None</span>"
        people = html.escape(r["people"]) if r["people"] else "<span class='rb-muted'>Not given</span>"
        cells = [("People", people), (when, plan), ("Rooms and stay", place),
                 ("Status", status_html(r, today, heading))]
        body.append(f"<tr><th scope='row' class='rb-name'><button type='button' class='rb-gh-name'{attr}>"
                    f"{html.escape(r['name'])}</button></th>"
                    + "".join(f"<td data-label='{k}'>{v}</td>" for k, v in cells) + "</tr>")
    return (f"<div class='rb-gh-box'><div class='rb-board-wrap rb-gh' role='region' aria-label=\"{html.escape(label)}\""
            " tabindex='0'>"
            f"<table class='rb-board'><caption class='rb-sr'>{html.escape(label)}</caption><thead><tr>"
            + "".join(f"<th scope='col'>{html.escape(when if h == COLUMNS[2] else h)}</th>" for h in COLUMNS)
            + f"</tr></thead><tbody>{''.join(body)}</tbody></table></div></div>")


def holds(ctx: ui.Context, day: date) -> pd.DataFrame:
    """Bookings on hold or requested from `day` through the next todo.HOLD_DAYS days, soonest first (To do's)."""
    return todo.on_hold(ctx.events, day)


def hold_words(ev, today: date) -> str:
    """'Sample Scout Troop · Mon Dec 21 · starts in 5 days'."""
    first = pd.Timestamp(ev["start"]).date()
    return f"{group_of(ev)} · {first:%a %b} {first.day} · {starts_words(first, today)}"


def count_parts(ctx: ui.Context, day: date, rows: list[dict], held: pd.DataFrame) -> list[dict]:
    """The count line: the groups that day (their bookings), then the holds to follow up (theirs), each with the
    words after its number and the ids it opens."""
    today = ui.today(ctx)
    ids = [i for r in rows for i in r["ids"]]
    out = [{"kind": "groups", "n": len(rows), "words": ui.plural(len(rows), "group"), "ids": ids,
            "heading": f"Groups · {day:%a %b} {day.day}"}]
    n = len(held)
    words = f"{n} {'hold' if n == 1 else 'holds'} to follow up"
    if n:
        first = pd.Timestamp(held.iloc[0]["start"]).date()
        when = ("today" if first == today else "tomorrow" if first == today + timedelta(days=1)
                else f"{first:%a %b} {first.day}")
        words += f", the first {when}" if n > 1 else f", {when}"
    out.append({"kind": "holds", "n": n, "words": words, "ids": list(held["event_id"]) if n else [],
                "heading": "Holds to follow up"})
    return out


def _count_line(ctx: ui.Context, day: date, parts: list[dict]) -> None:
    when = home.when_words(day, ui.today(ctx))
    head = f"Groups {when}:" if when else "Groups:"
    # On a phone each count has a line of its own, so no "·" ends a line and the second count never lands far
    # below the first (cp3a #7); on a computer they share one line, "·" between them.
    phone = ui.is_phone()
    with st.container(key=COUNT_BOX, horizontal=not phone, vertical_alignment="center", gap="small"):
        st.markdown(f"<span class='rb-pl-head'>{html.escape(head)}</span>", unsafe_allow_html=True, width="content")
        for i, t in enumerate(parts):
            key = f"{COUNT_KEY}{t['kind']}"
            label = ui._md(ui.keep_together(t["words"])) + (f"{ui.NBSP}·" if i < len(parts) - 1 and not phone else "")
            st.button(label, key=key, type="tertiary", width="content", disabled=not t["ids"],
                      on_click=ui.open_details, args=(list(dict.fromkeys(t["ids"])), PAGE, t["heading"]))
            ui.name_button(key, t["words"])


def _holds(ctx: ui.Context, held: pd.DataFrame) -> None:
    ui.section("Holds to follow up")
    today = ui.today(ctx)
    with st.container(key=HOLDS_BOX):
        if held.empty:
            st.markdown(f"<div class='rb-ok'>{icons.icon('ok')}No holds in the next {todo.HOLD_DAYS} days.</div>",
                        unsafe_allow_html=True)
            return
        for ev in held.to_dict("records"):
            key = "groups-hold-" + ui.wkey(ev["event_id"])
            with st.container(horizontal=True, vertical_alignment="center", gap="small", key=f"rb_{key}"):
                word = HELD.get(str(ev.get("status")), "On hold")
                st.markdown(f"<p class='rb-gh-hold'><span class='rb-gh-st rb-gh-held'><span aria-hidden='true'>"
                            f"{HALF}</span>{html.escape(word)}</span> {html.escape(ui.keep_together(hold_words(ev, today)))}"
                            "</p>", unsafe_allow_html=True, width="stretch")
                st.button("Follow up", key=key, type="tertiary", icon=":material/open_in_new:",
                          on_click=ui.open_details, args=([ev["event_id"]], PAGE, group_of(ev)))
                ui.name_button(key, f"Follow up: {group_of(ev)}")


def week_conflicts(ctx: ui.Context, day: date) -> pd.DataFrame:
    """This week's conflicts (from the day shown to Sunday: counts.this_week, the one 'this week') that touch a group
    booking."""
    v = home.home_conflicts(ctx, False)
    if v.empty:
        return v
    from .. import counts
    day, sunday = counts.this_week(day)
    groups = ui.in_range(ctx.events, day, sunday)
    ids = set(groups.loc[groups["event_type"].isin(C.GROUP_EVENT_TYPES), "event_id"])
    v = v[(v["date"] >= day) & (v["date"] <= sunday)]
    return v[v["event_ids"].apply(lambda e: bool(ids & set(e)))] if not v.empty else v


def _week_conflicts(ctx: ui.Context, day: date, found: pd.DataFrame) -> None:
    with st.container(key="rb_groups_conf"):
        if found.empty:
            st.empty()
            return
        words = f"{WARN} {ui.plural(len(found), 'conflict')} on group bookings this week"
        st.button(ui._md(words), key="groups-week-conflicts", type="tertiary",
                  on_click=home._open_conflicts,
                  args=(day.isoformat(), list(found["key"]), "", words.removeprefix(WARN + " ").capitalize()))


def render(ctx: ui.Context) -> None:
    day = ui.current_day(ctx)
    today = ui.today(ctx)
    home._toolbar(ctx, day)
    if not (ctx.first_day <= day <= ctx.last_day):
        st.warning(f"The snapshot covers {ctx.first_day:%b} {ctx.first_day.day} – {ctx.last_day:%b} "
                   f"{ctx.last_day.day}, {ctx.last_day.year}; this day may be incomplete.")
    st.html(f"<style>{home.HOME_CSS}{CSS}</style>")
    rows = group_rows(ctx, day)
    held = holds(ctx, day)
    _count_line(ctx, day, count_parts(ctx, day, rows, held))
    with st.container(key=home.DAY_BOX):
        if rows:
            st.markdown(table_html(rows, day, today), unsafe_allow_html=True)
        else:
            st.markdown(f"<div class='rb-empty-state'>{icons.icon('ok')}<span>No group is booked on this day."
                        "</span></div>", unsafe_allow_html=True)
    _holds(ctx, held)
    if ui.PAGES.get("sales") is not None:
        st.page_link(ui.PAGES["sales"], label="Open times for groups", icon=":material/arrow_forward:")
    conf = week_conflicts(ctx, day)
    _week_conflicts(ctx, day, conf)
    home._todo_panel(ctx)
    home._offered(ctx)
    ui.keep_day_in_address(day)
    ui.board_clicks(PAGE)  # once: the table's names and Follow up open Details through it
    home._conflicts_clicked()
    home._show_conflicts(ctx, home.home_conflicts(ctx, False))
    ui.show_details(ctx, PAGE)
