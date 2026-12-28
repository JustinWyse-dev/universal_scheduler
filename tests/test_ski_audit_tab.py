"""Program schedules > Ski & Snowboard: the managers' Audit and Lesson coverage tabs (roundup/views/ski_audit.py) and
what came with them on the ski tabs (roundup/views/programs.py): who gets which tab, old addresses, one Volunteer
shifts tab, Find someone and Two resorts on the Day board, the Day's and the Week's counts of lessons that need an
instructor, and the managers' workload and consistency checks. Find someone and Find a sub open Fill this booking
(views/fill.py).

Invented data only. Page tests run the committed sample with data/raw/ pointed at an empty folder and Utah's clock
pinned to Mon Dec 7, 2026 (the sample's ski sheet covers Mon Dec 7 to Sun Dec 20, 2026; the real date may fall past
it). The two-world test builds sample worlds under a temporary folder, as tests/test_sampleshift.py does.
"""
from __future__ import annotations

import dataclasses
import html
import re
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, readiness, sampleshift, skiaudit, skicover, skidays, ui
from roundup.views import assign, programs, ski_audit

from .test_pages import errors, run_page

NOW = datetime(2026, 12, 7, 9, 0)  # Mon Dec 7, 2026: the first day of the sample's ski sheet
DAY = "2026-12-07"
FIRST, LAST = date(2026, 12, 7), date(2026, 12, 20)  # the Audit's Next 14 days from Mon Dec 7
# The Calendar tab shows only once the team's Outlook calendar is connected (programs.ski_calendar_connected): not yet.
ALL_TABS = ["Audit", "Day", "Week", "Season", "Volunteer shifts", "CE trainings", "Lesson coverage"]
CONFLICTS = ("AUD-04", "AUD-05", "AUD-06", "AUD-07", "AUD-08", "AUD-09")
CHECKS = ("AUD-01", "AUD-02", "AUD-03", "AUD-11", "AUD-12")  # AUD-01 and 02: data checks (owner, Wave 22 question 2)


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    """Never real data (data/raw/ is an empty folder), and one fixed "now"."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)


def _ski(monkeypatch, role: str = "Program manager", tab: str | None = "audit", day: str = DAY):
    """Program schedules on Ski & Snowboard, on the Audit unless `tab` says otherwise (None: the tab it opens on)."""
    query = {"cal": "ski", "day": day, **({"tab": tab} if tab else {})}
    at = run_page(monkeypatch, "programs", role, query)
    assert errors(at) == []
    return at


def _tab(at, label: str):
    return next(t for t in at.tabs if t.label == label)


def _plain(text: str) -> str:
    """Text as a reader sees it: entities turned back into text, no-break spaces as spaces, joiners gone."""
    return html.unescape(text).replace("\u00a0", " ").replace("\u2060", "").replace("\u200b", "")


def _text(block) -> str:
    return _plain(" ".join([m.value for m in block.markdown] + [c.value for c in block.caption]
                           + [b.label for b in block.button] + [i.value for i in block.info]))


def _cards(block) -> list[str]:
    return [m.value for m in block.markdown if "rb-aud-card" in m.value]


def _qp(at, key: str):
    value = at.query_params.get(key)
    return value[0] if isinstance(value, list) else value


def _ctx(snap, role: str = "Program manager", day: date = FIRST) -> ui.Context:
    """A session's context on a snapshot with no plans of Roundup's own (the sample's first week has none)."""
    return ui.Context(snap, pd.DataFrame(), pd.DataFrame(), ui.View(role=role), day)


def _raw(option: str) -> tuple[str, int]:
    """A count's raw choice and its number, from its words, which come first ('⚠︎ Booked in … · :small[AUD-01] · 6'
    -> ('AUD-01', 6); 'ⓘ Possible match · 10' -> ('Possible match', 10))."""
    found = re.match(r"^\S+ (.*)\u00a0· (\d+)$", option)
    assert found, option
    rest = found.group(1)
    label = re.search(r":small\[(AUD-\d+)\]$", rest)
    raw = (label.group(1) if label else
           skiaudit.POSSIBLE_LABEL if rest.startswith(skiaudit.POSSIBLE_LABEL) else skiaudit.CANT_LABEL)
    return raw, int(found.group(2))


def _row(board: str, name: str) -> list[str]:
    """The cells of a board's row, by the row's name."""
    found = re.search(r"<th scope='row' class='rb-name'>" + re.escape(html.escape(name)) + r"</th>(.*?)</tr>", board,
                      re.S)
    assert found, name
    return re.findall(r"<td[^>]*>(.*?)</td>", found.group(1), re.S)


# ---------------------------------------------------------------------------
# Who gets which tab
# ---------------------------------------------------------------------------
def test_a_program_manager_finds_the_audit_a_tab_away(monkeypatch):
    at = _ski(monkeypatch)
    assert [t.label for t in at.tabs] == ALL_TABS
    assert at.session_state["prog_tab_ski"] == "Audit" and _qp(at, "tab") == "audit"
    audit = _tab(at, "Audit")
    text = _text(audit)
    assert "Do Salesforce and the schedule agree?" in text
    assert ski_audit.SOURCE_LINE in text
    assert at.segmented_control(key=ski_audit.WINDOW_KEY).value == "Next 14 days"
    assert "Next 14 days: Mon Dec 7 – Sun Dec 20." in text
    assert "91 of 165 lessons match" in text
    assert "Ski sheet, as of" in text and "Salesforce ski bookings, as of" in text
    assert "real time" not in text.lower()


def test_the_audits_days_can_be_today_tomorrow_or_a_range(monkeypatch):
    at = _ski(monkeypatch)
    window = at.segmented_control(key=ski_audit.WINDOW_KEY)
    assert window.options == list(ski_audit.WINDOWS)
    for choice, words, day in (("Today", "Today: Mon Dec 7.", "Mon Dec 7"),
                               ("Tomorrow", "Tomorrow: Tue Dec 8.", "Tue Dec 8")):
        at.segmented_control(key=ski_audit.WINDOW_KEY).set_value(choice).run()
        assert errors(at) == []
        audit = _tab(at, "Audit")
        assert words in _text(audit)
        cards = _cards(audit)
        assert cards and all(day in _plain(c) for c in cards)
    at.segmented_control(key=ski_audit.WINDOW_KEY).set_value("Custom range").run()
    at.date_input(key=ski_audit.RANGE_KEY).set_value((date(2026, 12, 9), date(2026, 12, 10))).run()
    assert errors(at) == []
    audit = _tab(at, "Audit")
    assert "Custom range: Wed Dec 9 – Thu Dec 10." in _text(audit)
    cards = _cards(audit)
    assert cards and all(("Wed Dec 9" in _plain(c)) != ("Thu Dec 10" in _plain(c)) for c in cards)


def test_the_audits_counts_say_the_days_they_cover(monkeypatch):
    """Its numbers say their scope, as the Program picker's ("this week") and the Short strip's ("Short today") do
    (cp3a #45: "AUD-10 · 24" for 14 days sat beside a strip's "✕ 2" for today)."""
    at = _ski(monkeypatch)
    assert "91 of 165 lessons match in the next 14 days" in _text(_tab(at, "Audit"))
    for choice, scope in (("Today", "today"), ("Tomorrow", "tomorrow")):
        at.segmented_control(key=ski_audit.WINDOW_KEY).set_value(choice).run()
        text = _text(_tab(at, "Audit"))
        assert re.search(r"\d+ of \d+ lessons? match(es)? " + scope + r"(\W|$)", text), text[:400]
    at.segmented_control(key=ski_audit.WINDOW_KEY).set_value("Custom range").run()
    at.date_input(key=ski_audit.RANGE_KEY).set_value((date(2026, 12, 9), date(2026, 12, 10))).run()
    assert errors(at) == []
    assert re.search(r"lessons? match(es)? from Wed Dec 9 to Thu Dec 10", _text(_tab(at, "Audit")))
    assert ski_audit.scope_words("Custom range", date(2026, 12, 9), date(2026, 12, 9)) == "on Wed Dec 9"


def test_leadership_gets_the_audit_and_lesson_coverage_too(monkeypatch):
    at = _ski(monkeypatch, "Leadership")
    assert [t.label for t in at.tabs] == ALL_TABS
    assert at.session_state["prog_tab_ski"] == "Audit"
    assert "Do Salesforce and the schedule agree?" in _text(_tab(at, "Audit"))


@pytest.mark.parametrize("role, opens", [("Lodge & operations", "Day"), ("Volunteer team", "Volunteer shifts"),
                                         ("Group reservations", "Day")])
def test_other_planning_roles_dont_get_the_managers_tabs(monkeypatch, role, opens):
    at = _ski(monkeypatch, role, tab="audit")
    assert [t.label for t in at.tabs] == ["Day", "Week", "Season", "Volunteer shifts", "CE trainings"]
    assert at.session_state["prog_tab_ski"] == opens  # an address naming a tab the role lacks opens its own first
    assert "Do Salesforce and the schedule agree?" not in _text(at)


@pytest.mark.parametrize("role, tab, labels", [
    ("Staff member", "audit", ["Day", "Week", "Season", "Volunteer shifts", "CE trainings"]),
    # A volunteer gets no list of spots the volunteer team hasn't offered them (programs._VOLUNTEER_HIDDEN).
    ("Volunteer", "lesson-coverage", ["Day", "Week", "Season", "CE trainings"])])
def test_staff_and_volunteers_get_no_audit_and_its_address_opens_the_day(monkeypatch, role, tab, labels):
    at = _ski(monkeypatch, role, tab=tab)
    assert [t.label for t in at.tabs] == labels
    assert at.session_state["prog_tab_ski"] == "Day"
    text = _text(at)
    assert "Do Salesforce and the schedule agree?" not in text and "Lesson coverage requests" not in text


@pytest.mark.parametrize("old, area", [("front-of-house", "front of house"), ("back-of-house", "back of house")])
def test_an_old_front_or_back_of_house_address_opens_volunteer_shifts_on_that_sheet(monkeypatch, old, area):
    at = _ski(monkeypatch, tab=old)
    assert at.session_state["prog_tab_ski"] == "Volunteer shifts"
    assert at.segmented_control(key="ski_vol_area").value == area
    assert _qp(at, "tab") == "volunteer-shifts"
    assert f"{area.capitalize()} this week" in _text(_tab(at, "Volunteer shifts"))


def test_an_old_salesforce_match_address_opens_the_audit(monkeypatch):
    at = _ski(monkeypatch, "Leadership", tab="salesforce-match")
    assert at.session_state["prog_tab_ski"] == "Audit" and _qp(at, "tab") == "audit"


# ---------------------------------------------------------------------------
# The Audit's counts and issues
# ---------------------------------------------------------------------------
def test_every_issue_has_a_count_that_lists_as_many_as_it_says(monkeypatch):
    at = _ski(monkeypatch)
    options = [_raw(o) for o in at.pills(key=ski_audit.FILTER_KEY).options]
    assert [raw for raw, _n in options] == [skiaudit.label(r) for r in skiaudit.RULES] + [
        skiaudit.POSSIBLE_LABEL, skiaudit.CANT_LABEL]  # every issue the sample plants, AUD-01 first
    signs = {_raw(o)[0]: o.split(" ", 1)[0] for o in at.pills(key=ski_audit.FILTER_KEY).options}
    for raw, n in options:
        at.pills(key=ski_audit.FILTER_KEY).set_value(raw).run()
        assert errors(at) == []
        cards = _cards(_tab(at, "Audit"))
        assert len(cards) == n, raw
        if raw == "AUD-10":
            assert signs[raw] == "✕"
            assert all("rb-st-no_instructor'>✕\u00a0No instructor</span>" in c for c in cards)
        elif raw in CONFLICTS:
            assert signs[raw] == "\u26a0\ufe0e"
            assert all("\u26a0\ufe0e\u00a0Conflict:" in c for c in cards)
        elif raw in CHECKS:
            assert signs[raw] == "ⓘ"
            assert all("ⓘ\u00a0Check:" in c for c in cards)
        elif raw == skiaudit.POSSIBLE_LABEL:
            assert signs[raw] == "ⓘ"
            assert all("ⓘ\u00a0Check:" in c and "<b>Possible match</b>" in c for c in cards)
            # Said once, in its heading: the card never repeats "Possible match: check."
            assert not any(skiaudit.POSSIBLE_WORDS in _plain(c) for c in cards)
        else:
            assert signs[raw] == "?"
            assert all("rb-st-unknown'>?\u00a0Can't check yet</span>" in c for c in cards)
        assert all("rb-st-no_instructor" not in c for c in cards) or raw == "AUD-10"  # red is AUD-10's alone


def test_a_count_leads_with_its_words_and_a_check_is_never_a_conflict(monkeypatch):
    at = _ski(monkeypatch)
    options = at.pills(key=ski_audit.FILTER_KEY).options
    for o in options:
        sign, rest = o.split(" ", 1)
        assert rest[0].isalpha() and not rest.startswith("AUD-"), o  # words first, never the label or the number
        raw, _n = _raw(o)
        if raw.startswith("AUD-"):
            assert f"\u00a0· :small[{raw}]\u00a0· " in o, o  # the label small, after the words
        if raw in CHECKS or raw == skiaudit.POSSIBLE_LABEL:
            assert sign == "ⓘ" and "\u26a0" not in o, o
    words = {_raw(o)[0]: o for o in options}
    assert words["AUD-01"].startswith("\u24d8 ") and "Salesforce" in words["AUD-01"]  # a quiet check (Wave 22)
    assert words["AUD-08"].startswith("\u26a0\ufe0e ")


def test_the_list_shows_thirty_then_the_rest_and_show_all_clears_a_pick(monkeypatch):
    at = _ski(monkeypatch)
    total = sum(n for _raw_, n in map(_raw, at.pills(key=ski_audit.FILTER_KEY).options))
    assert len(_cards(_tab(at, "Audit"))) == ski_audit.FIRST_SHOWN
    more = at.button(key="ski_aud_more_btn")
    assert more.label == f"Show the other {ui.plural(total - ski_audit.FIRST_SHOWN, 'issue')}"
    more.click().run()
    assert len(_cards(_tab(at, "Audit"))) == total
    at.pills(key=ski_audit.FILTER_KEY).set_value("AUD-05").run()
    assert len(_cards(_tab(at, "Audit"))) == 4
    at.button(key="ski_aud_show_all").click().run()
    assert errors(at) == []
    assert at.pills(key=ski_audit.FILTER_KEY).value is None and len(_cards(_tab(at, "Audit"))) == total


def test_find_someone_opens_fill_on_a_lesson_and_a_booking_not_on_the_sheet_goes_to_open_needs(monkeypatch,
                                                                                               sample_snapshot):
    found = ski_audit.audit_for(_ctx(sample_snapshot), FIRST, LAST)
    issues = found.issues
    at = _ski(monkeypatch)
    for raw in ("AUD-08", "AUD-09", "AUD-10"):
        at.pills(key=ski_audit.FILTER_KEY).set_value(raw).run()
        audit = _tab(at, "Audit")
        finds = [b for b in audit.button if b.label == ski_audit.FIND]
        assert len(finds) == len(_cards(audit)), raw
        assert not [b for b in audit.button if b.label == "Who could cover"]
    first = issues[issues["rule"] == "ski_aud_10"].iloc[0]
    finds[0].click().run()
    assert errors(at) == []
    shown = at.session_state[assign.ASSIGN]  # Fill this booking, over Program schedules
    assert shown["event_id"] == first["event_id"] and shown["page"] == "programs"
    assert shown["kind"] == "staff" and shown["replaces"] == ""  # nobody teaches it: an add
    at.session_state[assign.ASSIGN] = None  # close it, as its Close does

    # AUD-08: in the place of the instructor the must-rule is about, who is on the lesson.
    at.pills(key=ski_audit.FILTER_KEY).set_value("AUD-08").run()
    [b for b in _tab(at, "Audit").button if b.label == ski_audit.FIND][0].click().run()
    assert errors(at) == []
    shown = at.session_state[assign.ASSIGN]
    ev = next(e for e in sample_snapshot.events.to_dict("records") if str(e["event_id"]) == shown["event_id"])
    assert shown["replaces"] and shown["replaces"] in [str(s) for s in ev["staff"]] and shown["why"]
    at.session_state[assign.ASSIGN] = None

    at.pills(key=ski_audit.FILTER_KEY).set_value("AUD-01").run()
    audit = _tab(at, "Audit")
    links = [p for p in audit.page_link if p.proto.label == ski_audit.FIND]
    keys = issues.loc[issues["rule"] == "ski_aud_01", "booking_key"]
    assert sorted(p.proto.query_string for p in links) == sorted(f"cover={k}" for k in keys)
    assert not [b for b in audit.button if b.label == ski_audit.FIND]

    at.pills(key=ski_audit.FILTER_KEY).set_value("AUD-11").run()  # a reminder: nothing to cover
    audit = _tab(at, "Audit")
    assert _cards(audit) and not [b for b in audit.button if b.label == ski_audit.FIND]
    assert not [p for p in audit.page_link if p.proto.label == ski_audit.FIND]


def test_the_audit_names_nobody_in_full(monkeypatch, sample_snapshot):
    at = _ski(monkeypatch)
    at.button(key="ski_aud_more_btn").click().run()
    text = _text(_tab(at, "Audit"))
    full = [n for n in sample_snapshot.staff["name"] if len(str(n).split()) > 1]
    assert full and not [n for n in full if n in text]  # instructors as "Fern C.", participants as initials
    assert "real time" not in text.lower() and "demo" not in text.lower()


def test_an_old_copy_says_the_audit_may_be_out_of_date(sample_snapshot):
    assert ski_audit.stale_line(sample_snapshot) == ""  # the sample's copies are as of its own "now"
    hours = ui.plural(int(C.SKI_AUDIT_STALE_HOURS), "hour")
    sheet = dataclasses.replace(sample_snapshot, ski_imported_at="2026-12-05T07:00-07:00")
    assert ski_audit.stale_line(sheet) == (
        f"This may be out of date: Roundup's copy of the ski sheet is from {ui.fmt_stamp('2026-12-05T07:00-07:00')}, "
        f"more than {hours} ago. An issue here may be fixed already, or a new one missing.")
    both = dataclasses.replace(sheet, ski_bookings_as_of="2026-12-04T07:00-07:00")
    line = ski_audit.stale_line(both)
    assert line.startswith("This may be out of date: Roundup's copies of the ski sheet (")
    assert f"and the ski bookings ({ui.fmt_stamp('2026-12-04T07:00-07:00')}) are more than {hours} old." in line


def test_the_audit_shows_its_own_out_of_date_line(monkeypatch):
    real = data.source_times
    old = "2026-12-05T07:00-07:00"

    def aged(snap, now=None):
        return [dataclasses.replace(s, as_of=old) if s.key == "ski" else s for s in real(snap, now)]

    monkeypatch.setattr(data, "source_times", aged)
    at = _ski(monkeypatch)
    text = _text(_tab(at, "Audit"))
    assert f"This may be out of date: Roundup's copy of the ski sheet is from {_plain(ui.fmt_stamp(old))}" in text


def test_open_the_ski_sheet_goes_to_the_issues_tab_and_the_record_only_in_real_mode(monkeypatch):
    monkeypatch.setattr(C, "SKI_SHEET_TAB_URL", "https://sheets.example.test/d/x/edit#tab={tab}")
    assert ski_audit.sheet_link("Mon 2026-12-07") == ("https://sheets.example.test/d/x/edit#tab=Mon%202026-12-07", "")
    monkeypatch.setattr(C, "SKI_SHEET_TAB_URL", "")
    monkeypatch.setitem(C.SHEET_LINKS, "ski", "https://sheets.example.test/d/x")
    assert ski_audit.sheet_link("Mon 2026-12-07") == ("https://sheets.example.test/d/x", "tab Mon 2026-12-07")
    monkeypatch.setitem(C.SHEET_LINKS, "ski", "")
    assert ski_audit.sheet_link("Mon 2026-12-07") == ("", "")
    monkeypatch.setattr(C, "SKI_SF_RECORD_URL", "https://example.test/lightning/r/{id}/view")
    assert ski_audit.record_link("sample", "a0KS00000000000001") == ""  # the sample's records are invented
    assert ski_audit.record_link("real", "a0KS00000000000001") == "https://example.test/lightning/r/a0KS00000000000001/view"


# ---------------------------------------------------------------------------
# What changed
# ---------------------------------------------------------------------------
def test_what_changed_lists_each_change_since_the_choice(monkeypatch):
    # The sample read in place is as of midnight today (sampleshift.as_of_today), so the Audit's clock is the day's:
    # load it on this module's pinned day, as the page does (the session's sample_snapshot is the real date's).
    found, last, now = ski_audit.all_changes(data.load_snapshot("sample"))
    assert len(found) > 1
    at = _ski(monkeypatch)
    for choice in skiaudit.SINCE[:3]:
        at.segmented_control(key=ski_audit.SINCE_KEY).set_value(choice).run()
        assert errors(at) == []
        shown = skiaudit.since(found, choice, now, last, None)
        lists = [m.value for m in _tab(at, "Audit").markdown if "rb-aud-changes" in m.value]
        assert len(lists) == 1 and lists[0].count("<li>") == len(shown), choice
        # Each change more than a week out says nobody was alerted, once.
        assert _plain(lists[0]).count(skiaudit.unalerted_note()) == int(shown["unalerted"].astype(bool).sum())
    at.segmented_control(key=ski_audit.SINCE_KEY).set_value("Custom").run()
    at.date_input(key=ski_audit.SINCE_RANGE_KEY).set_value((date(2026, 12, 1), date(2026, 12, 6))).run()
    assert errors(at) == []
    assert skiaudit.since(found, "Custom", now, last, (date(2026, 12, 1), date(2026, 12, 6))).empty
    assert "No changes seen on the days picked." in _text(_tab(at, "Audit"))


# ---------------------------------------------------------------------------
# Lesson coverage
# ---------------------------------------------------------------------------
def _coverage_rows(block) -> list[dict]:
    rows = []
    for m in block.markdown:
        for tr in re.findall(r"<tr>(.*?)</tr>", m.value.split("<tbody>", 1)[-1], re.S) if "<tbody>" in m.value else []:
            rows.append({k: _plain(v) for k, v in re.findall(r"<t[hd][^>]*data-label='([^']*)'>(.*?)</t[hd]>", tr,
                                                              re.S)})
    return rows


def test_lesson_coverage_lists_open_pending_and_approved_requests(monkeypatch, sample_snapshot):
    cov = sample_snapshot.ski_coverage
    flagged = skicover.short_notice(cov)
    late = {ski_audit._day(d) for d in cov.loc[cov["request_id"].isin(flagged["request_id"]), "day"]}
    assert late == {date(2026, 12, 12), date(2026, 12, 19)}  # asked 10 days ahead; the others 15 days or more
    at = _ski(monkeypatch, tab="lesson-coverage")
    block = _tab(at, "Lesson coverage")
    text = _text(block)
    counts = {s: (cov["state"].str.lower() == s).sum() for s in ski_audit.STATES}
    heads = [f"{s.capitalize()} ({counts[s]})" for s in ski_audit.STATES]
    assert all(h in text for h in heads)
    assert text.index(heads[0]) < text.index(heads[1]) < text.index(heads[2])
    rows = _coverage_rows(block)
    assert len(rows) == len(cov)
    check = "ⓘ Check: asked 10 days ahead; the rule is 2 weeks."
    for r in rows:
        day = datetime.strptime(f"{r['Day']} 2026", "%a %b %d %Y").date()
        assert (r.get("Check") == check) == (day in late), r
        assert r["Instructor"] and r["Instructor"] != "nan" and r["Sub"]
    assert {r["AM/PM"] for r in rows} == {"AM", "PM", "Full day"}
    assert "reason" not in " ".join(" ".join(r.values()) for r in rows).lower()


def test_each_open_request_gets_find_a_sub_on_its_lessons(monkeypatch, sample_snapshot):
    ctx = _ctx(sample_snapshot)
    cov = sample_snapshot.ski_coverage
    lessons = programs.ski_lessons(ctx)
    open_ = cov[cov["state"].str.lower() == "open"]
    want = [(r["request_id"], eid) for r in open_.to_dict("records") for eid in ski_audit.sub_lessons(lessons, r)]
    assert want  # the sample plants open requests on days with lessons
    at = _ski(monkeypatch, tab="lesson-coverage")
    subs = [b for b in _tab(at, "Lesson coverage").button if b.label == "Find a sub"]
    assert sorted(b.key for b in subs) == sorted(ui.wkey("skicov-sub", rid, eid) for rid, eid in want)
    rows = [_plain(m.value) for m in _tab(at, "Lesson coverage").markdown if "asked for a sub" in m.value]
    assert len(rows) == len(want) and not any("reason" in r.lower() for r in rows)
    subs[0].click().run()
    assert errors(at) == []
    shown = at.session_state[assign.ASSIGN]
    rid, eid = next((rid, eid) for rid, eid in want if ui.wkey("skicov-sub", rid, eid) == subs[0].key)
    asked = open_[open_["request_id"] == rid].iloc[0]
    assert shown["event_id"] == eid and shown["replaces"] == str(asked["staff_id"])
    assert shown["why"].endswith("asked for a sub.")  # never a reason
    for role in ("Lodge & operations", "Staff member"):  # no Lesson coverage tab, so no Find a sub
        assert not [b for b in _ski(monkeypatch, role, tab="lesson-coverage").button if b.label == "Find a sub"]


def test_lesson_coverage_links_the_coverage_sheet_once_it_is_set(monkeypatch):
    monkeypatch.setitem(C.SHEET_LINKS, "ski_coverage", "https://sheets.example.test/d/coverage")
    at = _ski(monkeypatch, tab="lesson-coverage")
    links = [b for b in _tab(at, "Lesson coverage").get("link_button")
             if b.proto.url == "https://sheets.example.test/d/coverage"]
    assert len(links) == 1
    monkeypatch.setitem(C.SHEET_LINKS, "ski_coverage", "")
    at = _ski(monkeypatch, tab="lesson-coverage")
    assert not [b for b in _tab(at, "Lesson coverage").get("link_button")
                if "coverage" in str(getattr(b.proto, "url", ""))]


def test_a_coverage_row_whose_name_matched_nobody_says_someone(sample_snapshot):
    ctx = _ctx(sample_snapshot)
    assert ski_audit._who(ctx, "") == "Someone"
    assert ski_audit._who(ctx, float("nan")) == "Someone"
    assert ski_audit._who(ctx, "nobody-we-know") == "Someone"
    sid = sample_snapshot.staff["staff_id"].iloc[0]
    name = str(sample_snapshot.staff["name"].iloc[0])
    assert ski_audit._who(ctx, sid) == f"{name.split()[0]} {name.split()[-1][0]}."


# ---------------------------------------------------------------------------
# The Audit's half-day totals, and Volunteer shifts
# ---------------------------------------------------------------------------
def test_the_half_day_totals_are_in_the_audit(monkeypatch):
    at = _ski(monkeypatch)
    totals = next(e for e in _tab(at, "Audit").expander if e.label == "Half-day totals")
    text = _text(totals)
    assert "Salesforce and the sheet disagree, next two weeks" in text and "Lesson types this week" in text
    assert any("<th scope='col'>Half day</th>" in m.value for m in totals.markdown)  # the week, half day by half day
    gaps = totals.dataframe[0].value
    assert list(gaps.columns) == ["Day", "Half", "What to check", "Booked in Salesforce", "People on the sheet"]
    assert all(re.fullmatch(r"ⓘ \d+ not on the sheet|ⓘ sheet has \d+ more", w) for w in gaps["What to check"])


def test_volunteer_shifts_is_one_tab_with_a_choice_of_sheet(monkeypatch):
    at = _ski(monkeypatch, tab="volunteer-shifts")
    area = at.segmented_control(key="ski_vol_area")
    assert area.value == "front of house"
    assert [_plain(o) for o in area.options] == ["Front of house (two weeks out)", "Back of house (season)"]
    # On a phone with large text a choice wraps before its "(", never inside it, and is never cut with "…".
    assert "(two\u00a0weeks\u00a0out)" in area.options[0]
    css = " ".join(h.proto.body for h in at.get("html"))
    assert ".st-key-ski_vol_area button p" in css and "text-overflow:clip" in css
    assert "Front of house this week" in _text(_tab(at, "Volunteer shifts"))
    area.set_value("back of house").run()
    assert errors(at) == []
    assert "Back of house this week" in _text(_tab(at, "Volunteer shifts"))


def test_volunteer_shifts_with_no_export_names_the_import(monkeypatch, sample_snapshot):
    seen = []
    monkeypatch.setattr(programs, "_needs_export", lambda what, kind, ask, **kw: seen.append((what, kind, ask)))
    snap = dataclasses.replace(sample_snapshot, ski_volunteers=None)
    programs._ski_volunteers(_ctx(snap), [FIRST], FIRST, "back of house")
    assert len(seen) == 1 and seen[0][:2] == ("volunteer shift export", "ski-volunteers")
    assert "back of house sheet" in seen[0][2]


# ---------------------------------------------------------------------------
# The Day board
# ---------------------------------------------------------------------------
def test_the_day_board_offers_find_someone_and_flags_two_resorts_to_planners(monkeypatch, sample_snapshot):
    ctx = _ctx(sample_snapshot)
    day = date(2026, 12, 8)
    lessons = programs.ski_lessons(ctx)
    need = lessons[(pd.to_datetime(lessons["day"]).dt.date == day)
                   & lessons[skidays.NEED].isin([skidays.NONE, skidays.DRAFT])]
    two = skicover.two_resorts(lessons, day, day)
    assert len(need) == 3 and len(two) == 2
    at = _ski(monkeypatch, tab="day", day="2026-12-08")
    board = next(m.value for m in _tab(at, "Day").markdown if "rb-halves" in m.value)
    finds = [b for b in _tab(at, "Day").button if b.label == "Find someone"]
    assert sorted(b.key for b in finds) == [f"ski_find_{day}_{i}" for i in range(len(need))]
    assert sorted(x["event_id"] for x in programs.ski_to_find(ctx, day)) == sorted(need["event_id"])
    flagged = re.findall(r"class='rb-name'>([^<]*)<span class='rb-flag'>ⓘ\u00a0Two resorts that day</span>", board)
    assert sorted(flagged) == sorted(ctx.staff_name(s) for s in two["staff_id"])
    assert "<b>3</b> need an instructor" in " ".join(m.value for m in _tab(at, "Day").markdown)

    staff = _ski(monkeypatch, "Staff member", tab="day", day="2026-12-08")
    board = next(m.value for m in _tab(staff, "Day").markdown if "rb-halves" in m.value)
    assert "rb-flag" not in board and "rb-th-sub" not in board  # a planner's tools and checks
    assert not [b for b in _tab(staff, "Day").button if b.label == "Find someone"]


def test_two_resorts_says_today_on_today(monkeypatch):
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 8, 9, 0))
    at = _ski(monkeypatch, tab="day", day="2026-12-08")
    board = next(m.value for m in _tab(at, "Day").markdown if "rb-halves" in m.value)
    assert board.count("ⓘ\u00a0Two resorts today") == 2 and "Two resorts that day" not in board


