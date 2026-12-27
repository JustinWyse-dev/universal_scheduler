"""The one status system (roundup/readiness.py) and its colors (roundup/theme.py). Invented data only."""
from datetime import timedelta

import pandas as pd
import pytest

from roundup import readiness, theme
from roundup.readiness import CANCELLED, NEEDS, NO_INSTRUCTOR, READY, UNKNOWN


def ev(**kw):
    base = {"event_id": "e1", "source": "ski_schedule", "event_type": "individual lesson", "status": "confirmed",
            "title": "Ski lesson · J.Q.", "notes": "", "staff": ["s-sawyer"], "staff_roles": ["instructor"],
            "location": "McGrath Mountain Center", "all_day": False, "program_code": "SKI", "booked": None}
    base.update(kw)
    return base


def test_ready_needs_proof_of_an_instructor():
    assert readiness.status_of(ev()).key == READY
    assert readiness.status_of(ev(staff=[], staff_roles=[])).key == UNKNOWN  # nobody, and no "not staffed" note


def test_no_instructor_beats_needing_volunteers():
    st = readiness.status_of(ev(staff=[], staff_roles=[],
                                notes="NOT STAFFED: needs an instructor | Volunteers: 2 needed"))
    assert st.key == NO_INSTRUCTOR and st.label == "No instructor" and st.rule_id == "need_instructor"


def test_short_of_staff_with_someone_teaching_is_orange_not_red():
    # "Not Staffed" on the calendar, but an instructor is already on it: short, not uncovered.
    short = readiness.status_of(ev(source="outlook", event_type="day group", notes="NOT STAFFED"))
    assert short.key == NEEDS and short.label == "Needs 1 more staff" and short.rule_id == "need_staff"
    nobody = readiness.status_of(ev(source="outlook", event_type="day group", notes="NOT STAFFED",
                                    staff=[], staff_roles=[]))
    assert nobody.key == NO_INSTRUCTOR and nobody.label == "No instructor"


def test_cancelled_needs_nothing_even_without_an_instructor():
    st = readiness.status_of(ev(status="cancelled", staff=[], staff_roles=[], notes="NOT STAFFED"))
    assert st.key == CANCELLED and st.chip == "– Cancelled"


def test_needing_volunteers_is_orange_with_a_count_in_words():
    st = readiness.status_of(ev(notes="Volunteers: 2 needed"))
    assert st.key == NEEDS and st.label == "Needs 2 volunteers" and st.count == 2 and st.problem
    assert st.chip == "! Needs 2 volunteers"
    one = readiness.status_of(ev(notes="Volunteers: 1 more needed"))
    assert one.label == "Needs 1 volunteer"


def test_a_horse_short_is_orange():
    st = readiness.status_of(ev(source="equestrian_schedule", program_code="EQ", booked=3, equipment=["h1", "h2"]))
    assert st.key == NEEDS and st.label == "Needs 1 horse" and st.rule_id == "need_horse"


def test_volunteers_alone_are_not_an_instructor():
    st = readiness.status_of(ev(staff=["v-1"], staff_roles=["volunteer"]))
    assert st.key == UNKNOWN
    assert readiness.status_of(ev(staff=["v-1"], staff_roles=[]), volunteer_ids={"v-1"}).key == UNKNOWN


def test_salesforce_ski_offerings_are_unknown_not_green():
    st = readiness.status_of(ev(source="portal", event_type="offering", staff=[], staff_roles=[], title="Ski AM"))
    assert st.key == UNKNOWN and "ski sheet" in st.detail


def test_shifts_vehicles_and_rooms_get_no_chip():
    for kind in ("staff shift", "vehicle", "room booking", "lodge stay", "time off", "meeting"):
        st = readiness.status_of(ev(event_type=kind))
        assert not st.applies and st.chip == ""


def test_the_highest_status_wins_in_rank_order():
    assert [readiness.RANK[k] for k in (NO_INSTRUCTOR, NEEDS, READY, UNKNOWN, CANCELLED)] == [0, 1, 2, 3, 4]


