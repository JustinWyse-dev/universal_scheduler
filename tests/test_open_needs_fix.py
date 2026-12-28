"""Open needs leads with the fix (Wave 17, roundup/views/needs.py): the title says its range, one row of chips counts
the kinds of need and filters the list, a How soon line counts by when, each need names its best fit with Assign
(Fill this booking with that person picked), ?ids= lists only the bookings To do sent, Who's free opens on the next
block that needs someone and says so when nothing in the block does, and Leadership's programs come worst first,
folded past five needs.

Invented data only: the committed sample, on its own dates (tests/conftest.py turns following today off), with the
clock pinned at 7 AM on Wednesday, December 16, 2026."""
from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import config as C
from roundup import data, needs, people, seats, ui
from roundup.views import needs as page

from .test_pages import RUNNER, errors

NOW = datetime(2026, 12, 16, 7, 0)
TODAY = NOW.date()
PM, LEAD, STAFF = "Program manager", "Leadership", "Staff member"


@pytest.fixture
def run(monkeypatch, tmp_path):
    """Open needs (or another page) as a "View as" role, on the invented sample, at NOW."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)

    def go(role, query=None, state=None, page_="needs"):
        monkeypatch.setenv("ROUNDUP_TEST_PAGE", page_)
        at = AppTest.from_file(RUNNER, default_timeout=180)
        at.session_state["view_role"] = role
        for k, v in (state or {}).items():
            at.session_state[k] = v
        for k, v in (query or {}).items():
            at.query_params[k] = v
        at.run()
        assert errors(at) == []
        return at
    yield go
    from roundup import store
    store.reset_demo_store()  # the shared store every visitor uses: as the next test expects it


def _text(node) -> str:
    raw = " ".join([m.value for m in node.markdown] + [c.value for c in node.caption])
    return html.unescape(re.sub(r"<[^>]+>", " ", raw)).replace(ui.NBSP, " ")


def _tab(at, label: str):
    return next(t for t in at.tabs if t.label == label)


def _h1(at) -> str:
    found = [m.value for m in at.markdown if "<h1" in m.value]
    assert found, "no title"
    shown = re.sub(r"<span class=.rb-sr.>.*?</span>", "", found[0])  # the page's name for screen readers
    return html.unescape(re.sub(r"<[^>]+>", "", shown)).replace(ui.NBSP, " ")


def _cards(node) -> list[str]:
    """The need cards' words, in order."""
    return [html.unescape(re.sub(r"<[^>]+>", " ", m.value)).replace(ui.NBSP, " ")
            for m in node.markdown if "class='rb-need rb-need-" in m.value]


def _kinds(node) -> list[str]:
    """Each card's mark words ('No instructor', 'Needs 1 more staff', ...)."""
    return [re.search(r"rb-st rb-st-\w+'><span aria-hidden='true'>[^<]*</span>(.*?)</span>", m.value).group(1)
            .replace(ui.NBSP, " ").strip() for m in node.markdown if "class='rb-need rb-need-" in m.value]


# ---------------------------------------------------------------------------
# a. The title says its range
# ---------------------------------------------------------------------------
def test_the_title_says_the_range_it_lists(run):
    at = run(PM)
    assert _h1(at).startswith("Open needs · next 14 days")
    at.segmented_control(key="needs_span").set_value("This week").run()
    assert errors(at) == [] and _h1(at).startswith("Open needs · this week")
    at.segmented_control(key="needs_span").set_value("The day").run()
    assert errors(at) == [] and _h1(at).startswith("Open needs · today")
    assert page.range_words("Next 14 days", TODAY + timedelta(days=1), TODAY) == "Thu Dec 17 to Wed Dec 30"
    assert page.range_words("The day", TODAY + timedelta(days=1), TODAY) == "Thu Dec 17"
    # A date in the title never splits across two lines (a phone wrapped "Wed" from "Dec 30").
    nb = ui.NBSP
    assert page.title_words("Next 14 days", TODAY + timedelta(days=1), TODAY) == \
        f"Open needs{nb}· Thu{nb}Dec{nb}17 to Wed{nb}Dec{nb}30"


