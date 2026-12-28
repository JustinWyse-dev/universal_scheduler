"""Open needs: everything that still needs an instructor, staff, volunteers or a horse, and who's free.

Staff asked to spot unstaffed programs and offer help, and managers to re-staff fast when someone
calls out. Each need has one button that opens it and, for staffing, one that lists who could cover
it: people already at work and free first, then people who'd be adding hours, each with what they
have just before and after. A program manager assigns someone from there with the Assign button beside
their name: it goes into Roundup's own plans (Assignments page), never into the calendar or system that owns
the booking. Or offers it: it goes to the top of each person's Home with one button to pick it up, and
the first to confirm gets it (views/offer.py). Volunteer spots go out to the volunteers free then only with the
volunteer team's yes: a program manager or Leadership asks the team to offer one (store.Store.ask_to_offer).
A lesson on the ski sheet lists its own Who could cover (views/ski_cover.py: Same resort, Resort change and
Call list, only people checked off for it), and ?cover=<booking key> (the ski Audit's link for a Salesforce ski
booking that isn't on the ski sheet) opens the same lists for that booking, with how to put it on the sheet.

The ranges are the day, this week (to Sunday), next week (Monday to Sunday) and the next 14 days, and one
plain line says where a source's data stops inside them. Who's free opens on the first of My programs, with
that program's own time blocks; a program manager's Assign button beside a name opens the Assign form on that
person for what's booked then. Behind any pop-up opened for one booking, the page names that booking.

The Volunteers tab is the volunteer team's working list (it opens first for them): "Urgent spots to offer (N)"
first (views/signoff.py: Approve, saying how many volunteers it goes to, Decline, Not now, Details), then how soon the
open spots are (seats.how_soon, counting spots: the list's filter, opening on Today and Tomorrow), then every short
spot from every program in one list as seats, grouped by day (bookings that ask for volunteers, the Equestrian session
sheet and the ski team's front- and back-of-house shifts; the coverage board's rows, seats.rows), each with where it
stands (signoffs.stands_words: "Offered to 12 volunteers · no answer yet", "Taken by a volunteer", "Asked by the
Equestrian program manager", "2 volunteers said they can help") and the reader's next step: "Offer it" for the team,
"Ask the volunteer team" for a program manager or Leadership on My programs' bookings, "Change it on the ski sheet" on
a ski shift. Counted and never named.
"""
from __future__ import annotations

import html
from datetime import date, datetime, time, timedelta

import pandas as pd
import streamlit as st

from .. import data, icons, offers, planning, seats, signoffs
from .. import config as C
from .. import help as page_help
from .. import needs as needs_mod
from .. import readiness, rules, ui
from .. import store as rstore
from . import offer, ski_cover

PAGE = "needs"
RANGE_HELP = "From the day picked at the top. This week runs to Sunday; Next week is the Monday to Sunday after it."
STAFFING = ("instructor", "staff")
NEED_KEYS = ("event_id", "title", "start", "end", "program_code", "kind", "count")
OK, WARN = "✔︎", "⚠︎"  # drawn as text marks, never as emoji
FREE_SHOWN = 8              # people listed before "N more people"
ASK = "needs_free_asg"      # Who's free: whose Assign button was pressed, for what time
ASG = "free-asg"            # the keys of the Assign pop-up's form (assign.assign_form) start with this
PRESET = "_rb_free_asg_preset"
# Where the ski team's volunteer shifts are; a shift is changed on the ski sheet itself, which Roundup only reads.
SKI_SHEETS_LINK = ("Ski & Snowboard on Program schedules (Volunteer shifts tab): change a shift on the ski sheet, "
                   "which Roundup only reads")
FREE_ME = "You're free then. Tell your program manager if you can take it."  # Who's free, to a staff member on it
RESORT_CHANGE = f"resort{ui.NBSP}change"  # on a ski lesson's Who could cover row, never split across two lines
BEST_FIT = f"Best{ui.NBSP}fit"  # the first row of every list of who could do a booking (fixes.rank_people)
INFO = "ⓘ"  # a check or a note in words; ⚠︎ (WARN) is only ever a conflict's mark
FROM_TODO = "ids"            # ?ids=a,b,c: To do's "Find an instructor for N lessons" sends those bookings here
SHOW_ALL = "needs_show_all"  # the "Show all" beside the bookings from To do
CHIPS = "needs_kind"         # the chip row: its pills are keyed needs_kind_pick (views/chips' one look)
FIT_KEPT = "_rb_needs_fit"   # best fits worked out: {"stamp": plans picture, (event id, kind): {...}}
UNFOLD = "_rb_needs_unfold"  # Leadership's programs folded past LEAD_FOLD that were shown this session
FREE_OPENED = "_rb_free_opened"  # Who's free: the program and day it last opened on (its block follows the next need)
LEAD_FOLD = 5                # Leadership: a program with more needs than this folds to one line (as Whole center)
PHONE_ALL = "_rb_needs_lead_all"  # Leadership on a phone: the whole list, once its one Show line was clicked
TEAM_DAYS = 3                # The day: at most this many programs' staff lanes above the list
DAYS_AHEAD = 14              # Who's free's "Next:" looks this far ahead (as the list's Next 14 days)
SPAN_WORDS = {"This week": "this week", "Next week": "next week", "Next 14 days": "next 14 days"}
# Each kind's chip look (views/chips.LOOK) and mark: red ✕ only for no instructor, orange ! for what needs people.
CHIP_LOOK = {"instructor": "no_instructor", "staff": "need_people", "horse": "need_people", "volunteers": "need_people"}
ROW_LOOK = {"instructor": "no_instructor", "staff": "needs", "horse": "needs", "volunteers": "needs"}
FREE_STATE = ("Already at work", "Free the whole block", "Outside usual hours")  # Who's free's state words, in order
NOBODY_FREE = "Nobody on file is free for all of it."
NEEDS_WAIT = "Finding what needs people…"  # Open needs' first pass, past half a second (st.spinner)
CSS = """
.st-key-needs_chips p.rb-chips-head { margin:0; font-weight:700; color:var(--rb-heading); }
.st-key-needs_chips [data-testid="stMarkdownContainer"] { margin-bottom:0; }  /* centred on its own box */
.st-key-needs_chips p.rb-chips-zero { margin:0; font-size:.9rem; line-height:1.6; }
.st-key-needs_chips span.rb-chip-zero { display:inline-block; white-space:nowrap; color:var(--rb-muted);
  border:1px solid var(--rb-border); border-radius:1rem; padding:.05rem .6rem; margin:.1rem .35rem .1rem 0; }
p.rb-needs-soon { margin:.1rem 0 .5rem 0; line-height:1.5; color:var(--rb-ink); }
p.rb-needs-soon b { color:var(--rb-heading); }
.rb-need { border-left:5px solid var(--st-needs-border); background:var(--rb-card); padding:.4rem .8rem;
  margin:.15rem 0 0 0; border-radius:0 6px 6px 0; color:var(--rb-ink); line-height:1.45; min-width:0; }
.rb-need.rb-need-no_instructor { border-left-color:var(--st-no_instructor-border); }
.rb-need-head { display:flex; flex-wrap:wrap; align-items:center; gap:.2rem .5rem; min-width:0; }
.rb-need-head > .rb-st { flex:none; }
.rb-need-n { flex:none; display:inline-flex; align-items:center; justify-content:center; min-width:1.35rem;
  height:1.35rem; padding:0 .3rem; border-radius:.7rem; background:var(--rb-heading); color:var(--rb-card);
  font-weight:700; font-size:.8rem; line-height:1; }
.rb-need button.rb-pl { background:none; border:0; margin:0; padding:0; font:inherit; font-weight:700;
  color:var(--rb-link); white-space:normal; text-align:left; text-decoration:underline; text-underline-offset:.15em;
  cursor:pointer; line-height:inherit; min-width:0; }
.rb-need button.rb-pl:hover { text-decoration-thickness:2px; }
.rb-need-when { white-space:nowrap; color:var(--rb-ink); }
.rb-need-why { display:block; color:var(--rb-muted); margin-top:.1rem; }
.rb-need-fit { display:flex; flex-direction:column; gap:.1rem; margin-top:.25rem; min-width:0; }
.rb-need-best { color:var(--rb-ink); font-weight:600; }
.rb-need-fit-why { color:var(--rb-muted); }
.rb-need .rb-seats-row { margin:.2rem 0 0 0; }
[class*="st-key-rb_need_acts_"] { margin:.15rem 0 .55rem 0; }
.rb-lead-head { font-weight:700; color:var(--rb-heading); margin:.6rem 0 .2rem 0; line-height:1.4; }
.rb-free-state { font-weight:600; color:var(--rb-ink); }
"""


def _need_title(ctx: ui.Context, need: dict) -> str:
    """The booking a pop-up opened for, named in words ("Archery · Open Group", never "AR - Open Group";
    ui.title_words), as its heading says it."""
    ev = ctx.by_id.get(need.get("event_id"))
    return ui.title_words(ev if ev is not None else need, ctx) or str(need.get("title") or "")


def _cover(need: dict) -> None:
    ui._close_details()  # one pop-up at a time
    st.session_state.pop(ASK, None)
    _start_over()
    st.session_state["needs_cover"] = need


def _close_cover() -> None:
    st.session_state.pop("needs_cover", None)
    st.session_state.pop(offer.JUST, None)  # the pop-up's done line goes with it
    _start_over()


def _start_over() -> None:
    """Who could cover opens and closes with nothing of the last one in it: no Assign pop-up open, no name's check
    open (views/fill.py), no "Filled" from before."""
    from . import assign, fill
    st.session_state.pop(ui.ASSIGN, None)
    st.session_state.pop(assign.FILLED, None)
    st.session_state.pop(fill.UNDER, None)


def _offer_section(ctx: ui.Context, need: dict, footer: bool = False) -> None:
    """Offer it to people, or for a volunteer spot from a role the volunteer team signs off for, ask the team
    (offer.offer_form). `footer`: the Offer or Ask pop-up's own form, its button in a footer that stays on screen."""
    ev = ctx.by_id.get(need["event_id"])
    kind = need.get("kind") or "staff"
    if ev is None or not rstore.can_offer(ctx.view.role, kind):
        return
    # A program manager's or Leadership's volunteer spot goes out only with the volunteer team's yes: they ask.
    ui.section("Volunteer spots" if rstore.needs_sign_off(ctx.view.role, kind) else "Offer it to people")
    offer.offer_form(ctx, ev, kind, int(need.get("count") or 1), key=f"offer-{ui.wkey(need['event_id'], kind)}",
                     footer=footer)


def _hand(ctx: ui.Context, ev, kind: str, key: str) -> None:
    """"I can take this" for a staff member free for a booking that still needs someone and hasn't started
    (callout.hand_up): it tells the program managers, on Home. `kind` "" is the booking's own staffing need."""
    from ..todo import now_for
    from . import callout
    if ev is None or ctx.can("assignments"):
        return
    if pd.Timestamp(ev["start"]) <= pd.Timestamp(now_for(ctx.snap.mode, ui.today(ctx))):
        return  # under way or over: too late to say
    kind = kind if kind in STAFFING else callout.staffing_need(ev)
    if kind and ctx.view.staff_id not in planning.declined_by(ev):
        callout.hand_up(ctx, ev, kind, key)


def _open_form_on(ctx: ui.Context, form: str, event_id: str, staff_id: str) -> None:
    """Open an Assign form (assign.assign_form, keys starting with `form`) on one person. Someone free for the
    time asked about but not for the whole booking is still in it: the form then lists everyone, and its
    check says what the choice would break."""
    from . import assign
    ev = ctx.event(event_id)
    listed = assign._staff_options(ctx, ev, False)[0] if ev is not None else []  # the picker's own list
    st.session_state[f"{form}-all"] = staff_id not in set(listed)
    st.session_state[f"{form}-who"] = staff_id


# fixes.rank_people's people, as a table: with their role in words, level and tier, whether they only assist, where
# they are, and their hours against their limit in the booking's week (the rows say them as the Assign pop-up does).
RANKED = [*needs_mod.FREE_COLUMNS, "why", "rank", "best", "level", "tier", "role_words", "assists", "state", "hours",
          "limit", "week_of"]


def ranked_free(ctx: ui.Context, ev, need: str = "staff") -> pd.DataFrame:
    """Who could cover one booking, in the one order every list of them uses (fixes.rank_people: qualified, free
    for the whole booking, at work then, usual hours, fewest hours, My programs), the first marked as the best fit.
    Never who said they can't make it, nor anyone on time off, nor a volunteer. In the place of someone on it who
    is on time off then (fixes.need_of), as Details' Free then and the Assign pop-up rank them."""
    from .. import fixes
    from . import fill
    swap = next((n["replaces"] for n in fill.needs_here(ctx, ev) if n["kind"] in STAFFING and n["replaces"]), "")
    found = fixes.rank_people(dict(ev), ctx.snap.events, ctx.snap.staff, ctx.plans, need=need,
                              mine=ctx.view.programs, instead_of=swap)
    return pd.DataFrame(found, columns=RANKED) if found else pd.DataFrame(columns=RANKED)


