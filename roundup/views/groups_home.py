"""Group reservations' Home: the groups day (home.render sends the role here).

From the top: the title with Help (home._toolbar), one count line ("Groups today: 5 groups · 3 holds to follow up, the
first tomorrow"), each count opening its bookings in Details; then the groups table, one row per group on site that
day (its name opening its bookings, its head count, what it does that day with each booking's time and program, its
rooms and any lodge stay (named from the Big Picture plan where it plans one group that night, with its head count),
and whether it is confirmed, solid, or on hold, requested or an estimate, striped, with Follow up); then Holds to
follow up (todo.on_hold: bookings on hold or requested over the next todo.HOLD_DAYS days, most urgent first by
holds.order, each in holds.words, "◐ On hold 12 days · starts in 10 days", with its next step in words), a link to
Open times for groups on Sales, this week's conflicts on group bookings, and To do (open: for Group reservations it
is the work list). On a phone the table's rows are cards. Groups & holds on Program schedules
(views/groups_board.py) draws each day of its week with group_rows and table_html, so a column changes here, for
both.

Never a contact, a price or a participant's name: head counts only.
"""
from __future__ import annotations

import html
import re
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import config as C
from .. import groupsplan, holds as holds_mod, icons, rules, todo, ui
from .. import words as words_mod
from . import home

PAGE = home.PAGE
COUNT_BOX = "rb_hold_groups_counts"
COUNT_KEY = "groups-count-"
HOLDS_BOX = "rb_hold_groups_holds"
WARN = "\u26a0\ufe0e"
HALF = "\u25d0"  # ◐: on hold (with a striped edge), never a color alone; a request or an estimate has its own mark
HELD = {"hold": "On hold", "request": "Requested", "estimate": "Estimate only"}
COLUMNS = ("Group", "People", "Today", "Rooms and stay", "Status")  # "Today" names the day shown (columns())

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
/* On hold or requested: striped inside a solid edge, its own mark and words inside (stripes on the edge itself read
   as a conflict's broken line, D2b); a draft or an estimate: a dotted edge, as everywhere. */
.rb-gh-st.rb-gh-held { border:2px solid var(--rb-muted);
  background:repeating-linear-gradient(135deg, var(--rb-surface) 0 4px, var(--rb-card) 4px 8px); }
.rb-gh-st.rb-gh-held.rb-gh-est { background:none; border-style:dotted; }
.rb-gh-line { display:block; }
button.rb-gh-go { background:none; border:0; margin:.2rem 0 0 0; padding:0; font:inherit; color:var(--rb-link);
  text-decoration:underline; text-underline-offset:.15em; cursor:pointer; display:block; }
button.rb-gh-name { background:none; border:0; margin:0; padding:0; font:inherit; font-weight:700; color:var(--rb-link);
  text-align:left; text-decoration:underline; text-underline-offset:.15em; cursor:pointer; white-space:normal; }
p.rb-gh-hold { margin:0 0 .45rem 0; color:var(--rb-ink); }
p.rb-gh-hold .rb-gh-what { display:block; margin:.15rem 0 0 0; }
p.rb-gh-hold .rb-gh-step { display:block; color:var(--rb-muted); font-size:.88rem; }
.st-key-rb_hold_groups_counts [data-testid="stBaseButton-tertiary"] { padding:.25rem .2rem !important; }
"""


def named(ev) -> str:
    """The booking in words, as Groups & holds' Holds names it (holds.title: "Archery · Morning Group", "Van 12 ·
    School field trip", "Lodge stay · 2 guests")."""
    return holds_mod.title(ev)


def program_of(ev) -> str:
    """The program a group booking is for, in full ("Indoor Climbing"), else its named title."""
    for code in str(ev.get("program_code") or "").replace(",", "/").split("/"):
        code = C.PROGRAM_CODE_ALIASES.get(code.strip(), code.strip())
        if code in C.PROGRAMS:
            return str(C.PROGRAMS[code]["name"])
    return named(ev)


