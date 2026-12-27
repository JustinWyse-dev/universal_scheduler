"""One booking, one row (roundup/twins.py).

Every name, session, lesson and booking here is invented.
"""
from __future__ import annotations

import pandas as pd

from roundup import readiness, skisync, twins
from roundup.theme import CANCELLED, NEEDS, NO_INSTRUCTOR, READY, UNKNOWN
from tests.conftest import MON, WED, ev, events

AT = (f"{WED} 15:45", f"{WED} 17:00")
SKI_AM = (f"{MON} 09:00", f"{MON} 11:30")
SKI_PM = (f"{MON} 12:30", f"{MON} 15:00")


def session(code="AR", name="Winter Session 1", at=AT, staff=("pat", "lee"), **kw) -> dict:
    """The Adventure Schedule's entry for a session: it says who teaches."""
    return ev(f"{code} - {name}", *at, event_type="session", staff=list(staff), **kw)


def offering(code="AR", program="Archery", name="Winter Session 1", at=AT, capacity=8, booked=6, **kw) -> dict:
    """The same session as Salesforce sells it: sign-ups, never an instructor."""
    return ev(f"{program} - {name}", *at, source="portal", event_type="offering", code=code, capacity=capacity,
              booked=booked, spots_remaining=capacity - booked, **kw)


def ski_line(who="A.B.", at=SKI_AM, **kw) -> dict:
    """A lesson on the ski sheet (riders as initials only)."""
    return ev(f"Ski lesson · {who}", *at, source="ski_schedule", department="Ski & Snowboard", code="SKI",
              event_type="individual lesson", staff=["sam"], location="McGrath Mountain Center", **kw)


def ski_offering(title="Ski & Snowboard Single Lesson", at=SKI_AM, capacity=4, booked=2, **kw) -> dict:
    return ev(title, *at, source="portal", department="Ski & Snowboard", event_type="offering", code="SKI",
              capacity=capacity, booked=booked, spots_remaining=capacity - booked, **kw)


def test_an_offering_and_its_outlook_session_fold_to_one_row_showing_the_sign_ups():
    evs = events(session(event_id="cal"), offering(event_id="sf"))
    assert twins.pairs(evs) == {"cal": ["sf"]}
    out = twins.fold(evs)
    assert list(out["event_id"]) == ["cal"]
    row = out.iloc[0]
    assert row["booked_of"] == "6 of 8"
    assert (row["booked"], row["capacity"], row["spots_remaining"]) == (6, 8, 2)  # its card and details say it
    assert row["staff"] == ["pat", "lee"]  # the row that says who teaches is the one that stays
    # Nothing is written back: the Salesforce row never gains instructors.
    assert evs.set_index("event_id").at["sf", "staff"] == []


def test_a_ski_sheet_line_and_its_salesforce_offering_fold_to_one_row():
    evs = events(ski_line(event_id="line"), ski_offering(event_id="sf"))
    out = twins.fold(evs)
    assert list(out["event_id"]) == ["line"]
    # The sheet and Salesforce agree only as half-day totals: the offering is hidden, but it is no one
    # lesson's twin, so no Salesforce numbers (or status) move onto a lesson.
    assert twins.hidden(evs) == {"sf"} and twins.pairs(evs) == {}
    assert out.iloc[0]["booked_of"] == "" and pd.isna(out.iloc[0]["booked"])


def test_every_ski_lesson_offering_on_a_sheet_day_is_hidden():
    evs = events(ski_line("A.B.", event_id="am1"), ski_line("C.D.", event_id="am2"),
                 ski_line("E.F.", SKI_PM, event_id="pm"),
                 ski_offering(event_id="single"), ski_offering("Sample Biski Lesson", event_id="biski"),
                 ski_offering(at=SKI_PM, event_id="later"))
    assert twins.hidden(evs) == {"single", "biski", "later"} and twins.pairs(evs) == {}
    assert list(twins.fold(evs)["event_id"]) == ["am1", "am2", "pm"]


