"""Program schedules for everyone: volunteers named only where the rules allow it, a staff member or volunteer
opening on their own program without the planners' tabs, plain words where setup steps used to show, and
Equestrian's "Lessons that still need volunteers" listing only what is still to come.

Invented data only. Page tests run the sample (invented) data with data/raw/ pointed at an empty folder, and the
clock is pinned, so nothing here depends on the real date or time of day.
"""
from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import access, data, people, planning, ui
from roundup import config as C
from roundup.views import programs

from .conftest import ev, events, person, staff_df
from .test_pages import RUNNER, errors, h1s

NOW = datetime(2026, 12, 15, 9, 0)  # Tue Dec 15, 2026: inside the sample's copy (Nov 30 – Jan 4)
WEEK = [date(2026, 12, 14) + timedelta(days=i) for i in range(7)]
SETUP_WORDS = ("config.py", "refresh-data", "OUTLOOK_CALENDARS", "SKI_CALENDAR_SHARED", "data/raw")
VOLUNTEER_WORDS = ("Wren", "Vale", "Rue", "Aster")  # the invented volunteers below, first and last names
NBSP = "\u00a0"  # a board keeps a time or a name on one line with these (ui.keep_together)


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    """Never real data (data/raw/ is an empty folder), and one fixed "now"."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)


def _open(monkeypatch, role: str, person_id: str = "", query: dict | None = None) -> AppTest:
    """Program schedules as `role`; a staff member or volunteer is `person_id`, picked under View as."""
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "programs")
    at = AppTest.from_file(RUNNER, default_timeout=120)
    at.session_state["view_role"] = role
    if person_id:
        at.session_state["view_volunteer" if role == "Volunteer" else "view_person"] = person_id
    for k, v in (query or {}).items():
        at.query_params[k] = v
    if "day" in (query or {}):
        at.session_state[ui.RUNS_KEY] = 1  # a link inside a session: a day gone by opens (tests/test_today.py)
    at.run()
    return at


def _qp(at, key: str) -> str | None:
    value = at.query_params.get(key)
    return value[0] if isinstance(value, list) else value


def _texts(at) -> str:
    """Every line of text on the page, as a reader sees it."""
    return html.unescape(" ".join([m.value for m in at.markdown] + [c.value for c in at.caption]
                                  + [b.label for b in at.button] + [i.value for i in at.info]))


def _team() -> pd.DataFrame:
    return staff_df(person("pat-ember", name="Pat Ember", department="Ski & Snowboard"),
                    person("wren-vale", role="volunteer", name="Wren Vale", hourly=False, department="Ski & Snowboard"),
                    person("rue-aster", role="volunteer", name="Rue Aster", hourly=False, department="Ski & Snowboard"))


def _ctx(mode: str, rows: list[dict], role: str = "Leadership", folder: Path = Path("."),
         staff: pd.DataFrame | None = None, staff_id: str = "") -> ui.Context:
    """A session on invented events. Each row's `cal` is the calendar it is on (the loader works it out)."""
    evs = events(*rows) if rows else events()
    evs["cal"] = [r.get("cal", "other") for r in rows]
    evs["cals"] = [[c] for c in evs["cal"]]
    snap = data.Snapshot(mode, folder, evs, _team() if staff is None else staff, pd.DataFrame())
    return ui.Context(snap, pd.DataFrame(), pd.DataFrame(), ui.View(role=role, staff_id=staff_id),
                      date(2026, 12, 15))


def _ski_lesson(staff=("pat-ember", "wren-vale", "rue-aster"), **kw) -> dict:
    return ev("BI SKI · A.B.", "2026-12-15 09:00", "2026-12-15 12:00", event_id="ski-1", source="ski_schedule",
              event_type="individual lesson", department="Ski & Snowboard", code="", cal="ski", staff=list(staff),
              **kw)


def _drawn(monkeypatch, draw) -> str:
    """What a view puts on screen (markdown, captions and notes), as text, without a browser."""
    out: list[str] = []
    for name in ("markdown", "caption", "info"):
        monkeypatch.setattr(programs.st, name, lambda body="", *a, **k: out.append(str(body)))
    draw()
    return html.unescape(" ".join(out))


