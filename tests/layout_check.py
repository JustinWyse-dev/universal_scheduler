"""Layout check: text that overlaps, spills, is cut off or breaks mid-word, on every page, role and screen.

    .\\.venv\\Scripts\\python.exe tests\\layout_check.py --quick
    .\\.venv\\Scripts\\python.exe tests\\layout_check.py --full --servers 3 --workers 9 --out <folder>
    .\\.venv\\Scripts\\python.exe tests\\layout_check.py --roles manager --pages "home,calendar:Week" --widths 375,1366 --settings default,xlarge
    .\\.venv\\Scripts\\python.exe tests\\layout_check.py --list          (what it would open, without opening it)

It starts Roundup itself (streamlit run app.py, DATA_MODE=sample, data/raw/ pointed at an empty folder so it
never reads real data) and a headless Edge or Chrome of its own, driven over the DevTools protocol with
websockets (nothing else to install). Each page is opened as each role ("View as", ?as=) at each screen size
(375x812 as a phone, 768x1024, 1366x900, 1920x1080; for a projector also 1280x720, 1366x768 and 1366x768 at
125% zoom: --widths 1280,1366x768,1366@125) with each Accessibility & display setting (the rb_access
cookie; dark mode is the device's own setting, which Roundup follows on a first visit). It waits until
Streamlit has finished running and the page has stopped changing, then visits each view and tab: the Calendar's
views; every program on Program schedules (?cal=) and its tabs; the tabs on every other page (Home has one picture
and no view switch since Wave 23). In each it looks, in the page and in same-origin frames (the calendar), for:

  overlap   text drawn over another element's text or box (a tag on a card, a button over a label)  high
  spill     text that runs past the card, tile, chip, cell or button around it                     high
  cut       text cut off part-way at the edge of a box that hides what doesn't fit                 high
  midword   a word broken across two lines (not at a hyphen)                                       high
  sideways  the page wider than the screen                                                         high
  torn      a bar of joined options (a segmented control) split over two rows with an open edge   high
  cursor    the red "not allowed" pointer over something (a greyed-out button, say)                high
  focus     something reached with Tab hidden under the fixed top bar (WCAG 2.2, 2.4.11)           high
  target    a thing to click or tap under 24 x 24 px with another within reach (WCAG 2.2, 2.5.8)   high
  ellipsis  text shortened with an ellipsis, or whole lines hidden in a fixed-height box           medium
  hover     a highlight that goes nowhere: a background or border that changes under the pointer,
            or a hand, over something that holds no button, link or booking to open               medium
  uneven    tiles or cards side by side whose heights differ by more than 4 px                     low
  first     Home's picture starting further down than this build reaches at 1366x768 (FIRST_FAILS)  high

The pointer (cursor and hover) is checked by moving the mouse (the DevTools protocol's own mouse) to the middle
of every kind of button, field, label, element with a role and board row in the page and any open pop-up, and of
the calendar's events and days: two of each kind (--cursor-per; 0 for every one), at most --cursor-cap in all,
greyed-out ones first, after the page loads and after each view or tab opens; --no-cursor leaves it out.

Target size is measured in every state (a link inside a line of words, or a small one with room around it, is
fine); --no-targets leaves it out. The keyboard is checked once per page load on a computer screen: Tab
--focus-presses times (30) and Shift+Tab back as many, the focused thing read after each; --no-focus leaves it out.

The first screen is measured on Home as a program manager and as Leadership opens it at 1366x768 with the default
settings (Wave 23, lead item L11): where the day's picture starts (a ski board where its half days start), said in
the summary every run and a "first" finding past FIRST_FAILS. The design's targets are FIRST_TARGETS (132 px, 230 on
the ski and Equestrian boards); the limits are what this build reaches, to come down as the live ski board lands.

Pages, roles, views and calendars come from the app's own code (app.make_pages, ui.ROLE_SLUGS, ui.menu_for,
config.CALENDARS, calendar_view.VIEWS) and tabs from the page itself, so a new page, role or tab
is checked without changing this file.

It writes findings.json and summary.txt to --out (with --shots, a cropped PNG per finding: the text marked in
magenta, what it collides with in blue), prints the summary, and exits 1 when anything is found at or above
--fail-at (high by default), 2 when the check itself couldn't run. Every server and browser it starts is
stopped when it ends, on errors too. Not a test: pytest doesn't collect it.
"""
from __future__ import annotations

import argparse
import ast
import base64
import json
import os
import queue
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlencode

ROOT = Path(__file__).resolve().parents[1]
BROWSERS = (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe")
# name -> (width, height, phone, device pixel ratio). A phone gets a phone's user agent, touch and a ratio of 2.
# The projector sizes: 1920x1080, 1366x768 and 1280x720, and 1366x768 at the browser's 125% zoom (a page sees
# 1093x614 CSS pixels at a ratio of 1.25, as it does when the browser itself zooms).
SIZES = {"375": (375, 812, True, 2), "768": (768, 1024, False, 1), "1280": (1280, 720, False, 1),
         "1366": (1366, 900, False, 1), "1366x768": (1366, 768, False, 1), "1366@125": (1093, 614, False, 1.25),
         "1920": (1920, 1080, False, 1)}
SEVERITY = {"overlap": 3, "spill": 3, "cut": 3, "midword": 3, "sideways": 3, "torn": 3, "cursor": 3, "focus": 3,
            "target": 3, "first": 3, "ellipsis": 2, "hover": 2, "uneven": 1}
LEVELS = {"high": 3, "medium": 2, "low": 1, "never": 99}
LEVEL_NAMES = {3: "high", 2: "medium", 1: "low"}
KINDS = tuple(SEVERITY)
# Settings words for --settings, joined with "+": text size, the rb_access cookie's switches, dark mode.
SETTING_WORDS = {"default", "large", "xlarge", "contrast", "readable", "targets", "motion", "lists", "compact", "dark"}
PHONE_UA = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{v} "
            "Mobile Safari/537.36")
# Streamlit's own chrome, transient things and the page's frame: never findings themselves.
SKIP_TESTIDS = ["stToolbar", "stDecoration", "stStatusWidget", "stToast", "stToastContainer", "stHeaderActionElements",
                "stMainMenu", "stSidebarCollapsedControl", "stExpandSidebarButton", "stSkeleton", "stTooltipContent"]
# Streamlit widgets a finding's group is named by (with the nearest widget key), so a page link's label and a
# tab's label aren't lumped together as "stMarkdownContainer".
WIDGET_TESTIDS = {"stPageLink", "stTab", "stButton", "stDownloadButton", "stLinkButton", "stCheckbox", "stToggle",
                  "stRadio", "stSelectbox", "stMultiSelect", "stExpander", "stPopover", "stMetric", "stButtonGroup",
                  "stTextInput", "stDateInput", "stNumberInput", "stTimeInput", "stSlider", "stCaptionContainer",
                  "stHeading", "stAlert", "stDataFrame", "stTable", "stFormSubmitButton"}
# Home's first screen (Wave 23, lead item L11): at FIRST_SIZE, as Home opens with the default settings for a program
# manager and Leadership, the top of the day's picture (Home's day box; on the ski board, its half days), in px from
# the page's top. Equestrian's Home is a board too (its Day sheet at the full width, Needs you today in two lines above
# it, as on the ski board), so it is held to the board's numbers. FIRST_TARGETS are the design's; a picture further
# down than FIRST_FAILS is a "first" finding. The limits are what the lead's build reached (Dec 28, 2026), with room for
# a day whose Needs you today has a row: the picture 226 (Whole center, its title in two lines beside Showing; a
# program's Team day 212), the boards 327 (the ski board's half days, under the check-in bar) and 313 to 338
# (Equestrian, a day with no lesson and one with). Bring them down as the live ski board lands (lead items L2, L3).
FIRST_SIZE = "1366x768"
FIRST_ROLES = ("manager", "leadership")
FIRST_TARGETS = {"picture": 132, "board": 230}
FIRST_FAILS = {"picture": 240, "board": 350}
BOARD_PROGRAMS = ("ski", "equestrian")  # the ?programs= whose Home is a board (the "board" numbers)
PAGE_TESTIDS = ["stApp", "stAppViewContainer", "stMain", "stMainBlockContainer", "stSidebar", "stSidebarContent",
                "stSidebarUserContent", "stHeader", "stBottom", "stBottomBlockContainer", "stAppScrollToBottomContainer",
                "stAppIframeResizerAnchor"]

# The quick subset for someone fixing a layout: Home (the title row, one picture, Needs you today and This week), the
# Calendar's Week, the board Program schedules opens on, and Conflicts, as a program manager, on a phone and a
# computer, at the default and the extra-large text size; Leadership's Home, Whole center: the day by program on a
# computer, the day as a list on a phone; and both Homes' first screen at 1366x768 (FIRST_FAILS).
QUICK = [(["manager"], ["home", "calendar:Week", "programs:default", "conflicts:default"], ["375", "1366"],
          ["default", "xlarge"]),
         (["leadership"], ["home"], ["375", "1366"], ["default", "xlarge"]),
         (["manager", "leadership"], ["home"], [FIRST_SIZE], ["default"])]
# The whole matrix.
FULL = [
    # Every page for every role on a computer.
    (["all"], ["all"], ["1366"], ["default"]),
    # Every page as a program manager and as a staff member on a phone and a tablet, at the default text size,
    # extra-large text, and dark mode with high contrast.
    (["manager", "staff"], ["all"], ["375", "768"], ["default", "xlarge", "dark+contrast"]),
    # Home, Calendar and Programs (every view, tab and program) for every role on a phone.
    (["all"], ["home", "calendar", "programs"], ["375"], ["default"]),
    # The TV boards: the Display role, and the lobby and ski boards on a TV.
    (["display"], ["home"], ["1366"], ["default"]),
    (["display"], ["board:tv", "board:ski-tv"], ["1920"], ["default"]),
    # Front-desk check-in: a ski staff member's Front desk (the staff persona teaches ski), a ski program manager's
    # Home (its ski board) and Leadership's ski Day tab, at more sizes and settings.
    (["staff"], ["home?desk=1"], ["375", "768", "1366"], ["default", "xlarge", "dark+contrast"]),
    (["manager"], ["home?programs=ski"], ["375", "1366"], ["default", "xlarge"]),
    (["leadership"], ["programs:ski/Day"], ["768", "1366"], ["xlarge", "dark+contrast"]),
    # Home's first screen (FIRST_FAILS): Leadership's Whole center, a program manager's first program, the ski board
    # and Equestrian's Day sheet.
    (["manager", "leadership"], ["home"], [FIRST_SIZE], ["default"]),
    (["manager"], ["home?programs=ski", "home?programs=equestrian"], [FIRST_SIZE], ["default"]),
]


# ---------------------------------------------------------------------------
# What the app has: pages, roles, menus, views, calendars (read from its own code)
# ---------------------------------------------------------------------------
def _literal(path: Path, name: str):
    """A module-level constant (a list or dict of plain values), read without importing the module. A name in it
    stands for a word or number the module set before it (PICTURES = [TEAM, "Timeline"], TEAM = "Team day")."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    words: dict[str, object] = {}  # the module's plain words and numbers so far, by name

    class _Names(ast.NodeTransformer):
        def visit_Name(self, node: ast.Name):
            return ast.copy_location(ast.Constant(words[node.id]), node) if node.id in words else node

    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        for target in targets:
            pairs = (list(zip(target.elts, value.elts)) if isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple)
                     and len(target.elts) == len(value.elts) else [(target, value)])
            for t, v in pairs:
                if not isinstance(t, ast.Name):
                    continue
                if t.id == name:
                    return ast.literal_eval(_Names().visit(v))
                try:
                    found = ast.literal_eval(_Names().visit(v))
                except (ValueError, TypeError, SyntaxError):
                    words.pop(t.id, None)
                    continue
                if isinstance(found, (str, int, float, bool)):
                    words[t.id] = found
    raise LookupError(f"{name} not found in {path}")


def _page_paths() -> dict[str, str]:
    """{page key: address} from app.make_pages(), parsed rather than run. The default page is served at "/"."""
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "make_pages")
    ret = next(n for n in ast.walk(fn) if isinstance(n, ast.Return))
    out = {}
    for k, v in zip(ret.value.keys, ret.value.values):
        if not (isinstance(k, ast.Constant) and isinstance(v, ast.Call)):
            continue
        kw = {a.arg: a.value for a in v.keywords}
        default = isinstance(kw.get("default"), ast.Constant) and kw["default"].value is True
        url = kw["url_path"].value if isinstance(kw.get("url_path"), ast.Constant) else k.value
        out[k.value] = "/" if default else f"/{url}"
    return out


@dataclass
class App:
    roles: dict[str, str]                 # ?as= slug -> role name
    pages: dict[str, str]                 # page key -> address
    menus: dict[str, list[str]]           # role slug -> page keys in its menu and "More pages", in order
    views: dict[str, list[str]]           # page key -> the views its view switch offers
    calendars: list[str]                  # Program schedules' programs (?cal=)
    display: str                          # the TV board role's slug
    cookie: str                           # the settings cookie's name
    dump: object                          # access.dump
    settings_cls: object                  # access.Settings


def load_app(data_dir: str) -> App:
    # The app's modules read these when imported: sample mode, and data/raw/ pointed at an empty folder.
    os.environ.update({"ROUNDUP_DATA_DIR": data_dir, "DATA_MODE": "sample"})
    sys.path.insert(0, str(ROOT))
    import logging
    logging.getLogger("streamlit").setLevel(logging.ERROR)  # no "no runtime" notes: nothing here runs a page
    from roundup import access, ui  # noqa: E402  (plain definitions; nothing is read or drawn)
    from roundup import config as C  # noqa: E402
    pages = _page_paths()
    menus = {}
    for slug, role in ui.ROLE_SLUGS.items():
        sections, more = ui.menu_for(role)
        keys = [k for _, ks in sections for k in ks] + list(more)
        menus[slug] = [k for k in dict.fromkeys(keys) if k in pages]
    display = ui.role_slug(C.DISPLAY_ROLE)
    menus[display] = ["home"]  # the Display role sees the TV board on every page
    here = ROOT / "roundup" / "views"
    views = {"home": [], "calendar": list(_literal(here / "calendar_view.py", "VIEWS"))}
    cals = [k for k in C.CALENDARS if k != "other"]  # as Program schedules lists them
    return App(dict(ui.ROLE_SLUGS), pages, menus, views, cals, display, access.COOKIE, access.dump, access.Settings)


# ---------------------------------------------------------------------------
# The plan: page loads, each with the states (views, tabs) to visit
# ---------------------------------------------------------------------------
@dataclass
class Load:
    role: str            # ?as= slug
    page: str            # page key, or "board:tv" / "board:ski-tv"
    size: str            # SIZES key
    setting: str         # e.g. "default", "xlarge", "dark+contrast"
    extra: dict = field(default_factory=dict)   # more of the address (?cal=ski)
    only: str = ""       # one state only: a view or tab label, or "default"

    @property
    def name(self) -> str:
        page = self.page + (f"/{self.extra['cal']}" if "cal" in self.extra else "")
        more = {k: v for k, v in self.extra.items() if k != "cal"}
        page += f"?{urlencode(more)}" if more else ""
        return f"{self.role} {page}{(':' + self.only) if self.only else ''} {self.size} {self.setting}"


def _split(text: str) -> list[str]:
    return [p.strip() for p in str(text or "").split(",") if p.strip()]


def build_plan(app: App, sweeps: list[tuple]) -> list[Load]:
    loads, seen = [], set()
    for roles, pages, sizes, settings in sweeps:
        role_list = [r for r in app.roles if r != app.display] if roles == ["all"] else roles
        for role in role_list:
            if role not in app.roles:
                raise SystemExit(f"Unknown role {role!r}. Roles: {', '.join(app.roles)}")
            specs = app.menus[role] if pages == ["all"] else pages
            for spec in specs:
                page, _, only = spec.partition(":")
                page, _, query = page.partition("?")  # "home?desk=1": more of the address
                more = dict(parse_qsl(query))
                if page == "board":
                    targets = [("board", {"board": only}, "")]
                elif page not in app.pages:
                    raise SystemExit(f"Unknown page {page!r}. Pages: {', '.join(app.pages)}")
                elif pages == ["all"] and page not in app.menus[role]:
                    continue
                elif page == "programs" and only != "default":
                    cal, _, tab = only.partition("/")
                    cals = [cal] if cal else app.calendars
                    bad = [c for c in cals if c not in app.calendars]
                    if bad:
                        raise SystemExit(f"Unknown program {bad[0]!r}. Programs: {', '.join(app.calendars)}")
                    targets = [("programs", {"cal": c, **more}, tab) for c in cals]
                else:
                    targets = [(page, more, only)]
                for size in sizes:
                    if size not in SIZES:
                        raise SystemExit(f"Unknown width {size!r}. Widths: {', '.join(SIZES)}")
                    for setting in settings:
                        bad = [w for w in setting.split("+") if w not in SETTING_WORDS]
                        if bad:
                            raise SystemExit(f"Unknown setting {bad[0]!r}. Settings: {', '.join(sorted(SETTING_WORDS))}")
                        for pg, extra, st_only in targets:
                            load = Load(role, pg if pg != "board" else spec, size, setting, extra, st_only)
                            ident = (load.role, load.page, json.dumps(extra, sort_keys=True), size, setting, st_only)
                            if ident not in seen:
                                seen.add(ident)
                                loads.append(load)
    return loads


def cookie_value(app: App, setting: str) -> str | None:
    """The rb_access cookie for a setting (None: no cookie, the defaults)."""
    words = set(setting.split("+")) - {"default", "dark"}
    if not words:
        return None
    kw = {}
    if "xlarge" in words:
        kw["text"] = "xlarge"
    elif "large" in words:
        kw["text"] = "large"
    for w in ("contrast", "readable", "targets", "motion"):
        if w in words:
            kw[w] = True
    if "lists" in words:
        kw["show"] = "lists"
    if "compact" in words:
        kw["calendar"] = "compact"
    return app.dump(app.settings_cls(**kw))


# ---------------------------------------------------------------------------
# Processes: Streamlit and the browser, always stopped by the process id started
# ---------------------------------------------------------------------------
def _stop(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
    else:
        proc.kill()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def _stop_pid(pid: int) -> None:
    """Stops a process this run started by way of another (the browser Edge started again), by its own id."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    else:
        try:
            os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))
        except OSError:
            pass


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) != 0