def group_of(ev) -> str:
    """Whose booking it is: its group's name (a code Roundup doesn't know left out, words.no_code: "PC ALL - Winter
    Club" reads "Winter Club", as the Today column says it), else its named title."""
    return words_mod.no_code(str(ev.get("group_name") or "").strip()) or named(ev)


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
    """'starts today', 'starts tomorrow', 'starts in 4 days' (counted from today), 'started Mon Dec 14': holds'."""
    return holds_mod.starts_words(first, today)


def columns(day: date, today: date) -> tuple[str, ...]:
    """The table's columns. The third names the day shown: "Today", "Tomorrow", else its weekday ("Wed"), so a week
    of tables on Groups & holds never heads Monday's plan "Today"."""
    third = "Today" if day == today else "Tomorrow" if day == today + timedelta(days=1) else f"{day:%a}"
    return (COLUMNS[0], COLUMNS[1], third, *COLUMNS[3:])


def _stay_parts(stay, plan) -> tuple[str, str]:
    """(the group a lodge stay is for, its head count) from programs.stay_words (Lodge's one wording: the group named
    from the Big Picture plan where it plans exactly one group that night, "Sample Ski Club · 5 guests"), or ("", "")
    when it names no group ("Program stay · 5 guests", "Guest")."""
    from . import programs
    try:
        got = programs.stay_words(stay, plan)
    except Exception:  # noqa: BLE001 - a stay the wording can't read keeps today's words
        return "", ""
    plain = html.unescape(re.sub(r"<[^>]+>", " ", str(got or ""))).replace(ui.NBSP, " ")
    plain = re.sub(r"^\s*(?:[◐⧗]\s*)?(?:On hold|Requested)\s*[·:-]?\s*", "", " ".join(plain.split()))
    parts = [x.strip() for x in plain.split("·") if x.strip()]
    if not parts or parts[0].lower() in ("program stay", "guest", "guests", "lodge stay"):
        return "", ""
    guests = next((re.sub(r"\D", "", x) for x in parts[1:] if re.search(r"\d+\s+guests?\b", x)), "")
    return parts[0], guests


def _stays_by_group(stays: pd.DataFrame, plan) -> list[tuple[str, dict]]:
    """Each lodge stay that day with the group it is for: from programs.stay_words when the plan names one group,
    else the stay's own title (today's match, groupsplan.same_group)."""
    out = []
    for s in stays.to_dict("records") if not stays.empty else []:
        name, guests = _stay_parts(s, plan)
        out.append((name, {**s, "_guests": guests}))
    return out


def _stay_text(mine: list[dict]) -> str:
    """'Lodge · 3 rooms · 2 nights', with the guests when the plan's wording counted them ('· 5 guests')."""
    if not mine:
        return ""
    n_rooms = len({r for s in mine for r in (s.get("rooms") or [])}) or len(mine)
    first = min(pd.Timestamp(s["start"]).normalize() for s in mine)
    last = max(pd.Timestamp(s["end"]).normalize() for s in mine)
    nights = max(1, (last - first).days)
    guests = sum(int(s["_guests"]) for s in mine if str(s.get("_guests") or "").isdigit())
    return (f"Lodge · {ui.plural(n_rooms, 'room')} · {ui.plural(nights, 'night')}"
            + (f" · {ui.plural(guests, 'guest')}" if guests else ""))