# ---------------------------------------------------------------------------
# 1. Volunteers: first name and initial where the rules allow it, otherwise counted; never a full name
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("mode", ["real", "sample"])
def test_a_ski_lesson_names_its_volunteers_only_where_the_rules_allow(monkeypatch, mode):
    monkeypatch.setattr(C, "SHOW_VOLUNTEER_NAMES", False)
    ctx = _ctx(mode, [_ski_lesson()])
    # A board cell keeps a first name and its initial on one line (no-break spaces): read as plain spaces.
    cell = programs._ski_cell(ctx.snap.events.to_dict("records")[0], ctx, {"wren-vale", "rue-aster"}).replace(NBSP, " ")
    assert "Wren Vale" not in cell and "Rue Aster" not in cell  # never a full name
    if mode == "sample":  # the invented names: first name and initial
        assert "with Wren V., Rue A." in cell
    else:  # real data with volunteer names off: how many, never who
        assert "with 2 volunteers" in cell
        assert not any(w in cell for w in VOLUNTEER_WORDS)


def test_one_volunteer_is_counted_in_words_and_named_once_the_setting_is_on(monkeypatch):
    monkeypatch.setattr(C, "SHOW_VOLUNTEER_NAMES", False)
    ctx = _ctx("real", [_ski_lesson(staff=["pat-ember", "wren-vale"])])
    lesson = ctx.snap.events.to_dict("records")[0]
    cell = programs._ski_cell(lesson, ctx, {"wren-vale"}).replace(NBSP, " ")
    assert "with 1 volunteer" in cell and "1 volunteers" not in cell and "Wren" not in cell
    # With real data, names show only once SHOW_VOLUNTEER_NAMES is on, and then as first name and initial.
    monkeypatch.setattr(C, "SHOW_VOLUNTEER_NAMES", True)
    cell = programs._ski_cell(lesson, ctx, {"wren-vale"}).replace(NBSP, " ")
    assert "with Wren V." in cell and "Vale" not in cell


def _week_rows() -> list[dict]:
    return [_ski_lesson(),  # two volunteers on the ski sheet
            ev("Sample Trail Day", "2026-12-16 09:00", "2026-12-16 12:00", event_id="trail", cal="volunteers",
               staff=["wren-vale"], notes="Volunteers: 1 needed"),  # one on it, and one more asked for
            ev("Sample Desk Help", "2026-12-17 13:00", "2026-12-17 16:00", event_id="desk", cal="volunteers",
               tags=[f"{planning.VOL_ADDED_TAG}:rue-aster"])]  # a spot picked up in Roundup


@pytest.mark.parametrize("mode,names_on", [("real", False), ("real", True), ("sample", False)])
def test_the_volunteers_board_counts_volunteers_and_never_names_them(monkeypatch, mode, names_on):
    # A week's board isn't a Day or Agenda view: nobody is named, whatever the data and the names setting.
    monkeypatch.setattr(C, "SHOW_VOLUNTEER_NAMES", names_on)
    ctx = _ctx(mode, _week_rows())
    text = _drawn(monkeypatch, lambda: programs.view_volunteers(ctx, "volunteers", WEEK, date(2026, 12, 15)))
    assert not any(w in text for w in VOLUNTEER_WORDS)
    # One row per booking, each day's count in its cell ("1 of 2" while it asks for more), and the totals.
    for title in ("BI SKI · A.B.", "Sample Trail Day", "Sample Desk Help"):
        assert f"class='rb-name'>{title}</th>" in text
    # The count alone, kept on one line ("1 of 2" never wraps from its numbers), so a day keeps the narrow column a
    # number needs and the week fits; in full on a hover and for a screen reader.
    cells = re.findall(r'<button type="button" class="rb-cell[^"]*"[^>]*>(.*?)<small>', text)
    assert sorted(c.replace(NBSP, " ").lstrip("!✓?✕ ") for c in cells) == ["1", "1 of 2", "2"]
    assert all(" " not in c and "volunteer" not in c for c in cells), cells
    for full in ("2 volunteers", "1 of 2 volunteers", "1 volunteer"):
        assert f'title="{full}"' in text.replace(NBSP, " "), full
    assert "<b>2</b> volunteers this week" in text
    assert "Volunteers are counted here, never named." in text