def test_an_offering_with_no_partner_stays():
    evs = events(
        offering(event_id="alone"),
        # A day group is booked as a group, not sold in Salesforce: not the class at the same time.
        offering("IC", "Indoor Climbing", event_id="ic"), ev("IC - Sample Scout Troop", *AT, staff=["kai"]),
        # Another program at the same time, and the same program 45 minutes later.
        offering("PB", "Pickleball", event_id="pb"), session("SS", "Snowshoe Tour"),
        offering("SS", "Snowshoeing", "Snowshoe Tour", at=(f"{WED} 16:30", f"{WED} 17:45"), event_id="late"),
        # Ski & Snowboard has one code for everything: a social club isn't the team or lesson beside it.
        ski_offering("Sample Snow Social Club", capacity=10, booked=3, event_id="club"), ski_line(),
        ev("Sample Team Comets", *SKI_AM, source="ski_schedule", department="Ski & Snowboard", code="SKI",
           event_type="session", staff=["sam"]),
    )
    alone = {"alone", "ic", "pb", "late", "club"}
    assert not alone & {i for ids in twins.pairs(evs).values() for i in ids}
    out = twins.fold(evs).set_index("event_id")
    assert alone <= set(out.index)
    assert out.at["alone", "booked_of"] == "6 of 8" and out.at["club", "booked_of"] == "3 of 10"  # its own


def test_a_cancelled_offering_is_not_folded_into_a_live_session():
    evs = events(session(event_id="cal"), offering(status="cancelled", event_id="sf"))
    assert twins.pairs(evs) == {}
    assert set(twins.fold(evs)["event_id"]) == {"cal", "sf"}


def test_the_same_team_on_the_ski_sheet_and_in_salesforce_folds():
    evs = events(ev("Sample Team Comets", *SKI_AM, source="ski_schedule", department="Ski & Snowboard", code="SKI",
                    event_type="session", staff=["sam"], event_id="team"),
                 ski_offering("Sample Team Comets Winter Season", capacity=12, booked=9, event_id="sf"))
    out = twins.fold(evs)
    assert list(out["event_id"]) == ["team"] and out.iloc[0]["booked_of"] == "9 of 12"


def test_each_offering_takes_its_own_session_before_two_share_one():
    # Two sessions of one program at once: each offering goes to the session its title names.
    evs = events(session("IC", "Adult Climb", event_id="cal-a"), session("IC", "Youth Climb", event_id="cal-b"),
                 offering("IC", "Indoor Climbing", "Youth Climb", booked=7, event_id="sf-1"),
                 offering("IC", "Indoor Climbing", "Adult Climb", booked=5, event_id="sf-2"))
    assert twins.pairs(evs) == {"cal-b": ["sf-1"], "cal-a": ["sf-2"]}
    # Two archery ranges with the same session at once: one offering each, not both on the first.
    same = events(session(event_id="cal-1"), session(event_id="cal-2"), offering(event_id="sf-1"),
                  offering(event_id="sf-2"))
    assert twins.pairs(same) == {"cal-1": ["sf-1"], "cal-2": ["sf-2"]}
    # Two offerings sold for one session: one row, their sign-ups added up.
    shared = events(session(event_id="cal"), offering(event_id="sf1"),
                    offering(name="Winter Session 1 (priority)", capacity=4, booked=3, event_id="sf2"))
    out = twins.fold(shared)
    assert list(out["event_id"]) == ["cal"] and out.iloc[0]["booked_of"] == "9 of 12"


def test_fold_is_idempotent_and_no_id_is_both_kept_and_hidden():
    evs = events(session(event_id="cal"), offering(event_id="sf"), offering("PB", "Pickleball", event_id="pb"),
                 ski_line(event_id="line"), ski_offering(event_id="ski"),
                 ski_offering(at=SKI_PM, event_id="no-lesson-that-afternoon"))
    found = twins.pairs(evs)
    hidden = twins.hidden(evs, found)
    assert not set(found) & hidden
    assert hidden == {"sf", "ski", "no-lesson-that-afternoon"}  # a sheet day hides every ski lesson offering
    once = twins.fold(evs)
    assert set(once["event_id"]) == {"cal", "pb", "line"}
    pd.testing.assert_frame_equal(twins.fold(once), once)
    assert twins.pairs(once) == {} and twins.hidden(once) == set()