def test_a_lesson_only_a_draft_covers_still_needs_an_instructor_on_the_day(monkeypatch):
    # The seed (a B week) plants a draft on a Friday afternoon lesson and publishes an instructor on its morning one.
    at = _ski(monkeypatch, tab="day", day="2026-12-18")
    assert at.button(key="rb_strip_r_ski_2026-12-18").label == "✕ 1 lesson needs an instructor (1 with a draft)"
    stats = " ".join(m.value for m in _tab(at, "Day").markdown if "rb-stats" in m.value)
    assert "<b>1</b> needs an instructor" in stats  # as the strip counts it, never 0 beside "1 has no instructor"


# ---------------------------------------------------------------------------
# The Week board
# ---------------------------------------------------------------------------
def test_the_weeks_need_row_counts_what_the_audit_and_the_day_count(monkeypatch, sample_snapshot):
    ctx = _ctx(sample_snapshot)
    week = [FIRST + timedelta(days=i) for i in range(7)]
    lines = {x.day: x.count for x in skidays.day_lines(programs.ski_lessons(ctx), week[0], week[-1])}
    found = ski_audit.audit_for(ctx, week[0], week[-1])
    aud10 = found.issues[found.issues["rule"] == "ski_aud_10"]["day"].map(ski_audit._day).value_counts().to_dict()
    assert lines == aud10 and set(lines) < set(week)  # some days need nobody: they read 0
    at = _ski(monkeypatch, tab="week")
    board = next(m.value for m in _tab(at, "Week").markdown if "rb-skiweek" in m.value)
    cells = _row(board, "✕ Need an instructor")
    assert len(cells) == 7
    for d, cell in zip(week, cells):
        n = re.search(r"✕ (\d+) needs? an instructor", cell.replace("\u00a0", " "))
        assert not n or "✕\u00a0" in cell, d  # the mark holds to its number
        assert (int(n.group(1)) if n else 0) == lines.get(d, 0), d
        assert n or "None" in cell, d
        assert ("data-rb-open" in cell) == (d in lines)


