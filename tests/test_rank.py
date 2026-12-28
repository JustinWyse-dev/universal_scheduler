"""One ranked list of who could do a booking (fixes.rank_people), the same wherever a list of them shows: Details'
best fit (fixes.best_add) and its Free then table, Open needs' Who could cover, Someone called out (fixes.cover),
Conflicts' adds (fixes.add_options) and the Assign form's Person picker all start with the same person, marked
"Best fit" with one plain line of why. Also the Assign form's other pickers: a ski sheet lesson's (only people
checked off for it, its must-rules in the check), a vehicle's and a horse's.

Invented data only: invented frames, and the invented sample with data/raw/ pointed at an empty folder and Utah's
clock pinned to 7 AM on Wednesday, December 16, 2026."""
from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, fixes, needs, people, places, planning, rules, skicover, store, ui
from roundup.views import assign, ski_cover
from roundup.views import needs as needs_view

from .conftest import WED, ev, events, person, resources_df, staff_df
from .test_needs import needs_page  # noqa: F401  (a fixture: Open needs, or another page, as a role)
from .test_pages import errors

THU = "2026-12-10"
TODAY = date(2026, 12, 16)          # a Wednesday in the invented sample's second week
NOW = datetime(2026, 12, 16, 7, 0)  # before the day's first lesson
PM, LEAD = "Program manager", "Leadership"


