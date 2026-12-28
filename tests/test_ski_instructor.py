"""Ski lessons (roundup/views/ski_instructor.py): the read-only, phone-first page for ski instructors, at
/ski-instructor and ?view=ski-instructor.

Sample mode only: data/raw/ is pointed at an empty folder first, so these tests never read real data. Utah's clock is
pinned to Mon Dec 7, 2026, the first day of the committed sample's ski sheet (it runs to Sun Dec 20), so the posted
window is Dec 7 to Dec 20. The app runs headless through Streamlit's AppTest; a runner written for these tests picks
the page as tests/apps/page_runner.py does, and follows st.switch_page as a browser would (?view=). Names are the
sample's own, all invented, and so are the codes, numbers and names seeded into the frames below.
"""
from __future__ import annotations

import html
import re
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import away, data, planning, skicover, skidays, ui
from roundup import config as C
from roundup import help as page_help
from roundup import store as rstore
from roundup.views import ski_instructor as page
from roundup.views.my_schedule import UNMATCHED
from tests.conftest import person, staff_df

ROOT = Path(__file__).resolve().parents[1]
MON = date(2026, 12, 7)
LAST = date(2026, 12, 20)  # the posted window's last day: day 14
NOW = datetime(2026, 12, 7, 7, 0)
GLEN, FERN = "glen-glissade", "fern-cornice"
SHEET_URL = "https://example.org/invented-coverage-sheet"

# app.py with a page picked (as tests/apps/page_runner.py does), except that a page the address or st.switch_page
# asks for opens as it would in a browser: ?view=ski-instructor is followed.
FOLLOW = '''
import os
import runpy

import streamlit as st

_navigation = st.navigation


def _pick(pages, *args, **kwargs):
    nav = _navigation(pages, *args, **kwargs)
    if nav.url_path:  # asked for by st.switch_page: open it
        return nav
    want = os.environ.get("ROUNDUP_TEST_PAGE", "")
    want = "" if want == "home" else want
    flat = [p for group in pages.values() for p in group] if isinstance(pages, dict) else list(pages)
    for page in flat:
        if page.url_path == want:
            nav._can_be_called = False
            page._can_be_called = True
            return page
    return nav


st.navigation = _pick
try:
    runpy.run_path(APP_PY, run_name="__main__")
finally:
    st.navigation = _navigation
'''


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.delenv("ROUNDUP_AUTH", raising=False)
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)
    monkeypatch.setitem(C.SHEET_LINKS, "ski_coverage", "")


def open_page(monkeypatch, tmp_path, at_page: str = "ski-instructor", role: str | None = None,
              query: dict | None = None) -> AppTest:
    runner = tmp_path / "follow_runner.py"
    if not runner.exists():
        runner.write_text(FOLLOW.replace("APP_PY", repr(str(ROOT / "app.py"))), encoding="utf-8")
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", at_page)
    at = AppTest.from_file(str(runner), default_timeout=180)
    if role:
        at.session_state["view_role"] = role
    for k, v in (query or {}).items():
        at.query_params[k] = v
    return at.run()


def errors(at: AppTest) -> list[str]:
    return ([str(e.value)[:300] for e in at.exception]
            + [page_help.BROKE for m in at.markdown if page_help.BROKE in m.value])


def h1s(at: AppTest) -> list[str]:
    found = [t.value for t in at.title]
    for m in at.markdown:
        found += [re.sub(r"<[^>]+>", "", h) for h in re.findall(r"<h1[^>]*>(.*?)</h1>", m.value, flags=re.S)]
    return found


def helps(node) -> int:
    n, proto = 0, getattr(node, "proto", None)
    if proto is not None and hasattr(proto, "WhichOneof"):
        try:
            n = int(proto.WhichOneof("type") == "popover" and proto.popover.label == "Help")
        except (TypeError, ValueError):
            pass
    return n + sum(helps(child) for child in getattr(node, "children", {}).values())