# ---------------------------------------------------------------------------
# b. One row of chips filters the list; no "Kinds of need" widget
# ---------------------------------------------------------------------------
def test_one_chip_row_counts_the_kinds_and_filters_the_list(run):
    at = run(PM, state={"view_depts": []})  # every program
    at.selectbox(key="needs_dept").set_value("All programs").run()
    assert errors(at) == []
    assert not [p for p in at.pills if p.label == "Kinds of need"]
    chips = at.pills(key=f"{page.CHIPS}_pick")
    assert chips.options and chips.options[0].startswith("✕")  # no instructor first, in red's mark
    tab = _tab(at, "What needs people")
    every = _kinds(tab)
    assert "No instructor" in every and len(set(every)) > 1  # the sample has more than one kind in two weeks
    # The chip's count is the bookings it lists.
    label = page.chip_label("instructor", len({c for c in _cards(tab) if "No instructor" in c}))
    assert label.startswith("✕")
    chips.set_value(["instructor"]).run()
    assert errors(at) == []
    only = _kinds(_tab(at, "What needs people"))
    assert only and set(only) == {"No instructor"}
    # A kind with nothing is quiet words, never a chip.
    assert page.chip_label("horse", 0) == f"!{ui.NBSP}0 need a horse"


# ---------------------------------------------------------------------------
# c. How soon adds up to the list
# ---------------------------------------------------------------------------
def test_how_soon_counts_add_up_to_the_list(run):
    at = run(PM, state={"view_depts": []})
    at.selectbox(key="needs_dept").set_value("All programs").run()
    tab = _tab(at, "What needs people")
    line = re.search(r"How soon: (.*?)(?:  |$)", _text(tab))
    assert line, _text(tab)[:400]
    counts = dict(re.findall(r"(Today|Tomorrow|In 2 to 7 days|Later) (\d+)", line.group(1)))
    assert list(counts) == list(seats.SOON)
    assert sum(int(n) for n in counts.values()) == len(_cards(tab)) > 0
    # Each part stays whole on a phone: never "In 2 to 7" at a line's end with "days 0" under it.
    raw = next(m.value for m in tab.markdown if "rb-needs-soon" in m.value)
    assert ui.NBSP.join(("In", "2", "to", "7", "days", "")) in raw


# ---------------------------------------------------------------------------
# d. Each need names its best fit, and Assign opens Fill this booking with that person picked
# ---------------------------------------------------------------------------
def test_a_need_names_its_best_fit_and_assign_opens_the_pop_up_on_them(run):
    from roundup.views import assign
    at = run(PM)
    tab = _tab(at, "What needs people")
    fits = [c for c in _cards(tab) if "Best fit: " in c]
    assert fits, "a Recreation lesson with no instructor in the sample has someone free for it"
    assert re.search(r"Best fit: [A-Z][a-z]+ [A-Z]\. · (Instructor|Program specialist|Group facilitator|Manager|Intern)",
                     fits[0]), fits[0]
    assert re.search(r"\d+(\.\d)? (of \d+ )?h this week", fits[0])  # the hours bar's words
    go = next(b for b in tab.button if b.label == "Assign")  # the first card's (Who's free has its own)
    go.click().run()
    assert errors(at) == []
    asked = at.session_state[assign.ASSIGN]
    assert asked["page"] == "needs" and asked["pick"] and asked["back"] == ""
    staff = data.load_snapshot("sample").staff
    short = people.short_name(staff.set_index("staff_id").loc[asked["pick"], "name"])
    assert f"Best fit: {short}" in fits[0]  # the first card's Assign picks the person it names
    # Other choices: the same pop-up, nobody picked.
    at = run(PM)
    other = next(b for b in _tab(at, "What needs people").button if b.label == "Other choices")
    other.click().run()
    assert errors(at) == [] and at.session_state[assign.ASSIGN]["pick"] == ""


def _card_ids(node) -> list[str]:
    """The bookings the need cards open (each card's title is a button carrying its event id)."""
    out = []
    for m in node.markdown:
        if "class='rb-need rb-need-" in m.value:
            out += re.findall(r'&quot;ids&quot;: \[&quot;([^&]+)&quot;', m.value)[:1]
    return out


def test_after_assign_and_publish_the_need_leaves_the_list_and_nothing_is_offered(run):
    from roundup.views import assign, fill
    at = run(PM)
    tab = _tab(at, "What needs people")
    go = next(b for b in tab.button if b.label == "Assign")
    go.click().run()
    assert errors(at) == []
    eid, pick = at.session_state[assign.ASSIGN]["event_id"], at.session_state[assign.ASSIGN]["pick"]
    assert eid in _card_ids(_tab(at, "What needs people"))
    snap = data.load_snapshot("sample")
    short = people.short_name(snap.staff.set_index("staff_id").loc[pick, "name"])
    ev = snap.events.set_index("event_id").loc[eid]
    same_time = {e for e, s, f in zip(snap.events["event_id"], snap.events["start"], snap.events["end"])
                 if e != eid and s < ev["end"] and f > ev["start"]}
    [box] = list(at.get("dialog"))
    box.button(key=f"{fill.form_key(eid)}-publish").click().run()
    assert errors(at) == []
    [box] = list(at.get("dialog"))
    said = " ".join(m.value for m in box.markdown)
    assert "Filled" in said  # the pop-up's done line
    assert not [b for b in box.button if "Offer" in b.label or b.label == "Ask the volunteer team"]
    # The pop-up closed (its on_dismiss, assign._close_assign, then a run of the whole page): the list is drawn again
    # without that need, and nobody else's card names the person just assigned as its best fit for that time.
    at.session_state[assign.ASSIGN] = None
    at.run()
    assert errors(at) == [] and not list(at.get("dialog"))
    tab = _tab(at, "What needs people")
    assert eid not in _card_ids(tab)
    for i, card in zip(_card_ids(tab), _cards(tab)):
        if i in same_time:
            assert f"Best fit: {short} " not in card, card  # they're on the one just filled now


