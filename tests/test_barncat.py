"""The barn cat easter eggs (roundup/barncat.py): five still drawings of the barn cat, each always in the same spot,
decorative and silent, at most one a page, and never on the TV boards, the sign-in refusals, Prepare files, exports
or import files.

Sample mode only: the pages run headless through Streamlit's AppTest with data/raw/ pointed at an empty folder."""
from __future__ import annotations

import ast
import contextlib
import os
import re
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, unquote

import pytest
from streamlit.testing.v1 import AppTest

from roundup import barncat, brand
from roundup import config as C

ROOT = Path(__file__).resolve().parents[1]
RUNNER = str(ROOT / "tests" / "apps" / "page_runner.py")
CAT = "<img class='rb-cat'"


@pytest.fixture
def page(monkeypatch):
    """One run of a page, as app.py starts it: a session and an address of its own, the switch on."""
    session: dict = {}
    address: dict = {}
    monkeypatch.setattr(barncat.st, "session_state", session)
    monkeypatch.setattr(barncat.st, "query_params", address)
    monkeypatch.setattr(barncat.st, "html", lambda *a, **k: None)
    monkeypatch.setattr(C, "BARN_CAT_EGGS", True)

    def start(where: str = "home"):
        barncat.start(where)
        return SimpleNamespace(session=session, address=address)
    return start


class _Parts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags: list[tuple[str, dict]] = []
        self.text: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data):
        if data.strip():
            self.text.append(data)


def _parts(html: str) -> _Parts:
    p = _Parts()
    p.feed(html)
    p.close()
    return p


# ---------------------------------------------------------------------------
# The drawings and the spots
# ---------------------------------------------------------------------------
def test_every_pose_fits_the_running_cats_grid_in_its_own_colors():
    assert set(barncat.POSES) == {"nap", "track", "tip_hat", "lasso", "curled"}
    for name, rows in barncat.POSES.items():
        assert 1 <= len(rows) <= 18 and len({len(r) for r in rows}) == 1, name
        assert len(rows[0]) <= 32, name
        assert set("".join(rows)) <= set(brand.BARN_CAT_COLORS) | {"."}, name
        # Its first and last rows and columns hold something: the box hugs the drawing, so its size is the cat's own
        # (a gap inside, between paw prints, is part of the drawing).
        assert rows[0].strip(".") and rows[-1].strip("."), name
        assert any(r[0] != "." for r in rows) and any(r[-1] != "." for r in rows), name
        # At most 48 x 27 screen pixels, a whole number of them.
        w, h = len(rows[0]) * brand.BARN_CAT_PX, len(rows) * brand.BARN_CAT_PX
        assert w <= 48 and h <= 27 and w == int(w) and h == int(h), name
    # Where the head shows, it is the running cat's: its hat's crown, its band, its eyes and its nose.
    sitting = barncat.POSES["tip_hat"]
    assert "OKYYKKKKKYYKO" in "".join(sitting) and "BBBBB" in "".join(sitting) and "LTtTT" in "".join(sitting)
    assert "Y" not in "".join(barncat.POSES["nap"])  # the brim covers its eyes
    assert "Y" not in "".join(barncat.POSES["curled"]) and "OO" in barncat.POSES["curled"][6]  # eyes closed
    assert "e" in barncat.POSES["track"][-1]  # paw prints ahead
    assert "t" in "".join(r[:10] for r in barncat.POSES["lasso"][:5])  # the rope's loop, shaded


def test_each_spot_always_shows_the_same_pose(page):
    assert barncat.SPOTS == {"todo_clear": "nap", "find_nothing": "track", "page_closed": "tip_hat",
                             "broke": "lasso", "about_end": "curled"}
    assert sorted(barncat.SPOTS.values()) == sorted(barncat.POSES)
    seen = set()
    for _ in range(3):
        page()
        seen.add(barncat.spot("page_closed"))
    assert len(seen) == 1 and barncat.img("tip_hat") in seen
    # Nothing in the module is left to chance.
    tree = ast.parse((ROOT / "roundup" / "barncat.py").read_text(encoding="utf-8"))
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not {"random", "secrets"} & imported