@st.dialog("Who could cover", width="large", on_dismiss=_close_cover)
def _cover_dialog(ctx: ui.Context, need: dict) -> None:
    ctx = ui.fresh(ctx)  # after an assignment or an offer saved here, the pop-up shows it
    start, end = pd.Timestamp(need["start"]), pd.Timestamp(need["end"])
    ui.subsection(ui.keep_together(f"{_need_title(ctx, need)} · {start:%a %b} {start.day}, "
                                   f"{rules.fmt_range(start, end)}"))
    if need.get("booking_key"):  # a Salesforce ski booking that isn't on the ski sheet (?cover=): no buttons
        ski_cover.panel(ctx, ski_cover.spec_of_booking(ctx, need["booking_key"]), None, heading=False)
        return
    ev = ctx.by_id.get(need["event_id"])
    if ski_cover.is_sheet_lesson(ctx, ev):
        _ski_cover(ctx, need, ev)
        return
    code = str(need.get("program_code") or "").split("/")[0]  # whose team it draws on (needs.who_words)
    free = ranked_free(ctx, ev, need.get("kind") or "staff") if ev is not None else \
        needs_mod.who_is_free(ctx.snap.events, ctx.snap.staff, start, end, code, ctx.plans, lesson=True,
                              levels=ctx.levels)
    can = ctx.can("assignments")
    form = f"cover-asg-{need['event_id']}"
    if can and _filled_here(ctx, ev):  # filled here: "Filled" and what was done, never "N people are free then"
        _offer_section(ctx, need)
        return
    if can and not free.empty:  # who said "I can take this", marked so (callout.hand_up), never moved up the list
        from . import callout
        up = callout.hands(ctx.store, need["event_id"])
        up = set(up.loc[up["kind"].isin(STAFFING), "staff_id"]) if not up.empty else set()
        free = free.assign(hand=free["staff_id"].isin(up))
    # Assign beside a name opens the check under that name, with their day and the Assign form's buttons.
    on_assign, under = _assign_under(ctx, ev, f"cover-{need['event_id']}") if can else (None, None)
    _free_table(free, f"cover-{need['event_id']}", code, can, ctx.levels, target=need["title"],
                on_assign=on_assign, me=ctx.view.staff_id,
                me_then=lambda: _hand(ctx, ev, need.get("kind") or "staff", "cover"), under=under)
    if can:
        from . import assign
        ui.section("Assign someone")
        assign.assign_form(ctx, need["event_id"], "staff", key=form)
    _offer_section(ctx, need)


def _assign_under(ctx: ui.Context, ev, list_key: str):
    """(Assign beside a name, what is drawn under each name) for a list of who could cover `ev`: Assign opens the
    check under that name (views/fill.confirm_under: their day with this booking dotted in, what putting them on it
    breaks, Assign and publish and Save as a draft), taking the place of someone on it on time off then
    (fixes.need_of). (None, None) without the booking."""
    from . import fill
    if ev is None:
        return None, None
    need = next((n for n in fill.needs_here(ctx, ev) if n["kind"] in STAFFING), None)
    repl = need["replaces"] if need is not None else ""

    def under(staff_id: str) -> None:
        if fill.under_for(list_key) == staff_id:
            fill.confirm_under(ctx, ev, staff_id, list_key, replaces=repl)
    return (lambda sid: fill.open_under(list_key, sid)), under


def _filled_here(ctx: ui.Context, ev) -> bool:
    """What a save under a name in this pop-up did (views/fill.filled_block: the done line and Undo, or Undo's own
    line). True when the booking needs no one now: "Filled" then stands in the list's place."""
    from . import fill
    if ev is None:
        return False
    still = any(k in STAFFING for k, _, _ in ctx.needs_of(ctx.by_id.get(ev["event_id"], ev)))
    # Undo only: a link to another page would leave this pop-up open behind it, to come back to.
    return fill.filled_block(ctx, ev, PAGE, heading=not still, links=False) and not still


def _ski_cover(ctx: ui.Context, need: dict, ev: dict) -> None:
    """Who could cover a lesson on the ski sheet: its three lists (views/ski_cover.panel), Assign beside each name
    opening the check under that name (views/fill.confirm_under), then the Assign form and the offer, to the same
    people."""
    eid = str(need["event_id"])
    can = ctx.can("assignments")
    form = f"cover-asg-{eid}"
    if can and _filled_here(ctx, ev):  # filled here: "Filled" and what was done, never the lists again
        _offer_section(ctx, need)
        return
    on_assign, under = _assign_under(ctx, ev, f"cover-{eid}") if can else (None, None)
    ski_cover.panel(ctx, ski_cover.spec_of(ctx, ev), ev, key=f"cover-{eid}", heading=False,
                    on_assign=on_assign, under=under,
                    me=ctx.view.staff_id, me_then=lambda: _hand(ctx, ev, need.get("kind") or "staff", "cover"))
    if can:
        from . import assign
        ui.section("Assign someone")
        assign.assign_form(ctx, eid, "staff", key=form)
    _offer_section(ctx, need)


@st.dialog("Offer to volunteers", width="large", on_dismiss=_close_cover)
def _volunteer_dialog(ctx: ui.Context, need: dict) -> None:
    _volunteer_body(ctx, need)


@st.dialog("Ask the volunteer team", width="large", on_dismiss=_close_cover)
def _ask_team_dialog(ctx: ui.Context, need: dict) -> None:
    """The same pop-up for a role whose volunteer offer waits for the volunteer team's yes (store.needs_sign_off):
    a program manager or Leadership asks the team, so its title says so."""
    _volunteer_body(ctx, need)


def _volunteer_body(ctx: ui.Context, need: dict) -> None:
    ctx = ui.fresh(ctx)  # after an offer saved here, the pop-up shows it
    start, end = pd.Timestamp(need["start"]), pd.Timestamp(need["end"])
    n = int(need.get("count") or 1)
    ui.subsection(ui.keep_together(f"{_need_title(ctx, need)} · {start:%a %b} {start.day}, "
                                   f"{rules.fmt_range(start, end)}"))
    if rstore.needs_sign_off(ctx.view.role, "volunteers"):  # the volunteer team decides what goes out (offer.py)
        # The pop-up's title and the button under it ask the team, and the ask says who decides (offer._ask_form):
        # this only counts the spots.
        st.caption(f"{ui.plural(n, 'spot')} open. HandsOn Connect stays the place volunteers sign up for everything "
                   "else.")
    else:
        st.caption(f"{ui.plural(n, 'more volunteer')} needed. Volunteers free then (nothing else on, no time off) "
                   "can be asked here; HandsOn Connect stays the place volunteers sign up for everything else.")
    _helpers_offer(ctx, need, n)
    _offer_section(ctx, need, footer=True)


def helpers_up(ctx: ui.Context, ev) -> list[str]:
    """The volunteers who said "I can help" on this booking's volunteer spots (callout.hand_up), still free then
    and not asked yet: ids, never shown."""
    from . import callout
    up = callout.hands(ctx.store, ev["event_id"])
    up = list(dict.fromkeys(up.loc[up["kind"] == "volunteers", "staff_id"])) if not up.empty else []
    if not up:
        return []
    free = set(offers.free_volunteers(ctx.snap.events, ctx.snap.staff, ev["start"], ev["end"], ctx.plans,
                                      skip=offers.decliners(ev, ctx.plans)))
    asked = set(offers.asked(ctx.plans, ev["event_id"], "volunteers"))
    return [s for s in up if s in free and s not in asked]


def _offer_helpers(ctx: ui.Context, event_id: str, ids: list[str], spots: int, words: str,
                   spot: tuple | None = None) -> None:
    """The volunteer team offers the spot to the volunteers who said they can help (its yes, store.sign_off): it's
    at the top of their Home, to pick up. `spot`: the row the button was on (the Volunteers tab's list), where the
    done line then shows."""
    from . import answer
    try:
        batch = ctx.store.sign_off(ctx.view.role, event_id, ids, kind="volunteers", spots=spots,
                                   summary=f"Offered {words} to {ui.plural(len(ids), 'volunteer')} who can help")
    except rstore.NotAllowed as e:
        answer.say(False, str(e), spot)
        return
    if batch:
        answer.say(True, f"Offered {words} to {ui.plural(len(ids), 'volunteer')} who said they can help. It's at "
                         "the top of their Home now; the first to confirm gets it.", spot)


def _helpers_offer(ctx: ui.Context, need: dict, n: int) -> None:
    """How many volunteers said they can help with this spot (counted, never named) and, for the volunteer team,
    one button to offer it to them. A role whose volunteer offer waits for the team (rstore.needs_sign_off) gets
    the count only: its one button, "Ask the volunteer team to offer it", is under it (offer.offer_form), and the
    team sees who can help when it decides."""
    ev = ctx.by_id.get(need["event_id"])
    if ev is None or not rstore.can_offer(ctx.view.role, "volunteers") or offers.is_draft(ev):
        return
    up = helpers_up(ctx, ev)
    if not up:
        return
    them = ("the volunteer who said they can help" if len(up) == 1
            else f"the {len(up)} volunteers who said they can help")
    st.markdown(f"<div class='rb-note'>{icons.icon('volunteer')}<span>"
                f"{html.escape(ui.plural(len(up), 'volunteer') + (' says' if len(up) == 1 else ' say'))} they can "
                "help, and nothing else is on for them then.</span></div>", unsafe_allow_html=True)
    if not ctx.can("sign_off"):
        return
    k = f"helpers-{ui.wkey(need['event_id'])}"
    words = f"{ev['title']}, {pd.Timestamp(ev['start']):%a %b} {pd.Timestamp(ev['start']).day}"
    st.button(f"Offer it to {them}", key=k, type="primary", icon=":material/campaign:", on_click=_offer_helpers,
              args=(ctx, str(ev["event_id"]), up, max(1, int(n or 1)), words))
    ui.name_button(k, f"Offer {words} to {them}")


def _offer_from_address(ctx: ui.Context) -> None:
    """?offer=<event id> (the "Offer this shift" link in an event's details) opens its offer pop-up once. The
    link is followed from Details, which may have been opened on this page: it closes, so only the offer is open."""
    want = st.query_params.get("offer")
    if not want:
        return
    del st.query_params["offer"]
    ev = ctx.by_id.get(want)
    kinds = [(k, n) for k, n in offers.offerable(ev) if rstore.can_offer(ctx.view.role, k)] if ev is not None else []
    if kinds:
        _cover({"event_id": ev["event_id"], "title": ev["title"], "start": ev["start"], "end": ev["end"],
                "program_code": offers.code_of(ev), "kind": kinds[0][0], "count": kinds[0][1]})


def _cover_from_address(ctx: ui.Context) -> None:
    """?cover=<booking key> (the ski Audit's link for a Salesforce ski booking that isn't on the ski sheet) opens
    Who could cover for that booking once, as ?offer= opens its pop-up: Details, if open, closes first."""
    want = st.query_params.get("cover")
    if not want:
        return
    del st.query_params["cover"]
    need = ski_cover.booking_need(ctx, want)
    if need is not None:
        _cover(need)


# ---------------------------------------------------------------------------
# Who's free: assign from the list
# ---------------------------------------------------------------------------
def _ask_assign(staff_id: str, start, end, choice: str) -> None:
    """An Assign button beside a name in Who's free: the Assign pop-up opens on that person."""
    ui._close_details()  # one pop-up at a time
    st.session_state.pop(ui.ASSIGN, None)
    st.session_state.pop("needs_cover", None)
    for k in [k for k in st.session_state if isinstance(k, str) and (k.startswith(ASG + "-") or k == PRESET)]:
        del st.session_state[k]  # an earlier pick in the pop-up would override this one
    st.session_state[ASK] = {"staff_id": staff_id, "start": start, "end": end, "choice": choice}


def _close_assign() -> None:
    st.session_state.pop(ASK, None)
    st.session_state.pop(PRESET, None)


def _preset(ctx: ui.Context, event_id: str, staff_id: str) -> None:
    """Open the pop-up's Assign form on the person picked, once per booking (after that the choice is the
    planner's)."""
    if st.session_state.get(PRESET) == (event_id, staff_id):
        return
    st.session_state[PRESET] = (event_id, staff_id)
    _open_form_on(ctx, ASG, event_id, staff_id)


NOTHING_THEN = "Nothing then needs anyone"  # Who's free > Assign, when what's booked then has everyone it needs


def _in_choice(found: pd.DataFrame, choice: str) -> pd.DataFrame:
    """Open needs in the program or department picked on Who's free (any program: all of them)."""
    if found.empty or not choice:
        return found
    if choice in C.PROGRAMS:
        return found[found["program_code"].fillna("").astype(str).str.split("/").apply(lambda codes: choice in codes)]
    return found[found["department"] == choice] if choice in C.DEPARTMENTS else found


def next_need(ctx: ui.Context, start, choice: str, skip=()) -> dict | None:
    """The next booking that day, from `start` on, in the program picked, that still needs an instructor or staff
    and can be offered (Who could cover opens on it from Open needs' ?offer=), or None."""
    start = pd.Timestamp(start)
    day = start.date()
    found = needs_mod.open_needs(ctx.fold_ski(ui.in_range(ctx.snap.events, day, day)), day, day,
                                 needs_for=ctx.needs_of)
    found = _in_choice(found[found["kind"].isin(STAFFING) & (found["start"] >= start)
                             & ~found["event_id"].isin(list(skip))], choice)
    for need in found.to_dict("records"):
        ev = ctx.by_id.get(need["event_id"])
        if ev is not None and any(k in STAFFING and rstore.can_offer(ctx.view.role, k) for k, _ in offers.offerable(ev)):
            return need
    return None


def _nothing_then(ctx: ui.Context, start, choice: str, skip) -> None:
    """Who's free > Assign when nothing booked then needs anyone: say so, and open the next need that day in the
    program (its Who could cover, through Open needs' ?offer=), so the click isn't a dead end."""
    st.markdown(f"<div class='rb-ok'>{OK} {html.escape(NOTHING_THEN)}: what's booked then has everyone it needs."
                "</div>", unsafe_allow_html=True)
    need = next_need(ctx, start, choice, skip)
    where = "" if choice in ("", needs_mod.ANY_PROGRAM) else f" in {needs_mod.program_label(choice)}"
    if need is None or ui.PAGES.get(PAGE) is None:
        st.caption(f"Nothing later that day{where} needs anyone either.")
        return
    at = pd.Timestamp(need["start"])
    st.page_link(ui.PAGES[PAGE], icon=":material/person_search:",
                 label=ui.keep_together(f"Next that day{where}: "
                                        f"{ui.title_words(ctx.by_id.get(need['event_id']) or need, ctx)} at "
                                        f"{rules.fmt_time(at)}, "
                                        f"{needs_mod.KINDS[need['kind']]['one']}. Who could cover it"),
                 query_params={"offer": str(need["event_id"]), "day": at.date().isoformat()})


