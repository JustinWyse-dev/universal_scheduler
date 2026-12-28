"""Program schedules > a program's "Does it match?" tab: where two systems that hold the same bookings disagree, one
row per difference with its next step in words, the bookings that agree folded under "Show the N that match".

render(ctx, program, first, last): `program` is a calendar key (config.CALENDARS), the days are the week shown.
  rec, adventure  Salesforce's classes against the Adventure Schedule (reconcile.compare): "Times differ" (Salesforce
                  and the calendar give the same class different times), "Only on the calendar" (staffed, sold
                  nowhere), "Only in Salesforce" (sold, not on the calendar). Next steps: reconcile.NEXT_STEP.
  equestrian      the session sheet against the NAC Equestrian Outlook calendar (Snapshot.eq_sync, eqsync.merge) and
                  against GoMeddo (eqsync.compare_gomeddo). Next steps: eqsync.NEXT_STEP and GOMEDDO_NEXT_STEP. The
                  lessons GoMeddo says still need work fold under "Needs work in GoMeddo (N)", each with what it still
                  needs (eqsync.READINESS); GoMeddo's open slots and blocked times, which need nothing, fold apart.
Each difference is marked ⓘ (a check, never a conflict's ⚠︎) and its booking opens Details (ui.open_attr; Program
schedules calls ui.board_clicks). A list that wraps at any width, never a table cut at its side. Roundup only reads
both systems: every next step says who changes what. Riders show as initials, volunteers never appear.

Only a role that plans gets the tab (programs._role_tabs), and it is worked out only while open.
Tests: tests/test_match_view.py.
"""
from __future__ import annotations

import html
from dataclasses import dataclass, field
from datetime import date

import pandas as pd
import streamlit as st

from .. import eqsync, reconcile, rules, ui

PAGE = "programs"
CHECK = "ⓘ"
SALESFORCE_CALS = ("rec", "adventure")  # the programs whose classes Salesforce sells and the Adventure Schedule staffs
WHAT = {"rec": "Salesforce and the calendar", "adventure": "Salesforce and the calendar",
        "equestrian": "The session sheet, Outlook and GoMeddo"}
HEADING = "Does it match?"
NEEDS_WORK = "Needs work"

CSS = """<style>
ul.rb-match { list-style:none; margin:.2rem 0 .8rem 0; padding:0; }
ul.rb-match li { padding:.5rem 0; border-bottom:1px solid var(--rb-border); line-height:1.55; color:var(--rb-ink);
  overflow-wrap:normal; word-break:normal; }
ul.rb-match li:last-child { border-bottom:0; }
.rb-match-kind { font-weight:700; }
.rb-match-step { color:var(--rb-ink); }
button.rb-match-open { background:none; border:0; padding:0; margin:0; font:inherit; color:var(--rb-link);
  text-decoration:underline; text-underline-offset:.15em; cursor:pointer; text-align:left; white-space:normal; }
p.rb-match-count { margin:.1rem 0 .6rem 0; font-weight:600; color:var(--rb-ink); }
</style>"""


@dataclass
class Row:
    """One booking compared. `kind` is the source module's status ("same" for one that agrees), `words` the
    status in words, `detail` what each side says, `step` the next step ("" when it agrees). `ids` open Details."""
    kind: str
    words: str
    start: pd.Timestamp
    title: str
    detail: str
    step: str = ""
    ids: list[str] = field(default_factory=list)

    @property
    def differs(self) -> bool:
        return bool(self.step)


def _day(ts) -> str:
    ts = pd.Timestamp(ts)
    return f"{ts:%a %b} {ts.day}"


def _when(ts) -> str:
    ts = pd.Timestamp(ts)
    return f"{_day(ts)}, {rules.fmt_time(ts)}"


def span_words(first: date, last: date) -> str:
    """'Mon Dec 21 – Sun Dec 27'."""
    return f"{_day(first)} – {_day(last)}"