def _wait_port_free(port: int, timeout: float) -> bool:
    """Is the port free, or free within `timeout` seconds?"""
    end = time.monotonic() + timeout
    while not _port_free(port):
        if time.monotonic() >= end:
            return False
        time.sleep(0.25)
    return True


def _get(url: str, timeout: float = 2.0) -> str:
    with urllib.request.urlopen(url, timeout=timeout) as r:  # noqa: S310 - our own local server
        return r.read().decode("utf-8", "replace")


class Server:
    """Roundup in sample mode on one port."""

    def __init__(self, port: int, data_dir: str, log: Path):
        self.port, self.data_dir, self.log_path = port, data_dir, log
        self.proc: subprocess.Popen | None = None
        self.base = f"http://127.0.0.1:{port}"

    def start(self) -> None:
        if not _port_free(self.port):
            raise SystemExit(f"Port {self.port} is already in use: pick another with --port.")
        env = dict(os.environ, DATA_MODE="sample", ROUNDUP_DATA_DIR=self.data_dir, SF_MODE="sample",
                   ROUNDUP_AUTH="", PYTHONIOENCODING="utf-8")
        env.pop("ROUNDUP_DEMO_RESET_CODE", None)
        cmd = [sys.executable, "-m", "streamlit", "run", "app.py", "--server.headless", "true",
               "--server.port", str(self.port), "--server.address", "127.0.0.1",
               "--server.fileWatcherType", "none", "--browser.gatherUsageStats", "false"]
        self._log = open(self.log_path, "w", encoding="utf-8")  # noqa: SIM115 - closed in stop()
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        self.proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=self._log, stderr=subprocess.STDOUT,
                                     creationflags=flags)

    def wait(self, timeout: float = 120) -> None:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                raise SystemExit(f"Streamlit stopped on port {self.port}; its log: {self.log_path}")
            try:
                if _get(f"{self.base}/_stcore/health").strip() == "ok":
                    return
            except OSError:
                pass
            time.sleep(0.4)
        raise SystemExit(f"Streamlit didn't answer on port {self.port} within {timeout:.0f} s; log: {self.log_path}")

    def stop(self) -> None:
        _stop(self.proc)
        if getattr(self, "_log", None):
            self._log.close()


def browser_pid(cdp: CDP) -> int:
    """The browser's own process id, as the browser gives it (0 when it doesn't say)."""
    try:
        procs = cdp.send("SystemInfo.getProcessInfo", timeout=10).get("processInfo") or []
    except Exception:  # noqa: BLE001 - best effort: stop() asks the browser to close first anyway
        return 0
    return next((int(p["id"]) for p in procs if p.get("type") == "browser" and p.get("id")), 0)


class Browser:
    """A headless Edge or Chrome with its own profile, driven over the DevTools protocol.

    Edge may start itself again under the process launched (its compatibility relaunch) and that process then
    exits, so its id no longer reaches the browser: `pid` is the browser's own id, asked of the browser, and stop()
    asks the browser to close before stopping by that id whatever still holds the debugging port."""

    def __init__(self, path: str, port: int, profile: Path):
        self.path, self.port, self.profile = path, port, profile
        self.proc: subprocess.Popen | None = None
        self.cdp: CDP | None = None
        self.lock = threading.Lock()
        self.user_agent = ""
        self.pid = 0

    def start(self) -> None:
        if not _port_free(self.port):
            raise SystemExit(f"Port {self.port} is already in use: pick another with --debug-port.")
        shutil.rmtree(self.profile, ignore_errors=True)
        self.profile.mkdir(parents=True, exist_ok=True)
        args = [self.path, "--headless=new", f"--remote-debugging-port={self.port}",
                f"--user-data-dir={self.profile}", "--no-first-run", "--no-default-browser-check",
                "--disable-extensions", "--disable-sync", "--disable-background-networking",
                "--disable-background-timer-throttling", "--disable-backgrounding-occluded-windows",
                "--disable-renderer-backgrounding", "--disable-component-update", "--disable-default-apps",
                "--disable-features=Translate,msEdgeSidebarV2,msEdgeShopping,EdgeCollections,msUndersideButton",
                "--no-pings", "--mute-audio", "--window-size=1920,1080", "about:blank"]
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.monotonic() + 30
        info = None
        while time.monotonic() < end:
            try:
                info = json.loads(_get(f"http://127.0.0.1:{self.port}/json/version"))
                break
            except (OSError, ValueError):
                time.sleep(0.25)
        if not info:
            raise SystemExit(f"The browser didn't start ({self.path}).")
        self.cdp = CDP(info["webSocketDebuggerUrl"])
        self.user_agent = info.get("User-Agent", "").replace("HeadlessChrome", "Chrome")
        self.pid = browser_pid(self.cdp)

    def call(self, method: str, params: dict | None = None) -> dict:
        with self.lock:
            return self.cdp.send(method, params)

    def new_page(self) -> tuple[str, str]:
        """A tab in a context of its own (its own cookies and storage). Returns (context id, target id)."""
        ctx = self.call("Target.createBrowserContext", {"disposeOnDetach": True})["browserContextId"]
        target = self.call("Target.createTarget", {"url": "about:blank", "browserContextId": ctx})["targetId"]
        return ctx, target

    def close_page(self, ctx: str, target: str) -> None:
        for method, params in (("Target.closeTarget", {"targetId": target}),
                               ("Target.disposeBrowserContext", {"browserContextId": ctx})):
            try:
                self.call(method, params)
            except Exception:  # noqa: BLE001 - closing anyway
                pass

    def stop(self, wait: float = 5) -> None:
        """Closes the browser, then stops the process launched and, while the debugging port is still held after
        `wait` seconds, the browser by its own id (once the port is free, the id may already be another program's)."""
        if self.cdp:
            # Ask the browser itself to close first: on Windows Edge's launcher can hand off to a process of its
            # own and exit, so stopping the process started (below) would leave the real browser running and
            # holding --debug-port. The lock keeps the request from crossing a page call on another thread.
            try:
                if self.lock.acquire(timeout=wait):
                    try:
                        self.cdp.send("Browser.close", timeout=wait)
                    finally:
                        self.lock.release()
            except Exception:  # noqa: BLE001 - stopping anyway
                pass
            try:
                self.cdp.close()
            except Exception:  # noqa: BLE001
                pass
        _stop(self.proc)
        if self.pid and self.pid != getattr(self.proc, "pid", None) and not _wait_port_free(self.port, wait):
            _stop_pid(self.pid)


class CDPError(RuntimeError):
    pass


class CDP:
    """One DevTools connection, used from one thread at a time."""

    def __init__(self, url: str):
        from websockets.sync.client import connect
        self._conn = connect(url, max_size=None, open_timeout=30, ping_interval=None, close_timeout=2)
        self.ws = self._conn.__enter__()
        self.n = 0

    def send(self, method: str, params: dict | None = None, timeout: float = 60) -> dict:
        self.n += 1
        mid = self.n
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            if left <= 0:
                raise TimeoutError(f"{method}: no answer in {timeout:.0f} s")
            msg = json.loads(self.ws.recv(timeout=left))
            if msg.get("id") == mid:
                if "error" in msg:
                    raise CDPError(f"{method}: {msg['error'].get('message')}")
                return msg.get("result", {})

    def close(self) -> None:
        self._conn.__exit__(None, None, None)


# ---------------------------------------------------------------------------
# In the page: is Streamlit done, the detector, screenshots
# ---------------------------------------------------------------------------
# Counts reruns (Streamlit's own run state) and layout shifts that weren't caused by input, from the start.
WATCH_JS = r"""
(() => {
  window.__lcRuns = 0; window.__lcShift = 0;
  const seen = new WeakMap();
  const obs = new MutationObserver(ms => { for (const m of ms) {
    const v = m.target.getAttribute('data-test-script-state');
    if (v === 'running' && seen.get(m.target) !== 'running') window.__lcRuns++;
    seen.set(m.target, v);
  } });
  window.__lcMut = performance.now();
  // Any change at all, except the check's own marks (data-lc numbers, the screenshot frames).
  const ours = n => n && n.nodeType === 1 && ((n.id || '').startsWith('lc-') || n.classList.contains('lc-pseudo')
                                               || !!(n.closest && n.closest('#lc-marks, .lc-pseudo')));
  const any = new MutationObserver(ms => { for (const m of ms) {
    const t = m.target.nodeType === 1 ? m.target : m.target.parentElement;
    if (m.type === 'attributes' && (m.attributeName === 'data-lc' || m.attributeName === 'data-lc-pseudo')) continue;
    if (ours(t)) continue;
    if (m.type === 'childList') { const ns = [...m.addedNodes, ...m.removedNodes]; if (ns.length && ns.every(ours)) continue; }
    window.__lcMut = performance.now(); return;
  } });
  const start = () => { obs.observe(document.documentElement, {attributes: true, subtree: true,
                                                               attributeFilter: ['data-test-script-state']});
                        any.observe(document.documentElement, {attributes: true, childList: true, subtree: true,
                                                               characterData: true}); };
  if (document.documentElement) start(); else document.addEventListener('DOMContentLoaded', start);
  try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__lcShift += e.value; })
          .observe({type: 'layout-shift', buffered: true}); } catch (e) {}
  // Messages the page sends Streamlit (a click that asks for a rerun sends one at once), so a check after a
  // click knows to wait for that rerun, however long the server takes to start it.
  window.__lcSends = 0;
  try { const send = WebSocket.prototype.send;
        WebSocket.prototype.send = function (d) { window.__lcSends++; return send.call(this, d); }; } catch (e) {}
})();
"""

# Is the run over, and has the page stopped changing? `sig` sums the place and size of Streamlit's elements
# (and each same-origin frame's), so a page still filling in, a frame still drawing or a font arriving shows.
PROBE_JS = r"""
(() => {
  const app = document.querySelector('[data-testid="stApp"]');
  const out = {state: app ? app.getAttribute('data-test-script-state') : 'none',
               conn: app ? app.getAttribute('data-test-connection-state') : 'none',
               old: !!window.__lcOld, stale: !!document.querySelector('[data-stale="true"]'),
               fonts: document.fonts ? document.fonts.status === 'loaded' : true, frames: true,
               runs: window.__lcRuns || 0, shift: window.__lcShift || 0, ready: document.readyState,
               sends: window.__lcSends || 0,
               error: !!document.querySelector('[data-testid="stException"]'),
               theme: (document.documentElement && document.documentElement.dataset.rbTheme) || '',
               quiet: Math.round(performance.now() - (window.__lcMut || 0))};
  let h = 0, n = 0;
  const main = document.querySelector('[data-testid="stAppViewContainer"]') || document.body;
  if (main) {
    const els = main.querySelectorAll('[data-testid], iframe, [class*="st-key-"]');
    for (let i = 0; i < els.length && i < 4000; i++) {
      const r = els[i].getBoundingClientRect();
      h = (h * 31 + Math.round(r.top) * 7 + Math.round(r.left) * 3 + Math.round(r.width) * 5 + Math.round(r.height)) % 1000000007;
      n++;
    }
  }
  for (const f of document.querySelectorAll('iframe')) {
    try {
      const d = f.contentDocument;
      if (!d) continue;
      if (d.readyState !== 'complete' || (d.fonts && d.fonts.status !== 'loaded')) out.frames = false;
      h = (h * 31 + d.getElementsByTagName('*').length * 13 + (d.body ? d.body.scrollHeight + d.body.scrollWidth : 0)) % 1000000007;
    } catch (e) {}
  }
  out.sig = n + ':' + h;
  return out;
})()
"""

TOP_JS = r"""
(() => {
  window.scrollTo(0, 0);
  // The page's own scrollers back to the top left (a box that hides what's wider, like stApp, can still be
  // scrolled sideways by a script: never by a person).
  for (const s of [document.documentElement, document.body, ...document.querySelectorAll('[data-testid="stApp"], ' +
       '[data-testid="stMain"], [data-testid="stAppViewContainer"], [data-testid="stSidebarContent"]')]) {
    if (s) { s.scrollTop = 0; s.scrollLeft = 0; }
  }
  return true;
})()
"""

# The tab bars in the page (not the sidebar, not a pop-up), each with its tabs and the one showing.
TABS_JS = r"""
(() => {
  const main = document.querySelector('[data-testid="stMain"]') || document.body;
  const bars = Array.from(main.querySelectorAll('[data-testid="stTabs"]'))
    .filter(b => b.checkVisibility() && !b.parentElement.closest('[data-testid="stTabs"]'));
  return bars.map(b => {
    const tabs = Array.from(b.querySelectorAll('[role="tab"]')).filter(t => t.closest('[data-testid="stTabs"]') === b);
    return {labels: tabs.map(t => t.innerText.trim()), selected: tabs.findIndex(t => t.getAttribute('aria-selected') === 'true')};
  });
})()
"""

# Where to click: a tab (bar index, label), a view switch's button, a select box or one of its options.
# Scrolls it into view and returns its middle, or null.
LOCATE_JS = r"""
((what) => {
  const main = document.querySelector('[data-testid="stMain"]') || document.body;
  let el = null;
  const selValue = s => { const i = s.querySelector('input[role="combobox"]');
                          if (i) return (i.value || '').trim();
                          const v = s.querySelector('[data-baseweb="select"] [value], [data-baseweb="select"] > div');
                          return ((v && (v.getAttribute('value') || v.innerText)) || s.innerText || '').trim(); };
  const vis = e => e && e.checkVisibility() && e.getBoundingClientRect().width > 0;
  if (what.kind === 'tab') {
    const bars = Array.from(main.querySelectorAll('[data-testid="stTabs"]'))
      .filter(b => b.checkVisibility() && !b.parentElement.closest('[data-testid="stTabs"]'));
    const b = bars[what.bar];
    if (b) el = Array.from(b.querySelectorAll('[role="tab"]')).find(t => t.innerText.trim() === what.label);
  } else if (what.kind === 'view') {
    for (const g of main.querySelectorAll('[data-testid="stButtonGroup"]')) {
      const bs = Array.from(g.querySelectorAll('button')).filter(b => vis(b) && !b.closest('[data-testid="stWidgetLabel"]'));
      const ts = bs.map(b => b.innerText.trim());
      if (ts.length >= 2 && ts.every(t => what.options.includes(t))) { el = bs.find(b => b.innerText.trim() === what.label); break; }
    }
  } else if (what.kind === 'select') {
    for (const s of main.querySelectorAll('[data-testid="stSelectbox"]')) {
      if (what.options.includes(selValue(s))) { el = s.querySelector('input[role="combobox"]') || s.querySelector('[data-baseweb="select"] > div') || s; break; }
    }
  } else if (what.kind === 'option') {
    el = Array.from(document.querySelectorAll('[role="option"]')).find(o => vis(o) && o.innerText.trim() === what.label);
  }
  if (!vis(el)) return null;
  el.scrollIntoView({block: 'center', inline: 'nearest'});
  // The page itself never scrolls sideways for a click (a tab bar may: that's what a person would see).
  for (const s of [document.documentElement, document.body, ...document.querySelectorAll('[data-testid="stApp"], ' +
       '[data-testid="stMain"], [data-testid="stAppViewContainer"]')]) if (s) s.scrollLeft = 0;
  window.scrollTo(0, window.scrollY);
  const r = el.getBoundingClientRect();
  return {x: r.left + r.width / 2, y: r.top + r.height / 2};
})
"""

# Home's first screen (FIRST_SIZE): the top of the day's picture and, on the ski board, of its half days, in px from
# the page's top (scrolled or not). The element measured is marked data-lc="first" for its screenshot.
FIRST_JS = r"""
(() => {
  const main = document.querySelector('[data-testid="stMain"]') || document.scrollingElement;
  const top = el => Math.round(el.getBoundingClientRect().top + ((main && main.scrollTop) || 0));
  const pic = document.querySelector('.st-key-rb_hold_home_day');
  if (!pic) return null;
  const board = pic.querySelector('.rb-halves');
  const el = board || pic;
  el.setAttribute('data-lc', 'first');
  const r = el.getBoundingClientRect();
  return {picture: top(pic), board: board ? top(board) : null,
          box: {x: Math.round(r.left), y: top(el), w: Math.round(r.width), h: Math.round(Math.min(r.height, 200))}};
})()
"""

