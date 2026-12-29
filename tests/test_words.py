"""Words on screen. Nothing a person reads says "demo" (Roundup is a real tool), and About the data and Prepare
files speak plainly: no setting names, files, folders or commands for a staff member or volunteer (the
administrator's words sit in one collapsed box, for the roles that plan and an admin), and no pretend clock.

- The "demo" check reads the code: every string in app.py and roundup/ that isn't a docstring, f-strings'
  words included. Identifiers and comments aren't strings, and a setting's or a key's name such as
  ROUNDUP_DEMO_RESET_CODE or demo_reset passes ("_" is a word character, so r"\\bdemo\\b" never matches inside
  one). The only strings allowed the word are the two word lists that match two spellings of a group's name,
  which are never shown.
- The pages run through Streamlit's AppTest on the invented sample, with data/raw/ pointed at an empty folder.
- No codes and no setting names on any page, for any role (the end of this file): every word a page shows or
  reads aloud (text, captions, labels, hover text, options, tables) is scanned, less the administrator's box on
  About the data and the bookings' own words (a title such as "PB - Winter Session 1" is how NAC names it, and a
  rule's source document "EQ manual" is too).

prepare-files-real and colors-logo-mark-out add to this file.
"""
from __future__ import annotations

import ast
import html
import re
import tomllib
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

import pytest

from roundup import config as C
from roundup import catalog, data, sampleshift, ui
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
    tests/test_exports.py). Each preview is a table whose words wrap (ui.table_html), its columns in <th>. A program
    manager of every program, so the seed's change requests show whichever programs they are in."""
    from .test_change_requests_flow import _every
    at = _every(monkeypatch)
    assert errors(at) == []
    previews = [m.value for m in at.main.markdown if "aria-label=\"Preview of " in m.value]
    heads = [re.findall(r"<th scope='col'>(.*?)</th>", p) for p in previews]
    assert heads and [h for hs in heads for h in hs if "__c" in h] == []
    [asks] = [p for p in previews if "Preview of Change requests" in p]
    assert {"Type", "Field", "Current value", "New value", "Why"} <= set(re.findall(r"<th scope='col'>(.*?)</th>", asks))
    assert "__c" not in asks
    text = _texts(at.main)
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


def test_vehicles_and_rooms_shows_a_closure_as_closed_never_as_a_booking(monkeypatch):
    """Closed is closed: the sample's MPR2 closure (Thu Dec 10) and the school district's day MPR2 and MPR3 are
    unavailable (Wed Dec 16) are "Closed" bars, never one side of a double-booking and never counted as bookings;
    the Archery lesson booked in MPR2 that Thursday says it is in a closed room."""
    from datetime import date

    from roundup.views import resources
    at = run_page(monkeypatch, "resources", "Lodge & operations")
    [dates] = [d for d in at.main.date_input if d.label == "Dates"]
    dates.set_value((date(2026, 12, 10), date(2026, 12, 16))).run()
    assert errors(at) == []
    [table] = [d.value for d in at.main.dataframe if "Booking" in d.value.columns]
    shut = table[table["Booking"] == resources.CLOSED]
    assert sorted(shut["Event"]) == ["CLOSED - MPR2: floor refinishing", "Unavailable: MPR2, MPR3",
                                     "Unavailable: MPR2, MPR3"]  # one bar for each room the school's row closes
    assert list(table.loc[table["Event"] == "AR - R.R.", "Booking"]) == [resources.IN_CLOSED]
    [said] = [c.value for c in at.main.caption if " from " in c.value and "booking" in c.value]
    assert said.startswith(f"{len(table) - len(shut)} booking")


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