def test_card_bits_follow_the_asked_order_and_mark_offsite():
    w = {"teach": ["Sawyer T."], "vol": ["Robin Example", "Kit Sample"], "part": ["J.Q."]}
    e = ev(notes="At Deer Valley | Volunteers: 1 more needed", location="Offsite")
    st = readiness.status_of(e)
    bits = readiness.card_bits(e, w, st, when="9:00–12:00")
    assert bits == ["9:00–12:00", "Ski lesson", "! Needs 1 volunteer", "Sawyer T.", "J.Q.", "2 of 3 volunteers",
                    "Offsite · Deer Valley"]


def test_volunteer_names_only_when_allowed():
    w = {"teach": ["Sawyer T."], "vol": ["Robin Example"], "part": []}
    e = ev()
    st = readiness.status_of(e)
    assert "1 volunteer" in readiness.card_bits(e, w, st)
    assert "Robin" not in " ".join(readiness.card_bits(e, w, st))
    assert "1 volunteer: Robin E." in readiness.card_bits(e, w, st, vol_names=True)


@pytest.mark.parametrize("have, need, words", [
    (0, 1, "0 of 1 volunteer"), (1, 2, "1 of 3 volunteers"), (2, 0, "2 volunteers"), (1, 0, "1 volunteer"),
    (0, 0, ""),
])
def test_volunteers_are_written_in_full_with_real_plurals(have, need, words):
    # "Vols 2/3" read like a date; the words are spelled out everywhere a card is.
    assert readiness.volunteers_text(have, need) == words
    assert "vol " not in words and "/" not in words


def test_volunteers_still_needed_count_against_the_names():
    w = {"teach": ["Sawyer T."], "vol": ["Robin Example", "2 needed"], "part": []}
    st = readiness.status_of(ev(notes="Volunteers: 2 needed"))
    assert readiness.volunteer_counts(w, st) == (1, 2)
    assert readiness.volunteer_bits(w, st, names=False) == "1 of 3 volunteers"


def test_volunteers_still_needed_count_whatever_status_wins():
    # A lesson with no instructor, or short of staff, can be short of volunteers too: the volunteer team
    # reads the open spots, so the need counts whichever status is on the card.
    w = {"teach": [], "vol": ["Robin Example", "2 needed"], "part": ["J.Q."]}
    red = ev(staff=["v-1"], staff_roles=["volunteer"], notes="NOT STAFFED | Volunteers: 2 needed")
    st = readiness.status_of(red)
    assert st.key == NO_INSTRUCTOR
    assert readiness.volunteer_counts(w, st, red) == (1, 2)
    assert "1 of 3 volunteers" in readiness.card_bits(red, w, st)
    short = ev(source="outlook", event_type="day group", notes="NOT STAFFED | Volunteers: 2 needed",
               staff=["s-sawyer", "v-1"], staff_roles=["instructor", "volunteer"])
    st = readiness.status_of(short)
    assert st.rule_id == "need_staff"
    w = {"teach": ["Sawyer T."], "vol": ["Robin Example", "2 needed"], "part": []}
    assert readiness.volunteer_bits(w, st, False, short) == "1 of 3 volunteers"
    assert "1 of 3 volunteers" in readiness.card_bits(short, w, st)
    # A cancelled lesson needs nothing, whatever its note asked for.
    gone = ev(status="cancelled", notes="Volunteers: 2 needed")
    assert readiness.volunteer_counts({"vol": ["2 needed"]}, readiness.status_of(gone), gone) == (0, 0)