@pytest.mark.parametrize("role,planner", [("Leadership", True), ("Volunteer team", True),
                                          ("Staff member", False), ("Volunteer", False)])
def test_an_empty_volunteers_week_says_so_in_plain_words(monkeypatch, tmp_path, role, planner):
    ctx = _ctx("real", [ev("AR - Sample Group", "2026-12-16 09:00", "2026-12-16 12:00", cal="rec")], role=role,
               folder=tmp_path)
    text = _drawn(monkeypatch, lambda: programs.view_volunteers(ctx, "volunteers", WEEK, date(2026, 12, 15)))
    assert "No volunteer shifts this week." in text
    # Planning roles hear where volunteer shifts come from; nobody is shown a folder or a setting.
    assert ("HandsOn Connect shifts show once the volunteer team's export is loaded." in text) is planner
    assert not any(w in text for w in SETUP_WORDS)


def test_an_empty_week_with_the_handson_export_loaded_says_only_that_it_is_empty(monkeypatch, tmp_path):
    drops = tmp_path / C.MANUAL_DIR.name
    drops.mkdir()
    (drops / "handson_shifts.csv").write_text("Opportunity,Date,Start Time,End Time\n"
                                              "Sample Trail Crew,2026-12-28,9:00 AM,12:00 PM\n", encoding="utf-8")
    ctx = _ctx("real", [ev("AR - Sample Group", "2026-12-16 09:00", "2026-12-16 12:00", cal="rec")],
               folder=tmp_path)
    text = _drawn(monkeypatch, lambda: programs.view_volunteers(ctx, "volunteers", WEEK, date(2026, 12, 15)))
    assert "No volunteer shifts this week." in text and "HandsOn Connect" not in text


def test_the_sample_volunteers_board_names_no_sample_volunteer(monkeypatch, sample_snapshot):
    at = _open(monkeypatch, "Volunteer team", query={"cal": "volunteers", "day": "2026-12-08"})
    assert errors(at) == []
    text = _texts(at)
    assert "volunteers this week" in text and "never named" in text  # the board is there
    vols = sample_snapshot.staff[sample_snapshot.staff["role"] == "volunteer"]
    assert len(vols)
    for name in vols["name"]:
        assert name not in text and people.short_name(name) not in text, name


# ---------------------------------------------------------------------------
# 2. A staff member or volunteer opens on their own program
# ---------------------------------------------------------------------------
def _personal(role: str, staff_id: str, rows: list[dict], staff: pd.DataFrame | None = None) -> ui.Context:
    team = staff_df(person("sky-larch", department="Equestrian"), person("ash-cedar", department=C.UNASSIGNED),
                    person("wren-vale", role="volunteer", hourly=False, department="")) if staff is None else staff
    return _ctx("sample", rows, role=role, staff=team, staff_id=staff_id)


def _booking(day: int, cal: str, **kw) -> dict:
    return ev(f"Sample booking {cal} {day}", f"2026-12-{day:02d} 09:00", f"2026-12-{day:02d} 11:00", cal=cal, **kw)


def test_a_staff_member_or_volunteer_opens_on_their_own_program():
    rows = [_booking(16, "rec", staff=["sky-larch"]),
            _booking(16, "equestrian", staff=["ash-cedar"]), _booking(17, "equestrian", staff=["ash-cedar"]),
            _booking(18, "rec", staff=["ash-cedar"]),
            *[_booking(d, "staff", staff=["ash-cedar"], event_type="time off") for d in (21, 22, 23)],  # not a program
            *[_booking(d, "rec", staff=["ash-cedar"]) for d in (29, 30, 31)],  # past the next 14 days
            _booking(17, "equestrian", tags=[f"{planning.VOL_ADDED_TAG}:wren-vale"])]  # picked up in Roundup
    # Their department's program first, wherever their bookings are.
    assert programs._own_cal(_personal("Staff member", "sky-larch", rows)) == "equestrian"
    assert programs._role_cal(_personal("Staff member", "sky-larch", rows)) == "equestrian"
    # No program for their department: where most of their bookings in the next 14 days are.
    assert programs._own_cal(_personal("Staff member", "ash-cedar", rows)) == "equestrian"
    # A spot a volunteer picked up in Roundup is one of their bookings.
    assert programs._role_cal(_personal("Volunteer", "wren-vale", rows)) == "equestrian"
    # Nothing to go on: no program of their own, so the page opens where it always has (Ski & Snowboard).
    assert programs._own_cal(_personal("Staff member", "", rows)) is None
    assert programs._own_cal(_personal("Staff member", "not-on-the-list", rows)) is None
    assert programs._own_cal(_personal("Volunteer", "wren-vale", [])) is None
    empty = staff_df()
    assert programs._own_cal(_personal("Staff member", "ash-cedar", rows, staff=empty)) == "equestrian"