def test_the_weeks_need_row_counts_a_lesson_only_a_draft_covers(monkeypatch):
    at = _ski(monkeypatch, tab="week", day="2026-12-18")
    board = next(m.value for m in _tab(at, "Week").markdown if "rb-skiweek" in m.value)
    friday = _row(board, "✕ Need an instructor")[4]
    assert "✕\u00a01" in friday and "1\u00a0with a draft" in friday


def test_a_week_cell_says_each_half_and_wraps_only_after_its_dot():
    # "AM 4 · PM 6" (cp3a #37: a bare "4 | 6" said nothing): never a line that starts with "·", and each half kept
    # with its number.
    assert programs._pair(4, 6) == "AM\u00a04\u00a0· PM\u00a06"


def test_a_week_cell_shows_its_mark_and_says_its_words_to_screen_readers(sample_snapshot):
    ctx = _ctx(sample_snapshot)
    lessons = programs.ski_lessons(ctx)
    eid = next(i for i in lessons["event_id"] if ctx.worst([i])[0] is not None
               and ctx.worst([i])[0].key == readiness.NO_INSTRUCTOR)
    cell = programs._cell("3\u00a0| 6", "", "rb-sync", ids=[eid], heading="Tue Dec 8", ctx=ctx, marks_only=True)
    seen = re.sub(r"<[^>]+>", "", re.sub(r"<span class='rb-sr'>.*?</span>", "", cell))
    assert seen.startswith("✕") and "No instructor" not in html.unescape(seen)
    assert "No instructor" in html.unescape(cell)  # in its hover tip and for screen readers
    words = programs._cell("3\u00a0| 6", "", "rb-sync", ids=[eid], heading="Tue Dec 8", ctx=ctx)
    assert "No instructor" in html.unescape(re.sub(r"<span class='rb-sr'>.*?</span>", "", words))