def plain(text: str) -> str:
    """Words as a person reads them: no tags, entities read, no-break spaces and word joiners as plain spaces."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", text)).replace("\u00a0", " ").replace("\u2060", "")
    return re.sub(r"\s+", " ", text).strip()


def _blocks(at: AppTest, cls: str) -> str:
    return "".join(m.value for m in at.main.markdown if f"{cls}'" in m.value or f"{cls} " in m.value)


def day_buttons(at: AppTest) -> list:
    """The page's days that need an instructor: a button each, which opens that day (Wave 22)."""
    return [b for b in at.main.button if str(b.key or "").startswith("rb_skii_day_")]


def day_lines(at: AppTest) -> list[str]:
    """The page's days that need an instructor, each line's words (its button's label)."""
    return [plain(b.label) for b in day_buttons(at)]


def requests(at: AppTest) -> list[str]:
    return [plain(x) for x in re.findall(r"<li>(.*?)</li>", _blocks(at, "rb-skii-req"), flags=re.S)]


def cards(at: AppTest) -> list[str]:
    """The Lessons' cards (never the next lesson's, on top: Wave 22)."""
    blocks = "".join(m.value for m in at.main.markdown if "rb-skii-cards" in m.value and "rb-skii-next" not in m.value)
    return [plain(x) for x in re.findall(r"<li class='rb-card[^']*'>(.*?)</li>", blocks, flags=re.S)]


def everything(node) -> str:
    """Every element of the page's main area as Streamlit sends it (words, HTML, pickers' choices, links)."""
    proto = getattr(node, "proto", None)
    out = [str(proto)] if proto is not None else []
    return "\n".join(out + [everything(child) for child in getattr(node, "children", {}).values()])


def _principal(roles: list[str], email: str, name: str = "Sam Example") -> dict:
    import base64
    import json
    claims = [{"typ": "name", "val": name}] + [{"typ": "roles", "val": r} for r in roles]
    return {"X-MS-CLIENT-PRINCIPAL": base64.b64encode(json.dumps({"claims": claims}).encode()).decode(),
            "X-MS-CLIENT-PRINCIPAL-NAME": email}


def sample_lessons(drafts: bool) -> pd.DataFrame:
    """The committed sample's ski lessons as a role sees them: published plans only (a staff member, the TV board)
    or drafts too (a role that publishes them)."""
    snap = data.load_snapshot("sample")
    plans = planning.Plans.from_store(rstore.Store.open("sample"))
    merged = planning.merge(snap.events, plans if drafts else plans.published_only(), snap.staff)
    return skidays.lessons(merged, snap.ski_rows, staff=snap.staff)


def teaching(lessons: pd.DataFrame, sid: str, first: date, last: date) -> pd.DataFrame:
    days = lessons["day"].map(lambda d: pd.Timestamp(d).date())
    return lessons[(days >= first) & (days <= last) & lessons["staff"].map(lambda s: sid in s)]


# ---------------------------------------------------------------------------
# The address, the menu and Help
# ---------------------------------------------------------------------------
def test_it_opens_by_its_address_and_by_view(monkeypatch, tmp_path):
    at = open_page(monkeypatch, tmp_path)
    assert errors(at) == []
    assert h1s(at) == ["Ski lessons"] and helps(at.main) == 1
    # ?view=ski-instructor from any page (Home here) opens it; &me= goes along in sample mode, "view" doesn't.
    at = open_page(monkeypatch, tmp_path, "home", query={"view": "ski-instructor", "me": GLEN})
    assert errors(at) == []
    assert h1s(at) == ["Ski lessons"] and helps(at.main) == 1
    assert at.query_params.get("me") == GLEN and "view" not in at.query_params
    assert at.toggle(key=page.MINE_KEY).label == "My days"


