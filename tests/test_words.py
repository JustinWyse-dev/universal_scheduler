"""Words on screen. Nothing a person reads says "demo" (Roundup is a real tool), and About the data and Prepare
files speak plainly: no setting names, files, folders or commands for a staff member or volunteer (the
administrator's words sit in one collapsed box, for the roles that plan and an admin), and no pretend clock.

- The "demo" check reads the code: every string in app.py and roundup/ that isn't a docstring, f-strings'
  words included. Identifiers and comments aren't strings, and a setting's or a key's name such as
  ROUNDUP_DEMO_RESET_CODE or demo_reset passes ("_" is a word character, so r"\\bdemo\\b" never matches inside
  one). The only strings allowed the word are the two word lists that match two spellings of a group's name,
  which are never shown.
- The pages run through Streamlit's AppTest on the invented sample, with data/raw/ pointed at an empty folder.

prepare-files-real and colors-logo-mark-out add to this file.
"""
from __future__ import annotations

import ast
import html
import re
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

from roundup import config as C
from roundup import sampleshift
from roundup.views import health

from .test_pages import errors, run_page

DEMO = re.compile(r"\bdemo\b", re.IGNORECASE)
# Word lists for matching two spellings of a group's name ("Sample Demo League" and "Demo League"): never shown.
WORD_LISTS = {"roundup/rules.py": "_STOPWORDS", "roundup/groupsplan.py": "_STOP"}
# The administrator's words: setting names, files, folders and commands.
SETTING_WORDS = ("config.py", "refresh-data", "Claude Code", "OUTLOOK_CALENDARS", "SKI_CALENDAR_SHARED",
                 "SKI_HALF_DAYS", "SEASONS", "SUPPORT_RATIO", "LOCATIONS", "ROOM_MAILBOXES", "_DEPARTMENTS",
                 "_KEYWORDS", "MANUAL_SOURCES", "rules_catalog", "staff_overrides", "outlook.py", "ARCHITECTURE",
                 "README", "nac.skiboard", "nac_logo", "assets/", "data/raw", "roundup/")
FOLDER_WORDS = ("Folder", "data/sample", "roundup-sample", "temp folder")


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")


# ---------------------------------------------------------------------------
# "demo": never in a string a person could read
# ---------------------------------------------------------------------------
def _strings(path: Path, rel: str = "") -> list[tuple[int, str]]:
    """(line, text) for every string in a module that isn't a docstring: each constant and each f-string's own
    words, less WORD_LISTS' list in that module."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                skip.add(id(first.value))
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and rel in WORD_LISTS:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and t.id == WORD_LISTS[rel] for t in targets):
                skip |= {id(n) for n in ast.walk(node.value)}
    return [(n.lineno, n.value) for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in skip]


def _toml_strings(value) -> list[str]:
    """Every string a TOML file holds (its comments are not read): the rules catalog's names and descriptions
    are on screen."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for k, v in value.items() for s in [k, *_toml_strings(v)]]
    if isinstance(value, list):
        return [s for v in value for s in _toml_strings(v)]
    return []


def test_no_string_a_person_could_read_says_demo():
    files = [C.ROOT / "app.py", *sorted((C.ROOT / "roundup").rglob("*.py"))]
    hits = []
    for path in files:
        rel = path.relative_to(C.ROOT).as_posix()
        hits += [f"{rel}:{line}: {text[:80]!r}" for line, text in _strings(path, rel) if DEMO.search(text)]
    for path in sorted((C.ROOT / "roundup").rglob("*.toml")):
        texts = _toml_strings(tomllib.loads(path.read_text(encoding="utf-8")))
        hits += [f"{path.relative_to(C.ROOT).as_posix()}: {t[:80]!r}" for t in texts if DEMO.search(t)]
    assert hits == []
    # The word lists still hold the word: they are the only exception, and only for what they are.
    for rel, name in WORD_LISTS.items():
        assert any(text == "demo" for _, text in _strings(C.ROOT / rel)), f"{rel}: {name}"


