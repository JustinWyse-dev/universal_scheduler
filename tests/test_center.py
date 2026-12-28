"""The center board's numbers (roundup/center.py, pure): the scoreboard worst first, the next 14 days by program and
the days ahead that need help. Invented rows only."""
from __future__ import annotations

from datetime import date, timedelta

from roundup import center

DAY = date(2026, 12, 23)  # a Wednesday


def line(program: str, lessons=0, no_instructor=0, need_people=0, conflicts=0, staffing_unknown=0, ready=0,
         ids=None, conflict_keys=None) -> dict:
    """A program line as todo.program_lines gives it."""
    counts = {"lessons": lessons, "no_instructor": no_instructor, "need_people": need_people, "ready": ready,
              "staffing_unknown": staffing_unknown, "on_time_off": 0, "conflicts": conflicts}
    found = {k: [] for k in counts}
    for key, n in counts.items():
        found[key] = list((ids or {}).get(key, [f"{program[:3].lower()}-{key}-{i}" for i in range(n)]))
    return {"program": program, **counts, "ids": found, "off": [],
            "conflict_keys": list(conflict_keys or [f"{program}-c{i}" for i in range(conflicts)])}


# ---------------------------------------------------------------------------
# (a) The scoreboard
# ---------------------------------------------------------------------------
def test_the_scoreboard_puts_the_worst_program_first_and_leaves_zeros_as_zeros():
    rows = [line("Adventure", lessons=9, ready=9),
            line("Recreation", lessons=8, need_people=2, ready=6),
            line("Equestrian", lessons=4, no_instructor=1, ready=3),
            line("Indoor Climbing", lessons=6, conflicts=3, ready=6),
            line("Camps", lessons=2, staffing_unknown=2),
            line("Archery", lessons=3, need_people=2, ready=1, conflicts=1)]
    order = [r["program"] for r in center.scoreboard(rows)]
    # No instructor first, then needs people (a conflict breaks the tie), conflicts, unknown, then the busiest.
    assert order == ["Equestrian", "Archery", "Recreation", "Indoor Climbing", "Camps", "Adventure"]
    adventure = next(r for r in center.scoreboard(rows) if r["program"] == "Adventure")
    assert (adventure["no_instructor"], adventure["conflicts"], adventure["ready"]) == (0, 0, 9)
    # Even problems: the busier program first, then by name.
    assert [r["program"] for r in center.scoreboard([line("B", lessons=2), line("A", lessons=2),
                                                      line("C", lessons=5)])] == ["C", "A", "B"]


# ---------------------------------------------------------------------------
# (b) The next 14 days
# ---------------------------------------------------------------------------
def _days(n=14):
    return [DAY + timedelta(days=i) for i in range(n)]


def test_fourteen_names_the_five_programs_with_most_problems_then_everything_else_summed():
    days = _days()
    names = ["P1", "P2", "P3", "P4", "P5", "P6", "Quiet"]
    by_day = {d: [] for d in days}
    # P1 has the most problems over the days, P6 the fewest; Quiet has none.
    for n, name in enumerate(names[:6]):
        by_day[days[0]].append(line(name, lessons=6, no_instructor=6 - n, ready=n))
    by_day[days[0]].append(line("Quiet", lessons=3, ready=3))
    by_day[days[1]].append(line("P6", lessons=1, need_people=1))
    f = center.fourteen(by_day)
    assert f["days"] == days
    assert [r["program"] for r in f["rows"]] == ["P1", "P2", "P3", "P4", "P5", center.OTHERS]
    assert all(len(r["cells"]) == 14 for r in f["rows"])
    # Everything else sums P6 (one no instructor) and Quiet (none) on the first day, and P6's one on the second.
    rest = f["rows"][-1]["cells"]
    assert rest[0]["marks"] == [("\u2715", 1)] and rest[0]["text"] == "\u2715\u00a01"
    assert rest[1]["marks"] == [("!", 1)]
    # A day with nothing is "·".
    assert f["rows"][0]["cells"][5]["text"] == center.NOTHING and f["rows"][0]["cells"][5]["ids"] == []
    # top= picks how many are named.
    assert [r["program"] for r in center.fourteen(by_day, top=2)["rows"]] == ["P1", "P2", center.OTHERS]


def test_a_cells_marks_go_in_their_order_and_its_ids_are_its_marks_ids_joined():
    by_day = {DAY: [line("Recreation", lessons=9, staffing_unknown=2, conflicts=6, no_instructor=1, ready=0,
                         ids={"no_instructor": ["a"], "staffing_unknown": ["b", "c"], "conflicts": ["a", "d"],
                              "ready": ["z"]})]}
    cell = center.fourteen(by_day)["rows"][0]["cells"][0]
    assert cell["marks"] == [("\u2715", 1), ("\u26a0\ufe0e", 6), ("?", 2)]
    assert cell["text"] == "\u2715\u00a01 \u26a0\ufe0e\u00a06 ?\u00a02"
    assert cell["ids"] == ["a", "d", "b", "c"]  # ✕'s, then ⚠︎'s, then ?'s, each once; never the ready ones