def assign_title(ctx: ui.Context, staff_id: str) -> str:
    """Who's free > Assign's pop-up title, named by whom it assigns: 'Assign Pat E.' (first name and initial;
    'Assign someone' for an id Roundup doesn't know, never the id)."""
    return f"Assign {ui.name_or_someone(ctx, staff_id)}"


def _assign_dialog(ctx: ui.Context, asked: dict) -> None:
    """Who's free > Assign, as a pop-up titled by whom it assigns ("Assign Pat E.", assign_title): made when it is
    opened, since the title names the person (the pop-up's identity is its body, so its keys never change)."""
    st.dialog(assign_title(ctx, str(asked["staff_id"])), width="large", on_dismiss=_close_assign)(_assign_body)(
        ctx, asked)


def _assign_body(ctx: ui.Context, asked: dict) -> None:
    """Who's free > Assign: the Assign form on the person picked, for a booking then that still needs an instructor
    or staff (what's booked then with everyone it needs isn't offered); with none, NOTHING_THEN and the next need."""
    from . import assign
    ctx = ui.fresh(ctx)  # after a save here, the pop-up shows the schedule with it in
    sid = asked["staff_id"]
    name = ctx.staff_name(sid)
    start, end = pd.Timestamp(asked["start"]), pd.Timestamp(asked["end"])
    when = f"{start:%a %b} {start.day}, {rules.fmt_range(start, end)}"
    choice = asked.get("choice") or ""
    booked = needs_mod.bookings_at(ctx.fold_ski(ctx.snap.events), start, end, choice, needs_for=ctx.needs_of)
    # Never a booking they said they can't make: put back on it, they'd come straight off again.
    said_no = [e for e in booked["event_id"] if sid in offers.decliners(ctx.by_id.get(e, {"event_id": e}), ctx.plans)]
    needing = booked[booked["need"] != ""]
    targets = needing[~needing["event_id"].isin(said_no)]
    # The booking the form is on stays while the pop-up is open: just filled here, it needs no one now, and its
    # form says what the click did where the buttons were.
    preset = st.session_state.get(PRESET)
    kept = str(preset[0]) if preset and preset[1] == sid else ""
    if kept and kept not in set(targets["event_id"]) and kept in set(booked["event_id"]) and kept not in said_no:
        targets = pd.concat([booked[booked["event_id"] == kept], targets], ignore_index=True)
    if targets.empty:
        if booked.empty:
            st.info(f"Nothing is booked {when} any more, so there's nothing to assign {name} to.")
        elif not needing.empty:
            st.info(f"{name} said they can't make what still needs someone {when}, so there's nothing to assign "
                    "them to then.")
        else:
            _nothing_then(ctx, start, choice, set(booked["event_id"]))
        return
    labels = {r["event_id"]: " · ".join(x for x in (ui.title_words(ctx.by_id.get(r["event_id"]) or r, ctx),
                                                     rules.fmt_range(r["start"], r["end"]), r["need"]) if x)
              for r in targets.to_dict("records")}
    ids = list(labels)
    # Choices whose words wrap: a select box shows its pick in a box that never wraps, too narrow for a booking's
    # whole words in a pop-up on a phone.
    eid = ids[0] if len(ids) == 1 else st.radio(
        f"Assign {name} to", ids, format_func=labels.get, key=f"{ASG}-to",
        help=f"What's booked {when} in the program picked that still needs someone.")
    _preset(ctx, eid, sid)
    assign.assign_form(ctx, eid, "staff", key=ASG)


def person_html(p: dict, levels: dict | None = None, brief: bool = False) -> str:
    """One person's words: name and level, where they are (in words), role, hours this week, what's just before
    and after. HTML. Lines wrap where they read well (ui.soft_breaks: after a slash between names, never inside
    a time), so nothing runs off a phone's screen or splits a word. `brief` (a role that doesn't plan): the name
    and "Already at work" or "Free then" only, never a colleague's hours, level or other bookings. Someone on a
    ski lesson's Who could cover (views/ski_cover) also has their week's lessons ("1 equipment lesson · 4 lessons
    this week"), and "resort change" when taking it means one."""
    if brief:
        return (f"<div class='rb-todo'>{icons.icon('ok' if p['status'] == needs_mod.AT_WORK else 'time')}"
                f"<div class='rb-todo-text'><div class='rb-todo-title'>{ui.soft_breaks(html.escape(p['name']))}</div>"
                f"<div class='rb-todo-meta'><span class='rb-todo-when'>"
                f"{'Already at work' if p['status'] == needs_mod.AT_WORK else 'Free then'}</span></div></div></div>")
    from .. import fixes
    level = (levels or {}).get(p["staff_id"], "")
    head = " · ".join(x for x in (p["name"], level) if x)
    role = str(p["role"] or "").capitalize()
    role = f"{role}{ui.NBSP}· assists" if p.get("assists") in (True,) else role  # an intern on a lesson assists
    who = ", ".join(x for x in (role, str(p["department"] or "")) if x)
    dot = f"{ui.NBSP}· "  # each "·" stays with the words before it: no line of a row starts with one
    week_of = p.get("week_of")
    hours = (fixes.hours_words(p) if week_of is not None and not (isinstance(week_of, float) and pd.isna(week_of))
             else f"{p['hours_this_week']:g} h this week")  # the booking's week named, as the Assign pop-up says it
    facts = dot.join(x for x in (who, hours, p["usual"]) if x)
    around = dot.join(x for x in (f"Before: {p['before']}" if p["before"] else "",
                                  f"After: {p['after']}" if p["after"] else "") if x)
    marks = [w for w, on in ((BEST_FIT, p.get("best") in (True,)), ("Said they can take it", p.get("hand") in (True,)))
             if on]  # the first of fixes.rank_people's one order; a hand up (callout.hand_up)
    hand = ("<div class='rb-todo-meta'>" + dot.join(f"<span class='rb-todo-when'>{w}</span>" for w in marks)
            + "</div>" if marks else "")
    ski = (dot.join(x for x in (str(p.get("words") or ""), RESORT_CHANGE if p["list"] == "resort_change" else "")
                      if x) if p.get("list") in ski_cover.LIST_WORDS else "")
    return (f"<div class='rb-todo'>{icons.icon('ok' if p['status'] == needs_mod.AT_WORK else 'time')}"
            f"<div class='rb-todo-text'><div class='rb-todo-title'>{ui.soft_breaks(html.escape(head))}</div>{hand}"
            f"<div class='rb-todo-meta'><span class='rb-todo-when'>{html.escape(p['status'])}</span>{dot}"
            f"{ui.soft_breaks(html.escape(facts))}</div>"
            + (f"<div class='rb-todo-meta'>{html.escape(ui.keep_counts(ski))}</div>" if ski else "")
            + (f"<div class='rb-todo-meta'>{ui.soft_breaks(html.escape(around))}</div>" if around else "")
            + "</div></div>")


def _person_row(p: dict, key: str, levels: dict | None, on_assign, target: str, brief: bool = False,
                under=None, row_html=None) -> None:
    """One person (person_html, or `row_html(p)`: Who's free's own words), with Assign beside them when `on_assign`
    is given, and `under(staff_id)` drawn right under them (views/fill.confirm_under, when their Assign is open)."""
    text = row_html(p) if row_html is not None and not brief else person_html(p, levels, brief)
    if on_assign is None:
        st.markdown(text, unsafe_allow_html=True)
        return
    c1, c2 = st.columns([5, 1.25], vertical_alignment="center", gap="small")
    c1.markdown(text, unsafe_allow_html=True)
    k = ui.wkey(key, "assign", p["staff_id"])
    c2.button("Assign", key=k, icon=":material/person_add:", on_click=on_assign, args=(p["staff_id"],))
    ui.name_button(k, f"Assign {p['name']}" + (f" to {target}" if target else ""))
    if under is not None:
        under(str(p["staff_id"]))


def free_words(n: int, who: str, at_work: int) -> str:
    """The answer above Who's free: how many are free, and whom to ask first. "1 already at work. Ask them
    first", never "0 already at work. Ask them first"."""
    if at_work:
        first = f"{at_work} already at work. Ask them first: it adds no hours"
    elif n == 1:
        first = "they aren't at work already, so it would add hours"
    else:
        first = "none of them is at work already, so any of them would add hours"
    return f"{ui.plural(n, 'person', 'people')} {who} {'is' if n == 1 else 'are'} free then; {first}."


def _free_table(free: pd.DataFrame, key: str, code: str = "", can_assign: bool = False,
                levels: dict | None = None, on_assign=None, target: str = "", me: str = "", me_then=None,
                under=None, row_html=None) -> None:
    """Who's free, one row per person (people already at work first), in words that fit any screen. With
    `on_assign`, each row has an Assign button (it gets the person's staff_id). A role that doesn't assign sees
    names only (person_html's `brief`), and `me`, the person viewing, is told first when they're free then, with
    `me_then` drawn right under it (their "I can take this")."""
    who = needs_mod.who_words(code)
    if free.empty:
        st.markdown(f"<div class='rb-attn'>No one {html.escape(who)} is free then without breaking a staff rule "
                    "(hours, days off, or another booking).</div>", unsafe_allow_html=True)
        return
    if not can_assign and me and me in set(free["staff_id"]):
        st.markdown(f"<div class='rb-note'>{icons.icon('info')}<span>{html.escape(FREE_ME)}</span></div>",
                    unsafe_allow_html=True)
        if me_then is not None:
            me_then()
    at_work = int((free["status"] == needs_mod.AT_WORK).sum())
    n = len(free)
    head = (free_words(n, who, at_work) if can_assign
            else f"{ui.plural(n, 'person', 'people')} {who} {'is' if n == 1 else 'are'} free then.")
    st.caption(head + " Volunteers aren't listed: the volunteer team finds volunteer "
               "cover in HandsOn Connect. "
               + (("Assign beside a name shows their day and what putting them on it breaks, right under them: "
                   if under is not None else "Assign beside a name opens the Assign form on them: ")
                  + "Assign and publish puts them on everyone's Home and the TV board at once, or save it as a draft "
                    "to publish later. Neither changes Outlook or Salesforce."
                  if on_assign else "" if can_assign else "Program managers and Leadership can assign someone in "
                                                          "Roundup; Outlook and Salesforce change only in those "
                                                          "systems."))
    rows = free.to_dict("records")
    for p in rows[:FREE_SHOWN]:
        _person_row(p, key, levels, on_assign, target, brief=not can_assign, under=under, row_html=row_html)
    if len(rows) > FREE_SHOWN:
        with st.expander(ui.plural(len(rows) - FREE_SHOWN, "more person", "more people")):
            for p in rows[FREE_SHOWN:]:
                _person_row(p, key, levels, on_assign, target, brief=not can_assign, under=under, row_html=row_html)


def _span(first: date, last: date) -> str:
    """'Wed Dec 16' or 'Wed Dec 16 to Sun Dec 20'."""
    one = f"{first:%a %b} {first.day}"
    return one if first == last else f"{one} to {last:%a %b} {last.day}"