# The view switch on this page (the Calendar's view): its options and the one on.
VIEW_JS = r"""
((options) => {
  const main = document.querySelector('[data-testid="stMain"]') || document.body;
  const selValue = s => { const i = s.querySelector('input[role="combobox"]');
                          if (i) return (i.value || '').trim();
                          const v = s.querySelector('[data-baseweb="select"] [value], [data-baseweb="select"] > div');
                          return ((v && (v.getAttribute('value') || v.innerText)) || s.innerText || '').trim(); };
  for (const g of main.querySelectorAll('[data-testid="stButtonGroup"]')) {
    const bs = Array.from(g.querySelectorAll('button')).filter(b => b.checkVisibility() && !b.closest('[data-testid="stWidgetLabel"]'));
    const ts = bs.map(b => b.innerText.trim());
    if (ts.length >= 2 && ts.every(t => options.includes(t))) {
      const on = bs.find(b => /Active$/.test(b.getAttribute('data-testid') || '') || b.getAttribute('aria-pressed') === 'true'
                              || b.getAttribute('aria-checked') === 'true');
      return {kind: 'view', options: ts, selected: on ? on.innerText.trim() : ''};
    }
  }
  for (const s of main.querySelectorAll('[data-testid="stSelectbox"]')) {
    const v = selValue(s);
    if (options.includes(v)) return {kind: 'select', options: options, selected: v};
  }
  return null;
})
"""

