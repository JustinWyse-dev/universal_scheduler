"""Wave 22, the pop-ups: Who's free in the best fit's order, programs by name, Salesforce's time under When, the
volunteer ask in What to do, footers that stay on screen (Details, Offer, Ask; Fill's one row of short labels on a
phone or with extra-large text), Fill's top line for all-day and multi-day bookings, offers named in words and Assign
all's review saying why each person was chosen.

Invented data only: the committed sample, data/raw/ pointed at an empty folder, the clock pinned (tests/test_fill.py's
fixture: Wednesday, December 16, 2026 at 7 AM). Bookings and people are found by what they are, never by counting."""
from __future__ import annotations

import re
from datetime import date, datetime
from types import SimpleNamespace

import pandas as pd
import pytest
from streamlit.testing.v1.element_tree import Block

from roundup import config as C
from roundup import data, needs, offers, skicover, skidays, ui
from roundup import store as rstore
from roundup.views import callout, fill, offer
from roundup.views import needs as needs_view

from .conftest import WED, ev, events, person, staff_df
from .test_fill import PM, TODAY, _assign_state, _away, _dialogs, _planned, _text, pinned  # noqa: F401
from .test_pages import errors, open_as

CODE_ALONE = re.compile(r"\b[A-Z]{2,4} - ")  # "AR - Pat Group": a program's code where its name belongs


def _block(node, word: str):
    """The container whose key holds `word` (st.container(key=...)), searched under `node`."""
    for child in getattr(node, "children", {}).values():
        if isinstance(child, Block) and word in str(getattr(child.proto, "id", "")):
            return child
        found = _block(child, word)
        if found is not None:
            return found
    return None


def _in_order(node) -> list[str]:
    """Every element under `node` in the order drawn, each as its proto's text (a markdown's body, a button's or a
    page link's label)."""
    out = []
    for child in getattr(node, "children", {}).values():
        if isinstance(child, Block):
            out += _in_order(child)
        else:
            out.append(str(getattr(child, "proto", "")))
    return out


def _labels(node) -> list[str]:
    """The labels of the buttons and page links under `node`, in order, each once (a button with help is drawn
    once; its touch copy is the browser's)."""
    found = []
    for bit in _in_order(node):
        m = re.search(r'label: "([^"]*)"', bit)
        if m and m.group(1) not in found:
            found.append(m.group(1))
    return found


def _volunteer_booking(ctx: ui.Context) -> dict:
    """A booking from today on, not a ski sheet lesson, whose status is that it needs volunteers and whose spots can
    be offered: one with a program code in its title when the sample has one."""
    ski = skicover.inputs(ctx.snap)
    found, hidden = [], ctx.folded_ids
    for e in ctx.snap.events.sort_values(["start", "title"]).to_dict("records"):
        if pd.Timestamp(e["start"]).date() < TODAY or e["event_id"] in hidden:
            continue
        if ski is not None and skicover.is_sheet_lesson(e, ski):
            continue
        if ctx.status(e).rule_id == "need_volunteers" and any(k == "volunteers" for k, _ in offers.offerable(e)):
            found.append(e)
    assert found, "the sample has bookings that need volunteers"
    return next((e for e in found if " - " in str(e["title"])), found[0])


def _details(eid: str) -> dict:
    return {"_rb_dialog": {"ids": [eid], "page": "home", "heading": ""}}


# a. Who's free in the best fit's order --------------------------------------------------------------------------
def test_a_whos_free_goes_in_the_best_fits_order_interns_last_and_the_state_order_keeps_it():
    staff = staff_df(person("ivy", role="intern"), person("pia", role="program specialist"),
                     person("ian"), person("lea"), person("max"))
    levels = {"lea": C.INSTRUCTOR_LEVELS[-1], "max": C.INSTRUCTOR_LEVELS[0]}  # highest, lowest
    start, end = pd.Timestamp(f"{WED} 10:30"), pd.Timestamp(f"{WED} 11:45")
    free = needs.who_is_free(events(ev("x", staff=[])), staff, start, end, lesson=True, levels=levels)
    assert list(free["staff_id"]) == ["lea", "max", "ian", "pia", "ivy"]  # by level, none last; other staff; intern
    assert list(needs_view.in_state_order(free)["staff_id"]) == list(free["staff_id"])  # one state: kept
    plain = needs.who_is_free(events(ev("x", staff=[])), staff, start, end)
    assert list(plain["staff_id"]) != list(free["staff_id"])  # the default order is the old one (rank_key)
    from roundup import fixes
    assert fixes.role_words("intern", "", lesson=True) == "Intern · assists"