def test_everything_else_counts_a_conflict_two_programs_share_once():
    by_day = {DAY: [line(f"P{i}", lessons=1, no_instructor=1) for i in range(5)]
              + [line("X", lessons=1, conflicts=1, conflict_keys=["shared"]),
                 line("Y", lessons=1, conflicts=1, conflict_keys=["shared"])]}
    rest = center.fourteen(by_day)["rows"][-1]
    assert rest["program"] == center.OTHERS and rest["cells"][0]["marks"] == [("\u26a0\ufe0e", 1)]


# ---------------------------------------------------------------------------
# (c) The days ahead that need help (a phone)
# ---------------------------------------------------------------------------
def test_a_day_ahead_names_two_programs_worst_first_and_counts_the_rest():
    tomorrow = DAY + timedelta(days=1)
    by_day = {DAY: [line("Recreation", lessons=2, no_instructor=2)],
              tomorrow: [line("Adventure", lessons=4, staffing_unknown=1, ready=3),
                         line("Equestrian", lessons=5, need_people=3, ready=2),
                         line("Recreation", lessons=9, conflicts=6, ready=9)]}
    f = center.fourteen(by_day)
    lines = center.ahead_lines(f, after=DAY - timedelta(days=1))
    assert [d for d, _, _ in lines] == [DAY, tomorrow]
    # The day shown is left out by default: only the days after it.
    (d, text, ids), = center.ahead_lines(f)
    assert d == tomorrow
    assert text == "Thu Dec 24 \u00b7 Recreation \u26a0\ufe0e\u00a06 \u00b7 Equestrian !\u00a03 \u00b7 1 more program"
    assert set(ids) == {"adv-staffing_unknown-0", *(f"equ-need_people-{i}" for i in range(3)),
                        *(f"rec-conflicts-{i}" for i in range(6))}


def test_the_brief_example_reads_as_written():
    wed = DAY
    f = center.fourteen({wed - timedelta(days=1): [],
                         wed: [line("Recreation", lessons=9, conflicts=6), line("Equestrian", lessons=4, need_people=3),
                               line("Camps", lessons=1, staffing_unknown=1)]})
    (_, text, _), = center.ahead_lines(f)
    assert text.replace("\u00a0", " ") == "Wed Dec 23 \u00b7 Recreation \u26a0\ufe0e 6 \u00b7 Equestrian ! 3 \u00b7 1 more program"


def test_days_with_nothing_have_no_line_and_more_programs_are_counted_in_plural():
    days = _days(3)
    f = center.fourteen({days[0]: [], days[1]: [], days[2]: [line(f"P{i}", lessons=1, no_instructor=1)
                                                             for i in range(5)]})
    (d, text, _), = center.ahead_lines(f)
    assert d == days[2] and text.endswith("\u00b7 3 more programs")
    assert center.ahead_lines(center.fourteen({days[0]: [], days[1]: [line("A", lessons=2, ready=2)]})) == []


def test_a_phones_card_says_the_lessons_then_each_count_with_its_mark():
    head, parts = center.card_words(line("Recreation", lessons=12, no_instructor=3, ready=9))
    assert head == "Recreation \u00b7 12 lessons"
    assert parts == [("no_instructor", "\u2715 3 need an instructor"), ("ready", "\u2713 9 ready")]
    head, parts = center.card_words(line("Adventure", lessons=6, ready=6))
    assert parts == [("lessons", "\u2713 All 6 lessons ready")]
    assert center.card_words(line("Camps"))[0] == "Camps \u00b7 No lessons"


def test_the_shared_conflict_note_only_when_two_rows_count_one():
    """'A conflict two programs share counts in both their rows.' showed even when none was shared (cp3a #22)."""
    assert center.shared([{"conflict_keys": ["a"]}, {"conflict_keys": ["a", "b"]}])
    assert not center.shared([{"conflict_keys": ["a"]}, {"conflict_keys": ["b"]}, {}])
    assert not center.shared([])


def test_a_program_with_many_problems_stays_a_row_and_only_the_rest_fold_into_everything_else():
    """G07 (Wave 22, lead item L8): the five programs with most problems are always rows, however many problems
    each has; only programs past the fifth are summed into Everything else, and nothing is folded behind a Show."""
    from roundup.views import center_home
    days = _days(7)
    by_day = {d: [] for d in days}
    for n, name in enumerate(["P1", "P2", "P3", "P4", "P5", "P6", "P7"]):
        by_day[days[0]].append(line(name, lessons=30, no_instructor=30 - n, conflicts=12))
    f = center.fourteen(by_day)
    assert [r["program"] for r in f["rows"]] == ["P1", "P2", "P3", "P4", "P5", center.OTHERS]
    page = center_home.table_html(f, DAY)
    assert all(f"<th scope='row'>{p}</th>" in page for p in ("P1", "P2", "P3", "P4", "P5", center.OTHERS))
    assert "Show" not in page and "P6" not in page and "P7" not in page