def test_the_menu_and_help_have_it():
    assert ui.MENUS["Staff member"][0] == ("Today", ["home", "find", "my", "calendar", "programs", "ski-instructor"])
    assert ui.MORE_ORDER.index("ski-instructor") == ui.MORE_ORDER.index("programs") + 1
    assert "ski-instructor" in ui.MENU_HIDE["Volunteer"] and "ski-instructor" not in ui.MENU_HIDE["Staff member"]
    assert "/ski-instructor" in ui.PAGE_PATHS
    words = page_help.HELP["ski-instructor"]
    assert "ski sheet" in words.source and "lesson coverage sheet" in words.source and "only reads" in words.source
    assert all("real time" not in line.lower() for line in (words.answers, words.source, *words.do))
    programs = page_help.HELP["programs"].source
    assert "Audit tab lists where Salesforce and the ski sheet disagree" in programs
    assert "the sheet stays the source." in programs


def test_a_volunteer_gets_the_closed_page(monkeypatch, tmp_path):
    for at_page, query in (("ski-instructor", None), ("home", {"view": "ski-instructor"})):
        at = open_page(monkeypatch, tmp_path, at_page, "Volunteer", query)
        assert errors(at) == []
        assert h1s(at) == ["Ski lessons"] and helps(at.main) == 0
        said = " ".join(m.value for m in at.main.markdown)
        assert "This page is for NAC staff." in said
        assert [str(link.proto.label) for link in at.main.get("page_link")] == ["Go to Home"]
        assert not (at.main.selectbox or at.main.toggle or at.main.button or _blocks(at, "rb-skii-cards"))


# ---------------------------------------------------------------------------
# What it shows
# ---------------------------------------------------------------------------
def test_its_days_that_need_an_instructor_are_the_tv_boards(monkeypatch, tmp_path):
    """The TV board loads published plans only (the display role can't publish) and lists skidays.day_lines in
    line_words over the posted window; a staff member's page says the very same lines, each with the red mark."""
    assert not rstore.can(C.DISPLAY_ROLE, "publish") and not rstore.can("Staff member", "publish")
    want = [skidays.line_words(x) for x in skidays.day_lines(sample_lessons(drafts=False), MON, LAST)]
    assert len(want) > 3
    at = open_page(monkeypatch, tmp_path, role="Staff member")
    assert errors(at) == []
    assert day_lines(at) == want
    block = " ".join(m.value for m in at.main.markdown if "rb-skii-days-head" in m.value)
    assert block.count("rb-st rb-st-no_instructor") == 1 and "\u2715" in block  # the red mark, once over them
    assert "red day" not in " ".join(m.value for m in at.main.markdown).lower()


def test_shifts_to_pick_up_are_the_open_requests_with_no_sub(monkeypatch, tmp_path):
    snap = data.load_snapshot("sample")
    coverage = snap.ski_coverage
    want = skicover.open_requests(coverage, MON, LAST)
    # The sheet holds requests approved, pending and with a sub too: none of them is a shift to pick up.
    assert len(coverage) > len(want) > 0
    monkeypatch.setitem(C.SHEET_LINKS, "ski_coverage", SHEET_URL)
    at = open_page(monkeypatch, tmp_path, role="Staff member")
    assert errors(at) == []
    assert requests(at) == [page.request_words(r) for r in want.to_dict("records")] == \
        ["Sat Dec 12 · morning · private lesson", "Sat Dec 19 · morning · private lesson"]
    said = " ".join(m.value for m in at.main.markdown)
    assert page.PICK_UP in said
    assert [e.proto.url for e in at.main.get("link_button")] == [SHEET_URL]
    assert at.main.button == day_buttons(at)  # nothing else to press: the sheet is where a shift is picked up
    names = set(snap.staff.loc[snap.staff["staff_id"].isin(set(coverage["staff_id"]) | set(coverage["sub_staff_id"])),
                               "name"])
    assert names and not any(part in " ".join(requests(at)) for n in names for part in n.split())
    # With no link set, the line still says where to go, and there is no link.
    monkeypatch.setitem(C.SHEET_LINKS, "ski_coverage", "")
    at = open_page(monkeypatch, tmp_path, role="Staff member")
    assert page.PICK_UP in " ".join(m.value for m in at.main.markdown) and not at.main.get("link_button")


