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

import pandas as pd
import streamlit as st

from . import config as C
from . import data, rules
from .ics import to_ics
from .schema import events_for_csv

# ---------------------------------------------------------------------------
# Loading (cached; reloads when /refresh-data writes new files)
# ---------------------------------------------------------------------------


@st.cache_resource(show_spinner="Loading the schedule snapshot…", max_entries=4)
def _load(mode: str, stamp: float):
    snap = data.load_snapshot(mode)
    violations = rules.run_all_checks(snap.events, snap.staff, snap.resources, snap.window)
    attention = rules.needs_attention(snap.events)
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

    @property
    def events(self) -> pd.DataFrame:
        """Events in the current view."""
        return self.view.scope(self.snap.events, self.snap.staff)

    @property
    def scoped_violations(self) -> pd.DataFrame:
        return self.view.scope_violations(self.violations, self.events, self.snap.staff)

    @property
    def first_day(self) -> date:
        return pd.Timestamp(self.snap.window[0]).date() if self.snap.window[0] else self.snap.events["start"].min().date()

    @property
    def last_day(self) -> date:
        return pd.Timestamp(self.snap.window[1]).date() if self.snap.window[1] else self.snap.events["end"].max().date()

    def staff_name(self, staff_id: str) -> str:
        return self._names.get(staff_id, staff_id)

    @property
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
    choice = st.sidebar.radio(
        "Data", ["Real snapshot", "Sample data"], index=0 if default == "real" else 1, key="data_mode",
        help="Real = the snapshot in data/raw/ (stays on this machine). Sample = invented names, safe to share.")
    return "real" if choice == "Real snapshot" else "sample"


def _sidebar_view(staff: pd.DataFrame) -> View:
    st.sidebar.markdown("#### View as")
    role = st.sidebar.selectbox("Role", C.VIEW_ROLES, key="view_role",
                                help="Simulates what each role sees first. There is no login in this draft.")
    view = View(role=role)
    if role == "Program manager":
        depts = [d for d in C.DEPARTMENTS if d != C.UNASSIGNED]
        view.department = st.sidebar.selectbox("Department", depts, key="view_dept")
    elif role == "Staff member":
        people = staff.sort_values("name")
        if people.empty:
            st.sidebar.caption("No staff found on the shared calendars.")
        else:
            labels = dict(zip(people["staff_id"], people["name"] + " · " + people["role"]))
            sid = st.sidebar.selectbox("Person", list(labels), format_func=labels.get, key="view_person")
            view.staff_id, view.staff_name = sid, dict(zip(people["staff_id"], people["name"]))[sid]
    st.sidebar.caption(f"Showing: **{view.label}**")
    return view


def context() -> Context:
    """Load (cached) and render the sidebar controls. app.py calls this once per run."""
    mode = _sidebar_mode()
    snap, violations, attention = _load(mode, data.snapshot_stamp(mode))
    view = _sidebar_view(snap.staff)
    return Context(snap, violations, attention, view, data.app_today(snap.events, snap.mode))


# ---------------------------------------------------------------------------
# Branding
# ---------------------------------------------------------------------------
def inject_css() -> None:
    dept_rules = "\n".join(
        f".rb-dept-{i} {{ background:{d['bg']}; color:{d['text']}; }}" for i, d in enumerate(C.DEPARTMENTS.values()))
    st.markdown(f"""
<style>
@import url('{C.GOOGLE_FONTS_URL}');
html, body, p, li, label, input, textarea, select, td, th, .stMarkdown, [data-testid="stMetricValue"],
[data-testid="stMetricLabel"], [data-testid="stCaptionContainer"] {{ font-family: {C.BODY_FONT_STACK}; }}
h1, h2, h3, h4, h5, h6, .rb-heading {{ font-family: {C.HEADING_FONT_STACK} !important; color: {C.NAVY};
  font-weight: 700 !important; letter-spacing: .01em; }}
.stButton button, .stDownloadButton button, .stLinkButton a, .stFormSubmitButton button {{
  font-family: {C.HEADING_FONT_STACK}; font-weight: 700; text-transform: uppercase; letter-spacing: .04em;
  border-radius: 8px; }}
.rb-header {{ display:flex; align-items:center; gap:1.25rem; padding:.25rem 0 .6rem 0;
  border-bottom: 3px solid {C.ORANGE}; margin-bottom: .75rem; flex-wrap: wrap; }}
.rb-header img {{ height: 56px; width: auto; }}
.rb-wordmark {{ font-family:{C.HEADING_FONT_STACK}; font-weight:700; color:{C.NAVY}; font-size:1.35rem;
  text-transform: uppercase; letter-spacing:.06em; line-height:1.1; }}
.rb-app {{ font-family:{C.HEADING_FONT_STACK}; font-weight:700; color:{C.NAVY}; font-size:1.6rem; margin:0; }}
.rb-sub {{ color:{C.GREY}; font-size:.92rem; }}
.rb-asof {{ margin-left:auto; text-align:right; color:{C.INK}; font-size:.9rem; }}
.rb-banner {{ background:{C.NAVY_TINT_10}; border-left:6px solid {C.NAVY}; color:{C.INK}; padding:.6rem .9rem;
  border-radius:6px; margin-bottom:.8rem; }}
.rb-chip {{ display:inline-block; padding:.05rem .45rem; border-radius:4px; font-size:.78rem; font-weight:700;
  margin-right:.3rem; white-space:nowrap; }}
{dept_rules}
.rb-status {{ display:inline-block; padding:.02rem .45rem; border-radius:4px; font-size:.78rem; font-weight:700;
  border:2px solid {C.NAVY}; color:{C.NAVY}; background:{C.WHITE}; margin-right:.3rem; white-space:nowrap; }}
.rb-status-hold, .rb-status-request {{ border-style:dashed; }}
.rb-status-draft, .rb-status-estimate {{ border-style:dotted; color:{C.GREY}; border-color:{C.GREY}; }}
.rb-status-cancelled {{ text-decoration: line-through; color:{C.GREY}; border-color:{C.GREY}; }}
.rb-line {{ padding:.15rem 0; line-height:1.5; }}
.rb-muted {{ color:{C.GREY}; }}
.rb-alert {{ border-left:5px solid {C.ORANGE}; padding:.1rem .7rem; margin:.2rem 0 .4rem 0; }}
.rb-check {{ border-left:5px dashed {C.GREY}; padding:.1rem .7rem; margin:.2rem 0 .4rem 0; }}
.rb-footer {{ margin-top:2.5rem; padding-top:.6rem; border-top:1px solid {C.GREY_TINT_10}; color:{C.GREY};
  font-size:.85rem; text-align:center; }}
</style>""", unsafe_allow_html=True)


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
    return (f'<div class="rb-line">{status_badge(ev["status"])}{dept_chip(ev["department"])}'
            f'<strong>{html.escape(time_part)}</strong> {title}{staff}</div>')