def test_about_the_data_says_to_confirm_in_words_never_the_catalogs_marker(monkeypatch):
    """The catalog marks a rule, an allowed overlap or a shared pool TO CONFIRM until NAC signs off; About the data
    says "To confirm" (as Conflicts does), and a source not named yet "not confirmed yet"."""
    at = run_page(monkeypatch, "health", "Program manager")
    assert errors(at) == []
    words = page_words(at)  # the administrator's box (setting names, the config's own marker) left out
    assert not [w for w in words if "TO CONFIRM" in w]
    assert "Status: ⚠︎ To confirm" in words and "Status: ✔︎ Confirmed" in words
    assert "Source: NAC staffing rules (which document: not confirmed yet)" in words
    assert health._status_words("TO CONFIRM") == "To confirm" and health._status_words("confirmed") == "Confirmed"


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


# ---------------------------------------------------------------------------
# No codes and no setting names on any page, for any role
# ---------------------------------------------------------------------------
SCAN_PAGES = ("home", "find", "calendar", "programs", "needs", "callout", "my", "my-availability", "team", "assign",
              "prepare", "availability", "sales", "conflicts", "staff", "resources", "health")
SCAN_ROLES = tuple(r for r in C.VIEW_ROLES if r != C.DISPLAY_ROLE)  # the TV board has tests/test_tv.py
# Roundup's own codes: programs (and their other spellings), departments' tags and ski resorts; and a code it doesn't
# know that leads the sample's titles ("PC ALL - Winter Club", dropped by words.no_code since Wave 22).
CODES = sorted({*C.PROGRAMS, *C.PROGRAM_CODE_ALIASES, *C.SKI_RESORTS, "PC ALL",
                *(d["tag"] for d in C.DEPARTMENTS.values() if d["tag"].isalpha())}, key=len, reverse=True)
CODE = re.compile(r"(?<![\w-])(" + "|".join(CODES) + r")(?![\w-])")
# A setting's or a table's name (DATA_MODE, rule_settings), a module, a file or a folder.
SETTING = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b|\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b"
                     r"|\b[\w.-]+\.(?:py|toml|csv|json|xlsx|db)\b|\broundup\.[a-z_]+|\bconfig\b"
                     r"|data/raw|data/sample|data_private|assets/|\.streamlit")
# A code beside its program's name says what it is: the Calendar's "SS · Snowshoeing" ("Snowshoeing (SS)" too, though
# ui.program_words no longer writes it). So does one shown as an example of what to type into Find. The ski audit's labels
# (AUD-01 to AUD-12, SKI-PREF-01 to 03) are names of their own and never match CODE (unless the owner says no).
NAMED = [form.format(code=code, name=p["name"]) for code, p in C.PROGRAMS.items()
         for form in ("{name} ({code})", "{code} · {name}")]
