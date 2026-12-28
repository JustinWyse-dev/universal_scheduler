"""Find: one box for a person, a group, a booking, a horse, a room or vehicle, or a day.

Type and the answer is there, in words ("Teaches 3 lessons in the next 7 days · next: Thu 2:15 PM"). Picking
a booking opens its details; a person opens their schedule (My schedule, from the day asked about); a horse,
room, vehicle or piece of equipment opens its bookings; a day opens on Home; "Who's free Saturday in Recreation"
(a search with "free", "available" or "cover") opens Open needs' Who's free on that day. The search itself is
roundup/search.py (pure); this page only draws it. The box and its results rerun on their own while you type
(a fragment), so the rest of the page stays still. A pick is one run: a booking's details open inside the box's
own run, and a person or a day switches page from the click itself.
"""
from __future__ import annotations

import html
from datetime import date, timedelta

import streamlit as st

from .. import config as C
from .. import help as page_help
from .. import barncat, icons, search, todo, ui
from . import details

PAGE = "find"
KEY = "find_q"            # the box
LAST = "_rb_find_last"    # what was typed, kept while another page is open
FINDER = "_rb_finder"     # (role, the events, Finder): kept for this session, so each keystroke is quick

LABEL = "Find a person, a group, a horse, a room or vehicle, or a day"
PLACEHOLDER = "A name, a group, a horse, a room, a van, or a day like Saturday"
PHONE_PLACEHOLDER = "A person, booking, place or day"  # a phone's box holds no more (cp3a #19)
# ...and with larger text on a phone, this much: the longer hint ran under the box's "0/120" at extra-large text.
SHORT_PLACEHOLDER = "A name, place or day"
# Each kind of result -> its icon (keys of icons.ICONS, whose names are checked in tests/test_icons.py).
ICONS = {"person": "person", "volunteer": "volunteer", "booking": "date", "horse": "horse", "room": "room",
         "vehicle": "vehicle", "equipment": "equipment", "date": "day", "free": "needs"}
FREE_CODE, FREE_SEEN = "free_code", "_rb_free_programs"  # Who's free's Program list (views/needs._free_tab)
SEARCH_ICON = icons.md("search")

# Result rows: one full-width button each, at least 2.75rem tall, the name on its own line above what it is
# and when; colors from the page's variables, so they follow dark mode and high contrast.
_CSS = f"""
<style>
.st-key-rb_find_results {{ gap:.45rem; }}
.st-key-rb_find_results button {{ min-height:2.75rem; justify-content:flex-start; text-align:left;
  padding:.5rem .9rem; border:1px solid var(--rb-border); border-radius:10px; background:var(--rb-card);
  gap:.7rem; }}
.st-key-rb_find_results button > div {{ justify-content:flex-start !important; }}
.st-key-rb_find_results button p {{ white-space:normal; text-align:left; margin:0; color:var(--rb-muted);
  font-family:{C.BODY_FONT_STACK}; font-weight:400; letter-spacing:0; font-size:.9rem; line-height:1.35; }}
.st-key-rb_find_results button p strong {{ display:block; color:var(--rb-ink); font-family:{C.HEADING_FONT_STACK};
  font-weight:700; font-size:1rem; letter-spacing:.01em; }}
.st-key-rb_find_results button [data-testid="stIconMaterial"] {{ color:var(--rb-heading); font-size:1.4rem; }}
.st-key-rb_find_results button:hover {{ border-color:var(--rb-heading); background:var(--rb-surface); }}
.rb-find-still {{ display:flex; gap:.7rem; align-items:center; min-height:2.75rem; padding:.5rem .9rem;
  border:1px dashed var(--rb-border); border-radius:10px; color:var(--rb-muted); font-size:.9rem; line-height:1.35; }}
.rb-find-still strong {{ display:block; color:var(--rb-ink); font-family:{C.HEADING_FONT_STACK}; font-size:1rem; }}
.rb-find-still .rb-ms {{ color:var(--rb-heading); font-size:1.4rem; }}
.st-key-rb_find_examples button {{ min-height:2.5rem; height:auto; max-width:100%; text-align:left; }}
/* An example too long for a phone wraps between words instead of ending in "…". */
.st-key-rb_find_examples button * {{ white-space:normal !important; overflow:visible !important;
  text-overflow:clip !important; }}
/* The focus ring goes round the whole box: on the input alone its sides covered the search icon on a phone. */
.st-key-find_q input:focus-visible {{ outline:none !important; }}
.st-key-find_q [data-testid="stTextInputRootElement"]:has(input:focus-visible) {{ outline:3px solid var(--rb-link) !important;
  outline-offset:2px; }}
</style>
"""
# The box has the focus when the page opens (unless you're already typing somewhere else), once per visit.
_FOCUS = """
<script>
(function () {
  var tries = 0;
  function focusBox() {
    var box = document.querySelector('.st-key-find_q input');
    if (!box) { if (tries++ < 60) setTimeout(focusBox, 50); return; }
    if (box.dataset.rbFocused) return;
    box.dataset.rbFocused = '1';
    var a = document.activeElement;
    if (a && a !== box && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)) return;
    box.focus();
  }
  focusBox();
})();
</script>
"""