def test_managers_see_each_instructors_lessons_this_week_flagged_only_past_a_set_most(monkeypatch):
    at = _ski(monkeypatch, tab="week")
    week = _tab(at, "Week")
    text = _text(week)
    assert "Lessons per instructor this week" in text and "ⓘ Check:" not in text
    assert "Nobody is flagged: the most equipment lessons a week isn't set yet" in text
    monkeypatch.setattr(skicover, "workload_threshold", lambda: 2)
    at = _ski(monkeypatch, tab="week")
    text = _text(_tab(at, "Week"))
    assert text.count("ⓘ Check:") == 1 and "ⓘ Check: 8 equipment lessons this week (at most 2 preferred)." in text
    assert "Flagged: more than 2 equipment lessons in the week" in text
    for role in ("Lodge & operations", "Staff member"):
        assert "Lessons per instructor this week" not in _text(_tab(_ski(monkeypatch, role, tab="week"), "Week"))


# ---------------------------------------------------------------------------
# The Season: participants with many instructors
# ---------------------------------------------------------------------------
def test_managers_see_participants_with_many_instructors_as_initials(monkeypatch):
    at = _ski(monkeypatch, tab="season")
    season = _tab(at, "Season")
    lines = [_plain(re.sub(r"<[^>]+>", "", m.value)) for m in season.markdown if "rb-attn-check" in m.value]
    assert lines
    for line in lines:
        assert re.fullmatch(r"ⓘ Check: [A-Z]\.[A-Z]\. \([^)]*\): \d+ instructors in \d+ lessons in the next two "
                            r"weeks \(at most 3 preferred\)\.", line.strip()), line
    opens = [b for b in season.button if b.label.startswith("Open the ")]
    assert len(opens) == len(lines)
    n = int(re.search(r"Open the (\d+) lessons", opens[0].label).group(1))
    opens[0].click().run()
    assert errors(at) == []
    assert len(at.session_state["_rb_dialog"]["ids"]) == n
    assert "Participants with many instructors" not in _text(_tab(_ski(monkeypatch, "Lodge & operations",
                                                                       tab="season"), "Season"))