EXAMPLE = re.compile(r'code such as "[A-Z]{2,4}"')
# Codes Roundup still writes on a page, each to be fixed with ui.program_words or roundup/words.py: (page, words beside
# the code). The scan fails on an entry no page needs any more, so each comes off this list with its fix.
# - (page, PLACEHOLDER): a picker on that page still shows Streamlit's own "Choose options" or "Choose an option"
#   (Dec 26, 2026: Prepare files' Blackout days), for each page's own package to give words of its own. Conflicts'
#   Rules picker says its own words since Wave 16, the Calendar's pickers and cards (its event list too) since Wave 17,
#   and Staff & hours' Program and Role and My availability's dates since Wave 18.
PLACEHOLDER = "Choose options"
NOT_YET: set[tuple[str, str]] = {("prepare", PLACEHOLDER)}
# Streamlit's own words in an empty picker ("Choose options", "Choose an option"): a picker says what it picks.
STREAMLIT_PLACEHOLDERS = ("Choose options", "Choose an option", "Choose or add options", "Choose or add an option")
# The roles that plan read where the data's folder is, beside its mode on About the data (health._admin_words); a
# staff member or volunteer never does, so for them the scan finds it.
FOR_PLANNERS = {("health", "Folder: ")}
# Words of a proto that are on screen or read aloud (never an id, a key, an icon's name, an address or a script).
SHOWN_FIELDS = {"body", "label", "help", "placeholder", "options", "content", "value", "caption", "delta"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class _Words(HTMLParser):
    """The text of an HTML snippet (a space where a tag was, so two cells never run together), and what it reads
    aloud or shows on hover (title, aria-label, alt); never what is hidden from both (an icon drawn from its name,
    icons.icon: aria-hidden), nor a style or a script."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text: list[str] = []
        self.said: list[str] = []
        self._hidden = 0  # tags open inside a hidden one

    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            return
        if self._hidden or tag in ("style", "script") or dict(attrs).get("aria-hidden") == "true":
            self._hidden += 1
            return
        self.said += [v for k, v in attrs if k in ("title", "aria-label", "alt") and v]

    def handle_endtag(self, tag):
        if tag not in VOID and self._hidden:
            self._hidden -= 1

    def handle_data(self, text):
        if not self._hidden:
            self.text.append(text)


def _shown_words(text: str) -> list[str]:
    """What a reader gets of one string of a page: markdown with HTML in it as one text, then its hover and spoken
    words; no icon names (":material/person_off:", or an icon's own HTML), no word joiners."""
    text = re.sub(r":material/[a-z_]+:", " ", text.replace("<wbr>", ""))
    words = _Words()
    words.feed(text)
    words.close()
    out = [re.sub(r"\\([\\`*_{}\[\]()#+\-.!$])", r"\1", t).replace("**", "") for t in (" ".join(words.text),
                                                                                       *words.said)]
    return [" ".join(t.replace("\u00a0", " ").replace("\u2060", "").replace("\u200b", "").split()) for t in out
            if t.strip()]


def _proto_words(msg, out: list[str]) -> None:
    for field, value in msg.ListFields():
        many = getattr(field, "is_repeated", None)
        many = field.label == field.LABEL_REPEATED if many is None else many
        values = list(value) if many else [value]
        if field.type == field.TYPE_MESSAGE:
            for v in values:
                _proto_words(v, out)
        elif field.type == field.TYPE_STRING and field.name in SHOWN_FIELDS:
            out += [v for v in values if v]


def page_words(at) -> list[str]:
    """Every piece of text the page shows or reads aloud: each element's words, hover text and options, each
    table's columns and cells ("Programs: AR, CY"). Leaves out the administrator's box on About the data (setting
    names are its point) and custom components (they draw their own words: the calendar, the boards' clicks)."""
    out: list[str] = []

    def walk(node) -> None:
        kind = type(node).__name__
        if kind == "Expander" and node.label == health.ADMIN:
            return
        if kind == "Dataframe":
            frame = node.value
            out.extend(f"{col}: {cell}" for row in frame.astype(str).to_dict("records") for col, cell in row.items())
            out.extend(str(c) for c in frame.columns)
        elif kind not in ("UnknownElement",) and hasattr(getattr(node, "proto", None), "ListFields"):
            found: list[str] = []
            _proto_words(node.proto, found)
            out.extend(w for text in found for w in _shown_words(text))
        for child in getattr(node, "children", {}).values():
            walk(child)

    walk(at._tree)
    return out


@pytest.fixture(scope="module")
def data_words() -> list[str]:
    """The bookings' and people's own words, longest first: titles ("PB - Winter Session 1"), programs, groups,
    places, rooms, vehicles, horses, names, and the seed's duties. A code in one is how NAC wrote it, not Roundup."""
    import json
    old = (C.DATA_MODE, C.SF_MODE)
    C.DATA_MODE, C.SF_MODE = "sample", ""
    try:
        snap = data.load_snapshot()
    finally:
        C.DATA_MODE, C.SF_MODE = old
    ev = snap.events
    words = {str(x) for col in ("title", "program", "group_name", "location") for x in ev[col].dropna()}
    words |= {str(x) for col in ("rooms", "vehicles", "equipment") for xs in ev[col] for x in (xs or [])}
    words |= {str(x) for x in snap.resources["name"]} | {str(x) for x in snap.staff["name"]}
    seed = json.loads((C.SAMPLE_DIR / "store_seed.json").read_text(encoding="utf-8"))
    words |= {str(r.get(k) or "") for table in ("duties", "availability_requests", "horses") for r in seed.get(table, [])
              for k in ("title", "location", "name")}
    # The documents a rule comes from, by NAC's own names for them ("EQ manual (Sept 2025)").
    words |= {r.source for r in catalog.rules().values()} | {a.source for a in catalog.allowed()}
    return sorted((w for w in words if len(w.strip()) >= 2), key=len, reverse=True)


def codes_in(text: str, data_words: list[str] = ()) -> list[str]:
    """The codes a piece of text shows on their own: none beside its program's name, inside a booking's own words
    or as an example to type."""
    for words in (*NAMED, *data_words):
        text = text.replace(words, " ")
    return CODE.findall(EXAMPLE.sub(" ", text))


def settings_in(text: str) -> list[str]:
    return SETTING.findall(text)


def test_the_scan_finds_codes_and_setting_names_and_leaves_names_alone():
    """The scan itself: a code alone or a setting's name is found; a code beside its name, in a booking's own
    title, or one of the ski audit's labels is not."""
    assert codes_in("Adaptive bikes: 8 (CY, MTB)") == ["CY", "MTB"]
    assert codes_in("Programs: AR, OC") == ["AR", "OC"] and codes_in("Rec · REC") == ["REC"]
    assert codes_in("Cycling (CY) and Mountain Biking (MTB)") == []
    assert codes_in(ui.program_words(["CY", "MTB", "SSH"])) == []
    assert codes_in("SS · Snowshoeing") == [] and codes_in('A program code such as "IC" works too.') == []
    assert codes_in("PB - Winter Session 1 · 3:45 PM", ["PB - Winter Session 1"]) == []
    assert codes_in("AUD-01 · Booked in Salesforce, not on the ski sheet; SKI-PREF-02 · Preferred instructor") == []
    assert settings_in("Set ROUNDUP_SHOW_VOLUNTEER_NAMES in roundup/config.py") == [
        "ROUNDUP_SHOW_VOLUNTEER_NAMES", "config.py"]
    assert settings_in("the rule_settings table, data/raw, the config and staff.csv") == [
        "rule_settings", "data/raw", "config", "staff.csv"]
    assert settings_in("Pick a person. Ski & Snowboard, 9:00 AM–5:00 PM (2 of 3 volunteers).") == []
    # What a page's markdown reads: its text, and its hover and spoken words, never its tags or icon names.
    assert _shown_words("<span title='Cycling (CY)'>:material/pedal_bike: <b>CY</b>&nbsp;bikes</span>") == [
        "CY bikes", "Cycling (CY)"]
    assert _shown_words('<span class="rb-ms" aria-hidden="true">check_circle</span> Ready<br>'
                        "<table><tr><td>AR</td><td>OC</td></tr></table>") == ["Ready AR OC"]


def test_program_words_name_each_program_in_full_never_its_code():
    """Names everywhere (owner, Dec 23, 2026): a rule's or a pool's programs in full, never the code beside them."""
    assert ui.program_words(["CY", "MTB"]) == "Cycling and Mountain Biking"
    assert ui.program_words(["PS", "WS", "OC"]) == "Paddle Sports, Water Sports and Outdoor Climbing"
    assert ui.program_words(["SSH"]) == "Snowshoeing" and ui.program_words(["*"]) == "Every program"
    assert ui.program_words(["XYZ"]) == "XYZ" and ui.program_words([]) == ""


def placeholders(at) -> list[str]:
    """The pickers that show Streamlit's own words for an empty choice: a select box or multiselect with nothing
    picked and no placeholder of its own (Streamlit then shows "Choose an option" or "Choose options"), or one whose
    placeholder is those words. Each as its label."""
    out = []
    for kind in ("selectbox", "multiselect"):
        for w in at.get(kind):
            own = str(getattr(w.proto, "placeholder", "") or "").strip()
            empty = w.value is None or (kind == "multiselect" and not list(w.value))
            if own in STREAMLIT_PLACEHOLDERS or (empty and not own and list(w.options)):
                out.append(w.label)
    return out


def test_the_placeholder_check_finds_streamlit_s_own_words(monkeypatch):
    """The "Choose options" check itself, on a page that picks nothing yet: Someone's schedule as a planner starts
    with no person picked, and says so in its own words ("Pick a person"), so it shows no Streamlit placeholder."""
    at = run_page(monkeypatch, "my", "Program manager")
    assert errors(at) == []
    pickers = [w for kind in ("selectbox", "multiselect") for w in at.get(kind)]
    assert any(w.value is None for w in pickers)  # an empty picker is there...
    assert placeholders(at) == []                 # ...with words of its own


def test_no_page_shows_a_code_or_a_setting_name_for_any_role(monkeypatch, data_words):
    """Every page as every role: no program, department or resort code on its own, and no setting's name, file,
    folder or module (the administrator's box on About the data is the one place for those). And no picker shows
    Streamlit's own "Choose options" or "Choose an option" (NOT_YET lists the pages that still do). The same run checks
    the frame's removed words (lead item L10, gone_from_frame): no menu link with a count, no marks key, no "▦"."""
    codes, settings, used, frame = [], [], set(), []
    empty, waiting = [], {k for k in NOT_YET if k[1] == PLACEHOLDER}
    not_yet = {k for k in NOT_YET if k[0] in SCAN_PAGES and k[1] != PLACEHOLDER}
    for role in SCAN_ROLES:
        for page in SCAN_PAGES:
            at = run_page(monkeypatch, page, role)
            assert errors(at) == [], (page, role)
            frame += [f"{page} as {role}: {x}" for x in gone_from_frame(at)]
            for label in placeholders(at):
                if (page, PLACEHOLDER) in waiting:
                    used.add((page, PLACEHOLDER))
                else:
                    empty.append(f"{page} as {role}: {label!r}")
            for text in dict.fromkeys(page_words(at)):
                known = {k for k in not_yet if k[0] == page and k[1] in text}
                found = codes_in(text, data_words)
                if found and known:
                    used |= known
                elif found:
                    codes.append(f"{page} as {role}: {found} in {text[:160]!r}")
                hit = settings_in(text)
                theirs = {k for k in FOR_PLANNERS if ui.role_plans(role) and k[0] == page and k[1] in text}
                if hit and theirs:
                    used |= theirs
                elif hit:
                    settings.append(f"{page} as {role}: {hit} in {text[:160]!r}")
    assert codes == []
    assert settings == []
    assert frame == [], "the frame lost these in Wave 23"
    assert empty == [], "a picker shows Streamlit's own placeholder: give it words of its own"
    assert (not_yet | waiting | FOR_PLANNERS) - used == set(), "fixed: take these off NOT_YET"


# Wave 23 (lead item L10): the words of the parts Home lost are never drawn on Home again, as any role (a pop-over's
# words are Help's, which may explain a mark, and are left out). The other pages' removed words join as their packages
# land ('Shifts to pick up', 'How to read this board', 'Booked in Salesforce' outside the ski Audit).
GONE_FROM_HOME = ("Programs today, worst first", "Show the day as", "Marks:", "Also waiting", "Only Leadership decides",
                  "All of To do")
GONE_FROM_PLANNERS_HOME = ("Who's working",)  # a planner's Home (ui.role_plans); staff read "Working in …"
# Still drawn, (page, words), until the package that owns it lands (none left on Home: the frame took the marks key
# under the day by program off with Wave 23; Help says what each mark means).
GONE_NOT_YET: set[tuple[str, str]] = set()
# The frame's own (Wave 23): the menu's counts, the marks key under a chart and "▦" on a counted bar, on any page.
GONE_FROM_FRAME = ("Marks:", "\u25a6")
MENU_COUNT = re.compile(r"\(\d+\)\s*$")


def gone_from_frame(at) -> list[str]:
    """What the frame took off in Wave 23 that a page still draws: a menu link that carries a count ("Conflicts (3)"),
    the marks key or a "▦", outside a pop-over (Help's words may name a mark)."""
    found = [f"menu link {label!r}" for label in (el.proto.label for el in at.sidebar.get("page_link"))
             if MENU_COUNT.search(label)]
    for text in dict.fromkeys(_words_outside_popovers(at)):
        found += [f"{words!r} in {text[:120]!r}" for words in GONE_FROM_FRAME if words in text]
    return found


def _words_outside_popovers(at) -> list[str]:
    """page_words, leaving out what a pop-over holds (Help's words, the day's date picker)."""
    out: list[str] = []

    def walk(node) -> None:
        if type(node).__name__ == "Popover" or getattr(node, "type", None) == "popover":
            return
        if type(node).__name__ not in ("UnknownElement", "Dataframe") and hasattr(getattr(node, "proto", None),
                                                                                 "ListFields"):
            found: list[str] = []
            _proto_words(node.proto, found)
            out.extend(w for text in found for w in _shown_words(text))
        for child in getattr(node, "children", {}).values():
            walk(child)

    walk(at._tree)
    return out


def test_home_never_draws_the_words_of_the_parts_it_lost(monkeypatch):
    found, used = [], set()
    for role in SCAN_ROLES:
        at = run_page(monkeypatch, "home", role)
        assert errors(at) == [], role
        gone = GONE_FROM_HOME + (GONE_FROM_PLANNERS_HOME if ui.role_plans(role) else ())
        for text in dict.fromkeys(_words_outside_popovers(at)):
            plain = text.replace("\u2019", "'")
            for words in gone:
                if words not in plain:
                    continue
                if ("home", words) in GONE_NOT_YET:
                    used.add(("home", words))
                else:
                    found.append(f"home as {role}: {words!r} in {text[:120]!r}")
    assert found == []
    assert GONE_NOT_YET - used == set(), "gone now: take these off GONE_NOT_YET"


def test_the_gone_words_check_finds_them_outside_pop_overs_only():
    class Node:
        def __init__(self, kind, proto=None, children=()):
            self.type, self.proto, self.children = kind, proto, dict(enumerate(children))

    class Proto:
        def __init__(self, body):
            self.body = body

        def ListFields(self):
            field = type("F", (), {"label": 1, "LABEL_REPEATED": 3, "type": 9, "TYPE_MESSAGE": 11,
                                   "TYPE_STRING": 9, "name": "body", "is_repeated": False})()
            return [(field, self.body)]

    tree = Node("block", children=[Node("markdown", Proto("<p>All of To do (7)</p>")),
                                   Node("popover", children=[Node("markdown", Proto("Marks: \u2715 no instructor"))])])
    words = _words_outside_popovers(type("At", (), {"_tree": tree})())
    assert words == ["All of To do (7)"]


def _cards_seen(monkeypatch) -> list[dict]:
    """Every card the Calendar hands its calendar component in one run, as the component gets them."""
    from roundup.views import calendar_view as cv
    seen: list[dict] = []
    real = cv.calendar

    def spy(*args, **kwargs):
        if str(kwargs.get("key", "")).startswith("fc-"):
            seen.extend(kwargs.get("events") or [])
        return real(*args, **kwargs)

    monkeypatch.setattr(cv, "calendar", spy)
    return seen


def _card_words(card: dict) -> list[str]:
    return _shown_words(str(card.get("title") or "").replace("\n", " "))


def test_ski_lessons_and_both_tv_boards_show_no_code_alone(monkeypatch, data_words):
    """Ski lessons as a staff member and as a program manager, ?board=tv and ?board=ski-tv, on a sample weekday
    with lessons offsite: no program, department or resort code on its own ("Offsite at Deer Valley", "Deer Valley
    1"), and no setting's name. The Calendar's cards (the event list it hands its component) are scanned too."""
    from datetime import datetime

    from .test_pages import _board
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 8, 7, 0))
    found, shown = [], 0
    for page, role, query in (("ski-instructor", "Staff member", {"day": "2026-12-08"}),
                              ("ski-instructor", "Program manager", {"day": "2026-12-08"}),
                              ("home", None, {"board": "tv"}), ("home", None, {"board": "ski-tv"})):
        at = run_page(monkeypatch, page, role, query)
        assert errors(at) == [], (page, role, query)
        texts = list(dict.fromkeys([*page_words(at), *_shown_words(_board(at))]))
        shown += any("Deer Valley" in t for t in texts)
        found += [f"{page} {query} as {role}: {codes_in(t, data_words)} in {t[:160]!r}" for t in texts
                  if codes_in(t, data_words) or settings_in(t)]
    assert found == []
    assert shown == 4  # each of them says the resort by name
    # The Calendar's cards: a week with offsite ski lessons, as Leadership.
    cards = _cards_seen(monkeypatch)
    at = run_page(monkeypatch, "calendar", "Leadership", {"day": "2026-12-08"})
    assert errors(at) == [] and cards
    left = [w for c in cards for w in _card_words(c) if codes_in(w, data_words)]
    assert left == []