def test_everyone_by_default_and_my_days_only_mine(monkeypatch, tmp_path):
    """&me= (sample mode) picks whose My days. By default the day shows every instructor's lessons."""
    lessons = sample_lessons(drafts=True)  # Leadership, who "View as" opens on, sees drafts
    at = open_page(monkeypatch, tmp_path, query={"me": GLEN})
    assert errors(at) == []
    today = lessons[lessons["day"] == MON]
    shown = cards(at)
    assert len(shown) == len(today) > 5
    names = {re.search(r"Teaching: (.*?) Participant", c).group(1) for c in shown if "Teaching: " in c}
    assert len(names) > 3 and not any("Glen Glissade" in c for c in shown)  # never their own name (Wave 22)
    assert at.selectbox(key=page.DAY_KEY).value == MON
    at.toggle(key=page.MINE_KEY).set_value(True).run()
    assert errors(at) == []
    mine = cards(at)
    assert len(mine) == len(teaching(lessons, GLEN, MON, LAST)) > len(today[today["staff"].map(lambda s: GLEN in s)])
    assert not any("Glen Glissade" in c for c in mine)  # their own cards name who else teaches, never them
    assert not at.main.selectbox  # My days runs over the posted window: no day to pick


def test_with_sign_in_on_me_in_the_address_is_ignored(monkeypatch, tmp_path):
    """Signed in, My days is the signed-in person's, whatever &me= says, and ?view= leaves &me= behind."""
    from roundup import auth
    email = "fern.example@example.org"
    monkeypatch.setenv("ROUNDUP_AUTH", "azure")
    monkeypatch.setattr(auth, "request_headers", lambda: _principal(["Roundup.Staff"], email))
    monkeypatch.setattr(ui, "staff_for_email",
                        lambda staff, address: staff[staff["staff_id"] == FERN].iloc[0] if address == email else None)
    at = open_page(monkeypatch, tmp_path, "home", query={"view": "ski-instructor", "me": GLEN})
    assert errors(at) == []
    assert h1s(at) == ["Ski lessons"] and "me" not in at.query_params
    at.toggle(key=page.MINE_KEY).set_value(True).run()
    mine = cards(at)
    assert len(mine) == len(teaching(sample_lessons(drafts=False), FERN, MON, LAST)) > 0
    assert all("Fern Cornice" not in c and "Glen Glissade" not in c for c in mine)


def test_someone_roundup_cant_match_gets_the_words_where_my_days_would_be(monkeypatch, tmp_path):
    from roundup import auth
    monkeypatch.setenv("ROUNDUP_AUTH", "azure")
    monkeypatch.setattr(auth, "request_headers",
                        lambda: _principal(["Roundup.Staff"], "not.on.a.calendar@example.org"))
    at = open_page(monkeypatch, tmp_path, query={"me": GLEN})
    assert errors(at) == []
    assert [i.value for i in at.main.info] == [UNMATCHED] and not at.main.toggle
    lessons = sample_lessons(drafts=False)
    assert len(cards(at)) == len(lessons[lessons["day"] == MON]) > 0  # the day, for everyone


def _real_copy(role: str):
    """The Ski lessons page with real data (the sample's frames, said to be real): no sidebar, no store."""
    from dataclasses import replace
    from datetime import date

    import pandas as pd

    from roundup import data, ui
    from roundup.views import ski_instructor
    snap = data.load_snapshot("sample")
    ski_instructor.render(ui.Context(replace(snap, mode="real"), pd.DataFrame(), pd.DataFrame(), ui.View(role=role),
                                     date(2026, 12, 7)))


