"""My schedule (views/my_schedule.py): the week's hours count Monday to Sunday, spots picked up in Roundup
included; Confirm all; the hours someone said they can work read "Usually available"; a planner's picker
starts empty and asks; a booking during time off asks for no answer.

Invented people and bookings, or the invented sample, which is never named here: it is searched for what a test
needs. The pages run in sample mode with data/raw/ pointed at an empty folder, and the clock is pinned to a
Wednesday morning, so nothing depends on the real time of day."""
from __future__ import annotations

import html
import re
from datetime import date, timedelta

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, myday, offers, planning, rules, store, ui
from roundup.views import answer
from roundup.views import my_schedule as my

from .conftest import ev, events, person, staff_df
from .test_pages import errors, h1s, open_as
from .test_todo import NOW, PM, STAFF, VOL, _store, context, fresh

LEAD, VT = "Leadership", "Volunteer team"
MON = date(2026, 12, 14)  # the Monday of NOW's week (NOW: Wed Dec 16, 2026, 7:00 AM)


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)   # never the real time of day


def plain(text: str) -> str:
    """Words as read: HTML entities undone, no-break spaces and word joiners (ui.keep_together) as plain spaces or
    nothing."""
    return html.unescape(str(text)).replace("\u00a0", " ").replace("\u2060", "")


# ---------------------------------------------------------------------------
# Invented people and bookings (pure)
# ---------------------------------------------------------------------------
def crew() -> pd.DataFrame:
    return staff_df(person("pat-ember", name="Pat Ember"), person("sky-larch", name="Sky Larch"),
                    person("ash-cedar", name="Ash Cedar", department="Equestrian"),
                    person("bo-quill", name="Bo Quill", role="manager"),
                    person("wren-vale", role="volunteer", name="Wren Vale", hourly=False))


def pats_weeks() -> pd.DataFrame:
    """Pat's bookings around the week of Mon Dec 14: two before Wednesday, and one either side of the week."""
    return events(
        ev("AR - Last Sunday", start="2026-12-13 09:00", end="2026-12-13 10:00", staff=["pat-ember"], event_id="sun0"),
        ev("AR - Monday Group", start="2026-12-14 09:00", end="2026-12-14 11:00", staff=["pat-ember"], event_id="mon"),
        ev("AR - Tuesday Group", start="2026-12-15 13:00", end="2026-12-15 14:30", staff=["pat-ember"], event_id="tue"),
        ev("AR - Wednesday Group", start="2026-12-16 09:00", end="2026-12-16 11:00", staff=["pat-ember"],
           event_id="wed"),
        ev("AR - Sunday Group", start="2026-12-20 10:00", end="2026-12-20 11:00", staff=["pat-ember"], event_id="sun"),
        ev("AR - Next Monday", start="2026-12-21 09:00", end="2026-12-21 10:00", staff=["pat-ember"], event_id="mon2"),
        ev("AR - Sky Group", start="2026-12-15 09:00", end="2026-12-15 12:00", staff=["sky-larch"], event_id="sky"),
        ev("HR - Sample Lesson", start="2026-12-17 10:00", end="2026-12-17 11:30", event_type="session",
           staff=["sky-larch"], notes="Volunteers: 2 needed", event_id="lesson"),
    )


def test_the_weeks_hours_count_monday_to_sunday_whatever_day_it_is():
    """"Hours, week of Dec 14" is Monday to Sunday: the page opens on Wednesday, and Monday's and Tuesday's
    bookings still count (they used to be left out, 3.5 hours short here). Nothing from the weeks either side."""
    ctx = context(fresh(), STAFF, "pat-ember", evs=pats_weeks(), staff=crew())
    assert my.week_hours(ctx, "pat-ember", date(2026, 12, 16)) == (MON, 6.5, 4)
    assert my.week_hours(ctx, "pat-ember", date(2026, 12, 20)) == (MON, 6.5, 4)  # Sunday: the same week
    assert my.week_hours(ctx, "pat-ember", date(2026, 12, 21)) == (date(2026, 12, 21), 1.0, 1)
    assert my.week_hours(ctx, "sky-larch", date(2026, 12, 16)) == (MON, 4.5, 2)
    assert my.week_hours(ctx, "ash-cedar", date(2026, 12, 16)) == (MON, 0.0, 0)