def test_an_id_seen_twice_counts_once():
    evs = events(session(event_id="cal"), offering(event_id="sf"), offering(event_id="sf"))
    assert twins.pairs(evs) == {"cal": ["sf"]}
    out = twins.fold(evs)
    assert list(out["event_id"]) == ["cal"] and out.iloc[0]["booked_of"] == "6 of 8"


def test_fold_keeps_empty_frames_and_other_columns():
    empty = twins.fold(events(session()).iloc[0:0])
    assert empty.empty and "booked_of" in empty.columns
    out = twins.fold(events(session(event_id="cal"), offering(event_id="sf")).assign(cal="rec"))
    assert list(out["cal"]) == ["rec"]


def test_fold_copes_with_two_frames_put_together():
    # Their index labels repeat: the session that stays shares its label with another row.
    first = events(session(event_id="cal"), session("PB", "Open Play", event_id="pb"))
    second = events(session("IC", "Youth Climb", at=(f"{WED} 09:00", f"{WED} 10:15"), event_id="ic"),
                    offering(event_id="sf"))
    out = twins.fold(pd.concat([first, second]))
    assert list(out["event_id"]) == ["cal", "pb", "ic"]
    assert list(out["booked_of"]) == ["6 of 8", "", ""] and list(out["booked"].fillna(0)) == [6, 0, 0]


def _status(**kw) -> readiness.Status:
    return readiness.status_of(events(ev(**kw)).iloc[0].to_dict())


CAL = {"title": "AR - Winter Session 1", "event_type": "session"}
SF = {"title": "Archery - Winter Session 1", "source": "portal", "event_type": "offering", "code": "AR"}


def test_cautious_picks_the_worse_status():
    st = {"cal-ready": _status(**CAL, staff=["pat"]),
          "cal-unknown": _status(**CAL),                                   # nobody invited
          "cal-not-staffed": _status(**CAL, notes="NOT STAFFED"),
          "cal-vols": _status(**CAL, staff=["pat"], notes="Interns/Volunteer: 2 needed"),
          "cal-gone": _status(**CAL, status="cancelled"),
          "sf-unknown": _status(**SF),                                     # Salesforce never lists instructors
          "sf-short": _status(**SF, staff_expected=2, staff_assigned=0),
          "sf-vols": _status(**SF, notes="Volunteers: 1 needed"),
          "sf-gone": _status(**SF, status="cancelled")}
    assert [st[k].key for k in st] == [READY, UNKNOWN, NO_INSTRUCTOR, NEEDS, CANCELLED, UNKNOWN, NO_INSTRUCTOR,
                                       NEEDS, CANCELLED]
    assert twins.cautious(st, "cal-unknown", ["sf-short"]) == st["sf-short"]
    assert twins.cautious(st, "cal-not-staffed", ["sf-unknown"]) == st["cal-not-staffed"]
    assert twins.cautious(st, "cal-ready", ["sf-vols"]) == st["sf-vols"]
    assert twins.cautious(st, "cal-unknown", ["sf-vols"]) == st["sf-vols"]
    assert twins.cautious(st, "cal-vols", ["sf-unknown"]) == st["cal-vols"]
    # "Staffing unknown" doesn't outweigh a side that knows, and a cancelled twin doesn't cancel the row.
    assert twins.cautious(st, "cal-ready", ["sf-unknown"]) == st["cal-ready"]
    assert twins.cautious(st, "cal-ready", ["sf-gone"]) == st["cal-ready"]
    assert twins.cautious(st, "cal-gone", ["sf-gone"]) == st["cal-gone"]
    assert twins.cautious(st, "cal-ready", []) == st["cal-ready"]
    assert twins.cautious({}, "missing", ["also-missing"]) is None


def test_cautious_says_short_not_uncovered_when_someone_is_teaching():
    ready, short = _status(**CAL, staff=["pat"]), _status(**SF, staff_expected=2, staff_assigned=0)
    assert short.key == NO_INSTRUCTOR and short.rule_id == "need_staff"
    got = twins.cautious({"cal": ready, "sf": short}, "cal", ["sf"])
    assert (got.key, got.label, got.rule_id, got.count) == (NEEDS, "Needs 2 more staff", "need_staff", 2)
    # With nobody teaching on the calendar either, it stays uncovered.
    assert twins.cautious({"cal": _status(**CAL), "sf": short}, "cal", ["sf"]) == short