def test_the_demo_check_reads_f_strings_and_skips_docstrings_and_names(tmp_path):
    """The check itself: it finds the word in a label and inside an f-string, never in a docstring, a comment,
    a key or a setting's name."""
    module = tmp_path / "words.py"
    module.write_text(
        '"""A docstring may say demo."""\n'
        "# so may a comment: demo\n"
        "KEY, SECRET = 'demo_reset', 'ROUNDUP_DEMO_RESET_CODE'\n"
        "def f(n):\n"
        '    """And this one: demo."""\n'
        "    return 'Start the Demo over', f'{n} people in the demo'\n", encoding="utf-8")
    assert [text for _, text in _strings(module) if DEMO.search(text)] == ["Start the Demo over", " people in the demo"]
    # A TOML file (the rules catalog): every name and description, never a comment.
    catalog = tomllib.loads('# the demo rule\n[[rule]]\nid = "demo_reset"\nname = "Demo hours"\n'
                            'notes = ["Seen in the demo"]\n')
    assert [text for text in _toml_strings(catalog) if DEMO.search(text)] == ["Demo hours", "Seen in the demo"]


# ---------------------------------------------------------------------------
# Prepare files: no pretend clock
# ---------------------------------------------------------------------------
def _plain(text: str) -> str:
    """What a reader sees of markdown with HTML: no tags, no bold marks, no markdown escapes, plain spaces."""
    text = re.sub(r"<[^>]+>", "", text).replace("**", "")
    return html.unescape(re.sub(r"\\([\\`*_{}\[\]()#+\-.!$])", r"\1", text)).replace("\u00a0", " ")


def _texts(block, leave_out: tuple = ()) -> str:
    """Every word a reader sees in a block (the page's main part, or one box in it): text, captions, notes, the
    labels of boxes, tiles and buttons, and each tile's help. `leave_out`: boxes whose insides aren't counted."""
    out = {id(e) for box in leave_out for kind in ("markdown", "caption") for e in getattr(box, kind)}
    parts = [e.value for kind in ("markdown", "caption", "info", "warning", "success", "error")
             for e in getattr(block, kind) if id(e) not in out]
    parts += [e.label for e in block.expander] + [b.label for b in block.button] + [t.label for t in block.toggle]
    parts += [f"{m.label} {m.proto.help}" for m in block.metric]
    return _plain(" ".join(parts))


def test_prepare_files_has_no_pretend_clock(monkeypatch):
    """A file is refused for old data only when its data is old (tests/test_exports.py): there is no toggle that
    pretends a day has passed."""
    at = run_page(monkeypatch, "prepare", "Program manager")
    assert errors(at) == []
    assert "prep_pretend" not in {t.key for t in at.toggle}
    assert not re.search(r"pretend|a day has passed", _texts(at.main), re.IGNORECASE)


# ---------------------------------------------------------------------------
# Prepare files: each role's own files first, previews and refusals in words; Vehicles & rooms in words
# ---------------------------------------------------------------------------
OWN_TABS = {"Program manager": ["Volunteer occurrences", "GoMeddo schedule", "Change requests", "Files made"],
            "Volunteer team": ["Volunteer occurrences", "Files made"],
            "Leadership": ["Files made"]}


@pytest.mark.parametrize("role", OWN_TABS)
def test_prepare_files_shows_each_role_its_own_files_first(monkeypatch, role):
    """The files a role makes are its tabs, then Files made. The rest are named under one closed box that says
    who makes each, with nothing to fill in (a role makes none of them there)."""
    at = run_page(monkeypatch, "prepare", role)
    assert errors(at) == []
    assert [t.label for t in at.main.tabs] == OWN_TABS[role]
    assert not DEMO.search(_texts(at.main))
    boxes = [e for e in at.main.expander if e.label == "Files other teams make"]
    others = [t for t in ("Volunteer occurrences", "GoMeddo schedule", "Change requests") if t not in OWN_TABS[role]]
    if not others:
        assert boxes == []
        return
    [box] = boxes
    assert box.proto.expanded is False
    words = _texts(box)
    assert all(f"{t}:" in words for t in others)
    assert "GoMeddo schedule: open lesson blocks for GoMeddo" in words and "Made by program managers." in words
    if "Volunteer occurrences" in others:
        assert "Made by program managers and the volunteer team." in words
    for kind in ("button", "selectbox", "multiselect", "date_input", "time_input", "text_input", "number_input",
                 "toggle", "tabs"):
        assert len(getattr(box, kind)) == 0, kind


def test_the_gomeddo_resource_starts_empty_and_the_file_waits_for_one(monkeypatch):
    """No lodge room is paired with Equestrian before anyone picks: Make waits until a resource is picked."""
    at = run_page(monkeypatch, "prepare", "Program manager")
    res = at.selectbox(key="gm_res")
    assert res.value is None and res.proto.placeholder == "Pick a resource"
    assert at.button(key="gm-Set up a season-make").disabled
    assert "Pick a resource first." in _texts(at.main)
    arena = _gomeddo_resources().query("type in @C.GOMEDDO_EQ_RESOURCE_TYPES")["id"].iloc[0]
    res.set_value(arena).run()
    assert errors(at) == []
    assert at.selectbox(key="gm_res").value == arena and "Pick a resource first." not in _texts(at.main)