# The detector. Runs in the page, then in each same-origin frame (the calendar) with the frame's offset, and
# returns findings with boxes in the page's coordinates (scrolled to the top). Each finding's element gets a
# data-lc number so a screenshot can find it again.
DETECT_JS = r"""
((opts) => {
  const t0 = performance.now();
  const VW = window.innerWidth, VH = window.innerHeight;
  const PAGE = new Set(opts.page), SKIP = new Set(opts.skip), SEV = opts.sev, CAP = opts.cap || 80;
  const out = {findings: [], counts: {}, dropped: 0, texts: 0, frames: 0, toasts: 0, ms: 0};
  let tagN = 0;
  const clean = s => (s || '').replace(/\s+/g, ' ').trim();
  const bx = q => ({x: Math.round(q.l), y: Math.round(q.t), w: Math.round(q.r - q.l), h: Math.round(q.b - q.t)});
  const isect = (a, b) => { const l = Math.max(a.l, b.l), t = Math.max(a.t, b.t), r = Math.min(a.r, b.r), bb = Math.min(a.b, b.b);
                            return (r > l && bb > t) ? {l, t, r, b: bb} : null; };
  const union = qs => qs.reduce((u, q) => u ? {l: Math.min(u.l, q.l), t: Math.min(u.t, q.t), r: Math.max(u.r, q.r), b: Math.max(u.b, q.b)} : {...q}, null);
  function parseColor(c) {
    if (!c || c === 'transparent') return {r: 0, g: 0, b: 0, a: 0};
    let m = c.match(/^rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)(?:\s*[,\/]\s*([\d.]+)(%?))?\s*\)$/);
    if (m) return {r: +m[1], g: +m[2], b: +m[3], a: m[4] === undefined ? 1 : (m[5] ? m[4] / 100 : +m[4])};
    m = c.match(/^color\(srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)(?:\s*\/\s*([\d.]+)(%?))?\s*\)$/);
    if (m) return {r: m[1] * 255, g: m[2] * 255, b: m[3] * 255, a: m[4] === undefined ? 1 : (m[5] ? m[4] / 100 : +m[4])};
    return {r: 128, g: 128, b: 128, a: 1};
  }
  function clearTags(doc) {
    doc.querySelectorAll('[data-lc]').forEach(e => e.removeAttribute('data-lc'));
    doc.querySelectorAll('iframe').forEach(f => { try { if (f.contentDocument) clearTags(f.contentDocument); } catch (e) {} });
  }
  clearTags(document);
  const tag = el => { if (!el.hasAttribute('data-lc')) el.setAttribute('data-lc', String(++tagN)); return el.getAttribute('data-lc'); };

  // Text the page's CSS writes (::before / ::after: the Calendar's line under each day's name, its calendar
  // label before an event's title) has no text node to measure. For the scan, each one is laid out as a real
  // element in its place (its own styles copied, the pseudo-element switched off), then put back.
  function pseudoText(v) {
    if (!v || v === 'none' || v === 'normal') return '';
    let out = '', q = null, buf = '';
    for (let i = 0; i < v.length; i++) {
      const ch = v[i];
      if (q) {
        if (ch === '\\' && i + 1 < v.length) { buf += v[++i]; continue; }
        if (ch === q) { out += buf; buf = ''; q = null; continue; }
        buf += ch;
      } else if (ch === '"' || ch === "'") q = ch;
      else if (ch === '/') break;  // what follows is the words read out instead
    }
    return out;
  }
  function materialize(doc) {
    const win = doc.defaultView, made = [];
    if (!doc.body || !win) return made;
    for (const el of Array.from(doc.body.getElementsByTagName('*'))) {
      if (el.id === 'lc-marks' || el.closest('#lc-marks')) continue;
      for (const which of ['before', 'after']) {
        let cs;
        try { cs = win.getComputedStyle(el, '::' + which); } catch (e) { continue; }
        const txt = pseudoText(cs.content);
        if (!/\S/.test(txt) || cs.display === 'none' || cs.position === 'absolute' || cs.position === 'fixed') continue;
        const c = doc.createElement('span');
        for (let k = 0; k < cs.length; k++) { const n = cs[k]; if (n !== 'content') c.style.setProperty(n, cs.getPropertyValue(n)); }
        c.className = 'lc-pseudo';
        c.setAttribute('data-lc-which', which);
        c.textContent = txt;
        made.push({el, which, c});
      }
    }
    if (!made.length) return made;
    const st = doc.createElement('style');
    st.id = 'lc-pseudo-style';
    st.textContent = '[data-lc-pseudo~="before"]::before, [data-lc-pseudo~="after"]::after { content: none !important; }';
    (doc.head || doc.body).appendChild(st);
    made.style = st;
    for (const m of made) {
      m.el.setAttribute('data-lc-pseudo', ((m.el.getAttribute('data-lc-pseudo') || '') + ' ' + m.which).trim());
      if (m.which === 'before') m.el.insertBefore(m.c, m.el.firstChild); else m.el.appendChild(m.c);
    }
    return made;
  }
  function restore(made) {
    for (const m of made) { m.c.remove(); m.el.removeAttribute('data-lc-pseudo'); }
    if (made.style) made.style.remove();
  }
  const isClone = el => !!(el && el.classList && el.classList.contains('lc-pseudo'));
  function scanDoc(doc, off, frameClip, frame) {
    const made = materialize(doc);
    try { scanDoc0(doc, off, frameClip, frame); } finally { restore(made); }
  }

  function scanDoc0(doc, off, frameClip, frame) {
    const win = doc.defaultView;
    if (!doc.body || !win) return;
    const SC = new Map(), RC = new Map();
    const S = el => { let s = SC.get(el); if (!s) { s = win.getComputedStyle(el); SC.set(el, s); } return s; };
    const R = el => { let r = RC.get(el); if (!r) { const b = el.getBoundingClientRect();
      r = {l: b.left + off.x, t: b.top + off.y, r: b.right + off.x, b: b.bottom + off.y}; RC.set(el, r); } return r; };
    const px = v => parseFloat(v) || 0;
    const isPage = el => el === doc.documentElement || el === doc.body || PAGE.has(el.getAttribute('data-testid') || '');
    const SK = new Map();
    function skipped(el) {
      if (!el || el.nodeType !== 1) return false;
      let v = SK.get(el); if (v !== undefined) return v;
      const tn = el.tagName.toUpperCase();
      v = ['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'SVG', 'TEXTAREA', 'OPTION', 'SELECT', 'HEAD', 'TITLE'].includes(tn)
          || SKIP.has(el.getAttribute('data-testid') || '') || el.getAttribute('role') === 'tooltip'
          || (el.id || '').startsWith('lc-') || el.id === 'rb-skip' || el.classList.contains('rb-skip')
          || (el.getAttribute('data-testid') === 'stSidebar' && el.getAttribute('data-collapsed') === 'true')
          || skipped(el.parentElement);
      SK.set(el, v); return v;
    }
    const OP = new Map();
    function opacity(el) {
      if (!el || el.nodeType !== 1) return 1;
      let v = OP.get(el); if (v !== undefined) return v;
      v = px(S(el).opacity === '' ? '1' : S(el).opacity) * opacity(el.parentElement);
      OP.set(el, v); return v;
    }
    const VI = new Map();
    function shown(el) {
      let v = VI.get(el); if (v !== undefined) return v;
      v = true;
      try { if (el.checkVisibility && !el.checkVisibility({contentVisibilityAuto: true, opacityProperty: true,
            visibilityProperty: true, checkOpacity: true, checkVisibilityCSS: true})) v = false; } catch (e) {}
      if (v && S(el).visibility !== 'visible') v = false;
      if (v && opacity(el) < 0.15) v = false;
      VI.set(el, v); return v;
    }
    const LY = new Map();
    function layer(el) {
      if (!el || el.nodeType !== 1) return 'root';
      let v = LY.get(el); if (v !== undefined) return v;
      const s = S(el);
      v = (s.position === 'fixed' || el.getAttribute('role') === 'dialog' || el.getAttribute('data-baseweb') === 'popover'
           || el.getAttribute('data-testid') === 'stSidebar') ? el : layer(el.parentElement);
      LY.set(el, v); return v;
    }
    function containingBlock(el) {
      for (let a = el.parentElement; a; a = a.parentElement) {
        const s = S(a);
        if (s.position !== 'static' || s.transform !== 'none' || s.filter !== 'none' || /paint|layout|strict|content/.test(s.contain)) return a;
      }
      return null;
    }
    // Ancestors that clip what's inside them: {el, x, y, b (padding box)}. The page's own scrollers don't clip
    // up and down (everything is reached by scrolling the page).
    const CL = new Map();
    function clips(el) {
      if (!el || el.nodeType !== 1) return [];
      let v = CL.get(el); if (v !== undefined) return v;
      const s = S(el);
      let base;
      if (s.position === 'fixed') base = [];
      else if (s.position === 'absolute') { const cb = containingBlock(el); base = cb ? clips(cb) : []; }
      else base = clips(el.parentElement);
      v = base;
      const ox = s.overflowX, oy = s.overflowY;
      if ((ox !== 'visible' || oy !== 'visible') && s.display !== 'inline' && s.display !== 'contents') {
        const page = isPage(el);
        const cx = page ? ((ox === 'hidden' || ox === 'clip') ? ox : 'visible') : ox;
        const cy = page ? 'visible' : oy;
        if (cx !== 'visible' || cy !== 'visible') {
          const r = R(el), bl = px(s.borderLeftWidth), bt = px(s.borderTopWidth);
          v = base.concat([{el, x: cx, y: cy, b: {l: r.l + bl, t: r.t + bt, r: r.l + bl + el.clientWidth, b: r.t + bt + el.clientHeight}}]);
        }
      }
      CL.set(el, v); return v;
    }
    const outer = el => { const c = clips(el); return (c.length && c[c.length - 1].el === el) ? c.slice(0, -1) : c; };
    function clipTo(q, chain, lay) {
      let l = q.l, t = q.t, r = q.r, b = q.b;
      for (const c of chain) {
        if (c.x !== 'visible') { l = Math.max(l, c.b.l); r = Math.min(r, c.b.r); }
        if (c.y !== 'visible') { t = Math.max(t, c.b.t); b = Math.min(b, c.b.b); }
      }
      if (frameClip) { l = Math.max(l, frameClip.l); t = Math.max(t, frameClip.t); r = Math.min(r, frameClip.r); b = Math.min(b, frameClip.b); }
      else if (lay !== 'root') { l = Math.max(l, 0); t = Math.max(t, 0); r = Math.min(r, VW); b = Math.min(b, VH); }
      else { l = Math.max(l, 0); t = Math.max(t, 0); }
      return (r - l >= 1 && b - t >= 1) ? {l, t, r, b} : null;
    }
    // A box: a visible border, a background unlike what it sits on, or a shadow.
    const BD = new Map();
    function backdrop(el) {
      if (!el || el.nodeType !== 1) return opts.base;
      let v = BD.get(el); if (v !== undefined) return v;
      const c = parseColor(S(el).backgroundColor), p = backdrop(el.parentElement);
      v = c.a > 0.02 ? {r: c.r * c.a + p.r * (1 - c.a), g: c.g * c.a + p.g * (1 - c.a), b: c.b * c.a + p.b * (1 - c.a)} : p;
      BD.set(el, v); return v;
    }
    const PT = new Map();
    function paint(el) {
      let v = PT.get(el); if (v !== undefined) return v;
      const s = S(el);
      let border = false;
      for (const side of ['Top', 'Right', 'Bottom', 'Left']) {
        const st = s['border' + side + 'Style'];
        if (px(s['border' + side + 'Width']) > 0.4 && st !== 'none' && st !== 'hidden' && parseColor(s['border' + side + 'Color']).a > 0.15) { border = true; break; }
      }
      let bg = s.backgroundImage !== 'none' && !/^url\(/.test(s.backgroundImage);
      if (!bg) {
        const c = parseColor(s.backgroundColor);
        if (c.a > 0.15) {
          const p = backdrop(el.parentElement), mine = backdrop(el);
          bg = Math.abs(mine.r - p.r) + Math.abs(mine.g - p.g) + Math.abs(mine.b - p.b) > 10;
        }
      }
      const shadow = !!s.boxShadow && s.boxShadow !== 'none';
      v = {border, bg, shadow, any: border || bg || shadow};
      PT.set(el, v); return v;
    }
    const isIcon = (el, s) => /Material Symbols|Material Icons/i.test(s.fontFamily) || !!el.closest('[data-testid="stIconMaterial"], .rb-ms');
    const ink = (q, fs) => { const pad = Math.max(0, (q.b - q.t - fs) / 2); return {l: q.l, t: q.t + pad, r: q.r, b: q.b - pad}; };

    function describe(el) {
      const pseudo = isClone(el) ? '::' + el.getAttribute('data-lc-which') : '';
      if (pseudo) el = el.parentElement;
      let key = '';
      const path = [];
      for (let a = el; a && a.nodeType === 1; a = a.parentElement) {
        if (!key) for (const c of a.classList) if (c.startsWith('st-key-')) { key = c; break; }
        const id = a.getAttribute('data-testid');
        if (id && path.length < 6 && path[path.length - 1] !== id) path.push(id);
        if (key && path.length >= 6) break;
      }
      const own = Array.from(el.classList).filter(c => /^(rb-|fc-|tv-)/.test(c)).slice(0, 3).join('.');
      let near = '';
      if (!own) for (let a = el.parentElement; a && !near; a = a.parentElement) {
        const c = Array.from(a.classList).filter(c => /^(rb-|fc-|tv-)/.test(c)).slice(0, 2).join('.');
        if (c) near = c;
      }
      return {key, path, cls: pseudo ? (own || near) + pseudo : own, near: pseudo ? '' : near,
              tag: el.tagName.toLowerCase() + pseudo, frame};
    }
    const host = el => isClone(el) ? el.parentElement : el;
    function report(kind, el, q, extra) {
      out.counts[kind] = (out.counts[kind] || 0) + 1;
      if (out.counts[kind] > CAP) { out.dropped++; return; }
      const h = host(el), r = R(h);
      out.findings.push(Object.assign({kind, sev: SEV[kind], text: clean(el.textContent).slice(0, 60)}, describe(el),
        {box: bx(q), ref: tag(h), rel: {dx: q.l - r.l, dy: q.t - r.t, w: q.r - q.l, h: q.b - q.t}}, extra || {}));
    }
    function other(el, q) {
      const d = describe(el), h = host(el), r = R(h);
      return Object.assign({text: clean(el.textContent).slice(0, 60)}, d,
                           {box: bx(q), ref: tag(h), rel: {dx: q.l - r.l, dy: q.t - r.t, w: q.r - q.l, h: q.b - q.t}});
    }

    // ---- every piece of visible text
    const texts = [], holds = new Set();
    const rng = doc.createRange();
    const walker = doc.createTreeWalker(doc.body, 4);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (!/\S/.test(n.data)) continue;
      const el = n.parentElement;
      if (!el || skipped(el)) continue;
      rng.selectNodeContents(n);
      const raw = [];
      for (const q of rng.getClientRects()) if (q.width >= 1 && q.height >= 1) raw.push({l: q.left + off.x, t: q.top + off.y, r: q.right + off.x, b: q.bottom + off.y});
      if (!raw.length || !shown(el)) continue;
      const chain = clips(el);
      if (chain.some(c => c.b.r - c.b.l < 3 || c.b.b - c.b.t < 3)) continue;  // read out only (.rb-sr)
      const lay = layer(el);
      const vis = raw.map(q => clipTo(q, chain, lay));
      if (!vis.some(Boolean)) continue;  // scrolled, paged or folded out of sight
      const s = S(el);
      texts.push({n, el, s, fs: px(s.fontSize) || 14, raw, vis, chain, lay, icon: isIcon(el, s)});
      for (let a = el; a && a !== doc.body; a = a.parentElement) { if (holds.has(a)) break; holds.add(a); }
    }
    out.texts += texts.length;

    // ---- spill: text past a box around it (the nearest few, up to the first one that scrolls or clips)
    for (const T of texts) {
      let boxes = 0;
      for (let a = T.el; a && boxes < 4; a = a.parentElement) {
        if (isPage(a)) break;
        const s = S(a);
        if ((s.overflowX !== 'visible' || s.overflowY !== 'visible') && s.display !== 'inline' && s.display !== 'contents') break;
        if (s.display !== 'inline' && s.display !== 'contents' && paint(a).any) {
          boxes++;
          const B = R(a);
          let worst = 0, side = '';
          for (const q0 of T.raw) {
            const q = ink(q0, T.fs);
            const d = {left: B.l - q.l, right: q.r - B.r, top: B.t - q.t, bottom: q.b - B.b};
            for (const k in d) if (d[k] > worst) { worst = d[k]; side = k; }
          }
          if (worst > 1) {
            report('spill', T.el, union(T.raw), {by: Math.round(worst), side, box2: other(a, B)});
            break;
          }
        }
        if (s.position === 'fixed') break;
      }
    }

    // ---- cut and ellipsis: text clipped by a box that hides what doesn't fit
    // Does the browser draw an ellipsis here? Only when the text's own block clips it and asks for one (an
    // ellipsis set further out, past another block, draws nothing: the text is just cut).
    function shortened(el) {
      let a = el;
      while (a && (S(a).display === 'inline' || S(a).display === 'contents')) a = a.parentElement;
      if (!a) return false;
      const s = S(a);
      if (s.webkitLineClamp && s.webkitLineClamp !== 'none' && s.webkitLineClamp !== '0') return true;
      return s.textOverflow === 'ellipsis' && s.overflowX !== 'visible';
    }
    // A box that scrolls up and down, inside the one that hides and no taller: a line past its top or bottom is
    // reached by scrolling (a list in a fixed-height calendar), not cut. Sideways it still counts: a tab bar or a
    // list that has to be swiped sideways to read hides words a person doesn't know are there.
    const reached = (chain, c, ax) => ax === 'y' && chain.slice(chain.indexOf(c) + 1).some(s => /auto|scroll/.test(s.y)
      && s.b.t >= c.b.t - 1 && s.b.b <= c.b.b + 1);
    for (const T of texts) {
      if (T.icon) continue;
      const hard = T.chain.filter(c => ((c.x === 'hidden' || c.x === 'clip') && !reached(T.chain, c, 'x'))
                                    || ((c.y === 'hidden' || c.y === 'clip') && !reached(T.chain, c, 'y')));
      if (!hard.length) continue;
      let partial = 0, hidden = 0, seen = 0, by = null, amount = 0;
      for (const q0 of T.raw) {
        const q = ink(q0, T.fs);
        let state = 'in';
        for (const c of hard) {
          if ((c.x === 'hidden' || c.x === 'clip') && !reached(T.chain, c, 'x')) {
            if (q.r <= c.b.l + 1 || q.l >= c.b.r - 1) { state = 'out'; break; }
            const o = Math.max(c.b.l - q.l, q.r - c.b.r);
            if (o > 1) { state = 'part'; by = by || c; amount = Math.max(amount, o); }
          }
          if ((c.y === 'hidden' || c.y === 'clip') && !reached(T.chain, c, 'y')) {
            if (q.b <= c.b.t + 1 || q.t >= c.b.b - 1) { state = 'out'; break; }
            const o = Math.max(c.b.t - q.t, q.b - c.b.b);
            if (o > 1) { state = 'part'; by = by || c; amount = Math.max(amount, o); }
          }
        }
        if (state === 'out') hidden++; else { seen++; if (state === 'part') partial++; }
      }
      if (partial) {
        const ell = shortened(T.el);
        report(ell ? 'ellipsis' : 'cut', T.el, union(T.raw), {by: Math.round(amount), box2: other(by.el, R(by.el)),
               detail: ell ? 'shortened with an ellipsis' : `${Math.round(amount)} px cut off`});
      } else if (hidden && seen) {
        const c = hard[hard.length - 1];
        report('ellipsis', T.el, union(T.raw), {box2: other(c.el, R(c.el)), detail: `${hidden} of ${hidden + seen} lines hidden`});
      }
    }

    // ---- cut: a one-line box whose words are wider than it (an <input>, which can't wrap: a select box's picked
    // choice is drawn in one now). Its end is hidden and nothing shows that it is.
    for (const el of doc.querySelectorAll('input')) {
      const type = (el.getAttribute('type') || 'text').toLowerCase();
      if (!['text', 'search'].includes(type) || !el.value || skipped(el) || !shown(el)) continue;
      const B = R(el);
      if (B.r - B.l < 2 || B.b - B.t < 2) continue;
      const over = el.scrollWidth - el.clientWidth;
      if (over > 1) report('cut', el, B, {text: clean(el.value).slice(0, 60), by: over,
                                          detail: `${over} px of the box's words cut off (an input can't wrap)`});
    }

    // ---- midword: a word of letters split across two lines
    const WORD = /[\p{L}\p{N}]+(?:['\u2019][\p{L}\p{N}]+)*/gu;
    for (const T of texts) {
      if (T.icon || T.raw.length < 2) continue;
      const tops = T.raw.map(q => q.t);
      if (Math.max(...tops) - Math.min(...tops) < T.fs * 0.5) continue;
      const data = T.n.data;
      const split = [];
      WORD.lastIndex = 0;
      for (let m = WORD.exec(data); m; m = WORD.exec(data)) {
        if (m[0].length < 2) continue;
        rng.setStart(T.n, m.index); rng.setEnd(T.n, m.index + m[0].length);
        const rs = Array.from(rng.getClientRects()).filter(q => q.width >= 0.5);
        if (rs.length < 2) continue;
        const ts = rs.map(q => q.top);
        if (Math.max(...ts) - Math.min(...ts) < T.fs * 0.5) continue;
        // where it breaks: the first letter on the next line
        let cut = 0;
        const top0 = rs[0].top;
        for (let i = 1; i < m[0].length; i++) {
          rng.setStart(T.n, m.index + i); rng.setEnd(T.n, m.index + i + 1);
          const r = rng.getBoundingClientRect();
          if (r.width > 0 && r.top - top0 > T.fs * 0.5) { cut = i; break; }
        }
        split.push(cut ? m[0].slice(0, cut) + '|' + m[0].slice(cut) : m[0]);
        if (split.length >= 4) break;
      }
      if (split.length) {
        const hy = T.s.hyphens === 'auto' ? ' (hyphens: auto)' : '';
        report('midword', T.el, union(T.raw), {words: split, detail: split.join(', ') + hy});
      }
    }

    // ---- overlap: text over another element's text or box, neither inside the other, in the same layer
    const obs = [];
    const all = doc.body.getElementsByTagName('*');
    for (const el of all) {
      if (skipped(el)) continue;
      const tn = el.tagName.toUpperCase();
      const media = ['IMG', 'CANVAS', 'IFRAME', 'VIDEO', 'INPUT'].includes(tn);
      if (!media && !holds.has(el)) continue;
      // A table's cells are the grid itself, not something drawn on it: a booking that spans days crosses
      // them by design (text past its own cell is a spill, found above).
      if (tn === 'TD' || tn === 'TH') continue;
      if (isPage(el)) continue;
      const s = S(el);
      if (s.display === 'contents' || s.display === 'inline' || s.display === 'none') continue;
      if (!media && !paint(el).any) continue;
      const r = R(el);
      if (r.r - r.l < 6 || r.b - r.t < 6 || !shown(el)) continue;
      const lay = layer(el);
      const v = clipTo(r, outer(el), lay);
      if (v) obs.push({el, v, lay, text: false});
    }
    for (const T of texts) T.vis.forEach(v => { if (v) obs.push({el: T.el, v, lay: T.lay, text: true}); });
    out.obstacles = (out.obstacles || 0) + obs.length;
    const CELL = 160, G = new Map();
    const cells = (q, fn) => { for (let gx = Math.floor(q.l / CELL); gx <= Math.floor(q.r / CELL); gx++)
                                 for (let gy = Math.floor(q.t / CELL); gy <= Math.floor(q.b / CELL); gy++) fn(gx + ',' + gy); };
    obs.forEach((o, i) => cells(o.v, k => { let a = G.get(k); if (!a) G.set(k, a = []); a.push(i); }));
    const unit = el => { for (let a = el; a && a !== doc.body; a = a.parentElement) if (!isPage(a) && paint(a).any && S(a).display !== 'inline') return a; return el; };
    const pairs = new Set();
    // Streamlit's own count of characters ("0/120") sits inside its input box by design.
    const WIDGET = '[data-testid="stTextInput"], [data-testid="stTextArea"], [data-testid="stNumberInput"], [data-testid="stChatInput"]';
    const ownCount = (el, o) => { const c = el.closest('[data-testid="InputInstructions"]'), w = c && c.closest(WIDGET);
                                  return !!(w && w.contains(o)); };
    for (const T of texts) {
      const tu = unit(T.el);
      T.vis.forEach(v => {
        if (!v) return;
        const q = ink(v, T.fs);
        const shrunk = {l: q.l + 1, t: q.t + 0.5, r: q.r - 1, b: q.b - 0.5};
        if (shrunk.r <= shrunk.l || shrunk.b <= shrunk.t) return;
        const cand = new Set();
        cells(shrunk, k => (G.get(k) || []).forEach(i => cand.add(i)));
        for (const i of cand) {
          const O = obs[i];
          if (O.el === T.el || O.lay !== T.lay || O.el.contains(T.el) || T.el.contains(O.el)) continue;
          if (ownCount(T.el, O.el) || ownCount(O.el, T.el)) continue;
          let ov = O.v;
          if (O.text) { const oq = ink(O.v, px(S(O.el).fontSize) || 14); ov = {l: oq.l + 1, t: oq.t + 0.5, r: oq.r - 1, b: oq.b - 0.5}; }
          const x = isect(shrunk, ov);
          if (!x || x.r - x.l <= 1.5 || x.b - x.t <= 1.5) continue;
          // One finding per pair of cards (or of elements, inside one card), whichever side it's seen from.
          const ou = O.text ? unit(O.el) : O.el;
          const sameUnit = ou === tu || ou.contains(tu) || tu.contains(ou);
          const a = tag(sameUnit ? T.el : tu), b = tag(sameUnit ? O.el : ou), key = a < b ? a + '/' + b : b + '/' + a;
          if (pairs.has(key)) continue;
          pairs.add(key);
          report('overlap', T.el, union(T.raw.filter((_, j) => T.vis[j])), {other: other(O.el, O.v),
                 detail: `${Math.round(x.r - x.l)}x${Math.round(x.b - x.t)} px over ${O.text ? 'text' : 'a box'}`});
        }
      });
    }

    // ---- uneven: same-kind tiles or cards side by side whose heights differ
    const cardLike = el => { const p = paint(el); if (!p.any || !holds.has(el)) return false; const r = R(el); return (r.b - r.t) >= 24 && (r.r - r.l) >= 40; };
    const kids = el => Array.from(el.children).filter(k => !skipped(k) && shown(k) && R(k).r - R(k).l > 1
                                                            && S(k).position !== 'absolute' && S(k).position !== 'fixed');
    function primary(el, depth) {
      if (cardLike(el)) return el;
      if (depth >= 6) return null;
      const k = kids(el);
      return k.length === 1 ? primary(k[0], depth + 1) : null;
    }
    for (const C of all) {
      const s = S(C);
      const flexRow = (s.display === 'flex' || s.display === 'inline-flex') && s.flexDirection.startsWith('row');
      if (!flexRow && s.display !== 'grid' && s.display !== 'inline-grid') continue;
      if (skipped(C) || !shown(C)) continue;
      const ks = kids(C);
      if (ks.length < 2) continue;
      const cards = ks.map(k => primary(k, 0)).filter(Boolean);
      if (cards.length < 2) continue;
      const groups = new Map();
      for (const c of cards) {
        const kind = c.tagName + '|' + (c.getAttribute('data-testid') || '') + '|' + Array.from(c.classList).filter(x => /^(rb-|fc-)/.test(x)).sort().join('.');
        const r = R(c);
        let rows = groups.get(kind); if (!rows) groups.set(kind, rows = []);
        let row = rows.find(w => Math.abs(w.top - r.t) <= 3);
        if (!row) rows.push(row = {top: r.t, items: []});
        row.items.push({c, h: r.b - r.t});
      }
      for (const rows of groups.values()) for (const row of rows) {
        if (row.items.length < 2) continue;
        row.items.sort((a, b) => b.h - a.h);
        const tall = row.items[0], low = row.items[row.items.length - 1];
        if (tall.h - low.h > 4) report('uneven', tall.c, R(tall.c), {by: Math.round(tall.h - low.h), other: other(low.c, R(low.c)),
               detail: `${Math.round(tall.h)} px tall beside ${Math.round(low.h)} px (${row.items.length} in the row)`});
      }
    }

    // ---- torn: a bar of joined options (a segmented control) wrapped onto more rows with an open edge where a row
    // ends: the row's last option has square corners on its outer side, or the next row's first option does.
    const squareSide = (b, side) => px(S(b)['borderTop' + side + 'Radius']) < 2 && px(S(b)['borderBottom' + side + 'Radius']) < 2;
    for (const G of doc.querySelectorAll('[data-testid="stButtonGroup"] > div')) {
      if (skipped(G) || !shown(G)) continue;
      const bs = Array.from(G.children).filter(b => b.tagName === 'BUTTON' && b.getAttribute('data-variant') === 'segmented_control'
                                                   && shown(b));
      if (bs.length < 2) continue;
      const rows = [];
      for (const b of bs) {
        const r = R(b);
        let row = rows.find(w => Math.abs(w.top - r.t) <= 3);
        if (!row) rows.push(row = {top: r.t, items: []});
        row.items.push(b);
      }
      for (let i = 0; i + 1 < rows.length; i++) {
        const end = rows[i].items[rows[i].items.length - 1], next = rows[i + 1].items[0];
        if (squareSide(end, 'Right') || squareSide(next, 'Left')) {
          report('torn', next, R(next), {other: other(end, R(end)),
                 detail: `${bs.length} options in one bar split over ${rows.length} rows with an open edge`});
          break;
        }
      }
    }

    // ---- sideways: the page wider than the screen (the page itself, not a frame)
    if (!frame) {
      out.toasts = doc.querySelectorAll('[data-testid="stToast"]').length;
      const de = doc.documentElement;
      const sw = Math.max(de.scrollWidth, doc.body.scrollWidth);
      const main = doc.querySelector('[data-testid="stMain"]');
      // The page's right edge: the screen's, or the main area's inside its scroll bar (Streamlit scrolls that).
      let edge = Math.min(VW, de.clientWidth || VW);
      if (main) { const mr = R(main); edge = Math.min(edge, mr.l + main.clientLeft + main.clientWidth); }
      const scrolls = main && /auto|scroll/.test(S(main).overflowX);
      const extra = Math.max(sw - (de.clientWidth || VW), scrolls ? main.scrollWidth - main.clientWidth : 0);
      const findWide = seen => {
        const wide = [];
        for (const el of all) {
          if (skipped(el) || isPage(el) || layer(el) !== 'root') continue;
          const r = R(el);
          if (r.r <= edge + 1 || (seen && (r.r - r.l < 2 || !shown(el)))) continue;
          if (main && !main.contains(el) && r.r <= VW + 1) continue;  // the header, not the scrolled page
          if (outer(el).some(c => !isPage(c.el) && c.x !== 'visible')) continue;  // inside its own sideways scroller
          if (wide.some(w => w.contains(el))) continue;
          wide.push(el);
          if (wide.length >= 3) break;
        }
        return wide;
      };
      // Something seen first; else whatever makes the page wider though it can't be seen (words for screen
      // readers only, a 1 px box placed outside the box that scrolls).
      let wide = findWide(true), unseen = false;
      if (!wide.length && extra > 1) { wide = findWide(false); unseen = wide.length > 0; }
      if (extra > 1 || wide.length) {
        const el = wide[0] || doc.body;
        const r = R(el), by = Math.round(Math.max(extra, r.r - edge));
        report('sideways', el, {l: Math.max(0, r.l), t: Math.max(0, r.t), r: Math.min(r.r, VW + 400), b: Math.min(r.b, r.t + 300)},
               {by, detail: `${by} px wider than the page, so it scrolls sideways` + (unseen ? ' (by something not shown: ' +
                 el.tagName.toLowerCase() + (el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\s+/).join('.') : '') +
                 ' at ' + Math.round(r.l) + '–' + Math.round(r.r) + ' px)' : '')});
      }
    }

    // ---- same-origin frames (the calendar)
    for (const f of doc.querySelectorAll('iframe')) {
      if (skipped(f) || !shown(f)) continue;
      let d = null;
      try { d = f.contentDocument; } catch (e) { d = null; }
      if (!d || !d.body) continue;
      const fr = R(f), fs = S(f);
      const inner = {x: fr.l + px(fs.borderLeftWidth) + px(fs.paddingLeft), y: fr.t + px(fs.borderTopWidth) + px(fs.paddingTop)};
      const clip = clipTo({l: inner.x, t: inner.y, r: inner.x + f.clientWidth, b: inner.y + f.clientHeight}, outer(f), layer(f));
      if (!clip) continue;
      out.frames++;
      const fd = describe(f);
      scanDoc(d, inner, clip, (frame ? frame + ' > ' : '') + (fd.key || fd.path[0] || 'iframe') + (f.title ? ` [${f.title}]` : ''));
    }
  }

  scanDoc(document, {x: 0, y: 0}, null, '');
  out.ms = Math.round(performance.now() - t0);
  return out;
})
"""