@pytest.fixture(autouse=True)
def pinned(monkeypatch, tmp_path):
    """Sample data only (data/raw/ pointed at an empty folder), at 7 AM on Wednesday, December 16."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setattr(data, "mountain_today", lambda: TODAY)


# ---------------------------------------------------------------------------
# The order, on one invented booking
# ---------------------------------------------------------------------------
def crew() -> pd.DataFrame:
    return staff_df(
        person("ash", name="Ash Alder"),                                # on a shift then: at work, adds no hours
        person("bay", name="Bay Birch"),                                # a lesson that morning: working that day
        person("zed", name="Zed Zinnia"),                               # nothing that day
        person("cy", name="Cy Cedar", department="Adventure"),          # the same staff pool, another department
        person("dee", name="Dee Dogwood"),                              # said they can't make it
        person("eli", name="Eli Elm"),                                  # on time off that day
        person("fay", role="volunteer", name="Fay Fir", hourly=False),  # a volunteer: never ranked
        person("gus", name="Gus Gum", department="Equestrian"),         # not on Pickleball's staff pool
    )


def day() -> pd.DataFrame:
    return events(
        ev("PB - Test Group", start=f"{WED} 14:15", end=f"{WED} 15:30", notes="NOT STAFFED", event_id="b1",
           tags=[f"{planning.DECLINED_TAG}:dee"]),
        ev("Front desk", start=f"{WED} 08:00", end=f"{WED} 17:00", staff=["ash"], event_type="staff shift",
           event_id="shift", code=""),
        ev("AR - Morning Group", start=f"{WED} 09:00", end=f"{WED} 10:00", staff=["bay"], event_id="am"),
        ev("Eli OFF", start=f"{WED} 00:00", end=f"{THU} 00:00", all_day=True, event_type="time off",
           staff=["eli"], event_id="off", code=""),
    )


def _booking() -> tuple[dict, pd.DataFrame]:
    evs = day()
    return evs[evs["event_id"] == "b1"].iloc[0].to_dict(), evs


def _ids(people) -> list[str]:
    return [str(p["staff_id"]) for p in people]


def test_one_order_at_work_then_working_that_day_then_the_rest_never_who_cant():
    b1, evs = _booking()
    found = fixes.rank_people(b1, evs, crew(), planning.Plans())
    # Qualified (Pickleball's pool: Recreation and Adventure, never a volunteer) and free for all of it; never who
    # said they can't make it, nor anyone on time off.
    assert _ids(found) == ["ash", "bay", "zed", "cy"]
    assert [p["status"] for p in found] == [needs.AT_WORK, needs.BETWEEN, needs.OFF_SHIFT, needs.OFF_SHIFT]
    assert [p["best"] for p in found] == [True, False, False, False]
    assert [p["rank"] for p in found] == [0.0, 1.0, 2.0, 3.0]
    # My programs only break a tie (after where they are, usual hours and hours this week): Cy before Zed.
    mine = fixes.rank_people(b1, evs, crew(), planning.Plans(), mine=("Adventure",))
    assert _ids(mine) == ["ash", "bay", "cy", "zed"]
    # Someone called out: the same people in the same order, then why the rest aren't listed.
    free, rest = fixes.cover(b1, evs, crew(), planning.Plans())
    assert _ids(free) == _ids(found)
    assert {p["staff_id"]: why for p, why in rest} == {"dee": fixes.SAID_NO, "eli": fixes.ON_TIME_OFF}


def test_every_list_starts_with_the_same_person():
    b1, evs = _booking()
    plans = planning.Plans()
    first = fixes.rank_people(b1, evs, crew(), plans)[0]["staff_id"]
    fit = fixes.best_add(b1, evs, crew(), resources_df(), plans)
    assert fit is not None and fit[2]["staff_id"] == first == "ash"
    assert fit[0].rows[0]["value"] == first
    assert fixes.add_options(b1, evs, crew(), plans)[0].rows[0]["value"] == first
    assert _ids(fixes.free_people(b1, evs, crew(), plans, n=2)) == ["ash", "bay"]
    assert fixes.cover(b1, evs, crew(), plans, mine=("Adventure",))[0][0]["staff_id"] == first


def test_best_add_s_first_person_for_a_lesson_is_an_instructor_when_one_is_free():
    """Owner question 1 (decided Dec 23, 2026): an intern at work no longer leads a lesson's picks; a free instructor
    does, even one not working that day, and the intern is listed last as one who assists."""
    crew_ = staff_df(person("ivy", role="intern", name="Ivy Intern", max_hours=29), person("zed", name="Zed Zinnia"))
    evs = events(ev("PB - Test Group", start=f"{WED} 14:15", end=f"{WED} 15:30", notes="NOT STAFFED", event_id="b1"),
                 ev("Front desk", start=f"{WED} 08:00", end=f"{WED} 17:00", staff=["ivy"], event_type="staff shift",
                    event_id="shift", code=""))
    b1 = evs[evs["event_id"] == "b1"].iloc[0].to_dict()
    fit = fixes.best_add(b1, evs, crew_, resources_df(), planning.Plans())
    assert fit is not None and fit[2]["staff_id"] == "zed" and fit[2]["role"] == "instructor"
    ranked = fixes.rank_people(b1, evs, crew_, planning.Plans())
    assert _ids(ranked) == ["zed", "ivy"] and ranked[-1]["role_words"] == "Intern · assists"
    assert fixes.cover(b1, evs, crew_, planning.Plans())[0][0]["staff_id"] == "zed"


def test_the_why_line_says_where_they_are_their_usual_hours_and_their_week():
    b1, evs = _booking()
    ash = fixes.rank_people(b1, evs, crew(), planning.Plans())[0]
    limit = rules.hour_limit(crew().set_index("staff_id").loc["ash"].to_dict())
    # Led by who they are; the booking is on Wednesday, December 9, a week before Utah's pinned today, so its
    # hours are the week of Monday, December 7 (cp2 #14).
    assert ash["why"] == (f"Instructor · at work and free · {ash['hours_this_week']:g} of {float(limit):g} hours "
                          "in the week of Mon Dec 7")
    assert fixes.why_line({"status": needs.AT_WORK, "usual": needs.USUAL_YES, "hours_this_week": 22.0}, 40) == (
        "At work and free · usually works then · 22 of 40 hours this week")
    assert fixes.why_line({"status": needs.OFF_SHIFT, "usual": needs.USUAL_NO, "hours_this_week": 1.0}) == (
        "Not working that day (adds hours) · outside their weekly hours · 1 hour this week")
    assert fixes.why_line({"status": needs.BETWEEN, "usual": "", "hours_this_week": 16.75}, 29) == (
        "Working that day, free then (adds hours) · 16.8 of 29 hours this week")
    # One of a ski lesson's lists: their week of lessons in place of hours.
    assert fixes.why_line({"status": needs.OFF_SHIFT, "usual": "", "list": "call_list",
                           "words": "1 equipment lesson · 4 lessons this week"}, 40) == (
        "Not working that day (adds hours) · 1 equipment lesson · 4 lessons this week")


def test_the_booking_s_setup_counts_when_asking_who_is_free():
    """Someone whose lesson ends as this booking's setup starts isn't free for it, as the staff double-booking
    rule sees it (needs.who_is_free's buffers)."""
    evs = events(ev("PB - Test Group", start=f"{WED} 14:15", end=f"{WED} 15:30", event_id="b1",
                    buffer_before_min=30),
                 ev("AR - Lunch Group", start=f"{WED} 13:00", end=f"{WED} 14:00", staff=["bay"], event_id="lunch"))
    b1 = evs[evs["event_id"] == "b1"].iloc[0].to_dict()
    assert "bay" not in _ids(fixes.rank_people(b1, evs, crew(), planning.Plans()))
    assert "bay" in set(needs.who_is_free(evs, crew(), pd.Timestamp(f"{WED} 14:15"), pd.Timestamp(f"{WED} 15:30"),
                                          "PB")["staff_id"])  # a time block alone has no setup


# ---------------------------------------------------------------------------
# On the invented sample: the same first person everywhere
# ---------------------------------------------------------------------------
def _context(role: str, programs=()) -> ui.Context:
    """The sample as `role` sees it, with Roundup's store seeded from the sample (as a page's run has it)."""
    db = store.Store.open("sample")
    snap, violations, attention, plans = ui.load_planned("sample", role, db)
    return ui.Context(snap, violations, attention, ui.View(role=role, departments=list(programs)), TODAY, db, plans,
                      db.version())


def _short(ctx: ui.Context) -> list[dict]:
    """Bookings today and tomorrow, not started yet, that still need an instructor or staff, each once."""
    last = TODAY + timedelta(days=1)
    found = needs.open_needs(ctx.fold_ski(ui.in_range(ctx.snap.events, TODAY, last)), TODAY, last,
                             needs_for=ctx.needs_of)
    found = found[found["kind"].isin(["instructor", "staff"]) & (found["start"] > pd.Timestamp(NOW))]
    return [ctx.by_id[e] for e in dict.fromkeys(found["event_id"]) if e in ctx.by_id]


@pytest.mark.parametrize("role, programs", [(LEAD, ()), (PM, ("Recreation",)), (PM, ("Ski & Snowboard",))])
def test_best_fit_who_could_cover_called_out_and_the_picker_name_the_same_person(role, programs):
    ctx = _context(role, programs)
    ski = skicover.inputs(ctx.snap)
    checked = 0
    for e in _short(ctx):
        evd = dict(e)
        sheet = skicover.is_sheet_lesson(evd, ski)
        ranked = fixes.rank_people(evd, ctx.snap.events, ctx.snap.staff, ctx.plans, mine=ctx.view.programs, ski=ski)
        if not ranked:
            continue
        first = ranked[0]["staff_id"]
        # Details' best fit: ui._best_fit (best_add), or on a ski sheet lesson views/ski_cover._best_fit (with ski).
        fit = fixes.best_add(evd, ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans,
                             ski=ski if sheet else None, mine=ctx.view.programs)
        assert fit is not None and fit[2]["staff_id"] == first, e["title"]
        assert fixes.cover(evd, ctx.snap.events, ctx.snap.staff, ctx.plans, mine=ctx.view.programs,
                           ski=ski)[0][0]["staff_id"] == first, e["title"]
        assert fixes.add_options(evd, ctx.snap.events, ctx.snap.staff, ctx.plans,
                                 ski=ski)[0].rows[0]["value"] == first, e["title"]
        ids, labels = assign._staff_options(ctx, ctx.event(e["event_id"]), False)
        assert ids[0] == first and fixes.BEST_FIT in labels[first], e["title"]
        assert not [i for i in ids[1:] if fixes.BEST_FIT in labels[i]], e["title"]
        if sheet:  # Who could cover: the ski lists, the first of them marked
            lists = skicover.people(ski_cover._cover(ctx, ski_cover.spec_of(ctx, e)))
            assert lists[0]["staff_id"] == first, e["title"]
        else:  # Who could cover and Details' Free then table
            table = needs_view.ranked_free(ctx, e)
            assert table.iloc[0]["staff_id"] == first and bool(table.iloc[0]["best"]), e["title"]
            assert not table["best"].iloc[1:].astype(bool).any(), e["title"]
            plain = fixes.rank_people(evd, ctx.snap.events, ctx.snap.staff, ctx.plans)
            assert plain[0]["staff_id"] == first, e["title"]  # the Free then table's (no My programs)
        checked += 1
    assert checked, "the sample has bookings today or tomorrow that need someone"


def _pb_qg() -> str:
    """The sample's Pickleball group nobody teaches, at 2:15 PM on the pinned Wednesday (its event id)."""
    evs = data.load_snapshot("sample").events
    [eid] = evs.loc[(evs["title"] == "PB - Q.G.") & (evs["start"].dt.date == TODAY), "event_id"]
    return str(eid)


def _plain(text: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text)).replace("\u00a0", " ")