def _stops_line(ctx: ui.Context, keys: tuple[str, ...], last: date) -> None:
    """One plain line when the days shown reach past where one of these sources' data stops, in the words
    Program schedules uses (data.where_data_stops)."""
    line = data.where_data_stops(ctx.snap, keys, last)
    if line:
        st.markdown(f"<div class='rb-note'>{icons.icon('info')}<span>{html.escape(line)}</span></div>",
                    unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# What needs people: the title's range, one chip row, How soon, and each need with its best fit
# ---------------------------------------------------------------------------
def span_of() -> str:
    """The range What needs people shows (its "Show" control), Next 14 days until another is picked."""
    span = st.session_state.get("needs_span")
    return span if span in needs_mod.RANGES else "Next 14 days"


def range_words(span: str, day: date, today: date) -> str:
    """The title's range: 'today', 'this week', 'next week', 'next 14 days'; from a day other than today, its dates
    ('Wed Dec 30', 'Wed Dec 30 to Sun Jan 3'), so the title never says 'today' or 'this week' of another day."""
    if day == today:
        return "today" if span == "The day" else SPAN_WORDS.get(span, SPAN_WORDS["Next 14 days"])
    first, last = needs_mod.range_days(span, day)
    return _span(first, last)


def title_words(span: str, day: date, today: date, picked: int = 0) -> str:
    """'Open needs · next 14 days'; with bookings sent from To do, 'Open needs · 3 from To do'. A date never splits
    across two lines ('Wed Dec 30 to Tue Jan 12' wraps only around its 'to': ui.keep_together)."""
    if picked:
        return ui.keep_together(f"Open needs · {picked} from To do")
    return ui.keep_together(f"Open needs · {range_words(span, day, today)}")


def from_todo() -> list[str]:
    """The bookings To do sent here (?ids=), in its order; [] without them."""
    return [i for i in dict.fromkeys(str(st.query_params.get(FROM_TODO) or "").split(",")) if i]


def _show_all() -> None:
    """"Show all" beside the bookings from To do: the list follows its own range and program again."""
    if FROM_TODO in st.query_params:
        del st.query_params[FROM_TODO]


def filters_words(ctx: ui.Context) -> str:
    """A phone's folded filters, saying what they're set to: 'Next 14 days · Recreation'."""
    pick = st.session_state.get("needs_dept")
    mine = [d for d in ctx.view.programs if d in C.DEPARTMENTS]
    if pick in (None, ui.MY_PROGRAMS):
        where = ui.programs_phrase(mine) if mine else "All programs"
    else:
        where = str(pick)
    return f"{span_of()} · {where}"


def chip_label(kind: str, n: int) -> str:
    """'✕ 2 need an instructor', '! 1 needs staff', '! 3 need volunteers' (the mark keeps its number)."""
    mark = readiness.ICONS[readiness.NO_INSTRUCTOR] if kind == "instructor" else readiness.ICONS[readiness.NEEDS]
    k = needs_mod.KINDS[kind]
    return f"{mark}{ui.NBSP}{n} {k['one'] if n == 1 else k['many']}"


def _chips(found: pd.DataFrame) -> pd.DataFrame:
    """One row of chips: 'This range:', then a pill per kind with something to show, in KINDS' order, each counting
    bookings; picking pills lists only those kinds (nothing picked lists everything). A kind with nothing is quiet
    words after them ('! 0 need a horse'), never hidden and never pickable. Returns the needs to list."""
    from . import chips
    counts = needs_mod.counts(found)
    kinds = [k for k in needs_mod.KINDS if counts[k]]
    zeros = [k for k in needs_mod.KINDS if not counts[k]]
    pick = f"{CHIPS}_pick"
    st.session_state[pick] = [k for k in (st.session_state.get(pick) or []) if k in kinds]  # only chips on screen
    phone = ui.is_phone()
    with st.container(key="needs_chips"):
        with st.container(horizontal=True, vertical_alignment="center", gap="small", key=f"{CHIPS}_row"):
            if not phone:  # a phone's title says the range; its chips start the line
                st.markdown("<p class='rb-chips-head'>This range:</p>", unsafe_allow_html=True, width="content")
            st.pills("Show only these kinds of need", kinds, selection_mode="multi", key=pick,
                     label_visibility="collapsed", format_func=lambda k: chip_label(k, counts[k]))
            if zeros and phone:  # one quiet line of words, never a chip
                quiet = "\xa0· ".join(chip_label(k, 0) for k in zeros)  # a "·" never starts a line
                st.markdown(f"<p class='rb-chips-zero rb-muted'>{html.escape(quiet)}</p>", unsafe_allow_html=True)
            elif zeros:
                st.markdown("<p class='rb-chips-zero'>" + "".join(
                    f"<span class='rb-chip-zero'>{html.escape(chip_label(k, 0))}</span>" for k in zeros) + "</p>",
                    unsafe_allow_html=True, width="content")
    st.html(chips.css(CHIPS, [CHIP_LOOK[k] for k in kinds], phone=phone))
    picked = st.session_state.get(pick) or []
    return found[found["kind"].isin(picked)] if picked and not found.empty else found


def soon_counts(found: pd.DataFrame, now) -> dict:
    """The How soon line's counts: one per need listed, on the volunteer team's scale (seats.SOON), Utah's clock."""
    from .. import seats
    return seats.how_soon(list(found["start"]) if not found.empty else [], now)


def _how_soon(found: pd.DataFrame, now) -> None:
    from .. import seats
    # Each part kept whole ("In 2 to 7 days 0", its count with it) and its "·" kept with the part before, so a
    # line never starts with "·" nor ends "In 2 to 7" with "days 0" under it.
    words = "\xa0· ".join(w.replace(" ", "\xa0")
                          for w in seats.how_soon_words(soon_counts(found, now)).split(" · "))
    st.markdown(f"<p class='rb-needs-soon'><b>How soon:</b> {html.escape(words)}</p>", unsafe_allow_html=True)


def days_with_gaps(found: pd.DataFrame) -> list[tuple[date, int]]:
    """(day, bookings that still need someone that day) for each day of the needs listed that has any, soonest first:
    the line of days above the list counts the same needs the list shows (each booking once, on its first day)."""
    if found is None or found.empty:
        return []
    days = pd.to_datetime(found["start"]).dt.date
    counted = found.assign(_d=days).groupby("_d")["event_id"].nunique()
    return [(d, int(n)) for d, n in counted.sort_index().items() if n]


def day_button_words(d: date, n: int) -> str:
    """'Thu 24 · 3': a day of the line of days ahead and how many bookings need someone then (kept whole)."""
    return ui.keep_together(f"{d:%a} {d.day} · {n}")


def _go_day(d: date) -> None:
    """A day of the line of days ahead (a callback): The day, that day."""
    ui.set_day(d)
    st.session_state["needs_span"] = "The day"


def _days_ahead(found: pd.DataFrame) -> None:
    """One line of the days with gaps in the range (days_with_gaps), each a button that opens The day on it. Left out
    on a phone, where the first need stays on the first screen (the folded filters pick the day there)."""
    days = days_with_gaps(found)
    if len(days) < 2 or ui.is_phone():
        return
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key="needs_days_ahead"):
        st.markdown("<p class='rb-chips-head'>Days with gaps:</p>", unsafe_allow_html=True, width="content")
        for d, n in days:
            k = f"needs_day_{d.isoformat()}"
            st.button(day_button_words(d, n), key=k, type="tertiary", on_click=_go_day, args=(d,))
            ui.name_button(k, f"{d:%A, %B} {d.day}: {ui.plural(n, 'booking')} that need someone. Show that day")


def draft_only_needs(ctx: ui.Context, events: pd.DataFrame, found: pd.DataFrame, now=None) -> pd.DataFrame:
    """Lessons whose only instructor is in a draft, for a role that publishes: they still need an instructor until the
    draft is published (Home counts them so, '(1 with a draft)', counts.draft_only), so they're listed too, as needing
    an instructor; none that has ended by `now`. Rows shaped as needs.open_needs'."""
    from .. import counts as counts_mod
    if not ctx.can("publish") or events is None or events.empty:
        return found
    have = set(found["event_id"]) if not found.empty else set()
    rows = []
    for ev in rules.active(events).to_dict("records"):
        if ev["event_id"] in have or not counts_mod.draft_only(ev, volunteer_ids=ctx.volunteer_ids):
            continue
        if now is not None and pd.Timestamp(ev["end"]) <= pd.Timestamp(now):
            continue
        rows.append({"event_id": ev["event_id"], "date": ev["start"].date(), "start": ev["start"], "end": ev["end"],
                     "kind": "instructor", "count": 1, "title": ev["title"], "department": ev["department"],
                     "calendar": ev.get("calendar", ""), "detail": DRAFT_ONLY,
                     "program_code": ev.get("program_code", "")})
    if not rows:
        return found
    both = pd.concat([found, pd.DataFrame(rows, columns=needs_mod.COLUMNS)], ignore_index=True) if not found.empty \
        else pd.DataFrame(rows, columns=needs_mod.COLUMNS)
    order = {k: i for i, k in enumerate(needs_mod.KINDS)}
    return (both.assign(_k=both["kind"].map(order)).sort_values(["start", "_k", "title"], kind="stable")
            .drop(columns="_k").reset_index(drop=True))


DRAFT_ONLY = "Only a draft has an instructor on it: publish it to fill it"


def mark_words(need: dict) -> str:
    """'No instructor', 'Needs 1 more staff', 'Needs a horse', 'Needs 2 horses', 'Needs volunteers'."""
    n = int(need.get("count") or 1)
    return {"instructor": "No instructor", "staff": f"Needs {n} more staff",
            "horse": "Needs a horse" if n == 1 else f"Needs {n} horses",
            "volunteers": "Needs volunteers"}.get(need["kind"], "Needs people")


def why_words(ctx: ui.Context, need: dict, ev) -> str:
    """Why it needs someone, never a reason: 'Indy T. can't make it', else what the source says ('Nobody is on it
    yet' for a booking with nobody on it)."""
    left = [s for s in planning.declined_by(ev) if s not in ctx.volunteer_ids] if ev is not None else []
    if left and need["kind"] in STAFFING:
        who = ui.name_or_someone(ctx, left[0])
        return f"{who[:1].upper() + who[1:]} can't make it"
    detail = str(need.get("detail") or "").strip().rstrip(".")  # a line of words, each ending as the next starts
    if detail.startswith(("In the red", "No instructor on the ski sheet", "Booked, with no instructor")):
        return "Nobody is on it yet"
    return detail


def best_fit(ctx: ui.Context, ev: dict, kind: str, ski=None) -> dict:
    """The best fit for a booking that needs an instructor or staff: the first of fixes.rank_people's one order (as
    Details' best fit, Who could cover and the Assign pop-up rank them; a ski sheet lesson only people checked off for
    it), in the place of someone on it on time off then (fill.needs_here). Worked out once for each picture of the
    plans and kept in the session. {"person": the person or None, "replaces", "why"}."""
    from .. import fixes
    from . import fill
    stamp = (ctx.plans_key or str(ctx.version), str(getattr(ctx.snap, "refreshed_at", "")), id(ctx.snap.events))
    kept = st.session_state.get(FIT_KEPT)
    if not kept or kept.get("stamp") != stamp:
        kept = {"stamp": stamp}
        st.session_state[FIT_KEPT] = kept
    k = (str(ev["event_id"]), kind)
    if k in kept:
        return kept[k]
    need = next((n for n in fill.needs_here(ctx, ev) if n["kind"] in STAFFING), None)
    instead = str(need["replaces"]) if need is not None and need["replaces"] else ""
    try:
        found = fixes.rank_people(dict(ev), ctx.snap.events, ctx.snap.staff, ctx.plans, need=kind,
                                  mine=ctx.view.programs, instead_of=instead, ski=ski)
    except Exception:  # noqa: BLE001 - a booking Roundup can't judge: Other choices still opens the pop-up
        found = []
    kept[k] = {"person": found[0] if found else None, "replaces": instead, "why": (need or {}).get("why", "")}
    return kept[k]


def fit_html(ctx: ui.Context, person: dict, ev: dict, brief: bool = False) -> str:
    """The best fit as Home's Fix first says it (home_rail): 'Best fit: Wren G. · Instructor · Level 3 · Already at
    work', their week as an hours bar, then why, less what the line already says (`brief`, a phone: the first line
    only; Find someone opens their week and why). HTML."""
    from .. import fixes
    from . import home_rail, team_day
    if brief:
        return (f"<div class='rb-need-fit'><span class='rb-need-best'>"
                f"{home_rail._words(home_rail.fit_words(ctx, person, ev))}</span></div>")
    if "limit" not in person:
        person = {**person, "limit": limit_of(ctx, person["staff_id"])}
    hours, limit = home_rail.hours_of(ctx, person)
    reason = home_rail.why_words(ctx, person, limit, ev)
    return ("<div class='rb-need-fit'>"
            f"<span class='rb-need-best'>{home_rail._words(home_rail.fit_words(ctx, person, ev))}</span>"
            f"<span>{team_day.hours_html(hours, limit, fixes._week_words(person))}</span>"
            + (f"<span class='rb-need-fit-why'>{html.escape(reason[:1].upper() + reason[1:])}</span>" if reason else "")
            + "</div>")


def _seats(ctx: ui.Context, ev, n: int) -> str:
    """A volunteer spot's seats as the volunteer team's board draws them (team_home.seats_html: a square a seat, navy
    when someone is on it), then 'volunteers': counted, never named."""
    from .. import seats
    from . import team_home
    have = seats._have(ev, ctx.roster) if ev is not None else 0
    drawn, end = team_home.seats_html(have, have + max(1, n)), "</span></div>"
    noun = "volunteer" if have + max(1, n) == 1 else "volunteers"
    return drawn[:-len(end)] + f" {noun}{end}" if drawn.endswith(end) else drawn


def row_html(ctx: ui.Context, need: dict, ev, *, when: str, pin: int | None = None, fit: dict | None = None) -> str:
    """One need's card: its mark and words, the booking (a button that opens Details), its time and calendar, why,
    then a volunteer spot's seats or the best fit. HTML."""
    look = ROW_LOOK.get(need["kind"], "needs")
    mark = readiness.ICONS[readiness.NO_INSTRUCTOR] if need["kind"] == "instructor" else readiness.ICONS[readiness.NEEDS]
    title = readiness.named_title(ev) if ev is not None else str(need["title"])
    chip = ui.cal_chip(ev["cal"]) if ev is not None and ev.get("cal") else ""
    waiting = offers.asked(ctx.plans, need["event_id"], need["kind"])
    why = " · ".join(x for x in (why_words(ctx, need, ev),
                                 f"Offered to {ui.plural(len(waiting), 'person', 'people')}, waiting" if waiting else "")
                     if x)
    head = ((f"<span class='rb-need-n' aria-label='Number {pin}'>{pin}</span>" if pin else "")
            + f"<span class='rb-st rb-st-{look}'><span aria-hidden='true'>{mark}</span>{ui.NBSP}"
              f"{html.escape(mark_words(need))}</span>"
            + f"<button type='button' class='rb-pl'{ui.open_attr([need['event_id']], str(need['title']))}>"
              f"{ui.soft_breaks(html.escape(title))}</button>"
            + f"<span class='rb-need-when'>{html.escape(when)}</span>{chip}")
    body = f"<span class='rb-need-why'>{html.escape(why)}</span>" if why else ""
    if need["kind"] == "volunteers":
        body += _seats(ctx, ev, int(need.get("count") or 1))
    elif fit is not None:
        body += (fit_html(ctx, fit["person"], ev, brief=ui.is_phone()) if fit.get("person") is not None
                 else f"<div class='rb-need-fit'><span class='rb-need-fit-why'>{html.escape(NOBODY_FREE)}</span></div>")
    return f"<div class='rb-need rb-need-{look}'><div class='rb-need-head'>{head}</div>{body}</div>"