def test_a_volunteer_who_picked_up_a_spot_in_roundup_counts_as_on_it():
    """A volunteer who picks up an offered spot (a published "volunteer" assignment) fills it, and is never put
    in the booking's staff, so the names on the booking can't count them. The card, the calendar's day line and
    Details say "1 of 2 volunteers", not "0 of 1". Nobody counts twice, and a cancelled booking needs nobody."""
    from types import SimpleNamespace

    from roundup import people, planning, ui
    from tests.conftest import ev as booking
    from tests.conftest import events, person, staff_df
    team = staff_df(person("s-sawyer", name="Sawyer Tamarack"),
                    person("v-robin", role="volunteer", name="Robin Example"),
                    person("v-kit", role="volunteer", name="Kit Sample"))
    roster = people.Roster.from_staff(team)

    def picked_up(**kw):
        """The lesson after Robin picked up one of its two spots, as planning.merge lays it out."""
        lesson = booking("AR - Afternoon Group", event_id="lesson", notes="Volunteers: 2 needed", **kw)
        took = pd.DataFrame([{"id": 1, "event_id": "lesson", "kind": planning.VOLUNTEER, "value": "v-robin",
                              "replaces": "", "status": "published"}])
        return planning.merge(events(lesson), planning.Plans(assignments=took), team).iloc[0].to_dict()

    e = picked_up(staff=["s-sawyer"])
    st, w = readiness.status_of(e), people.who(e, roster)
    assert st.label == "Needs 1 volunteer" and "v-robin" not in e["staff"]
    assert readiness.volunteer_counts(w, st, e) == (1, 1)
    assert "1 of 2 volunteers" in readiness.card_bits(e, w, st)
    named = SimpleNamespace(volunteer_names_ok=False)
    assert ui.volunteering_words(e, named, w["vol"]) == "1 confirmed, 1 needed"
    # Listed on the booking as well (an invite added in Outlook since): one volunteer, counted once, who fills
    # none of the spots the booking still asks for.
    twice = picked_up(staff=["s-sawyer", "v-robin"])
    st, w = readiness.status_of(twice), people.who(twice, roster)
    assert readiness.volunteer_counts(w, st, twice) == (1, 2)
    assert "1 of 3 volunteers" in readiness.card_bits(twice, w, st)
    assert ui.volunteering_words(twice, named, w["vol"]) == "1 confirmed, 2 needed"
    # Cancelled: nothing more is needed, whoever picked a spot up.
    gone = picked_up(staff=["s-sawyer"], status="cancelled")
    assert readiness.volunteer_counts(people.who(gone, roster), readiness.status_of(gone), gone) == (1, 0)


@pytest.mark.parametrize("names_on", [True, False])
def test_a_pick_up_the_note_line_names_too_counts_once(monkeypatch, names_on):
    """The coordinator copies a spot picked up in Roundup into Outlook: "Interns/Volunteer: Wren". The line and
    Roundup's own record are the same volunteer, so the card, the calendar's day line, Details and the TV board
    all count one, and name her once where volunteer names may show (sample data, or real data with the setting
    on); otherwise she's counted, never named."""
    from datetime import date
    from pathlib import Path

    from roundup import config as C
    from roundup import data, people, planning, tv, ui
    from tests.conftest import ev as booking
    from tests.conftest import events, person, staff_df
    monkeypatch.setattr(C, "SHOW_VOLUNTEER_NAMES", False)
    team = staff_df(person("s-sawyer", name="Sawyer Tamarack"),
                    person("wren-vale", role="volunteer", name="Wren Vale", hourly=False))
    lesson = booking("AR - Afternoon Group", event_id="lesson", staff=["s-sawyer"], notes="Interns/Volunteer: Wren")
    took = pd.DataFrame([{"id": 1, "event_id": "lesson", "kind": planning.VOLUNTEER, "value": "wren-vale",
                          "replaces": "", "status": "published"}])
    merged = planning.merge(events(lesson), planning.Plans(assignments=took), team)
    snap = data.Snapshot("sample" if names_on else "real", Path("."), merged, team, pd.DataFrame())
    ctx = ui.Context(snap, pd.DataFrame(), pd.DataFrame(), ui.View(), date(2026, 12, 9))
    assert ctx.volunteer_names_ok is names_on
    e = ctx.by_id["lesson"]
    st, w = ctx.status(e), ui.who(e, ctx)
    assert st.key == READY and w["vol"] == []  # the line doesn't name her a second time
    assert readiness.volunteer_counts(w, st, e) == (1, 0)  # the card and the calendar's day line
    card = ui.card_text(e, ctx, names=True)
    details = ui.volunteering_words(e, ctx, ui.who(e, ctx, short=False)["vol"])
    if names_on:
        assert "1 volunteer: Wren V." in card and card.count("Wren") == 1
        assert details == "Wren V."
    else:
        assert "1 volunteer" in card and "Wren" not in card
        assert details == "1 confirmed"
    assert tv._volunteers(e, ctx.volunteer_ids) == 1  # the TV board counts her once too


