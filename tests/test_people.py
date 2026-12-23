"""Who is teaching, volunteering and taking part (roundup/people.py). Invented names only."""
from __future__ import annotations

import pandas as pd

from roundup import people

STAFF = pd.DataFrame([
    {"staff_id": "sawyer-tamarack", "name": "Sawyer Tamarack", "role": "instructor"},
    {"staff_id": "blake-mesa", "name": "Blake Mesa", "role": "intern"},
    {"staff_id": "remy-aspen", "name": "Remy Aspen", "role": "volunteer"},
])
ROSTER = people.Roster.from_staff(STAFF)


def _ev(**kw):
    base = {"title": "AR - Sample Charter Academy", "event_type": "day group", "staff": [], "notes": "",
            "group_name": "", "booked": float("nan"), "capacity": float("nan"), "waitlisted": float("nan"),
            "status": "confirmed"}
    return {**base, **kw}


def test_invited_people_split_into_teaching_and_volunteering():
    w = people.who(_ev(staff=["sawyer-tamarack", "blake-mesa", "remy-aspen"]), ROSTER)
    assert w["teach"] == ["Sawyer T.", "Blake M. (intern)"]
    assert w["vol"] == ["Remy A."]


def test_note_lines_fill_in_when_nobody_is_invited():
    w = people.who(_ev(notes="Staff: Rowan, Sage | Interns/Volunteer: Blake, Hollis"), ROSTER)
    assert w["teach"] == ["Rowan", "Sage", "Blake (intern)"]
    assert w["vol"] == ["Hollis"]


def test_a_request_for_volunteers_reads_as_needed():
    w = people.who(_ev(notes="Interns/Volunteer: 4 volunteers needed"), ROSTER)
    assert w["vol"] == ["4 needed"]


def test_participants_are_initials_groups_or_counts_never_names():
    lesson = people.participants(_ev(title="PB - Q.M.", event_type="individual lesson"))
    assert lesson == ["Q.M."]
    assert people.participants(_ev(title="PB - lesson", event_type="individual lesson")) == ["1 participant"]
    group = people.participants(_ev(group_name="Sample Charter Academy"))
    assert group == ["Sample Charter Academy"]
    offering = people.participants(_ev(event_type="offering", booked=12.0, capacity=15.0, waitlisted=2.0))
    assert offering == ["12 of 15 +2 waitlist"]
    # A count alone says what it counts (Wave 13): "8 booked", or "about 8 people" for a group estimate.
    assert people.participants(_ev(booked=8.0)) == ["8 booked"]
    assert people.participants(_ev(booked=8.0, status="estimate")) == ["about 8 people"]
    assert people.participants(_ev(event_type="staff shift")) == []


def test_glance_is_short_and_never_names_again_whoever_the_title_names():
    """Shown after the title, glance never says again whom the title already names: a group (nor "group" in its
    place) or a lesson's initials (the owner, Dec 21: "Snowboard lesson · N.W. · Sawyer T. · N.W." is sloppy)."""
    ev = _ev(staff=["sawyer-tamarack", "remy-aspen"], group_name="Sample Charter Academy")
    text = people.glance(people.who(ev, ROSTER), ev["title"])
    assert text == "Sawyer T. · Vol: Remy A."
    lesson = _ev(title="PB - Q.M.", event_type="individual lesson", staff=["sawyer-tamarack"])
    assert people.glance(people.who(lesson, ROSTER), lesson["title"]) == "Sawyer T."
    for style in ("md", "html"):
        assert "Q.M." not in people.glance(people.who(lesson, ROSTER), lesson["title"], style=style), style
    # In any case; what the title doesn't say still shows ("12 of 15", "1 participant").
    seats = _ev(title="AR - sample charter academy", group_name="Sample Charter Academy", booked=12.0, capacity=15.0)
    assert people.glance(people.who(seats, ROSTER), seats["title"]) == "12 of 15"
    unnamed = _ev(title="PB - lesson", event_type="individual lesson", staff=["sawyer-tamarack"])
    assert people.glance(people.who(unnamed, ROSTER), unnamed["title"]) == "Sawyer T. · 1 participant"
    assert people.named_in("Q.M.", "PB - Q.M.") and not people.named_in("12 of 15", "AR - Sample")
    # A head count the title says ("2 riders") isn't said again; one it doesn't say is, whole: "12 riders" isn't 2.
    assert people.named_in("2", "Group lesson · 2 riders") and not people.named_in("2", "Group lesson · 12 riders")
    assert people.glance({"teach": ["Sawyer T."], "part": ["2"]}, "Group lesson · 2 riders") == "Sawyer T."
    assert people.glance({"teach": ["Sawyer T."], "part": ["2"]}, "Group lesson · 12 riders") == "Sawyer T. · 2"
    # With no title before it, nothing is said twice: everyone is listed.
    assert people.glance(people.who(lesson, ROSTER)) == "Sawyer T. · Q.M."
    many = {"teach": ["A", "B", "C", "D"], "vol": [], "part": []}
    assert people.glance(many) == "A, B +2"
    assert people.glance({"teach": ["A", "B"], "vol": ["C"], "part": ["D"]}, kinds=("teach",)) == "A, B"