# Marks a finding (magenta) and what it collides with (blue), scrolls it into view and returns the region to
# capture; SHOT_CLEAN_JS removes the marks.
SHOT_JS = r"""
((f) => {
  function find(ref) {
    if (!ref) return null;
    const e = document.querySelector('[data-lc="' + ref + '"]');
    if (e) return {e, fr: null};
    for (const fr of document.querySelectorAll('iframe')) {
      try { const d = fr.contentDocument, x = d && d.querySelector('[data-lc="' + ref + '"]'); if (x) return {e: x, fr}; } catch (err) {}
    }
    return null;
  }
  const at = x => { const r = x.e.getBoundingClientRect(); let ox = 0, oy = 0;
    if (x.fr) { const q = x.fr.getBoundingClientRect(); ox = q.left + x.fr.clientLeft; oy = q.top + x.fr.clientTop; }
    return {l: r.left + ox, t: r.top + oy}; };
  const a = find(f.ref);
  if (!a) return null;
  // Up and down only: what scrolls sideways stays where the person would see it. Every scroller moved here
  // goes back where it was afterwards (SHOT_CLEAN_JS), so the next look sees the page as it was.
  const xs = [];
  for (let e = a.e; e; ) {
    xs.push([e, e.scrollLeft, e.scrollTop]);
    if (e.parentElement) { e = e.parentElement; continue; }
    const d = e.ownerDocument, se = d && d.scrollingElement;
    if (se) xs.push([se, se.scrollLeft, se.scrollTop]);
    e = d && d.defaultView ? d.defaultView.frameElement : null;
  }
  window.__lcSaved = xs;
  a.e.scrollIntoView({block: 'center', inline: 'nearest'});
  if (a.fr) {
    // A frame's page doesn't scroll this one: bring the text itself (not the whole frame, which may be taller
    // than the screen) to the middle, with the scrollers around the frame.
    let left = at(a).t + f.rel.dy + f.rel.h / 2 - innerHeight / 2;
    for (let s = a.fr.parentElement; s && Math.abs(left) > 1; s = s.parentElement) {
      if (s.scrollHeight > s.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(s).overflowY)) {
        const was = s.scrollTop; s.scrollTop = was + left; left -= s.scrollTop - was; }
    }
    if (Math.abs(left) > 1) window.scrollBy(0, left);
  }
  for (const [e, x] of xs) if (e.scrollLeft !== x) e.scrollLeft = x;
  const p = at(a);
  const marks = [{l: p.l + f.rel.dx, t: p.t + f.rel.dy, w: f.rel.w, h: f.rel.h, c: '#E6007E', s: 'solid'}];
  const b = f.ref2 ? find(f.ref2) : null;
  if (b) { const q = at(b); marks.push({l: q.l + f.rel2.dx, t: q.t + f.rel2.dy, w: f.rel2.w, h: f.rel2.h, c: '#0091FF', s: 'dashed'}); }
  const host = document.createElement('div');
  host.id = 'lc-marks';
  for (const m of marks) {
    const d = document.createElement('div');
    d.style.cssText = `position:fixed;left:${m.l - 3}px;top:${m.t - 3}px;width:${m.w + 6}px;height:${m.h + 6}px;` +
      `border:2px ${m.s} ${m.c};border-radius:3px;pointer-events:none;z-index:2147483647;box-sizing:border-box;`;
    host.appendChild(d);
  }
  document.body.appendChild(host);
  const m0 = marks[0];
  let l = Math.min(...marks.map(m => m.l)) - f.pad, t = Math.min(...marks.map(m => m.t)) - f.pad;
  let r = Math.max(...marks.map(m => m.l + m.w)) + f.pad, btm = Math.max(...marks.map(m => m.t + m.h)) + f.pad;
  if (r - l > f.maxw) { const c = m0.l + m0.w / 2; l = c - f.maxw / 2; r = c + f.maxw / 2; }
  if (btm - t > f.maxh) { const c = m0.t + m0.h / 2; t = c - f.maxh / 2; btm = c + f.maxh / 2; }
  // Enough around it to see where on the page it is.
  if (r - l < f.minw) { const c = (l + r) / 2; l = c - f.minw / 2; r = c + f.minw / 2; }
  if (btm - t < f.minh) { const c = (t + btm) / 2; t = c - f.minh / 2; btm = c + f.minh / 2; }
  if (l < 0) { r -= l; l = 0; } if (t < 0) { btm -= t; t = 0; }
  if (r > innerWidth) { l -= r - innerWidth; r = innerWidth; } if (btm > innerHeight) { t -= btm - innerHeight; btm = innerHeight; }
  l = Math.max(0, l); t = Math.max(0, t); r = Math.min(innerWidth, r); btm = Math.min(innerHeight, btm);
  if (r - l < 4 || btm - t < 4) return null;
  return {x: l + scrollX, y: t + scrollY, width: r - l, height: btm - t};
})
"""
SHOT_CLEAN_JS = r"""
(() => {
  const h = document.getElementById('lc-marks');
  if (h) h.remove();
  for (const [e, x, y] of (window.__lcSaved || []).slice().reverse()) {
    try { if (e.scrollTop !== y) e.scrollTop = y; if (e.scrollLeft !== x) e.scrollLeft = x; } catch (err) {}
  }
  window.__lcSaved = null;
  return true;
})()
"""

# The pointer, in steps the check drives with the browser's own mouse between them (Page.cursor_check): start (what
# to point at: a few of each kind of button, field, label, element with a role and board row in the page and any open
# pop-up, and of the calendar's events and days in its frame, greyed-out ones first), aim (one of them scrolled into
# view: where its middle is, and how everything around it looks before the pointer comes), read (what the pointer
# shows there, and what changed under it; every scroller back where it was) and end (the page as it was). A finding
# keeps a data-lc mark ("c1", ...) for its screenshot.
CURSOR_JS = r"""
((cmd) => {
  const S = window.__lcCur = window.__lcCur || {};
  // What a click opens: in the page, and in the calendar's frame also an event, "+ N more", a day in Month (its
  // dateClick) and a day's or a week's name (navLinks). Anything in a BaseWeb widget (a select box) opens too, and
  // a chart's marks (Home's timeline opens a booking's Details).
  const CLICK = 'button, a[href], [data-rb-open], input, select, textarea, label, summary, [data-baseweb], .vega-embed, ' +
    '[role="button"], [role="tab"], [role="link"], [role="menuitem"], [role="menuitemradio"], [role="menuitemcheckbox"], ' +
    '[role="option"], [role="checkbox"], [role="radio"], [role="switch"], [role="slider"], [role="combobox"], ' +
    '[role="spinbutton"], [role="searchbox"], [role="textbox"], [role="treeitem"]';
  const FC_CLICK = '.fc-event, .fc-more-link, .fc-timegrid-more-link, .fc-dayGridMonth-view .fc-daygrid-day, [data-navlink]';
  const PICK_PLAIN = 'button, input, label, select, textarea, summary, a[href], [data-rb-open], [aria-disabled="true"], ' +
    '[data-disabled]:not([data-disabled="false"]), .rb-board tbody tr';
  const PICK = PICK_PLAIN + ', [role]';
  const FC_PICK = '.fc-event, .fc-daygrid-day, .fc-more-link, .fc-timegrid-more-link, .fc-list-event, .fc-col-header-cell';
  // Roles that only hold or describe other things: never pointed at for their role alone.
  const HOLDERS = new Set(['presentation', 'none', 'region', 'tabpanel', 'dialog', 'alertdialog', 'document', 'main',
    'navigation', 'group', 'img', 'tooltip', 'status', 'alert', 'log', 'table', 'rowgroup', 'row', 'cell', 'gridcell',
    'columnheader', 'rowheader', 'grid', 'treegrid', 'list', 'listitem', 'listbox', 'separator', 'progressbar',
    'radiogroup', 'tablist', 'toolbar', 'menu', 'menubar', 'heading', 'note', 'figure', 'article', 'complementary',
    'banner', 'contentinfo', 'form', 'search', 'application', 'feed', 'math', 'term', 'definition', 'timer', 'marquee',
    'directory', 'tree', 'generic', 'paragraph', 'code', 'emphasis', 'strong', 'blockquote', 'caption', 'meter']);
  const clean = s => (s || '').replace(/\s+/g, ' ').trim();
  const css = el => el.ownerDocument.defaultView.getComputedStyle(el);
  const inFrame = el => el.ownerDocument !== document;
  function off(doc) {  // where a frame's page starts in this one
    let x = 0, y = 0;
    for (let w = doc.defaultView; w && w.frameElement; w = w.parent) {
      const f = w.frameElement, r = f.getBoundingClientRect(), s = w.parent.getComputedStyle(f);
      x += r.left + f.clientLeft + (parseFloat(s.paddingLeft) || 0);
      y += r.top + f.clientTop + (parseFloat(s.paddingTop) || 0);
    }
    return {x, y};
  }
  function deepAt(x, y) {  // what is under the pointer, inside a frame too
    let doc = document, el = doc.elementFromPoint(x, y), ox = 0, oy = 0;
    while (el && el.tagName === 'IFRAME') {
      let d = null;
      try { d = el.contentDocument; } catch (e) { d = null; }
      if (!d) break;
      const r = el.getBoundingClientRect(), s = css(el);
      ox += r.left + el.clientLeft + (parseFloat(s.paddingLeft) || 0);
      oy += r.top + el.clientTop + (parseFloat(s.paddingTop) || 0);
      doc = d;
      el = d.elementFromPoint(x - ox, y - oy);
    }
    return el;
  }
  const clickSel = el => inFrame(el) ? CLICK + ', ' + FC_CLICK : CLICK;
  const isIn = el => !!el.closest(clickSel(el));                       // it is, or is inside, something that opens
  const holds = el => isIn(el) || !!el.querySelector(clickSel(el));    // ... or holds one (a row with its booking)
  function greyed(el) {
    return !!(el.disabled || el.getAttribute('aria-disabled') === 'true'
              || (el.hasAttribute('data-disabled') && el.getAttribute('data-disabled') !== 'false')
              || el.querySelector('button:disabled, input:disabled, [aria-disabled="true"]'));
  }
  function frameName(doc) {
    const f = doc.defaultView && doc.defaultView.frameElement;
    if (!f) return '';
    const d = describe(f);
    return (d.frame ? d.frame + ' > ' : '') + (d.key || d.path[0] || 'iframe') + (f.title ? ` [${f.title}]` : '');
  }
  function describe(el) {  // as the detector describes a finding's element
    let key = '';
    const path = [];
    for (let a = el; a && a.nodeType === 1; a = a.parentElement) {
      if (!key) for (const c of a.classList) if (c.startsWith('st-key-')) { key = c; break; }
      const id = a.getAttribute('data-testid');
      if (id && path.length < 6 && path[path.length - 1] !== id) path.push(id);
      if (key && path.length >= 6) break;
    }
    const own = Array.from(el.classList).filter(c => /^(rb-|fc-|tv-)/.test(c)).slice(0, 3).join('.');
    let near = '';
    if (!own) for (let a = el.parentElement; a && !near; a = a.parentElement) {
      const c = Array.from(a.classList).filter(c => /^(rb-|fc-|tv-)/.test(c)).slice(0, 2).join('.');
      if (c) near = c;
    }
    return {key, path, cls: own, near, tag: el.tagName.toLowerCase(), frame: frameName(el.ownerDocument)};
  }
  function kindOf(el) {  // one kind of thing to point at: a few of each are enough
    let key = '';
    for (let a = el; a && !key; a = a.parentElement) for (const c of a.classList) if (c.startsWith('st-key-')) { key = c; break; }
    const t = el.closest('[data-testid]');
    return [frameName(el.ownerDocument), el.tagName, el.getAttribute('role') || '', t ? t.getAttribute('data-testid') : '',
            Array.from(el.classList).filter(c => /^(rb-|fc-|tv-)/.test(c)).sort().join('.'),
            key.replace(/[0-9a-f]{6,}/g, '#').replace(/\d+/g, '#'), greyed(el) ? 'greyed' : ''].join('|');
  }
  // How a thing looks where a highlight shows: background, border (the sides it has), shadow, shade (a filter).
  function look(el) {
    const s = css(el);
    let border = '';
    for (const side of ['Top', 'Right', 'Bottom', 'Left'])
      if (parseFloat(s['border' + side + 'Width']) > 0) border += s['border' + side + 'Color'] + ' ';
    return {background: s.backgroundColor + ' ' + s.backgroundImage, border, shadow: s.boxShadow, shade: s.filter};
  }
  const diff = (a, b) => Object.keys(a).filter(k => a[k] !== b[k]);
  function finding(kind, el, picked, detail) {
    const r = el.getBoundingClientRect(), o = off(el.ownerDocument);
    let ref = el.getAttribute('data-lc');
    if (!ref) { ref = 'c' + (++S.n); el.setAttribute('data-lc', ref); }
    const text = clean(el.textContent) || clean(el.getAttribute('aria-label')) || clean(picked.textContent);
    return Object.assign({kind, sev: S.sev[kind], text: text.slice(0, 60)}, describe(el),
      {box: {x: Math.round(r.left + o.x), y: Math.round(r.top + o.y), w: Math.round(r.width), h: Math.round(r.height)},
       ref, rel: {dx: 0, dy: 0, w: r.width, h: r.height}, detail});
  }

  if (cmd.op === 'start') {
    const SKIP = new Set(cmd.skip || []);
    Object.assign(S, {items: [], n: 0, sev: cmd.sev, styles: [], cur: null, saved: null, reported: new Set(), docs: [],
                      tips: new Set()});
    function shown(el) {
      try { if (!el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) return false; } catch (e) {}
      const r = el.getBoundingClientRect();
      if (r.width < 4 || r.height < 4) return false;
      for (let a = el; a; a = a.parentElement)
        if (SKIP.has(a.getAttribute('data-testid') || '') || a.getAttribute('role') === 'tooltip' || (a.id || '').startsWith('lc-'))
          return false;
      return true;
    }
    // A highlight shows at once (no fading in): what the pointer changes is read the moment it arrives.
    const still = doc => {
      if (!S.docs.includes(doc)) {
        S.docs.push(doc);
        const tip = doc.getElementById('vg-tooltip-element');  // a chart's hover box, there before the step
        if (tip) S.tips.add(tip);
      }
      if (doc.getElementById('lc-cursor-style')) return;
      const st = doc.createElement('style');
      st.id = 'lc-cursor-style';
      st.textContent = '*, *::before, *::after { transition: none !important; }';
      (doc.head || doc.body).appendChild(st);
      S.styles.push(st);
    };
    still(document);
    const roots = [], groups = new Map();
    const main = document.querySelector('[data-testid="stMain"]');
    if (main) roots.push(main);
    for (const d of document.querySelectorAll('[role="dialog"], [data-baseweb="popover"]'))
      if (!roots.some(r => r.contains(d))) roots.push(d);
    const take = el => {
      const role = el.getAttribute('role');
      if (role && HOLDERS.has(role) && !el.matches(inFrame(el) ? PICK_PLAIN + ', ' + FC_PICK : PICK_PLAIN)) return;
      if (!shown(el)) return;
      const k = kindOf(el);
      let g = groups.get(k);
      if (!g) groups.set(k, g = []);
      g.push(el);
    };
    for (const root of roots) {
      for (const el of root.querySelectorAll(PICK)) take(el);
      for (const f of root.querySelectorAll('iframe')) {
        let d = null;
        try { d = f.contentDocument; } catch (e) { d = null; }
        if (!d || !d.body || !shown(f)) continue;
        still(d);
        for (const el of d.querySelectorAll(PICK + ', ' + FC_PICK)) take(el);
      }
    }
    // A few of each kind, greyed-out kinds first (where the red pointer showed), then in the page's order.
    const kinds = Array.from(groups.entries()).map(([k, els]) => ({greyed: k.endsWith('|greyed'),
                                                                els: cmd.per > 0 ? els.slice(0, cmd.per) : els}));
    kinds.sort((a, b) => b.greyed - a.greyed);
    for (const g of kinds) for (const el of g.els) if (S.items.length < (cmd.cap || 150)) S.items.push(el);
    return S.items.length;
  }

  function back() {  // every scroller the last aim moved, back where it was
    for (const [e, x, y] of (S.saved || []).slice().reverse()) {
      try { if (e.scrollTop !== y) e.scrollTop = y; if (e.scrollLeft !== x) e.scrollLeft = x; } catch (err) {}
    }
    S.saved = null;
  }
  function aim(i) {  // one of them scrolled into view: where its middle is, and how all around it looks before the pointer
    back();  // aimed again (the pointer rested first): from where every scroller was before the last aim
    S.cur = null;
    const el = S.items[i];
    if (!el || !el.isConnected) return null;
    const doc = el.ownerDocument;
    // Every scroller from it out to the page, to put back after the look.
    const saved = [];
    for (let e = el; e; ) {
      saved.push([e, e.scrollLeft, e.scrollTop]);
      if (e.parentElement) { e = e.parentElement; continue; }
      const d = e.ownerDocument, se = d && d.scrollingElement;
      if (se) saved.push([se, se.scrollLeft, se.scrollTop]);
      e = d && d.defaultView ? d.defaultView.frameElement : null;
    }
    S.saved = saved;
    el.scrollIntoView({block: 'center', inline: 'nearest'});
    if (doc !== document) {
      // A frame's page doesn't scroll this one: bring the element to the middle with the scrollers around the frame.
      const o = off(doc), q = el.getBoundingClientRect();
      let left = o.y + q.top + q.height / 2 - innerHeight / 2;
      for (let s = doc.defaultView.frameElement.parentElement; s && Math.abs(left) > 1; s = s.parentElement) {
        if (s.scrollHeight > s.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(s).overflowY)) {
          const was = s.scrollTop; s.scrollTop = was + left; left -= s.scrollTop - was; }
      }
      if (Math.abs(left) > 1) window.scrollBy(0, left);
    }
    const o = off(doc), fr = doc === document ? null : doc.defaultView.frameElement.getBoundingClientRect();
    let box = null;
    for (const q of el.getClientRects()) {
      let l = Math.max(q.left + o.x, 0), t = Math.max(q.top + o.y, 0);
      let r = Math.min(q.right + o.x, innerWidth), b = Math.min(q.bottom + o.y, innerHeight);
      if (fr) { l = Math.max(l, fr.left); t = Math.max(t, fr.top); r = Math.min(r, fr.right); b = Math.min(b, fr.bottom); }
      if (r - l >= 4 && b - t >= 4) { box = {l, t, r, b}; break; }
    }
    if (!box) { back(); return null; }
    const x = Math.round((box.l + box.r) / 2), y = Math.round((box.t + box.b) / 2);
    const hit = deepAt(x, y);
    if (!hit || !(hit === el || el.contains(hit))) { back(); return null; }  // something else is on top there
    // How it and what's around it look before the pointer comes: the element under it and what holds it, out to its
    // Streamlit element (or the frame's page), and what those hold, nearest first (a row's other cells light up too).
    const watch = [], have = new Set();
    const keep = e => { if (!have.has(e) && watch.length < 400) { have.add(e); watch.push({e, s: look(e)}); } };
    let top = hit;
    for (let a = hit, n = 0; a && n < 12; a = a.parentElement, n++) {
      keep(a);
      top = a;
      if (a === a.ownerDocument.body || a.matches('[data-testid="stElementContainer"], [role="dialog"]')) break;
    }
    for (let a = hit; a && watch.length < 400; a = a.parentElement) {
      const w = a.ownerDocument.createTreeWalker(a, 1);
      for (let e = w.nextNode(); e && watch.length < 400; e = w.nextNode()) keep(e);
      if (a === top) break;
    }
    S.cur = {el, x, y, watch};
    // Where the pointer still is (the last thing pointed at) lights up what it is over: a look taken under it isn't a
    // look before it, so then the check rests the pointer and aims again.
    const now = new Set(document.querySelectorAll(':hover'));
    for (const f of document.querySelectorAll('iframe')) {
      try { const d = f.contentDocument; if (d) d.querySelectorAll(':hover').forEach(e => now.add(e)); } catch (e) {}
    }
    return {x, y, dirty: watch.some(w => now.has(w.e))};
  }

  function read() {  // what the pointer shows where it is, and what changed under it; every scroller back
    const c = S.cur, out = [];
    if (!c) return out;
    try {
      const under = deepAt(c.x, c.y);
      const pointer = under ? css(under).cursor : '';
      if (pointer === 'not-allowed' && !S.reported.has(under)) {
        S.reported.add(under);
        out.push(finding('cursor', under, c.el, 'the pointer turns to the red "not allowed" sign over it'));
      }
      const changed = [], what = new Set();
      for (const w of c.watch) {
        if (!w.e.isConnected) continue;
        const d = diff(w.s, look(w.e));
        if (d.length) { changed.push(w.e); d.forEach(k => what.add(k)); }
      }
      if (changed.length) {
        // What lights up: the smallest thing holding all that changed. Fine when it opens something.
        let owner = changed[0];
        for (const e of changed.slice(1)) while (owner && !owner.contains(e)) owner = owner.parentElement;
        if (owner && !holds(owner) && !S.reported.has(owner)) {
          S.reported.add(owner);
          const words = Array.from(what);
          out.push(finding('hover', owner, c.el, `its ${words.length > 1 ? words.slice(0, -1).join(', ') + ' and ' +
            words[words.length - 1] : words[0]} change${words.length > 1 ? '' : 's'} under the pointer, but nothing in it opens`));
        }
      } else if (pointer === 'pointer' && under && !isIn(under) && !S.reported.has(under)) {
        S.reported.add(under);
        out.push(finding('hover', under, c.el, 'the pointer turns to a hand over it, but nothing here opens'));
      }
    } finally {
      back();
      S.cur = null;
    }
    return out;
  }

  if (cmd.op === 'step') {  // the look where the pointer is (read), then the next thing to point at (aim)
    const found = cmd.read ? read() : [];
    return {found, aim: cmd.next === null || cmd.next === undefined ? null : aim(cmd.next)};
  }

  if (cmd.op === 'end') {
    back();
    for (const st of S.styles || []) st.remove();
    // A chart's hover box (Vega's tooltip, made the first time the pointer is over a mark) stays in the page with its
    // words once hidden: one the step made goes as it came (the chart makes it again on the next hover).
    for (const d of S.docs || []) {
      const tip = d.getElementById('vg-tooltip-element');
      if (tip && !(S.tips && S.tips.has(tip))) tip.remove();
    }
    Object.assign(S, {items: [], styles: [], cur: null, docs: [], tips: new Set()});
    return true;
  }
  return null;
})
"""