def heading(program: str, first: date, last: date) -> str:
    """'Does it match? Salesforce and the calendar, Mon Dec 21 – Sun Dec 27'."""
    return f"{HEADING} {WHAT.get(program, 'Two systems')}, {span_words(first, last)}"


def _times(a_start, a_end, b_start, b_end) -> tuple[str, str]:
    """What two sides say: their start times, or their whole times when they start together."""
    if pd.Timestamp(a_start) != pd.Timestamp(b_start):
        return rules.fmt_time(a_start), rules.fmt_time(b_start)
    return rules.fmt_range(a_start, a_end), rules.fmt_range(b_start, b_end)


def _title(ctx, event_id: str, fallback: str) -> str:
    """A booking's title with its program said in words (ui.title_words), else the title as the source has it."""
    ev = ctx.by_id.get(event_id) if event_id and getattr(ctx, "by_id", None) else None
    return ui.title_words(ev, ctx) if ev is not None else str(fallback or "")


def _in(ts, first: date, last: date) -> bool:
    return pd.notna(ts) and first <= pd.Timestamp(ts).date() <= last


# ---------------------------------------------------------------------------
# Recreation and Adventure: Salesforce against the Adventure Schedule
# ---------------------------------------------------------------------------
def salesforce_rows(ctx, program: str, first: date, last: date) -> list[Row]:
    """The program's classes in [first, last], each compared (reconcile.compare), soonest first. A role other than
    Leadership sees only what its view holds (as Conflicts did)."""
    found = reconcile.compare(ctx.snap.events, (first, last))
    if found.empty:
        return []
    found = found[found["cals"].map(lambda cs: program in (cs or ()))]
    if ctx.view.role != "Leadership":
        mine = set(ctx.events["event_id"])
        found = found[found["sf_event_id"].isin(mine) | found["cal_event_id"].isin(mine)]
    out = []
    for r in found.to_dict("records"):
        kind = r["status"]
        title = _title(ctx, r["event_id"], r["title"])
        ids = [i for i in (r["cal_event_id"], r["sf_event_id"]) if i][:1]
        if kind in (reconcile.TIMES_DIFFER, reconcile.SAME):
            sf, cal = _times(r["sf_start"], r["sf_end"], r["cal_start"], r["cal_end"])
            detail = (f"{_day(r['start'])} · Salesforce says {sf}, the calendar {cal}" if kind == reconcile.TIMES_DIFFER
                      else _when(r["cal_start"]))
        elif kind == reconcile.CAL_ONLY:
            detail = f"{_when(r['cal_start'])} · sold nowhere"
        else:
            booked = int(r["booked"] or 0)
            detail = f"{_when(r['sf_start'])} · " + (f"{ui.plural(booked, 'person', 'people')} signed up, "
                                                     if booked else "") + "not on the calendar"
        out.append(Row(kind, reconcile.STATUS_WORDS[kind], pd.Timestamp(r["start"]), title, detail,
                       reconcile.NEXT_STEP.get(kind, ""), ids))
    return sorted(out, key=lambda r: (r.start, r.title))


# ---------------------------------------------------------------------------
# Equestrian: the session sheet against Outlook and GoMeddo
# ---------------------------------------------------------------------------
def outlook_rows(ctx, first: date, last: date) -> list[Row]:
    """The sheet's groups against the NAC Equestrian Outlook calendar (Snapshot.eq_sync) in [first, last]."""
    sync = getattr(ctx.snap, "eq_sync", None)
    if sync is None or sync.empty:
        return []
    out = []
    for r in sync.to_dict("records"):
        kind = r["status"]
        start = r["sheet_start"] if pd.notna(r["sheet_start"]) else r["outlook_start"]
        if not _in(start, first, last):
            continue
        eid = r["sheet_event_id"] or r["outlook_event_id"]
        title = _title(ctx, eid, r["sheet_title"] or r["outlook_title"])
        if kind in ("times differ", "same"):
            sheet, outlook = _times(r["sheet_start"], r["sheet_end"], r["outlook_start"], r["outlook_end"])
            detail = (f"{_day(start)} · the sheet says {sheet}, Outlook {outlook}" if kind == "times differ"
                      else f"{_when(start)} · on the sheet and in Outlook")
        elif kind == "only in Outlook":
            detail = f"{_when(start)} · not on the sheet"
        else:
            detail = f"{_when(start)} · not on the calendar"
        out.append(Row(kind, eqsync.STATUS_WORDS.get(kind, kind), pd.Timestamp(start), title, detail,
                       eqsync.NEXT_STEP.get(kind, ""), [eid] if eid else []))
    return out