def test_a_person_the_title_names_is_never_named_again_after_it():
    """Time off and on call name their person in the title, and the people after it named them a second time:
    "Glen Glissade OFF · Glen G." on Home's My day, the Calendar's boxes and hover text, Conflicts' lines and the
    program week cards (the review, Dec 21: 168 time-off and 28 on-call entries in the sample). A short name is
    named by its whole first name followed by a word starting with its initial, in any case. A first name alone
    may be someone else's ("Sam's birthday"), so it names nobody."""
    assert people.glance({"teach": ["Glen G."]}, "Glen Glissade OFF") == ""
    assert people.glance({"teach": ["Glen G."]}, "glen glissade · on call (flex)") == ""
    for style in ("md", "html"):
        assert people.glance({"teach": ["Glen G."]}, "Glen Glissade OFF", style=style) == "", style
    # Every kind of person on it: a volunteer, and an intern (who() marks them).
    assert people.glance({"vol": ["Glen G."]}, "Glen Glissade OFF") == ""
    assert people.glance({"teach": ["Blake M. (intern)"]}, "Blake Mesa OFF") == ""
    # Only whom the title names: anyone else on it still shows, and so does someone a title doesn't name.
    assert people.glance({"teach": ["Glen G.", "Sawyer T."]}, "Glen Glissade OFF") == "Sawyer T."
    assert people.glance({"teach": ["Glen G."]}, "Ski lesson") == "Glen G."
    assert people.glance({"teach": ["Sam R."]}, "Sam's birthday") == "Sam R."
    assert people.glance({"teach": ["Glen P."]}, "Glen Glissade OFF") == "Glen P."  # another initial
    assert people.glance({"teach": ["Sawyer T."]}, "Sawyerville Tour") == "Sawyer T."  # not the whole first name

    from roundup import readiness

    from .conftest import ev, events

    def booking(title, **kw):
        return events(ev(title, "2026-12-09 00:00", "2026-12-10 00:00", location="The Ranch", **kw)).iloc[0].to_dict()

    # Home's My day and the Calendar's boxes (readiness.card_bits): the entry and its place, the name once.
    for title, kind in (("Sawyer Tamarack OFF", "time off"), ("Sawyer Tamarack · on call (flex)", "on call")):
        entry = booking(title, event_type=kind, all_day=True, staff=["sawyer-tamarack"])
        assert readiness.card_bits(entry, people.who(entry, ROSTER), readiness.status_of(entry)) == [title, "The Ranch"]
    # A volunteer the title names is still counted, never named again.
    off = booking("Remy Aspen OFF", event_type="time off", all_day=True, staff=["remy-aspen"])
    bits = readiness.card_bits(off, people.who(off, ROSTER), readiness.status_of(off), vol_names=True)
    assert bits == ["Remy Aspen OFF", "1 volunteer", "The Ranch"]
    # Someone the title names still teaches it: their name isn't said again, and the card says "No instructor" only
    # as its status does (here they're on time off), never the empty slot's loud NO INSTRUCTOR.
    lesson = booking("Private lesson · Sawyer Tamarack", event_type="individual lesson", staff=["sawyer-tamarack"],
                     staff_roles=["instructor"])
    st = readiness.status_of(lesson, away=lambda sid, day: True)
    assert st.key == readiness.NO_INSTRUCTOR
    bits = readiness.card_bits(lesson, people.who(lesson, ROSTER), st)
    assert "✕ No instructor" in bits and "✕ NO INSTRUCTOR" not in bits and "Sawyer T." not in bits
    # Nobody on it at all: the loud empty slot, as before.
    nobody = booking("Private lesson", event_type="individual lesson", notes="NOT STAFFED")
    assert "✕ NO INSTRUCTOR" in readiness.card_bits(nobody, people.who(nobody, ROSTER), readiness.status_of(nobody))