def group_rows(ctx: ui.Context, day: date) -> list[dict]:
    """One row per group with a booking that day (C.GROUP_EVENT_TYPES, cancelled left out), by its first start:
    name, ids (its bookings that day), people, today ([(time, program)]), rooms, stay ('Lodge · 3 rooms · 2 nights'
    when a lodge stay names the group), status ('confirmed', 'hold', 'request' or 'estimate': the least settled of
    its bookings) and first (its first booking's day)."""
    events = ctx.events
    live = rules.active(ui.on_day(events, day))
    groups = live[live["event_type"].isin(C.GROUP_EVENT_TYPES)] if not live.empty else live
    stays = _stays_by_group(groupsplan.lodge_stays(ui.on_day(events, day), program_only=False),
                            getattr(ctx.snap, "big_picture", None))
    named = [(n, s) for n, s in stays if n]
    if groups.empty and not named:
        return []
    rows: dict[str, dict] = {}
    for ev in groups.sort_values(["start", "title"]).to_dict("records") if not groups.empty else []:
        name = group_of(ev)
        row = rows.setdefault(name, {"name": name, "evs": []})
        row["evs"].append(ev)
    out = []
    order = {"estimate": 0, "request": 1, "hold": 2}
    used: set[str] = set()
    for name, row in rows.items():
        evs = row["evs"]
        rooms = list(dict.fromkeys(r for e in evs for r in (e.get("rooms") or [])))
        mine = [s for n, s in stays if groupsplan.same_group(name, n or str(s.get("title") or ""))]
        used |= {s["event_id"] for s in mine}
        held = [str(e.get("status")) for e in evs if str(e.get("status")) in order]
        status = min(held, key=lambda s: order[s]) if held else "confirmed"
        first_held = next((e for e in evs if str(e.get("status")) == status), None)
        people_ = _people(evs) or next((s["_guests"] for s in mine if s.get("_guests")), "")
        out.append({"name": name, "ids": [e["event_id"] for e in evs], "people": people_,
                    "today": [(_when(e, day), program_of(e)) for e in evs], "rooms": rooms,
                    "stay": _stay_text(mine), "status": status, "held": first_held,
                    "first": min(pd.Timestamp(e["start"]).date() for e in evs)})
    # A group at the lodge with nothing else booked that day: its own row, named from the plan (never a guest).
    lodged: dict[str, list[dict]] = {}
    for name, s in named:
        if s["event_id"] not in used:
            lodged.setdefault(name, []).append(s)
    for name, mine in lodged.items():
        held = [str(s.get("status")) for s in mine if str(s.get("status")) in order]
        status = min(held, key=lambda s: order[s]) if held else "confirmed"
        out.append({"name": name, "ids": [s["event_id"] for s in mine],
                    "people": next((s["_guests"] for s in mine if s.get("_guests")), ""),
                    "today": [("All day", "Lodge stay")], "rooms": [], "stay": _stay_text(mine),
                    "status": status, "held": next((s for s in mine if str(s.get("status")) == status), None),
                    "first": min(pd.Timestamp(s["start"]).date() for s in mine)})
    return out


def status_html(row: dict, today: date, heading: str) -> str:
    """'Confirmed' in a solid border (no ✓: ✓ means Ready only, D2a), or '◐ On hold 12 days · starts in 2 days' in a
    striped one with Follow up: a hold or request in holds.words, as the holds list and Groups & holds say it."""
    if row["status"] == "confirmed":
        return "<span class='rb-gh-st rb-gh-ok'>Confirmed</span>"
    held = row.get("held")
    mark = holds_mod.mark(row["status"])  # ◐ on hold, ⧗ requested, ≈ an estimate: each its own
    if row["status"] != "estimate" and held is not None:
        said = holds_mod.words(hold_row(held, today), today).removeprefix(mark).strip()
    else:
        tail = "" if row["status"] == "estimate" else f" · {starts_words(row['first'], today)}"
        said = HELD[row["status"]] + tail
    dot = " rb-gh-est" if row["status"] in ("estimate", "draft") else ""
    return (f"<span class='rb-gh-st rb-gh-held{dot}'><span aria-hidden='true'>{mark}</span>"
            f"{html.escape(ui.keep_together(said))}</span>"
            f"<button type='button' class='rb-gh-go'{ui.open_attr(row['ids'], heading)}>Follow up</button>")