def test_a_spot_picked_up_in_roundup_counts_in_the_weeks_hours():
    """A volunteer who picked up a spot is never listed in the booking's staff (planning.on_it reads the spot):
    the week's hours count it all the same, where they used to say 0.0."""
    db = fresh()
    db.offer_shift(VT, "lesson", "volunteers", ["wren-vale"])
    rows = db.rows("shift_offers")
    assert db.take_offer(VOL, "wren-vale", int(rows.iloc[-1]["id"])) == store.TAKE_OK
    ctx = context(db, VOL, "wren-vale", evs=pats_weeks(), staff=crew())
    lesson = ctx.by_id["lesson"]
    assert "wren-vale" not in lesson["staff"] and planning.on_it(lesson, "wren-vale")
    assert my.week_hours(ctx, "wren-vale", date(2026, 12, 16)) == (MON, 1.5, 1)
    assert my.week_hours(ctx, "sky-larch", date(2026, 12, 16)) == (MON, 4.5, 2)  # the lesson's own staff, once


def test_confirm_all_counts_what_still_asks_for_a_confirm():
    """What Confirm all confirms is what shows a Confirm on the page: from now on, not answered yet, and not
    during time off (approved or asked for, all day or overlapping hours)."""
    db = fresh()
    db.confirm_shift(STAFF, "pat-ember", "pat-ember", "sun", store.CONFIRMED)
    ctx = context(db, STAFF, "pat-ember", evs=pats_weeks(), staff=crew())
    first, last = date(2026, 12, 16), date(2026, 12, 29)
    shown = my.mine(ctx, "pat-ember", first, last)
    assert my.unanswered(ctx, shown, "pat-ember", first, last, NOW) == ["wed", "mon2"]
    db.propose_availability(STAFF, "pat-ember", "pat-ember", "Time off", "availability_exceptions",
                            day=date(2026, 12, 21), kind="off", start_time="09:30", end_time="12:00")
    ctx = context(db, STAFF, "pat-ember", evs=pats_weeks(), staff=crew())
    assert my.unanswered(ctx, shown, "pat-ember", first, last, NOW) == ["wed"]
    spans = my.time_off_spans(ctx, "pat-ember", first, last)
    assert my.away_from(ctx.by_id["mon2"], spans) == "proposed"   # 9:00-10:00 overlaps 9:30-12:00
    assert my.away_from(ctx.by_id["wed"], spans) == ""
    assert my.away_words("proposed", False) == "Time off asked for: a program manager will find cover."
    assert my.away_words("approved", True) == "Time off: the volunteer team will find cover."
    # Time off that ends before a booking starts leaves it alone; a day off approved covers the whole day.
    db = fresh()
    db.propose_availability(PM, "", "pat-ember", "Time off", "availability_exceptions", day=date(2026, 12, 21),
                            kind="off", start_time="07:00", end_time="08:30")
    db.propose_availability(PM, "", "pat-ember", "Time off", "availability_exceptions", day=date(2026, 12, 16),
                            kind="off")
    ctx = context(db, STAFF, "pat-ember", evs=pats_weeks(), staff=crew())
    spans = my.time_off_spans(ctx, "pat-ember", first, last)
    assert (my.away_from(ctx.by_id["mon2"], spans), my.away_from(ctx.by_id["wed"], spans)) == ("", "approved")
    assert my.unanswered(ctx, my.mine(ctx, "pat-ember", first, last), "pat-ember", first, last, NOW) == ["sun", "mon2"]