def _need_row(ctx: ui.Context, need: dict, i: int, *, when: str = "", pin: int | None = None, ski=None) -> None:
    """One need: its card (row_html), then what to do about it. A role that assigns gets the best fit with Assign
    (Fill this booking with that person picked) and Other choices (the same pop-up, nobody picked); on a phone one
    full-width Find someone. A volunteer spot: the offer (Ask the volunteer team for a program manager or Leadership).
    A horse: Assign. A role that doesn't assign: Who could cover, names only."""
    start, end = pd.Timestamp(need["start"]), pd.Timestamp(need["end"])
    if not when:
        when = "all day" if (end - start) >= pd.Timedelta(hours=14) else rules.fmt_range(start, end)
    ev = ctx.event(need["event_id"])
    kind = need["kind"]
    can = ctx.can("assignments")
    phone = ui.is_phone()
    draft = str(need.get("detail") or "") == DRAFT_ONLY
    fit = (best_fit(ctx, ev, kind, ski=ski if ev.get("source") == "ski_schedule" else None)
           if can and ev is not None and kind in STAFFING and not draft else None)
    eid = need["event_id"]
    with st.container(key=f"rb_need_{ui.wkey(eid, kind, i)}"):
        st.markdown(row_html(ctx, need, ev, when=when, pin=pin, fit=fit), unsafe_allow_html=True)
        title = str(need["title"])
        width = "stretch" if phone else "content"
        with st.container(horizontal=True, gap="small", vertical_alignment="center",
                          key=f"rb_need_acts_{ui.wkey(eid, kind, i)}"):
            left = [s for s in planning.declined_by(ev) if s not in ctx.volunteer_ids] if ev is not None else []
            if draft and ui.PAGES.get("assign") is not None:
                st.page_link(ui.PAGES["assign"], label="Review the draft on Assignments", icon=":material/edit_note:",
                             query_params={"tab": "drafts"})
            elif fit is not None:
                person = fit.get("person")
                from . import fill
                if person is not None and not phone:
                    k = ui.wkey("need-a", eid, kind, i)
                    st.button("Assign", key=k, type="primary", icon=":material/person_add:", on_click=fill.open_fill,
                              args=(eid, "staff", fit["replaces"], fit["why"]),
                              kwargs={"page": PAGE, "pick": str(person["staff_id"]), "back": ""})
                    ui.name_button(k, f"Assign {ui.name_or_someone(ctx, person['staff_id'])} to {title}")
                    k = ui.wkey("need-x", eid, kind, i)
                    st.button("Other choices", key=k, type="tertiary", icon=":material/more_horiz:",
                              on_click=fill.open_fill, args=(eid, "staff", fit["replaces"], fit["why"]),
                              kwargs={"page": PAGE, "back": ""})
                    ui.name_button(k, f"Other choices: {title}")
                else:  # a phone, or nobody free for all of it: one button, the pop-up's own list
                    k = ui.wkey("need-f", eid, kind, i)
                    st.button("Find someone", key=k, type="primary" if person is not None else "secondary",
                              icon=":material/person_search:", on_click=fill.open_fill, width=width,
                              args=(eid, "staff", fit["replaces"], fit["why"]),
                              kwargs={"page": PAGE, "pick": str(person["staff_id"]) if person is not None else "",
                                      "back": ""})
                    ui.name_button(k, f"Find someone: {title}")
            elif kind in STAFFING:
                k = ui.wkey("need-c", eid, i)
                st.button("Who could cover", key=k, type="tertiary", icon=":material/person_search:", on_click=_cover,
                          args=({k2: need[k2] for k2 in NEED_KEYS},), width=width)
                ui.name_button(k, f"Who could cover: {title}")
            elif kind == "horse" and can and ev is not None:
                from . import assign
                k = ui.wkey("need-h", eid, i)
                st.button("Assign", key=k, type="tertiary", icon=":material/pets:", on_click=assign._open_assign,
                          args=(eid, "horse"), kwargs={"page": PAGE}, width=width)
                ui.name_button(k, f"Assign a horse: {title}")
            elif kind == "volunteers" and rstore.can_offer(ctx.view.role, "volunteers"):
                k = ui.wkey("need-o", eid, i)
                # A program manager or Leadership asks the volunteer team, whose yes sends a spot out (views/offer.py).
                ask = rstore.needs_sign_off(ctx.view.role, "volunteers")
                st.button("Ask the volunteer team" if ask else "Offer this shift", key=k, type="tertiary",
                          icon=":material/campaign:", on_click=_cover, args=({k2: need[k2] for k2 in NEED_KEYS},),
                          width=width)
                ui.name_button(k, f"{rstore.ASK_TEAM if ask else 'Offer this shift to volunteers'}: {title}")
            if left and kind in STAFFING and can and ui.PAGES.get("callout") is not None:
                # Someone called out: every shift of theirs from that day, to mark them out of and cover (callout.py).
                who = ui.name_or_someone(ctx, left[0])
                st.page_link(ui.PAGES["callout"], label=f"{who[:1].upper() + who[1:]}'s other shifts",
                             icon=":material/person_off:",
                             query_params={"person": left[0], "day": start.date().isoformat()})


def _unfold(program: str) -> None:
    st.session_state.setdefault(UNFOLD, []).append(program)


def lead_order(found: pd.DataFrame) -> list[tuple[str, pd.DataFrame]]:
    """Leadership's programs, worst first: most bookings with no instructor, then most needs, then by name."""
    out = []
    for dept, grp in found.groupby("department", sort=False):
        teach = int(grp.loc[grp["kind"] == "instructor", "event_id"].nunique())
        out.append((teach, len(grp), str(dept or "Other"), grp))
    out.sort(key=lambda x: (-x[0], -x[1], x[2]))
    return [(name, grp) for _, _, name, grp in out]


def lead_words(program: str, grp: pd.DataFrame) -> str:
    """A program's line, as Whole center on Home says it (center.fold_words): 'Ski & Snowboard · 24 need an
    instructor · 3 need people' ('· Show' is its button's when it folds)."""
    teach = int(grp.loc[grp["kind"] == "instructor", "event_id"].nunique())
    people_ = int(grp.loc[grp["kind"] != "instructor", "event_id"].nunique())
    parts = [f"{teach} {'needs' if teach == 1 else 'need'} an instructor" if teach else "",
             f"{people_} {'needs' if people_ == 1 else 'need'} people" if people_ else ""]
    return " · ".join([program, *[p for p in parts if p]])


def _rows_by_day(ctx: ui.Context, found: pd.DataFrame, today: date, pins: dict, ski) -> None:
    """The needs under each day's heading, soonest first (the time in each row)."""
    for d, grp in found.groupby("date", sort=True):
        n = grp["event_id"].nunique()
        is_today = " rb-is-today" if d == today else ""
        # A date, its "·" and its count never split: never "January 7 · 1" with "booking" under it (as Who could
        # cover's headings, ski_cover).
        head = ui.keep_together(f"{d:%A, %B} {d.day}" + (" · today" if d == today else ""))
        count = ui.plural(n, 'booking').replace(' ', ui.NBSP)
        st.markdown(f"<div class='rb-agenda-day{is_today}'>{html.escape(head)}{ui.NBSP}"
                    f"<span class='rb-muted'>· {count}</span></div>", unsafe_allow_html=True)
        for i, need in enumerate(grp.to_dict("records")):
            _need_row(ctx, need, i, pin=pins.get(str(need["event_id"])), ski=ski)


def _lead_when(need: dict) -> str:
    """A need's day and time in Leadership's list, which mixes days: 'Wed Dec 16, 9:00 AM–10:15 AM', '..., all day'."""
    s = pd.Timestamp(need["start"])
    return f"{s:%a %b} {s.day}, " + ("all day" if (pd.Timestamp(need["end"]) - s) >= pd.Timedelta(hours=14)
                                     else rules.fmt_range(s, need["end"]))


def phone_more_words(order: list[tuple[str, pd.DataFrame]]) -> str:
    """The one line under a phone's first need (Leadership): 'Show 4 more programs', 'Show 23 more needs in Ski &
    Snowboard and 4 more programs', 'Show 2 more needs in Recreation'; '' when the first need is the only one."""
    if not order:
        return ""
    program, grp = order[0]
    rest, others = len(grp) - 1, len(order) - 1
    progs = f"{others} more {'program' if others == 1 else 'programs'}"
    mine = f"{rest} more {'need' if rest == 1 else 'needs'} in {program}"
    if rest and others:
        return f"Show {mine} and {progs}"
    return f"Show {mine}" if rest else (f"Show {progs}" if others else "")


def _phone_all(program: str) -> None:
    st.session_state[PHONE_ALL] = True
    st.session_state.setdefault(UNFOLD, []).append(program)  # the first program stays open where its need was


def _rows_by_program(ctx: ui.Context, found: pd.DataFrame, ski, pins: dict | None = None) -> None:
    """Leadership: the programs worst first, each under its line; a program with more than LEAD_FOLD needs folds to
    its line and a quiet Show, as Whole center's next 14 days does. On a phone the worst program's first need comes
    first, then one line, "Show 23 more needs in Ski & Snowboard and 4 more programs" (fold lines would push the first
    need off the first screen)."""
    order = lead_order(found)
    if order and ui.is_phone() and not st.session_state.get(PHONE_ALL):
        program, grp = order[0]
        st.markdown(f"<p class='rb-lead-head'>{html.escape(lead_words(program, grp))}</p>", unsafe_allow_html=True)
        need = grp.sort_values("start", kind="stable").to_dict("records")[0]
        _need_row(ctx, need, 0, when=_lead_when(need), pin=(pins or {}).get(str(need["event_id"])), ski=ski)
        words = phone_more_words(order)
        if words:
            st.button(words, key="needs-lead-phone-more", type="tertiary", icon=":material/expand_more:",
                      on_click=_phone_all, args=(program,))
        return
    shown = set(st.session_state.get(UNFOLD) or ())
    for program, grp in order:
        words = lead_words(program, grp)
        if len(grp) > LEAD_FOLD and program not in shown:
            k = f"needs-lead-show-{ui.wkey(program)}"
            st.button(f"{words} · Show", key=k, type="tertiary", icon=":material/expand_more:", on_click=_unfold,
                      args=(program,))
            ui.name_button(k, f"Show {words}")
            continue
        st.markdown(f"<p class='rb-lead-head'>{html.escape(words)}</p>", unsafe_allow_html=True)
        for i, need in enumerate(grp.sort_values("start", kind="stable").to_dict("records")):
            _need_row(ctx, need, i, when=_lead_when(need), pin=(pins or {}).get(str(need["event_id"])), ski=ski)


def day_pins(ctx: ui.Context, found: pd.DataFrame, by_program: bool = False) -> dict:
    """The day's numbers {event id: number}, in the order the list draws its cards (by program for Leadership,
    lead_order): each card's number is a pin on its bar in the staff lanes under the list (_team_days). Only for a role
    that plans."""
    if not ui.plans_here(ctx) or found.empty:
        return {}
    ordered = (pd.concat([g.sort_values("start", kind="stable") for _, g in lead_order(found)]) if by_program
               else found)
    return {str(e): i for i, e in enumerate(dict.fromkeys(ordered["event_id"].astype(str)), start=1)}


def _team_days(ctx: ui.Context, day: date, found: pd.DataFrame, shown: list[str] | None, pins: dict) -> None:
    """The day, under its needs (the fix first): each program's staff lanes (views/team_day.draw as Home's Team day
    draws them, whose Open row holds the day's needs), so the gap sits beside the people who could fill it; the list's
    numbers are pins on its bars. At most TEAM_DAYS programs: My programs, or the ones with needs that day. Only for a
    role that plans."""
    from . import manager_home, team_day
    if not pins:
        return
    programs = [p for p in (shown or list(dict.fromkeys(found["department"]))) if p in C.DEPARTMENTS][:TEAM_DAYS]
    for program in programs:
        events = manager_home.scoped(ctx, program)
        day_live = rules.active(ctx.fold_ski(ui.on_day(events, day)))
        lessons = manager_home.no_instructor(ctx, day_live)
        others = manager_home.open_needs(ctx, day, day_live)
        if not lessons and not others:
            continue
        have = manager_home.program_volunteers(ctx, day, program)
        ui.subsection(f"{program} team, {day:%a %b} {day.day}")
        team_day.draw(ctx, day, program=program, people=manager_home.team_people(ctx, day, program, day_live),
                      volunteers=have, lessons=lessons, off=manager_home.off_count(ctx, day, program, events),
                      pins=pins, key=f"needs-{ui.wkey(program)}", needs=others,
                      seats=manager_home.program_seats(ctx, day, program, have))


