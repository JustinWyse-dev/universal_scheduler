"""Shared Streamlit pieces: loading, branding, "View as", event details and downloads.

Pages in roundup/views/ call `context()` for the snapshot, rule results and the
current "View as" choice, and use the helpers here so every page looks and
behaves the same.
"""
from __future__ import annotations

import base64
import hashlib
import html
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import cached_property

import pandas as pd
import streamlit as st

from . import config as C
from . import calendars, data, rules, skisync
from .ics import to_ics
from .schema import events_for_csv

# ---------------------------------------------------------------------------
# Loading (cached; reloads when /refresh-data writes new files)
# ---------------------------------------------------------------------------


@st.cache_resource(show_spinner="Loading the schedule snapshot…", max_entries=4)
def _load(mode: str, stamp: float):
    snap = data.load_snapshot(mode)
    violations = rules.run_all_checks(snap.events, snap.staff, snap.resources, snap.window)
    attention = rules.needs_attention(snap.events, snap.ski_sync)
    return snap, violations, attention


def has_real_data() -> bool:
    return (C.RAW_DIR / data.SNAPSHOT_FILE).exists()


# ---------------------------------------------------------------------------
# "View as" (simulated roles; not permissions)
# ---------------------------------------------------------------------------
@dataclass
class View:
    role: str = "Leadership"
    department: str = ""
    staff_id: str = ""
    staff_name: str = ""

    @property
    def label(self) -> str:
        if self.role == "Program manager" and self.department:
            return f"Program manager · {self.department}"
        if self.role == "Staff member" and self.staff_name:
            return f"Staff member · {self.staff_name}"
        return self.role

    def scope(self, events: pd.DataFrame, staff: pd.DataFrame) -> pd.DataFrame:
        """The events this role would look at first."""
        if self.role == "Program manager" and self.department:
            team = set(staff.loc[staff["department"] == self.department, "staff_id"])
            mask = (events["department"] == self.department) | events["staff"].apply(lambda s: bool(team & set(s)))
            return events[mask]
        if self.role == "Staff member" and self.staff_id:
            return events[events["staff"].apply(lambda s: self.staff_id in s) | (events["event_type"] == "MOD")]
        if self.role == "Group reservations":
            mask = (events["event_type"].isin([*C.GROUP_EVENT_TYPES, "lodge stay", "vehicle", "room booking"])
                    | events["source"].isin(["group_estimates", "lodge"])
                    | (events["department"] == "Groups & Military"))
            return events[mask]
        return events

    def scope_violations(self, violations: pd.DataFrame, scoped_events: pd.DataFrame,
                         staff: pd.DataFrame) -> pd.DataFrame:
        if self.role == "Leadership" or violations.empty:
            return violations
        ids = set(scoped_events["event_id"])
        mask = violations["event_ids"].apply(lambda e: bool(ids & set(e)))
        if self.role == "Staff member" and self.staff_name:
            # Their events' program/resource conflicts, plus staff rules about them (not colleagues).
            mask = (mask & ~violations["rule_id"].isin(rules.STAFF_RULES)) | (violations["subject"] == self.staff_name)
        if self.role == "Program manager" and self.department:
            team = set(staff.loc[staff["department"] == self.department, "name"])
            mask |= violations["subject"].isin(team)
        return violations[mask]


@dataclass
class Context:
    snap: data.Snapshot
    violations: pd.DataFrame
    attention: pd.DataFrame
    view: View
    default_day: date

    @cached_property
    def events(self) -> pd.DataFrame:
        """Events in the current view (worked out once per run)."""
        return self.view.scope(self.snap.events, self.snap.staff)

    @cached_property
    def scoped_violations(self) -> pd.DataFrame:
        return self.view.scope_violations(self.violations, self.events, self.snap.staff)

    @cached_property
    def volunteer_ids(self) -> set[str]:
        staff = self.snap.staff
        return set(staff.loc[staff["role"] == "volunteer", "staff_id"])

    @cached_property
    def ski_sync(self) -> dict:
        """(day, "AM" / "PM") -> Salesforce ski bookings against the ski sheet (roundup/skisync.py)."""
        return skisync.lookup(self.snap.ski_sync)

    @cached_property
    def ski_sheet_days(self) -> set[date]:
        """Days the imported ski sheet covers."""
        return skisync.sheet_days(self.snap.events)

    @cached_property
    def ski_duplicates(self) -> set[str]:
        """Salesforce ski lesson offerings on days the ski sheet covers: the same lessons, seen twice."""
        return skisync.duplicate_ids(self.snap.events)

    def fold_ski(self, events: pd.DataFrame) -> pd.DataFrame:
        """Each ski lesson once: leave out the Salesforce copy where the ski sheet has the lesson
        with its instructor. Home and Calendar use this; the ski board and the pop-up show both."""
        dup = self.ski_duplicates
        return events[~events["event_id"].isin(dup)] if dup and not events.empty else events

    @property
    def first_day(self) -> date:
        return pd.Timestamp(self.snap.window[0]).date() if self.snap.window[0] else self.snap.events["start"].min().date()

    @property
    def last_day(self) -> date:
        return pd.Timestamp(self.snap.window[1]).date() if self.snap.window[1] else self.snap.events["end"].max().date()

    def staff_name(self, staff_id: str) -> str:
        return self._names.get(staff_id, staff_id)

    @cached_property
    def _names(self) -> dict[str, str]:
        return dict(zip(self.snap.staff["staff_id"], self.snap.staff["name"]))

    def event(self, event_id: str):
        hit = self.snap.events[self.snap.events["event_id"] == event_id]
        return None if hit.empty else hit.iloc[0]


def _sidebar_mode() -> str:
    """Pick real or sample data. Without data/raw/ only sample mode exists."""
    if not has_real_data():
        return "sample"
    default = data.resolve_mode()
    with st.expander("Data source", icon=":material/database:"):
        choice = st.radio(
            "Data", ["Real snapshot", "Sample data"], index=0 if default == "real" else 1, key="data_mode",
            label_visibility="collapsed",
            help="Real = the snapshot in data/raw/ (stays on this machine). Sample = invented names, safe to share.")
    return "real" if choice == "Real snapshot" else "sample"


def _sidebar_view(staff: pd.DataFrame) -> View:
    role = st.selectbox("View as", C.VIEW_ROLES, key="view_role",
                        help="Shows what each role looks at first. There is no login in this draft.")
    view = View(role=role)
    if role == "Program manager":
        depts = [d for d in C.DEPARTMENTS if d != C.UNASSIGNED]
        view.department = st.selectbox("Your program", depts, key="view_dept",
                                       help="Program schedules opens on this program's calendar.")
    elif role == "Staff member":
        people = staff.sort_values("name")
        if people.empty:
            st.caption("No staff found on the shared calendars.")
        else:
            labels = dict(zip(people["staff_id"], people["name"] + " · " + people["role"]))
            sid = st.selectbox("Person", list(labels), format_func=labels.get, key="view_person")
            view.staff_id, view.staff_name = sid, dict(zip(people["staff_id"], people["name"]))[sid]
    return view


def context() -> Context:
    """Load (cached) and render the sidebar controls. app.py calls this once per run.

    Sidebar order (under the page list): View as, Dark mode, then the data
    source tucked into an expander. Containers keep that order even though the
    data source has to be read first.
    """
    view_box = st.sidebar.container()
    settings_box = st.sidebar.container()
    with settings_box:
        theme_switch()
        mode = _sidebar_mode()
    snap, violations, attention = _load(mode, data.snapshot_stamp(mode))
    with view_box:
        view = _sidebar_view(snap.staff)
    return Context(snap, violations, attention, view, data.app_today(snap.events, snap.mode, snap.window))