# Target size (WCAG 2.2, 2.5.8 at AA): every thing a click or tap opens is at least 24 by 24 CSS pixels, unless it sits
# in a line of text (a link in a sentence) or has room around it (a 24-pixel circle on its middle touches no other
# target and no other small target's circle). A disabled control isn't a target; an input inside its label (a check
# box) is measured by its label, a select box's typing field by the select box, and the parts Streamlit draws inside
# its own select and date boxes (clear, remove a choice, open the calendar) are the box's.
TARGETS_JS = r"""
((opts) => {
  const SKIP = new Set(opts.skip || []);
  const SEL = 'button, a[href], input:not([type="hidden"]), select, textarea, summary, [role="button"], [role="tab"], ' +
    '[role="link"], [role="checkbox"], [role="radio"], [role="switch"], [role="option"], [role="menuitem"], ' +
    '[role="combobox"], [role="slider"]';
  const MIN = 24, TOL = 0.5;
  const clean = s => (s || '').replace(/\s+/g, ' ').trim();
  const css = el => el.ownerDocument.defaultView.getComputedStyle(el);
  function off(doc) {
    let x = 0, y = 0;
    for (let w = doc.defaultView; w && w.frameElement; w = w.parent) {
      const f = w.frameElement, r = f.getBoundingClientRect(), s = w.parent.getComputedStyle(f);
      x += r.left + f.clientLeft + (parseFloat(s.paddingLeft) || 0);
      y += r.top + f.clientTop + (parseFloat(s.paddingTop) || 0);
    }
    return {x, y};
  }
  function shown(el) {
    try { if (!el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) return false; } catch (e) {}
    for (let a = el; a; a = a.parentElement)
      if (SKIP.has(a.getAttribute('data-testid') || '') || a.getAttribute('role') === 'tooltip'
          || a.getAttribute('aria-hidden') === 'true' || (a.id || '').startsWith('lc-')) return false;
    return true;
  }
  function inline(el) {  // a link or a name inside a line of other words
    if (!/^inline/.test(css(el).display)) return false;
    let block = el.parentElement;
    while (block && /^inline/.test(css(block).display)) block = block.parentElement;
    return !!block && clean(block.textContent).length > clean(el.textContent).length + 2;
  }
  function describe(el) {
    let key = '';
    const path = [];
    for (let a = el; a && a.nodeType === 1; a = a.parentElement) {
      if (!key) for (const c of a.classList) if (c.startsWith('st-key-')) { key = c; break; }
      const id = a.getAttribute('data-testid');
      if (id && path.length < 6 && path[path.length - 1] !== id) path.push(id);
      if (key && path.length >= 6) break;
    }
    const own = Array.from(el.classList).filter(c => /^(rb-|fc-|tv-)/.test(c)).slice(0, 3).join('.');
    return {key, path, cls: own, tag: el.tagName.toLowerCase()};
  }
  const docs = [document];
  for (const f of document.querySelectorAll('iframe')) {
    try { if (f.contentDocument && f.contentDocument.body) docs.push(f.contentDocument); } catch (e) {}
  }
  // Streamlit's own widget parts (a select box's typing field, its clear and remove buttons; a date box's icons): the
  // widget's box is what a person clicks, and Streamlit draws and sizes the parts inside it. Streamlit 1.68 draws a
  // multiselect as a react-aria ComboBox: its typing field shrinks beside the chosen tags, inside the box clicked.
  const OWN = '[data-baseweb="select"], [data-baseweb="input"], [data-baseweb="tag"], .react-aria-ComboBox';
  const items = [];
  for (const doc of docs) {
    const o = off(doc);
    for (const el of doc.querySelectorAll(SEL)) {
      if (el.disabled || el.getAttribute('aria-disabled') === 'true' || !shown(el)) continue;
      const outer = el.parentElement && el.parentElement.closest(SEL);
      if (outer && shown(outer)) continue;  // the outermost target only
      if (el.tagName !== 'INPUT' && el.closest(OWN)) continue;
      const box = (el.tagName === 'INPUT' && (el.closest('[data-baseweb="select"]')
        || el.closest('.react-aria-ComboBox [role="group"]') || el.closest('label'))) || el;
      const r = box.getBoundingClientRect();
      if (r.width < 2 || r.height < 2) continue;  // a screen reader's copy, or nothing drawn
      if (r.bottom < 0 || r.right < 0) continue;
      items.push({el, box, x: r.left + o.x, y: r.top + o.y, w: r.width, h: r.height});
    }
  }
  const small = items.filter(t => (t.w + TOL < MIN || t.h + TOL < MIN) && !inline(t.el));
  const mid = t => [t.x + t.w / 2, t.y + t.h / 2];
  function touches(t, u) {  // t's 24-pixel circle on u's box
    const [cx, cy] = mid(t);
    const dx = Math.max(u.x - cx, 0, cx - (u.x + u.w)), dy = Math.max(u.y - cy, 0, cy - (u.y + u.h));
    return dx * dx + dy * dy < (MIN / 2) * (MIN / 2);
  }
  const out = [];
  for (const t of small) {
    const crowded = items.some(u => u !== t && touches(t, u))
      || small.some(u => u !== t && Math.hypot(mid(t)[0] - mid(u)[0], mid(t)[1] - mid(u)[1]) < MIN);
    if (!crowded) continue;
    let ref = t.box.getAttribute('data-lc');
    if (!ref) { ref = 't' + out.length + '-' + Math.round(t.x) + '-' + Math.round(t.y); t.box.setAttribute('data-lc', ref); }
    const text = clean(t.box.textContent) || clean(t.el.getAttribute('aria-label')) || clean(t.el.getAttribute('title'));
    out.push(Object.assign({kind: 'target', sev: opts.sev.target, text: text.slice(0, 60)}, describe(t.el),
      {box: {x: Math.round(t.x), y: Math.round(t.y), w: Math.round(t.w), h: Math.round(t.h)}, ref,
       rel: {dx: 0, dy: 0, w: t.w, h: t.h},
       detail: `${Math.round(t.w)} x ${Math.round(t.h)} px, under 24 x 24, with another target within reach`}));
    if (out.length >= (opts.cap || 80)) break;
  }
  return out;
})
"""

# Focus not obscured (WCAG 2.2, 2.4.11): after each Tab (and each Shift+Tab back), the focused thing on the page is
# never under the fixed top bar. A pop-up sits over the bar, and the bar's own buttons are the bar.
FOCUS_JS = r"""
(() => {
  const SKIP = 'header[data-testid="stHeader"], #rb-brand, [data-testid="stDialog"], [data-testid="stSidebar"]';
  const bar = document.querySelector('header[data-testid="stHeader"]');
  let el = document.activeElement, frame = null, ox = 0, oy = 0;
  if (!bar || !el || el === document.body) return {ref: ''};
  if (el.closest(SKIP)) return {ref: 'skip'};
  while (el && el.tagName === 'IFRAME') {  // focus inside a component's frame: measure what is focused there
    let d = null;
    try { d = el.contentDocument; } catch (e) { d = null; }
    if (!d || !d.activeElement || d.activeElement === d.body) break;
    const q = el.getBoundingClientRect();
    ox += q.left + el.clientLeft; oy += q.top + el.clientTop;
    frame = frame || el;
    el = d.activeElement;
  }
  const r0 = el.getBoundingClientRect();
  const r = {left: r0.left + ox, top: r0.top + oy, width: r0.width, height: r0.height, bottom: r0.bottom + oy};
  const b = bar.getBoundingClientRect().bottom;
  if (r.height > innerHeight - b) return {ref: 'skip'};  // taller than the room under the bar: something shows anyway
  let ref = el.getAttribute('data-lc');
  if (!ref) { ref = 'f' + Math.round(r.left) + '-' + Math.round(r.top + scrollY) + '-' + el.tagName; el.setAttribute('data-lc', ref); }
  // The part of it level with the bar, and whether something else is drawn there over it (a link that comes forward
  // over the bar when focused, "Skip to the page", isn't hidden): points across that band, each the topmost thing?
  const top = Math.max(r.top, 0), bot = Math.min(r.bottom, b);
  let hidden = 0;
  if (bot - top > 2) {
    const mine = t => !!t && (t === el || el.contains(t) || (!!frame && (t === frame || frame.contains(t))));
    let covered = 0, n = 0;
    for (const y of [top + 1, (top + bot) / 2, bot - 1])
      for (const x of [r.left + 2, r.left + r.width / 2, r.left + r.width - 2]) {
        n++;
        if (!mine(document.elementFromPoint(x, y))) covered++;
      }
    if (covered * 2 >= n) hidden = bot - top;
  }
  const text = (el.textContent || el.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim().slice(0, 60);
  let key = '';
  for (let a = frame || el; a && !key; a = a.parentElement) for (const c of a.classList) if (c.startsWith('st-key-')) { key = c; break; }
  return {ref, text, key, tag: el.tagName.toLowerCase(), hidden: Math.round(hidden), h: Math.round(r.height),
          box: {x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height)}};
})()
"""


class StateError(RuntimeError):
    pass


class NoSuchState(StateError):
    """The page doesn't offer this view here (the phone's view menu has no Work week): nothing to check."""