def test_the_hours_on_file_read_as_available_not_as_hours_worked():
    db = fresh()
    db.propose_availability(PM, "", "pat-ember", "Wednesdays", "availability_patterns", weekday=2,
                            start_time="09:00", end_time="17:00", effective_from=MON)
    ctx = context(db, STAFF, "pat-ember", evs=pats_weeks(), staff=crew())
    assert plain(my.usually(ctx, "pat-ember", date(2026, 12, 16))) == "Usually available 9:00 AM–5:00 PM"
    assert my.usually(ctx, "pat-ember", date(2026, 12, 17)) == ""    # no hours that day
    assert my.usually(ctx, "sky-larch", date(2026, 12, 16)) == ""    # nothing on file


def test_a_planners_picker_lists_my_programs_first_then_everyone_else():
    db = fresh()
    pm = context(db, PM, programs=["Equestrian"], evs=pats_weeks(), staff=crew())
    assert list(my.pool(pm)["staff_id"]) == ["ash-cedar", "bo-quill", "pat-ember", "sky-larch"]  # no volunteer
    lead = context(db, LEAD, evs=pats_weeks(), staff=crew())
    assert list(my.pool(lead)["staff_id"]) == ["ash-cedar", "bo-quill", "pat-ember", "sky-larch"]
    pm = context(db, PM, programs=["Recreation"], evs=pats_weeks(), staff=crew())
    assert list(my.pool(pm)["staff_id"]) == ["bo-quill", "pat-ember", "sky-larch", "ash-cedar"]




# ---------------------------------------------------------------------------
# The page, on the invented sample
# ---------------------------------------------------------------------------
def seeded() -> pd.DataFrame:
    """The sample's bookings with its store's seed in them, as a staff member or volunteer sees them (each test
    starts from the seed: tests/conftest.py)."""
    snap = data.load_snapshot("sample")
    return planning.merge(snap.events, planning.Plans.from_store(store.Store.open("sample")).published_only(),
                          snap.staff)


def staff_ids(volunteers: bool = False) -> list[str]:
    """The sample's staff (or volunteers) with no time off kept in Roundup's seed: theirs would ask for no Confirm."""
    staff = data.load_snapshot("sample").staff
    off = planning.Plans.from_store(store.Store.open("sample")).availability_exceptions
    away = set(off.loc[off["kind"] == "off", "staff_id"]) if not off.empty else set()
    return sorted(s for s in staff.loc[(staff["role"] == "volunteer") == volunteers, "staff_id"] if s not in away)


def booked(evs: pd.DataFrame, staff_id: str, first: date, last: date) -> pd.DataFrame:
    """The person's timed bookings that start from `first` to `last`, cancelled ones left out."""
    found = evs[planning.on_mask(evs, staff_id) & (evs["status"] != "cancelled") & ~evs["all_day"].astype(bool)]
    return found[(found["start"].dt.date >= first) & (found["start"].dt.date <= last)]


def waiting(evs: pd.DataFrame, staff_id: str, first: date, last: date) -> list[str]:
    """What still asks this person for a Confirm, from `first` to `last` (seed answers counted)."""
    plans = planning.Plans.from_store(store.Store.open("sample"))
    on = evs[planning.on_mask(evs, staff_id) & (evs["status"] != "cancelled")]
    on = on[(on["start"].dt.date >= first) & (on["start"].dt.date <= last)]
    return [e["event_id"] for e in on.to_dict("records")
            if answer.answerable(e, NOW) and not planning.answer_for(plans, e["event_id"], staff_id)]


def own_week(at) -> str:
    """My schedule's week in words, under the toolbar ("6½ of 40 hours this week · 4 days working"); never a tile."""
    assert not at.metric  # no tiles (Wave 22)
    [line] = [re.search(r"<span>(.*?)</span></p>", m.value).group(1) for m in at.markdown if "rb-dp-week" in m.value]
    return " ".join(plain(line).split())


