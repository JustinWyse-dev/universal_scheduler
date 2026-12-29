"""Fill this booking, one pop-up (views/fill.py, Wave 16): a top line that names the booking, its time and the need;
three pick cards with role, where they are then and hours this week; "✓ Picked" in words; the picked person's day
beside them; a footer that stays on screen (Assign and publish, Save as a draft, Cancel; a conflict saves only as a
draft); More people and Left out folded; a done line with no offers, "Back to To do" only from To do, "Draft saved"
for a draft; a ski sheet lesson's picks from its lists, never one that breaks a must-rule, ending "Write it on the
ski sheet too."; and a program manager's volunteer spot asked of the volunteer team with one button.

Invented data only: the committed sample, data/raw/ pointed at an empty folder, the clock pinned to Wednesday,
December 16, 2026 at 7 AM (tests/test_fill.py's fixture). Bookings and people are found by what they are."""
from __future__ import annotations

import re

import pandas as pd
from streamlit.testing.v1.element_tree import Block

from roundup import fixes, people, readiness, skicover, store
from roundup import store as rstore
from roundup.views import assign, fill, offer

from .test_fill import (PM, TODAY, _assign_state, _away, _dialogs, _planned, _said, _short, _text,  # noqa: F401
                        pinned)
from .test_pages import errors, open_as


def _open(monkeypatch, page: str = "calendar", role: str = PM, **more):
    ctx = _planned(role)
    ev, need = _away(ctx)
    at = open_as(monkeypatch, page, role, {"day": TODAY.isoformat()},
                 _rb_assign=_assign_state(ev, need, page, **more))
    assert errors(at) == []
    [box] = _dialogs(at)
    return ctx, ev, need, at, box


def _block(node, word: str):
    """The container whose key holds `word` (st.container(key=...)), searched under `node`."""
    for child in getattr(node, "children", {}).values():
        if isinstance(child, Block) and word in str(getattr(child.proto, "id", "")):
            return child
        found = _block(child, word)
        if found is not None:
            return found
    return None


def _cards(box) -> list[str]:
    return [_text(m.value) for m in box.markdown if "rb-fill-row" in m.value]


# a. The top line ---------------------------------------------------------------------------------------------------
def test_a_top_line_names_the_booking_its_time_and_the_need_in_one_line(monkeypatch):
    ctx, ev, need, at, box = _open(monkeypatch)
    away = _short(ctx, need["replaces"])
    [top] = [_text(m.value) for m in box.markdown if "rb-fill-top" in m.value]
    assert top.startswith(_text(readiness.named_title(ev) or ev["title"]))
    assert _text(assign.when(ev)) in top
    assert top.endswith(f"✕ No instructor: {away} is on time off then.")
    said = _said(box)
    assert "Pick who takes" not in said and "Needs an instructor" not in said  # the old heading and its ask
    assert said.count(_text(assign.when(ev))) == 1  # the time once, never again in the done line or a card


# b. Three cards ----------------------------------------------------------------------------------------------------
def test_b_three_cards_with_best_fit_role_state_and_hours_this_week(monkeypatch):
    ctx, ev, need, at, box = _open(monkeypatch)
    cards = _cards(box)
    found = fill.picks(ctx, ev, need)
    assert 2 <= len(cards) == len(found) <= fill.TOP
    assert len([c for c in cards if fixes.BEST_FIT in c]) == 1
    states = set(fill.STATE_WORDS.values())
    raw = [m.value for m in box.markdown if "rb-fill-row" in m.value]
    for card, html_card, c in zip(cards, raw, found):
        assert card.startswith(c["name"])
        # A person as the rest of the pop-up names them ("Isle S."), the full name only on hover (cp3a #5).
        assert c["name"] == _short(ctx, c["value"]) and c["full"] != c["name"]
        assert f"title='{c['full']}'" in html_card and c["full"] not in _text(html_card)
        assert c["role_words"] and _text(c["role_words"]) in card
        assert any(s in card for s in states), card
    # Hours to the quarter in words ("8¾ of 41 h"), never a decimal, as the Team day's and Needs you today's bars.
    q = "[0-9]*[\u00bc\u00bd\u00be]?"
    hours = [c for c in cards if re.search(rf"{q} (of {q} )?h this week", c)]
    assert hours, cards
    assert all(re.search(rf"^{q} of {q} h this week$", fill.hours_words(ctx, c)) for c in found
               if c.get("limit") and c.get("hours") is not None)
    assert not any(re.search(r"\d\.\d", fill.hours_words(ctx, c)) for c in found)