def source_label(ev) -> str:
    return {"outlook": f"Outlook · {ev['calendar']}", "portal": "Salesforce portal offering (Metabase)",
            "lodge": "Booker25 lodge reservation (Metabase)",
            "group_estimates": "Salesforce group opportunity (Metabase, estimate)",
            "manual": f"Manual drop · {ev['calendar']}"}.get(ev["source"], ev["source"])


def event_detail(ev, ctx: Context, key: str = "") -> None:
    """Full details for one event, with who needs to know and a link to the source."""
    st.markdown(f"{status_badge(ev['status'])}{dept_chip(ev['department'])} "
                f"<span class='rb-muted'>{html.escape(ev['department'])} · {html.escape(ev['event_type'])}</span>",
                unsafe_allow_html=True)
    rows = [("When", when_text(ev))]
    where = ", ".join([x for x in [ev["location"], *ev["rooms"]] if x])
    if where:
        rows.append(("Where", where))
    if ev["program"]:
        rows.append(("Program", f"{ev['program']} ({ev['program_code']})" if ev["program_code"] else ev["program"]))
    if ev["group_name"]:
        rows.append(("Group", ev["group_name"]))
    if len(ev["staff"]):
        rows.append(("Staff", ", ".join(ctx.staff_name(s) for s in ev["staff"])))
    if ev["vehicles"]:
        rows.append(("Vehicles", ", ".join(ev["vehicles"])))
    if ev["equipment"]:
        rows.append(("Equipment", ", ".join(ev["equipment"])))
    if pd.notna(ev["capacity"]):
        spots = "" if pd.isna(ev["spots_remaining"]) else f", {int(ev['spots_remaining'])} spots left"
        rows.append(("Capacity", f"{int(ev['booked']) if pd.notna(ev['booked']) else '?'} of {int(ev['capacity'])} booked{spots}"))
    elif pd.notna(ev["booked"]):
        rows.append(("People", f"{int(ev['booked'])}" + (" (estimate)" if ev["status"] == "estimate" else "")))
    if ev["notes"]:
        rows.append(("Notes", ev["notes"]))
    if ev["parse_confidence"] != "high":
        rows.append(("Read from source", f"{ev['parse_confidence']} confidence — check the original"))
    st.markdown("\n".join(f"- **{k}:** {_md(v)}" for k, v in rows))
    teams = rules.who_needs_to_know(ev, ctx.snap.staff)
    st.markdown("**Who needs to know:** " + _md(" · ".join(teams)))
    if ev["web_link"]:
        st.link_button(f"Open in {'Outlook' if ev['source'] == 'outlook' else 'Salesforce'}", ev["web_link"],
                       key=wkey("src", key, ev["event_id"]))
        st.caption(f"Source: {source_label(ev)}")
    else:
        st.caption(f"Source: {source_label(ev)}" + (f" · record {ev['source_id']}" if ev["source_id"] else ""))


def wkey(*parts) -> str:
    """Short, unique widget key from any values."""
    return hashlib.md5("|".join(map(str, parts)).encode()).hexdigest()[:12]


def _md(text: str) -> str:
    """Escape Markdown control characters in data shown via st.markdown."""
    return (html.escape(str(text)).replace("*", "\\*").replace("_", "\\_").replace("#", "\\#")
            .replace("[", "\\[").replace("$", "\\$"))


def event_expanders(events: pd.DataFrame, ctx: Context, key: str, limit: int = 150) -> None:
    for ev in events.head(limit).to_dict("records"):
        time_part = "All day" if ev["all_day"] else rules.fmt_time(ev["start"])
        label = f"{status_text(ev['status'])} · {time_part} · {ev['title']}"
        with st.expander(label):
            event_detail(pd.Series(ev), ctx, key=key)
    if len(events) > limit:
        st.caption(f"Showing the first {limit} of {len(events)}. Narrow the filters to see the rest.")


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
                  "booked", "spots_remaining", "notes", "calendar", "source", "web_link", "event_id"]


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