def test_no_instructor_card_says_it_once():
    e = ev(staff=[], staff_roles=[], notes="NOT STAFFED: needs an instructor")
    bits = readiness.card_bits(e, {"teach": [], "vol": [], "part": ["J.Q."]}, readiness.status_of(e))
    assert bits[:3] == ["Ski lesson", "✕ NO INSTRUCTOR", "J.Q."]


# ---------------------------------------------------------------------------
# Who is away (an away test shaped like planning.time_off: staff id and day -> bool)
# ---------------------------------------------------------------------------
TUE = pd.Timestamp("2026-12-15")


def timed(**kw):
    return ev(start=TUE + pd.Timedelta(hours=9), end=TUE + pd.Timedelta(hours=12), **kw)


def off(*who, day=TUE.date()):
    return lambda sid, d: sid in who and d == day


def test_everyone_on_time_off_means_no_instructor():
    st = readiness.status_of(timed(), away=off("s-sawyer"))
    assert st.key == NO_INSTRUCTOR and st.label == "No instructor" and st.rule_id == "need_instructor"
    assert "on time off" in st.detail
    pair = readiness.status_of(timed(staff=["s-a", "s-b"], staff_roles=["instructor", "instructor"]),
                               away=off("s-a", "s-b"))
    assert pair.key == NO_INSTRUCTOR and pair.detail == "Both instructors on it are on time off."


def test_one_of_two_on_time_off_is_short_one_staff():
    st = readiness.status_of(timed(staff=["s-a", "s-b"], staff_roles=["instructor", "instructor"]), away=off("s-a"))
    assert st.key == NEEDS and st.label == "Needs 1 more staff" and st.rule_id == "need_staff" and st.count == 1
    assert st.detail == "1 of the 2 instructors on it is on time off."


def test_time_off_never_gives_a_reason_and_only_counts_its_own_day():
    assert readiness.status_of(timed(), away=off("s-sawyer", day=TUE.date() + timedelta(days=1))).key == READY
    st = readiness.status_of(timed(), away=off("s-sawyer"))
    assert set(st.detail.lower().split()) & {"sick", "vacation", "medical", "personal"} == set()


def test_a_volunteer_away_takes_no_instructor_off():
    st = readiness.status_of(timed(staff=["s-sawyer", "v-1"], staff_roles=["instructor", "volunteer"]),
                             away=off("v-1"))
    assert st.key == READY


def test_salesforce_expected_staff_decides_how_short():
    base = dict(source="portal", event_type="offering", program_code="REC", staff=["s-a", "s-b"],
                staff_roles=["instructor", "instructor"], staff_expected=1, staff_assigned=2)
    assert readiness.status_of(timed(**base), away=off("s-a")).key == READY  # one is still enough
    short = readiness.status_of(timed(**{**base, "staff_expected": 3, "staff_assigned": 2}), away=off("s-a"))
    assert short.key == NEEDS and short.label == "Needs 2 more staff" and "on time off" in short.detail


def test_short_of_staff_and_someone_away_adds_up():
    st = readiness.status_of(timed(source="outlook", event_type="day group", notes="NOT STAFFED",
                                   staff=["s-a", "s-b"], staff_roles=["instructor", "instructor"]), away=off("s-a"))
    assert st.key == NEEDS and st.label == "Needs 2 more staff" and st.detail.endswith("on time off.")
    # Salesforce expects 3, 2 are on it and both are away: nobody teaches, and 3 are missing.
    gone = readiness.status_of(timed(source="portal", event_type="offering", program_code="REC",
                                     staff=["s-a", "s-b"], staff_roles=["instructor", "instructor"],
                                     staff_expected=3, staff_assigned=2), away=off("s-a", "s-b"))
    assert gone.key == NO_INSTRUCTOR and gone.count == 3 and gone.detail.endswith("on time off.")


def test_the_mark_made_as_the_schedule_loads_says_who_is_away():
    """Pages pass no away test: each lesson carries its own mark (roundup/away.py), and every status reads it."""
    st = readiness.status_of(timed(away=["s-sawyer"], away_left=0, away_need=1))
    assert (st.key, st.label, st.detail) == (NO_INSTRUCTOR, "No instructor", "The instructor on it is on time off.")
    frame = pd.DataFrame([timed(event_id="a", away=["s-sawyer"], away_left=0, away_need=1),
                          timed(event_id="b", away=[], away_left=1, away_need=1)])
    assert {k: s.key for k, s in readiness.statuses(frame).items()} == {"a": NO_INSTRUCTOR, "b": READY}