def _needs_tab(ctx: ui.Context, day: date, focus: dict | None = None) -> None:
    from ..todo import now_for
    picked = from_todo()
    phone = ui.is_phone()
    # A phone folds the day, the range and the program under one line, so the first need is on the first screen.
    box = (st.expander(filters_words(ctx), icon=":material/tune:", key="needs_filters_x") if phone
           else st.container(horizontal=True, gap="small", vertical_alignment="bottom", key="needs_filters"))
    with box:
        if phone:
            st.date_input("Day", value=None, key="needs_pick", on_change=_picked, format="MM/DD/YYYY")
        # Next 14 days, as on the Volunteers tab: "This week" would be the day alone on a Sunday.
        span = st.segmented_control("Show", list(needs_mod.RANGES), default="Next 14 days", key="needs_span",
                                    help=RANGE_HELP, required=True, disabled=bool(picked)) or "Next 14 days"
        shown = ui.program_choice(ctx, "needs_dept", help="Staff looking for somewhere to help can see every program.",
                                  width="stretch" if phone else round(360 * ui.text_scale()), disabled=bool(picked))
    st.html(f"<style>{CSS}{_hours_css()}</style>")
    today = ui.today(ctx)
    first, last = needs_mod.range_days(span, day)
    now = now_for(ctx.snap.mode, today)  # a booking that has ended needs nobody any more (as Fix first says)
    if picked:  # To do's "Find an instructor for 3 lessons": those 3, whatever the range and program, until Show all
        events = ctx.fold_ski(ctx.snap.events[ctx.snap.events["event_id"].isin(picked)])
        found = needs_mod.open_needs(events, needs_for=ctx.needs_of, now=now)
        found = draft_only_needs(ctx, events, found, now=now)
        n = int(found["event_id"].nunique()) if not found.empty else 0
        with st.container(horizontal=True, gap="small", vertical_alignment="center", key="needs_from_todo"):
            words = f"The {n} from To do" if n else "Nothing from To do needs anyone now"
            st.markdown(f"<div class='rb-note'>{icons.icon('needs')}<span>{html.escape(words)}</span></div>",
                        unsafe_allow_html=True)
            st.button("Show all", key=SHOW_ALL, type="tertiary", icon=":material/close:", on_click=_show_all,
                      help="List every open need in the range and program picked again.")
    else:
        if not phone:  # a phone's title and folded filters say it
            st.caption(f"{span}: {_span(first, last)}.")
        with st.spinner(NEEDS_WAIT):  # drawn only past half a second: a quick answer never flashes it
            events = ctx.fold_ski(ui.in_range(ctx.snap.events, first, last))
            if shown is not None:
                events = events[events["department"].isin(shown)]
            found = needs_mod.open_needs(events, first, last, needs_for=ctx.needs_of, now=now)  # a hidden twin's too
            found = draft_only_needs(ctx, events, found, now=now)
    found = _chips(found)
    filtered = bool(st.session_state.get(f"{CHIPS}_pick"))
    _how_soon(found, now)
    if not picked and span != "The day":
        _days_ahead(found)
    if not picked:
        _stops_line(ctx, needs_mod.sources_for(needs_mod.NEEDS_SOURCES, shown), last)
    if found.empty:
        # With a pop-up open for one booking (named above the tabs), "nothing needs anyone" would be untrue; with
        # programs or kinds of need left out, so would "every program has its instructor".
        words = needs_mod.nothing_open(behind=bool(focus), filtered=shown is not None or filtered)
        st.markdown(f"<div class='rb-ok'>{OK} {html.escape(words)}</div>", unsafe_allow_html=True)
        return
    from .. import skicover
    on_sheet = any(str((ctx.by_id.get(e) or {}).get("source")) == "ski_schedule" for e in found["event_id"])
    ski = skicover.inputs(ctx.snap) if on_sheet and ctx.can("assignments") else None  # who is checked off for it
    by_program = ctx.view.role == "Leadership" and found["department"].nunique() > 1
    pins = day_pins(ctx, found, by_program) if span == "The day" and not picked else {}
    if by_program:
        _rows_by_program(ctx, found, ski, pins)
    else:
        _rows_by_day(ctx, found, today, pins, ski)
    _team_days(ctx, day, found, shown, pins)  # under the needs, so each card's fix is on the first screen


def _hours_css() -> str:
    from . import team_day, team_home
    return team_day.HOURS_CSS + team_home.CSS


def _default_time(ctx: ui.Context, day: date, blocks: list[dict]) -> time:
    """Today, the first program block still to start (Utah's clock, in sample mode too: todo.now_for); another
    day, the first block."""
    if day == ui.today(ctx):
        from ..todo import now_for
        now = now_for(ctx.snap.mode, day)
        for b in blocks:
            if b["kind"] == "program" and b["start"] >= now.time():
                return b["start"]
    return blocks[0]["start"]


def free_state(p: dict) -> str:
    """A person's state word on Who's free: 'Already at work', 'Free the whole block', or 'Outside usual hours'
    (listed last)."""
    if p.get("status") == needs_mod.AT_WORK:
        return FREE_STATE[0]
    return FREE_STATE[2] if p.get("usual") == needs_mod.USUAL_NO else FREE_STATE[1]


def in_state_order(free: pd.DataFrame) -> pd.DataFrame:
    """Who's free by state (already at work, free the whole block, outside their usual hours last), keeping the order
    it came in within each state: the best fit's (needs.who_is_free's `lesson`), so instructors lead every state, by
    level, and interns end it."""
    if free.empty:
        return free
    rank = {w: i for i, w in enumerate(FREE_STATE)}
    order = [rank[free_state(p)] for p in free.to_dict("records")]
    return free.assign(_s=order).sort_values("_s", kind="stable").drop(columns="_s").reset_index(drop=True)


def limit_of(ctx: ui.Context, staff_id) -> float | None:
    """A person's weekly hour limit (fixes._limits), worked out once a run: every hours bar on the page reads it."""
    from .. import fixes
    kept = ctx.__dict__.get("_rb_needs_limits")
    if kept is None:
        kept = ctx.__dict__["_rb_needs_limits"] = fixes._limits(ctx.snap.staff)
    return kept.get(str(staff_id or ""))


def free_person_html(ctx: ui.Context, p: dict, day: date) -> str:
    """One person on Who's free, for a role that plans: their name, then their state word, role and level, and their
    week as an hours bar ('24 of 40 h this week'); what's just before and after under it. HTML."""
    from .. import fixes
    from . import team_day
    sid = str(p["staff_id"])
    level = str(ctx.levels.get(sid, "") or "") if str(p.get("role") or "") == "instructor" else ""
    role = fixes.role_words(p.get("role"), level, lesson=True)  # an intern reads "Intern · assists", listed last
    limit = limit_of(ctx, sid)
    hours = team_day.hours_html(float(p.get("hours_this_week") or 0.0), float(limit) if limit else None,
                                team_day.week_when(day, ui.today(ctx)))
    dot = f"{ui.NBSP}· "
    around = dot.join(x for x in (f"Before: {p['before']}" if p.get("before") else "",
                                  f"After: {p['after']}" if p.get("after") else "") if x)
    state = free_state(p)
    return (f"<div class='rb-todo'>{icons.icon('ok' if state == FREE_STATE[0] else 'time')}"
            f"<div class='rb-todo-text'><div class='rb-todo-title'>{ui.soft_breaks(html.escape(str(p['name'])))}</div>"
            f"<div class='rb-todo-meta'><span class='rb-free-state'>{html.escape(state)}</span>"
            + (f"{dot}{html.escape(role)}" if role else "") + "</div>"
            f"<div class='rb-todo-meta'>{hours}</div>"
            + (f"<div class='rb-todo-meta'>{ui.soft_breaks(html.escape(around))}</div>" if around else "")
            + "</div></div>")


def block_label(blocks: list[dict], at: time) -> str:
    """The label of the program's time block a time falls in (the first that starts at or after it, else the last
    that started before it); 'Another time' with no blocks."""
    inside = next((b for b in blocks if b["start"] <= at < b["end"]), None)
    after = next((b for b in blocks if b["start"] >= at), None)
    b = inside or after or (blocks[-1] if blocks else None)
    return b["label"] if b is not None else "Another time"


def staffing_needs(ctx: ui.Context, first: date, last: date, choice: str) -> pd.DataFrame:
    """What still needs an instructor or staff in the program picked on Who's free, `first` to `last`, soonest first."""
    found = needs_mod.open_needs(ctx.fold_ski(ui.in_range(ctx.snap.events, first, last)), first, last,
                                 needs_for=ctx.needs_of)
    return _in_choice(found[found["kind"].isin(STAFFING)], choice) if not found.empty else found


def next_block_need(ctx: ui.Context, after, choice: str, days: int = DAYS_AHEAD) -> dict | None:
    """The next booking from `after` on, within `days`, in the program picked, that still needs an instructor or staff
    (whether or not this role may offer it, unlike next_need), or None."""
    after = pd.Timestamp(after)
    found = staffing_needs(ctx, after.date(), after.date() + timedelta(days=days - 1), choice)
    found = found[found["start"] >= after] if not found.empty else found
    return found.iloc[0].to_dict() if not found.empty else None


def opening_time(ctx: ui.Context, day: date, blocks: list[dict], choice: str) -> time:
    """Where Who's free opens: the block of the next booking that day that still needs someone (from now on today,
    Utah's clock), else the first block still to start (_default_time)."""
    from ..todo import now_for
    today = ui.today(ctx)
    start = pd.Timestamp(now_for(ctx.snap.mode, today)) if day == today else pd.Timestamp(day)
    if day >= today:
        need = next_block_need(ctx, start, choice, days=1)
        if need is not None:
            return pd.Timestamp(need["start"]).time()
    return _default_time(ctx, day, blocks)


def nothing_words(choice: str, start, end) -> str:
    """'Nothing in Recreation needs anyone 9:00 AM to 10:15 AM.' (any program: 'Nothing needs anyone ...')."""
    where = "" if choice in ("", needs_mod.ANY_PROGRAM) else f" in {needs_mod.program_label(choice)}"
    return f"Nothing{where} needs anyone {rules.fmt_time(start)} to {rules.fmt_time(end)}."


def next_words(need: dict, today: date) -> str:
    """'Next: Wed Dec 30, 2:15 PM' ('Next: today, 2:15 PM')."""
    s = pd.Timestamp(need["start"])
    day = "today" if s.date() == today else f"{s:%a %b} {s.day}"
    return f"Next: {day}, {rules.fmt_time(s)}"


def _go_to_need(day_iso: str, choice: str, at: str) -> None:
    """The "Next:" link on Who's free: that day, and the program's block holding the booking (a callback)."""
    d = date.fromisoformat(day_iso)
    ui.set_day(d)
    t = time.fromisoformat(at)
    st.session_state[FREE_OPENED] = (choice, day_iso)
    st.session_state["free_block"] = block_label(needs_mod.time_blocks(choice), t)


def _nothing_line(ctx: ui.Context, choice: str, start, end) -> None:
    """Who's free when nothing in the block needs anyone: says so, and links the next booking in the program that
    does (that day and its block), so the tab is never a dead end."""
    today = ui.today(ctx)
    nxt = next_block_need(ctx, end, choice)
    words = nothing_words(choice, start, end) + (f" {next_words(nxt, today)}." if nxt is not None else
                                                 f" Nothing in the next {DAYS_AHEAD} days needs anyone either.")
    st.markdown(f"<div class='rb-ok'>{OK} {html.escape(ui.keep_together(words))}</div>", unsafe_allow_html=True)
    if nxt is None:
        return
    s = pd.Timestamp(nxt["start"])
    k = "free_next_need"
    ev = ctx.by_id.get(nxt["event_id"])
    title = readiness.named_title(ev) if ev is not None else str(nxt["title"])  # the program in words, never its code
    st.button(ui.keep_together(f"Go to {title}, {s:%a %b} {s.day} {rules.fmt_time(s)}"), key=k, type="tertiary",
              icon=":material/arrow_forward:", on_click=_go_to_need, args=(s.date().isoformat(), choice,
                                                                            s.time().isoformat()))
    ui.name_button(k, f"Who's free for {title}, {s:%a %b} {s.day} at {rules.fmt_time(s)}")


def _free_tab(ctx: ui.Context, day: date) -> None:
    st.caption("Someone called out? Pick the program and the time: Roundup lists who could take it without "
               "breaking a staff rule (hours, days off, or another booking).")
    if ctx.can("assignments") and ui.PAGES.get("callout") is not None:
        st.page_link(ui.PAGES["callout"], label="Mark someone out of all their shifts at once",
                     icon=":material/person_off:", query_params={"day": day.isoformat()})
    choices, first = needs_mod.program_choices(ctx.view.programs)
    # It opens on the first of My programs, and on the new first one when My programs change (set as a value,
    # so the box on screen changes too).
    seen, mine = "_rb_free_programs", list(ctx.view.programs)
    if st.session_state.get(seen) != mine or st.session_state.get("free_code") not in choices:
        st.session_state[seen] = mine
        st.session_state["free_code"] = choices[first]
    with st.container(horizontal=True, gap="small", vertical_alignment="bottom", key="free_filters"):
        choice = st.selectbox("Program", choices, key="free_code", format_func=needs_mod.program_label)
        blocks = needs_mod.time_blocks(choice)
        labels = [b["label"] for b in blocks] + ["Another time"]
        # Each program and day opens on the block of the next booking that still needs someone (set as a value, so the
        # box on screen changes too); after that the block is the planner's.
        opened = (choice, day.isoformat())
        if st.session_state.get(FREE_OPENED) != opened or st.session_state.get("free_block") not in labels:
            st.session_state[FREE_OPENED] = opened
            st.session_state["free_block"] = block_label(blocks, opening_time(ctx, day, blocks, choice))
        pick = st.selectbox("Time block", labels, key="free_block",
                            help="The program's own time blocks, opening on the next one that needs someone. "
                                 "Another time picks any.")
    if pick == "Another time":
        c1, c2 = st.columns(2)
        t1 = c1.time_input("From", value=time(9, 0), key="free_from", step=900)
        t2 = c2.time_input("To", value=time(11, 0), key="free_to", step=900)
    else:
        b = blocks[labels.index(pick)]
        t1, t2 = b["start"], b["end"]
    if t2 <= t1:
        st.warning("The end time is before the start time.")
        return
    start, end = pd.Timestamp(datetime.combine(day, t1)), pd.Timestamp(datetime.combine(day, t2))
    # In the best fit's order (needs.fit_key): instructors by level, then the program's other staff, interns last.
    free = needs_mod.who_is_free(ctx.snap.events, ctx.snap.staff, start, end, needs_mod.pool_code(choice), ctx.plans,
                                 lesson=True, levels=ctx.levels)
    # What's booked then in the program picked. Someone who said they can't make it isn't free for it, as in Who
    # could cover: put back on, they'd come straight off again (planning._apply_declines) until they confirm.
    targets = needs_mod.bookings_at(ctx.fold_ski(ctx.snap.events), start, end, choice)
    no = offers.declined_all([ctx.by_id.get(e, {"event_id": e}) for e in targets["event_id"]], ctx.plans)
    free = free[~free["staff_id"].isin(no)] if no and not free.empty else free
    ui.subsection(f"Free {day:%a %b} {day.day}, {rules.fmt_range(start, end)}")
    _stops_line(ctx, needs_mod.sources_for(needs_mod.FREE_SOURCES, needs_mod.departments_of(choice)), day)
    can = ctx.can("assignments")
    open_ = targets[targets["need"] != ""] if not targets.empty else targets
    if open_.empty:
        _nothing_line(ctx, choice, start, end)
    # Assign only when something then still needs someone: it opens on that booking.
    on_assign = (lambda sid: _ask_assign(sid, start, end, choice)) if can and not open_.empty else None
    target = open_.iloc[0]["title"] if len(open_) == 1 else "a booking then"
    one = ctx.by_id.get(open_.iloc[0]["event_id"]) if len(open_) == 1 else None  # one booking then needs someone
    st.html(f"<style>{CSS}{_hours_css()}</style>")
    _free_table(in_state_order(free) if can else free, "free-now", choice, can, ctx.levels, on_assign=on_assign,
                target=target, me=ctx.view.staff_id,
                me_then=(lambda: _hand(ctx, one, "", "free")) if one is not None else None,
                row_html=(lambda p: free_person_html(ctx, p, day)) if can else None)