def render(ctx: ui.Context) -> None:
    page_help.title(PAGE, "Find")
    st.caption("A person, a group, a booking, a horse, a room, a vehicle or a day. Words can come in any order, "
               "and part of a word is enough.")
    st.html(_CSS + _FOCUS, unsafe_allow_javascript=True)
    _find(ctx)


def _viewer(ctx: ui.Context) -> search.Viewer:
    """Who is searching. Volunteers are never found by name here (only a volunteer finds themselves), so
    whether names may be shown elsewhere (ctx.volunteer_names_ok) doesn't come into it. My programs: what a
    "who's free" search opens Who's free on when it names no program."""
    return search.Viewer(ctx.view.role, str(ctx.view.staff_id or ""),
                         tuple(getattr(ctx.view, "programs", None) or ()))


def _finder(ctx: ui.Context, viewer: search.Viewer) -> search.Finder:
    """One Finder per snapshot and role, kept for the session: the snapshot is cached, so it stays the same
    object until the data or the plans in it change, and then a new Finder is made."""
    held = st.session_state.get(FINDER)
    # (Not a Finder of this code: the app reloaded new code, roundup/code_reload.py, so make a new one.)
    if held and held[0] == viewer and held[1] is ctx.snap.events and isinstance(held[2], search.Finder):
        return held[2]
    finder = search.Finder(ctx.fold_ski(ctx.snap.events), ctx.snap.staff, ctx.snap.resources, viewer,
                           twins=twins_of(ctx))
    st.session_state[FINDER] = (viewer, ctx.snap.events, finder)
    return finder


def twins_of(ctx: ui.Context) -> dict[str, list[dict]]:
    """Each booking Find shows once (ui.Context.fold_ski) -> its Salesforce twins folded away, each with its start
    and source: a result says when their times differ (search.times_differ)."""
    out = {}
    for kept, hidden in ctx.twin_pairs.items():
        found = [{"start": ctx.by_id[h]["start"], "source": ctx.by_id[h].get("source", "")}
                 for h in hidden if h in ctx.by_id]
        if found:
            out[str(kept)] = found
    return out


@st.fragment
def _find(ctx: ui.Context) -> None:
    _box(ctx)
    # A picked booking (or a horse's, room's or vehicle's bookings) opens here, in the box's own run: no second
    # run of the whole page. The pop-up is the one every page uses.
    ui.board_clicks(PAGE)  # once: a person's day in the Assign pop-up (day_panel) opens Details
    d = st.session_state.get(details.DIALOG)
    if _several_here(ctx, d):  # a horse's, room's or vehicle's bookings: a list whose rows lead with their day
        _bookings(ctx, d["ids"], d.get("heading", ""))
    else:
        ui.show_details(ctx, PAGE)


def _several_here(ctx: ui.Context, d) -> bool:
    """Details asked for here on more than one booking, and no other pop-up waiting (the Assign pop-up and Change
    this booking come first, through ui.show_details)."""
    if not d or d.get("page") != PAGE or st.session_state.get(ui.ASSIGN) or st.session_state.get(ui.EDIT):
        return False
    return len(ctx.kept_ids([str(i) for i in d.get("ids") or []])) > 1


@st.dialog("Details", width="large", on_dismiss=ui._close_details)
def _bookings(ctx: ui.Context, ids: list[str], heading: str) -> None:
    """The bookings a horse, room or vehicle result opens (details.many): each row leads with its day ("Thu Dec 24 ·
    10:30 AM · …") and opens that booking's Details in this pop-up's place."""
    if st.session_state.get(ui.ASSIGN) or st.session_state.get(ui.EDIT):
        st.rerun()  # one pop-up at a time: ui.show_details draws it on the next run
    ctx = ui.fresh(ctx)
    ui.subsection(heading or ui.plural(len(ids), "booking"))
    details.many(ctx, ids, heading=heading, key="find", page=PAGE)