def _gomeddo_resources():
    """The sample's GoMeddo resources, as the GoMeddo tab lists them."""
    from roundup import data
    from roundup.exports import gomeddo
    from roundup.salesforce import settings as sf
    snap = data.load_snapshot("sample")
    reader, _ = sf.get_reader("sample", snap.folder, snap.refreshed_at)
    return gomeddo.resources(reader.gomeddo_resources())


def test_previews_name_their_columns_in_words(monkeypatch):
    """A preview's column names are words, never Salesforce's API names (the file keeps those:
    tests/test_exports.py)."""
    at = run_page(monkeypatch, "prepare", "Program manager")
    assert errors(at) == []
    previews = [d.value for d in at.main.dataframe]
    assert previews and [c for df in previews for c in df.columns if "__c" in str(c)] == []
    [asks] = [df for df in previews if "What it changes" in df.columns]
    assert {"Type", "Field", "Current value", "New value", "Why"} <= set(asks.columns)
    assert "__c" not in " ".join(map(str, asks["Field"]))
    text = _texts(at.main)
    assert "Column names are in words here" in text
    assert "Instructor: none → A.P." in text  # an empty current value reads "none", never a dash
    assert "Roundup_Change_Request__c" not in text and "__c" not in text


def test_a_file_refused_for_old_data_says_whom_to_ask_never_a_command():
    """The refusal a person reads (tests/test_exports.py makes one): ask the Roundup administrator. The command
    and the sheet import that refresh it are the administrator's words."""
    from datetime import datetime

    from roundup.exports import common
    found = common.stale_problems({"Equestrian session sheet": "2026-12-01T08:00", "HandsOn Connect occurrences": ""},
                                  datetime(2026, 12, 9, 12, 0), 24)
    assert len(found) == 2
    for p in found:
        assert p.message.endswith("Ask the Roundup administrator to refresh it, then check again.")
        assert [w for w in (*SETTING_WORDS, "/refresh", "import the sheet", "build again") if w in p.message] == []


def test_vehicles_and_rooms_lists_each_one_by_name_with_no_id_column_and_no_source(monkeypatch):
    """Every vehicle and room Roundup knows about: its name (with the code bookings use where the name isn't it),
    what it is and where. No ID column repeating the name, and no "From: events"."""
    at = run_page(monkeypatch, "resources", "Lodge & operations")
    assert errors(at) == []
    [known] = [d.value for d in at.main.dataframe if "Location" in d.value.columns]
    assert list(known.columns) == ["Name", "Type", "Location"]
    assert {"Board Room", "Lodge Room 101", "Bus 05 (B05)", "Van 12 (V12)", "Adaptive bike fleet"} <= set(known["Name"])
    assert not [n for n in known["Name"] if "BIKE-" in n or "HORSE-" in n]  # Roundup's own stand-ins: no code
    assert {"Vehicle", "Lodge room", "Bike fleet"} <= set(known["Type"]) and "Vehicles" not in set(known["Type"])


# ---------------------------------------------------------------------------
# About the data: plain words for everyone, the administrator's in one box for the roles that plan
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("role", ["Staff member", "Volunteer"])
def test_about_the_data_shows_a_staff_member_or_volunteer_only_plain_words(monkeypatch, role):
    at = run_page(monkeypatch, "health", role)
    assert errors(at) == []
    text = _texts(at.main)
    assert [w for w in SETTING_WORDS + FOLDER_WORDS if w in text] == []
    assert health.ADMIN not in [e.label for e in at.main.expander]
    # What those lines said, in plain words.
    assert "ask the Roundup administrator to add the pattern" in text  # the sample has unparsed events
    assert "Ski & Snowboard calendar isn't connected to Roundup yet" in text
    assert "its shifts show once the volunteer team's export is loaded" in text