def test_details_best_fit_and_its_free_then_table_start_with_the_same_person(needs_page):  # noqa: F811
    eid = _pb_qg()
    at = needs_page(LEAD, state={"_rb_dialog": {"ids": [eid], "page": "needs", "heading": ""}})
    assert errors(at) == []
    shown = " ".join(m.value for m in at.markdown)
    fit = re.search(r"How to fix:</strong> (.+?) is the best fit", shown)
    assert fit, "Details names a best fit"
    # Free then: a row per person, each with Assign (ui._free_rows, as Who could cover has them).
    [box] = at.get("dialog")
    rows = [m.value for m in box.markdown if "rb-todo-title" in m.value]
    who = [_plain(re.search(r"<div class='rb-todo-title'>(.*?)</div>", r).group(1)) for r in rows]
    assert who and who[0].startswith(_plain(fit.group(1)))
    assert needs_view.BEST_FIT in rows[0] and not [r for r in rows[1:] if needs_view.BEST_FIT in r]


def test_who_could_cover_marks_the_first_row_best_fit_and_only_it(needs_page):  # noqa: F811
    eid = _pb_qg()
    at = needs_page(LEAD, {"offer": eid})
    assert errors(at) == []
    [box] = at.get("dialog")
    rows = [m.value for m in box.markdown if "rb-todo-title" in m.value]
    assert rows
    marked = [r for r in rows if needs_view.BEST_FIT in r]
    assert marked == [rows[0]]
    title = _plain(re.search(r"<div class='rb-todo-title'>(.*?)</div>", rows[0]).group(1)).split(" · ")[0]
    ctx = _context(LEAD)
    first = fixes.rank_people(dict(ctx.by_id[eid]), ctx.snap.events, ctx.snap.staff, ctx.plans)[0]
    assert title == first["name"]