def test_cautious_counts_who_teaches_on_the_row_that_stays():
    # Salesforce expects two staff and lists none; the calendar's session has someone teaching.
    sf = ev(**SF, staff_expected=2, staff_assigned=0, event_id="sf")

    def got(**cal):
        rows = {r["event_id"]: r for r in events(ev(**CAL, event_id="cal", **cal), sf).to_dict("records")}
        st = {i: readiness.status_of(r, frozenset({"val"})) for i, r in rows.items()}
        return st, twins.cautious(st, "cal", ["sf"], rows=rows, volunteer_ids=frozenset({"val"}))

    # Short of volunteers too: still short, never "No instructor" (someone is teaching).
    st, out = got(staff=["pat"], notes="Interns/Volunteer: 2 needed")
    assert st["cal"].rule_id == "need_volunteers" and st["sf"].key == NO_INSTRUCTOR
    assert (out.key, out.label, out.count) == (NEEDS, "Needs 1 more staff", 1)
    # Ready with one teaching: one more, not two.
    assert got(staff=["pat"])[1].label == "Needs 1 more staff"
    # A volunteer on it doesn't teach.
    assert got(staff=["pat", "val"])[1].label == "Needs 1 more staff"
    # Two teaching make up what Salesforce expects: the session's own status.
    st, out = got(staff=["pat", "lee"])
    assert out == st["cal"] and out.key == READY
    # Nobody teaching: uncovered.
    assert got()[1].key == NO_INSTRUCTOR


def test_needs_of_carries_a_twins_staff_gap_onto_the_row_that_stays():
    sf = ev(**SF, staff_expected=3, staff_assigned=0, event_id="sf")

    def need(**cal):
        kept, twin = events(ev(**CAL, event_id="cal", **cal), sf).to_dict("records")
        return [(kind, n) for kind, n, _ in twins.needs_of(kept, [twin])]

    assert need(staff=["pat"], notes="Volunteers: 2 needed") == [("staff", 2), ("volunteers", 2)]
    assert need(staff=["pat", "lee", "kai"]) == []  # three teaching: nothing missing
    assert need(notes="NOT STAFFED") == [("staff", 3)]  # the larger gap, once
    assert need(staff=["pat"]) == [("staff", 2)]
    # A sheet lesson with no instructor: the twin's gap is the same one, not a second need.
    eq = {"department": "Equestrian", "code": "EAL"}
    kept, twin = events(ev("Group lesson", *AT, source="equestrian_schedule", event_type="session",
                           notes="NOT STAFFED", event_id="eq", **eq),
                        ev("Equestrian - Group Lesson", *AT, source="portal", event_type="offering", capacity=4,
                           booked=3, staff_expected=3, staff_assigned=0, event_id="eq-sf", **eq)).to_dict("records")
    assert [(k, n) for k, n, _ in twins.needs_of(kept, [twin])] == [("instructor", 1)]


def test_an_offering_shares_its_own_session_before_moving_to_another():
    # Its session at the very same time is taken: it shares it, rather than take one 30 minutes later.
    evs = events(session(event_id="s1"), session(name="Open Range", at=(f"{WED} 16:15", f"{WED} 17:30"),
                                                 event_id="s2"),
                 offering(event_id="o1"), offering(name="Winter Session 1 (priority)", capacity=4, booked=3,
                                                   event_id="o2"),
                 offering(name="Open Range", at=(f"{WED} 16:15", f"{WED} 17:30"), event_id="o3"))
    assert twins.pairs(evs) == {"s1": ["o1", "o2"], "s2": ["o3"]}


def test_a_whole_department_code_pairs_only_the_same_program():
    # One code for all of Equestrian: an offering pairs only with the lesson its title names.
    eq = {"department": "Equestrian", "code": "EAL"}
    lesson = ev("Group lesson", *AT, source="equestrian_schedule", event_type="session", staff=["rae"],
                event_id="eq", **eq)
    other = ev("Equestrian - Hippotherapy", *AT, source="portal", event_type="offering", capacity=2, booked=1,
               event_id="hippo", **eq)
    same = ev("Equestrian - Group Lesson", *AT, source="portal", event_type="offering", capacity=4, booked=3,
              event_id="group", **eq)
    assert twins.pairs(events(lesson, other)) == {}
    assert twins.pairs(events(lesson, other, same)) == {"eq": ["group"]}