# ---------------------------------------------------------------------------
# Branding, light and dark
# ---------------------------------------------------------------------------
# Page colors are CSS variables; a tiny script marks <html data-rb-theme="dark">
# when Streamlit's dark theme is active, so the same CSS serves both modes.
# Components that render in their own frame (the calendar) and charts get
# colors from is_dark() instead.
LIGHT = {"heading": C.NAVY, "ink": C.INK, "muted": C.GREY, "card": C.WHITE, "surface": C.NAVY_TINT_10,
         "border": "#D5DCE3", "grid": "#E3E7EC", "today": "#EEF3F8", "accent": C.ORANGE, "link": C.NAVY,
         "chip_bg": C.WHITE}
DARK = {"heading": "#9CC3E6", "ink": "#F2F4F7", "muted": "#A9AFB8", "card": "#151A24", "surface": "#1A1F2B",
        "border": "#2B3240", "grid": "#262C38", "today": "#17233A", "accent": C.ORANGE, "link": "#9CC3E6",
        "chip_bg": "#151A24"}


def is_dark() -> bool:
    try:
        return (st.context.theme.type or "light") == "dark"
    except Exception:  # noqa: BLE001 - no browser context (tests)
        return False


def pal() -> dict[str, str]:
    return DARK if is_dark() else LIGHT


def _vars(p: dict[str, str], dark: bool) -> str:
    out = [f"--rb-{k}:{v};" for k, v in p.items()]
    for key in C.CALENDARS:
        sw = calendars.swatch(key, dark)
        out += [f"--cal-{key}-bar:{sw['bar']};", f"--cal-{key}-fill:{sw['fill']};", f"--cal-{key}-text:{sw['text']};"]
    return "".join(out)


_THEME_MARKER = """
<script>
(function () {
  if (window.__rbThemeMarker) return;
  window.__rbThemeMarker = true;
  function apply() {
    var app = document.querySelector('.stApp') || document.body;
    var m = (getComputedStyle(app).backgroundColor || '').match(/\\d+/g);
    if (!m) return;
    var lum = 0.2126 * m[0] + 0.7152 * m[1] + 0.0722 * m[2];
    var mode = lum < 128 ? 'dark' : 'light';
    if (document.documentElement.dataset.rbTheme !== mode) document.documentElement.dataset.rbTheme = mode;
  }
  apply();
  setInterval(apply, 800);
})();
</script>"""