# c. Picked, and the footer --------------------------------------------------------------------------------------
def test_c_picked_in_words_and_the_footer_holds_publish_draft_and_cancel(monkeypatch):
    ctx, ev, need, at, box = _open(monkeypatch)
    key = fill.form_key(ev["event_id"])
    assert _said(box).count(fill.PICKED) == 1
    assert not [b for b in box.button if b.label == "Pick" and b.disabled]  # chosen, not unavailable
    footer = _block(box, "rb_fill_footer")
    assert footer is not None
    assert [b.label for b in footer.button] == ["Assign and publish", "Save as a draft", "Cancel"]
    assert footer.button(key=f"{key}-publish").proto.type == "primary"
    footer.button(key=f"{key}-cancel").click().run()
    assert errors(at) == [] and _dialogs(at) == [] and "_rb_assign" not in at.session_state


# d. A pick that breaks a conflict ---------------------------------------------------------------------------------
def test_d_a_pick_that_breaks_a_conflict_saves_only_as_a_draft_with_the_rule_in_words(monkeypatch):
    real = fill._judge

    def clashing(ctx, ev, need, found):
        out = []
        for c in real(ctx, ev, need, found):
            hit = pd.DataFrame([{"rule": "Double-booked", "rule_id": "staff_double_booked", "severity": "conflict",
                                 "message": "On two bookings at once.", "recommendation": "Pick someone else."}])
            out.append({**c, "new": hit, "conflict": True, "breaks": ("Double-booked",)})
        return out
    monkeypatch.setattr(fill, "_judge", clashing)
    ctx, ev, need, at, box = _open(monkeypatch)
    key = fill.form_key(ev["event_id"])
    footer = _block(box, "rb_fill_footer")
    assert [b.label for b in footer.button] == ["Save as a draft anyway", "Cancel"]
    assert not [b for b in box.button if b.key == f"{key}-publish"]
    said = _said(box)
    assert "Breaks Double-booked: a conflict." in said
    assert "Breaks: Double-booked (a conflict)." in said


# e. The done line after a publish -------------------------------------------------------------------------------
def test_e_done_line_says_filled_offers_nothing_and_back_to_to_do_only_from_to_do(monkeypatch):
    ctx, ev, need, at, box = _open(monkeypatch)
    key = fill.form_key(ev["event_id"])
    assert [e for e in box.expander if str(e.label).startswith("Nobody right?")]  # the offer, before a fill
    box.button(key=f"{key}-publish").click().run()
    assert errors(at) == []
    [box] = _dialogs(at)
    said = _said(box)
    assert re.search(r"✓ Filled · .+ takes .+'s place", said)
    assert not [e for e in box.expander if str(e.label).startswith("Nobody right?")]
    assert not [b for b in box.button if "Offer" in b.label or b.label == rstore.ASK_TEAM]
    labels = [p.proto.label for p in box.get("page_link")] + [b.label for b in box.button]
    assert "Back to To do" not in labels
    assert _block(box, "rb_fill_footer") is None  # nothing left to pick: no footer
    # Opened from To do: the done line takes them back there.
    store.reset_demo_store()
    ctx, ev, need, at, box = _open(monkeypatch, back=fill.BACK_TODO)
    box.button(key=f"{key}-publish").click().run()
    assert errors(at) == []
    [box] = _dialogs(at)
    assert "Back to To do" in [p.proto.label for p in box.get("page_link")]