# ---------------------------------------------------------------------------
# Volunteers: the volunteer team's working list
# ---------------------------------------------------------------------------
VOL_SOON = "needs_vol_soon"    # How soon: the list's one filter (seats.SOON), opening on Today and Tomorrow
VOL_SPOT = "needs-vol"         # where a row's done line shows (answer.say's list)
VOL_WIDTHS = [1.35, 2.25, 1.1, 1.8, 1.8]  # the time's column holds "Afternoon" whole at large text
VOL_HEADS = ("Time", "Booking or shift", "Seats", "Where it stands", "Next step")
ALL_FILLED = "Every volunteer spot in the next 14 days is filled."
ASK_THE_TEAM = "Ask the volunteer team"  # a program manager's or Leadership's next step on its own program's spot
VOL_CSS = """
p.rb-vol-day { margin:1rem 0 .3rem 0; font-weight:700; color:var(--rb-heading); }
p.rb-vol-day .rb-muted { font-weight:400; }
p.rb-vol-state { margin:0 0 1rem 0; color:var(--rb-ink); }
p.rb-vol-state.rb-muted { color:var(--rb-muted); }
.st-key-rb_vol_list [class*="st-key-vt-see-"] button p { font-size:1rem; }
/* A booking's name that wraps lines up on the left, as the words beside it do (the label's own box centers). */
.st-key-rb_vol_list [class*="st-key-vt-see-"] button div,
.st-key-rb_vol_list [class*="st-key-needs-vol-"] button div { text-align:left; }
"""


def spot_rows(ctx: ui.Context, first: date, last: date, shown: list[str] | None, now) -> list[dict]:
    """The Volunteers tab's rows, first to last (both included): every short volunteer spot in the programs shown
    (needs.volunteer_spots, each booking once: bookings that ask for volunteers, the Equestrian session sheet and the
    ski team's front- and back-of-house shifts), made into the coverage board's rows (seats.rows: the seats it has and
    the volunteers on it, and its state: open, offered, asked or filled), as the volunteer team's Home draws them; a
    booking offered or asked for that is full now is a row too ("filled"). By day, then unfilled first, then soonest.
    `now`: Utah's clock (todo.now_for). Counted, never named."""
    ski = getattr(ctx.snap, "ski_volunteers", None)
    spots = needs_mod.volunteer_spots(ctx.fold_ski(ui.in_range(ctx.snap.events, first, last)), ski, first, last,
                                      now=now)
    if shown is not None and not spots.empty:
        spots = spots[spots["program"].isin(shown)]  # a ski shift's program is Ski & Snowboard
    plans = ctx.plans
    found = seats.rows(spots, ctx.by_id, getattr(plans, "shift_offers", None), getattr(plans, "offer_asks", None),
                       now=now, roster=ctx.roster, ski_volunteers=ski, until=pd.Timestamp(last) + pd.Timedelta(days=1),
                       today=ui.today(ctx))
    found = [r for r in found if first <= r["date"] <= last and (shown is None or r["program"] in shown)]
    return sorted(found, key=lambda r: (r["date"], r["state"] == seats.FILLED, r["start"], r["what"]))


def how_soon_of(rows_: list[dict], now) -> dict:
    """How soon the open spots are (seats.how_soon, each row weighted by its open seats): spots, not bookings, so
    the four add up to the spots listed."""
    return seats.how_soon([r["date"] for r in rows_], now, [seats.open_of(r) for r in rows_])


def short_words(rows_: list[dict]) -> str:
    """'! 26 spots short on 10 bookings and 13 ski shifts' ('' with none short)."""
    short = [r for r in rows_ if seats.open_of(r)]
    n = sum(seats.open_of(r) for r in short)
    if not n:
        return ""
    books = sum(1 for r in short if r["event_id"])
    ski = len(short) - books
    where = " and ".join(([ui.plural(books, "booking")] if books else []) + ([ui.plural(ski, "ski shift")] if ski else []))
    return f"! {ui.plural(n, 'spot')} short on {where}"


def soon_spots(rows_: list[dict], today: date, soon: int) -> int:
    """The open spots from today through `soon` days after it (needs.soon_days()): what Home's To do counts
    "within 3 days" (needs.spots_soon), so the number its row links here with is on the tab too."""
    last = today + timedelta(days=soon)
    return sum(seats.open_of(r) for r in rows_ if r["date"] <= last)


def _time_words(row: dict) -> str:
    """A row's time under its day: '3:00 PM–3:50 PM', 'All day', or a ski shift's half day ('Morning')."""
    if not row["event_id"]:
        return seats.HALVES.get(row["shift"], "all day").capitalize()
    start, end = pd.Timestamp(row["start"]), pd.Timestamp(row["end"])
    if start.date() < row["date"] or end - start >= pd.Timedelta(hours=14):
        return "All day"
    return rules.fmt_range(start, end)


def _time_html(row: dict) -> str:
    """The time as a line that wraps only after its dash, never inside "3:50 PM"."""
    dash = "\u2013"
    parts = _time_words(row).split(dash)
    spans = [f"<span class='rb-vt-whole'>{html.escape(p + (dash if i < len(parts) - 1 else ''))}</span>"
             for i, p in enumerate(parts)]
    return f"<p class='rb-vt-when'>{'<wbr>'.join(spans)}</p>"


def _day_heading(d: date, today: date, n_open: int) -> str:
    said = seats.day_words(d, today)
    head = f"{said} \u00b7 {d:%a %b} {d.day}" if said in ("Today", "Tomorrow") else said
    # Its "·" stays with the day and "3 spots short" stays whole: no line starts with "·" or ends on a lone number.
    short = f"{ui.plural(n_open, 'spot')} short".replace(" ", ui.NBSP)
    tail = f"{ui.NBSP}<span class='rb-muted'>\u00b7 {html.escape(short)}</span>" if n_open else ""
    return f"<p class='rb-vol-day'>{html.escape(ui.keep_together(head))}{tail}</p>"


def _newest_batches(plans) -> dict[str, dict]:
    """The newest offer of each booking to volunteers (offers.batches, newest first)."""
    out: dict[str, dict] = {}
    for b in offers.batches(plans):
        if b["kind"] == "volunteers":
            out.setdefault(b["event_id"], b)
    return out


def _hands_by_event(ctx: ui.Context) -> dict[str, int]:
    """How many volunteers said they can help on each booking (store table help_offers, hands still up)."""
    from . import callout
    if ctx.store is None:
        return {}
    up = callout.hands(ctx.store)
    if up.empty:
        return {}
    up = up[up["kind"] == "volunteers"]
    return {str(e): int(g["staff_id"].nunique()) for e, g in up.groupby("event_id")}


def _waiting_ask(ctx: ui.Context, eid: str) -> dict | None:
    """The ask still waiting for the volunteer team on this booking, if any (the newest)."""
    found = signoffs.rows(ctx.plans)
    if found.empty:
        return None
    today = ui.today(ctx)
    hit = [r for r in found.to_dict("records") if str(r["event_id"]) == eid and str(r["kind"]) == "volunteers"
           and signoffs.asker(r) and signoffs.state(r, today) == signoffs.WAITING]
    return hit[-1] if hit else None


NOT_OFFERED = "Not offered yet"  # a booking's spot nobody has offered, asked about or put a hand up for


def _stands_html(row: dict, words: str) -> str:
    if row["state"] == seats.FILLED:
        return (f"<p class='rb-vol-state'><span class='rb-st rb-st-ready'><span aria-hidden='true'>\u2713</span>"
                f"{html.escape(words)}</span></p>")
    if not words and row["state"] == seats.OPEN and row["event_id"]:
        return f"<p class='rb-vol-state rb-muted'>{NOT_OFFERED}</p>"  # never a blank column (a ski shift stays so)
    return f"<p class='rb-vol-state'>{html.escape(ui.keep_together(words))}</p>" if words else ""


def _mine(ctx: ui.Context, row: dict) -> bool:
    """A booking in My programs (every program for a role with none: Leadership, the volunteer team)."""
    return not ctx.view.programs or row["program"] in ctx.view.programs


def _vol_step(ctx: ui.Context, row: dict, need: dict | None, urgent: set, k: str) -> None:
    """The reader's next step on a row. The volunteer team: "Offer it" (the Offer to volunteers pop-up), "Offer it
    to the 2 who said they can help" when hands are up, or "See Urgent spots to offer" for a booking that list above
    holds (its Approve is there: nothing is listed twice with a button). A program manager or Leadership: "Ask the
    volunteer team" on My programs' bookings, Withdraw on its own ask still waiting, nothing on others. A ski shift:
    "Change it on the ski sheet". Details is the booking's own words."""
    from . import team_home
    state, eid = row["state"], row["event_id"]
    if state == seats.FILLED:
        return
    if not eid:
        url = C.SHEET_LINKS.get("ski", "")
        if url:
            st.markdown(f"<p class='rb-vt-step'><a href=\"{html.escape(url, quote=True)}\" target='_blank' "
                        f"rel='noopener'>{team_home.SHEET_WORDS}</a></p>", unsafe_allow_html=True)
        else:
            st.markdown(f"<p class='rb-vt-step rb-muted'>{team_home.SHEET_WORDS}</p>", unsafe_allow_html=True)
        return
    ev = ctx.by_id.get(eid)
    if ctx.store is None or ev is None or not rstore.can_offer(ctx.view.role, "volunteers") or offers.is_draft(ev):
        return
    role = ctx.view.role
    words = f"{ev['title']}, {pd.Timestamp(ev['start']):%a %b} {pd.Timestamp(ev['start']).day}"
    if ctx.can("sign_off"):  # the volunteer team
        if eid in urgent:
            words_ = team_home.ASKED_URGENT if state == seats.ASKED else team_home.IN_URGENT
            st.markdown(f"<p class='rb-vt-step'>{words_}</p>", unsafe_allow_html=True)
            return
        if state == seats.OFFERED:
            return
        up = helpers_up(ctx, ev)
        if up:
            them = "the volunteer who said they can help" if len(up) == 1 else f"the {len(up)} who said they can help"
            key = f"needs-vol-up-{ui.wkey(eid)}"
            st.button(f"Offer it to {them}", key=key, type="secondary", icon=":material/campaign:",
                      on_click=_offer_helpers, args=(ctx, eid, up, max(1, row["need"] - row["have"]), words),
                      kwargs={"spot": (VOL_SPOT, k)})
            ui.name_button(key, f"Offer {words} to {them}")
            return
        key = f"needs-vol-offer-{ui.wkey(eid)}"
        st.button(team_home.OFFER_IT, key=key, type="secondary", icon=":material/campaign:", on_click=_cover,
                  args=(need or team_home._fallback_need(row),))
        ui.name_button(key, f"{team_home.OFFER_IT}: {row['what']}, {row['when']}")
        return
    if not rstore.needs_sign_off(role, "volunteers") or not _mine(ctx, row):
        return
    if state == seats.OPEN:
        key = f"needs-vol-ask-{ui.wkey(eid)}"
        st.button(ASK_THE_TEAM, key=key, type="secondary", icon=":material/campaign:", on_click=_cover,
                  args=(need or team_home._fallback_need(row),))
        ui.name_button(key, f"Ask the volunteer team to offer {row['what']}, {row['when']}")
    elif state == seats.ASKED:
        ask = _waiting_ask(ctx, eid)
        if ask is not None and rstore.may_withdraw_ask(role, signoffs.asker(ask)):
            ui.action_button("undo", "Withdraw the ask", f"needs-vol-wd-{ui.wkey(eid)}", f"Withdraw the ask: {words}",
                             on_click=offer._withdraw_ask, args=(ctx.store, role, int(ask["id"]), words, (VOL_SPOT, k)))


