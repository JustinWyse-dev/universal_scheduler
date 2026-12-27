"""The volunteer team's Home: what it opens on, above To do.

home._team_frame (the volunteer team's Home, and any role without a Home of its own) calls `top(ctx, day)` right
under the toolbar; it draws only for the volunteer team: the urgent spots waiting for its sign-off before they go out
to volunteers (views/signoff.py: Approve, Decline and Not now), then the coverage board, before To do.

The coverage board (roundup/seats.py works out its rows): every volunteer spot short in the next seats.BOARD_DAYS
(14) days from now on Utah's clock, bookings that ask for volunteers and the ski team's front- and back-of-house
shifts. One count says what it counts and over which days ("Volunteer spots short: ! 28 spots on 9 bookings and 2
ski shifts in the next 14 days"); then one filter by how soon (seats.SOON: Today, Tomorrow, In 2 to 7 days, Later,
each with its open seats), opening on Today and Tomorrow, with Show all; then a row per booking or shift, unfilled
first, then soonest: when, what, its seats (a square each, navy when someone is on it, an orange outline while open,
"1 of 3") and the next step: "Offer it" (the Offer to volunteers pop-up, as on Open needs), "Offered", "Asked by a
program manager", "See Urgent spots to offer" for a booking that list above already holds (its Approve is there:
nothing is listed twice with a button), "\u2713 Filled", or for a ski shift "Change it on the ski sheet". At most
BOARD_ROWS rows, then "N more on Open needs". On a phone, a card a row.
Volunteers are counted, never named. A booking's words open it in Details: the page that draws the board (Home)
ends with ui.show_details(ctx, PAGE). Tests: tests/test_coverage_board.py, tests/test_team_signoff.py.
"""
from __future__ import annotations

import html
import re
from datetime import date

import pandas as pd
import streamlit as st

from .. import access, rules, seats, signoffs, ui
from .. import config as C
from .. import needs as needs_mod
from .. import store as rstore

ROLE = "Volunteer team"
WINDOW_KEY = "home_vt_window"  # the old window control's key (no longer drawn: the board filters by how soon)
SOON_KEY = "home_vt_soon"      # the board's one filter: seats.SOON, opening on Today and Tomorrow
OFFER_IT = "Offer it"          # the board's verb, the same words its pop-up's button uses ("Offer it to ...")
IN_URGENT = "See Urgent spots to offer"     # a booking already in Urgent spots to offer: no second button
ASKED_URGENT = "Asked: see Urgent spots to offer"
OFFER = "_rb_vt_offer"       # the booking whose "Offer to volunteers" pop-up is open (the need, as plain values)
BOARD = "rb_hold_vt_board"
BOARD_ROWS = 12
WIDTHS = [1.3, 2.7, 1.4, 1.6]
SHEET_WORDS = "Change it on the ski sheet"
NEVER_NAMED = "Volunteers are counted, never named."
HOC = "Volunteer occurrences"  # the HandsOn Connect file's tab on Prepare files
HEADS = ("When", "Booking or shift", "Seats", "Next step")
SEATS_SHOWN = 24  # squares drawn at most (the words say the number)
MORE_ICON = ":material/arrow_forward:"  # the board's "N more on Open needs" (Urgent spots to offer's has its own)

CSS = """
.st-key-rb_vt_head { border-bottom:2px solid var(--rb-border); }
[class*="st-key-rb_vt_row_"] { border-bottom:1px solid var(--rb-border); padding:.1rem 0; }
/* Each part of a row keeps Streamlit's own space under it (its markdown box is pulled up by as much), so the
   words sit inside their row, never on its rule. */
p.rb-vt-h { margin:0 0 1rem 0; font-size:.85rem; font-weight:700; color:var(--rb-muted); }
p.rb-vt-when { margin:0 0 1rem 0; font-weight:700; color:var(--rb-ink); }
p.rb-vt-what, p.rb-vt-step { margin:0 0 1rem 0; color:var(--rb-ink); }
.rb-vt-whole { white-space:nowrap; }
p.rb-vt-step.rb-muted { color:var(--rb-muted); }
p.rb-vt-count { margin:.2rem 0 1.2rem 0; line-height:1.6; }
.rb-seats-row { display:flex; flex-wrap:wrap; align-items:center; gap:.4rem; margin:0 0 1rem 0; }
[class*="st-key-vt-see-"] button { padding-left:0 !important; padding-right:0 !important; min-height:0;
  justify-content:flex-start; }
[class*="st-key-vt-see-"] button p { font-size:1rem; color:var(--rb-link); text-align:left;
  text-decoration:underline; text-underline-offset:.15em; }
.rb-seats { display:inline-flex; flex-wrap:wrap; gap:3px; max-width:9rem; }
.rb-seat { display:inline-block; width:.8rem; height:.8rem; box-sizing:border-box; border-radius:2px;
  border:2px solid var(--st-needs-border); background:transparent; }
.rb-seat.rb-seat-on { background:var(--rb-heading); border-color:var(--rb-heading); }
.rb-seats-n { white-space:nowrap; color:var(--rb-ink); }
[class*="st-key-rb_vt_card_"] { border:1px solid var(--rb-border); border-radius:8px; padding:.5rem .7rem;
  margin-bottom:.5rem; }
.rb-sr { """ + access.SR_ONLY + """ }
"""