def test_about_the_data_names_settings_and_files_only_in_the_administrators_box():
    """The lines the sample never shows (an event with no department, a room Roundup doesn't know, real data's
    note, a message from loading) are plain too: in health.py only _for_admin names a setting, a file, a folder or
    a command, and no label says "config"."""
    path = C.ROOT / "roundup" / "views" / "health.py"
    [box] = [n for n in ast.parse(path.read_text(encoding="utf-8")).body
             if isinstance(n, ast.FunctionDef) and n.name == "_for_admin"]
    inside = {(n.lineno, n.value) for n in ast.walk(box) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    outside = [(line, text) for line, text in _strings(path) if (line, text) not in inside]
    assert [(line, text) for line, text in outside
            if any(w in text for w in SETTING_WORDS) or re.search(r"\bconfig\b", text)] == []
    assert any("refresh-data" in text for _, text in inside)


@pytest.mark.parametrize("role", ["Program manager", "Leadership"])
def test_about_the_data_keeps_the_administrators_words_in_one_closed_box(monkeypatch, role):
    at = run_page(monkeypatch, "health", role)
    assert errors(at) == []
    [box] = [e for e in at.main.expander if e.label == health.ADMIN]
    assert box.proto.expanded is False
    inside = _texts(box)
    for words in ("roundup/config.py", "SEASONS", "SKI_HALF_DAYS", "SUPPORT_RATIO", "OUTLOOK_CALENDARS",
                  "SUBJECT_DEPARTMENT_KEYWORDS", "LOCATIONS", "data/raw/manual/", "MANUAL_SOURCES", "/refresh-data",
                  "docs/ARCHITECTURE.md", "roundup/sources/outlook.py", "staff_overrides.csv",
                  "roundup/rules_catalog.toml", "README"):
        assert words in inside, words
    outside = _texts(at.main, leave_out=(box,)).replace(health.ADMIN, "")
    assert [w for w in SETTING_WORDS if w in outside] == []
    # The folder stays beside the mode for the roles that plan: the sample's own, in words.
    [line] = [m.value for m in at.main.markdown if "**Folder:**" in m.value]
    assert _plain(line).endswith("Folder: data/sample")


def test_an_admin_viewing_as_a_staff_member_gets_the_administrators_box():
    """ui.plans_here or an admin (on NAC's Azure copy, viewing as anyone): the box is drawn for them only."""
    def ctx(role, admin=False):
        return SimpleNamespace(view=SimpleNamespace(role=role, admin=admin))
    assert health._admin_words(ctx("Staff member", admin=True)) and health._admin_words(ctx("Volunteer", admin=True))
    assert not health._admin_words(ctx("Staff member")) and not health._admin_words(ctx("Volunteer"))
    assert all(health._admin_words(ctx(r)) for r in ("Leadership", "Program manager", "Volunteer team",
                                                      "Lodge & operations", "Group reservations"))


def test_the_sample_moved_to_follow_today_reads_as_data_sample_never_a_temp_folder(tmp_path):
    moved = tmp_path / sampleshift.COPIES / "a1b2c3-w2"
    out = health.folder_html(SimpleNamespace(mode="sample", folder=moved))
    assert _plain(out) == "data/sample, its two weeks repeated to follow today"
    assert "roundup-sample" not in out and "a1b2c3" not in out and "temp" not in out
    # The sample on its own dates, and real data in the repository's folder, read as those folders.
    assert _plain(health.folder_html(SimpleNamespace(mode="sample", folder=C.SAMPLE_DIR))) == "data/sample"
    assert _plain(health.folder_html(SimpleNamespace(mode="real", folder=C.ROOT / "data" / "raw"))) == "data/raw"


def test_setting_names_and_files_wrap_only_after_a_slash_or_an_underscore():
    """A name moves to the next line whole (an inline block, 1em short of the line at most, so the "." after it
    still fits); only one wider than that, on a phone with large text, wraps where its parts meet, never inside a
    word."""
    code = health.CODE
    assert "display:inline-block" in code and "max-width:calc(100% - 1em)" in code
    assert health.code_html("SUBJECT_DEPARTMENT_KEYWORDS") == \
        f"{code}SUBJECT\\_<wbr>DEPARTMENT\\_<wbr>KEYWORDS</code>"
    assert health.code_html("data/raw/manual/") == f"{code}data/<wbr>raw/<wbr>manual/</code>"
    assert health.code_html("roundup/rules_catalog.toml") == f"{code}roundup/<wbr>rules\\_<wbr>catalog.toml</code>"
    assert health.code_html("/refresh-data") == f"{code}/refresh-data</code>"  # nothing before its "/"
    assert health.code_html("nac.skiboard@") == f"{code}nac.skiboard@</code>"