# ---------------------------------------------------------------------------
# e. ?ids= lists only those bookings
# ---------------------------------------------------------------------------
def test_ids_from_to_do_list_only_those_bookings(run, sample_snapshot):
    found = needs.open_needs(sample_snapshot.events, TODAY, TODAY + timedelta(days=13))
    staffing = found[found["kind"].isin(["instructor", "staff"])].drop_duplicates("event_id")
    a, b = staffing["event_id"].iloc[0], staffing["event_id"].iloc[-1]
    titles = set(staffing.set_index("event_id").loc[[a, b], "title"])
    at = run(LEAD, {"ids": f"{a},{b}"})
    assert _h1(at).startswith("Open needs · 2 from To do")
    tab = _tab(at, "What needs people")
    text = _text(tab)
    assert "The 2 from To do" in text
    assert len(_cards(tab)) >= 2 and titles
    shown = {m for m in re.findall(r'data-rb-open="([^"]+)"', " ".join(m.value for m in tab.markdown))}
    ids = {i for blob in shown for i in re.findall(r'&quot;ids&quot;: \[&quot;([^&]+)&quot;', blob)}
    assert ids == {str(a), str(b)}
    at.button(key=page.SHOW_ALL).click().run()
    assert errors(at) == [] and "from To do" not in _text(_tab(at, "What needs people"))
    assert _h1(at).startswith("Open needs · next 14 days")


# ---------------------------------------------------------------------------
# g. Who's free says when nothing in the block needs anyone, and names the next need
# ---------------------------------------------------------------------------
def test_whos_free_opens_on_the_next_block_that_needs_someone(run, sample_snapshot):
    at = run(PM)
    # The Pickleball group nobody teaches at 2:15 PM is Recreation's next need today: Who's free opens on its block.
    block = at.selectbox(key="free_block").value
    assert block.startswith("2:15")
    tab = _tab(at, "Who's free")
    assert [b for b in tab.button if b.label == "Assign"]
    text = _text(tab)
    assert any(w in text for w in page.FREE_STATE) and "h this week" in text
    # Another block with nothing needing anyone says so and names the next need.
    first = needs.time_blocks("Recreation")[0]
    at.selectbox(key="free_block").set_value(first["label"]).run()
    assert errors(at) == []
    text = _text(_tab(at, "Who's free"))
    assert "Nothing in Recreation needs anyone" in text and "Next: today, 2:15 PM" in text
    assert not [b for b in _tab(at, "Who's free").button if b.label == "Assign"]  # nothing then to assign to
    at.button(key="free_next_need").click().run()
    assert errors(at) == [] and at.selectbox(key="free_block").value.startswith("2:15")


def test_free_state_words_put_outside_usual_hours_last():
    free = pd.DataFrame([
        {"staff_id": "a", "status": needs.OFF_SHIFT, "usual": needs.USUAL_NO},
        {"staff_id": "b", "status": needs.BETWEEN, "usual": needs.USUAL_YES},
        {"staff_id": "c", "status": needs.AT_WORK, "usual": needs.USUAL_YES}])
    ordered = page.in_state_order(free)
    assert list(ordered["staff_id"]) == ["c", "b", "a"]
    assert [page.free_state(p) for p in ordered.to_dict("records")] == list(page.FREE_STATE)
    assert page.nothing_words("IC", pd.Timestamp("2026-12-16 09:00"), pd.Timestamp("2026-12-16 10:15")) == \
        "Nothing in Indoor Climbing needs anyone 9:00 AM to 10:15 AM."  # the program in full, never its code
    assert page.next_words({"start": pd.Timestamp("2026-12-30 14:15")}, date(2026, 12, 16)) == "Next: Wed Dec 30, 2:15 PM"