def week_line(at) -> str:
    """Someone's schedule's week in words ("8¾ of 41 h this week · days off Sat, Sun"), "" when it isn't shown."""
    return next((plain(re.sub(r"<[^>]+>", " ", m.value)).strip() for m in at.markdown if "rb-dp-week" in m.value), "")


def yeses(at) -> list:
    return [b for b in at.button if str(b.key or "").endswith("-yes")]


def test_a_staff_members_hours_include_the_days_before_today(monkeypatch):
    """The page opens on Wednesday, Dec 16: someone with bookings on Monday or Tuesday too gets the whole week."""
    evs = seeded()
    sid = next(s for s in staff_ids() if not booked(evs, s, MON, NOW.date() - timedelta(days=1)).empty
               and not booked(evs, s, NOW.date(), MON + timedelta(days=6)).empty)
    week = booked(evs, sid, MON, MON + timedelta(days=6)).copy()
    week["staff"] = [[sid]] * len(week)
    whole = float(rules.staff_daily_hours(week)["hours"].sum())
    assert float(rules.staff_daily_hours(week[week["start"].dt.date < NOW.date()])["hours"].sum()) > 0
    at = open_as(monkeypatch, "my", STAFF, view_person=sid)
    assert errors(at) == []
    assert own_week(at).startswith(f"{myday.hours_short(whole).removesuffix(' h')} ")
    assert "this week" in own_week(at)  # Monday Dec 14 to Sunday: the week the page opens in


def test_a_volunteer_who_picked_up_a_spot_has_hours(monkeypatch):
    """A sample volunteer with nothing that week picks up a spot (offered by the volunteer team, as on Home):
    their week has its hours, where it used to say 0.0."""
    evs = seeded()
    vol = next(s for s in staff_ids(volunteers=True) if booked(evs, s, MON, MON + timedelta(days=6)).empty)
    week = evs[(evs["start"] > pd.Timestamp(NOW)) & (evs["start"].dt.date <= MON + timedelta(days=6))
               & ~evs["all_day"].astype(bool) & (evs["status"] != "cancelled")]
    spot = next(e for e in week.sort_values("start").to_dict("records")
                if any(kind == "volunteers" for kind, _ in offers.offerable(e)))
    at = open_as(monkeypatch, "my", VOL, view_volunteer=vol)
    assert errors(at) == [] and own_week(at) == "Nothing booked this week"
    db = _store(at)
    db.offer_shift(VT, spot["event_id"], "volunteers", [vol])
    rows = db.rows("shift_offers")
    assert db.take_offer(VOL, vol, int(rows[rows["staff_id"] == vol].iloc[-1]["id"])) == store.TAKE_OK
    at.run()
    assert errors(at) == []
    line = own_week(at)
    assert line.endswith("this week · 1 day working") and not line.startswith(("0 ", "Nothing"))


def test_confirm_all_confirms_every_shift_still_waiting(monkeypatch):
    evs = seeded()
    last = NOW.date() + timedelta(days=C.MY_SCHEDULE_DAYS - 1)
    sid = next(s for s in staff_ids() if len(waiting(evs, s, NOW.date(), last)) >= 3)
    ids = waiting(evs, sid, NOW.date(), last)
    at = open_as(monkeypatch, "my", STAFF, view_person=sid)
    assert errors(at) == []
    assert len(yeses(at)) == len(ids)
    every = at.button(key="my-all")
    assert every.label == answer.confirm_all_label(len(ids)) == f"Confirm all {len(ids)} bookings"
    every.click().run()
    assert errors(at) == []
    plans = planning.Plans.from_store(_store(at))
    assert [planning.answer_for(plans, i, sid) for i in ids] == ["confirmed"] * len(ids)
    assert not yeses(at) and not [b for b in at.button if b.key == "my-all"]
    assert any(f"Confirmed: {len(ids)} shifts." in m.value for m in at.markdown)