def _box(ctx: ui.Context) -> None:
    if KEY not in st.session_state and st.session_state.get(LAST):
        st.session_state[KEY] = st.session_state[LAST]  # back from another page: what you typed is still there
    hint = ui.hint(PLACEHOLDER, PHONE_PLACEHOLDER, SHORT_PLACEHOLDER)
    try:
        query = st.text_input(LABEL, key=KEY, placeholder=hint, label_visibility="collapsed",
                              type="search", live=True, max_chars=120)
    except TypeError:  # an older Streamlit: no search type, no searching while typing (Enter still works)
        query = st.text_input(LABEL, key=KEY, placeholder=hint, label_visibility="collapsed",
                              max_chars=120)
    query = (query or "").strip()
    st.session_state[LAST] = query
    viewer = _viewer(ctx)
    finder = _finder(ctx, viewer)
    today = ui.today(ctx)
    now = todo.now_for(ctx.snap.mode, today)
    covered = ui.covered_dates(ctx)
    if not query:
        _examples(finder.examples(today, now=now), "Try one of these")
        _what_you_find(viewer, _date_hint(today, covered))
        return
    found = finder.search(query, today, now=now, covered=covered, limit=search.LIMIT + 1)
    if not found:
        _nothing(query, viewer, finder.examples(today, now=now), _date_hint(today, covered))
        return
    shown = found[:search.LIMIT]
    if len(found) > search.LIMIT:
        ui.section(f"The first {search.LIMIT} results")
        st.caption("There are more. Add a word or a day to narrow it down.")
    else:
        ui.section(ui.plural(len(shown), "result"))
    with st.container(key="rb_find_results"):
        for i, r in enumerate(shown):
            _row(i, r, viewer, today)


# ---------------------------------------------------------------------------
# A result
# ---------------------------------------------------------------------------
def _icon(r: search.Result) -> str:
    return icons.md(ICONS["volunteer" if r.volunteer else r.kind])


def _opens(r: search.Result, viewer: search.Viewer) -> bool:
    """Whether picking it opens something: a booking, a person's schedule, a day, Who's free, or some bookings."""
    if r.kind in ("booking", "date", "free"):
        return True
    if r.kind == "person" and not r.volunteer:
        return True
    if r.kind == "person" and viewer.role in search.PERSONAL and r.key == viewer.staff_id:
        return True  # yourself: My schedule
    return bool(r.event_ids)


def _row(i: int, r: search.Result, viewer: search.Viewer, today) -> None:
    if not _opens(r, viewer):  # nothing to open: the answer is the row itself
        name = "volunteer" if r.volunteer else r.kind
        st.markdown(f"<div class='rb-find-still'>{icons.icon(ICONS[name])}<span><strong>{html.escape(r.title)}"
                    f"</strong>{html.escape(r.what)} · {html.escape(r.detail)}</span></div>", unsafe_allow_html=True)
        return
    # "Camps/Community/Education" may wrap after a slash, never mid-word (ui.soft_breaks).
    label = ui.soft_breaks(f"**{ui._md(r.title)}** {ui._md(r.what)} · {ui._md(r.detail)}", mark=ui.ZWSP)
    st.button(label, key=f"rb_find_r{i}_{ui.wkey(r.kind, r.key, r.day)}", icon=_icon(r), width="stretch",
              on_click=_pick, args=(r, viewer, today), help=_hint(r, viewer))


def _hint(r: search.Result, viewer: search.Viewer) -> str:
    if r.kind == "booking":
        return "Open its details"
    if r.kind == "date":
        return "Open this day on Home"
    if r.kind == "free":
        return "Open Who's free on Open needs"
    if r.kind == "person" and (not r.volunteer or r.key == viewer.staff_id):
        return "Open their schedule" if r.key != viewer.staff_id else "Open your schedule"
    return "Open these bookings"