# ---------------------------------------------------------------------------
# Leadership: programs worst first, a program with more than five needs folded to its line
# ---------------------------------------------------------------------------
def test_leadership_sees_programs_worst_first_folded_past_five():
    rows = []
    for i in range(7):
        rows.append({"event_id": f"s{i}", "kind": "instructor", "department": "Ski & Snowboard"})
    rows += [{"event_id": "r1", "kind": "instructor", "department": "Recreation"},
             {"event_id": "r2", "kind": "volunteers", "department": "Recreation"},
             {"event_id": "e1", "kind": "staff", "department": "Equestrian"}]
    found = pd.DataFrame(rows)
    order = [p for p, _ in page.lead_order(found)]
    assert order == ["Ski & Snowboard", "Recreation", "Equestrian"]
    ski = dict(page.lead_order(found))["Ski & Snowboard"]
    assert page.lead_words("Ski & Snowboard", ski) == "Ski & Snowboard · 7 need an instructor"
    assert page.lead_words("Recreation", dict(page.lead_order(found))["Recreation"]) == \
        "Recreation · 1 needs an instructor · 1 needs people"
    assert len(ski) > page.LEAD_FOLD


def test_leaderships_list_comes_by_program(run):
    at = run(LEAD)
    tab = _tab(at, "What needs people")
    heads = [html.unescape(re.sub(r"<[^>]+>", "", m.value)) for m in tab.markdown if "rb-lead-head" in m.value]
    folded = [b.label for b in tab.button if str(b.key).startswith("needs-lead-show-")]
    assert heads or folded
    assert all(lab.endswith(" · Show") for lab in folded)


def test_on_a_phone_leaderships_first_need_comes_first_then_one_show_line(run, monkeypatch):
    """cp3a #48: fold lines pushed the first need below a phone's first screen. Now the worst program's first need
    comes first, then one line that shows the rest."""
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    at = run(LEAD)
    tab = _tab(at, "What needs people")
    cards = _cards(tab)
    assert len(cards) == 1, cards
    assert not [b for b in tab.button if str(b.key).startswith("needs-lead-show-")]
    more = [b for b in tab.button if b.key == "needs-lead-phone-more"]
    assert len(more) == 1 and more[0].label.startswith("Show ") and "more" in more[0].label
    heads = [html.unescape(re.sub(r"<[^>]+>", "", m.value)) for m in tab.markdown if "rb-lead-head" in m.value]
    assert len(heads) == 1
    first = cards[0]
    more[0].click().run()
    assert errors(at) == []
    tab = _tab(at, "What needs people")
    assert not [b for b in tab.button if b.key == "needs-lead-phone-more"]
    after = _cards(tab)
    assert len(after) > 1 and after[0] == first  # the first program stays open, its first need where it was
    one = pd.DataFrame([{"event_id": "a", "department": "Recreation", "kind": "instructor"}])
    assert page.phone_more_words(page.lead_order(one)) == ""
    two = pd.DataFrame([{"event_id": e, "department": d, "kind": "instructor"}
                        for e, d in (("a", "Recreation"), ("b", "Recreation"), ("c", "Equestrian"))])
    assert page.phone_more_words(page.lead_order(two)) == "Show 1 more need in Recreation and 1 more program"


# ---------------------------------------------------------------------------
# A staff member still gets Who could cover, names only; never a best fit
# ---------------------------------------------------------------------------
def test_a_staff_member_gets_who_could_cover_and_no_best_fit(run):
    at = run(STAFF, state={"view_depts": []})
    tab = _tab(at, "What needs people")
    assert not [c for c in _cards(tab) if "Best fit" in c]
    assert not [b for b in tab.button if b.label in ("Assign", "Other choices")]


# ---------------------------------------------------------------------------
# The day: its needs first, each numbered, then the program's staff lanes with the same numbers as pins
# ---------------------------------------------------------------------------
def test_the_day_lists_its_needs_first_then_the_staff_lanes_pinned_with_their_numbers(run):
    at = run(PM)
    at.segmented_control(key="needs_span").set_value("The day").run()
    assert errors(at) == []
    tab = _tab(at, "What needs people")
    values = [m.value for m in tab.markdown]
    cards = [i for i, v in enumerate(values) if "class='rb-need rb-need-" in v]
    lanes = [i for i, v in enumerate(values) if 'class="rb-td rb-td-' in v]
    assert cards and lanes, "Recreation has a lesson nobody teaches today"
    assert max(cards) < min(lanes)  # the fix first, the people who could fill it under it
    assert "aria-label='Number 1'" in values[cards[0]]  # each card's number is a pin on the lanes' bars
    assert f"Recreation team, {TODAY:%a %b} {TODAY.day}" in _text(tab)