# ---------------------------------------------------------------------------
# Who could do it, and what a pick would break: the Assign form's words
# ---------------------------------------------------------------------------
def test_a_possible_twin_asks_the_roundup_administrator_never_names_a_file():
    """rules.check_two_departments: "ask the Roundup administrator to link them", never a file's name."""
    from roundup import rules

    from .conftest import ev, events, person, staff_df
    staff = staff_df(person("robin", name="Robin", department="Equestrian"),
                     person("robin-example", name="Robin Example", department="Recreation"))
    [hit] = rules.check_two_departments(events(ev("HR - Sample Ride", staff=["robin"], department="Equestrian")),
                                        staff)
    assert "ask the Roundup administrator to link them" in hit.recommendation
    assert settings_in(hit.recommendation) == [] and settings_in(hit.message) == []


def test_the_assign_form_s_people_and_its_check_say_no_code_or_setting(monkeypatch, data_words):
    """The Assign form on Who could cover, as Leadership: its Person picker (who could do it, in Who could cover's
    row words; "Show everyone" with why each of the rest isn't listed) and its check of a pick (planning.preview's
    hits, and on a ski sheet lesson the must-rules the pick breaks, views/ski_cover.pick_problems), for a
    Pickleball group and a ski lesson that need an instructor: plain words, no code on its own, no setting's
    name, never "demo"."""
    from datetime import date, datetime

    from roundup import skicover, store
    from roundup.views import assign
    day = date(2026, 12, 16)
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 16, 7, 0))
    monkeypatch.setattr(data, "mountain_today", lambda: day)
    db = store.Store.open("sample")
    snap, violations, attention, plans = ui.load_planned("sample", "Leadership", db)
    ctx = ui.Context(snap, violations, attention, ui.View(role="Leadership"), day, db, plans, db.version())
    ski = skicover.inputs(snap)
    group = next(e for e in ctx.by_id.values() if e["title"] == "PB - Q.G." and e["start"].date() == day)
    lesson = next(e for e in sorted(ctx.by_id.values(), key=lambda e: e["start"])
                  if skicover.is_sheet_lesson(e, ski) and e["start"].date() == day
                  and ctx.status(e).rule_id == "need_instructor")
    # Someone not on the group's staff pool, and someone not checked off for the lesson (a must-rule it breaks).
    checks = ("Conflict:", "To check:", "No conflicts with the rules Roundup checks.")
    for e, unlisted, said in ((group, "not on this program's team", checks), (lesson, skicover.NOT_CHECKED_OFF,
                                                                             ("Conflict:",))):
        listed, _ = assign._staff_options(ctx, ctx.event(e["event_id"]), False)
        every, labels = assign._staff_options(ctx, ctx.event(e["event_id"]), True)
        pick = next(s for s in every if s not in listed and unlisted in labels[s])
        at = run_page(monkeypatch, "needs", "Leadership", {"offer": e["event_id"]})
        [box] = at.get("dialog")  # Who could cover: Assign beside the first name opens the form under the list
        [b for b in box.button if b.label == "Assign"][0].click().run()
        [toggle] = [t for t in at.toggle if str(t.key or "").endswith("-all")]
        toggle.set_value(True).run()
        [who] = [s for s in at.selectbox if str(s.key or "").endswith("-who")]
        who.set_value(pick).run()
        assert errors(at) == [], e["title"]
        shown = list(dict.fromkeys(page_words(at)))
        assert any(x in w for w in shown for x in said), e["title"]  # the check of the pick is drawn
        assert [w for w in shown if codes_in(w, data_words)] == [], e["title"]
        assert [w for w in shown if settings_in(w)] == [], e["title"]
        assert [w for w in shown if DEMO.search(w)] == [], e["title"]