def test_someone_added_to_cover_is_enough():
    """Booked with one instructor (away_need, what its source put on it); a second added in Roundup covers for
    the one away. Without the mark, everyone put on it is needed, as before."""
    two = dict(staff=["s-a", "s-b"], staff_roles=["instructor", "instructor"])
    assert readiness.status_of(timed(**two, away_need=1), away=off("s-a")).key == READY
    assert readiness.status_of(timed(**two), away=off("s-a")).label == "Needs 1 more staff"


def test_only_staffed_programs_count_anyone_away():
    """A meeting or a vehicle with someone on time off gets no staffing chip, never a red "No instructor"."""
    meeting = readiness.status_of(timed(event_type="meeting"), away=off("s-sawyer"))
    assert not meeting.applies and meeting.key != NO_INSTRUCTOR
    marked = readiness.status_of(timed(event_type="vehicle", away=["s-sawyer"], away_left=0, away_need=1))
    assert not marked.applies and marked.key != NO_INSTRUCTOR


def test_no_away_test_changes_nothing():
    rows = [timed(event_id="a"), timed(event_id="b", staff=[], staff_roles=[], notes="NOT STAFFED"),
            timed(event_id="c", notes="Volunteers: 2 needed"), timed(event_id="d", status="cancelled"),
            timed(event_id="e", event_type="vehicle"),
            timed(event_id="f", staff=["s-a", "s-b"], staff_roles=["instructor", "instructor"]),
            timed(event_id="g", source="outlook", event_type="day group", notes="NOT STAFFED")]
    frame = pd.DataFrame(rows)
    before = readiness.statuses(frame)
    assert readiness.statuses(frame, away=None) == before
    assert readiness.statuses(frame, away=lambda sid, d: False) == before  # nobody away: the same
    for row in rows:
        assert readiness.status_of(row, away=None) == readiness.status_of(row)


def test_counts_skip_events_without_a_chip():
    frame = pd.DataFrame([ev(event_id="a"), ev(event_id="b", event_type="vehicle"),
                          ev(event_id="c", staff=[], staff_roles=[], notes="NOT STAFFED")])
    counts = readiness.counts(readiness.statuses(frame))
    assert counts[READY] == 1 and counts[NO_INSTRUCTOR] == 1 and sum(counts.values()) == 2


# ---------------------------------------------------------------------------
# Colors: readable in every theme, and never only color
# ---------------------------------------------------------------------------
def _lum(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


PAGES = {"light": ("#FFFFFF", "#1B1B1B"), "dark": ("#151A24", "#F2F4F7"),
         "light_hc": ("#FFFFFF", "#000000"), "dark_hc": ("#000000", "#FFFFFF")}


@pytest.mark.parametrize("name", list(PAGES))
@pytest.mark.parametrize("key", theme.KEYS)
def test_status_text_is_readable_in_every_theme(name, key):
    card, ink = PAGES[name]
    c = theme.status_colors(key, dark=name.startswith("dark"), high_contrast=name.endswith("hc"), card=card, ink=ink)
    need = 7 if name.endswith("hc") and key != CANCELLED else 4.5
    assert contrast(c["text"], c["fill"]) >= need, (name, key)
    assert contrast(c["mark"], c["fill"]) >= 3, (name, key)
    if key in (READY, UNKNOWN, NEEDS):  # the outline is what marks a quiet card: it must show
        assert contrast(c["border"], card) >= 3, (name, key)


@pytest.mark.parametrize("name", list(PAGES))
def test_red_is_the_loudest_card(name):
    card, _ = PAGES[name]
    red = theme.STATUS_COLORS[name][NO_INSTRUCTOR]
    # A filled red card stands out from the page in every theme (on black, its white outline does).
    assert max(contrast(red["fill"], card), contrast(red["border"], card)) >= 3


def test_every_status_has_an_icon_and_words():
    for key in theme.KEYS:
        assert readiness.ICONS[key] and readiness.WORDS[key]
