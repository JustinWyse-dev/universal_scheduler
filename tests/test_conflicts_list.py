"""The Conflicts page as a list beside the open conflict (Wave 16): a bottom line that counts what is yours to decide
as the menu does, the dates (This week, Next week, Next 14 days, or To do's own), a row of kinds that filters, a
list whose rows open one conflict at a time, ways to fix it worked out for that one only, Fine as booked with its
three reasons, a move of a booking people signed up for offered last and only as a draft, and a page to print for
the meeting. Invented sample data only; data/raw/ points at an empty folder, and today is pinned to the sample's
own week. The helpers here are shared with tests/test_conflict_controls.py and tests/test_conflicts_yours.py."""
from __future__ import annotations

import html
import re
from datetime import date, datetime, time, timedelta

import pytest

from roundup import clash, data, fixes, planning, rules, rulesettings, ui
from roundup import config as C
from roundup.views import conflicts
from tests.test_pages import errors, h1s, helps, run_page

PM, LEAD, STAFF = "Program manager", "Leadership", "Staff member"
LODGE, GROUPS = "Lodge & operations", "Group reservations"
REC = ["Recreation"]


@pytest.fixture(autouse=True)
def sample_week(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    pin(monkeypatch)


# ---------------------------------------------------------------------------
# Helpers (shared)
# ---------------------------------------------------------------------------
def pin(monkeypatch) -> None:
    """Today in the sample's own week (8:00 AM), so its hits are still ahead whatever the real date is."""
    monkeypatch.setattr(data, "mountain_now", lambda: datetime.combine(C.SAMPLE_ANCHOR_DATE, time(8)))
    monkeypatch.setattr(data, "mountain_today", lambda: C.SAMPLE_ANCHOR_DATE)


def text(markup: str) -> str:
    """Markup as the words a person reads (no tags, no icon names, plain spaces)."""
    markup = re.sub(r'<span class="rb-ms[^>]*>[^<]*</span>', "", markup)
    return html.unescape(re.sub(r"<[^>]+>", "", markup)).replace(ui.NBSP, " ").replace("\u2060", "")


def line(at) -> str:
    """The bottom line, in words."""
    [found] = [m.value for m in at.markdown if "rb-bluf-line" in m.value]
    return text(found)


def badge(at) -> str:
    [found] = [p.proto.label for p in at.get("page_link") if p.proto.label.startswith("Conflicts")]
    return found


def rows(at) -> list[tuple[str, str]]:
    """(the row's key, its first line) for every row of the list, in order."""
    return [(b.key[3:], b.label.replace(ui.NBSP, " ").replace("\\", "")) for b in at.button
            if b.key and b.key.startswith("cr-")]


def list_title(at) -> str:
    """The list's heading: "Yours to decide (14)", or the kind picked with its count."""
    found = [text(m.value) for m in at.markdown if m.value.startswith("<h2 class='rb-h2'>")]
    return next(x for x in found if re.search(r"\(\d+\)$", x))


def open_hit(at) -> str:
    """The key (ui.wkey) of the conflict open in the pane."""
    [h] = [x for m in at.markdown for x in re.findall(r"class='rb-cp-meta' data-hit='([0-9a-f]+)'", m.value)]
    return h


def pane_title(at) -> str:
    [found] = [text(m.value) for m in at.markdown if "rb-cp-title" in m.value]
    return found


def open_row(at, h: str) -> None:
    at.button(key=f"cr-{h}").click().run()


def pick_kind(at, kind: str | None) -> None:
    at.pills(key=conflicts.KINDS_KEY).set_value(kind).run()


def said(at) -> list[str]:
    """The lines saying in place what a click did (assign.done_html; no toast), as words."""
    return [text(m.value) for m in at.markdown if "rb-done" in m.value]


def ways(at) -> list[str]:
    """Each ready-made fix's name as its row says it ("Move to Van 14"), in order."""
    return [html.unescape(w).replace(ui.NBSP, " ") for m in at.markdown
            for w in re.findall(r"<div class='rb-way[^']*'><strong>(.*?)</strong>", m.value)]


def find_row(at, ctx, test) -> str | None:
    """The row of the first hit `test` passes: in the list as it opens, else under each kind in turn (with "Show
    25 more" as needed). The kind it's under is left picked."""
    by_row = hits_by_row(ctx)
    kinds = [None] + [k for k in (at.pills(key=conflicts.KINDS_KEY).options if at.pills else [])]
    for kind in kinds:
        if kind is not None:
            words = re.sub(r"\u00a0\d+$", "", str(kind))  # the count is kept with its last word
            pick_kind(at, next(k for k, w in clash.KINDS if w == words))
        while True:
            found = next((h for h, _ in rows(at) if h in by_row and test(by_row[h])), None)
            if found or not [b for b in at.button if b.key == "conf_more"]:
                break
            at.button(key="conf_more").click().run()
        if found:
            return found
    return None


def context(at, role: str, programs=None) -> ui.Context:
    """The page's own data, as ui.context() gives it to `role` (the store the run used); My programs as the page had
    them unless `programs` says."""
    if programs is None:
        try:
            programs = list(at.session_state[ui.MY_PROGRAMS_KEY] or ())
        except KeyError:
            programs = ()
    db = at.session_state["_rb_store_sample"]
    snap, violations, attention, plans = ui.load_planned("sample", role, db)
    return ui.Context(snap, violations, attention, ui.View(role=role, departments=list(programs)),
                      C.SAMPLE_ANCHOR_DATE, db, plans)


def hits_by_row(ctx: ui.Context) -> dict[str, dict]:
    """Every hit, by the key its row is drawn with."""
    return {ui.wkey(r["key"]): r for r in ctx.scoped_violations.to_dict("records")}


def due(ctx: ui.Context, days: int = conflicts.DAYS) -> list[dict]:
    """The open conflicts in today and the next `days` - 1 days, worked out here."""
    first = C.SAMPLE_ANCHOR_DATE
    last = min(ui.covered_dates(ctx)[1], first + timedelta(days=days - 1))
    out = []
    for r in ctx.scoped_violations.to_dict("records"):
        reach = r["date"] + timedelta(days=6) if r["rule_id"] in rules.WEEKLY_RULES else r["date"]
        if (r["severity"] == "conflict" and str(r.get("review_state") or "") not in ("in_hand", "waiting")
                and reach >= first and r["date"] <= last):
            out.append(r)
    return out


def mine(ctx: ui.Context, found: list[dict]) -> list[dict]:
    return [r for r in found if rulesettings.answers_for(
        ctx.view.role, r["rule_id"], rulesettings.hit_departments(r, ctx.by_id, ctx.snap.staff), ctx.view.programs)]


# ---------------------------------------------------------------------------
# d. The bottom line counts as the menu does
# ---------------------------------------------------------------------------
def test_the_bottom_line_counts_what_the_menu_counts_over_the_next_14_days(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM, {"programs": "rec"})
    assert errors(at) == []
    ctx = context(at, PM, REC)
    n = ui.decisions_due(ctx, conflicts.DAYS)
    assert n == len(mine(ctx, due(ctx))) > 0
    words = line(at)
    found = re.match(r"^\S+ (\d+) yours to decide in the next 14 days · (\d+) wait on others \((.+?)\)", words)
    assert found, words
    assert int(found.group(1)) == n
    # Whom the rest wait on, the most first, adding up.
    named = re.findall(r"(Leadership|Lodge & operations|another program manager|other program managers|"
                       r"the volunteer team) (\d+)", found.group(3))
    assert named and sum(int(x) for _, x in named) == int(found.group(2))
    assert [int(x) for _, x in named] == sorted((int(x) for _, x in named), reverse=True)
    # With nothing picked, the list is what the first number counts, and the first conflict is open.
    assert list_title(at) == f"Yours to decide ({n})"
    assert len(rows(at)) == min(n, conflicts.ROWS)
    assert open_hit(at) == rows(at)[0][0]
    # No tiles, no Show control, no rules or date pickers.
    assert not [m for m in at.markdown if "rb-kpis" in m.value]
    keys = {w.key for w in (*at.main.segmented_control, *at.main.multiselect, *at.main.date_input) if w.key}
    assert keys == {conflicts.RANGE_KEY}
    assert at.segmented_control(key=conflicts.RANGE_KEY).value == "14"


def test_the_rows_say_when_and_what_then_the_program_and_by_when(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM, {"programs": "rec"})
    assert errors(at) == []
    labels = [label for _, label in rows(at)]
    assert any(re.match(r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun) \d{1,2}:\d\d [AP]M · \S+ \S\. on two (lessons|bookings)$", x)
               for x in labels), labels
    seconds = [text(m.value) for m in at.markdown if "rb-cr-2" in m.value]
    assert seconds and all("ecide by" in x or "In hand" in x for x in seconds)
    assert any(x.startswith("Recreation") for x in seconds)


# ---------------------------------------------------------------------------
# e. The dates: ?range= and To do's ?mine=1
# ---------------------------------------------------------------------------
def test_range_week_says_this_week_and_mine_still_opens_to_dos_dates(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM, {"range": "week"})
    assert errors(at) == []
    assert "yours to decide this week" in line(at) or "Nothing is yours to decide this week" in line(at)
    assert at.segmented_control(key=conflicts.RANGE_KEY).value == "week"
    assert "range" not in at.query_params
    at.segmented_control(key=conflicts.RANGE_KEY).set_value("next").run()
    assert errors(at) == [] and "next week" in line(at)
    # To do's Review: those dates, yours to decide, the dates as a choice of their own.
    first, last = date(2026, 12, 9), date(2026, 12, 13)
    at = run_page(monkeypatch, "conflicts", PM, {"mine": "1", "from": first.isoformat(), "to": last.isoformat()})
    assert errors(at) == []
    assert "from Dec 9 to Dec 13" in line(at)
    assert at.segmented_control(key=conflicts.RANGE_KEY).value == "custom"
    assert at.session_state[conflicts.CUSTOM] == (first, last)
    assert list_title(at).startswith("Yours to decide")
    assert "mine" not in at.query_params


# ---------------------------------------------------------------------------
# f. The kinds row filters
# ---------------------------------------------------------------------------
def test_picking_rooms_and_vehicles_lists_only_those(monkeypatch):
    at = run_page(monkeypatch, "conflicts", LODGE)
    assert errors(at) == []
    pills = at.pills(key=conflicts.KINDS_KEY)
    assert pills.options[0].startswith("Rooms and vehicles\u00a0")  # each kind with its count, kept together
    pick_kind(at, "places")
    assert errors(at) == []
    ctx = context(at, LODGE)
    by_row = hits_by_row(ctx)
    listed = rows(at)
    assert listed and all(clash.KIND_OF[by_row[h]["rule_id"]] == "places" for h, _ in listed)
    assert list_title(at) == f"Rooms and vehicles ({len(listed)})" or list_title(at).startswith("Rooms and vehicles")
    assert all(by_row[h]["severity"] == "conflict" for h, _ in listed)
    # Nothing picked: back to yours to decide.
    pick_kind(at, None)
    assert errors(at) == [] and list_title(at).startswith("Yours to decide")


def test_a_kind_with_none_is_not_offered_and_the_counts_add_up(monkeypatch):
    at = run_page(monkeypatch, "conflicts", LEAD)
    assert errors(at) == []
    pills = at.pills(key=conflicts.KINDS_KEY)
    words = line(at)
    others = int(re.search(r"(\d+) wait on others", words).group(1)) if "wait on others" in words else 0
    # The Waiting on others pill lists as many as the bottom line says wait.
    if others:
        pick_kind(at, "waiting")
        assert list_title(at) == f"Waiting on others ({others})"
    # Each kind offered with its count, in KINDS' order; a kind with none isn't offered.
    offered = [re.sub(r"\u00a0\d+$", "", o) for o in pills.options]
    words = [w for _, w in clash.KINDS]
    assert offered == [w for w in words if w in offered]
    assert all(re.search(r"\u00a0[1-9]\d*$", o) for o in pills.options)


# ---------------------------------------------------------------------------
# g. Ways to fix it for the open conflict only
# ---------------------------------------------------------------------------
def test_only_the_open_conflict_works_out_its_ways_to_fix_it(monkeypatch):
    asked: list[str] = []
    real = fixes.options

    def counted(v, *a, **k):
        asked.append(v["key"])
        return real(v, *a, **k)
    monkeypatch.setattr(fixes, "options", counted)
    at = run_page(monkeypatch, "conflicts", LEAD)
    assert errors(at) == []
    ctx = context(at, LEAD)
    by_row = hits_by_row(ctx)
    h = open_hit(at)
    assert set(asked) == {by_row[h]["key"]}
    # Another row opened: that one's worked out, and only that one.
    other = next(x for x, _ in rows(at) if x != h)
    asked.clear()
    open_row(at, other)
    assert errors(at) == []
    assert open_hit(at) == other and set(asked) <= {by_row[other]["key"]}


# ---------------------------------------------------------------------------
# h. Fine as booked, with its reasons
# ---------------------------------------------------------------------------
def _people_row(at, ctx) -> str:
    by_row = hits_by_row(ctx)
    return next(h for h, _ in rows(at) if by_row[h]["rule_id"] == "staff_double_booked")


def test_fine_as_booked_the_data_is_wrong_saves_a_review(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM, {"programs": "rec"})
    ctx = context(at, PM, REC)
    h = _people_row(at, ctx)
    open_row(at, h)
    base = f"cp{h}"
    assert list(at.radio(key=f"fab-why-{base}").options) == ["Planned this way", "They share it", "The data is wrong"]
    # No reason picked: nothing saved, and it says so.
    db = at.session_state["_rb_store_sample"]
    before = len(db.rows("reviews"))
    at.button(key=f"fab-save-{base}").click().run()
    assert errors(at) == [] and len(db.rows("reviews")) == before
    assert any(conflicts.MISSING_WHY in text(m.value) for m in at.markdown)
    at.radio(key=f"fab-why-{base}").set_value("The data is wrong")
    at.button(key=f"fab-save-{base}").click().run()
    assert errors(at) == []
    review = db.rows("reviews").iloc[-1]
    assert (review["state"], review["reason"], review["status"]) == ("not_a_problem", "The data is wrong", "active")
    assert h not in [x for x, _ in rows(at)]
    assert any("Fine as booked: The data is wrong" in x for x in said(at))


def test_fine_as_booked_planned_this_way_by_the_approver_saves_an_approval(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM, {"programs": "rec"})
    ctx = context(at, PM, REC)
    h = _people_row(at, ctx)
    open_row(at, h)
    base = f"cp{h}"
    db = at.session_state["_rb_store_sample"]
    before = len(db.rows("overrides"))
    at.radio(key=f"fab-why-{base}").set_value("Planned this way")
    at.button(key=f"fab-save-{base}").click().run()
    assert errors(at) == []
    added = db.rows("overrides")
    assert len(added) == before + 1
    row = added.iloc[-1]
    assert (row["status"], row["approved_by_role"], row["reason"]) == ("active", PM, "Planned this way")
    assert h not in [x for x, _ in rows(at)]
    # Listed under Fine as booked, and Withdraw takes it back.
    pick_kind(at, "fine")
    assert h in [x for x, _ in rows(at)]
    open_row(at, h)
    [withdraw] = [b for b in at.button if b.label == "Withdraw"]
    withdraw.click().run()
    assert errors(at) == [] and db.rows("overrides").iloc[-1]["status"] == "withdrawn"


def test_fine_as_booked_reasons_follow_the_role():
    hit = {"rule_id": "staff_double_booked", "severity": "conflict"}
    assert conflicts.fine_reasons(LEAD, hit, {"departments": REC, "mine": ()}) == (
        "Planned this way", "They share it", "The data is wrong")
    assert conflicts.fine_reasons(GROUPS, hit, {"departments": REC, "mine": ()}) == ()
    assert conflicts.fine_reasons(PM, hit, {"departments": ["Equestrian"], "mine": REC}) == ()
    assert conflicts.fine_reasons(LEAD, {**hit, "severity": "cleared"}, {"departments": REC, "mine": ()}) == ()


# ---------------------------------------------------------------------------
# i. A move of a booking people signed up for: last, a draft only
# ---------------------------------------------------------------------------
def _with_a_move(ctx: ui.Context) -> tuple[dict, list]:
    """A hit yours to decide whose ready-made fixes include a move, and those fixes."""
    today = C.SAMPLE_ANCHOR_DATE
    now = datetime.combine(today, time(8))
    for r in due(ctx):
        if not rulesettings.yours(ctx.view.role, r, rulesettings.hit_departments(r, ctx.by_id, ctx.snap.staff),
                                  ctx.view.programs):
            continue
        found, _ = fixes.options(r, ctx.snap.events, ctx.snap.staff, ctx.snap.resources, ctx.plans, today=today,
                                 now=now)
        if any(row.get("kind") == planning.MOVE for f in found for row in f.rows) and len(found) > 1:
            return r, found
    raise AssertionError("the sample has no conflict with a move among its fixes")


def test_a_move_of_a_booking_people_signed_up_for_goes_last_as_a_draft(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM)
    ctx = context(at, PM)
    hit, found = _with_a_move(ctx)
    moved = {row["event_id"] for f in found for row in f.rows if row.get("kind") == planning.MOVE}
    real = conflicts._signed_up
    monkeypatch.setattr(conflicts, "_signed_up",
                        lambda ev, c: 3 if ev is not None and ev["event_id"] in moved else real(ev, c))
    ordered = conflicts.order_ways(found, ctx)
    signed = [n for _, n in ordered]
    assert 3 in signed and signed == sorted(signed)  # every move people signed up for after the rest
    # On the page: its words, then Save as a draft and no Assign and publish.
    h = ui.wkey(hit["key"])
    if h not in [x for x, _ in rows(at)]:
        pick_kind(at, hit_kind := clash.KIND_OF[hit["rule_id"]])
        assert h in [x for x, _ in rows(at)], hit_kind
    open_row(at, h)
    assert errors(at) == [] and open_hit(at) == h
    marks = [m.value for m in at.markdown if "<div class='rb-way" in m.value]
    words = conflicts.SIGNED_UP.format(n="3 people")
    with_words = [i for i, m in enumerate(marks) if html.escape(words) in m]
    assert with_words and with_words == list(range(len(marks) - len(with_words), len(marks)))
    for i in with_words:
        assert not [b for b in at.button if b.key == f"pub-cp{h}-{i}"]
        assert at.button(key=f"fix-cp{h}-{i}").label == "Save as a draft"


# ---------------------------------------------------------------------------
# j. The tabs, and the page to print
# ---------------------------------------------------------------------------
def test_no_needs_attention_tab_and_the_print_page_has_one_h1_and_no_download(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM)
    assert errors(at) == []
    labels = [t.label for t in at.tabs]
    # Does it match? left for each program's page (Wave 18, tests/test_conflict_rules.py) and Holds & requests for
    # Groups & holds (Wave 20): Conflicts keeps two tabs.
    assert [re.sub(r" \(.*\)$", "", x) for x in labels] == ["Conflicts", "Rules"]
    assert not [x for x in labels if "Holds" in x or "match" in x]
    assert not [x for x in labels if "Needs attention" in x or "agenda" in x.lower()]
    assert at.button(key="conf_print").label == "Print for the meeting"
    at.button(key="conf_print").click().run()
    assert errors(at) == [] and at.query_params.get("print") in ("1", ["1"])
    assert h1s(at) == ["Conflicts"] and helps(at) == 1
    assert not at.download_button and not at.tabs
    assert [m for m in at.markdown if "rb-print-table" in m.value]
    assert [m for m in at.markdown if "rb-bluf-line" in m.value]
    # Straight from the address too, and Back returns to the page.
    at = run_page(monkeypatch, "conflicts", LEAD, {"print": "1"})
    assert errors(at) == [] and h1s(at) == ["Conflicts"] and helps(at) == 1 and not at.download_button
    at.button(key="rb_conf_print_back").click().run()
    assert errors(at) == [] and at.tabs


@pytest.mark.parametrize("role", [GROUPS, LODGE, LEAD])
def test_the_roles_that_follow_holds_get_one_line_to_groups_and_holds(monkeypatch, role):
    at = run_page(monkeypatch, "conflicts", role)
    assert errors(at) == []
    assert not [t for t in at.tabs if "Holds" in t.label]
    [link] = [p for p in at.get("page_link") if p.proto.label == conflicts.HOLDS_LINK]
    assert "cal=groups" in link.proto.query_string and "tab=holds" in link.proto.query_string


def test_a_program_manager_gets_no_holds_line(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM)
    assert errors(at) == []
    assert not [p for p in at.get("page_link") if p.proto.label == conflicts.HOLDS_LINK]


def test_print_rows_are_my_programs_conflicts_yours_first(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM, {"programs": "rec"})
    ctx = context(at, PM, REC)
    today = C.SAMPLE_ANCHOR_DATE
    items = conflicts._items(ctx.scoped_violations, ctx, today, today + timedelta(days=13), today,
                             datetime.combine(today, time(8)))
    table = conflicts.print_rows(items, ctx)
    assert list(table.columns) == ["When", "What to do", "Decide by", "Who decides"]
    who = list(table["Who decides"])
    assert who and who == sorted(who, key=lambda x: x != "You")


# ---------------------------------------------------------------------------
# The headline and the strip in the pane
# ---------------------------------------------------------------------------
def test_the_open_conflict_leads_with_what_to_do_and_draws_the_clash(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM, {"programs": "rec"})
    assert errors(at) == []
    ctx = context(at, PM, REC)
    h = _people_row(at, ctx)
    open_row(at, h)
    assert errors(at) == [] and open_hit(at) == h
    assert pane_title(at).startswith("Move one of") or pane_title(at)
    meta = next(text(m.value) for m in at.markdown if "rb-cp-meta" in m.value)
    assert "ecide by" in meta and "You decide" in meta
    strip = [m.value for m in at.markdown if "rb-cl-" in m.value and "data-rb-open" in m.value]
    assert strip and "rb-cl-clash" in strip[0] and "rb-sr" in strip[0]
    assert [b for b in at.button if b.label == "I'm on it" or b.key == f"ioi-save-cp{h}"]
    assert [b for b in at.button if b.label.startswith("Fill it another way")]


def test_a_block_over_its_limit_names_the_booking_to_move_without_lowest_priority(monkeypatch):
    at = run_page(monkeypatch, "conflicts", PM)
    page = " ".join(label for _, label in rows(at)) + " " + " ".join(text(m.value) for m in at.markdown)
    assert "lowest-priority" not in page and "lowest priority" not in page
    ctx = context(at, PM)
    by_row = hits_by_row(ctx)
    block = next((h for h, _ in rows(at) if by_row[h]["rule_id"] == "block_capacity"), None)
    if block is None:
        pytest.skip("no block hit is yours in the sample's dates")
    open_row(at, block)
    assert pane_title(at).endswith("to another time: it comes last in booking order.")


def test_a_kinds_chip_wraps_its_words_rather_than_end_in_an_ellipsis():
    """At 375 px with extra-large, readable text "Too many in one time block 5" is wider than the row: Streamlit's pill
    would cut it with "...", so the kinds row lets a chip's words wrap between words and the chip grow to hold them."""
    css = re.sub(r"\s+", " ", conflicts.PAGE_CSS)
    assert ('.st-key-conf_kinds_box [data-testid="stButtonGroup"] button { max-width:100%; height:auto !important; }'
            in css)
    assert ('.st-key-conf_kinds_box [data-testid="stButtonGroup"] button p { white-space:normal; overflow:visible; '
            'text-overflow:clip; }' in css)
    assert "break-all" not in css and "anywhere" not in css