# b. A program by its name alone ---------------------------------------------------------------------------------
def test_b_program_label_is_the_name_without_its_code():
    assert needs.program_label("AR") == C.PROGRAMS["AR"]["name"]
    assert "(AR)" not in needs.program_label("AR")
    assert needs.program_label(needs.ANY_PROGRAM) == needs.ANY_PROGRAM


# c. Salesforce's time right under When --------------------------------------------------------------------------
def test_c_details_says_salesforces_time_right_under_when_only_where_it_differs(monkeypatch):
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 8, 7, 0))
    monkeypatch.setattr(data, "mountain_today", lambda: date(2026, 12, 8))
    snap = data.load_snapshot("sample")
    lessons = snap.events[(snap.events["source"] == "ski_schedule")
                          & (snap.events["event_type"] == "individual lesson")
                          & (snap.events["start"].dt.date == date(2026, 12, 8))].to_dict("records")
    lines = [(e, skidays.salesforce_line(e, snap)) for e in lessons]
    differs, line = next((e, w) for e, w in lines if w)
    agrees = next(e for e, w in lines if not w)
    at = open_as(monkeypatch, "home", PM, **_details(differs["event_id"]))
    assert errors(at) == []
    [box] = _dialogs(at)
    said = _text(" ".join(m.value for m in box.markdown))
    assert line in said and "In Salesforce" not in said  # a line of its own, with no label of its own
    drawn = _in_order(box)  # When's row (a pencil for a program manager), the line, then Where's row
    when = next(i for i, bit in enumerate(drawn) if "**When**" in bit or ">When<" in bit)
    sf = next(i for i, bit in enumerate(drawn) if "Salesforce says" in bit)
    where = next(i for i, bit in enumerate(drawn) if "**Where**" in bit or ">Where<" in bit)
    assert when + 1 == sf < where
    at =open_as(monkeypatch, "home", PM, **_details(agrees["event_id"]))
    [box] = _dialogs(at)
    assert "Salesforce says" not in _text(" ".join(m.value for m in box.markdown))


# d. The volunteer ask in What to do ("Ask the volunteer team to offer it") ------------------------------------
def test_d_details_asks_the_volunteer_team_in_what_to_do_before_the_facts(monkeypatch):
    target = _volunteer_booking(_planned(PM))
    at = open_as(monkeypatch, "home", PM, **_details(target["event_id"]))
    assert errors(at) == []
    [box] = _dialogs(at)
    drawn = _in_order(box)
    ask = next(i for i, bit in enumerate(drawn) if f'label: "{rstore.ASK_TEAM}"' in bit)  # its first one
    facts = next(i for i, bit in enumerate(drawn) if "data-part=\\'facts\\'" in bit or "data-part='facts'" in bit)
    assert ask < facts
    assert _labels(_block(box, "rb_dt_vol_ask_")) == [rstore.ASK_TEAM]  # in What to do, in the store's own words


# L4. The volunteer ask once, and no "Assign someone or something" ----------------------------------------------------
def _every_label(node) -> list[str]:
    """Every button's and page link's label under `node`, as often as drawn."""
    return [m.group(1) for bit in _in_order(node) for m in [re.search(r'label: "([^"]*)"', bit)] if m]


def test_l4_details_asks_the_volunteer_team_once_and_draws_no_generic_assign(monkeypatch):
    ctx = _planned(PM)
    target = _volunteer_booking(ctx)
    at = open_as(monkeypatch, "home", PM, **_details(target["event_id"]))
    assert errors(at) == []
    [box] = _dialogs(at)
    labels = _every_label(box)
    assert labels.count(rstore.ASK_TEAM) == 1, labels  # What to do's, never a second in the button row
    assert "Assign someone or something" not in labels, labels
    # A lodge stay that needs nothing keeps "Assign a room".
    stay = next((e for e in ctx.snap.events.sort_values("start").to_dict("records")
                 if e["event_type"] == "lodge stay" and pd.Timestamp(e["start"]).date() >= TODAY
                 and fill.fillable(ctx, e) and not fill.needs_here(ctx, e)), None)
    if stay is not None:
        at = open_as(monkeypatch, "home", PM, **_details(stay["event_id"]))
        assert errors(at) == []
        [box] = _dialogs(at)
        assert "Assign a room" in _every_label(box)


# e. Footers that stay on screen --------------------------------------------------------------------------------
def test_e_details_offer_and_ask_keep_their_buttons_in_a_footer(monkeypatch):
    target = _volunteer_booking(_planned(PM))
    at = open_as(monkeypatch, "home", PM, **_details(target["event_id"]))
    [box] = _dialogs(at)
    foot = _block(box, "rb_dt_footer_")
    assert foot is not None and _labels(foot), "Details' buttons are in its footer"
    for role, title in (("Volunteer team", "Offer"), (PM, "Ask the volunteer team")):
        at = open_as(monkeypatch, "needs", role, {"offer": target["event_id"]})
        assert errors(at) == []
        [box] = _dialogs(at)
        assert title in str(box.proto.dialog.title) or role == "Volunteer team"
        foot = _block(box, offer.FOOTER)
        assert foot is not None and _labels(foot), f"{role}: the pop-up's button is in its footer"