def test_a_planners_picker_starts_empty_and_asks(monkeypatch):
    for role in (PM, LEAD):
        at = open_as(monkeypatch, "my", role)
        assert errors(at) == []
        picker = at.selectbox(key="my_person")
        assert picker.value is None and picker.proto.placeholder == "Pick a person"
        assert [plain(h) for h in h1s(at)] == ["My schedule: Someone's schedule"]
        assert [i.value for i in at.info] == [my.PICK]
        assert not at.metric and not at.get("download_button")
    # Picking someone shows their schedule; so does Find, which picks them before the page opens.
    sid = staff_ids()[0]
    name = data.load_snapshot("sample").staff.set_index("staff_id").loc[sid, "name"]
    picker.set_value(sid).run()
    assert errors(at) == []
    # The dates shown are on the title row: "Ellis Heron's schedule · Mon Dec 14 – Sun Dec 20".
    assert re.search(rf"{re.escape(name)}'s schedule · \w{{3}} \w{{3}} \d+( – \w{{3}} \w{{3}} \d+)?$",
                     " ".join(plain(h1s(at)[0]).split())) and week_line(at) and not at.info
    at = open_as(monkeypatch, "my", PM, my_person=sid)
    assert errors(at) == [] and at.selectbox(key="my_person").value == sid and not at.info


def test_a_program_managers_own_programs_come_first(monkeypatch):
    at = open_as(monkeypatch, "my", PM, **{ui.MY_PROGRAMS_KEY: ["Equestrian"]})
    assert errors(at) == []
    staff = data.load_snapshot("sample").staff
    staff = staff[staff["role"] != "volunteer"]
    own = staff[staff["department"] == "Equestrian"].sort_values("name")
    rest = staff[staff["department"] != "Equestrian"].sort_values("name")
    assert len(own) and len(rest)
    labels = my.option_labels(pd.concat([own, rest]))
    assert list(at.selectbox(key="my_person").options) == [labels[r["staff_id"]] for r in
                                                           [*own.to_dict("records"), *rest.to_dict("records")]]


def test_no_confirm_during_time_off_asked_for(monkeypatch):
    """A staff member asks for a day off with bookings on it: they say a program manager will find cover, in
    place of Confirm and Can't make it, and Confirm all leaves them out."""
    evs = seeded()
    day = NOW.date() + timedelta(days=1)
    sid = next(s for s in staff_ids() if waiting(evs, s, day, day))
    off = waiting(evs, sid, day, day)
    at = open_as(monkeypatch, "my", STAFF, view_person=sid)
    before = len(yeses(at))
    _store(at).propose_availability(STAFF, sid, sid, "Time off", "availability_exceptions", day=day, kind="off")
    at.run()
    assert errors(at) == []
    assert len(yeses(at)) == before - len(off)
    shown = " ".join(m.value for m in at.markdown)
    assert shown.count("Time off asked for: a program manager will find cover.") == len(off)
    every = [b.label for b in at.button if b.key == "my-all"]
    assert every == ([answer.confirm_all_label(len(yeses(at)))] if len(yeses(at)) >= 2 else [])


def test_the_page_says_usually_available_never_weekly_hours(monkeypatch):
    evs = seeded()
    plans = planning.Plans.from_store(store.Store.open("sample"))
    last = NOW.date() + timedelta(days=C.MY_SCHEDULE_DAYS - 1)
    sid = next(s for s in staff_ids()
               if any(planning.hours_on(plans, s, d) for d in booked(evs, s, NOW.date(), last)["start"].dt.date))
    at = open_as(monkeypatch, "my", STAFF, view_person=sid)
    assert errors(at) == []
    captions = [plain(c.value) for c in at.caption]
    assert any(c.startswith("Usually available ") for c in captions)
    assert not any("Weekly hours:" in c for c in captions)


def test_time_off_reads_as_words():
    """Time off in the side column is a line of words, never a reason: where it's kept and where it stands."""
    assert my.off_words({"Day": "Mon Dec 21", "Time": "all day", "Status": "On the calendar", "Kept in": "Outlook"}) \
        == "all day · On the Outlook calendar"
    assert my.off_words({"Day": "Tue Dec 22", "Time": "9:00 AM–12:00 PM", "Status": "Waiting for approval",
                         "Kept in": "Roundup"}) == "9:00 AM–12:00 PM · Waiting for approval in Roundup"