def inject_css() -> None:
    dept_rules = "\n".join(
        f".rb-dept-{i} {{ background:{d['bg']}; color:{d['text']}; }}" for i, d in enumerate(C.DEPARTMENTS.values()))
    cal_rules = "\n".join(
        f".rb-cal-{k} {{ --bar: var(--cal-{k}-bar); --fill: var(--cal-{k}-fill); --text: var(--cal-{k}-text); }}\n"
        f".st-key-calon_{k} label > span + div {{ border-color: var(--cal-{k}-bar) !important; }}\n"
        f".st-key-calon_{k} label:has(input:checked) > span + div "
        f"{{ background-color: var(--cal-{k}-bar) !important; border-color: var(--cal-{k}-bar) !important; }}\n"
        f'[class*="st-key-evb-{k}-"] button {{ background: var(--cal-{k}-fill) !important; '
        f"border:1px solid var(--cal-{k}-bar) !important; border-left:5px solid var(--cal-{k}-bar) !important; "
        f"color: var(--cal-{k}-text) !important; }}"
        for k in C.CALENDARS)
    st.html(f"""
<style>
@import url('{C.GOOGLE_FONTS_URL}');
:root {{ {_vars(LIGHT, False)} }}
html[data-rb-theme="dark"] {{ {_vars(DARK, True)} }}
html, body, p, li, label, input, textarea, select, td, th, .stMarkdown, [data-testid="stMetricValue"],
[data-testid="stMetricLabel"], [data-testid="stCaptionContainer"] {{ font-family: {C.BODY_FONT_STACK}; }}
h1, h2, h3, h4, h5, h6, .rb-heading {{ font-family: {C.HEADING_FONT_STACK} !important; color: var(--rb-heading);
  font-weight: 700 !important; letter-spacing: .01em; }}
h1 {{ font-size: 2.1rem !important; padding-top: .2rem !important; }}
.stButton button, .stDownloadButton button, .stLinkButton a, .stFormSubmitButton button {{
  font-family: {C.HEADING_FONT_STACK}; font-weight: 700; letter-spacing: .03em; border-radius: 8px; }}
.block-container {{ padding-top: 3rem !important; }}
@media (prefers-reduced-motion: reduce) {{ *, *::before, *::after {{ animation: none !important;
  transition: none !important; scroll-behavior: auto !important; }} }}
a:focus-visible, button:focus-visible, [role="button"]:focus-visible, input:focus-visible,
[tabindex]:focus-visible {{ outline: 3px solid var(--rb-link) !important; outline-offset: 2px !important; }}
.rb-header {{ display:flex; align-items:center; gap:1.25rem; padding:.1rem 0 .55rem 0;
  border-bottom: 3px solid var(--rb-accent); margin-bottom: .75rem; flex-wrap: wrap; }}
.rb-header img {{ height: 52px; width: auto; }}
.rb-wordmark {{ font-family:{C.HEADING_FONT_STACK}; font-weight:700; color:var(--rb-heading); font-size:1.25rem;
  text-transform: uppercase; letter-spacing:.06em; line-height:1.1; }}
.rb-app {{ font-family:{C.HEADING_FONT_STACK}; font-weight:700; color:var(--rb-heading); font-size:1.15rem; margin:0; }}
.rb-sub {{ color:var(--rb-muted); font-size:.88rem; }}
.rb-asof {{ margin-left:auto; text-align:right; color:var(--rb-ink); font-size:.88rem; }}
.rb-banner {{ background:var(--rb-surface); border-left:6px solid var(--rb-heading); color:var(--rb-ink);
  padding:.55rem .9rem; border-radius:6px; margin-bottom:.8rem; }}
.rb-chip {{ display:inline-block; padding:.05rem .45rem; border-radius:4px; font-size:.78rem; font-weight:700;
  margin-right:.3rem; white-space:nowrap; }}
{dept_rules}
{cal_rules}
.rb-cal {{ display:inline-flex; align-items:center; gap:.3rem; padding:.02rem .45rem .02rem .35rem;
  border-radius:999px; font-size:.78rem; font-weight:700; margin-right:.35rem; white-space:nowrap;
  background: var(--fill); color: var(--text); border:1px solid var(--bar); }}
.rb-dot {{ width:.62rem; height:.62rem; border-radius:50%; background: var(--bar); display:inline-block; flex:none; }}
.rb-status {{ display:inline-block; padding:.02rem .45rem; border-radius:4px; font-size:.78rem; font-weight:700;
  border:2px solid var(--rb-heading); color:var(--rb-heading); background:var(--rb-chip_bg); margin-right:.3rem;
  white-space:nowrap; }}
.rb-status-hold, .rb-status-request {{ border-style:dashed; }}
.rb-status-draft, .rb-status-estimate {{ border-style:dotted; color:var(--rb-muted); border-color:var(--rb-muted); }}
.rb-status-cancelled {{ text-decoration: line-through; color:var(--rb-muted); border-color:var(--rb-muted); }}
.rb-line {{ padding:.15rem 0; line-height:1.55; }}
.rb-muted {{ color:var(--rb-muted); }}
.rb-alert {{ border-left:5px solid var(--rb-accent); padding:.15rem .7rem; margin:.25rem 0 .45rem 0; }}
.rb-check {{ border-left:5px dashed var(--rb-muted); padding:.15rem .7rem; margin:.25rem 0 .45rem 0; }}
.rb-footer {{ margin-top:2.5rem; padding-top:.6rem; border-top:1px solid var(--rb-border); color:var(--rb-muted);
  font-size:.85rem; text-align:center; }}
.rb-stats {{ display:flex; flex-wrap:wrap; gap:.5rem; margin:.1rem 0 .6rem 0; }}
.rb-stat {{ display:inline-flex; align-items:baseline; gap:.35rem; padding:.25rem .7rem; border-radius:999px;
  background:var(--rb-surface); color:var(--rb-ink); font-size:.86rem; border:1px solid var(--rb-border); }}
.rb-stat b {{ font-size:1rem; color:var(--rb-heading); }}
.rb-stat.rb-stat-alert {{ border:2px solid var(--rb-accent); }}
.rb-board-wrap {{ max-height: 640px; overflow:auto; border:1px solid var(--rb-border); border-radius:8px; }}
.rb-board {{ width:100%; border-collapse:separate; border-spacing:0; font-size:.92rem; }}
.rb-board thead th {{ text-align:left; font-weight:700; color:var(--rb-muted); padding:.45rem .55rem;
  border-bottom:2px solid var(--rb-border); position:sticky; top:0; background:var(--rb-card); z-index:2;
  font-size:.8rem; text-transform:uppercase; letter-spacing:.05em; }}
.rb-board td, .rb-board tbody th {{ padding:.35rem .55rem; border-bottom:1px solid var(--rb-border); vertical-align:top;
  color:var(--rb-ink); text-align:left; }}
.rb-board .rb-name {{ font-weight:700; white-space:nowrap; position:sticky; left:0; background:var(--rb-card);
  z-index:1; }}
.rb-board tbody tr:hover td, .rb-board tbody tr:hover .rb-name {{ background: var(--rb-surface); }}
.rb-board tr.rb-section td {{ background:var(--rb-surface); color:var(--rb-muted); font-size:.75rem; font-weight:700;
  text-transform:uppercase; letter-spacing:.08em; padding:.35rem .55rem; }}
.rb-board tr.rb-total td, .rb-board tr.rb-total .rb-name {{ border-top:2px solid var(--rb-border);
  background:var(--rb-surface); }}
.rb-kv {{ display:grid; grid-template-columns: 8rem 1fr; gap:.4rem 1rem; margin:.5rem 0 .9rem 0; }}
.rb-kv dt {{ color:var(--rb-muted); font-weight:700; font-size:.78rem; text-transform:uppercase; letter-spacing:.05em;
  padding-top:.15rem; }}
.rb-kv dd {{ margin:0; color:var(--rb-ink); line-height:1.5; }}
.rb-fix {{ display:block; color:var(--rb-muted); margin-top:.15rem; }}
.rb-ok {{ border-left:5px solid {C.GREEN}; padding:.25rem .7rem; margin:.1rem 0 .6rem 0; color:var(--rb-ink); }}
.rb-attn {{ border-left:5px solid var(--rb-accent); background:var(--rb-card); padding:.4rem .8rem;
  margin:.1rem 0 .3rem 0; border-radius:0 6px 6px 0; color:var(--rb-ink); line-height:1.45; }}
.rb-attn.rb-attn-check {{ border-left-style:dashed; border-left-color:var(--rb-muted); }}
.rb-attn .rb-kind {{ font-weight:700; }}
.rb-cell {{ display:block; border-left:4px solid var(--bar); background:var(--fill); color:var(--text);
  border-radius:6px; padding:.2rem .45rem; margin:.05rem 0; line-height:1.3; }}
.rb-cell small {{ display:block; opacity:.85; font-size:.78rem; }}
.rb-cell.rb-off {{ border-left:4px solid var(--rb-muted); background:transparent; color:var(--rb-muted);
  font-style: italic; }}
.rb-cell.rb-open {{ border-left:4px dotted var(--rb-border); background:transparent; color:var(--rb-muted); }}
.rb-cell.rb-cancelled {{ text-decoration: line-through; opacity:.75; }}
.rb-cell.rb-unstaffed {{ border-left:4px solid var(--rb-accent); }}
.rb-cell.rb-sync {{ border-left:4px solid var(--rb-muted); background:transparent; color:var(--rb-ink);
  font-weight:700; }}
.rb-cell.rb-sync small {{ font-weight:400; opacity:1; color:var(--rb-muted); }}
.rb-cell.rb-sync.rb-sync-ok {{ border-left-color:{C.GREEN}; }}
.rb-cell.rb-sync.rb-sync-alert {{ border-left-color:var(--rb-accent); }}
.rb-cell.rb-sync.rb-sync-alert small {{ color:var(--rb-ink); font-weight:700; }}
.rb-board tr.rb-summary td, .rb-board tr.rb-summary .rb-name {{ background:var(--rb-surface);
  border-bottom:2px solid var(--rb-border); }}
.rb-legend {{ display:flex; flex-wrap:wrap; gap:.35rem .2rem; align-items:center; font-size:.82rem; }}
.rb-calgroup {{ font-size:.72rem; font-weight:700; text-transform:uppercase; letter-spacing:.08em;
  color:var(--rb-muted); margin:.6rem 0 .1rem 0; }}
.rb-calhead {{ font-family:{C.HEADING_FONT_STACK}; font-weight:700; font-size:1rem; color:var(--rb-heading);
  margin:.1rem 0 .2rem 0; }}
.rb-allday-row {{ display:flex; flex-wrap:wrap; align-items:center; gap:.3rem; margin:.1rem 0 .5rem 0; }}
.rb-allday-label {{ font-size:.75rem; font-weight:700; text-transform:uppercase; letter-spacing:.08em;
  color:var(--rb-muted); margin-right:.3rem; }}
.rb-allday {{ display:inline-block; border-left:4px solid var(--bar); background:var(--fill); color:var(--text);
  border-radius:6px; padding:.12rem .55rem; font-size:.84rem; line-height:1.35; max-width:22rem; overflow:hidden;
  text-overflow:ellipsis; white-space:nowrap; }}
.rb-agenda-day {{ font-family:{C.HEADING_FONT_STACK}; font-weight:700; color:var(--rb-heading); font-size:1.05rem;
  border-bottom:1px solid var(--rb-border); padding:.6rem 0 .2rem 0; margin-bottom:.2rem; }}
.rb-agenda-day.rb-is-today {{ border-bottom:3px solid var(--rb-accent); }}
[class*="st-key-calon_"] {{ margin-bottom:-.55rem; }}
[class*="st-key-calon_"] label > span + div {{ border-width:2px !important; }}
[class*="st-key-calon_"] label:has(input:checked) > span + div svg {{ stroke: var(--rb-card) !important;
  color: var(--rb-card) !important; }}
[class*="st-key-calon_"] label p {{ font-size:.9rem; }}
[class*="st-key-evb-"] {{ margin-bottom:-.55rem; }}
[class*="st-key-evb-"] button {{ justify-content:flex-start !important; text-align:left; padding:.3rem .5rem !important;
  min-height:0 !important; border-radius:6px !important; font-family:{C.BODY_FONT_STACK} !important;
  font-weight:400 !important; letter-spacing:0 !important; }}
[class*="st-key-evb-"] button p {{ font-size:.8rem !important; line-height:1.3; white-space:normal; text-align:left; }}
[class*="st-key-evb-"] button:hover {{ filter: brightness(.97); }}
[class*="st-key-evb-"][class*="-p-"] button {{ border-style:dashed !important; background-image:
  repeating-linear-gradient(135deg, transparent 0 6px, rgba(127,127,127,.14) 6px 12px) !important; }}
[class*="st-key-evb-"][class*="-x-"] button p {{ text-decoration: line-through; opacity:.75; }}
.rb-dayhead {{ font-family:{C.HEADING_FONT_STACK}; font-weight:700; color:var(--rb-muted); text-transform:uppercase;
  font-size:.8rem; letter-spacing:.05em; border-bottom:2px solid var(--rb-border); padding:.2rem 0 .25rem 0;
  margin-bottom:.4rem; display:flex; gap:.35rem; align-items:baseline; }}
.rb-dayhead b {{ color:var(--rb-heading); font-size:1.05rem; }}
.rb-dayhead .rb-muted {{ margin-left:auto; font-size:.75rem; }}
.rb-dayhead.rb-is-today {{ border-bottom:3px solid var(--rb-accent); }}
.rb-empty {{ font-size:.8rem; padding:.2rem 0; }}
.rb-pagehint {{ color:var(--rb-muted); margin:0 0 .35rem 0; }}
.st-key-home_links [data-testid="stPageLink"] p {{ white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.st-key-home_links [data-testid="stPageLink"] {{ margin-bottom:-.35rem; }}
.st-key-cal_title p, .st-key-home_title p, .st-key-prog_title p {{ font-family:{C.HEADING_FONT_STACK};
  font-weight:700; font-size:1.3rem; color:var(--rb-heading); margin:.2rem 0 0 0; white-space:nowrap; }}
</style>{_THEME_MARKER}""", unsafe_allow_javascript=True)