# f. A draft -----------------------------------------------------------------------------------------------------
def test_f_save_as_a_draft_says_draft_saved_and_reviews_it_on_assignments(monkeypatch):
    ctx, ev, need, at, box = _open(monkeypatch)
    key = fill.form_key(ev["event_id"])
    db = at.session_state["_rb_store_sample"]
    box.button(key=f"{key}-add").click().run()
    assert errors(at) == []
    assert db.rows("assignments").iloc[-1]["status"] == store.DRAFT
    [box] = _dialogs(at)
    said = _said(box)
    assert re.search(r"✎ Draft saved · .+ on it in .+'s place", said)
    assert "✓ Filled" not in said and fill.PICKED not in said  # a draft ends the picks
    assert "Review it on Assignments" in [p.proto.label for p in box.get("page_link")]
    assert box.button(key=f"{key}-undo").label == "Undo"


# g. A ski sheet lesson ------------------------------------------------------------------------------------------
def _ski_lesson(ctx) -> tuple[dict, dict]:
    ski = skicover.inputs(ctx.snap)
    for ev in ctx.snap.events.sort_values("start").to_dict("records"):
        if pd.Timestamp(ev["start"]).date() < TODAY or not skicover.is_sheet_lesson(ev, ski):
            continue
        for n in fill.needs_here(ctx, ev):
            if n["kind"] == "instructor":
                return ev, n
    raise AssertionError("the sample plants a ski sheet lesson with no instructor from today on")


def test_g_ski_lesson_picks_come_from_its_lists_never_a_must_rule_breaker_and_say_write_it_on_the_sheet(monkeypatch):
    ctx = _planned()
    ev, need = _ski_lesson(ctx)
    plain = fill._gather(ctx, ev, need, "", "")
    assert plain["picks"] and all(c["group"] in fill.SKI_GROUPS.values() for c in plain["picks"])
    first = plain["picks"][0]["value"]
    real = assign._with_ski_rules

    def breaks_for_first(c, e, row, new):  # the first pick isn't on that day's grid (AUD-09, a must-rule)
        new = real(c, e, row, new)
        if row["value"] != first:
            return new
        hit = pd.DataFrame([{"rule": "On the grid", "rule_id": "ski_aud_09", "severity": "conflict",
                             "message": "Not on that day's grid.", "recommendation": "Put them on the grid first."}])
        return pd.concat([new, hit], ignore_index=True) if new is not None and not new.empty else hit
    monkeypatch.setattr(assign, "_with_ski_rules", breaks_for_first)
    found = fill._gather(ctx, ev, need, "", "")
    assert first not in [c["value"] for c in found["picks"]]
    [left] = [c for c in found["left"] if c["value"] == first]
    assert left["state"] == "Breaks On the grid" and "grid" in left["why"]
    # Picked by name (an Assign beside it), they stay the pick: the manager asked for them.
    assert found and fill._gather(ctx, ev, need, first, "")["picks"][0]["value"] == first
    done = {"kind": "staff", "value": plain["picks"][-1]["value"], "replaces": "", "published": True}
    words = fill.done_words(ctx, ev, done)
    assert words.startswith("✓ Done: ") and words.endswith(fill.SKI_TAIL)
    name = people.short_name(ctx.staff_name(done["value"]))
    assert f"{name} teaches " in words and "'s lesson, " in words


# h. A program manager's volunteer spot: one Ask button ------------------------------------------------------------
def test_h_program_managers_volunteer_spot_is_one_ask_the_volunteer_team_button(monkeypatch):
    ctx = _planned()
    ev = next(e for e in ctx.snap.events.sort_values("start").to_dict("records")
              if pd.Timestamp(e["start"]).date() >= TODAY and fill.fillable(ctx, e)
              and fill.volunteers_needed(e) and not fill.needs_here(ctx, e) and not readiness.named_title(e) == "")
    at = open_as(monkeypatch, "calendar", PM, {"day": TODAY.isoformat()},
                 _rb_assign={"event_id": ev["event_id"], "kind": "staff", "replaces": "", "why": "",
                             "page": "calendar", "pick": "", "hit": ""})
    assert errors(at) == []
    [box] = _dialogs(at)
    asks = [b for b in box.button if b.label == rstore.ASK_TEAM]
    assert len(asks) == 1
    assert not [e for e in box.expander if "volunteers free then" in str(e.label)]
    assert offer.asked_words(6, "volunteers") == "6 volunteers" and offer.asked_words(1, "staff") == "1 person"
    assert offer.asked_words(2, "instructor") == "2 people"