class Page:
    """One browser tab in a context of its own, with what it takes to open, settle, click and look."""

    def __init__(self, browser: Browser, server: Server, opts):
        self.browser, self.server, self.opts = browser, server, opts
        self.ctx, self.target = browser.new_page()
        self.cdp = CDP(f"ws://127.0.0.1:{browser.port}/devtools/page/{self.target}")
        self.cdp.send("Page.enable")
        self.cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": WATCH_JS})
        self.cdp.send("Emulation.setFocusEmulationEnabled", {"enabled": True})
        self.size = self.media = None
        self.cookie = "unset"
        self.vw = self.vh = 0

    def close(self) -> None:
        try:
            self.cdp.close()
        except Exception:  # noqa: BLE001
            pass
        self.browser.close_page(self.ctx, self.target)

    def eval(self, expr: str, timeout: float = 60):
        r = self.cdp.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True},
                          timeout=timeout)
        if "exceptionDetails" in r:
            d = r["exceptionDetails"]
            msg = (d.get("exception") or {}).get("description") or d.get("text")
            raise CDPError(f"in the page: {str(msg)[:400]}")
        return r.get("result", {}).get("value")

    def emulate(self, size: str, dark: bool) -> None:
        w, h, phone, ratio = SIZES[size]
        if self.size != size:
            self.cdp.send("Emulation.setDeviceMetricsOverride", {"width": w, "height": h, "deviceScaleFactor": ratio,
                                                                 "mobile": phone, "screenWidth": w, "screenHeight": h})
            self.cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": phone, "maxTouchPoints": 5 if phone else 1})
            version = re.search(r"Chrome/([\d.]+)", self.browser.user_agent)
            ua = PHONE_UA.format(v=version.group(1) if version else "131.0.0.0") if phone else self.browser.user_agent
            self.cdp.send("Emulation.setUserAgentOverride", {"userAgent": ua, "platform": "Android" if phone else "Win32"})
            self.size, self.vw, self.vh = size, w, h
        media = ("dark" if dark else "light", "reduce" if not self.opts.motion else "no-preference")
        if self.media != media:
            self.cdp.send("Emulation.setEmulatedMedia", {"features": [
                {"name": "prefers-color-scheme", "value": media[0]},
                {"name": "prefers-reduced-motion", "value": media[1]}]})
            self.media = media

    def set_cookie(self, name: str, value: str | None) -> None:
        if self.cookie == value:
            return
        if value is None:
            self.cdp.send("Network.deleteCookies", {"name": name, "url": self.server.base})
        else:
            self.cdp.send("Network.setCookie", {"name": name, "value": value, "url": self.server.base, "path": "/",
                                                "sameSite": "Lax"})
        self.cookie = value

    def probe(self) -> dict:
        return self.eval(PROBE_JS, timeout=30)

    def settle(self, before: dict | None = None, timeout: float = 40.0) -> dict:
        """Wait until Streamlit has finished running and nothing on the page has moved for three looks in a row.
        After a click (`before`: a look just before it), also wait for the rerun the click asked for: a click
        that sends Streamlit a message is followed by a run, however long the server takes to start it (a tab
        that doesn't rerun sends nothing, and is done once the page is still)."""
        t0 = time.monotonic()
        last, same, p = None, 0, {}
        while True:
            try:
                p = self.probe()
            except CDPError:  # between two documents: nothing to read yet
                p = {"state": "none", "conn": "", "old": True, "stale": False, "fonts": False, "frames": False,
                     "ready": "", "sig": "", "runs": 0, "shift": 0, "sends": 0}
            gone = time.monotonic() - t0
            waiting = False
            if before is not None:
                ran = p["runs"] > before["runs"] or p["state"] in ("running", "rerunRequested")
                asked = p.get("sends", 0) > before.get("sends", 0)
                # Asked and not run yet: wait for it (a message that wasn't a rerun stops waiting after 8 s).
                # Nothing asked: a short look for a message still on its way.
                waiting = (asked and not ran and gone < 8) or (not asked and not ran and gone < 0.4)
            busy = (waiting or p["old"] or p["state"] != "notRunning" or p["conn"] != "CONNECTED" or p["stale"]
                    or not p["fonts"] or not p["frames"] or p["ready"] != "complete"
                    # Nothing in the page changed for a moment (a page that never stops, a clock, still counts
                    # after a few seconds of an unchanged layout).
                    or (p.get("quiet", 1e9) < 300 and gone < 6))
            if busy:
                same, last = 0, None
            else:
                same = same + 1 if p["sig"] == last else 0
                last = p["sig"]
                if same >= 2:
                    return {"ms": round(gone * 1000), "timeout": False, **p}
            if gone > timeout:
                return {"ms": round(gone * 1000), "timeout": True, **p}
            time.sleep(0.1)

    def goto(self, url: str) -> dict:
        try:
            self.eval("window.__lcOld = true", timeout=10)
        except (CDPError, TimeoutError):
            pass
        self.cdp.send("Page.navigate", {"url": url}, timeout=60)
        return self.settle(timeout=self.opts.load_timeout)

    def click(self, x: float, y: float) -> None:
        for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
            extra = {"button": "left", "clickCount": 1} if kind != "mouseMoved" else {}
            self.cdp.send("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, **extra})
        self.park()

    def park(self) -> None:
        """Rest the pointer on the top bar's empty right end, so no hover text or hover color stays open."""
        self.cdp.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": self.vw - 4, "y": 4})

    def cursor_check(self, cap: int = 150, per: int = 2) -> dict:
        """Point at each thing CURSOR_JS picks with the browser's own mouse: the red "not allowed" pointer over any of
        them is a "cursor" finding; a highlight (or a hand) over something that opens nothing is a "hover" one. Each
        look is one step in the page (what the pointer shows, then where the next thing is); when the pointer still
        lights up what the next look watches, it rests first. Returns {"findings": [...], "probes": how many}."""
        start = {"op": "start", "skip": SKIP_TESTIDS, "sev": SEVERITY, "cap": cap, "per": per}
        n = int(self.eval(f"(window.__lcCursor = ({CURSOR_JS}))({json.dumps(start)})", timeout=60) or 0)
        found: list[dict] = []

        def step(read: bool, nxt: int | None) -> dict:
            return self.eval(f"window.__lcCursor({json.dumps({'op': 'step', 'read': read, 'next': nxt})})",
                             timeout=20) or {}
        try:
            self.park()
            aim = step(False, 0).get("aim") if n else None
            for i in range(n):
                if aim and aim.get("dirty"):
                    self.park()
                    aim = step(False, i).get("aim")
                nxt = i + 1 if i + 1 < n else None
                if aim:
                    self.cdp.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": aim["x"], "y": aim["y"]})
                # Nothing of it on the screen to point at, or something else on top of it: on to the next.
                got = step(bool(aim), nxt)
                found += got.get("found") or []
                aim = got.get("aim")
        finally:
            try:
                self.park()
                self.eval("window.__lcCursor && window.__lcCursor({op: 'end'})", timeout=20)
            except (CDPError, TimeoutError):
                pass
        return {"findings": found, "probes": n}

    def first_screen(self) -> dict | None:
        """Where Home's picture starts (FIRST_JS): {"picture": px, "board": px or None, "box": ...}; None without one."""
        return self.eval(FIRST_JS, timeout=20)

    def targets_check(self, cap: int = 80) -> list[dict]:
        """Things to click or tap smaller than 24 by 24 px with another target within reach (TARGETS_JS)."""
        return self.eval(f"({TARGETS_JS})({json.dumps({'skip': SKIP_TESTIDS, 'sev': SEVERITY, 'cap': cap})})",
                         timeout=60) or []

    def key(self, key: str, code: str, vk: int, shift: bool = False) -> None:
        mods = 8 if shift else 0
        for kind in ("keyDown", "keyUp"):
            self.cdp.send("Input.dispatchKeyEvent", {"type": kind, "key": key, "code": code,
                                                     "windowsVirtualKeyCode": vk, "modifiers": mods})

    def focus_check(self, presses: int = 30) -> list[dict]:
        """Tab through the page `presses` times, then Shift+Tab back as many: a focused thing under the top bar is a
        "focus" finding (FOCUS_JS), each once."""
        found: dict[str, dict] = {}
        self.eval("document.activeElement && document.activeElement.blur && document.activeElement.blur()", timeout=10)
        try:
            for shift in (False, True):
                for _ in range(presses):
                    self.key("Tab", "Tab", 9, shift)
                    time.sleep(0.06)  # the browser scrolls the focused thing into view
                    got = self.eval(FOCUS_JS, timeout=10) or {}
                    if got.get("hidden", 0) > 2 and got["ref"] not in found:
                        found[got["ref"]] = {
                            "kind": "focus", "sev": SEVERITY["focus"], "text": got.get("text", ""), "key": got.get("key", ""),
                            "path": [], "cls": "", "tag": got.get("tag", ""), "box": got.get("box"), "ref": got["ref"],
                            "rel": {"dx": 0, "dy": 0, "w": got["box"]["w"], "h": got["box"]["h"]},
                            "detail": f"focused, {got['hidden']} of its {got['h']} px under the top bar"}
        finally:
            try:
                self.eval("document.activeElement && document.activeElement.blur && document.activeElement.blur()",
                          timeout=10)
            except (CDPError, TimeoutError):
                pass
        return list(found.values())

    def locate(self, what: dict):
        return self.eval(f"({LOCATE_JS})({json.dumps(what)})", timeout=20)

    def act(self, action: dict) -> None:
        if action["kind"] == "select":  # a select box (the Calendar's view on a phone): open it, pick the option
            pt = self.locate({"kind": "select", "options": action["options"]})
            if not pt:
                raise StateError("the view menu isn't on the page")
            self.click(pt["x"], pt["y"])
            end = time.monotonic() + 5
            opt = None
            while time.monotonic() < end and not opt:
                time.sleep(0.15)
                opt = self.locate({"kind": "option", "label": action["label"]})
            if not opt:
                self.cdp.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Escape", "code": "Escape",
                                                         "windowsVirtualKeyCode": 27})
                self.cdp.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Escape", "code": "Escape",
                                                         "windowsVirtualKeyCode": 27})
                raise NoSuchState(f"the view menu has no {action['label']!r}")
            self.click(opt["x"], opt["y"])
            return
        pt = self.locate(action)
        if not pt:
            raise StateError(f"couldn't find {action['kind']} {action['label']!r}")
        self.click(pt["x"], pt["y"])

    def top(self) -> None:
        self.eval(TOP_JS, timeout=10)

    def detect(self) -> dict:
        p = SHOT_BASE_LIGHT if self.media and self.media[0] == "light" else SHOT_BASE_DARK
        opts = {"page": PAGE_TESTIDS, "skip": SKIP_TESTIDS, "sev": SEVERITY, "cap": self.opts.cap, "base": p}
        return self.eval(f"({DETECT_JS})({json.dumps(opts)})", timeout=120)

    def shoot(self, f: dict, path: Path) -> bool:
        spec = {"ref": f.get("ref"), "rel": f.get("rel"), "pad": 40, "maxw": 1100, "maxh": 700,
                "minw": min(480, self.vw), "minh": 240}
        partner = f.get("other") or f.get("box2")
        if partner and partner.get("ref"):
            spec.update(ref2=partner["ref"], rel2=partner["rel"])
        try:
            clip = self.eval(f"({SHOT_JS})({json.dumps(spec)})", timeout=20)
            if not clip:
                return False
            shot = self.cdp.send("Page.captureScreenshot", {"format": "png", "clip": {**clip, "scale": 1},
                                                            "captureBeyondViewport": False}, timeout=30)
            path.write_bytes(base64.b64decode(shot["data"]))
        finally:
            self.eval(SHOT_CLEAN_JS, timeout=10)  # the marks off, every scroller back where it was
        return True


SHOT_BASE_LIGHT = {"r": 255, "g": 255, "b": 255}
SHOT_BASE_DARK = {"r": 14, "g": 17, "b": 23}


# ---------------------------------------------------------------------------
# Running the plan
# ---------------------------------------------------------------------------
class Run:
    def __init__(self, app: App, opts, servers: list[Server], browser: Browser, loads: list[Load]):
        self.app, self.opts, self.servers, self.browser = app, opts, servers, browser
        self.todo: queue.Queue[Load] = queue.Queue()
        for load in loads:
            self.todo.put(load)
        self.total = len(loads)
        self.results: list[dict] = []
        self.lock = threading.Lock()
        self.done = 0
        self.stop = threading.Event()
        self.shot_keys: set = set()
        self.n_state = 0

    def url(self, server: Server, load: Load) -> str:
        if load.page.startswith("board:"):
            return f"{server.base}/?{urlencode({'board': load.page.split(':', 1)[1]})}"
        params = {"as": load.role, **load.extra}
        return f"{server.base}{self.app.pages[load.page]}?{urlencode(params)}"

    def worker(self, i: int) -> None:
        server = self.servers[i % len(self.servers)]
        page = None
        try:
            while not self.stop.is_set():
                try:
                    load = self.todo.get_nowait()
                except queue.Empty:
                    return
                if page is None:
                    page = Page(self.browser, server, self.opts)
                t0 = time.monotonic()
                try:
                    states = self.run_load(page, server, load)
                except Exception as e:  # noqa: BLE001 - recorded and the run goes on
                    states = [self.result(load, "", error=f"{type(e).__name__}: {e}")]
                    if self.opts.verbose:
                        traceback.print_exc()
                    page.close()
                    page = None
                with self.lock:
                    self.results.extend(states)
                    self.done += 1
                    n = sum(len(s["findings"]) for s in states)
                    errs = [s["error"] for s in states if s.get("error")]
                    print(f"[{self.done}/{self.total}] {load.name}: {len(states)} "
                          f"{'state' if len(states) == 1 else 'states'}, {n} {'finding' if n == 1 else 'findings'}"
                          f"{' · ' + errs[0][:120] if errs else ''} ({time.monotonic() - t0:.1f} s)", flush=True)
        finally:
            if page is not None:
                page.close()

    def result(self, load: Load, state: str, **kw) -> dict:
        with self.lock:
            self.n_state += 1
            sid = f"s{self.n_state:04d}"
        w, h, phone, _ = SIZES[load.size]
        return {"id": sid, "role": load.role, "page": load.page, "program": load.extra.get("cal", ""),
                "state": state, "width": w, "height": h, "phone": phone, "settings": load.setting,
                "findings": [], "error": None, **kw}

    def run_load(self, page: Page, server: Server, load: Load) -> list[dict]:
        words = set(load.setting.split("+"))
        page.emulate(load.size, "dark" in words)
        page.set_cookie(self.app.cookie, cookie_value(self.app, load.setting))
        url = self.url(server, load)
        st = page.goto(url)
        out = []
        label = self.state_name(page, load)
        want_dark = "dark" in words
        if st.get("theme") and (st["theme"] == "dark") != want_dark:
            label += f" (theme {st['theme']}, wanted {'dark' if want_dark else 'light'})"
        only, current = load.only, label.split(" (")[0].split(": ", 1)[-1]
        # The state the page opens on, unless one other state was asked for.
        if not only or only in ("default", current):
            out.append(self.visit(page, load, url, label, None, st, 0))
        if only in ("default", current):
            return out
        actions = [a for a in self.actions(page, load) if not only or a["label"] == only]
        if only and not actions:
            return [self.result(load, only, url=url, error=f"StateError: no view or tab named {only!r} here")]
        for act in actions:
            if self.stop.is_set():
                break
            p0 = page.probe()
            try:
                for attempt in (1, 2):  # a click that didn't take (a menu still opening) gets one more go
                    before = page.probe()
                    page.act(act)
                    st = page.settle(before=before, timeout=self.opts.state_timeout)
                    now = self.showing(page, load, act)
                    if now == act["label"]:
                        break
                    if attempt == 2:
                        raise StateError(f"picked {act['label']!r}, but the page shows {now or 'something else'!r}")
            except NoSuchState:
                continue
            except (StateError, CDPError, TimeoutError) as e:
                out.append(self.result(load, act["name"], url=url, error=f"{type(e).__name__}: {e}"))
                continue
            out.append(self.visit(page, load, url, act["name"], act, st, p0["runs"], p0["shift"]))
        return out

    def showing(self, page: Page, load: Load, act: dict) -> str:
        """The view or tab the page shows now, of the kind `act` picks."""
        if act["kind"] == "tab":
            bars = page.eval(TABS_JS, timeout=20) or []
            if act["bar"] < len(bars):
                bar = bars[act["bar"]]
                return bar["labels"][bar["selected"]] if bar["selected"] >= 0 else ""
            return ""
        v = page.eval(f"({VIEW_JS})({json.dumps(self.app.views.get(load.page) or [])})", timeout=20)
        return (v or {}).get("selected") or ""

    def state_name(self, page: Page, load: Load) -> str:
        views = self.app.views.get(load.page)
        if views:
            # The view switch can come in a moment after the rest; a page without one (My day) waits 1.5 s.
            end = time.monotonic() + 1.5
            while True:
                v = page.eval(f"({VIEW_JS})({json.dumps(views)})", timeout=20)
                if v and v.get("selected"):
                    return f"view: {v['selected']}"
                if time.monotonic() > end:
                    break
                time.sleep(0.25)
        bars = page.eval(TABS_JS, timeout=20) or []
        if bars and bars[0]["labels"] and bars[0]["selected"] >= 0:
            return f"tab: {bars[0]['labels'][bars[0]['selected']]}"
        return "default"

    def actions(self, page: Page, load: Load) -> list[dict]:
        """The other views and tabs, in order: views first (each a rerun), then every tab of every tab bar."""
        acts = []
        views = self.app.views.get(load.page)
        if views:
            v = page.eval(f"({VIEW_JS})({json.dumps(views)})", timeout=20)
            if v:
                options = v["options"] if v["kind"] == "view" else views
                for label in options:
                    if label != v.get("selected"):
                        acts.append({"kind": v["kind"], "label": label, "options": options, "name": f"view: {label}"})
        bars = page.eval(TABS_JS, timeout=20) or []
        for b, bar in enumerate(bars):
            for j, label in enumerate(bar["labels"]):
                if j != bar["selected"]:
                    acts.append({"kind": "tab", "bar": b, "label": label, "name": f"tab: {label}"})
        return acts

    def visit(self, page: Page, load: Load, url: str, name: str, act, st: dict, runs0: int, shift0: float = 0.0) -> dict:
        page.top()
        res = self.result(load, name, url=url, settle_ms=st.get("ms"), timeout=st.get("timeout"),
                          reruns=st.get("runs", 0) - runs0, shift=round(st.get("shift", 0) - shift0, 4),
                          theme=st.get("theme"), page_error=bool(st.get("error")))
        try:
            found = page.detect()
        except (CDPError, TimeoutError) as e:
            res["error"] = f"{type(e).__name__}: {e}"
            return res
        res.update(scan_ms=found.get("ms"), texts=found.get("texts"), frames=found.get("frames"),
                   toasts=found.get("toasts"), dropped=found.get("dropped"))
        findings = list(found.get("findings", []))
        # Things to click smaller than 24 x 24 px, crowded (TARGETS_JS); a stand-in page without the step skips it.
        if getattr(self.opts, "targets", True) and hasattr(page, "targets_check"):
            try:
                findings += page.targets_check(getattr(self.opts, "cap", 80))
            except (CDPError, TimeoutError) as e:
                res["targets_error"] = f"{type(e).__name__}: {e}"
        # The keyboard: once per page load, in the state it opens on, on a screen with a keyboard (FOCUS_JS).
        if (getattr(self.opts, "focus", True) and hasattr(page, "focus_check") and act is None
                and not SIZES[load.size][2]):
            t1 = time.monotonic()
            try:
                findings += page.focus_check(getattr(self.opts, "focus_presses", 30))
            except (CDPError, TimeoutError) as e:
                res["focus_error"] = f"{type(e).__name__}: {e}"
            res["focus_ms"] = round((time.monotonic() - t1) * 1000)
            page.top()
        if getattr(self.opts, "cursor", True):  # the pointer: the mouse over each kind of thing (CURSOR_JS)
            t1 = time.monotonic()
            try:
                pointed = page.cursor_check(getattr(self.opts, "cursor_cap", 150), getattr(self.opts, "cursor_per", 2))
                findings += pointed["findings"]
                res["cursor_probes"] = pointed["probes"]
                if page.probe().get("state") != "notRunning":  # a hover that started a run: let it finish
                    page.settle(timeout=self.opts.state_timeout)
            except (CDPError, TimeoutError) as e:
                res["cursor_error"] = f"{type(e).__name__}: {e}"
            res["cursor_ms"] = round((time.monotonic() - t1) * 1000)
            page.top()
        # Home's first screen (FIRST_FAILS): measured once per page load, in the state Home opens on.
        if (act is None and load.page == "home" and load.size == FIRST_SIZE and load.setting == "default"
                and load.role in FIRST_ROLES and hasattr(page, "first_screen")):
            try:
                findings += self.first_screen(page, load, res)
            except (CDPError, TimeoutError) as e:
                res["first_error"] = f"{type(e).__name__}: {e}"
        for n, f in enumerate(findings):
            f["id"] = f"{res['id']}-{n + 1}"
            f["severity"] = LEVEL_NAMES[f.pop("sev")]
            f["family"] = family(f)
            res["findings"].append(f)
        self.screenshots(page, res)
        page.top()
        return res

    def first_screen(self, page: Page, load: Load, res: dict) -> list[dict]:
        """Measure where Home's picture starts (Page.first_screen), keep the number in the result ("first_screen") and
        give a "first" finding when it starts further down than FIRST_FAILS."""
        got = page.first_screen()
        if not got:
            return []
        which = ("board" if got.get("board") is not None or load.extra.get("programs") in BOARD_PROGRAMS
                 else "picture")
        top = int(got["board"] if got.get("board") is not None else got["picture"])
        res["first_screen"] = {"which": which, "top": top, "picture": got.get("picture"),
                               "query": urlencode(load.extra)}
        if top <= FIRST_FAILS[which]:
            return []
        box = got.get("box") or {"x": 0, "y": top, "w": 0, "h": 0}
        words = ("the ski board's half days" if got.get("board") is not None else
                 "Equestrian's Day sheet" if which == "board" else "Home's picture")
        return [{"kind": "first", "sev": SEVERITY["first"], "text": words, "key": "st-key-rb_hold_home_day",
                 "path": [], "cls": "", "tag": "div", "box": box, "ref": "first",
                 "rel": {"dx": 0, "dy": 0, "w": box["w"], "h": box["h"]},
                 "detail": f"starts {top} px down at {FIRST_SIZE} (fails past {FIRST_FAILS[which]}; "
                           f"the design's {FIRST_TARGETS[which]})"}]

    def screenshots(self, page: Page, res: dict) -> None:
        if self.opts.shots == "none":
            return
        taken = 0
        for f in sorted(res["findings"], key=lambda f: -LEVELS[f["severity"]]):
            if taken >= self.opts.shots_per_state:
                break
            if LEVELS[f["severity"]] < LEVELS[self.opts.shots_from]:
                continue
            key = (f["kind"], f["family"], res["width"], res["settings"])
            with self.lock:
                if self.opts.shots == "first" and key in self.shot_keys:
                    continue
                self.shot_keys.add(key)
            name = f"{f['id']}-{f['kind']}.png"
            try:
                if page.shoot(f, self.opts.shot_dir / name):
                    f["shot"] = f"shots/{name}"
                    taken += 1
            except (CDPError, TimeoutError, OSError) as e:
                f["shot_error"] = str(e)[:200]