# f. Fill's top line for all-day and multi-day bookings ---------------------------------------------------------
def test_f_fill_top_line_says_all_day_and_from_one_day_to_another():
    stay = ev("Lodge stay · Sample Club", start="2026-12-19 00:00", end="2026-12-20 00:00", all_day=True,
              event_type="lodge stay", department="Lodge")
    top = fill.top_words(None, stay, None)
    assert top[1] == "Sat Dec 19 · All day" and "12:00 AM" not in " ".join(top)
    three = ev("Lodge stay · Sample Club", start="2026-12-19 00:00", end="2026-12-22 00:00", all_day=True,
               event_type="lodge stay", department="Lodge")
    assert fill.top_words(None, three, None)[1] == "Sat Dec 19 to Mon Dec 21"
    timed = ev("Lodge stay · Sample Club", start="2026-12-19 15:00", end="2026-12-21 11:00", event_type="lodge stay",
               department="Lodge")
    assert fill.when_words(timed) == "Sat Dec 19, 3:00 PM to Mon Dec 21, 11:00 AM"
    one = ev("AR - Pat Group", start=f"{WED} 10:30", end=f"{WED} 12:00")
    assert " to " not in fill.when_words(one) and "All day" not in fill.when_words(one)


# g. Offers named in words --------------------------------------------------------------------------------------
def test_g_the_offer_pop_up_and_shifts_you_offered_name_the_program_never_its_code(monkeypatch):
    target = _volunteer_booking(_planned(PM))
    at = open_as(monkeypatch, "needs", "Volunteer team", {"offer": target["event_id"]})
    assert errors(at) == []
    [box] = _dialogs(at)
    said = _text(" ".join(m.value for m in box.markdown)) + " " + " ".join(_labels(box))
    assert not CODE_ALONE.search(said), said
    shift = events(ev("AR - Pat Group", start=f"{WED} 10:30", end=f"{WED} 12:00")).iloc[0].to_dict()
    b = {"state": "open", "kind": "staff", "asked": ["ana", "ben"], "taken": [], "passed": [], "spots": 1}
    line = _text(offer.offer_line(SimpleNamespace(snap=SimpleNamespace(resources=None)), b, shift))
    assert "AR - " not in line and f"{C.PROGRAMS['AR']['name']} · Pat Group" in line


# h. Assign all's review says why ---------------------------------------------------------------------------------
def test_h_the_review_line_says_why_the_best_fit_was_chosen():
    shift = ev("AR - Pat Group", start="2026-12-17 09:00", end="2026-12-17 10:00")
    why = callout.fit_why({"why": "Instructor · Level 3 · at work and free · 3 of 41 hours this week"})
    line = callout.review_line({"who": "Sky L.", "ev": shift, "why": why, "new": None})
    assert why in line and line.endswith("breaks nothing")
    assert line.index("Sky L.") < line.index(why)


# i. Fill's footer on a phone with extra-large text: one row of short labels ------------------------------------
def test_i_fill_footer_on_a_phone_with_extra_large_text_is_one_row_of_short_labels(monkeypatch):
    monkeypatch.setattr(ui, "is_phone", lambda: True)
    monkeypatch.setattr(ui, "text_scale", lambda: 1.5)
    ctx = _planned(PM)
    target, need = _away(ctx)
    at = open_as(monkeypatch, "calendar", PM, {"day": TODAY.isoformat()},
                 _rb_assign=_assign_state(target, need, "calendar"))
    assert errors(at) == []
    [box] = _dialogs(at)
    row = _block(box, "rb_fill_footc_")
    assert row is not None, "the compact footer's one row"
    assert "HORIZONTAL" in str(row.proto.flex_container) or "direction: HORIZONTAL" in str(row.proto)
    labels = _labels(row)
    assert labels[-1] == fill.SHORT_CANCEL and labels[:2] in ([fill.SHORT_PUBLISH, fill.SHORT_DRAFT],
                                                              [fill.SHORT_DRAFT_ANYWAY])
    assert all(len(w) <= 10 for w in labels if w != fill.SHORT_DRAFT_ANYWAY)


@pytest.mark.parametrize("phone,scale,compact", [(False, 1.0, False), (True, 1.0, True), (False, 1.5, True)])
def test_i_compact_is_a_phone_or_extra_large_text(monkeypatch, phone, scale, compact):
    monkeypatch.setattr(ui, "is_phone", lambda: phone)
    monkeypatch.setattr(ui, "text_scale", lambda: scale)
    assert fill.compact() is compact
