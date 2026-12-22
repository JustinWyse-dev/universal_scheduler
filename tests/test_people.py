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