def family(f: dict) -> str:
    """What a finding is on, for grouping the same component across pages: the nearest widget key with its
    numbers and ids taken out, and the element's own Roundup or calendar class."""
    key = f.get("key") or ""
    key = re.sub(r"[0-9a-f]{6,}", "#", key)
    key = re.sub(r"\d+", "#", key)
    key = re.sub(r"#(?:[-_.]#)+", "#", key)
    key = re.sub(r"^(st-key-(?:evb|prognav|calon|calgrp|rb_kpi)[-_]).*$", r"\1*", key)
    cls = f.get("cls") or (f"in .{f['near']}" if f.get("near") else f.get("tag", ""))
    cls = re.sub(r"rb-(cal|st|dept)-[\w-]+", r"rb-\1-*", cls)
    where = ""
    if f.get("frame"):
        # The frame by its widget key, without the date and ids it carries (the calendar's says its view).
        fr = re.sub(r"\s*\[.*\]$", "", f["frame"].split(" > ")[-1])
        fr = re.sub(r"^(st-key-fc-[A-Za-z]+(?:-week)?)-.*$", r"\1", fr)
        where = f"frame {fr}: "
    path = f.get("path") or [""]
    first = path[0]
    # The Streamlit widget it's in (a page link, a tab, a button), when that says more than its markdown box:
    # the widget's own part of the path, up to the element that holds it.
    own = path[:path.index("stElementContainer")] if "stElementContainer" in path else path[:4]
    widget = next((p for p in own if p in WIDGET_TESTIDS), "")
    name = " ".join(x for x in (key, widget) if x) or first or ("" if where else "-")
    return f"{where}{name} {('.' + cls) if cls and not cls.startswith('in ') and cls != f.get('tag') else cls}".strip()


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------
def _git_commit() -> str:
    for git in ("git", str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Git" / "cmd" / "git.exe")):
        try:
            r = subprocess.run([git, "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=10)
            if r.returncode == 0:
                return r.stdout.strip()
        except OSError:
            continue
    return ""


def clusters(results: list[dict]) -> list[dict]:
    groups: dict[tuple, dict] = {}
    for r in results:
        for f in r["findings"]:
            k = (f["kind"], f["family"])
            g = groups.setdefault(k, {"kind": f["kind"], "family": f["family"], "severity": f["severity"], "count": 0,
                                      "scenarios": set(), "pages": set(), "widths": set(), "settings": set(),
                                      "roles": set(), "examples": [], "shot": None})
            g["count"] += 1
            g["scenarios"].add(r["id"])
            g["pages"].add(r["page"] + (f"/{r['program']}" if r.get("program") else ""))
            g["widths"].add(r["width"])
            g["settings"].add(r["settings"])
            g["roles"].add(r["role"])
            if len(g["examples"]) < 3 and f["text"] not in [e["text"] for e in g["examples"]]:
                g["examples"].append({"text": f["text"], "detail": f.get("detail", ""), "where": f"{r['role']} {r['page']} "
                                      f"{r['program']} {r['state']} {r['width']} {r['settings']}".replace("  ", " ")})
            if not g["shot"] and f.get("shot"):
                g["shot"] = f["shot"]
    out = []
    for g in groups.values():
        for k in ("scenarios", "pages", "widths", "settings", "roles"):
            g[k] = sorted(g[k], key=str)
        g["n_scenarios"] = len(g["scenarios"])
        out.append(g)
    out.sort(key=lambda g: (-LEVELS[g["severity"]], -g["n_scenarios"], -g["count"]))
    return out


def summary_text(doc: dict) -> str:
    res, counts = doc["scenarios"], doc["counts"]
    loads = len({(r["role"], r["page"], r["program"], r["width"], r["settings"]) for r in res})
    lines = [f"Layout check · {doc['started']} · commit {doc['commit'] or 'unknown'} · {doc['seconds']:.0f} s",
             f"{len(res)} page states in {loads} page loads · "
             f"{sum(1 for r in res if r['findings'])} with findings · {sum(1 for r in res if r.get('error'))} could not be checked",
             "Findings: " + " · ".join(f"{k} {counts.get(k, 0)}" for k in KINDS)]
    errors = [r for r in res if r.get("error")]
    if errors:
        lines.append("")
        lines.append("Could not check:")
        lines += [f"  {r['role']} {r['page']} {r['program']} {r['state']} {r['width']} {r['settings']}: {r['error'][:160]}"
                  for r in errors[:15]]
    blind = [r for r in res if r.get("cursor_error")]
    if blind:
        lines.append("")
        lines.append("Pointer not checked:")
        lines += [f"  {r['role']} {r['page']} {r['program']} {r['state']} {r['width']} {r['settings']}: "
                  f"{r['cursor_error'][:160]}" for r in blind[:15]]
    firsts = [r for r in res if r.get("first_screen")]
    if firsts:
        lines.append("")
        lines.append(f"Home's first screen at {FIRST_SIZE} (px down; the design's {FIRST_TARGETS['picture']}, "
                     f"{FIRST_TARGETS['board']} on the ski and Equestrian boards; fails past {FIRST_FAILS['picture']} "
                     f"and {FIRST_FAILS['board']}):")
        for r in firsts:
            f = r["first_screen"]
            board = "Equestrian's Day sheet" if "equestrian" in (f["query"] or "") else "the ski board"
            lines.append(f"  {f['top']:>4} px  {r['role']} home{('?' + f['query']) if f['query'] else ''} "
                         f"({board if f['which'] == 'board' else 'the picture'})")
    broken = [r for r in res if r.get("page_error")]
    if broken:
        lines.append("")
        lines.append("Pages that showed an error: " + ", ".join(sorted({f"{r['role']} {r['page']}" for r in broken})))
    lines.append("")
    lines.append("By component (worst first):")
    for g in doc["clusters"][:40]:
        ex = g["examples"][0]
        lines.append(f"  {g['severity']:<6} {g['kind']:<8} {g['family'][:70]:<70} {g['count']:>4} in {g['n_scenarios']:>3} "
                     f"states · widths {','.join(map(str, g['widths']))} · e.g. \"{ex['text'][:50]}\""
                     f"{' (' + ex['detail'][:40] + ')' if ex['detail'] else ''}")
    slow = sorted((r for r in res if r.get("settle_ms")), key=lambda r: -r["settle_ms"])[:8]
    if slow:
        lines.append("")
        lines.append("Slowest to settle (a click or a page load until nothing moves):")
        lines += [f"  {r['settle_ms'] / 1000:5.1f} s  {r['role']} {r['page']} {r['program']} {r['state']} {r['width']} "
                  f"{r['settings']}{' · ' + str(r['reruns']) + ' reruns' if r.get('reruns', 0) > 1 else ''}"
                  for r in slow]
    shifty = sorted((r for r in res if (r.get("shift") or 0) > 0.05), key=lambda r: -r["shift"])[:8]
    if shifty:
        lines.append("")
        lines.append("Most movement after the page or a click had started (layout shift):")
        lines += [f"  {r['shift']:.2f}  {r['role']} {r['page']} {r['program']} {r['state']} {r['width']} {r['settings']}"
                  for r in shifty]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quick", action="store_true", help="Home, the Calendar's Week, one Programs board and Conflicts, "
                    "as a program manager, and Leadership's Home, at 375 and 1366, default and extra-large text")
    ap.add_argument("--full", action="store_true", help="every page, role, size and setting in the matrix (FULL)")
    ap.add_argument("--roles", default="all", help="?as= roles, comma separated, or all (default)")
    ap.add_argument("--pages", default="all", help="page keys, comma separated, or all (default: every page in the "
                    "role's menu). A page may name one state: home:List, calendar:Week, programs:ski, "
                    "programs:ski/Season, conflicts:default (only the state it opens on), board:tv; and more of its "
                    "address: home?desk=1, home?programs=ski")
    ap.add_argument("--widths", default="1366", help="375, 768, 1280, 1366, 1366x768, 1366@125, 1920 (comma separated)")
    ap.add_argument("--settings", default="default", help="default, large, xlarge, contrast, dark, readable, targets, "
                    "motion, lists, compact; join with + (dark+contrast); comma separated")
    ap.add_argument("--workers", type=int, default=4, help="browser tabs at once (default 4)")
    ap.add_argument("--servers", type=int, default=1, help="Streamlit servers, on --port and the ports after it")
    ap.add_argument("--port", type=int, default=8611, help="Streamlit's port (default 8611)")
    ap.add_argument("--debug-port", type=int, default=9611, help="the browser's debugging port (default 9611)")
    ap.add_argument("--browser", default="", help="path to msedge.exe or chrome.exe")
    ap.add_argument("--out", default="", help="folder for findings.json, summary.txt and shots/ "
                    "(default: roundup-layout-check in the temp folder)")
    ap.add_argument("--json", default="", help="also write the findings JSON here")
    ap.add_argument("--shots", choices=("first", "each", "none"), default="first",
                    help="screenshots: the first of each kind on each component per width and setting (default), "
                         "each finding, or none")
    ap.add_argument("--shots-from", choices=("high", "medium", "low"), default="low", help="lowest severity to shoot")
    ap.add_argument("--shots-per-state", type=int, default=12)
    ap.add_argument("--fail-at", choices=tuple(LEVELS), default="high", help="exit 1 when anything is found at or above "
                    "this severity (default high; never: always 0)")
    ap.add_argument("--cap", type=int, default=80, help="most findings of one kind per page state")
    ap.add_argument("--no-cursor", dest="cursor", action="store_false", help="leave out the pointer (the cursor and "
                    "hover findings: the mouse over each kind of button, field and row)")
    ap.add_argument("--no-targets", dest="targets", action="store_false", help="leave out the target size step (things "
                    "to click or tap under 24 x 24 px with another target within reach, WCAG 2.2)")
    ap.add_argument("--no-focus", dest="focus", action="store_false", help="leave out the keyboard step (Tab and "
                    "Shift+Tab through each page load on a computer; anything focused under the top bar)")
    ap.add_argument("--focus-presses", type=int, default=30, help="Tab presses each way in the keyboard step")
    ap.add_argument("--cursor-cap", type=int, default=150, help="most things the mouse points at per page state "
                    "(default 150, greyed-out ones first)")
    ap.add_argument("--cursor-per", type=int, default=2, help="things of one kind the mouse points at per page state "
                    "(default 2; 0: every one, slower)")
    ap.add_argument("--load-timeout", type=float, default=90.0, help="seconds to wait for a page to load")
    ap.add_argument("--state-timeout", type=float, default=40.0, help="seconds to wait after a click")
    ap.add_argument("--motion", action="store_true", help="keep animations (by default the browser asks for "
                    "reduced motion, so nothing is measured half-way through a slide)")
    ap.add_argument("--list", action="store_true", help="print the page loads and stop")
    ap.add_argument("--verbose", action="store_true")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    opts = parse_args(argv)
    data_dir = tempfile.mkdtemp(prefix="roundup-layout-data-")  # data/raw/ for the app: empty, never real data
    try:
        return _main(opts, data_dir)
    finally:
        shutil.rmtree(data_dir, ignore_errors=True)


def _main(opts, data_dir: str) -> int:
    app = load_app(data_dir)
    if opts.quick:
        sweeps = QUICK
    elif opts.full:
        sweeps = FULL
    else:
        sweeps = [(_split(opts.roles) or ["all"], _split(opts.pages) or ["all"], _split(opts.widths),
                   _split(opts.settings))]
    loads = build_plan(app, sweeps)
    if opts.list:
        for load in loads:
            print(load.name)
        print(f"{len(loads)} page loads")
        return 0
    if not loads:
        print("Nothing to check.")
        return 2
    out = Path(opts.out) if opts.out else Path(tempfile.gettempdir()) / "roundup-layout-check"
    out.mkdir(parents=True, exist_ok=True)
    opts.shot_dir = out / "shots"
    if opts.shots != "none":
        shutil.rmtree(opts.shot_dir, ignore_errors=True)
        opts.shot_dir.mkdir(parents=True, exist_ok=True)
    browser_path = next((p for p in ([opts.browser] if opts.browser else []) + list(BROWSERS) if p and Path(p).exists()), "")
    if not browser_path:
        print("No Edge or Chrome found: give one with --browser.")
        return 2
    started = datetime.now()
    t0 = time.monotonic()
    servers = [Server(opts.port + i, data_dir, out / f"streamlit-{opts.port + i}.log") for i in range(opts.servers)]
    browser = Browser(browser_path, opts.debug_port, out / f"browser-profile-{opts.debug_port}")
    run = None
    try:
        for s in servers:
            s.start()
        browser.start()
        for s in servers:
            s.wait()
        print(f"Roundup is up on {', '.join(s.base for s in servers)} (sample data); checking {len(loads)} page loads "
              f"with {opts.workers} {'tab' if opts.workers == 1 else 'tabs'}.", flush=True)
        # The first page on a new server reads and prepares the sample data: one at a time, before the rest.
        for s in servers:
            warm = Page(browser, s, opts)
            try:
                warm.emulate("1366", False)
                st = warm.goto(f"{s.base}/?as=manager")
                if st.get("timeout"):
                    print(f"  {s.base} took more than {opts.load_timeout:.0f} s to open Home.", flush=True)
            finally:
                warm.close()
        run = Run(app, opts, servers, browser, loads)
        threads = [threading.Thread(target=run.worker, args=(i,), daemon=True) for i in range(max(1, opts.workers))]
        for t in threads:
            t.start()
        try:
            while any(t.is_alive() for t in threads):
                for t in threads:
                    t.join(timeout=0.5)
        except KeyboardInterrupt:
            print("Stopping…", flush=True)
            run.stop.set()
            for t in threads:
                t.join(timeout=20)
    finally:
        browser.stop()
        for s in servers:
            s.stop()
        shutil.rmtree(browser.profile, ignore_errors=True)
    results = sorted(run.results if run else [], key=lambda r: r["id"])
    counts: dict[str, int] = {}
    for r in results:
        for f in r["findings"]:
            counts[f["kind"]] = counts.get(f["kind"], 0) + 1
    doc = {"tool": "tests/layout_check.py", "commit": _git_commit(), "started": started.isoformat(timespec="seconds"),
           "seconds": round(time.monotonic() - t0, 1), "out": str(out),
           "shots_dir": str(opts.shot_dir) if opts.shots != "none" else "",  # each finding's "shot" is under out
           "options": {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(opts).items()},
           "severity": {k: LEVEL_NAMES[v] for k, v in SEVERITY.items()}, "counts": counts,
           "clusters": clusters(results), "scenarios": results}
    text = summary_text(doc)
    (out / "findings.json").write_text(json.dumps(doc, indent=1), encoding="utf-8")
    (out / "summary.txt").write_text(text + "\n", encoding="utf-8")
    if opts.json:
        Path(opts.json).parent.mkdir(parents=True, exist_ok=True)
        Path(opts.json).write_text(json.dumps(doc, indent=1), encoding="utf-8")
    print()
    print(text)
    print()
    print(f"Findings: {out / 'findings.json'}" + (f" (and {opts.json})" if opts.json else ""))
    print(f"Summary:  {out / 'summary.txt'}" + (f"\nShots:    {opts.shot_dir}" if opts.shots != "none" else ""))
    if not results or all(r.get("error") for r in results):
        return 2
    worst = max((LEVELS[f["severity"]] for r in results for f in r["findings"]), default=0)
    return 1 if worst >= LEVELS[opts.fail_at] else 0


if __name__ == "__main__":
    sys.exit(main())