def test_a_row_of_who_could_cover_never_starts_a_line_with_a_dot():
    """Each "·" on a person's row stays with the words before it (a no-break space before, a space after), so a
    phone with extra-large text wraps "Intern, Recreation ·" and never puts "· Usually works then" on a line."""
    p = {"staff_id": "ash", "name": "Ash Example", "role": "instructor", "department": "Recreation",
         "hours_this_week": 12.5, "usual": needs.USUAL_YES, "status": needs.AT_WORK, "best": True, "hand": True,
         "before": "PB - Test Group until 9:45 AM", "after": "PB - Other Group at 1:15 PM"}
    row = needs_view.person_html(p, {"ash": "Level 2"})
    meta = re.findall(r"<div class='rb-todo-meta'>(.*?)</div>", row)
    assert len(meta) == 3, row  # the marks, where they are and their week, what's just before and after
    assert all(" ·" not in m and "\u00a0· " in m for m in meta), meta


def test_the_picker_says_where_they_are_right_after_the_name_as_the_row_does():
    """A Person choice reads in its row's order (name, level, Best fit, where they are, role, week), so a box too
    narrow for all of it still shows where they are then."""
    p = {"staff_id": "ash", "name": "Ash Example", "role": "instructor", "department": "Recreation",
         "hours_this_week": 12.5, "status": needs.AT_WORK}
    label = assign._pick_label(SimpleNamespace(levels={"ash": "Level 2"}), p, True)
    assert label == "Ash Example · Level 2 · Best fit · At work and free · Instructor, Recreation · 12.5 h this week"