def test_booked_of_words():
    assert twins.booked_of(6, 8) == "6 of 8" and twins.booked_of(6.0, 8.0) == "6 of 8"
    assert twins.booked_of(None, 8) == "" and twins.booked_of(3, float("nan")) == "" and twins.booked_of(0, 0) == ""


def test_sample_data_shows_each_booking_once(sample_snapshot):
    evs = sample_snapshot.events
    found = twins.pairs(evs)
    hidden = twins.hidden(evs, found)
    once = twins.fold(evs)
    assert len(once) == len(evs) - len(hidden) and not set(found) & hidden
    assert skisync.duplicate_ids(evs) <= hidden
    pd.testing.assert_frame_equal(twins.fold(once), once)
    # Every Outlook or sheet session that took a Salesforce twin in says its sign-ups.
    kept = once[once["event_id"].isin(list(found))]
    assert found and len(kept) == len(found)
    assert (kept["booked_of"] != "").all() and (kept["source"] != twins.SALESFORCE).all()


# ---------------------------------------------------------------------------
# Every page: ui.Context folds once per snapshot (fold_ski), and a hidden twin stands for the row that shows it
# ---------------------------------------------------------------------------
def _context(evs, violations=None):
    from types import SimpleNamespace

    from roundup import rules, ui
    from tests.conftest import person, staff_df
    snap = SimpleNamespace(events=evs, staff=staff_df(person("pat"), person("lee"), person("sam")), mode="sample",
                           window=("", ""))
    found = violations if violations is not None else pd.DataFrame(columns=rules.VIOLATION_COLUMNS)
    return ui.Context(snap=snap, violations=found, attention=pd.DataFrame(columns=["event_id", "date", "reason"]),
                      view=ui.View(role="Leadership"), default_day=pd.Timestamp(WED).date())


def test_every_page_folds_a_narrowed_list_as_the_whole_snapshot_folds():
    evs = events(session(event_id="cal"), offering(event_id="sf"), offering("PB", "Pickleball", event_id="pb"),
                 ski_line(event_id="line"), ski_offering(event_id="ski"))
    ctx = _context(evs)
    assert ctx.twin_pairs == {"cal": ["sf"]} and ctx.twin_of == {"sf": "cal"} and ctx.folded_ids == {"sf", "ski"}
    out = ctx.fold_ski(evs)
    assert list(out["event_id"]) == ["cal", "pb", "line"]
    row = out.set_index("event_id").loc["cal"]
    assert (row["booked"], row["capacity"], row["spots_remaining"]) == (6, 8, 2)  # its card and Details say it
    # A page's own narrowed list (only the session) folds as the whole snapshot does: its twin's sign-ups come along.
    alone = ctx.fold_ski(evs[evs["event_id"] == "cal"])
    assert list(alone["event_id"]) == ["cal"] and alone.iloc[0]["booked"] == 6
    pd.testing.assert_frame_equal(ctx.fold_ski(out), out)  # folding twice changes nothing
    assert pd.isna(evs.set_index("event_id").at["cal", "booked"])  # the snapshot itself is never written to
    assert ctx.kept_ids(["sf", "cal", "pb", "ski"]) == ["cal", "pb", "ski"]  # each once; a ski copy is no one's twin
    # Details shows the row with its twin's sign-ups, and the rows it doesn't fold stay as they are.
    shown = ctx.with_sign_ups(evs)
    assert len(shown) == len(evs) and shown.set_index("event_id").at["cal", "booked"] == 6