def test_the_assign_pop_up_and_change_this_booking_say_no_code_or_setting(monkeypatch, data_words):
    """The Assign pop-up (views/fill.py: the need and why, the best picks with what each settles and breaks, the pick's
    day beside them, the save buttons and the whole Assign form under "Someone or something else") and Change this
    booking (views/edit.py: every field beside the scheduling assistant), as a program manager on the Calendar, on a
    lesson whose instructor is on time off: plain words, no code on its own, no setting's name, never "demo"."""
    from datetime import date, datetime

    import pandas as pd

    from roundup import fixes, skicover, store
    from roundup.views import fill

    from .test_pages import open_as
    day = date(2026, 12, 16)
    monkeypatch.setattr(data, "mountain_now", lambda: datetime(2026, 12, 16, 7, 0))
    monkeypatch.setattr(data, "mountain_today", lambda: day)
    pm = "Program manager"
    db = store.Store.open("sample")
    snap, violations, attention, plans = ui.load_planned("sample", pm, db)
    ctx = ui.Context(snap, violations, attention, ui.View(role=pm), day, db, plans, db.version())
    ski = skicover.inputs(snap)
    found = None
    for e in snap.events.sort_values(["start", "title"]).to_dict("records"):
        if pd.Timestamp(e["start"]).date() < day or not fill.fillable(ctx, e) or (
                ski is not None and skicover.is_sheet_lesson(e, ski)):
            continue
        need = next((n for n in fill.needs_here(ctx, e) if n["kind"] == "instructor" and n["replaces"]), None)
        if need is not None:
            found = e, need
            break
    assert found, "the sample plants a lesson whose instructor is on time off (the seed's Wednesday)"
    e, need = found
    query = {"day": pd.Timestamp(e["start"]).date().isoformat()}
    asked = {"event_id": e["event_id"], "kind": fixes.FORM_KIND[need["kind"]], "replaces": need["replaces"],
             "why": need["why"], "page": "calendar", "pick": "", "hit": ""}
    editing = {"event_id": e["event_id"], "page": "calendar", "field": "", "start": "", "end": ""}
    for title, state, drawn in (("Fill this booking", {ui.ASSIGN: asked}, ("Settles:", "Assign and publish")),
                                ("Change this booking", {ui.EDIT: editing}, ("When", "Cancel"))):
        at = open_as(monkeypatch, "calendar", pm, query, **state)
        assert errors(at) == [], title
        [box] = at.get("dialog")
        assert str(box.proto.dialog.title) == title
        shown = list(dict.fromkeys(page_words(at)))
        assert all(any(x in w for w in shown) for x in drawn), title  # the pop-up's own words are read
        assert [w for w in shown if codes_in(w, data_words)] == [], title
        assert [w for w in shown if settings_in(w)] == [], title
        assert [w for w in shown if DEMO.search(w)] == [], title
    store.reset_demo_store()  # the store every visitor shares in sample mode: as the next test expects it