def test_with_real_data_it_shows_no_schedule_until_it_is_turned_on(monkeypatch):
    monkeypatch.setattr(C, "SKI_INSTRUCTOR_VIEW_REAL", False)
    at = AppTest.from_function(_real_copy, args=("Staff member",), default_timeout=180).run()
    assert errors(at) == []
    assert h1s(at) == ["Ski lessons"]
    said = " ".join(m.value for m in at.markdown)
    assert page.OFF_REAL in plain(said)
    for part in ("Days that need an instructor", "Shifts to pick up", "Lessons", "rb-skii-", "Teaching"):
        assert part not in said, part
    assert not (at.selectbox or at.toggle)
    # Turned on: the schedule, and &me= in the address is ignored with real data.
    monkeypatch.setattr(C, "SKI_INSTRUCTOR_VIEW_REAL", True)
    at = AppTest.from_function(_real_copy, args=("Leadership",), default_timeout=180)
    at.query_params["me"] = GLEN
    at.run()
    assert errors(at) == []
    assert page.OFF_REAL not in " ".join(m.value for m in at.markdown)
    assert day_lines(at) and cards(at) and not at.toggle


def test_nothing_on_it_writes(monkeypatch, tmp_path):
    db = rstore.shared_demo_store(day=MON.isoformat())
    before = (db.version(), len(db.rows("audit_log")))
    at = open_page(monkeypatch, tmp_path, query={"me": GLEN})
    at.selectbox(key=page.DAY_KEY).set_value(MON + timedelta(days=1)).run()
    at.toggle(key=page.MINE_KEY).set_value(True).run()
    assert errors(at) == [] and at.main.button == day_buttons(at)  # only the days, which open a day
    at.toggle(key=page.MINE_KEY).set_value(False).run()
    day_buttons(at)[0].click().run()
    assert errors(at) == []
    assert (db.version(), len(db.rows("audit_log"))) == before


def test_a_day_with_no_lessons_says_so_in_plain_words(monkeypatch, tmp_path):
    """Today with nothing on the ski sheet: one plain sentence with the date (the picker's "· today" stays in the
    picker), and what to do."""
    load = data.load_snapshot

    def snapshot(mode=None, folder=None):
        snap = load(mode) if folder is None else load(mode, folder=folder)
        rows = snap.ski_rows
        return replace(snap, ski_rows=rows[rows["date"].astype(str) != MON.isoformat()])

    monkeypatch.setattr(data, "load_snapshot", snapshot)
    monkeypatch.setattr(data, "snapshot_stamp", lambda mode=None: 4_200_032.0)
    at = open_page(monkeypatch, tmp_path)
    assert errors(at) == [] and not cards(at)
    assert at.selectbox(key=page.DAY_KEY).value == MON
    said = plain(" ".join(m.value for m in at.main.markdown))
    assert "No lessons on the ski sheet on Mon Dec 7. Pick another day." in said
    assert "Dec 7 · today." not in said


# ---------------------------------------------------------------------------
# Never past day 14, and never a discipline, an appointment number or a volunteer's name
# ---------------------------------------------------------------------------
DISCIPLINE, APPOINTMENT, HOC = "QZX-DISC-31", "APPT-50817", "HOC-7719324"
VOLUNTEER = ("quill-zephyrine", "Quill Zephyrine")
SUPPORT = "Uses a tether and two spotters"
PAST = {"ski:day15-glen": ("ski:b82c7b464aad3f89", date(2026, 12, 21), "Y.Q."),   # Glen's, day 15
        "ski:day16-nobody": ("ski:884b4ad502b35355", date(2026, 12, 22), "Z.Q.")}  # nobody on it, day 16