def test_glance_draws_icons_never_emoji():
    w = {"teach": ["Sawyer T."], "vol": ["2 needed"], "part": ["Q.M."]}
    md = people.glance(w, style="md")
    assert md == ":material/co_present: Sawyer T. · :material/volunteer_activism: 2 needed · :material/groups: Q.M."
    html = people.glance(w, style="html")
    assert "rb-ms" in html and "Teaching: " in html and "Volunteering: " in html and "Participating: " in html
    for text in (people.glance(w), md, html, people.LEGEND, people.LEGEND_MD):
        assert not any(ord(ch) >= 0x1F000 for ch in text), text


def test_worded_names_each_mark():
    w = {"teach": ["Sawyer Tamarack"], "vol": ["2 needed"], "part": ["Q.M."]}
    assert people.worded(w) == [("Teaching", "Sawyer Tamarack"), ("Volunteering", "2 needed"),
                                ("Participating", "Q.M.")]


def test_the_word_for_the_people_on_it_fits_the_event():
    """People at a meeting are "Attending", on a shift or a duty "On it", on time off "Away": only a lesson,
    program or training is "Teaching". The legend keeps the general words."""
    assert people.teach_word("individual lesson") == "Teaching"
    assert people.teach_word("session") == "Teaching" and people.teach_word("camp") == "Teaching"
    assert people.teach_word("training") == "Teaching"
    assert people.teach_word("meeting") == "Attending"
    assert people.teach_word("time off") == "Away"
    for shift in ("staff shift", "MOD", "on call", "vehicle", "duty", "", None):
        assert people.teach_word(shift) == "On it", shift
    w = {"teach": ["Sawyer Tamarack", "Blake Mesa (intern)"], "vol": [], "part": []}
    assert people.worded(w, "meeting") == [("Attending", "Sawyer Tamarack, Blake Mesa (intern)")]
    assert people.worded(w, "day group") == [("Teaching", "Sawyer Tamarack, Blake Mesa (intern)")]
    said = people.glance(w, style="html", event_type="meeting")
    assert "Attending: " in said and "Teaching" not in said
    assert "Teaching: " in people.glance(w, style="html")  # no event known: the general word
    assert people.LEGEND == "teaching · volunteering · participating"


def test_glance_names_volunteers_only_where_names_may_show():
    """Home's timeline, Conflicts' lines and the program week cards (ui.glance) name a volunteer by first name and
    initial only where the rules allow it (ctx.volunteer_names_ok); otherwise they count: "2 volunteers"."""
    from types import SimpleNamespace

    from roundup import ui
    w = {"teach": ["Sawyer T."], "vol": ["Remy A.", "Hollis"], "part": []}
    assert people.glance(w) == "Sawyer T. · Vol: Remy A., Hollis"
    assert people.glance(w, vol_names=False) == "Sawyer T. · 2 volunteers"
    assert people.glance({"vol": ["Remy A."]}, vol_names=False) == "1 volunteer"
    asked = {"teach": [], "vol": ["Remy A.", "3 needed"], "part": []}
    assert people.glance(asked, vol_names=False) == "1 volunteer, 3 needed"
    assert people.glance({"vol": ["3 needed"]}, vol_names=False) == "Vol: 3 needed"  # a count either way
    md = people.glance(w, style="md", vol_names=False)
    html = people.glance(w, style="html", vol_names=False)
    assert md.endswith(":material/volunteer_activism: 2 volunteers") and "2 volunteers</span>" in html
    assert "Volunteering: " not in html  # "2 volunteers" says what it counts
    for said in (md, html):
        assert "Remy" not in said and "Hollis" not in said

    ev = _ev(staff=["sawyer-tamarack", "remy-aspen"], notes="Interns/Volunteer: Hollis")
    for names_ok, seen in ((True, "Sawyer T. · Vol: Remy A., Hollis"), (False, "Sawyer T. · 2 volunteers")):
        ctx = SimpleNamespace(roster=ROSTER, volunteer_names_ok=names_ok)
        assert ui.glance(ev, ctx) == seen
        assert ("Remy" in ui.glance(ev, ctx, style="html")) is names_ok
        assert ("Remy" in ui.glance(ev, ctx, style="md")) is names_ok


# ---------------------------------------------------------------------------
# Notes tell the truth about what was changed in Roundup (shown_notes with the plans)
# ---------------------------------------------------------------------------
def _plans(*rows: dict):
    from roundup import planning
    return planning.Plans(assignments=pd.DataFrame(
        [{"id": i, "status": "published", "created_by_role": "Program manager", "replaces": "", **r}
         for i, r in enumerate(rows, start=1)]))