def test_the_side_column_lists_wrap_never_a_table_that_cuts_them(monkeypatch):
    """Weekly hours and Time off are lists whose words wrap in the narrow side column (ui._kv), not canvas tables
    that cut "On the calendar" off at their edge."""
    plans = planning.Plans.from_store(store.Store.open("sample"))
    sid = next(s for s in staff_ids() if planning.pattern_text(plans, s, NOW.date()))
    at = open_as(monkeypatch, "my", STAFF, view_person=sid)
    _store(at).propose_availability(STAFF, sid, sid, "Time off", "availability_exceptions",
                                    day=NOW.date() + timedelta(days=2), kind="off")
    at.run()
    assert errors(at) == []
    assert not at.main.dataframe
    lists = [plain(m.value) for m in at.markdown if "rb-kv" in m.value]
    assert len(lists) == 2
    assert all(f"<dt>{wd}</dt>" in lists[0] for wd in ("Monday", "Sunday"))
    assert "Waiting for approval in Roundup" in lists[1]


# ---------------------------------------------------------------------------
# Someone's schedule by address: /my?person=<staff id>&day=<date>&span=day|week (the day panel's "Their day" and
# "Their week"), for a role that plans
# ---------------------------------------------------------------------------
def names() -> dict[str, str]:
    staff = data.load_snapshot("sample").staff
    return dict(zip(staff["staff_id"], staff["name"]))


def dates_shown(at) -> list[str]:
    """The dates shown, as the title row reads them ("Thu Dec 17", "Mon Dec 14 – Sun Dec 20"; Wave 22: on the title
    row, no longer a line of their own in the toolbar)."""
    day = r"[A-Z][a-z]{2} [A-Z][a-z]{2} \d{1,2}"
    titles = [" ".join(plain(re.sub(r"<[^>]+>", " ", h)).split()) for h in h1s(at)]
    return [m.group(1) for m in (re.search(rf"'s schedule · ({day}(?: – {day})?)$", t) for t in titles) if m]


def address(at) -> tuple:
    return tuple(at.query_params.get(k) for k in ("person", "day", "span"))


def test_a_link_opens_someones_day_or_week_for_a_role_that_plans(monkeypatch):
    sid = staff_ids()[0]
    for role in (PM, LEAD):
        at = open_as(monkeypatch, "my", role, query={"person": sid, "day": "2026-12-17", "span": "day"})
        assert errors(at) == []
        assert at.selectbox(key="my_person").value == sid and not at.info
        assert f"{names()[sid]}'s schedule · " in " ".join(plain(h1s(at)[0]).split())
        assert at.button_group(key=my.SPAN_KEY).value == my.DAY
        assert dates_shown(at) == ["Thu Dec 17"]
        assert " h this week" in week_line(at)  # Dec 17 is in this week (Mon Dec 14 to Sun Dec 20)
        assert address(at) == (sid, "2026-12-17", "day")  # kept, so the link reloads: a staff id, never a name
        at = open_as(monkeypatch, "my", role, query={"person": sid, "day": "2026-12-17", "span": "week"})
        assert errors(at) == []
        assert at.button_group(key=my.SPAN_KEY).value == my.WEEK
        assert dates_shown(at) == ["Mon Dec 14 – Sun Dec 20"]
        assert address(at) == (sid, "2026-12-17", "week")