def top(ctx: ui.Context, day: date) -> None:
    """The volunteer team's own part of Home, under the toolbar; nothing for any other role."""
    if ctx.view.role == ROLE:
        _draw(ctx, day)


def _draw(ctx: ui.Context, day: date) -> None:
    """The volunteer team opens on "Urgent spots to offer" (owner answer 1, Dec 22, 2026), then the coverage board.
    Both count from now, whichever day Home shows."""
    from . import signoff
    signoff.panel(ctx, key="home")
    board(ctx)
    _offer_pop_up(ctx)


# ---------------------------------------------------------------------------
# The rows
# ---------------------------------------------------------------------------
def board_rows(ctx: ui.Context, window: str, today: date | None = None, now=None, *,
               days: int | None = None) -> tuple[list[dict], int]:
    """(the board's rows for `window`, or with `days` for that many days from today, how many bookings today still
    need volunteers), from now on Utah's clock (todo.now_for). The spots are the ones Open needs' Volunteers tab
    lists (needs.volunteer_spots, each booking once)."""
    from ..todo import now_for
    today = today or ui.today(ctx)
    now = pd.Timestamp(now if now is not None else now_for(ctx.snap.mode, today))
    end = (pd.Timestamp(today) + pd.Timedelta(days=days)) if days is not None else seats.window_end(window, now)
    last = max((end - pd.Timedelta(microseconds=1)).date(), today)
    ski = getattr(ctx.snap, "ski_volunteers", None)
    spots = needs_mod.volunteer_spots(ctx.fold_ski(ui.in_range(ctx.snap.events, today, last)), ski, today, last,
                                      now=now)
    today_bookings = 0
    if not spots.empty:
        today_bookings = int(spots.loc[(spots["event_id"] != "") & (spots["date"] == today), "event_id"].nunique())
        spots = spots[pd.to_datetime(spots["start"]) < end]
    plans = ctx.plans
    found = seats.rows(spots, ctx.by_id, getattr(plans, "shift_offers", None), getattr(plans, "offer_asks", None),
                       now=now, roster=ctx.roster, ski_volunteers=ski, until=end, today=today)
    return found, today_bookings


def needs_for(ctx: ui.Context, rows_: list[dict], today: date) -> dict[str, dict]:
    """The open need (kind volunteers) behind each booking's row, as the offer pop-up takes it: needs.open_needs over
    the bookings shown, with a hidden twin's needs (ctx.needs_of). Plain values (no Timestamps)."""
    ids = {r["event_id"] for r in rows_ if r["event_id"]}
    if not ids:
        return {}
    evs = ctx.snap.events[ctx.snap.events["event_id"].isin(ids)]
    if evs.empty:
        return {}
    evs = rules.active(ctx.fold_ski(evs))
    first = min([today] + [r["date"] for r in rows_ if r["event_id"]])
    last = max(r["date"] for r in rows_ if r["event_id"])
    found = needs_mod.open_needs(evs, first, last, needs_for=ctx.needs_of)
    out = {}
    for n in found[found["kind"] == "volunteers"].to_dict("records") if not found.empty else []:
        out.setdefault(str(n["event_id"]), _plain(n))
    return out


def _plain(need: dict) -> dict:
    """A need as plain values, to keep in the session."""
    out = {}
    for k, v in need.items():
        if isinstance(v, pd.Timestamp):
            out[k] = v.isoformat()
        elif isinstance(v, (list, tuple)):
            out[k] = list(v)
        elif not isinstance(v, (str, int, float, bool, date)) and v is not None:
            out[k] = str(v)
        else:
            out[k] = v
    return out


def _fallback_need(row: dict) -> dict:
    """The offer pop-up's need for a row with no open need found (counted another way): its own counts."""
    return {"event_id": row["event_id"], "title": row["title"], "start": row["start"].isoformat(),
            "end": row["end"].isoformat(), "program_code": "", "kind": "volunteers",
            "count": max(1, row["need"] - row["have"])}


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------
def seats_html(have: int, need: int) -> str:
    """A square per seat (navy when filled, an orange outline while open; CSS boxes, never characters), then
    '1 of 3'. Read out as '1 of 3 volunteer spots filled'."""
    shown = min(need, SEATS_SHOWN)
    on = min(have, shown)
    boxes = "".join("<span class='rb-seat rb-seat-on'></span>" for _ in range(on)) + \
        "".join("<span class='rb-seat'></span>" for _ in range(shown - on))
    return (f"<div class='rb-seats-row'><span class='rb-seats' role='img' "
            f"aria-label=\"{html.escape(seats.seats_label(have, need), quote=True)}\">{boxes}</span>"
            f"<span class='rb-seats-n' aria-hidden='true'>{html.escape(seats.seats_words(have, need))}</span></div>")