# ---------------------------------------------------------------------------
# The Assign form's pickers
# ---------------------------------------------------------------------------
def _callout(ctx: ui.Context, ski) -> dict:
    """The seed's call-out: a ski lesson that morning nobody is on now (sample_data.SKI_SEED)."""
    from roundup.sample_data import SKI_SEED
    plant = SKI_SEED["callout"]
    [found] = [e for e in ctx.by_id.values() if skicover.is_sheet_lesson(e, ski)
               and plant["instructor"] in planning.declined_by(e) and e["start"].date() == TODAY
               and skicover.spec_of(e, ski)["half"] == plant["half"]]
    return found


def test_a_ski_lesson_s_picker_lists_only_people_checked_off_in_the_lists_order():
    ctx = _context(PM, ("Ski & Snowboard",))
    ski = skicover.inputs(ctx.snap)
    e = _callout(ctx, ski)
    spec = skicover.spec_of(e, ski)
    lists = skicover.people(skicover.cover_lists(spec, ctx.snap.events, ctx.snap.staff, ctx.plans, ski))
    ids, labels = assign._staff_options(ctx, ctx.event(e["event_id"]), False)
    assert ids and ids == _ids(lists)
    assert all(skicover.checked_off(s, spec["discipline"], ski) is True for s in ids)
    # Each in Who could cover's row words: their week of lessons, a resort change said so.
    for p in lists:
        assert p["words"] in labels[p["staff_id"]]
        assert ("resort change" in labels[p["staff_id"]]) == (p["list"] == "resort_change")
    # "Show everyone" adds the rest of the staff, each with why they aren't listed.
    every, why = assign._staff_options(ctx, ctx.event(e["event_id"]), True)
    rest = [s for s in every if s not in ids]
    assert rest and every[:len(ids)] == ids
    assert any(why[s].endswith(skicover.NOT_CHECKED_OFF) for s in rest)


def test_the_assign_check_says_a_ski_must_rule_the_pick_would_break():
    ctx = _context(PM, ("Ski & Snowboard",))
    ski = skicover.inputs(ctx.snap)
    e = _callout(ctx, ski)
    spec = skicover.spec_of(e, ski)
    staff = ctx.snap.staff[ctx.snap.staff["role"] != "volunteer"]
    nope = next(s for s in staff["staff_id"] if skicover.checked_off(s, spec["discipline"], ski) is False)

    def check(sid: str) -> pd.DataFrame:
        asg = {"event_id": e["event_id"], "kind": "staff", "value": sid, "replaces": ""}
        found = planning.preview(ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans, assignment=asg)
        return assign._with_ski_rules(ctx, ctx.event(e["event_id"]), asg, found)

    hit = check(nope)
    aud08 = hit[hit["rule_id"] == "ski_aud_08"]
    assert len(aud08) == 1 and aud08.iloc[0]["severity"] == "conflict"
    # In the words Details uses for the lesson's own instructors (skicover.must_problems): "Avery C."
    assert aud08.iloc[0]["message"] == f"{people.short_name(ctx.staff_name(nope))} isn't checked off for this lesson."
    assert aud08.iloc[0]["recommendation"] == ski_cover.PICK_FIX["ski_aud_08"]
    words = _plain(assign.problems_html(hit, ""))
    assert "Conflict: Instructor not checked off for the lesson." in words
    assert "isn't checked off for this lesson" in words
    # The first of the lists, on that day's grid at that resort: nothing for the ski must-rules to say.
    lists = skicover.people(skicover.cover_lists(spec, ctx.snap.events, ctx.snap.staff, ctx.plans, ski))
    same = [p["staff_id"] for p in lists if p["list"] == "same_resort"]
    assert same, "the call-out has someone at the same resort"
    assert check(same[0])["rule_id"].str.startswith("ski_aud").sum() == 0