def test_a_staff_line_says_who_replaced_someone_in_roundup():
    from roundup import planning
    staff = pd.DataFrame([*STAFF.to_dict("records"), {"staff_id": "wren-gale", "name": "Wren Gale", "role": "instructor"},
                          {"staff_id": "rowan-drift", "name": "Rowan Drift", "role": "instructor"},
                          {"staff_id": "emery-pike", "name": "Emery Pike", "role": "instructor"}])
    roster = people.Roster.from_staff(staff)
    ev = _ev(event_id="g", staff=["wren-gale", "sawyer-tamarack"], notes="Staff: Rowan, Sawyer | Lesson Time: 9:00am",
             tags=[f"{planning.CHANGED_TAG}:1"], source="outlook")
    swap = _plans({"event_id": "g", "kind": "staff", "value": "wren-gale", "replaces": "rowan-drift"})
    assert people.shown_notes(ev, roster, True, plans=swap) == \
        "Staff: Rowan (replaced by Wren G. in Roundup), Sawyer · Lesson Time: 9:00am"
    # Without the plans (or with none applied) the line is as written.
    assert people.shown_notes(ev, roster, True) == "Staff: Rowan, Sawyer · Lesson Time: 9:00am"
    assert people.shown_notes({**ev, "tags": []}, roster, True, plans=swap).startswith("Staff: Rowan, Sawyer")
    # A swap of a swap ends with whoever is on it now.
    twice = _plans({"event_id": "g", "kind": "staff", "value": "wren-gale", "replaces": "rowan-drift"},
                   {"event_id": "g", "kind": "staff", "value": "emery-pike", "replaces": "wren-gale"})
    again = {**ev, "staff": ["emery-pike", "sawyer-tamarack"], "tags": [f"{planning.CHANGED_TAG}:1",
                                                                        f"{planning.CHANGED_TAG}:2"]}
    assert people.shown_notes(again, roster, True, plans=twice).startswith(
        "Staff: Rowan (replaced by Emery P. in Roundup), Sawyer")
    # Someone no longer on the staff list is "someone", never an id.
    gone = _plans({"event_id": "g", "kind": "staff", "value": "no-such-person", "replaces": "rowan-drift"})
    assert "(replaced by someone in Roundup)" in people.shown_notes(ev, roster, True, plans=gone)


def test_a_moved_lessons_time_line_gives_its_new_time_and_what_outlook_still_says():
    from roundup import planning
    old = (pd.Timestamp("2026-12-18 12:00"), pd.Timestamp("2026-12-18 12:30"))
    new = (pd.Timestamp("2026-12-18 13:00"), pd.Timestamp("2026-12-18 13:30"))
    move = _plans({"event_id": "m", "kind": planning.MOVE, "value": planning.span_text(*new),
                   "replaces": planning.span_text(*old)})
    ev = _ev(event_id="m", source="outlook", start=new[0], end=new[1], notes="Lesson Time: 12:00pm – 12:30pm",
             tags=[f"{planning.CHANGED_TAG}:1", f"{planning.MOVED_FROM_TAG}:{planning.span_text(*old)}"])
    assert people.shown_notes(ev, ROSTER, True, plans=move) == \
        "Lesson Time: 1:00 PM–1:30 PM (was 12:00 PM–12:30 PM in Outlook)"
    # Moved to another day: the old time says its day.
    day = (pd.Timestamp("2026-12-19 13:00"), pd.Timestamp("2026-12-19 13:30"))
    moved = {**ev, "start": day[0], "end": day[1]}
    other = _plans({"event_id": "m", "kind": planning.MOVE, "value": planning.span_text(*day),
                    "replaces": planning.span_text(*old)})
    assert people.shown_notes(moved, ROSTER, True, plans=other) == \
        "Lesson Time: 1:00 PM–1:30 PM (was Fri Dec 18, 12:00 PM–12:30 PM in Outlook)"
    # A draft move (seen by planners only) leaves the source's time and says what the draft would do.
    draft = _ev(event_id="m", source="outlook", notes="Lesson Time: 12:00pm – 12:30pm",
                tags=["draft", f"draft:{planning.MOVE}:{planning.span_text(*new)}"])
    assert people.shown_notes(draft, ROSTER, True, plans=_plans()) == \
        "Lesson Time: 12:00pm – 12:30pm in Outlook (a draft moves it to Fri Dec 18, 1:00 PM–1:30 PM)"
    # Not moved: as written.
    assert people.shown_notes(_ev(notes="Lesson Time: 12:00pm – 12:30pm"), ROSTER, True, plans=_plans()) == \
        "Lesson Time: 12:00pm – 12:30pm"