def test_the_address_follows_the_page_and_never_undoes_a_choice_made_on_it(monkeypatch):
    first, second = staff_ids()[:2]
    at = open_as(monkeypatch, "my", PM, query={"person": first, "day": "2026-12-17", "span": "day"})
    at.button(key="my_next").click().run()  # one day on: the arrows step by what "Show" shows
    assert errors(at) == [] and dates_shown(at) == ["Fri Dec 18"]
    assert address(at) == (first, "2026-12-18", "day")
    at.selectbox(key="my_person").set_value(second).run()
    assert errors(at) == [] and address(at) == (second, "2026-12-18", "day")
    at.run()  # the address it left behind opens them again, never the first person
    assert at.selectbox(key="my_person").value == second and dates_shown(at) == ["Fri Dec 18"]
    at.button_group(key=my.SPAN_KEY).set_value(my.WEEK).run()
    assert errors(at) == [] and dates_shown(at) == ["Mon Dec 14 – Sun Dec 20"]
    assert address(at) == (second, "2026-12-18", "week")
    at.button_group(key=my.SPAN_KEY).set_value(my.TWO_WEEKS).run()
    assert errors(at) == [] and dates_shown(at) == ["Fri Dec 18 – Thu Dec 31"]
    assert address(at) == (second, "2026-12-18", None)  # two weeks is the page's own way: no span
    # Find picks someone before the page opens (views/search.py): the address follows that too, on their week
    # (Someone's schedule opens on the week).
    at = open_as(monkeypatch, "my", PM, my_person=second)
    assert errors(at) == [] and address(at)[0] == second and at.button_group(key=my.SPAN_KEY).value == my.WEEK
    assert address(at)[2] == "week"


def test_a_link_to_someone_the_picker_doesnt_list_opens_nobody(monkeypatch):
    vol = staff_ids(volunteers=True)[0]
    for person in ("not-on-the-staff-list", vol):
        at = open_as(monkeypatch, "my", PM, query={"person": person, "day": "2026-12-17", "span": "day"})
        assert errors(at) == []
        assert at.selectbox(key="my_person").value is None and [i.value for i in at.info] == [my.PICK]


def test_a_staff_member_or_volunteer_is_shown_their_own_whatever_the_address_says(monkeypatch):
    own, other = staff_ids()[:2]
    vol = staff_ids(volunteers=True)[0]
    for role, state in ((STAFF, {"view_person": own}), (VOL, {"view_volunteer": vol})):
        at = open_as(monkeypatch, "my", role, query={"person": other, "day": "2026-12-17", "span": "day"}, **state)
        assert errors(at) == []
        assert not [s for s in at.selectbox if s.key == "my_person"]
        assert not any(names()[other] in plain(h) for h in h1s(at))
        assert at.button_group(key=my.SPAN_KEY).value == my.TWO_WEEKS  # the address picked nothing for them
        assert at.query_params.get("person") == other  # left as it was: never rewritten to their own id


def test_my_calendar_file_reads_the_notes_as_details_does(monkeypatch):
    """The .ics under My schedule passes the staff list and Roundup's plans (ics.to_ics(roster=, plans=)), as the
    Calendar's download does: nobody who said in Roundup they can't make a booking is named back on it by a note
    line, and no volunteer is named, in any mode."""
    from roundup import people

    from .test_approvals_count import captured_downloads
    seen: list = []
    real = my.to_ics

    def spy(events, cal_name, roster=None, plans=None):
        seen.append((roster, plans))
        return real(events, cal_name, roster=roster, plans=plans)

    monkeypatch.setattr(my, "to_ics", spy)
    got = captured_downloads(monkeypatch)
    evs = seeded()
    sid = next(s for s in staff_ids() if not booked(evs, s, NOW.date(), NOW.date() + timedelta(days=13)).empty)
    at = open_as(monkeypatch, "my", STAFF, view_person=sid)
    assert errors(at) == []
    [(roster, plans)] = seen
    assert isinstance(roster, people.Roster) and plans is not None
    [body] = [b for label, b in got if str(label).startswith("Add these to my calendar")]
    text = body.decode("utf-8")
    volunteers = [names()[v] for v in staff_ids(volunteers=True)]
    assert not [n for n in volunteers if n in text or people.short_name(n) in text]