def _vol_row(ctx: ui.Context, row: dict, need: dict | None, i: int, urgent: set, batches: dict, hands: dict,
             soon: int, said, phone: bool) -> None:
    """One short spot: its time, the booking or shift in words (a booking opens Details), its seats, where it stands
    and the next step; what a click just did shows under it. On a phone or at extra-large text, a card."""
    from . import answer, team_home
    eid = row["event_id"]
    k = ui.wkey("vol", eid or f"{row['date']}|{row['shift']}|{row['area']}|{row['role']}")
    asked = signoffs.asker_words({"asked_by_role": row["asked_by"]}, ctx.by_id.get(eid), soon) if row["asked_by"] else ""
    stands = signoffs.stands_words(row["state"], batches.get(eid), asked=asked, hands=hands.get(eid, 0))
    done = answer.done_html(said.ok, said.words) if said is not None and said.row == k else ""
    time_html = _time_html(row)
    if phone:
        with st.container(key=f"rb_vt_card_{i}"):
            st.markdown(time_html, unsafe_allow_html=True)
            team_home._what(row, PAGE)
            st.markdown(team_home.seats_html(row["have"], row["need"]) + _stands_html(row, stands),
                        unsafe_allow_html=True)
            _vol_step(ctx, row, need, urgent, k)
            if done:
                st.markdown(done, unsafe_allow_html=True)
        return
    with st.container(key=f"rb_vt_row_{i}"):
        cols = st.columns(VOL_WIDTHS, vertical_alignment="center", gap="small")
        cols[0].markdown(time_html, unsafe_allow_html=True)
        with cols[1]:
            team_home._what(row, PAGE)
        cols[2].markdown(team_home.seats_html(row["have"], row["need"]), unsafe_allow_html=True)
        cols[3].markdown(_stands_html(row, stands) or "<p class='rb-vol-state'></p>", unsafe_allow_html=True)
        with cols[4]:
            _vol_step(ctx, row, need, urgent, k)
            if done:
                st.markdown(done, unsafe_allow_html=True)


def _show_all_soon() -> None:
    st.session_state[VOL_SOON] = list(seats.SOON)


def _volunteers_tab(ctx: ui.Context, day: date, focus: dict | None = None) -> None:
    """The volunteer team's working list. First the urgent spots waiting for its sign-off (views/signoff.py: Approve,
    Decline, Not now; nobody else's), then the range and the program, then how soon the open spots are (seats.SOON,
    counting spots: the list's one filter, opening on Today and Tomorrow), then every short spot from every program in
    one list as seats, grouped by day (bookings that ask for volunteers, the Equestrian session sheet and the ski
    team's front- and back-of-house shifts), each with where it stands and the reader's next step (_vol_step).
    Bookings and shifts already over are left out. Volunteers are counted, never named."""
    from ..todo import now_for
    from . import answer, team_home
    today = ui.today(ctx)
    now = now_for(ctx.snap.mode, today)
    from . import signoff
    signoff.panel(ctx, key="needs")
    st.html(f"<style>{team_home.CSS}{VOL_CSS}</style>")
    span = st.segmented_control("Show", list(needs_mod.RANGES), default="Next 14 days", key="vol_span",
                                help=RANGE_HELP + " Bookings and shifts already over are left out.",
                                required=True) or "Next 14 days"
    # My programs first, as on What needs people; the volunteer team (no programs of its own) sees every program.
    shown = ui.program_choice(ctx, "needs_vol_dept", help="The volunteer team sees every program's spots.",
                              width=round(360 * ui.text_scale()))
    first, last = needs_mod.range_days(span, max(day, today))
    every = spot_rows(ctx, first, last, shown, now)
    ski = shown is None or C.PROGRAM_DEPARTMENTS["SKI"] in shown
    ui.subsection(f"Volunteer spots to fill · {_span(first, last)}")
    _stops_line(ctx, needs_mod.sources_for(needs_mod.SPOT_SOURCES, shown), last)
    if ski and ctx.snap.ski_volunteers is None and first <= C.SKI_SEASON[1] and last >= C.SKI_SEASON[0]:
        st.caption("Ski front- and back-of-house shifts aren't counted here yet: the ski team's volunteer sheet "
                   "hasn't been imported.")
    if not every:
        if span == "Next 14 days" and shown is None and not focus:
            words = ALL_FILLED
        else:
            words = needs_mod.no_spots((focus or {}).get("kind") or "")
            if shown is not None:  # only what was checked: "No volunteer spots to fill in Recreation then."
                words = words.replace(" then.", f" in {ui.programs_phrase(shown)} then.")
        st.markdown(f"<div class='rb-ok'>{OK} {html.escape(words)}</div>", unsafe_allow_html=True)
        _vol_links(ctx, shown, False)
        return
    line = short_words(every)
    if line:
        n = sum(seats.open_of(r) for r in every)
        soon = needs_mod.soon_days()
        near = ""
        if first <= today + timedelta(days=soon):  # To do's "within 3 days", the same number (needs.spots_soon)
            k = soon_spots(every, today, soon)
            said = f"{'spot' if k == 1 else 'spots'} within {ui.plural(soon, 'day')}"
            near = f"{ui.NBSP}\u00b7 <b>{k}</b> {html.escape(ui.keep_together(said))}"
        st.markdown(f"<p class='rb-vt-count'><span class='rb-st rb-st-needs'><span aria-hidden='true'>!</span>"
                    f"{ui.NBSP}{n}</span> {html.escape(ui.keep_together(line.split(' ', 2)[2]))}{near}</p>",
                    unsafe_allow_html=True)
    else:
        st.markdown(f"<div class='rb-ok'>{OK} {html.escape(needs_mod.no_spots())}</div>", unsafe_allow_html=True)
    found_soon = how_soon_of(every, now)
    if VOL_SOON not in st.session_state:
        first_pick = [s for s in seats.SOON_FIRST if found_soon.get(s)]
        st.session_state[VOL_SOON] = list(seats.SOON_FIRST) if first_pick else list(seats.SOON)
    with st.container(horizontal=True, vertical_alignment="bottom", gap="small", key="rb_vol_soon"):
        picked = st.pills("How soon", list(seats.SOON), selection_mode="multi", key=VOL_SOON,
                          format_func=lambda s: f"{s} {found_soon.get(s, 0)}",
                          help="Open volunteer spots by how soon, from now: " + seats.how_soon_words(found_soon) + ".")
        if set(picked or ()) != set(seats.SOON):
            st.button("Show all", key="needs_vol_all", type="tertiary", on_click=_show_all_soon)
    picked = set(picked or ()) or set(seats.SOON)  # nothing picked shows everything
    rows_ = [r for r in every if seats.row_soon(r, now) in picked]
    if not rows_:
        st.caption("No volunteer spots short then. Show all lists the other days.")
    urgent = team_home.urgent_ids(ctx, today) if rows_ else set()
    needs_ = team_home.needs_for(ctx, rows_, today) if rows_ else {}
    batches, hands = _newest_batches(ctx.plans), _hands_by_event(ctx)
    said = answer.take_done(VOL_SPOT)
    soon = needs_mod.soon_days()
    phone = ui.is_phone() or ui.text_scale() >= 1.5  # cards: at extra-large text a row's time and words need the room
    with st.container(key="rb_vol_list"):
        if rows_ and not phone:
            with st.container(key="rb_vt_head"):
                cols = st.columns(VOL_WIDTHS, vertical_alignment="bottom", gap="small")
                for col, words in zip(cols, VOL_HEADS):
                    col.markdown(f"<p class='rb-vt-h'>{words}</p>", unsafe_allow_html=True)
        heading = None
        for i, row in enumerate(rows_):
            if row["date"] != heading:
                heading = row["date"]
                n_open = sum(seats.open_of(r) for r in rows_ if r["date"] == heading)
                st.markdown(_day_heading(heading, today, n_open), unsafe_allow_html=True)
            _vol_row(ctx, row, needs_.get(row["event_id"]), i, urgent, batches, hands, soon, said, phone)
    if (ctx.view.programs and rstore.needs_sign_off(ctx.view.role, "volunteers")
            and any(r["event_id"] and not _mine(ctx, r) for r in every)):
        st.caption(f"Spots in My programs ({ui.programs_phrase(ctx.view.programs)}) can be asked for here; the "
                   "volunteer team decides on the rest.")
    st.caption(team_home.NEVER_NAMED + (" Ski shifts come from the ski team's front- and back-of-house sheets "
                                         "(Program schedules, Ski & Snowboard)." if ski else ""))
    _vol_links(ctx, shown, any(not r["event_id"] for r in every))


def _vol_links(ctx: ui.Context, shown: list[str] | None, ski_rows: bool) -> None:
    """The links under the list: the ski team's Volunteer shifts tab, and the HandsOn Connect file for the team."""
    if ski_rows and ui.PAGES.get("programs") is not None:
        # Named as where it lands: Ski & Snowboard's Volunteer shifts tab (Program schedules keeps its tab in the
        # address; the old front-of-house address still opens it).
        st.page_link(ui.PAGES["programs"], label=SKI_SHEETS_LINK, icon=":material/view_timeline:",
                     query_params={"cal": "ski", "tab": "volunteer-shifts"})
    if (ui.PAGES.get("prepare") is not None and "prepare" not in ui.MENU_HIDE.get(ctx.view.role, set())
            and (shown is None or C.PROGRAM_DEPARTMENTS["EAL"] in shown)):
        st.page_link(ui.PAGES["prepare"], label="Make the HandsOn Connect file for the Equestrian session sheet "
                                                "(Prepare files)", icon=":material/upload_file:")


def _picked() -> None:
    if st.session_state.get("needs_pick"):
        ui.set_day(st.session_state["needs_pick"])


def render(ctx: ui.Context) -> None:
    day = ui.current_day(ctx)
    today = ui.today(ctx)
    if "_rb_assign_done" in st.session_state:
        # A draft was just added in an Assign form on this page: close its pop-up and say what happened.
        from . import assign
        st.session_state.pop(ASK, None)
        st.session_state.pop("needs_cover", None)
        assign.show_done()
    if st.session_state.get("needs_pick") != day:
        st.session_state["needs_pick"] = day
    with st.container(horizontal=True, vertical_alignment="center", gap="small", key="needs_toolbar"):
        st.button("Today", key="needs_today", on_click=ui.set_day, args=(today,), help=f"Go to {today:%A, %B} {today.day}")
        st.button("", key="needs_prev", on_click=ui.shift_day, args=(-1,), icon=":material/chevron_left:",
                  help="Previous day")
        st.button("", key="needs_next", on_click=ui.shift_day, args=(1,), icon=":material/chevron_right:",
                  help="Next day")
        with page_help.title_row("needs_title"):
            # The range the list shows ("Open needs · next 14 days"), or the bookings To do sent here.
            page_help.title_beside(PAGE, "Open needs", title_words(span_of(), day, today, len(from_todo())))
        if not ui.is_phone():  # a phone picks the day in What needs people's folded filters (first need on screen)
            st.date_input("Go to a day", value=None, key="needs_pick", on_change=_picked, format="MM/DD/YYYY",
                          label_visibility="collapsed", width=round(180 * ui.text_scale()))
    # Before anything is drawn, so the page behind a pop-up opened from an event's details names its booking.
    _offer_from_address(ctx)
    _cover_from_address(ctx)
    focus = st.session_state.get("needs_cover")
    # Its own box, always drawn (rb_hold_: its height is kept while it is drawn again), so the tabs under it don't
    # move when a pop-up opens and closes.
    with st.container(key="rb_hold_needs_focus"):
        if focus:
            st.markdown(f"<div class='rb-note'>{icons.icon('needs')}<span>{html.escape(needs_mod.focus_line(focus))}"
                        "</span></div>", unsafe_allow_html=True)
        else:
            st.empty()
    tabs = ["What needs people", "Who's free", "Volunteers"]
    # The volunteer team's own view opens first for them (and for anyone coming from Home's To do with
    # ?tab=volunteers), Who's free for anyone coming from Home's On duty with ?tab=free; the labels never change,
    # so a tab is always found where it was.
    wanted = st.query_params.get("tab")
    first = (tabs[0] if from_todo() else "Volunteers" if ctx.view.role == "Volunteer team" or wanted == "volunteers"
             else "Who's free" if wanted == "free" else tabs[0])
    # Keyed: the line naming a booking (above) comes and goes as a pop-up opens and closes, and an unkeyed tab
    # bar would then start over on its first tab behind the pop-up.
    # In a box that keeps its room while it is drawn again (rb_hold_, ui._theme_marker): the open tab's list arrives
    # a part at a time, and the page under a narrow screen with large text jumped while it did.
    with st.container(key="rb_hold_needs_tabs"):
        need_tab, free_tab, vol_tab = st.tabs(tabs, default=first, key="needs_tabs")
        with need_tab:
            _needs_tab(ctx, day, focus)
        with free_tab:
            _free_tab(ctx, day)
        with vol_tab:
            _volunteers_tab(ctx, day, focus)
    ui.keep_day_in_address(day)
    # One pop-up at a time: Streamlit refuses a second in one run. The Assign pop-up (views/fill.py: Details'
    # buttons, a horse row's Assign) goes through ui.show_details, the one router.
    clicked = ui.board_clicks(PAGE)  # once: a person's day in a pop-up (day_panel) opens Details through it
    from . import team_day
    if team_day.person_clicked(PAGE):  # a name on the day's staff lanes opens that person's schedule
        return
    asked = st.session_state.get(ASK)
    if clicked and (focus or asked):
        # A booking clicked in a person's day under a name in Who could cover (fill.confirm_under): Details takes
        # the pop-up's place now, rather than waiting behind it until it closes.
        _close_cover()
        st.session_state.pop(ASK, None)
        focus = asked = None
    if st.session_state.get(ui.ASSIGN):
        ui.show_details(ctx, PAGE)
    elif asked:
        _assign_dialog(ctx, asked)
    elif focus:
        # A volunteer spot: "Ask the volunteer team" for a role whose offer waits for the team's yes.
        volunteers = _ask_team_dialog if rstore.needs_sign_off(ctx.view.role, "volunteers") else _volunteer_dialog
        (volunteers if focus.get("kind") == "volunteers" else _cover_dialog)(ctx, focus)
    else:
        ui.show_details(ctx, PAGE)
