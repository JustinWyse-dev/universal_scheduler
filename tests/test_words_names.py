"""Names, not codes (roundup/words.py): every program, resort, vehicle, kind of booking, support level and role in
words, so nobody has to know a code. "DV" reads "Deer Valley", "B05" "Bus 05", "GF shift" "Group facilitator shift",
"AR - Morning Group" "Archery · Morning Group", and the Recreation calendar is "Recreation", never "Rec".

The pages that use it have their own tests: skidays' day lines (tests/test_skidays.py), Ski lessons
(tests/test_ski_instructor.py), both TV boards (tests/test_tv.py, tests/test_ski_tv.py) and Find
(tests/test_search.py). tests/test_words.py scans every page for a code alone.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pandas as pd
import pytest

from roundup import calendars, words
from roundup import config as C

from .test_pages import errors

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


# a. resorts
def test_a_resort_reads_by_its_name():
    assert words.resort("DV") == "Deer Valley" and words.resort("CY") == "Canyons"
    assert words.resort("PCM") == "Park City Mountain" and words.resort("BR") == "Brighton"
    assert words.offsite("CY") == "Offsite at Canyons" and words.offsite("DV") == "Offsite at Deer Valley"
    assert words.resort("ZZ") == "ZZ"  # a code it doesn't know stays as it is
    assert words.resort("") == words.offsite("") == words.offsite(None) == words.offsite(float("nan")) == ""
    assert words.resort("Deer Valley") == "Deer Valley"  # a name already in words stays


# b. vehicles
def test_a_vehicle_reads_by_its_kind_and_number_or_its_own_name():
    assert words.vehicle("B05") == "Bus 05" and words.vehicle("TR1") == "Trailer 1"
    assert words.vehicle("V03") == "Van 03" and words.vehicle("S2") == "Suburban 2" and words.vehicle("C1") == "Car 1"
    named = pd.DataFrame([{"resource_id": "V09", "name": "Accessible van"}, {"resource_id": "B05", "name": "B05"}])
    assert words.vehicle("V09", named) == "Accessible van"
    assert words.vehicle("B05", named) == "Bus 05"  # a name that is only its id says nothing more
    assert words.vehicle("XYZ") == "XYZ" and words.vehicle("") == ""


# c. kinds of booking
def test_a_kind_of_booking_reads_in_words():
    assert words.kind("GF shift") == "Group facilitator shift" and words.kind("MOD") == "Manager on duty"
    assert words.kind("offering") == "Bookable offering" and words.kind("on call") == "On call"
    assert words.kind("flex") == "Flex instructor" and words.kind("vehicle") == "Vehicle booking"
    assert words.kind("day group") == "Day group" and words.kind("individual lesson") == "Individual lesson"
    assert words.kind("") == ""


# d. titles
def test_a_title_says_its_program_vehicle_and_kind_in_words_and_never_touches_initials():
    assert words.title({"title": "AR - Morning Group", "program_code": "AR"}) == "Archery · Morning Group"
    assert words.title(pd.Series({"title": "AR - Morning Group", "program_code": "AR"})) == "Archery · Morning Group"
    assert words.title({"title": "SOAR · J.S.", "program_code": "SKI"}) == "SOAR · J.S."  # a ski sheet lesson
    assert words.title({"title": "PB - Q.M.", "program_code": "PB"}) == "Pickleball · Q.M."
    assert words.title({"title": "B05- Sample School pickup", "event_type": "vehicle"}) == (
        "Bus 05 · Sample School pickup")
    # A trip whose words lead with the program it carries says that program too (the Calendar's cards, Wave 17).
    assert words.title({"title": "B05- SH Winter Session 1 transport", "event_type": "vehicle"}) == (
        "Bus 05 · Sled Hockey · Winter Session 1 transport")
    assert words.title({"title": "V12- PB Q.M. ride", "event_type": "vehicle"}) == "Van 12 · Pickleball · Q.M. ride"
    assert words.title({"title": "B05- AR", "event_type": "vehicle"}) == "Bus 05 · Archery"
    assert words.title({"title": "B05- SOAR J.S. pickup", "event_type": "vehicle"}) == "Bus 05 · SOAR J.S. pickup"
    assert words.title({"title": "GF - Sample Retreat", "event_type": "GF shift"}) == (
        "Group facilitator shift · Sample Retreat")
    assert words.title({"title": "MOD: Dakota", "event_type": "MOD"}) == "Manager on duty · Dakota"
    # A code Roundup doesn't know is dropped, as the TV boards drop it (words.no_code; Wave 22): "Winter Club".
    assert words.title({"title": "PC ALL - Winter Club", "event_type": "camp"}) == "Winter Club"
    # The words some titles lead with read in words too (cp3a #26, #39, #56), in Wave 22's words for a closure and a
    # department's tag.
    assert words.title({"title": "Comp team - Sample Gate Training", "event_type": "training"}) == (
        "Competition team · Sample Gate Training")
    assert words.title({"title": "CLOSED - MPR2: floor refinishing", "event_type": "closure"}) == (
        "MPR2 · Closed: floor refinishing")
    assert words.title({"title": "Unavailable: MPR2, MPR3", "event_type": "closure"}) == "Closed: MPR2, MPR3"
    assert words.title({"title": "REC SUPPORT", "event_type": "staff shift"}) == "Recreation · Support"
    assert words.title({"title": "V03- Comp team to race series", "event_type": "vehicle"}) == (
        "Van 03 · Comp team to race series")
    # Only a title that starts with its own code (or such words) changes: anything else stays as NAC wrote it.
    assert words.title({"title": "GF - Sample Retreat", "event_type": "meeting"}) == "GF - Sample Retreat"
    assert words.title({"title": "", "program_code": "AR"}) == ""
    # A sheet booking with no program code of its own, whose title starts with one Roundup knows.
    assert words.title({"title": "EAL · Sample Elementary School", "program_code": ""}) == (
        "Equine Assisted Learning · Sample Elementary School")
    assert words.title({"title": "EAL · S.E.S.", "program_code": "SKI"}) == "EAL · S.E.S."  # another program's own


def test_programs_support_levels_and_roles_read_in_words():
    assert words.program("AR") == "Archery" and words.program("NS/SSH") == "Nordic Skiing and Snowshoeing"
    assert words.program("ZZ") == ""
    assert words.support("I") == "Level I · mostly independent" and words.support("Z") == "Z"
    assert words.role("group facilitator") == "Group facilitator" and words.role("instructor") == "Instructor"


def test_words_is_pure_and_imports_readiness_only_inside_its_functions():
    """No Streamlit at the top of words.py, and readiness only inside functions (readiness may import words)."""
    tree = ast.parse((ROOT / "roundup" / "words.py").read_text(encoding="utf-8"))
    top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    names = {a.name for n in top for a in n.names} | {n.module or "" for n in top if isinstance(n, ast.ImportFrom)}
    assert not any("streamlit" in n for n in names) and "readiness" not in names
    assert not any(n.module and n.module.startswith("roundup.views") for n in top if isinstance(n, ast.ImportFrom))


# i. Recreation, never Rec
def test_the_recreation_calendar_is_recreation_never_rec():
    assert C.CALENDARS["rec"]["label"] == "Recreation" and C.CALENDAR_FAMILIES["rec"]["label"] == "Recreation"
    assert calendars.label("rec") == "Recreation" and calendars.tag("rec") == "Recreation"
    assert all(c["label"] != "Rec" and c.get("tag") != "Rec" for c in C.CALENDARS.values())


def test_my_calendars_lists_recreation(monkeypatch):
    from streamlit.testing.v1 import AppTest

    from .test_pages import RUNNER
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "calendar")
    at = AppTest.from_file(RUNNER, default_timeout=180)
    at.session_state["view_role"] = "Leadership"
    at.session_state["cal_side"] = True
    at.run()
    assert errors(at) == []
    labels = [c.label for c in at.checkbox]
    assert any(label.startswith("Recreation (") for label in labels), labels
    assert not any(label.startswith("Rec (") for label in labels)


# ---------------------------------------------------------------------------
# Names everywhere, Home and Details included (owner, Dec 23, 2026; replaces Wave 13's default #30)
# ---------------------------------------------------------------------------
def _rec(**kw) -> dict:
    from .conftest import ev
    row = ev(**kw)
    return {**row, "s": pd.Timestamp(row["start"]), "e": pd.Timestamp(row["end"]),
            "start": pd.Timestamp(row["start"]), "end": pd.Timestamp(row["end"])}


# L1 a. An offsite ski lesson's place names its resort
def test_an_offsite_ski_lesson_reads_offsite_at_the_resorts_name():
    from roundup import readiness
    dv, cy = C.SKI_RESORTS["DV"], C.SKI_RESORTS["CY"]
    assert readiness.place({"notes": f"Lesson Time: 9:00 AM\nAt {dv}", "location": "Lodge"}) == f"Offsite · {dv}"
    assert readiness.place({"notes": f"At {cy}", "location": ""}) == f"Offsite · {cy}"
    assert "DV" not in readiness.place({"notes": f"At {dv}"})
    assert readiness.place({"notes": "", "location": "The Ranch"}) == "The Ranch"  # onsite: its place as written


# L1 b. A booking's kind in words
def test_a_bookings_kind_reads_in_words():
    from roundup import ui
    for kind in ("GF shift", "MOD", "offering", "on call", "flex", "individual lesson", "day group"):
        assert ui.type_label({"event_type": kind}) == words.kind(kind)
    assert ui.type_label({"event_type": "GF shift"}) == "Group facilitator shift"
    assert ui.type_label({"event_type": "MOD"}) == "Manager on duty"


# L1 c. A rule's or a pool's programs in full, never the code in brackets
def test_programs_read_in_full_without_their_codes():
    from roundup import ui
    assert ui.program_words(["CY", "MTB"]) == "Cycling and Mountain Biking"
    assert ui.program_words(["AR"]) == "Archery" and "(AR)" not in ui.program_words(["AR", "CY"])
    assert ui.program_words(["*"]) == "Every program"
    assert ui.program_words(["XYZ"]) == "XYZ" and ui.program_words([]) == ""


# L1 d. Details' heading names the program in words
def test_details_heading_names_the_program_in_words(monkeypatch, sample_snapshot):
    import re

    from streamlit.testing.v1 import AppTest

    from roundup import readiness, rules, ui

    from .test_pages import RUNNER
    found = rules.active(sample_snapshot.events)
    ev = next(e for e in found.sort_values(["start", "title"]).to_dict("records")
              if str(e["title"]).startswith(f"{e['program_code']} - ") and e["program_code"] in C.PROGRAMS)
    named = readiness.named_title(ev)
    assert named != ev["title"] and named.startswith(C.PROGRAMS[ev["program_code"]]["name"])
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "home")
    at = AppTest.from_file(RUNNER, default_timeout=180)
    at.session_state["view_role"] = "Program manager"
    at.session_state["_rb_dialog"] = {"ids": [ev["event_id"]], "page": "home", "heading": ""}
    at.query_params["day"] = pd.Timestamp(ev["start"]).date().isoformat()
    at.session_state[ui.RUNS_KEY] = 1
    at.run()
    assert errors(at) == []
    [box] = at.get("dialog")
    heads = [re.sub(r"<[^>]+>", "", h) for m in box.markdown for h in re.findall(r"<h3[^>]*>(.*?)</h3>", m.value)]
    import html as html_mod
    assert html_mod.escape(named) in heads[:1] or named in heads[:1], heads
    assert not any(h.startswith(f"{ev['program_code']} - ") for h in heads), heads


# L1 e. A bar too narrow for words shows its marks, never a code; Home's List names programs and marks a change
def test_a_timeline_bar_never_falls_back_to_a_code():
    from roundup import ui
    lesson = ui._single("rec", _rec(title="AR - Morning Group", start="2026-12-16 09:00", end="2026-12-16 10:00",
                                    event_id="ar"), None)
    inside, after = ui.label_steps(lesson)
    assert "AR" not in {t.split()[0] for t in inside + after if t}
    assert inside[-1] == "Archery" and lesson["short"] == "Archery 9:00"
    van = ui._single("vehicles", _rec(title="B05 - Sample School pickup", code="", event_type="vehicle",
                                      department="Equipment", start="2026-12-16 09:00", end="2026-12-16 10:00",
                                      event_id="van"), None)
    inside, after = ui.label_steps(van)
    assert van["short"] == "Bus 05 9:00" and van["tip_what"] == "Bus 05 · Sample School pickup"
    assert not any(t == "B05" or t.startswith("B05 ") for t in inside + after), inside + after
    # Marks only: a bar too narrow for any words says its status by its marks; never "AR".
    tiny = {**lesson, "tiny": "✓"}
    assert ui.label_steps(tiny)[0][-1] == "✓"


def test_homes_list_names_programs_in_words_and_marks_a_change_first(monkeypatch):
    from types import SimpleNamespace

    from roundup import ui
    shown = []
    rec = _rec(title="AR - Morning Group", start="2026-12-16 09:00", end="2026-12-16 10:00", event_id="ar",
               staff=["indy-talus"])
    monkeypatch.setattr(ui, "day_list_entries", lambda events, day, ctx: [
        {"cal": "rec", "when": "9:00 AM–10:00 AM", "what": "Archery · Morning Group", "status": "confirmed",
         "ids": ["ar"]}])
    monkeypatch.setattr(ui, "todo_now", lambda ctx, day: None)
    monkeypatch.setattr(ui, "card_text", lambda ev, ctx, **kw: readiness_title(ev))
    monkeypatch.setattr(ui, "change_lines", lambda ctx, ev: ["Swapped in today"])
    monkeypatch.setattr(ui.st, "button", lambda label, **kw: shown.append(label))
    ctx = SimpleNamespace(by_id={"ar": rec}, worst=lambda ids: (None, False))
    ui.day_list(pd.DataFrame([rec]), pd.Timestamp("2026-12-16").date(), ctx, "home")
    [label] = shown
    assert label.startswith(f"{ui.CHANGED_LABEL} · ") and "Recreation" in label and "Rec ·" not in label
    assert "AR - " not in label


def readiness_title(ev) -> str:
    from roundup import readiness
    return readiness.named_title(ev)


# Home align test l: Whole center's By program picture says names, never a code
def test_whole_centers_by_program_picture_has_no_codes(monkeypatch):
    import re

    import pyarrow as pa
    from streamlit.testing.v1 import AppTest

    from roundup import ui

    from .test_pages import RUNNER
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", "home")
    at = AppTest.from_file(RUNNER, default_timeout=180)
    at.session_state["view_role"] = "Leadership"
    at.query_params["day"] = "2026-12-16"
    at.session_state[ui.RUNS_KEY] = 1
    at.run()
    assert errors(at) == []
    found: list[str] = []
    for chart in at.main.get("vega_lite_chart"):
        for dataset in chart.proto.datasets:
            table = pa.ipc.open_stream(dataset.data.data).read_all()
            for name in table.column_names:
                found += [str(v) for v in table.column(name).to_pylist() if isinstance(v, str)]
    assert found, "Whole center opens on its By program picture"
    for text in found:
        for part in text.split("|"):
            assert not re.search(r"\b(Rec|AR|B05)\b", part), part