def test_a_recreation_instructor_opens_on_rec_and_an_address_still_wins(monkeypatch, sample_snapshot):
    staff = sample_snapshot.staff
    rec = staff[(staff["role"] == "instructor") & (staff["department"] == "Recreation")].sort_values("name")
    assert len(rec)
    sid = rec["staff_id"].iloc[0]
    at = _open(monkeypatch, "Staff member", sid, {"day": "2026-12-15"})
    assert errors(at) == []
    assert at.session_state["prog_cal"] == "rec" and _qp(at, "cal") == "rec"
    assert html.unescape(h1s(at)[0]).startswith(f"Program schedules · {C.CALENDARS['rec']['label']}")
    at = _open(monkeypatch, "Staff member", sid, {"day": "2026-12-15", "cal": "equestrian"})
    assert errors(at) == [] and at.session_state["prog_cal"] == "equestrian"


def test_switching_to_a_volunteer_opens_their_program_not_the_one_left_open(monkeypatch, sample_snapshot):
    at = _open(monkeypatch, "Leadership", query={"day": "2026-12-15"})
    at.selectbox(key="prog_pick").set_value("lodge").run()
    assert errors(at) == [] and at.session_state["prog_cal"] == "lodge"
    at.selectbox(key="view_role").set_value("Volunteer").run()
    assert errors(at) == []
    staff = sample_snapshot.staff
    sid = at.session_state["view_volunteer"]
    dept = staff.loc[staff["staff_id"] == sid, "department"].iloc[0]
    # The sample's volunteers help Ski & Snowboard: that is where the page goes.
    assert at.session_state["prog_cal"] == C.DEPARTMENT_CALENDARS[dept] != "lodge"
    assert _qp(at, "cal") == at.session_state["prog_cal"]


def test_switching_to_an_equestrian_instructor_opens_equestrian(monkeypatch, sample_snapshot):
    staff = sample_snapshot.staff
    eq = staff[(staff["role"] == "instructor") & (staff["department"] == "Equestrian")].sort_values("name")
    assert len(eq)
    at = _open(monkeypatch, "Leadership", query={"day": "2026-12-15"})
    at.selectbox(key="prog_pick").set_value("lodge").run()
    assert at.session_state["prog_cal"] == "lodge"
    at.session_state["view_person"] = eq["staff_id"].iloc[0]
    at.selectbox(key="view_role").set_value("Staff member").run()
    assert errors(at) == []
    assert at.session_state["prog_cal"] == "equestrian" and _qp(at, "cal") == "equestrian"


# ---------------------------------------------------------------------------
# 3. Planners' tabs: only for the roles that plan
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("cal,hidden", [("ski", {"Calendar", "Audit", "Lesson coverage"}),
                                        ("equestrian", {"Does it match?"})])
def test_staff_and_volunteers_get_no_planners_tabs(monkeypatch, cal, hidden):
    for role in ("Staff member", "Volunteer"):
        at = _open(monkeypatch, role, query={"cal": cal, "day": "2026-12-15"})
        assert errors(at) == []
        labels = {t.label for t in at.tabs}
        assert labels and not labels & hidden, (role, labels)
    at = _open(monkeypatch, "Program manager", query={"cal": cal, "day": "2026-12-15"})
    # The ski Calendar is drawn only once the team's Outlook calendar is connected (programs.ski_calendar_connected).
    planners = hidden - ({"Calendar"} if cal == "ski" and not programs.ski_calendar_connected() else set())
    assert errors(at) == [] and planners <= {t.label for t in at.tabs}