@pytest.fixture
def seeded(monkeypatch):
    """The committed sample with invented values in its frames: a discipline code, an appointment number and a
    HandsOn Connect number on every ski lesson, a volunteer named on each (on the sheet and on its event), a
    support need in its notes, and two lessons past the posted window (copies of Glen Glissade's first and of one
    nobody teaches). A stamp of its own keeps it out of every other test's cached snapshot."""
    load = data.load_snapshot

    def snapshot(mode=None, folder=None):
        snap = load(mode) if folder is None else load(mode, folder=folder)
        rows, evs = snap.ski_rows.copy(), snap.events.copy()
        lesson = rows["kind"] == "lesson"
        for col, value in (("discipline", DISCIPLINE), ("pkey", APPOINTMENT), ("hoc", HOC),
                           ("volunteers", VOLUNTEER[1]), ("notes", SUPPORT)):
            rows.loc[lesson, col] = value
        on = evs["event_id"].isin(set(rows.loc[lesson, "event_id"]))
        evs.loc[on, "notes"] = evs.loc[on, "notes"].fillna("").astype(str) + f"\n{SUPPORT}"  # "NOT STAFFED" kept
        evs["staff"] = [[*s, VOLUNTEER[0]] if hit else s for s, hit in zip(evs["staff"], on)]
        more_rows, more_evs = [], []
        for new, (old, day, initials) in PAST.items():
            r = rows[rows["event_id"] == old].iloc[0].to_dict()
            e = evs[evs["event_id"] == old].iloc[0].to_dict()
            move = pd.Timedelta(days=(day - pd.Timestamp(e["start"]).date()).days)
            title = f"{str(e['title']).split(' · ')[0]} · {initials}"
            more_rows.append({**r, "event_id": new, "date": day.isoformat(), "initials": initials, "title": title,
                              "tab": f"{day:%a} {day.isoformat()}"})
            more_evs.append({**e, "event_id": new, "start": e["start"] + move, "end": e["end"] + move, "title": title,
                             "source_id": f"{day.isoformat()} · {new}"})
        volunteer = staff_df(person(VOLUNTEER[0], role="volunteer", name=VOLUNTEER[1], department="Ski & Snowboard"))
        staff = pd.concat([snap.staff, volunteer], ignore_index=True)
        # Marked again with the volunteer known, as data.load_snapshot marks what it loads (away.mark).
        evs = away.mark(pd.concat([evs, pd.DataFrame(more_evs)], ignore_index=True), staff)
        return replace(snap, ski_rows=pd.concat([rows, pd.DataFrame(more_rows)], ignore_index=True), events=evs,
                       staff=staff)

    monkeypatch.setattr(data, "load_snapshot", snapshot)
    monkeypatch.setattr(data, "snapshot_stamp", lambda mode=None: 4_200_031.0)
    return snapshot


def test_day_15_or_later_never_shows(monkeypatch, tmp_path, seeded):
    snap = seeded("sample")
    lessons = skidays.lessons(snap.events, snap.ski_rows, staff=snap.staff)
    later = [x.day for x in skidays.day_lines(lessons, MON, LAST + timedelta(days=5))]
    assert date(2026, 12, 22) in later  # the lesson nobody teaches, day 16, needs an instructor
    assert len(teaching(lessons, GLEN, LAST + timedelta(days=1), LAST + timedelta(days=1))) == 1  # Glen's, day 15
    for day in (None, "2026-12-21", "2026-12-22", "2027-01-02"):
        at = open_page(monkeypatch, tmp_path, query={"me": GLEN, **({"day": day} if day else {})})
        assert errors(at) == [], day
        picker = at.selectbox(key=page.DAY_KEY)
        assert picker.options == [page.day_label(MON + timedelta(days=i), MON) for i in range(14)]
        assert picker.value == (LAST if day else MON), day  # a day past the window shows the last posted one
        # The address names the day only when it isn't today (tests/test_today.py).
        assert at.query_params.get("day") == (None if picker.value == MON else picker.value.isoformat())
        assert not any(line.startswith(("Mon Dec 21", "Tue Dec 22")) for line in day_lines(at)), day
        shown = " ".join(cards(at))
        assert "Y.Q." not in shown and "Z.Q." not in shown, day
    at.toggle(key=page.MINE_KEY).set_value(True).run()
    mine = " ".join(cards(at))
    assert mine and "Y.Q." not in mine and "Dec 21" not in everything(at.main)