def gomeddo_rows(ctx, gm: pd.DataFrame, first: date, last: date) -> tuple[list[Row], list[Row], list[Row]]:
    """(each sheet lesson against GoMeddo's, the lessons GoMeddo says still need work, the open slots and blocked
    times only GoMeddo has) in [first, last], from eqsync.compare_gomeddo's rows."""
    rows, work, slots = [], [], []
    if gm is None or gm.empty:
        return rows, work, slots
    for r in gm.to_dict("records"):
        start = r["sheet_start"] if pd.notna(r["sheet_start"]) else r["gomeddo_start"]
        if not _in(start, first, last):
            continue
        kind = eqsync.gomeddo_kind(r["status"], r["readiness"], r["check"])
        eid = r["sheet_event_id"]
        title = _title(ctx, eid, r["sheet_title"] or r["gomeddo_title"])
        ids = [eid] if eid else []
        if kind == "times differ":
            sheet, gomeddo = _times(r["sheet_start"], r["sheet_end"], r["gomeddo_start"], r["gomeddo_end"])
            detail = f"{_day(start)} · the sheet says {sheet}, GoMeddo {gomeddo}"
        elif kind == "instructor differs":
            detail = f"{_when(start)} · {r['check']}"
        elif kind == "only on the sheet":
            detail = f"{_when(start)} · not in GoMeddo"
        elif kind in ("only in GoMeddo", "open slot"):
            detail = f"{_when(start)} · not on the sheet"
        else:
            detail = f"{_when(start)} · on the sheet and in GoMeddo"
        row = Row(kind, eqsync.GOMEDDO_WORDS.get(kind, kind), pd.Timestamp(start), title, detail,
                  eqsync.GOMEDDO_NEXT_STEP.get(kind, ""), ids)
        (slots if kind == "open slot" else rows).append(row)
        if r["readiness"] == NEEDS_WORK:
            still = eqsync.READINESS[NEEDS_WORK][2]
            work.append(Row(NEEDS_WORK, NEEDS_WORK, pd.Timestamp(start), title,
                            f"{_when(start)} · {still}" + (f" {r['check']}." if r["check"] else ""), "", ids))
    return rows, work, slots


def equestrian_rows(ctx, gm: pd.DataFrame, first: date, last: date) -> tuple[list[Row], list[Row], list[Row]]:
    """(every lesson compared with Outlook and GoMeddo, soonest first; the lessons that need work in GoMeddo; GoMeddo's
    open slots and blocked times)."""
    rows, work, slots = gomeddo_rows(ctx, gm, first, last)
    rows = outlook_rows(ctx, first, last) + rows
    key = (lambda r: (r.start, r.title))
    return sorted(rows, key=key), sorted(work, key=key), sorted(slots, key=key)


def _gomeddo(ctx) -> pd.DataFrame:
    from . import programs  # it imports this module inside a function
    return programs._eq_gomeddo(ctx)


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------
def count_words(rows: list[Row]) -> str:
    """'4 differences · 31 bookings match', '1 difference · 1 booking matches', 'Everything matches: 12 bookings'."""
    differ = sum(r.differs for r in rows)
    same = len(rows) - differ
    if not differ:
        return f"Everything matches: {ui.plural(same, 'booking')}"
    return f"{ui.plural(differ, 'difference')} · {ui.plural(same, 'booking')} {'matches' if same == 1 else 'match'}"