def test_a_hidden_twin_counts_as_the_row_that_shows_it(monkeypatch):
    """Its status, its conflicts and a click on it go to the Outlook or sheet row: the more cautious status of the
    two (twins.cautious), the ⚠ badge, the hits in Details. The twin keeps its own for the boards that show it."""
    from roundup import rules, ui
    monkeypatch.setattr(ui, "dismissed", lambda: set())
    # Someone teaches the session; Salesforce expects three staff on its copy: short, not uncovered.
    evs = events(session(event_id="cal", staff=("pat",)), offering(event_id="sf", staff_expected=3, staff_assigned=0),
                 session("PB", "Open Play", at=(f"{WED} 09:00", f"{WED} 10:00"), event_id="pb"))
    hit = rules.Violation("room_double_booked", "Room double-booked", pd.Timestamp(WED).date(), ("sf", "pb"), "MPR2",
                          "Two bookings at once.")
    ctx = _context(evs, rules.violations_frame([hit]))
    assert (ctx.statuses["cal"].key, ctx.statuses["cal"].label) == (NEEDS, "Needs 2 more staff")
    assert ctx.statuses["sf"].key == NO_INSTRUCTOR and ctx.statuses["pb"].key == READY
    assert ctx.status(ctx.by_id["cal"]) == ctx.statuses["cal"]
    assert ctx.conflict_ids == {"sf", "cal", "pb"}
    assert ctx.worst(["sf"]) == (ctx.statuses["cal"], True)
    found, _ = ui.problems_for(ctx, "cal")
    assert list(found["key"]) == [hit.key]
    assert ui.problems_for(ctx, "pb")[0]["key"].tolist() == [hit.key]


def test_carried_sign_ups_are_worked_out_once_and_add_up():
    evs = events(session(event_id="cal"), offering(event_id="sf1", capacity=8, booked=3),
                 offering(event_id="sf2", name="Winter Session 1 (Adults)", capacity=4, booked=2),
                 session("PB", "Open Play", event_id="pb", capacity=10, booked=7), offering("PB", "Pickleball", event_id="pb-sf"))
    found = twins.pairs(evs)
    assert found == {"cal": ["sf1", "sf2"], "pb": ["pb-sf"]}  # two offerings sold for one session share it
    carry = twins.carried(found, {r["event_id"]: r for r in evs.to_dict("records")})
    assert (carry["cal"]["booked"], carry["cal"]["capacity"], carry["cal"]["spots_remaining"]) == (5, 12, 7)
    out = twins.fold_onto(evs, twins.hidden(evs, found), carry).set_index("event_id")
    assert list(out.index) == ["cal", "pb"]
    assert (out.at["cal", "booked"], out.at["cal", "capacity"]) == (5, 12)
    assert (out.at["pb", "booked"], out.at["pb", "capacity"]) == (7, 10)  # a row with numbers of its own keeps them
    assert twins.fold_onto(evs.iloc[0:0], {"sf1"}, carry).empty


def test_a_program_board_card_says_a_hidden_twins_staff_gap():
    """Program schedules' week card for the session that shows a Salesforce twin: "! Needs 2 more staff" from the
    twin's numbers, counting who teaches on the session (twins.staff_short), as the card's status says it (orange: it
    needs people; ⚠︎ is only a conflict)."""
    from types import SimpleNamespace

    from roundup.views import programs
    evs = events(session(event_id="cal", staff=("pat",)), offering(event_id="sf", staff_expected=3, staff_assigned=0),
                 session("PB", "Open Play", at=(f"{WED} 09:00", f"{WED} 10:00"), event_id="pb"))
    ctx = _context(evs)
    assert programs._staff_gap(ctx.by_id["cal"], ctx) == "! Needs 2 more staff"
    assert programs._staff_gap(ctx.by_id["pb"], ctx) == ""  # no twin, no numbers of its own: nothing to say
    # Enough people teaching on the session: the twin's gap is closed.
    ctx = _context(events(session(event_id="cal", staff=("pat", "lee", "sam")),
                          offering(event_id="sf", staff_expected=3, staff_assigned=0)))
    assert programs._staff_gap(ctx.by_id["cal"], ctx) == ""
    # A card's own numbers come first, and a page without twins (or an event without an id) is no problem.
    own = {"staff_expected": 2, "staff_assigned": 1}
    assert programs._staff_gap(own, SimpleNamespace()) == "! Needs 1 more staff"
    assert programs._staff_gap({"staff_expected": None, "staff_assigned": None}, SimpleNamespace()) == ""