def test_it_never_shows_a_discipline_an_appointment_number_or_a_volunteers_name(monkeypatch, tmp_path, seeded):
    snap = seeded("sample")
    volunteers = list(snap.staff.loc[snap.staff["role"] == "volunteer", "name"])
    assert VOLUNTEER[1] in volunteers and len(volunteers) > 3
    never = [DISCIPLINE, "DISC-31", APPOINTMENT, "50817", HOC, "7719324", SUPPORT, "tether", *volunteers,
             "bi-ski", "mono-ski", "two-track"]
    seen = []
    at = open_page(monkeypatch, tmp_path, query={"me": GLEN})
    seen.append(everything(at.main))
    at.selectbox(key=page.DAY_KEY).set_value(date(2026, 12, 8)).run()  # a day with lessons nobody teaches
    seen.append(everything(at.main))
    assert day_lines(at) and "No instructor" in " ".join(cards(at))
    at.toggle(key=page.MINE_KEY).set_value(True).run()
    seen.append(everything(at.main))
    assert errors(at) == [] and cards(at)
    for text in seen:
        for word in never:
            assert word not in text, word


# ---------------------------------------------------------------------------
# The pieces
# ---------------------------------------------------------------------------
def test_the_day_is_held_inside_the_posted_window():
    first, last = skidays.posted_window(MON)
    assert (first, last) == (MON, LAST)
    assert page.shown_day(MON - timedelta(days=3), first, last) == MON
    assert page.shown_day(date(2026, 12, 12), first, last) == date(2026, 12, 12)
    assert page.shown_day(LAST + timedelta(days=1), first, last) == LAST
    assert page.day_label(MON, MON) == "Mon Dec 7 · today"
    assert page.day_label(MON + timedelta(days=1), MON) == "Tue Dec 8 · tomorrow"
    assert page.day_label(LAST, MON) == "Sun Dec 20"


def test_its_controls_are_tap_sized_and_its_words_wrap_between_words():
    """The day picker (Streamlit 1.68 draws a select box as a group around a combobox, no baseweb select), My days
    and the sheet's link are at least 2.75rem (44 px) tall, through the page's keyed containers' own CSS. Nothing
    holding text breaks words or has a fixed height."""
    css = re.sub(r"\s+", " ", page.CSS)
    for rule in ('.st-key-rb_skii_controls [data-testid="stSelectbox"] [role="group"] { min-height: 2.75rem; }',
                 '.st-key-rb_skii_controls [data-testid="stCheckbox"] label { min-height: 2.75rem;',
                 '.st-key-rb_skii_pickup [data-testid="stLinkButton"] a { min-height: 2.75rem; }'):
        assert rule in css, rule
    assert 'data-baseweb="select"' not in css
    assert not re.search(r"overflow-wrap\s*:\s*anywhere|word-break\s*:\s*break-all", css)
    assert not re.search(r"(?<![-\w])height\s*:", css)  # min-height only


def test_a_request_says_its_day_half_resort_and_section_only():
    row = {"day": date(2026, 12, 13), "half": "", "resort": "PCM", "section": "Single"}
    assert page.request_words(row) == "Sun Dec 13 · all day · Park City Mountain · private lesson"
    assert page.request_words({**row, "half": "PM", "resort": ""}) == "Sun Dec 13 · afternoon · private lesson"