def counter_html(rows_: list[dict], window: str, today: date, today_bookings: int, *, days: int | None = None) -> str:
    """The counter, its number as a "needs people" chip (orange means only that)."""
    words = seats.counter_words(rows_, window, today, today_bookings, days=days)
    n = seats.open_seats(rows_)
    mark = f"! {n} "
    if n and mark in words:
        head, tail = words.split(mark, 1)
        chip = f"<span class='rb-st rb-st-needs'><span aria-hidden='true'>!</span>{ui.NBSP}{n}</span> "
        out = html.escape(head) + chip + html.escape(ui.keep_together(tail))
    else:
        out = html.escape(ui.keep_together(words))
    return f"<p class='rb-vt-count'>{out}</p>"


def _open_offer(need: dict) -> None:
    """"Offer a spot": the Offer to volunteers pop-up for this booking (one pop-up at a time)."""
    from . import home
    ui._close_details()
    st.session_state.pop(home.CONFLICTS, None)
    st.session_state.pop(home.MORE, None)
    st.session_state[OFFER] = dict(need)


def _close_offer() -> None:
    st.session_state.pop(OFFER, None)


@st.dialog("Offer to volunteers", width="large", on_dismiss=_close_offer)
def _offer_dialog(ctx: ui.Context, need: dict) -> None:
    from . import needs as needs_view
    needs_view._volunteer_body(ctx, need)  # it starts with ctx = ui.fresh(ctx)


def _offer_pop_up(ctx: ui.Context) -> None:
    """The Offer to volunteers pop-up, while it's open and no other pop-up is (Details, the Assign pop-up)."""
    need = st.session_state.get(OFFER)
    if not need:
        return
    if ui.pop_up_open():
        _close_offer()
        return
    _offer_dialog(ctx, need)


def _step(ctx: ui.Context, row: dict, need: dict | None, i: int, urgent: frozenset | set = frozenset()) -> None:
    """The row's next step. A booking listed in Urgent spots to offer (`urgent`) points there, never a second
    button (one verb per action: Approve is up there)."""
    state = row["state"]
    if state != seats.FILLED and row["event_id"] and row["event_id"] in urgent:
        st.markdown(f"<p class='rb-vt-step'>{ASKED_URGENT if state == seats.ASKED else IN_URGENT}</p>",
                    unsafe_allow_html=True)
        return
    if state == seats.FILLED:
        st.markdown("<p class='rb-vt-step'><span class='rb-st rb-st-ready'><span aria-hidden='true'>\u2713</span>"
                    "Filled</span></p>", unsafe_allow_html=True)
    elif not row["event_id"]:
        url = C.SHEET_LINKS.get("ski", "")
        if url:
            st.markdown(f"<p class='rb-vt-step'><a href=\"{html.escape(url, quote=True)}\" target='_blank' "
                        f"rel='noopener'>{SHEET_WORDS}</a></p>", unsafe_allow_html=True)
        else:
            st.markdown(f"<p class='rb-vt-step rb-muted'>{SHEET_WORDS}</p>", unsafe_allow_html=True)
    elif state == seats.OFFERED:
        st.markdown("<p class='rb-vt-step'>Offered</p>", unsafe_allow_html=True)
    elif state == seats.ASKED:
        from .signoff import ASKERS
        words = ASKERS.get(row["asked_by"], f"Asked by {row['asked_by']}")
        st.markdown(f"<p class='rb-vt-step'>{html.escape(words)}</p>", unsafe_allow_html=True)
    elif ctx.store is not None and rstore.can_offer(ctx.view.role, signoffs.KIND):
        key = f"vt-offer-{ui.wkey(row['event_id'])}"
        st.button(OFFER_IT, key=key, type="secondary", icon=":material/campaign:", on_click=_open_offer,
                  args=(need or _fallback_need(row),))
        ui.name_button(key, f"{OFFER_IT}: {row['what']}, {row['when']}")
    else:
        st.markdown("<p class='rb-vt-step rb-muted'>Open</p>", unsafe_allow_html=True)