def test_a_cat_is_decorative_and_silent(page):
    page()
    html = barncat.spot("about_end")
    parts = _parts(html)
    assert [t for t, _ in parts.tags] == ["img"] and parts.text == []
    attrs = parts.tags[0][1]
    assert attrs["alt"] == "" and attrs["aria-hidden"] == "true" and attrs["class"] == "rb-cat"
    assert "title" not in attrs and attrs["draggable"] == "false"
    assert (float(attrs["width"]), float(attrs["height"])) == (22 * brand.BARN_CAT_PX, 12 * brand.BARN_CAT_PX)
    # The drawing itself says nothing either, and draws only in the barn cat's own colors.
    svg = unquote(attrs["src"].split(",", 1)[1])
    assert attrs["src"].startswith("data:image/svg+xml,") and svg.startswith("<svg")
    assert not re.search(r"<(title|desc|text)\b", svg)
    assert set(re.findall(r"stroke='(#[0-9A-F]{6})'", svg)) <= set(brand.BARN_CAT_COLORS.values())
    assert "'" not in attrs["src"] and '"' not in attrs["src"] and " " not in attrs["src"]


def test_one_cat_a_page_and_none_where_it_never_shows(page, monkeypatch):
    # Before start() has run in this session (a TV board or a sign-in refusal stops before it): no cat, none on demand.
    assert barncat.spot("page_closed") == "" and barncat.spot("find_nothing") == ""
    run = page()
    assert barncat.spot("page_closed").startswith(CAT)
    assert barncat.spot("about_end") == "" and barncat.spot("broke") == ""  # one a page
    page()  # the next run of a page starts over
    assert barncat.spot("broke").startswith(CAT)
    # Find's results rerun without app.py: its spot never asks the flag, and still takes the run's one cat.
    page()
    assert barncat.spot("page_closed").startswith(CAT) and barncat.spot("find_nothing").startswith(CAT)
    page()
    assert barncat.spot("find_nothing").startswith(CAT) and barncat.spot("broke") == ""
    # Prepare files, a TV board's address, the switch turned off, a spot nobody knows: no cat.
    page("prepare")
    assert barncat.spot("page_closed") == "" and barncat.spot("find_nothing") == ""
    run = page()
    run.address["board"] = "tv"
    assert barncat.spot("page_closed") == "" and barncat.spot("find_nothing") == ""
    run.address.clear()
    monkeypatch.setattr(C, "BARN_CAT_EGGS", False)
    assert barncat.spot("page_closed") == ""
    monkeypatch.setattr(C, "BARN_CAT_EGGS", True)
    assert barncat.spot("") == "" and barncat.spot("the_hayloft") == ""
    assert barncat.spot("about_end").startswith(CAT)  # an unknown name took nothing


def test_a_cat_never_breaks_a_page(page, monkeypatch):
    page()

    def broken(*a, **k):
        raise RuntimeError("no cat today")
    monkeypatch.setattr(barncat, "img", broken)
    assert barncat.spot("page_closed") == ""
    monkeypatch.setattr(barncat.st, "markdown", broken)
    barncat.draw("broke")  # never raises
    monkeypatch.setattr(barncat.st, "session_state", None)
    barncat.start("home")  # nor does starting a run


def test_the_running_cat_is_unchanged_and_the_poses_share_its_encoding():
    assert brand.barn_cat_uri() == "data:image/svg+xml," + quote(brand.BARN_CAT_SVG, safe="/:=,")
    assert brand.barn_cat_uri() == brand.svg_data_uri(brand.BARN_CAT_SVG)
    for name, rows in barncat.POSES.items():
        assert barncat.uri(name) == brand.svg_data_uri(brand._pixel_sprite((rows,), brand.BARN_CAT_COLORS,
                                                                            brand.BARN_CAT_PX))
        assert re.fullmatch(r"data:image/svg\+xml,[\w%./:=,~-]+", barncat.uri(name))