def test_a_card_counts_an_instructor_on_time_off_and_never_names_them():
    row = {"event_id": "ski:x", "start": pd.Timestamp("2026-12-08 13:00"), "end": pd.Timestamp("2026-12-08 15:00"),
           "lesson_type": "Ski", "section": "Single", "resort": "DV", "initials": "Q.R. & S.T.",
           "staff": ["pat-ember", "sky-larch"], "instructor": "Pat Ember, Sky Larch", skidays.NEED: "",
           "discipline": DISCIPLINE, "pkey": APPOINTMENT, "hoc": HOC}
    out = plain(page.card_html(row, {"away": ["sky-larch"]}))
    assert out == "1:00 PM–3:00 PM Private lesson · Offsite at Deer Valley Teaching: Pat Ember 1 instructor on time off " \
                  "Participants: Q.R. & S.T."
    gone = page.card_html({**row, skidays.NEED: skidays.NONE}, {"away": ["pat-ember", "sky-larch"]})
    assert "rb-skii-none" in gone and "No instructor" in gone and "Pat Ember" not in gone and "Sky Larch" not in gone
    assert "2 instructors on time off" in plain(gone)
    draft = plain(page.card_html({**row, skidays.NEED: skidays.DRAFT}, {"away": []}))
    assert "No instructor" in draft and "Teaching: Pat Ember, Sky Larch (draft)" in draft
    # Ids that don't line up with the names are never shown: "Someone".
    odd = plain(page.card_html({**row, "instructor": "Pat Ember"}, None))
    assert "Teaching: Someone, Someone" in odd and "pat-ember" not in odd
    for word in (DISCIPLINE, APPOINTMENT, HOC):
        assert word not in out and word not in gone


RESORT_CODE = re.compile(r"(?<![\w-])(" + "|".join(sorted(C.SKI_RESORTS, key=len, reverse=True)) + r")(?![\w-])")


@pytest.mark.parametrize("role", ["Staff member", "Program manager"])
def test_a_resort_reads_by_its_name_never_its_code(monkeypatch, tmp_path, role):
    """'Offsite at Deer Valley' on a lesson's card and 'Deer Valley 1' on its day's line (words.offsite,
    skidays.line_words), for a staff member and a planner: no resort's code alone anywhere on the page."""
    at = open_page(monkeypatch, tmp_path, role=role, query={"day": "2026-12-08"})
    assert errors(at) == []
    assert any("Offsite at Deer Valley" in c for c in cards(at)), cards(at)
    assert any(line.endswith("Deer Valley 1") for line in day_lines(at)), day_lines(at)
    shown = plain(" ".join(m.value for m in at.main.markdown))
    assert RESORT_CODE.findall(shown) == [], shown


def test_their_own_card_on_time_off_is_muted_and_says_who_finds_cover():
    """On a lesson the person My days is for is on while on time off: the card is muted (a grey edge; dashed is a
    conflict's alone, Wave 22) and says a program manager finds cover, in place of counting them; nobody else's
    time off is named, and nothing asks to confirm. A colleague's own time off on the same card is still only
    counted."""
    row = {"event_id": "ski:x", "start": pd.Timestamp("2026-12-08 13:00"), "end": pd.Timestamp("2026-12-08 15:00"),
           "lesson_type": "Ski", "section": "Single", "resort": "", "initials": "Q.R.",
           "staff": ["pat-ember", "sky-larch"], "instructor": "Pat Ember, Sky Larch", skidays.NEED: ""}
    mine = page.card_html(row, {"away": ["pat-ember"]}, me="pat-ember")
    assert "rb-skii-off" in mine and "Time off: your program manager will find cover." in plain(mine)
    assert "instructor on time off" not in plain(mine) and "Pat Ember" not in mine and "Confirm" not in mine
    both = plain(page.card_html(row, {"away": ["pat-ember", "sky-larch"]}, me="pat-ember"))
    assert "1 instructor on time off" in both and "Sky Larch" not in both
    theirs = page.card_html(row, {"away": ["sky-larch"]}, me="pat-ember")
    assert "rb-skii-off" not in theirs and "1 instructor on time off" in plain(theirs)
    assert page.card_html(row, {"away": ["pat-ember"]}) == page.card_html(row, {"away": ["pat-ember"]}, me="")
    css = re.sub(r"\s+", " ", page.CSS)
    assert "li.rb-skii-off { border-left-color: var(--rb-muted);" in css and ".rb-skii-own {" in css
    assert "dashed" not in css