def table_html(rows: list[dict], day: date, today: date) -> str:
    """The groups as an HTML table that wraps (an rb-board: on a phone each row is a card)."""
    label = f"Groups on {day:%A, %B} {day.day}"
    heads = columns(day, today)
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
        cells = [(heads[1], people), (heads[2], plan), (heads[3], place),
                 (heads[4], status_html(r, today, heading))]
        body.append(f"<tr><th scope='row' class='rb-name'><button type='button' class='rb-gh-name'{attr}>"
                    f"{html.escape(r['name'])}</button></th>"
                    + "".join(f"<td data-label='{k}'>{v}</td>" for k, v in cells) + "</tr>")
    return (f"<div class='rb-gh-box'><div class='rb-board-wrap rb-gh' role='region' aria-label=\"{html.escape(label)}\""
            " tabindex='0'>"
            f"<table class='rb-board'><caption class='rb-sr'>{html.escape(label)}</caption><thead><tr>"
            + "".join(f"<th scope='col'>{html.escape(h)}</th>" for h in heads)
            + f"</tr></thead><tbody>{''.join(body)}</tbody></table></div></div>")


def holds(ctx: ui.Context, day: date) -> pd.DataFrame:
    """Bookings on hold or requested from `day` through the next todo.HOLD_DAYS days (To do's window), most urgent
    first (holds.order, as Groups & holds' Holds tab lists them)."""
    found = todo.on_hold(ctx.events, day)
    if found.empty:
        return found
    today = ui.today(ctx)
    ranked = holds_mod.order(holds_mod.rows(found, min(day, today), window=(day - today).days + todo.HOLD_DAYS))
    place = {r["event_id"]: i for i, r in enumerate(ranked)}
    return found.assign(_rank=found["event_id"].map(place).fillna(len(place))).sort_values(
        ["_rank", "start"], kind="stable").drop(columns="_rank")


def hold_row(ev, today: date) -> dict:
    """The booking as holds.rows gives it (its words, its next step), counted from today."""
    first = pd.Timestamp(ev["start"]).date()
    frame = pd.DataFrame([ev])
    got = holds_mod.rows(frame, today, window=max(0, (first - today).days) + 1)
    if got:
        return got[0]
    since, since_from = holds_mod.held_since(ev)
    return {"day": first, "days_to": (first - today).days, "status": str(ev.get("status") or "hold"),
            "since": since, "since_from": since_from,
            "days_held": (today - since).days if since is not None and since <= today else None,
            "next_step": holds_mod.next_step(ev)}


def hold_words(ev, today: date) -> str:
    """'◐ On hold 12 days · starts in 10 days' (holds.words: how long it has stood, then how soon it starts), the
    same words as Groups & holds' Holds tab."""
    return holds_mod.words(hold_row(ev, today), today)


def hold_what(ev) -> str:
    """'Sample Scout Troop · Mon Dec 21, 12:45 PM': whose booking and when. One with no group says what it is and
    where, the place its words don't already name ("Lodge stay · 2 guests · Lodge Room 202 · Sun Dec 27")."""
    first = pd.Timestamp(ev["start"])
    when = f"{first:%a %b} {first.day}" + ("" if bool(ev.get("all_day")) else f", {rules.fmt_time(first)}")
    what = group_of(ev)
    if not str(ev.get("group_name") or "").strip():
        what = " · ".join([what, *[p for p in holds_mod.place(ev).split(" · ") if p and p not in what]])
    return f"{what} · {when}"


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
        first = pd.Timestamp(held["start"].min()).date()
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
                row = hold_row(ev, today)
                mark = holds_mod.mark(row["status"])
                said = holds_mod.words(row, today).removeprefix(mark).strip()
                dot = " rb-gh-est" if row["status"] in ("estimate", "draft") else ""
                st.markdown(f"<p class='rb-gh-hold'><span class='rb-gh-st rb-gh-held{dot}'><span aria-hidden='true'>"
                            f"{mark}</span>{html.escape(ui.keep_together(said))}</span>"
                            f"<span class='rb-gh-what'>{html.escape(ui.keep_together(hold_what(ev)))}</span>"
                            f"<span class='rb-gh-step'>{html.escape(row['next_step'])}.</span></p>",
                            unsafe_allow_html=True, width="stretch")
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