def _pick(r: search.Result, viewer: search.Viewer, today) -> None:
    """What a click on a result opens (a callback). A booking's details open in the box's own run (_find); a
    day or a person switches page right here, so the click's run stops before it draws and the next page is the
    only one drawn."""
    if r.kind == "booking":
        ui.open_details(r.event_ids, PAGE, r.title)
    elif r.kind == "date":
        ui.set_day(r.day)
        _go("home")
    elif r.kind == "free":  # Who's free on that day, on the program it named (its Program list keeps it)
        from .. import needs as needs_mod
        ui.set_day(r.day)
        st.session_state[FREE_CODE] = r.program or needs_mod.ANY_PROGRAM
        st.session_state[FREE_SEEN] = list(viewer.programs)
        _go("needs", {"tab": "free", "day": r.day.isoformat()})
    elif r.kind == "person" and (not r.volunteer or r.key == viewer.staff_id):
        if viewer.role not in search.PERSONAL:
            st.session_state["my_person"] = r.key  # My schedule's "Whose schedule"
        ui.set_day(r.day or today)
        _go("my")
    elif r.event_ids:
        ui.open_details(r.event_ids, PAGE, r.heading or r.title)


def _go(page: str, params: dict | None = None) -> None:
    if ui.PAGES.get(page) is not None:  # (a page the menu doesn't have stays put)
        st.switch_page(ui.PAGES[page], **({"query_params": params} if params else {}))


# ---------------------------------------------------------------------------
# Before you type, and when nothing matches
# ---------------------------------------------------------------------------
def _fill(text: str) -> None:
    st.session_state[KEY] = text


def _examples(texts: list[str], heading: str) -> None:
    if not texts:
        return
    ui.section(heading)
    with st.container(key="rb_find_examples", horizontal=True, gap="small"):
        for i, text in enumerate(texts):
            st.button(text, key=f"rb_find_ex{i}", icon=SEARCH_ICON, on_click=_fill, args=(text,))


def _personal_tip(viewer: search.Viewer) -> str:
    """What a staff member or a volunteer can find: themselves only when Roundup knows who they are (not, say,
    someone signed in with an address that isn't on the shared calendars)."""
    if viewer.staff_id:
        return "You can find yourself, your own bookings, and any horse, room, vehicle or day."
    return "You can find any horse, room, vehicle or day."


def _date_hint(today: date, covered: tuple[date, date] | None) -> str:
    """A date to suggest typing, as a person would ("12/21"): a week from today, kept inside the days the data
    covers."""
    day = today + timedelta(days=7)
    if covered is not None:
        day = min(max(day, covered[0]), covered[1])
    return f"{day.month}/{day.day}"


def _what_you_find(viewer: search.Viewer, hint: str) -> None:
    if viewer.role in search.PERSONAL:
        st.caption(f"{_personal_tip(viewer)} Try \"tomorrow\", \"Saturday\", \"next week\" or a date like {hint}.")
    else:
        st.caption(f"Add a day or a week to any search to see just those days: \"tomorrow\", \"Saturday\", {hint} "
                   "or \"next week\". A program code such as \"IC\" works too.")


def _nothing(query: str, viewer: search.Viewer, examples: list[str], hint: str) -> None:
    st.markdown(f"<div class='rb-empty-state'>{icons.icon('info')}<span>Nothing matches "
                f"“{html.escape(query)}”.</span>{barncat.spot('find_nothing')}</div>", unsafe_allow_html=True)
    personal = viewer.role in search.PERSONAL
    if search.has_initials(query):
        tips = "Riders and participants are never searched. Try the instructor, the horse or the program instead."
    elif personal:  # they find no colleague by design, so "Check the spelling" would only mislead
        tips = f"Try fewer words, or a day: \"tomorrow\", \"Saturday\" or {hint}."
    else:
        tips = ("Check the spelling, or try fewer words or the start of a name (\"scou\" finds Scout). "
                f"A day works too: \"tomorrow\", \"Saturday\" or {hint}.")
    if personal:
        tips = _personal_tip(viewer) + " " + tips
    # Who's free is for the roles that plan: a staff member or a volunteer can't assign anyone (owner, Dec 27, 2026).
    free = not personal and ui.PAGES.get("needs") is not None
    if free:
        tips += " Looking for who could cover? Type “free” and a day: “free Saturday”."
    st.caption(tips)
    if free:  # Who's free on the day shown, the first of My programs
        st.page_link(ui.PAGES["needs"], label="See who's free", icon=":material/person_search:",
                     query_params={"tab": "free"})
    _examples(examples, "Or try one of these")