def _what(row: dict, page: str) -> None:
    """The booking or shift: a booking opens its Details; a ski shift is words."""
    if row["event_id"]:
        key = f"vt-see-{ui.wkey(row['event_id'])}"
        st.button(ui._md(ui.keep_together(row["what"])), key=key, type="tertiary", on_click=ui.open_details,
                  args=([row["event_id"]], page, row["title"]))
        ui.name_button(key, f"Details: {row['what']}")
    else:
        words = re.sub(r"(\S+-\S+)", r"<span class='rb-vt-whole'>\1</span>", html.escape(ui.keep_together(row["what"])))
        st.markdown(f"<p class='rb-vt-what'>{words}</p>", unsafe_allow_html=True)


def _show_all() -> None:
    st.session_state[SOON_KEY] = list(seats.SOON)


def urgent_ids(ctx: ui.Context, today: date) -> set[str]:
    """The bookings Urgent spots to offer lists (signoff.rows), so the board points there instead of a second
    button."""
    if ctx.store is None or not ctx.can("sign_off"):
        return set()
    from . import signoff
    return {str(r["event_id"]) for r in signoff.rows(ctx, today)}


def board(ctx: ui.Context) -> None:
    """The coverage board (see the module's docstring), in one box that keeps its height while drawn again. One
    count with what it counts and over which days, then one filter by how soon (seats.SOON: Today, Tomorrow, In 2 to
    7 days, Later, each with its open seats), opening on Today and Tomorrow, with Show all."""
    from . import home, prepare
    from ..todo import now_for
    today = ui.today(ctx)
    now = now_for(ctx.snap.mode, today)
    st.html(f"<style>{CSS}</style>")
    with st.container(key=BOARD):
        ui.section("Volunteer coverage")
        every, today_bookings = board_rows(ctx, "", today, now, days=seats.BOARD_DAYS)
        st.markdown(counter_html(every, "", today, today_bookings, days=seats.BOARD_DAYS), unsafe_allow_html=True)
        soon = seats.how_soon([r["date"] for r in every], now, [seats.open_of(r) for r in every])
        if SOON_KEY not in st.session_state:
            st.session_state[SOON_KEY] = list(seats.SOON_FIRST)
        with st.container(horizontal=True, vertical_alignment="center", gap="small", key="rb_vt_soon"):
            picked = st.pills("Show", list(seats.SOON), selection_mode="multi", key=SOON_KEY,
                              format_func=lambda k: f"{k} {soon.get(k, 0)}", label_visibility="collapsed",
                              help="Open volunteer spots by how soon, from now. Bookings that ask for volunteers, "
                                   "and the ski team's front- and back-of-house shifts.")
            if set(picked or ()) != set(seats.SOON):
                st.button("Show all", key="home_vt_all", type="tertiary", on_click=_show_all)
        picked = set(picked or ()) or set(seats.SOON)  # nothing picked shows everything
        found = [r for r in every if seats.row_soon(r, now) in picked]
        if not found and every:
            st.caption("No volunteer spots short then. Show all lists the other days.")
        urgent = urgent_ids(ctx, today) if found else set()
        shown = found[:BOARD_ROWS]
        needs = needs_for(ctx, shown, today) if shown else {}
        phone = ui.is_phone()
        if shown and not phone:
            with st.container(key="rb_vt_head"):
                cols = st.columns(WIDTHS, vertical_alignment="bottom", gap="small")
                for col, words in zip(cols, HEADS):
                    col.markdown(f"<p class='rb-vt-h'>{words}</p>", unsafe_allow_html=True)
        for i, row in enumerate(shown):
            need = needs.get(row["event_id"])
            if phone:
                with st.container(key=f"rb_vt_card_{i}"):
                    st.markdown(f"<p class='rb-vt-when'>{html.escape(ui.keep_together(row['when']))}</p>",
                                unsafe_allow_html=True)
                    _what(row, home.PAGE)
                    st.markdown(seats_html(row["have"], row["need"]), unsafe_allow_html=True)
                    _step(ctx, row, need, i, urgent)
                continue
            with st.container(key=f"rb_vt_row_{i}"):
                cols = st.columns(WIDTHS, vertical_alignment="center", gap="small")
                cols[0].markdown(f"<p class='rb-vt-when'>{html.escape(ui.keep_together(row['when']))}</p>",
                                 unsafe_allow_html=True)
                with cols[1]:
                    _what(row, home.PAGE)
                cols[2].markdown(seats_html(row["have"], row["need"]), unsafe_allow_html=True)
                with cols[3]:
                    _step(ctx, row, need, i, urgent)
        more = len(found) - len(shown)
        if more > 0 and ui.PAGES.get("needs") is not None:
            st.page_link(ui.PAGES["needs"], label=f"{more} more on Open needs", icon=MORE_ICON,
                         query_params={"tab": "volunteers"})
        st.caption(NEVER_NAMED)
        if ui.PAGES.get("prepare") is not None and HOC in prepare.tabs_for(ctx):
            st.page_link(ui.PAGES["prepare"], label="Make the HandsOn Connect file", icon=":material/upload_file:")