def test_an_address_naming_a_hidden_tab_opens_the_first(monkeypatch):
    at = _open(monkeypatch, "Staff member", query={"cal": "ski", "tab": "salesforce-match", "day": "2026-12-15"})
    assert errors(at) == []
    assert at.session_state["prog_tab_ski"] == "Day" and _qp(at, "tab") is None
    assert "Salesforce and the sheet disagree" not in _texts(at)
    assert "The Audit tab" not in _texts(at)  # the Day board's key doesn't point to a hidden tab
    # A manager's old link opens the Audit, which took the Salesforce match tab's place (its half-day totals in it).
    # A manager opens on Day, so the address keeps the Audit's tab.
    at = _open(monkeypatch, "Program manager", query={"cal": "ski", "tab": "salesforce-match", "day": "2026-12-15"})
    assert errors(at) == []
    assert at.session_state["prog_tab_ski"] == "Audit" and _qp(at, "tab") == "audit"


# ---------------------------------------------------------------------------
# 3b. On duty & time off is the planners' own: a staff member or volunteer never reads a colleague's time off
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("role", ["Staff member", "Volunteer"])
def test_on_duty_and_time_off_is_closed_to_staff_and_volunteers(monkeypatch, role):
    """The cp2 review: /programs?as=volunteer&cal=staff listed every colleague's OFF and Time off cards. The program
    isn't in their list, and an address naming it opens their own program."""
    at = _open(monkeypatch, role, query={"cal": "staff", "day": "2026-12-15"})
    assert errors(at) == []
    assert at.session_state["prog_cal"] != "staff" and _qp(at, "cal") == at.session_state["prog_cal"]
    keys = at.selectbox(key="prog_pick").options  # the Program picker (the side list's place, Wave 16)
    labels = [o.split(" · ")[0] for o in keys]
    assert C.CALENDARS["staff"]["label"] not in labels and C.CALENDARS["rec"]["label"] in labels
    assert C.CALENDARS["staff"]["label"] not in " ".join(h1s(at))


@pytest.mark.parametrize("role", ["Program manager", "Leadership", "Lodge & operations"])
def test_the_roles_that_plan_keep_on_duty_and_time_off(monkeypatch, role):
    at = _open(monkeypatch, role, query={"cal": "staff", "day": "2026-12-15"})
    assert errors(at) == [] and at.session_state["prog_cal"] == "staff" and _qp(at, "cal") == "staff"
    assert C.CALENDARS["staff"]["label"] in [o.split(" · ")[0] for o in at.selectbox(key="prog_pick").options]


def test_switching_to_a_staff_member_leaves_on_duty_and_time_off(monkeypatch, sample_snapshot):
    at = _open(monkeypatch, "Leadership", query={"day": "2026-12-15"})
    at.selectbox(key="prog_pick").set_value("staff").run()
    assert errors(at) == [] and at.session_state["prog_cal"] == "staff"
    at.selectbox(key="view_role").set_value("Volunteer").run()
    assert errors(at) == [] and at.session_state["prog_cal"] != "staff" and _qp(at, "cal") != "staff"


def _time_off_week() -> list[dict]:
    """A Recreation week with two people's time off on its calendar, and a ski week with the same."""
    off = dict(event_type="time off", all_day=False)
    return [_booking(16, "rec", staff=["sky-larch"]),
            _booking(16, "rec", staff=["sky-larch"], event_id="off-sky", **off),
            _booking(17, "rec", staff=["ash-cedar"], event_id="off-ash", **off),
            ev("BI SKI · A.B.", "2026-12-16 09:00", "2026-12-16 12:00", event_id="ski-1", source="ski_schedule",
               event_type="individual lesson", department="Ski & Snowboard", code="", cal="ski", staff=["sky-larch"]),
            ev("Ash Cedar OFF", "2026-12-17 09:00", "2026-12-17 16:00", event_id="ski-off-ash", source="ski_schedule",
               event_type="time off", department="Ski & Snowboard", code="", cal="ski", staff=["ash-cedar"]),
            ev("Sky Larch OFF", "2026-12-18 09:00", "2026-12-18 16:00", event_id="ski-off-sky", source="ski_schedule",
               event_type="time off", department="Ski & Snowboard", code="", cal="ski", staff=["sky-larch"])]