# ---------------------------------------------------------------------------
# Dark mode switch
# ---------------------------------------------------------------------------
# Streamlit remembers the chosen theme per page address in localStorage; this
# sets it for every page, then reloads so the new theme applies everywhere.
PAGE_PATHS = ["/", "/calendar", "/programs", "/availability", "/conflicts", "/staff", "/resources", "/health"]


# Page objects by name, filled in by app.py so pages can link to each other.
PAGES: dict = {}


def _queue_theme() -> None:
    st.session_state["_rb_apply_theme"] = "Dark" if st.session_state.get("ui_dark") else "Light"


def theme_switch() -> None:
    st.toggle("Dark mode", value=is_dark(), key="ui_dark", on_change=_queue_theme,
              help="Switch between light and dark. Your choice is remembered in this browser.")
    choice = st.session_state.pop("_rb_apply_theme", None)
    if choice:
        paths = ",".join(f"'{p}'" for p in PAGE_PATHS)
        st.html(f"""<script>
(function () {{
  var v = JSON.stringify('{choice}');
  [{paths}].forEach(function (p) {{ window.localStorage.setItem('stActiveTheme-' + p + '-v2', v); }});
  window.localStorage.setItem('stActiveTheme-' + window.location.pathname + '-v2', v);
  window.location.reload();
}})();
</script>""", unsafe_allow_javascript=True)


def _logo_html() -> str:
    path = C.ROOT / C.LOGO_PATH
    if path.exists():
        b64 = base64.b64encode(path.read_bytes()).decode()
        return f'<img src="data:image/png;base64,{b64}" alt="{html.escape(C.LOGO_ALT)}">'
    return f'<div class="rb-wordmark" role="img" aria-label="{html.escape(C.ORG_NAME)}">National<br>Ability Center</div>'


def fmt_stamp(text: str) -> str:
    try:
        ts = pd.Timestamp(text)
        return f"{ts:%a %b} {ts.day}, {rules.fmt_time(ts)}"
    except (ValueError, TypeError):
        return text or "unknown"


def header(ctx: Context) -> None:
    snap = ctx.snap
    window = ""
    if snap.window[0]:
        a, b = pd.Timestamp(snap.window[0]), pd.Timestamp(snap.window[1])
        window = f" · covers {a:%b} {a.day} – {b:%b} {b.day}, {b:%Y}"
    st.markdown(f"""
<div class="rb-header">
  {_logo_html()}
  <div><p class="rb-app">{html.escape(C.APP_NAME)}</p><div class="rb-sub">{html.escape(C.TAGLINE)}</div></div>
  <div class="rb-asof"><strong>Data as of {html.escape(fmt_stamp(snap.refreshed_at))}</strong>{html.escape(window)}<br>
  <span class="rb-muted">Viewing as {html.escape(ctx.view.label)}</span></div>
</div>""", unsafe_allow_html=True)
    if snap.mode == "sample":
        st.markdown(
            '<div class="rb-banner" role="note"><strong>ⓘ Sample data.</strong> Invented names and bookings shaped '
            "like the real snapshot. Nothing here is a real person or reservation.</div>", unsafe_allow_html=True)