def test_the_season_says_so_when_lessons_cant_be_told_apart_by_participant(monkeypatch):
    real = skidays.lessons
    monkeypatch.setattr(skidays, "lessons", lambda *a, **k: real(*a, **k).assign(pkey=""))
    at = _ski(monkeypatch, tab="season")
    text = _text(_tab(at, "Season"))
    assert "This needs lesson-by-lesson matching, which isn't turned on here" in text and "ⓘ Check:" not in text


# ---------------------------------------------------------------------------
# Both template weeks, as the sample follows today
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    """The sample worlds for a Friday in an A week (Dec 25, 2026) and in a B week (Jan 1, 2027)."""
    root = tmp_path_factory.mktemp("worlds")
    out = []
    for today in (date(2026, 12, 25), date(2027, 1, 1)):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(C, "SAMPLE_FOLLOWS_TODAY", True)
            where = sampleshift.folder(today, root=root)
        assert where != C.SAMPLE_DIR
        out.append(SimpleNamespace(today=today, snap=data.load_snapshot("sample", folder=where)))
    return out


def test_every_issue_shows_in_both_template_weeks_and_aud_10_counts_as_the_day_does(worlds):
    for w in worlds:
        first = pd.Timestamp(skiaudit.clock(w.snap)).date()  # the world's "as of" day, a Monday
        last = first + timedelta(days=13)
        ctx = _ctx(w.snap, day=first)
        found = ski_audit.audit_for(ctx, first, last)
        assert all(n > 0 for n in found.counts.values()) and len(found.counts) == len(skiaudit.RULES), w.today
        assert found.possible > 0, w.today
        aud10 = found.issues[found.issues["rule"] == "ski_aud_10"]["day"].map(ski_audit._day).value_counts()
        lines = {x.day: x.count for x in skidays.day_lines(programs.ski_lessons(ctx), first, last)}
        shortfalls = {d: len(programs.ski_shortfalls(ctx, d)["no_instructor"])
                      for d in (first + timedelta(days=i) for i in range(14))}
        assert aud10.to_dict() == lines == {d: n for d, n in shortfalls.items() if n}, w.today