def test_the_boards_auth_and_files_never_import_the_cat():
    """Never on the TV boards, the sign-in refusals, exports or import files: none of those modules imports it."""
    files = [ROOT / "roundup" / "tv.py", ROOT / "roundup" / "views" / "tv.py", ROOT / "roundup" / "auth.py",
             ROOT / "roundup" / "views" / "prepare.py", *sorted((ROOT / "roundup" / "exports").glob("*.py"))]
    assert len(files) > 5
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = {a.name.split(".")[-1] for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
                 for a in n.names}
        names |= {(n.module or "").split(".")[-1] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        assert "barncat" not in names, path.name


def test_the_cats_styles_hold_no_orange_no_color_and_no_motion():
    from .test_branding import _orange
    from .test_polish_shared_look import _rules
    css = barncat.css()
    rules = _rules(f"<style>{css}</style>")
    assert len(rules) == 2
    for selector, body, at in rules:
        assert selector.startswith(barncat.SCOPE + " "), selector  # never on a TV board
        assert not _orange(body)
        assert not re.search(r"color|background|animation|transition|@keyframes", body + at)
    assert ("display:block" in rules[0][1] and "margin:.4rem auto 0" in rules[0][1]
            and "pointer-events:none" in rules[0][1])
    assert rules[1] == (f"{barncat.SCOPE} .rb-cat", "display:none", "@media print")


# ---------------------------------------------------------------------------
# The spots' hooks
# ---------------------------------------------------------------------------
def _said(monkeypatch, mod) -> list[str]:
    out: list[str] = []
    monkeypatch.setattr(mod.st, "markdown", lambda body, **k: out.append(body))
    return out


def test_an_empty_state_carries_its_cat_under_the_words(page, monkeypatch):
    from roundup import help as page_help
    said = _said(monkeypatch, page_help)
    page()
    page_help.empty("This page is for NAC staff.", "Your shifts are on Home.", cat="page_closed")
    page_help.empty("Nothing here.")  # no cat asked for: none
    [closed, plain] = said
    assert closed.startswith("<div class='rb-empty-state'") and closed.endswith(barncat.img("tip_hat") + "</div>")
    assert closed.index("Your shifts are on Home.") < closed.index(CAT)
    assert CAT not in plain


def test_a_page_that_broke_shows_the_lasso_under_its_buttons(page, monkeypatch):
    from roundup import help as page_help
    said = _said(monkeypatch, page_help)
    monkeypatch.setattr(page_help.st, "container", lambda *a, **k: contextlib.nullcontext())
    monkeypatch.setattr(page_help.st, "page_link", lambda *a, **k: None)
    monkeypatch.setattr(page_help.st, "button", lambda *a, **k: None)
    monkeypatch.setattr(page_help, "_details_shown", lambda: False)
    page()
    page_help.broke(RuntimeError("x"), "assign")
    assert said[0].startswith("<div class='rb-banner") and said[-1] == barncat.img("lasso")


def test_find_with_nothing_found_shows_the_tracking_cat(page, monkeypatch):
    from roundup import search
    from roundup.views import search as find
    said = _said(monkeypatch, find)
    monkeypatch.setattr(find.st, "caption", lambda *a, **k: None)
    page("find")
    find._nothing("zzqx", search.Viewer("Volunteer", "", ()), [], "12/21")
    box = said[0]
    assert "Nothing matches “zzqx”.</span>" + barncat.img("track") + "</div>" in box


def test_home_to_do_with_nothing_left_shows_the_napping_cat(page, monkeypatch):
    """The lead's hook in views/home.py: To do's all-clear carries the napping cat, inside its box, under the words."""
    from roundup.views import home
    said = _said(monkeypatch, home)
    monkeypatch.setattr(home.st, "container", lambda *a, **k: contextlib.nullcontext())
    monkeypatch.setattr(home.st, "empty", lambda *a, **k: None)
    monkeypatch.setattr(home.ui, "section", lambda *a, **k: None)
    monkeypatch.setattr(home.answer, "take_done", lambda *a, **k: None)
    page("home")
    home._todo_panel(SimpleNamespace(), found=[], next_up=False)
    [box] = [s for s in said if "You're all set." in s]
    assert box.startswith("<div class='rb-empty-state'") and box.endswith(barncat.img("nap") + "</div>")
    assert box.index("You're all set.") < box.index(CAT)


@pytest.mark.parametrize("on", [True, False])
def test_the_administrators_box_says_whether_the_cats_are_on(monkeypatch, on):
    from roundup.views import health
    said = _said(monkeypatch, health)
    monkeypatch.setattr(health.st, "expander", lambda *a, **k: contextlib.nullcontext())
    monkeypatch.setattr(C, "BARN_CAT_EGGS", on)
    health._for_admin(SimpleNamespace(snap=SimpleNamespace(mode="sample", messages=[])))
    words = re.sub(r"<[^>]+>", "", said[0]).replace("**", "").replace("\\_", "_").replace("\u00a0", " ")
    assert f"- Barn cat easter eggs: {'on' if on else 'off'} · ROUNDUP_BARN_CAT_EGGS" in words


def test_the_switch_reads_the_environment():
    """On unless ROUNDUP_BARN_CAT_EGGS says 0, false, no or off. Read in a process of its own, so this one's settings
    (and every module holding them) stay as they are."""
    code = ("import importlib, os, sys\n"
            "from roundup import config as C\n"
            "out = []\n"
            "for value in sys.argv[1:]:\n"
            "    os.environ['ROUNDUP_BARN_CAT_EGGS'] = value\n"
            "    out.append(importlib.reload(C).BARN_CAT_EGGS)\n"
            "print(out)\n")
    values = {"": True, "1": True, "on": True, "0": False, "off": False, " OFF ": False, "false": False, "no": False}
    env = {**os.environ, "DATA_MODE": "sample"}
    env.pop("ROUNDUP_BARN_CAT_EGGS", None)
    done = subprocess.run([sys.executable, "-c", code, *values], cwd=ROOT, env=env, capture_output=True, text=True,
                          timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == str(list(values.values()))


# ---------------------------------------------------------------------------
# The pages themselves
# ---------------------------------------------------------------------------
@pytest.fixture
def sample_only(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(C, "BARN_CAT_EGGS", True)
    monkeypatch.delenv("ROUNDUP_AUTH", raising=False)


def _open(monkeypatch, page: str, role: str | None = None, query: dict | None = None) -> AppTest:
    monkeypatch.setenv("ROUNDUP_TEST_PAGE", page)
    at = AppTest.from_file(RUNNER, default_timeout=120)
    if role:
        at.session_state["view_role"] = role
    for k, v in (query or {}).items():
        at.query_params[k] = v
    return at.run()


def _everything(at: AppTest) -> list[str]:
    return [m.value for m in at.markdown] + [getattr(e.proto, "body", "") for e in at.get("html")]


def _cats(at: AppTest) -> list[str]:
    return re.findall(r"<img class='rb-cat'[^>]*>", " ".join(_everything(at)))


def _any_cat(at: AppTest) -> bool:
    """A still cat or its styles anywhere on the page (the running cat's own rb-cat-run and rb-cat-step are not)."""
    return any(re.search(r"class='rb-cat'|\.rb-cat\{", body) for body in _everything(at))


@pytest.mark.parametrize("how", [{"query": {"board": "tv"}}, {"query": {"board": "ski-tv"}},
                                 {"role": C.DISPLAY_ROLE}], ids=["tv", "ski-tv", "display"])
def test_never_on_a_tv_board(monkeypatch, sample_only, how):
    at = _open(monkeypatch, "home", **how)
    assert not at.exception
    assert not _any_cat(at)  # no cat, and not even its styles


def test_a_page_closed_to_the_role_shows_one_cat_tipping_its_hat(monkeypatch, sample_only):
    at = _open(monkeypatch, "assign", "Volunteer")
    assert not at.exception
    assert _cats(at) == [barncat.img("tip_hat")]
    [box] = [m.value for m in at.markdown if "This page is for" in m.value]
    assert box.index("This page is for") < box.index(CAT) < box.index("</div>")
    assert any(f"<style>{barncat.css()}</style>" in body for body in _everything(at))


def test_about_the_data_ends_with_the_curled_cat_on_every_run(monkeypatch, sample_only):
    at = _open(monkeypatch, "health", "Program manager")
    assert not at.exception
    assert _cats(at) == [barncat.img("curled")]
    at.run()  # the next run starts over: still one cat
    assert _cats(at) == [barncat.img("curled")]


def test_never_on_prepare_files_and_none_with_the_switch_off(monkeypatch, sample_only):
    at = _open(monkeypatch, "prepare", "Program manager")
    assert not at.exception and _cats(at) == []
    at = _open(monkeypatch, "prepare", "Volunteer")  # its address, closed to a volunteer: still Prepare files
    assert not at.exception and _cats(at) == []
    monkeypatch.setattr(C, "BARN_CAT_EGGS", False)
    at = _open(monkeypatch, "assign", "Volunteer")
    assert not at.exception and not _any_cat(at)