def row_html(r: Row, page: str = PAGE) -> str:
    """'ⓘ Times differ: <title> · Sat Dec 26 · Salesforce says 10:30 AM, the calendar 10:00 AM · Ask Salesforce's
    admin', the title a button that opens Details. A row that agrees reads '✓ Same: <title> · ...'."""
    mark = CHECK if r.differs else ("!" if r.kind == NEEDS_WORK else "✓")
    title = html.escape(ui.keep_together(r.title))
    if r.ids:
        title = (f'<button type="button" class="rb-match-open"{ui.open_attr(r.ids, r.title)}>{title}</button>')
    step = f" · <span class='rb-match-step'>{html.escape(ui.keep_together(r.step))}</span>" if r.step else ""
    return (f"<li><span class='rb-match-kind'><span aria-hidden='true'>{mark}</span> "
            f"{html.escape(r.words)}:</span> {title} · {html.escape(ui.keep_together(r.detail))}{step}</li>")


def list_html(rows: list[Row], label: str, page: str = PAGE) -> str:
    return (f"<ul class='rb-match' aria-label=\"{html.escape(label, quote=True)}\">"
            + "".join(row_html(r, page) for r in rows) + "</ul>")


def _readiness_key() -> None:
    """GoMeddo's colors, in words: each status has its own icon, so color is never the only signal."""
    items = "".join(f"<li><span aria-hidden='true'>{icon}</span> <strong>{html.escape(name)}</strong> "
                    f"<span class='rb-muted'>(GoMeddo shows it {color})</span>: {html.escape(meaning)}</li>"
                    for name, (icon, color, meaning) in eqsync.READINESS.items())
    st.markdown(f"<ul class='rb-key'>{items}</ul>", unsafe_allow_html=True)


def render(ctx, program: str, first: date, last: date) -> None:
    """The tab: what is compared and over which days, the count, each difference with its next step (soonest first),
    then what agrees, folded."""
    st.html(CSS)
    span = span_words(first, last)
    ui.section(ui.keep_together(heading(program, first, last)))
    work: list[Row] = []
    slots: list[Row] = []
    if program == "equestrian":
        rows, work, slots = equestrian_rows(ctx, _gomeddo(ctx), first, last)
        st.caption("The session sheet is the schedule: its groups should be on the NAC Equestrian calendar in Outlook "
                   "at the same times, and its lessons booked in GoMeddo. Roundup only reads all three.")
    else:
        rows = salesforce_rows(ctx, program, first, last)
        st.caption("Each class sold in Salesforce should be on the Adventure Schedule at the same time, and each "
                   "session on the calendar sold in Salesforce. Day groups and individual lessons are booked other "
                   "ways. Roundup only reads both.")
    if not rows and not work and not slots:
        st.info(f"Nothing to compare for {span}: neither side has bookings both of them cover then.")
        return
    st.markdown(f"<p class='rb-match-count'>{html.escape(count_words(rows))}</p>", unsafe_allow_html=True)
    differ = [r for r in rows if r.differs]
    same = [r for r in rows if not r.differs]
    if differ:
        st.markdown(list_html(differ, f"Differences, {span}"), unsafe_allow_html=True)
    if same:
        with st.expander(f"Show the {len(same)} that match" if len(same) != 1 else "Show the 1 that matches",
                         icon=":material/task_alt:"):
            st.markdown(list_html(same, f"Bookings that match, {span}"), unsafe_allow_html=True)
    if work:
        with st.expander(f"Needs work in GoMeddo ({len(work)})", icon=":material/build:"):
            st.caption("What each one still needs, as GoMeddo says it. Roundup only reads GoMeddo.")
            st.markdown(list_html(work, f"Needs work in GoMeddo, {span}"), unsafe_allow_html=True)
            _readiness_key()
    if slots:
        with st.expander(f"Open slots and blocked times in GoMeddo ({len(slots)})", icon=":material/event_busy:"):
            st.markdown(list_html(slots, f"Open slots and blocked times, {span}"), unsafe_allow_html=True)
    st.caption("Click a booking to open it.")