@pytest.mark.parametrize("role", ["Staff member", "Volunteer"])
def test_a_board_shows_a_staff_member_their_own_time_off_and_no_colleagues(role):
    sid = "sky-larch" if role == "Staff member" else "wren-vale"
    ctx = _personal(role, sid, _time_off_week())
    kept = set(programs._own_time_off_only(ctx, ctx.snap.events)["event_id"])
    assert "off-ash" not in kept and "ski-off-ash" not in kept  # a colleague's, never
    assert ("off-sky" in kept) is (role == "Staff member")  # their own, as on My schedule
    assert {"ski-1"} <= kept
    assert "ski-off-ash" not in set(programs._ski_events(ctx, WEEK[0], WEEK[-1])["event_id"])
    # Someone Roundup can't match sees nobody's.
    blank = _personal("Staff member", "", _time_off_week())
    assert not (programs._own_time_off_only(blank, blank.snap.events)["event_type"] == "time off").any()
    # The roles that plan see every row.
    lead = _ctx("sample", _time_off_week(), staff=ctx.snap.staff)
    assert programs._own_time_off_only(lead, lead.snap.events).equals(lead.snap.events)


def test_a_week_board_leaves_a_colleagues_time_off_out_for_a_staff_member(monkeypatch):
    def cards(ctx) -> list[str]:
        got: list[str] = []
        original = programs.st.button
        with monkeypatch.context() as m:
            m.setattr(programs.st, "button", lambda label, *a, **k: (got.append(str(label)),
                                                                     original(label, *a, **k))[1])
            m.setattr(ui, "downloads", lambda *a, **k: None)
            programs._week_board(ctx, "rec", WEEK, date(2026, 12, 15), ())
        return got

    mine = cards(_personal("Staff member", "sky-larch", _time_off_week()))
    lead = cards(_ctx("sample", _time_off_week(), staff=_personal("Staff member", "", []).snap.staff))
    assert sum("Sample booking rec 17" in c for c in lead) == 1  # Ash's time off, on the planners' board
    assert not any("Sample booking rec 17" in c for c in mine)
    assert sum("Sample booking rec 16" in c for c in mine) == 2  # their own booking and their own time off


# ---------------------------------------------------------------------------
# 4. Plain words, never a setup step
# ---------------------------------------------------------------------------
def test_the_ski_calendar_tab_says_it_isnt_connected_in_plain_words(monkeypatch):
    assert not C.SKI_CALENDAR_SHARED  # the ski team's Outlook calendar isn't shared with Roundup yet
    # Until its mailbox is connected the Calendar tab isn't drawn (tests/test_ski_board.py); once it is listed but not
    # yet shared, the tab says so in plain words.
    monkeypatch.setitem(C.OUTLOOK_CALENDARS, "nac.skiboard", "Ski & Snowboard")
    at = _open(monkeypatch, "Leadership", query={"cal": "ski", "tab": "calendar", "day": "2026-12-15"})
    assert errors(at) == [] and at.session_state["prog_tab_ski"] == "Calendar"
    [banner] = [html.unescape(m.value) for m in at.markdown if "isn't connected to Roundup yet" in m.value]
    assert "so this tab shows ski bookings from the other shared calendars." in banner
    assert "The Roundup administrator can connect it." in banner
    text = _texts(at)
    assert not any(w in text for w in SETUP_WORDS), [w for w in SETUP_WORDS if w in text]


def test_an_empty_volunteers_week_in_the_sample_names_no_folder(monkeypatch):
    at = _open(monkeypatch, "Leadership", query={"cal": "volunteers", "day": "2026-12-28"})
    assert errors(at) == []
    assert ("No volunteer shifts this week. HandsOn Connect shifts show once the volunteer team's export is "
            "loaded.") in [i.value for i in at.info]
    at = _open(monkeypatch, "Volunteer", query={"cal": "volunteers", "day": "2026-12-28"})
    assert errors(at) == [] and "No volunteer shifts this week." in [i.value for i in at.info]
    assert not any(w in _texts(at) for w in SETUP_WORDS)