def _picker_context(evs: pd.DataFrame, res: pd.DataFrame) -> SimpleNamespace:
    """Just what the resource pickers read: the schedule, the resource list and Roundup's plans."""
    names = dict(zip(res["resource_id"], res["name"]))
    return SimpleNamespace(snap=SimpleNamespace(events=evs, resources=res, staff=crew()), plans=planning.Plans(),
                           resource_name=lambda rid: names.get(rid, rid))


def test_the_vehicle_picker_puts_the_same_kind_first_with_seats_and_never_a_trailer_alone():
    res = pd.DataFrame([
        {"resource_id": "B05", "name": "Bus 05", "resource_type": "vehicle", "seats": 24},
        {"resource_id": "TR03", "name": "Trailer 03", "resource_type": "vehicle", "seats": None},
        {"resource_id": "V03", "name": "Van 03", "resource_type": "vehicle", "seats": 12},
        {"resource_id": "V12", "name": "Van 12", "resource_type": "vehicle", "seats": 12},
        {"resource_id": "V14", "name": "Van 14", "resource_type": "vehicle", "seats": None},
    ])
    evs = events(ev("AR - Field Trip", vehicles=["V03"], event_id="trip"),
                 ev("CY - Other Trip", vehicles=["V12"], event_id="other"),  # the same time: Van 12 is booked then
                 ev("AR - New Trip", vehicles=[], event_id="new"))
    ctx = _picker_context(evs, res)
    trip = evs[evs["event_id"] == "trip"].iloc[0].to_dict()
    # In place of a van: the free vans first, then the rest, the booked ones last; never the trailer. Each says
    # places' why (seats by kind, C.VEHICLE_SEATS), in the order Fill this booking and Vehicles & rooms use.
    ids, labels = assign._resource_options(ctx, trip, "vehicle", "V03")
    assert ids == ["V14", "B05", "V12"]
    assert labels == {"V14": "Van 14 · 12 seats · same kind · free", "B05": "Bus 05 · 24 seats · free",
                      "V12": "Van 12 · booked then"}
    assert [c["value"] for c in places.rank_vehicles(trip, res, free_ids=["V14", "B05", "TR03"], instead="V03")] \
        == ids[:2]
    # Beside the van that carries the people, a trailer may go too.
    ids, _ = assign._resource_options(ctx, trip, "vehicle")
    assert ids == ["V14", "B05", "TR03", "V12"]
    # A trip with no vehicle yet never gets a trailer alone.
    new = evs[evs["event_id"] == "new"].iloc[0].to_dict()
    assert "TR03" not in assign._resource_options(ctx, new, "vehicle")[0]


def test_the_horse_picker_says_each_horse_s_lessons_that_day_against_its_limit():
    res = resources_df(("Bramble", "Bramble", "horse"), ("Clover", "Clover", "horse"), ("Dusty", "Dusty", "horse"))
    kw = {"department": "Equestrian", "event_type": "session", "source": "equestrian_schedule", "code": ""}
    evs = events(ev("Private lesson · A.B.", start=f"{WED} 09:00", end=f"{WED} 09:50", equipment=["Bramble"],
                    event_id="l1", **kw),
                 ev("Private lesson · C.D.", start=f"{WED} 10:00", end=f"{WED} 10:50", equipment=["Bramble"],
                    event_id="l2", **kw),
                 ev("Private lesson · E.F.", start=f"{WED} 15:00", end=f"{WED} 15:50", equipment=["Clover"],
                    event_id="l3", **kw),
                 ev("Group lesson", start=f"{WED} 15:00", end=f"{WED} 16:00", equipment=[], event_id="new", **kw))
    ctx = _picker_context(evs, res)
    most, _ = planning.horse_limits(ctx.plans, "Bramble")
    at_most = f", at most {most}" if most else ""
    new = evs[evs["event_id"] == "new"].iloc[0].to_dict()
    ids, labels = assign._resource_options(ctx, new, "horse")
    assert labels == {"Bramble": f"Bramble · 2 lessons that day{at_most}",
                      "Clover": f"Clover · 1 lesson that day{at_most} · booked then",
                      "Dusty": f"Dusty · 0 lessons that day{at_most}"}
    assert ids == ["Dusty", "Bramble", "Clover"]  # free first, then the fewest lessons that day