def footer() -> None:
    st.markdown(f'<div class="rb-footer">{html.escape(C.ORG_NAME)} · {html.escape(C.FOOTER_LINE)}<br>'
                f'{html.escape(C.APP_NAME)} is a read-only draft: it never changes Outlook, Metabase or Salesforce.</div>',
                unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Small renderers
# ---------------------------------------------------------------------------
_DEPT_INDEX = {name: i for i, name in enumerate(C.DEPARTMENTS)}


def dept_chip(dept: str) -> str:
    d = C.DEPARTMENTS.get(dept, C.DEPARTMENTS[C.UNASSIGNED])
    i = _DEPT_INDEX.get(dept, _DEPT_INDEX[C.UNASSIGNED])
    return f'<span class="rb-chip rb-dept-{i}" title="{html.escape(dept)}">{html.escape(d["tag"])}</span>'


def status_badge(status: str) -> str:
    s = C.STATUSES.get(status, {"label": status.title(), "icon": "•"})
    return f'<span class="rb-status rb-status-{html.escape(status)}">{s["icon"]} {html.escape(s["label"])}</span>'


def status_text(status: str) -> str:
    s = C.STATUSES.get(status, {"label": status.title(), "icon": "•"})
    return f"{s['icon']} {s['label']}"


# Plain words for event types that read as jargon.
TYPE_LABELS = {"offering": "bookable offering (Salesforce)", "GF shift": "group facilitator shift",
               "MOD": "manager on duty", "flex": "flex instructor", "on call": "on call (flex)",
               "vehicle": "vehicle booking"}


def type_label(ev) -> str:
    return TYPE_LABELS.get(ev["event_type"], ev["event_type"])


def when_text(ev) -> str:
    start, end = ev["start"], ev["end"]
    if ev["all_day"]:
        last = end - pd.Timedelta(days=1)
        if last.date() <= start.date():
            return f"{start:%a %b} {start.day} · all day"
        return f"{start:%a %b} {start.day} – {last:%a %b} {last.day} · all day"
    text = f"{start:%a %b} {start.day} · {rules.fmt_range(start, end)}"
    if ev["buffer_before_min"] or ev["buffer_after_min"]:
        s2 = start - pd.Timedelta(minutes=int(ev["buffer_before_min"]))
        e2 = end + pd.Timedelta(minutes=int(ev["buffer_after_min"]))
        text += f" (staff {rules.fmt_range(s2, e2)})"
    return text


def event_line(ev, ctx: Context | None = None, show_staff: bool = True) -> str:
    """One-line HTML summary: status, department, time, title, staff."""
    time_part = "All day" if ev["all_day"] else rules.fmt_range(ev["start"], ev["end"])
    staff = ""
    if show_staff and ctx is not None and len(ev["staff"]):
        names = [ctx.staff_name(s) for s in ev["staff"][:4]]
        more = f" +{len(ev['staff']) - 4}" if len(ev["staff"]) > 4 else ""
        staff = f' <span class="rb-muted">· {html.escape(", ".join(names))}{more}</span>'
    title = html.escape(ev["title"])
    if ev["status"] == "cancelled":
        title = f"<s>{title}</s>"
    badge = "" if ev["status"] == "confirmed" else status_badge(ev["status"])
    return (f'<div class="rb-line">{cal_chip(ev.get("cal", "other"))}{badge}'
            f'<strong>{html.escape(time_part)}</strong> {title}{staff}</div>')


def source_label(ev) -> str:
    return {"outlook": f"Outlook · {ev['calendar']}", "portal": "Salesforce offering (through Metabase)",
            "lodge": "Booker25 lodge reservation (through Metabase)",
            "group_estimates": "Salesforce group opportunity (through Metabase, an estimate)",
            "manual": f"Manual drop · {ev['calendar']}",
            "ski_schedule": "Ski & Snowboard sheet (imported file)",
            "school_district": f"{C.SCHOOL_DISTRICT_LABEL} schedule (manual import)"}.get(ev["source"], ev["source"])


# A suggested next step for each kind of "needs attention" item.
ATTENTION_FIXES = (
    ("no instructor", "Assign an instructor. Anyone listed under Flex (on call) on the ski board is free to cover."),
    ("Not Staffed", "Assign staff on the program's calendar."),
    ("not on the ski sheet", "Add the lesson to the ski sheet with an instructor, or check in Salesforce whether "
                             "the booking was cancelled. If the sheet changed since it was imported, import it again."),
    ("Overbooked", "Check the roster and the limit in Salesforce."),
    ("expected staff", "Assign the remaining staff, or confirm the lower number is fine."),
    ("TBD", "Confirm the details with the program team."),
)


def attention_fix(reason: str) -> str:
    return next((fix for word, fix in ATTENTION_FIXES if word.lower() in reason.lower()),
                "Look at it at the next scheduling meeting.")


def problems_for(ctx: Context, event_id: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Rule hits (not dismissed) and "needs attention" items that involve one event."""
    v = ctx.violations
    if not v.empty:
        v = v[v["event_ids"].apply(lambda ids: event_id in ids) & ~v["key"].isin(dismissed())]
    a = ctx.attention
    if not a.empty:
        a = a[a["event_id"] == event_id]
    return v, a


def _problems_html(v: pd.DataFrame, a: pd.DataFrame) -> str:
    out = []
    for r in v.sort_values("severity", key=lambda s: s.map({"conflict": 0, "check": 1})).to_dict("records"):
        kind = "Conflict" if r["severity"] == "conflict" else "Check"
        icon = "⚠" if r["severity"] == "conflict" else "ⓘ"
        cls = "rb-attn" if r["severity"] == "conflict" else "rb-attn rb-attn-check"
        fix = f"<span class='rb-fix'>Suggested fix: {html.escape(r['recommendation'])}</span>" if r["recommendation"] else ""
        out.append(f"<div class='{cls}'><span class='rb-kind'>{icon} {kind}: {html.escape(r['rule'])}.</span> "
                   f"{html.escape(r['message'])}{fix}</div>")
    for r in a.to_dict("records"):
        out.append(f"<div class='rb-attn rb-attn-check'><span class='rb-kind'>ⓘ To check:</span> "
                   f"{html.escape(r['reason'])}<span class='rb-fix'>Suggested fix: "
                   f"{html.escape(attention_fix(r['reason']))}</span></div>")
    return "".join(out)


def _kv(rows: list[tuple[str, str]]) -> str:
    return "<dl class='rb-kv'>" + "".join(f"<dt>{html.escape(k)}</dt><dd>{html.escape(str(v))}</dd>"
                                         for k, v in rows if v) + "</dl>"


def board_link(ev) -> tuple[str, str] | None:
    """(calendar key, label) of the program board this event appears on, if it has one."""
    for k in (ev.get("cals") or [ev.get("cal", "other")]):
        if C.CALENDARS.get(k, {}).get("view", "week") != "week":
            return k, f"Open the {calendars.label(k)} schedule"
    return None


def _half_total(half: dict) -> tuple[str, str]:
    """('Morning total', '9 booked in Salesforce across 6 lesson types · 10 lessons on the ski sheet. …')."""
    label = f"{skisync.HALF_WORDS[half['half']].title()} total"
    types = f"{half['offerings']} lesson type{'s' if half['offerings'] != 1 else ''}"
    if not half["on_sheet"]:
        return label, f"{skisync.booked_text(half)} in Salesforce across {types}."
    level, verdict = skisync.compare(half)
    text = f"{half['booked']} booked in Salesforce across {types} · {skisync.sheet_text(half)} on the ski sheet."
    return label, text + (f" {verdict}." if level in ("note", "alert") else " They match.")


def _staff_rows(ev, ctx: Context, crew: list[str]) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """(who is on it, the half day's totals). Salesforce never lists staff on an offering, so a ski
    lesson offering shows who the ski sheet has teaching that half day."""
    key = skisync.key_for(ev)
    half = ctx.ski_sync.get(key) if key else None
    total = [_half_total(half)] if half is not None and half["offerings"] else []
    if ev["source"] != "portal":
        return [("Staff", ", ".join(crew) if crew else ("Nobody assigned yet" if ev["event_type"] in
                                                         C.PROGRAM_EVENT_TYPES else ""))], total
    if crew:
        return [("Staff", ", ".join(crew))], total
    if half is not None:
        who = [("Instructors", skisync.staffing_text(half))]
        if half["instructors"]:
            who.append(("Teaching", ", ".join(sorted(ctx.staff_name(s) for s in half["instructors"]))))
        return who, total
    expected, assigned = ev["staff_expected"], ev["staff_assigned"]
    if pd.notna(expected) and expected > 0:
        return [("Staff", f"{int(assigned) if pd.notna(assigned) else 0} of {int(expected)} expected staff "
                          "assigned in Salesforce")], total
    return [("Staff", "Not listed in Salesforce. This program's own calendar shows who is on it.")], total


def event_detail(ev, ctx: Context, key: str = "") -> None:
    """Full details for one event: what, when, where, who, any problems with a fix, and links."""
    chips = "".join(cal_chip(k) for k in (ev.get("cals") or [ev.get("cal", "other")]))
    badge = "" if ev["status"] == "confirmed" else status_badge(ev["status"])
    st.markdown(f"{chips}{badge}<span class='rb-muted'>{html.escape(ev['department'])} · "
                f"{html.escape(type_label(ev))}</span>", unsafe_allow_html=True)
    vols = ctx.volunteer_ids
    crew = [ctx.staff_name(s) for s in ev["staff"] if s not in vols]
    helpers = [ctx.staff_name(s) for s in ev["staff"] if s in vols]
    rows = [("When", when_text(ev)), ("Where", ", ".join([x for x in [ev["location"], *ev["rooms"]] if x]))]
    who, total = _staff_rows(ev, ctx, crew)
    rows += who
    rows.append(("Volunteers", ", ".join(helpers)))
    if pd.notna(ev["capacity"]):
        left = ev["spots_remaining"]
        spots = "" if pd.isna(left) else (f" · overbooked by {int(-left)}" if left < 0 else
                                          f" · {int(left)} spot{'s' if left != 1 else ''} left")
        booked = int(ev["booked"]) if pd.notna(ev["booked"]) else "?"
        rows.append(("Signed up", f"{booked} of {int(ev['capacity'])}{spots}"))
    elif pd.notna(ev["booked"]):
        label = "On the roster" if ev["source"] == "ski_schedule" else "People"
        rows.append((label, f"{int(ev['booked'])}" + (" (estimate)" if ev["status"] == "estimate" else "")))
    rows += total
    if ev["group_name"] and ev["group_name"] != ev["title"]:
        rows.append(("Group", ev["group_name"]))
    if ev["program"] and ev["program"] != ev["title"]:
        rows.append(("Program", f"{ev['program']} ({ev['program_code']})" if ev["program_code"] else ev["program"]))
    rows += [("Vehicles", ", ".join(ev["vehicles"])), ("Equipment", ", ".join(ev["equipment"])),
             ("Notes", ev["notes"].replace(" | ", " · "))]
    if ev["parse_confidence"] != "high":
        rows.append(("Please check", "Some details were read from the entry's wording, so check the original if "
                                     "anything looks off."))
    st.markdown(_kv(rows), unsafe_allow_html=True)
    v, a = problems_for(ctx, ev["event_id"])
    if not v.empty or not a.empty:
        st.markdown(_problems_html(v, a), unsafe_allow_html=True)
    teams = rules.who_needs_to_know(ev, ctx.snap.staff)
    st.markdown(f"<span class='rb-muted'><strong>Who needs to know:</strong> {html.escape(' · '.join(teams))}</span>",
                unsafe_allow_html=True)
    links = st.columns([1, 1, 1.4], vertical_alignment="center")
    if ev["web_link"]:
        links[0].link_button(f"Open in {'Outlook' if ev['source'] == 'outlook' else 'Salesforce'}", ev["web_link"],
                             key=wkey("src", key, ev["event_id"]), icon=":material/open_in_new:")
    board = board_link(ev)
    if board and PAGES.get("programs") is not None:
        links[1].page_link(PAGES["programs"], label=board[1], icon=":material/view_timeline:",
                           query_params={"cal": board[0], "day": ev["start"].date().isoformat()})
    links[2].caption(f"Source: {source_label(ev)}"
                     + (f" · record {ev['source_id']}" if ev["source_id"] and not ev["web_link"] else ""))


def wkey(*parts) -> str:
    """Short, unique widget key from any values."""
    return hashlib.md5("|".join(map(str, parts)).encode()).hexdigest()[:12]


def _md(text: str) -> str:
    """Escape Markdown control characters in data shown via st.markdown."""
    return (html.escape(str(text), quote=False).replace("*", "\\*").replace("_", "\\_").replace("#", "\\#")
            .replace("[", "\\[").replace("$", "\\$"))


def event_expanders(events: pd.DataFrame, ctx: Context, key: str, limit: int = 150) -> None:
    vols = ctx.volunteer_ids
    for ev in events.head(limit).to_dict("records"):
        time_part = "All day" if ev["all_day"] else rules.fmt_time(ev["start"])
        status = "" if ev["status"] == "confirmed" else f"{status_text(ev['status'])} · "
        label = f"{status}{time_part} · {_md(ev['title'])}"
        crew = [ctx.staff_name(s) for s in ev["staff"] if s not in vols]
        if crew and ev["event_type"] in C.PROGRAM_EVENT_TYPES:
            # A list of same-time lessons is told apart by who is teaching each.
            label += f" · {_md(', '.join(crew[:2]))}" + (f" +{len(crew) - 2}" if len(crew) > 2 else "")
        with st.expander(label):
            event_detail(pd.Series(ev), ctx, key=key)
    if len(events) > limit:
        st.caption(f"Showing the first {limit} of {len(events)}. Narrow the filters to see the rest.")


# ---------------------------------------------------------------------------
# The day being looked at: one for Home, Calendar and Program schedules,
# kept in the address (?day=YYYY-MM-DD) so Back, refresh and shared links work.
# ---------------------------------------------------------------------------
DAY_KEY = "rb_day"


def current_day(ctx: Context) -> date:
    asked = st.query_params.get("day")
    if asked and asked != st.session_state.get("_rb_day_qp"):
        st.session_state["_rb_day_qp"] = asked
        try:
            st.session_state[DAY_KEY] = date.fromisoformat(asked)
        except ValueError:
            pass
    return st.session_state.setdefault(DAY_KEY, ctx.default_day)


def set_day(day: date) -> None:
    st.session_state[DAY_KEY] = day


def shift_day(days: int) -> None:
    st.session_state[DAY_KEY] = st.session_state.get(DAY_KEY, date.today()) + timedelta(days=days)


def keep_day_in_address(day: date) -> None:
    iso = day.isoformat()
    st.session_state["_rb_day_qp"] = iso
    if st.query_params.get("day") != iso:
        st.query_params["day"] = iso


def today(ctx: Context) -> date:
    """Today in Mountain time (real data) or the sample's own "today"."""
    return data.mountain_today() if ctx.snap.mode == "real" else ctx.default_day


# ---------------------------------------------------------------------------
# Filtering helpers
# ---------------------------------------------------------------------------
def on_day(events: pd.DataFrame, day: date) -> pd.DataFrame:
    start = pd.Timestamp(day)
    return events[(events["start"] < start + pd.Timedelta(days=1)) & (events["end"] > start)]


def in_range(events: pd.DataFrame, first: date, last: date) -> pd.DataFrame:
    return events[(events["start"] < pd.Timestamp(last) + pd.Timedelta(days=1)) & (events["end"] > pd.Timestamp(first))]


def date_range_input(label: str, ctx: Context, default_days: int = 7, key: str = "") -> tuple[date, date]:
    first = max(ctx.first_day, ctx.default_day - timedelta(days=0))
    last = min(ctx.last_day, ctx.default_day + timedelta(days=default_days - 1))
    picked = st.date_input(label, value=(first, last), min_value=ctx.first_day - timedelta(days=365),
                           max_value=ctx.last_day + timedelta(days=365), key=key, format="MM/DD/YYYY")
    if isinstance(picked, (list, tuple)):
        if len(picked) == 2:
            return picked[0], picked[1]
        if len(picked) == 1:
            return picked[0], picked[0]
    return first, last


# ---------------------------------------------------------------------------
# Downloads
# ---------------------------------------------------------------------------
EXPORT_COLUMNS = ["title", "status", "department", "event_type", "program", "program_code", "start", "end",
                  "all_day", "location", "rooms", "vehicles", "equipment", "staff", "group_name", "capacity",
                  "booked", "spots_remaining", "waitlisted", "notes", "calendar", "source", "web_link", "event_id"]


def downloads(events: pd.DataFrame, ctx: Context, name: str, key: str) -> None:
    """CSV and .ics of exactly what the page is showing."""
    out = events_for_csv(events)
    out["staff"] = events["staff"].apply(lambda ids: "; ".join(ctx.staff_name(s) for s in ids))
    stamp = datetime.now().strftime("%Y%m%d")
    c1, c2, c3 = st.columns([1, 1, 3])
    c1.download_button("Download CSV", out[EXPORT_COLUMNS].to_csv(index=False).encode("utf-8"),
                       file_name=f"roundup-{name}-{stamp}.csv", mime="text/csv", key=f"csv-{key}", on_click="ignore",
                       help="The events in the current view and filters, as a spreadsheet.")
    c2.download_button("Download .ics", to_ics(events, f"{C.APP_NAME} – {name}").encode("utf-8"),
                       file_name=f"roundup-{name}-{stamp}.ics", mime="text/calendar", key=f"ics-{key}",
                       on_click="ignore", help="Import into Outlook or Google Calendar (a copy; it won't sync).")
    c3.caption(f"{len(events)} events in this view.")


# ---------------------------------------------------------------------------
# Dismissed rule hits (this browser session only)
# ---------------------------------------------------------------------------
def dismissed() -> set[str]:
    return st.session_state.setdefault("dismissed", set())


def dismiss(key: str) -> None:
    dismissed().add(key)


def restore(key: str) -> None:
    dismissed().discard(key)


def active_violations(ctx: Context, include_checks: bool = False) -> pd.DataFrame:
    v = ctx.scoped_violations
    if v.empty:
        return v
    v = v[~v["key"].isin(dismissed())]
    return v if include_checks else v[v["severity"] == "conflict"]


# ---------------------------------------------------------------------------
# Calendars ("My calendars", like Outlook)
# ---------------------------------------------------------------------------
def cal_chip(key: str, text: str | None = None) -> str:
    """A colored pill naming a calendar (color plus a dot plus the name, never color alone)."""
    name = calendars.label(key) if text is None else text
    return (f'<span class="rb-cal rb-cal-{html.escape(key)}"><span class="rb-dot" aria-hidden="true"></span>'
            f'{html.escape(name)}</span>')


def cal_on() -> set[str]:
    """Calendars switched on. Kept for the whole browser session and shared by every page."""
    if "cal_on" not in st.session_state:
        st.session_state["cal_on"] = set(calendars.default_visible())
    return st.session_state["cal_on"]


def _sync_cal(key: str) -> None:
    if st.session_state.get(f"calon_{key}"):
        cal_on().add(key)
    else:
        cal_on().discard(key)


def _set_cals(keys) -> None:
    on = cal_on()
    on.clear()
    on.update(keys)
    for k in C.CALENDARS:
        st.session_state[f"calon_{k}"] = k in on


def _only_cal(key: str) -> None:
    _set_cals([key])


def calendar_counts(events: pd.DataFrame) -> dict[str, int]:
    counts: dict[str, int] = {}
    if "cals" in events.columns:
        for cs in events["cals"]:
            for k in cs:
                counts[k] = counts.get(k, 0) + 1
    return counts


def calendar_list(events: pd.DataFrame, title: str = "My calendars") -> set[str]:
    """Outlook-style calendar checklist, grouped, with a count for the current range.

    Each checkbox takes its calendar's color. Returns the calendars switched on.
    """
    on = cal_on()
    counts = calendar_counts(events)
    st.markdown(f'<div class="rb-calhead">{html.escape(title)}</div>', unsafe_allow_html=True)
    for group, keys in calendars.groups().items():
        st.markdown(f'<div class="rb-calgroup">{html.escape(group)}</div>', unsafe_allow_html=True)
        for k in keys:
            wk = f"calon_{k}"
            if wk not in st.session_state:
                st.session_state[wk] = k in on
            n = counts.get(k, 0)
            st.checkbox(f"{calendars.label(k)} ({n})", key=wk, on_change=_sync_cal, args=(k,))
    c1, c2 = st.columns(2)
    c1.button("All", key="cal_all", on_click=_set_cals, args=(list(C.CALENDARS),), type="tertiary",
              icon=":material/select_all:", help="Show every calendar")
    c2.button("Reset", key="cal_reset", on_click=_set_cals, args=(sorted(calendars.default_visible()),),
              type="tertiary", icon=":material/restart_alt:", help="Back to the default calendars")
    return set(on)


def calendar_picker_compact(events: pd.DataFrame, key: str) -> set[str]:
    """The same choice as a row of pills (for pages without a left rail)."""
    counts = calendar_counts(events)
    keys = [k for k in C.CALENDARS if counts.get(k)]
    picked = st.pills("Calendars", keys, selection_mode="multi", default=[k for k in keys if k in cal_on()],
                      format_func=lambda k: f"{calendars.label(k)} · {counts.get(k, 0)}", key=key,
                      label_visibility="collapsed")
    chosen = set(picked or [])
    hidden = cal_on() - set(keys)
    _set_cals(chosen | hidden)
    return chosen


# ---------------------------------------------------------------------------
# Event pop-up (one dialog for every page)
# ---------------------------------------------------------------------------
def nonce(name: str) -> int:
    """A counter for widget keys: bumping it gives a click-to-open widget a fresh, empty state."""
    return st.session_state.get(f"_rb_nonce_{name}", 0)


def bump(name: str) -> None:
    st.session_state[f"_rb_nonce_{name}"] = nonce(name) + 1


def open_details(ids, page: str, heading: str = "") -> None:
    st.session_state["_rb_dialog"] = {"ids": list(ids), "page": page, "heading": heading}


def _close_details() -> None:
    st.session_state.pop("_rb_dialog", None)


@st.dialog("Details", width="large", on_dismiss=_close_details)
def _details_dialog(ctx: Context, ids: list[str], heading: str) -> None:
    evs = ctx.snap.events[ctx.snap.events["event_id"].isin(ids)].sort_values(["start", "title"])
    if evs.empty:
        st.info("This event isn't in the current snapshot any more.")
        return
    if len(evs) == 1:
        ev = evs.iloc[0]
        st.markdown(f"### {_md(ev['title'])}")
        event_detail(ev, ctx, key="dlg")
        return
    st.markdown(f"### {_md(heading or f'{len(evs)} events')}")
    st.caption("Open any one for details, who needs to know and a link to the source.")
    event_expanders(evs, ctx, key="dlg", limit=80)


def show_details(ctx: Context, page: str) -> None:
    """Open the pop-up if a click on this page asked for it. Call once, at the end of the page."""
    d = st.session_state.get("_rb_dialog")
    if d and d.get("page") == page:
        _details_dialog(ctx, d["ids"], d.get("heading", ""))
    elif d:
        _close_details()


# ---------------------------------------------------------------------------
# Day timeline: one row per calendar, like a resource view in Outlook
# ---------------------------------------------------------------------------
TIMELINE_HIDE = (*C.SHIFT_LIKE_TYPES, "MOD", "on call", "time off")
_PLURAL = {"individual lesson": "lessons", "session": "sessions", "training": "trainings", "offering": "offerings",
           "day group": "groups", "overnight group": "groups", "camp": "camp sessions", "room booking": "room bookings",
           "vehicle": "vehicle trips", "lodge stay": "lodge stays", "meeting": "meetings"}
_DASH = {"confirmed": "solid", "hold": "dashed", "request": "dashed", "draft": "dotted", "estimate": "dotted"}


def _lanes(items: list[dict]) -> int:
    """Greedy lane packing by start time; sets item['lane'] and returns the lane count."""
    ends: list[pd.Timestamp] = []
    for it in sorted(items, key=lambda r: (r["s"], r["e"])):
        for i, end in enumerate(ends):
            if end <= it["s"]:
                ends[i] = it["e"]
                it["lane"] = i
                break
        else:
            ends.append(it["e"])
            it["lane"] = len(ends) - 1
    return len(ends)


def cluster_label(evs: list[dict]) -> str:
    """'10 lessons, 2 trainings' for a block of events shown as one."""
    kinds: dict[str, int] = {}
    for e in evs:
        kinds[e["event_type"]] = kinds.get(e["event_type"], 0) + 1
    parts = [f"{n} {_PLURAL.get(t, t + 's') if n > 1 else t}" for t, n in
             sorted(kinds.items(), key=lambda kv: -kv[1])[:2]]
    return ", ".join(parts) + (" and more" if len(kinds) > 2 else "")


def _cluster(cal: str, evs: list[dict]) -> dict:
    s, e = min(x["s"] for x in evs), max(x["e"] for x in evs)
    return {"cal": cal, "s": s, "e": e, "ids": [x["event_id"] for x in evs], "label": f"▦ {cluster_label(evs)}",
            "status": "confirmed", "tip_title": cluster_label(evs),
            "tip_when": rules.fmt_range(s, e), "tip_more": "Click to list them"}


def _single(cal: str, ev: dict, ctx: Context | None) -> dict:
    who = ""
    if ctx is not None and len(ev["staff"]):
        names = [ctx.staff_name(x) for x in ev["staff"][:3]]
        who = ", ".join(names) + (f" +{len(ev['staff']) - 3}" if len(ev["staff"]) > 3 else "")
    status = "" if ev["status"] == "confirmed" else f"{status_text(ev['status'])} · "
    return {"cal": cal, "s": ev["s"], "e": ev["e"], "ids": [ev["event_id"]], "label": f"{status}{ev['title']}",
            "status": ev["status"], "tip_title": ev["title"],
            "tip_when": rules.fmt_range(ev["start"], ev["end"]),
            "tip_more": " · ".join(x for x in [ev["location"], who] if x)}


def timeline_items(events: pd.DataFrame, day: date, ctx: Context | None = None,
                   max_lanes: int = 3) -> tuple[list[dict], pd.DataFrame]:
    """Bars for the day timeline (busy calendars collapse into counted blocks) and the all-day events."""
    day_ev = on_day(rules.active(events), day)
    day_ev = day_ev[~day_ev["event_type"].isin(TIMELINE_HIDE)]
    if day_ev.empty:
        return [], day_ev
    long = day_ev["all_day"] | ((day_ev["end"] - day_ev["start"]) >= pd.Timedelta(hours=14))
    all_day, timed = day_ev[long], day_ev[~long]
    lo, hi = pd.Timestamp(day), pd.Timestamp(day) + pd.Timedelta(days=1)
    items: list[dict] = []
    for cal, grp in timed.groupby("cal", sort=False):
        evs = []
        for ev in grp.to_dict("records"):
            ev["s"], ev["e"] = max(ev["start"], lo), min(ev["end"], hi)
            if ev["e"] > ev["s"]:
                evs.append(ev)
        bars = [_single(cal, ev, ctx) for ev in evs]
        if _lanes(bars) > max_lanes:
            # Busy calendar (a ski morning): one counted block per time slot.
            slots: dict[tuple, list[dict]] = {}
            for ev in evs:
                slots.setdefault((ev["s"], ev["e"]), []).append(ev)
            bars = [_cluster(cal, g) if len(g) > 1 else _single(cal, g[0], ctx) for g in slots.values()]
            if _lanes(bars) > max_lanes:
                bars = _merge_overlaps(cal, evs)
                _lanes(bars)
        items += bars
    return items, all_day


def _merge_overlaps(cal: str, evs: list[dict]) -> list[dict]:
    out, cur = [], []
    for ev in sorted(evs, key=lambda r: r["s"]):
        if cur and ev["s"] >= max(x["e"] for x in cur):
            out.append(_cluster(cal, cur) if len(cur) > 1 else _single(cal, cur[0], None))
            cur = []
        cur.append(ev)
    if cur:
        out.append(_cluster(cal, cur) if len(cur) > 1 else _single(cal, cur[0], None))
    return out


def allday_chips(all_day: pd.DataFrame, group_over: int = 2) -> list[dict]:
    """Chips for the all-day strip: one per event, or one counted chip for a calendar with more
    than `group_over` of them (a night of lodge rooms), so the strip stays one or two lines."""
    chips: list[dict] = []
    if all_day.empty:
        return chips
    rows = all_day.sort_values(["cal", "start"]).to_dict("records")
    for cal in dict.fromkeys(e["cal"] for e in rows):
        mine = [e for e in rows if e["cal"] == cal]
        if len(mine) > group_over:
            chips.append({"cal": cal, "text": f"{calendars.label(cal)} · {len(mine)} all day",
                          "tip": " · ".join(e["title"] for e in mine[:12]) + (" …" if len(mine) > 12 else "")})
            continue
        for e in mine:
            status = "" if e["status"] == "confirmed" else status_text(e["status"]) + " · "
            chips.append({"cal": cal, "text": f"{status}{e['title']}", "tip": calendars.label(cal)})
    return chips


def _allday_strip(all_day: pd.DataFrame) -> None:
    chips = allday_chips(all_day)
    if not chips:
        return
    pills = "".join(f'<span class="rb-allday rb-cal-{html.escape(c["cal"])}" title="{html.escape(c["tip"])}">'
                    f'{html.escape(c["text"])}</span>' for c in chips)
    st.markdown(f'<div class="rb-allday-row"><span class="rb-allday-label">All day</span>{pills}</div>',
                unsafe_allow_html=True)


def day_timeline(events: pd.DataFrame, day: date, ctx: Context, page: str, max_lanes: int = 3,
                 height_step: int = 30) -> None:
    """The day at a glance: a row per calendar, bars in calendar colors, click a bar for details."""
    import altair as alt

    items, all_day = timeline_items(events, day, ctx, max_lanes)
    _allday_strip(all_day)
    if not items:
        st.info("Nothing with a start and end time on the calendars that are switched on.")
        return
    dark = is_dark()
    order = {k: i for i, k in enumerate(C.CALENDARS)}
    rows, lookup = [], {}
    for n, it in enumerate(items):
        key = f"b{n}"
        lookup[key] = it
        rows.append({"key": key, "row": f"{order.get(it['cal'], 99):02d}|{calendars.label(it['cal'])}|{it['lane']}",
                     "cal": it["cal"], "s": it["s"].isoformat(), "e": it["e"].isoformat(),
                     "label": _fit(it["label"], it["e"] - it["s"]), "dash": _DASH.get(it["status"], "solid"),
                     "What": it["tip_title"], "When": it["tip_when"], "More": it["tip_more"] or " ",
                     "Calendar": calendars.label(it["cal"])})
    df = pd.DataFrame(rows)
    row_order = sorted(df["row"].unique())
    earliest = min(it["s"] for it in items)
    latest = max(it["e"] for it in items)
    base = pd.Timestamp(day)
    lo = min(base + pd.Timedelta(hours=7), earliest.floor("h"))
    hi = max(base + pd.Timedelta(hours=18), latest.ceil("h"))
    cals = [k for k in C.CALENDARS if k in set(df["cal"])]
    sw = {k: calendars.swatch(k, dark) for k in cals}
    fill = alt.Scale(domain=cals, range=[sw[k]["fill"] for k in cals])
    stroke = alt.Scale(domain=cals, range=[sw[k]["bar"] for k in cals])
    text_color = calendars.DARK_TEXT if dark else C.INK
    x = alt.X("s:T", title=None, scale=alt.Scale(domain=[lo.isoformat(), hi.isoformat()]),
              axis=alt.Axis(format="%-I %p", tickCount="hour", labelAngle=0,
                            grid=True, gridDash=[2, 3], orient="top", domain=False, ticks=False, labelPadding=6))
    y = alt.Y("row:N", title=None, sort=row_order,
              axis=alt.Axis(labelExpr="split(datum.value, '|')[2] == '0' ? split(datum.value, '|')[1] : ''",
                            labelLimit=200, labelFontWeight="bold", labelFontSize=12, ticks=False, domain=False,
                            labelPadding=10, grid=False))
    pick = alt.selection_point(name="pick", fields=["key"], on="click", empty=False)
    tooltip = ["What:N", "When:N", "Calendar:N", alt.Tooltip("More:N", title=" ")]
    bar_px = round(height_step * 0.78)
    bars = alt.Chart(df).mark_bar(cornerRadius=4, height=bar_px, cursor="pointer").encode(
        x=x, x2="e:T", y=y,
        fill=alt.Fill("cal:N", scale=fill, legend=None),
        stroke=alt.Stroke("cal:N", scale=stroke, legend=None),
        strokeDash=alt.StrokeDash("dash:N", scale=alt.Scale(domain=["solid", "dashed", "dotted"],
                                                            range=[[1, 0], [5, 3], [2, 2]]), legend=None),
        strokeWidth=alt.condition(pick, alt.value(2.5), alt.value(1)),
        tooltip=tooltip,
    ).add_params(pick)
    accent = alt.Chart(df).mark_tick(thickness=4, size=bar_px, xOffset=2, cornerRadius=2).encode(
        x="s:T", y=alt.Y("row:N", sort=row_order), color=alt.Color("cal:N", scale=stroke, legend=None),
        tooltip=tooltip)
    labels = alt.Chart(df).mark_text(align="left", baseline="middle", dx=9, fontSize=12, color=text_color,
                                     cursor="pointer").encode(
        x="s:T", y=alt.Y("row:N", sort=row_order), text="label:N", tooltip=tooltip)
    layers = [bars, accent, labels]
    now = data.mountain_now()
    if now.date() == day and lo <= pd.Timestamp(now) <= hi:
        now_df = pd.DataFrame({"t": [pd.Timestamp(now).isoformat()], "tag": [f"Now {rules.fmt_time(now)}"]})
        layers.append(alt.Chart(now_df).mark_rule(color=C.ORANGE, strokeWidth=2).encode(x="t:T"))
    chart = alt.layer(*layers).properties(height=alt.Step(height_step)).configure_view(stroke=None)
    state = st.altair_chart(chart, width="stretch", on_select="rerun", selection_mode="pick",
                            key=f"tl-{page}-{day}-{nonce('tl-' + page)}")
    picked = (state or {}).get("selection", {}).get("pick") if state else None
    if picked:
        hit = lookup.get(picked[0].get("key"))
        if hit:
            heading = f"{calendars.label(hit['cal'])} · {hit['tip_title']} · {hit['tip_when']}"
            open_details(hit["ids"], page, heading)
            bump("tl-" + page)
            st.rerun()


def _fit(text: str, length: pd.Timedelta) -> str:
    """Trim a label to roughly what fits in its bar (about 9 characters an hour)."""
    room = max(4, int(length.total_seconds() / 3600 * 9))
    return text if len(text) <= room else text[: room - 1].rstrip() + "…"
