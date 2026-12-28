"""Repairs after the first checkpoint review of Waves 4 and 5 (Dec 22, 2026): where a booking comes from in words,
About the data's times on a phone, the Time blocks' lunch gap, Leadership's conflicts by program, the next day's
"staffing unknown", Who's working's departments, the TV board's offered shifts, the refused board's frame, Park City
Mountain Village as the home mountain, and the header's role line. Invented data only (the sample)."""
from __future__ import annotations

import html
import json
import re
from datetime import date, datetime, time
from pathlib import Path

import pandas as pd

from roundup import config as C
from roundup import data, overlay, skiaudit, todo, tv, ui
from roundup.salesforce import ski_bookings
from roundup.sources import ski, ski_coverage
from roundup.views import home, home_rail
from roundup.views import tv as tv_view

from .test_auth import _html, _shown, azure  # noqa: F401  (azure is a fixture)
from .test_home import LEAD, TODAY, _ctx, sample_only  # noqa: F401  (sample_only: sample data, the clock pinned)
from .test_pages import errors, open_as, run_page
from .test_polish_shared_look import _one, _sent


def _words(markup: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", markup)).replace(ui.NBSP, " ")


# ---------------------------------------------------------------------------
# Where a booking comes from, in words (Conflicts' cards, Details)
# ---------------------------------------------------------------------------
def test_every_source_has_words_of_its_own():
    """The lesson coverage sheet's time off read "Away: Haven T. · ski_coverage" on Conflicts: ui.source_label had
    no words for it, and ui.source_name said "its source"."""
    events = data.load_snapshot("sample").events
    assert "ski_coverage" in set(events["source"])  # the sample has the sheet's approved time off
    for source in sorted(set(events["source"]) | set(C.SOURCES)):
        assert ui.source_label({"source": source, "calendar": "Some calendar"}) != source, source
        assert ui.source_name(source) != "its source", source
    assert ui.source_label({"source": "ski_coverage", "calendar": ""}) == C.SOURCES["ski_coverage"]
    assert ui.source_name("ski_coverage") == "the lesson coverage sheet"


# ---------------------------------------------------------------------------
# About the data: a source's time goes under it when the row is too narrow, never past its edge
# ---------------------------------------------------------------------------
def test_a_sources_time_goes_under_it_when_both_dont_fit(monkeypatch):
    css = _sent(monkeypatch)
    row = _one(css, ".rb-sources li", exact=True)
    assert "display:flex" in row and "flex-wrap:wrap" in row
    when = _one(css, ".rb-sources li span:last-child", exact=True)
    assert "margin-left:auto" in when and "text-align:right" in when  # still at the right, on its own line
    for bad in ("anywhere", "break-all", "height:"):
        assert bad not in row + when, bad
    # The time itself still never breaks inside its date or its time.
    out = ui.sources_html([data.SourceTime("bigpicture", "Big Picture plan (Groups & Military)",
                                           "2026-12-21T07:00:00")])
    assert f"Mon{ui.NBSP}Dec{ui.NBSP}21, 7:00{ui.NBSP}AM" in out


# ---------------------------------------------------------------------------
# Home's Time blocks: a lesson that starts over lunch, or in a gap, is under the next block
# ---------------------------------------------------------------------------
def test_a_lesson_that_starts_between_blocks_goes_under_the_next_one():
    blocks = overlay.blocks()
    starts = {b.key: b.start for b in blocks}

    def block_at(hhmm: str, pad: int = 0) -> str:
        return overlay.block_of({"start": pd.Timestamp(f"2026-12-09 {hhmm}"), "buffer_before_min": pad}, blocks)

    assert starts[block_at("12:30")] == time(12, 45)   # a 12:30 PM ski lesson: 12:45–2:00 PM, not 10:30–11:45 AM
    assert starts[block_at("12:00")] == time(12, 45)   # over lunch
    assert starts[block_at("10:20")] == time(10, 30)   # in the gap after 9:00–10:15 AM
    assert starts[block_at("09:00")] == time(9, 0) and starts[block_at("10:14")] == time(9, 0)
    assert starts[block_at("08:45", pad=15)] == time(9, 0)  # set-up time doesn't move a program earlier
    assert block_at("08:00") == "early" and block_at("21:45") == "evening"


# ---------------------------------------------------------------------------
# Home's next day says "staffing unknown", as the program lines over it do; the tile stays short
# ---------------------------------------------------------------------------
def test_the_next_day_says_staffing_unknown_as_the_program_lines_do():
    ctx = _ctx(LEAD)
    open_conf = home.home_conflicts(ctx, False)
    nxt = home.next_day_tiles(ctx, ctx.events, TODAY, open_conf)
    unknown = next(t for t in nxt if t["icon"] == "unknown")
    assert unknown["n"] and unknown["label"] == "staff unknown"  # the tile, short enough for the narrowest one
    words = _words(home.counts_html(nxt, TODAY, {}))
    assert f"{unknown['n']} staffing unknown" in words and "staff unknown" not in words
    opened = [json.loads(html.unescape(a)) for a in re.findall(r'data-rb-open="([^"]*)"', home.counts_html(nxt, TODAY, {}))]
    assert f"Staffing unknown · {TODAY:%a %b} {TODAY.day}" in [o.get("heading") for o in opened]  # its list's name


# ---------------------------------------------------------------------------
# Who's working: a department of several names wraps after a slash, never mid-word
# ---------------------------------------------------------------------------
def test_whos_working_lets_a_long_department_wrap_after_each_slash():
    t = pd.Timestamp
    row = {"name": "Ash Example", "role": "instructor", "first": t("2026-12-12 10:30"), "last": t("2026-12-12 12:00"),
           "hours": 1.5, "on": [("10:30 AM", "Sample Camp")], "ids": ["a"]}
    out = home.working_html([{**row, "department": "Camps/Community/Education"},
                             {**row, "name": "Bo Example", "department": "Recreation"}], date(2026, 12, 12))
    assert "Camps/<wbr>Community/<wbr>Education" in out
    assert "Camps/Community/Education" in _words(out.replace("<wbr>", ""))
    # The hours may wrap after their dash too, never inside a time: four columns fit a tablet with large text.
    assert f"10:30{ui.NBSP}AM–<wbr>12:00{ui.NBSP}PM" in out and ui.WJ not in out


# ---------------------------------------------------------------------------
# The TV board: an offered or just-updated shift may take a third line, so its time and title aren't cut
# ---------------------------------------------------------------------------
def test_an_offered_shift_on_the_tv_takes_a_third_line_and_the_rest_keep_two():
    now = datetime(2026, 12, 12, 10, 0)
    start = pd.Timestamp("2026-12-13 15:00")
    shifts = [tv.Shift("lesson", start, start + pd.Timedelta(minutes=50), "Private lesson",
                       [("volunteers", "1 volunteer spot")], offered=True),
              tv.Shift("chores", start, start + pd.Timedelta(hours=1), "Barn chores",
                       [("volunteers", "2 volunteer spots")])]
    page = tv_view.board_html(tv.Board(date(2026, 12, 12), [], []), as_of="", now=now, shifts=shifts,
                              changes=tv.Changes(shifts={"lesson": now}))
    band = re.search(r"<section class='tv-shifts'.*?</section>", page, flags=re.S).group(0)
    items = re.findall(r"<li([^>]*)>(.*?)</li>", band)
    assert [cls for cls, _ in items] == [" class='is-fresh tv-tagged'", ""]
    assert "Offered on Home" in items[0][1] and "Just updated" in items[0][1]
    css = tv_view.page_css(True)
    assert re.search(r"\.tv-shifts li \{[^}]*-webkit-line-clamp: 2", css)
    assert re.search(r"\.tv-shifts li\.tv-tagged \{ -webkit-line-clamp: 3; \}", css)


# ---------------------------------------------------------------------------
# The TV board's address with sign-in on: a refusal in Roundup's own frame, and still nothing of the board
# ---------------------------------------------------------------------------
def test_the_refused_board_is_in_roundups_own_frame(azure):  # noqa: F811
    for roles in (None, ["SomeOtherApp.Admin"]):
        at = azure("home", roles, query={"board": "tv"})
        assert 'id=\\"rb-tv\\"' not in _html(at) and [t.value for t in at.title] == [C.APP_NAME]
        assert any(str(m.value).startswith("<style class='rb-frame'>") for m in at.markdown)  # the bar's frame
        assert "--rb-heading" in _html(at)  # Roundup's colors and fonts
        assert "__rbSessionCheck" not in _html(at)  # nobody here may view as anyone: no admin check
        assert _shown(at).startswith(C.APP_NAME) and len(at.error) == 1


# ---------------------------------------------------------------------------
# Park City Mountain Village is the home mountain, as LOCATION_MAP has it; PCM is still to confirm
# ---------------------------------------------------------------------------
def test_park_city_mountain_village_is_the_home_mountain_everywhere():
    assert C.LOCATION_MAP["park city mountain village"] == C.SKI_DEFAULT_LOCATION
    assert C.SKI_RESORT_ALIASES["Park City Mountain Village"] == ""
    for read in (ski.resort_code, ski_coverage.resort_code, ski_bookings.resort_of, skiaudit._resort):
        assert read("Park City Mountain Village") == "", read
        assert read("Park City Mountain") == "PCM", read  # the resort itself: still another resort (TO CONFIRM)
    assert ski.resort_code("At Park City Mountain Village") == ""


def test_about_the_data_lists_park_city_mountain_as_still_to_confirm(monkeypatch):
    at = run_page(monkeypatch, "health", "Program manager")
    assert errors(at) == []
    text = " ".join(str(m.value) for m in at.markdown).replace(ui.NBSP, " ")
    # In words: no page shows the code alone (test_words).
    assert "**Park City Mountain:** a ski lesson the ski sheet marks as Park City Mountain counts as off site" in text
    assert "McGrath Mountain Center, the home mountain" in text and "PCM" not in text


# ---------------------------------------------------------------------------
# The header's role line never starts a line with "·"
# ---------------------------------------------------------------------------
def test_the_headers_role_line_keeps_its_dot_with_the_role(monkeypatch):
    at = open_as(monkeypatch, "home", "Staff member")
    assert errors(at) == []
    [meta] = [str(m.value) for m in at.markdown if "rb-meta-text" in str(m.value)]
    assert f"Viewing as Staff member{ui.NBSP}· " in meta and "Staff member · " not in meta


# ---------------------------------------------------------------------------
# Leadership's Home on a computer: To do one click away (Home, round 2), so the day comes up first. Its fold shows
# the short form (todo.SHOWN rows, then "Show all"); the urgent rows are in Fix first, To approve and Only Leadership
# decides beside the day.
# ---------------------------------------------------------------------------
def _fold(at):
    [fold] = [e for e in at.expander if e.label.startswith("All of To do (")]
    return fold


def _todo_rows(node) -> int:
    return sum("rb-todo-title" in str(m.value) for m in node.markdown)


def _todo_total(node) -> int:
    [line] = [str(m.value) for m in node.markdown if "rb-todo-sum" in str(m.value)]
    return int(re.search(r"You have (\d+) things", line).group(1))


def test_leaderships_to_do_is_folded_one_click_away_with_its_short_form_and_the_rest_on_show_all(monkeypatch):
    at = open_as(monkeypatch, "home", LEAD)
    assert errors(at) == []
    fold = _fold(at)
    total = _todo_total(fold)
    assert fold.label == f"All of To do ({total})"
    assert total > todo.SHOWN + 1  # the sample gives Leadership more than that to do
    assert _todo_rows(fold) == todo.SHOWN
    [more] = [b for b in at.button if b.key == "home_todo_more"]
    assert more.label == f"Show all {total}"
    more.click().run()
    assert errors(at) == [] and _todo_rows(_fold(at)) == total
    # A program manager's fold keeps five (or all six) before "Show all".
    at = open_as(monkeypatch, "home", "Program manager")
    assert errors(at) == []
    fold = _fold(at)
    total = _todo_total(fold)
    assert _todo_rows(fold) == (total if total <= 6 else 5)


# ---------------------------------------------------------------------------
# The presentation script: the live TV scene, and what these repairs changed on the screens it walks through
# ---------------------------------------------------------------------------
def test_the_script_has_the_live_tv_scene_and_leaderships_folded_to_do():
    """The script had no scene for a shift offered, picked up and "Just filled" on the TV boards, and said nothing
    of Leadership's To do on a computer or of the next day's counts. Home, round 2: To do is folded one click away
    ("All of To do (N)", its short form inside, then Show all), and the next day is Fix first's one line."""
    script = (Path(__file__).resolve().parents[1] / "docs" / "DEMO_SCRIPT.md").read_text(encoding="utf-8")
    flat = re.sub(r"\s+", " ", script)
    assert "| 5 | Live on the TV boards |" in flat and "## 5. Live on the TV boards" in flat
    scene = flat[flat.index("## 5. Live on the TV boards"):flat.index("## Close")]
    for words in ("?board=tv", "**Offer it to 14 volunteers**", "**Pick it up**", "Just filled: Private lesson",
                  "?board=ski-tv", "**Assign and publish**", "Just filled: Ski lesson"):
        assert words in scene, words
    assert "never by whom" in scene and "It never says to whom" in scene  # the board names nobody
    assert "On a computer it shows its first two rows" not in flat
    big = flat[flat.index("## 4. The big picture"):flat.index("## 5. Live on the TV boards")]
    assert "**All of To do (7)**" in big and "five rows" in big and "**Show all 7**" in big and todo.SHOWN == 5
    tomorrow = home_rail.tomorrow_words({"no_instructor": 1}).replace(ui.NBSP, " ")
    assert f"**Thu Dec 31: {tomorrow}**" in flat and "**Open Thursday**" in flat  # Fix first's next day, in its words