# ---------------------------------------------------------------------------
# 5. Equestrian: "Lessons that still need volunteers" lists only what is still to come
# ---------------------------------------------------------------------------
def _need_table(at) -> pd.DataFrame | None:
    """The rows of "Lessons that still need volunteers" (programs._eq_need_rows), each "Wed 12/16 · today, 4:00 PM",
    as Day ("Wed 12/16 · today") and Lesson (its time, "4:00 PM")."""
    import html as _html
    import re as _re
    whens = [_html.unescape(_re.sub(r"<[^>]+>", "", m.value)).replace("\u00a0", " ").replace("\u2060", "")
             for m in at.markdown if m.value.startswith("<p class='rb-eqneed-when'>") and _re.search(r"\d/\d", m.value)]
    # (Volunteer spots' rows name their day, "Tue 12/8"; the Day sheet's own rows under it, only a time)
    if not whens:
        return None
    return pd.DataFrame([w.rsplit(", ", 1) for w in whens], columns=["Day", "Lesson"])


def test_lessons_that_still_need_volunteers_are_only_those_still_to_come(monkeypatch):
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 16, 15, 30))  # Wed, the 3 PM lessons begun
    at = _open(monkeypatch, "Leadership", query={"cal": "equestrian", "tab": "volunteer-spots", "day": "2026-12-16"})
    assert errors(at) == []
    table = _need_table(at)
    assert table is not None and len(table)
    assert not table["Day"].str.startswith(("Mon 12/14", "Tue 12/15")).any()  # days already over
    today = table[table["Day"].str.startswith("Wed 12/16")]
    assert not today["Lesson"].str.startswith("3:00 PM").any()  # started (a private that day is a volunteer short)
    # Still to come: that day's 5:00 PM group lesson and Friday's lessons (Thursday's all have their volunteers).
    assert today["Lesson"].str.startswith("5:00 PM").any() and table["Day"].str.startswith("Fri 12/18").any()
    assert not table["Day"].str.startswith("Thu 12/17").any()


def test_a_week_that_is_over_lists_no_lesson_and_says_why(monkeypatch):
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 16, 15, 30))
    at = _open(monkeypatch, "Leadership", query={"cal": "equestrian", "tab": "volunteer-spots", "day": "2026-12-08"})
    assert errors(at) == []
    assert _need_table(at) is None
    text = _texts(at)
    assert "No lesson still to come in the week of Mon Dec 7 needs volunteers." in text
    assert "Every volunteer spot" not in text


# ---------------------------------------------------------------------------
# 6. A program's week at extra-large text: never seven squeezed columns
# ---------------------------------------------------------------------------
def _day_heads(at) -> tuple[int, int]:
    """(day headings on the page, how many of them sit in a column of the week's grid)."""
    heads = sum("rb-dayhead" in m.value for m in at.markdown)
    in_columns = sum(1 for col in at.columns for child in col.children.values()
                     if getattr(child, "type", "") == "markdown" and "rb-dayhead" in child.value)
    return heads, in_columns


@pytest.mark.parametrize("text", ["default", "xlarge"])
def test_a_week_at_extra_large_text_takes_fewer_days_to_a_row(monkeypatch, text):
    """Seven columns at extra-large text ran the day names into each other and broke words mid-word. The days
    are a grid (programs.WEEK_CSS, in the rb_week_days block) that takes 7, 4, 2 or 1 days to a row by the room
    it has in rem, so larger text gets fewer days to a row, each wide enough for its words."""
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "programs")
    at = AppTest.from_file(RUNNER, default_timeout=120)
    at.session_state["view_role"] = "Program manager"
    at.session_state[ui.ACCESS_KEY] = access.Settings(text=text)
    at.query_params["cal"] = "rec"
    at.query_params["day"] = "2026-12-08"
    at.run()
    assert errors(at) == []
    assert _day_heads(at) == (7, 7)
    assert any("st-key-rb_week_days" in h.proto.body for h in at.get("html"))
    css = programs.WEEK_CSS
    assert f"@container (max-width: {programs.WEEK_7_REM}rem)" in css and "@container (max-width: 37.5rem)" in css  # in rem
    assert {t.label for t in at.toggle} >= {"Include staff shifts", "Include cancelled"}
