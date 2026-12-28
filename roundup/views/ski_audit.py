"""Program schedules > Ski & Snowboard, the managers' own tabs: the Audit (do Salesforce and the ski sheet agree?)
and Lesson coverage. Only a program manager or Leadership gets them (programs._role_tabs), and each is worked out
only while its tab is open (programs.view_ski, which imports this module inside the function: it imports programs).

render_audit(ctx, days): the days to check (Today, Tomorrow, Next 14 days, Custom range, from ui.today), each
source's "as of", large, and the Audit's own "may be out of date" line (stale_line); then "N of M lessons match" and
one count per issue (skiaudit.audit's labels, Possible match, Can't check yet), each a filter whose count is the
rows it lists (rows_for), its words first and its label small after them. Each issue is a card: the day, AM or PM and start, the initials (the discipline beside
them, on this tab only), the issue in words, what each source says with its "as of", how to fix it and where (the
ski sheet's tab, sheet_link; the Salesforce record in real mode, record_link). Marks as Roundup's statuses (mark):
✕ No instructor for AUD-10 only, ⚠︎ Conflict, ⓘ Check (possible matches too), ? Can't check yet. AUD-08, AUD-09 and
AUD-10 on a sheet lesson have Find someone, which opens Fill this booking on the lesson (Program schedules ends with
ui.show_details(ctx, PAGE), the pop-ups' router); AUD-01's Find someone links to Open needs' Who could cover for the
booking (?cover=). With no ski
bookings, the half-day totals stand in (programs._ski_mismatches and _ski_bookings_week), open. Then What changed:
each change seen between two copies of the ski sheet or the ski bookings, newest first, since a choice of
skiaudit.SINCE, with its two copies' times. Never a participant's name, and never the time a booking was made in
Salesforce (`created`: a booking planted in the sample can be "made" after its copy's "as of").

render_coverage(ctx): the lesson coverage sheet's open, pending and approved requests, each flagged ⓘ when asked
fewer days ahead than the rule's notice (skicover.short_notice), and the sheet's link when it is set
(C.SHEET_LINKS['ski_coverage']). Each open request's lessons get Find a sub: Fill this booking on that lesson, in the
place of the person who asked. Never a reason; someone Roundup can't name is "Someone".

Tests: tests/test_ski_audit_tab.py.
"""
from __future__ import annotations

import html
from datetime import date, datetime, timedelta
from urllib.parse import quote

import pandas as pd
import streamlit as st

from .. import catalog, data, icons, people, skiaudit, skicover, skidays, snapshots, ui
from .. import config as C
from . import programs

PAGE = programs.PAGE

SOURCE_LINE = "The ski sheet stays the source: Roundup only reads it and Salesforce."
NO_MATCHING = "Lesson-by-lesson matching isn't turned on here, so this shows half-day totals."
WINDOWS = ("Today", "Tomorrow", "Next 14 days", "Custom range")
WINDOW_KEY, RANGE_KEY = "ski_aud_window", "ski_aud_range"
FILTER_KEY, PICKED_KEY = "ski_aud_filter", "ski_aud_show"
MORE_KEY = "ski_aud_more"
SINCE_KEY, SINCE_RANGE_KEY = "ski_aud_since", "ski_aud_since_range"
FIRST_SHOWN = 30  # issues listed before "Show the other N" when nothing is picked
COVER_RULES = ("ski_aud_08", "ski_aud_09", "ski_aud_10")  # issues Who could cover answers
SOURCE_WORDS = {"ski": "the ski sheet", "ski_bookings": "the ski bookings"}
SIDE_WORDS = {"sheet": "On the ski sheet", "salesforce": "In Salesforce"}
STATES = ("open", "pending", "approved")  # Lesson coverage, in this order; any other state after them

AUDIT_CSS = """<style>
.rb-aud-lead { margin:.1rem 0 .5rem 0; color:var(--rb-ink); }
.rb-aud-asof { display:flex; flex-wrap:wrap; gap:.6rem; margin:.4rem 0 .7rem 0; }
.rb-aud-asof-box { display:flex; flex-direction:column; gap:.1rem; padding:.45rem .8rem; border:1px solid var(--rb-border);
  border-radius:8px; background:var(--rb-card); min-width:0; max-width:100%; }
.rb-aud-asof-label { font-size:.8rem; font-weight:700; color:var(--rb-muted); }
.rb-aud-asof-time { font-size:1.3rem; font-weight:700; color:var(--rb-heading); line-height:1.25; }
.rb-aud-asof-note { font-size:.85rem; color:var(--rb-muted); }
.rb-aud-match { font-size:1.45rem; font-weight:700; color:var(--rb-heading); line-height:1.3; margin:.5rem 0 .35rem 0; }
.rb-aud-none { color:var(--rb-muted); font-size:.9rem; margin:.1rem 0 .6rem 0; }
.rb-attn.rb-aud-no { border-left:6px solid var(--st-no_instructor-border); }
.rb-attn.rb-aud-unknown { border-left:5px dashed var(--st-unknown-border); }
.rb-aud-card .rb-st { margin-right:.3rem; }
.rb-aud-card .rb-aud-when { font-weight:600; margin-top:.15rem; }
.rb-aud-card .rb-aud-what { margin:.15rem 0; }
.rb-aud-card .rb-aud-says { margin:.2rem 0; }
.rb-aud-card .rb-aud-says div { margin:.1rem 0; }
.rb-aud-card .rb-aud-src { color:var(--rb-muted); font-weight:600; }
.rb-aud-card .rb-aud-links { display:block; margin-top:.2rem; }
.rb-aud-changes { list-style:none; padding-left:0; margin:.3rem 0 .8rem 0; }
.rb-aud-changes li { border-left:4px solid var(--rb-border); padding:.3rem .7rem; margin:.35rem 0; background:var(--rb-card);
  border-radius:0 6px 6px 0; line-height:1.45; }
.rb-aud-changes .rb-aud-tag { display:block; font-weight:600; }
</style>"""


# ---------------------------------------------------------------------------
# The days, the audit and its sources
# ---------------------------------------------------------------------------
def window_days(choice: str, today: date, custom: tuple[date, date] | None = None) -> tuple[date, date]:
    """(first, last) of a window choice: Today, Tomorrow, Next 14 days (the days the ski sheet is posted for,
    skidays.posted_window) or Custom range (`custom`; the next 14 days until one is picked)."""
    if choice == "Today":
        return today, today
    if choice == "Tomorrow":
        return today + timedelta(days=1), today + timedelta(days=1)
    if choice == "Custom range" and custom:
        return custom[0], custom[-1]
    return skidays.posted_window(today)


def span_words(first: date, last: date) -> str:
    """'Mon Dec 7' or 'Mon Dec 7 – Sun Dec 20'."""
    one = f"{first:%a %b} {first.day}"
    return one if first == last else f"{one} – {last:%a %b} {last.day}"


def scope_words(choice: str, first: date, last: date) -> str:
    """The days a count covers, said after it, so the Audit's numbers say their scope as the Program picker's ("this
    week") and the Short strip's ("Short today") do: 'in the next 14 days', 'today', 'tomorrow', 'on Wed Dec 9',
    'from Wed Dec 9 to Thu Dec 10'."""
    if choice == "Next 14 days":
        return "in the next 14 days"
    if choice in ("Today", "Tomorrow"):
        return choice.lower()
    one = f"{first:%a %b} {first.day}"
    return f"on {one}" if first == last else f"from {one} to {last:%a %b} {last.day}"


def _when_words(choice: str, first: date, last: date) -> str:
    """The days in words for a heading: 'next two weeks', 'today', 'tomorrow', 'Dec 7 to Dec 20'."""
    if choice == "Next 14 days":
        return "next two weeks"
    if choice in ("Today", "Tomorrow"):
        return choice.lower()
    return f"{first:%b} {first.day}" + ("" if first == last else f" to {last:%b} {last.day}")


def matching_on(snap) -> bool:
    """Has Roundup a copy of the ski bookings to match lesson by lesson? (Real mode keeps none while lesson-by-lesson
    matching is off on this computer.)"""
    bookings = getattr(snap, "ski_bookings", None)
    return bool(getattr(snap, "ski_bookings_as_of", "")) or (bookings is not None and len(bookings) > 0)


def words_now() -> datetime:
    """The clock the Audit's words say "today" and "yesterday" by (when a change was seen): Utah's. The sample's
    copies are stamped with its own "as of", which can be an earlier day; skiaudit.clock stays the "now" that
    What changed's choices count back from, so the sample's changes show on any weekday."""
    return data.mountain_now()


def audit_for(ctx: ui.Context, first: date, last: date) -> skiaudit.Audit:
    """skiaudit.audit on this session's merged events, from `first` to `last`: AUD-08 and AUD-09 from
    skicover.must_problems (with skicover.inputs), AUD-10 from skidays (each sheet lesson's need, with Roundup's
    approved time off, as the Day tab's Short strip and the TV board count it), AUD-12 from the ski sheet's
    snapshots. Worked out once a run for each window."""
    cache = ctx.__dict__.setdefault("_rb_ski_audits", {})
    if (first, last) in cache:
        return cache[(first, last)]
    snap = ctx.snap
    need = programs.ski_needs(ctx)
    ski = skicover.inputs(snap)
    events, staff = snap.events, snap.staff
    # A lesson that has ended needs nobody any more: AUD-10 counts what the Short strip and Fix first count.
    found_lessons = programs.ski_lessons(ctx)
    ends = (dict(zip(found_lessons["event_id"].astype(str), pd.to_datetime(found_lessons["end"])))
            if not found_lessons.empty else {})
    now = pd.Timestamp(programs._now(ctx))

    def must(row: dict) -> list:
        return skicover.must_problems(row, events, staff, ski)

    def needs(row: dict) -> str:
        eid = str(row.get("event_id") or "").strip()
        end = ends.get(eid)
        if end is not None and pd.notna(end) and end <= now:
            return ""
        return need.get(eid, "")

    found = skiaudit.audit(snap.ski_rows, snap.ski_bookings, snap.ski_bookings_fields, first, last,
                           now=words_now(), sheet_snapshots=snapshots.load("ski", snap.folder),
                           must=must if ski is not None else None, needs=needs)
    cache[(first, last)] = found
    return found


def source_times(snap, now: datetime | None = None) -> dict:
    """The ski sheet's and the ski bookings' data.SourceTime, by key ('ski', 'ski_bookings')."""
    return {s.key: s for s in data.source_times(snap, now) if s.key in SOURCE_WORDS}


def stale_line(snap, now: datetime | None = None) -> str:
    """The Audit's own "may be out of date" line: the ski sheet or the ski bookings older than
    C.SKI_AUDIT_STALE_HOURS, judged as data.source_times judges (Utah's clock in real mode; in sample mode the newest
    source's "as of" is now). "" when neither is (a source with no copy says so in its own box)."""
    times = data.source_times(snap, now)
    if snap.mode == "real":
        ref = now or data.mountain_now()
    else:
        stamps = [t for t in (data._timestamp(s.as_of) for s in times if s.as_of) if t is not None]
        ref = max(stamps).to_pydatetime() if stamps else None
    if ref is None:
        return ""
    old = []
    for s in times:
        age = data._age_hours(s.as_of, ref) if s.key in SOURCE_WORDS and s.as_of else None
        if age is not None and age > C.SKI_AUDIT_STALE_HOURS:
            old.append(s)
    if not old:
        return ""
    old.sort(key=lambda s: list(SOURCE_WORDS).index(s.key))  # the ski sheet first, as the boxes above say them
    hours = ui.plural(int(C.SKI_AUDIT_STALE_HOURS), "hour")
    if len(old) == 1:
        s = old[0]
        return (f"This may be out of date: Roundup's copy of {SOURCE_WORDS[s.key]} is from {ui.fmt_stamp(s.as_of)}, "
                f"more than {hours} ago. An issue here may be fixed already, or a new one missing.")
    parts = " and ".join(f"{SOURCE_WORDS[s.key]} ({ui.fmt_stamp(s.as_of)})" for s in old)
    return (f"This may be out of date: Roundup's copies of {parts} are more than {hours} old. An issue here may be "
            "fixed already, or a new one missing.")


# ---------------------------------------------------------------------------
# Counts, marks and links
# ---------------------------------------------------------------------------
def mark(rule: str, severity: str) -> tuple[str, str, str]:
    """(kind, mark, words) as Roundup's statuses: a lesson that needs an instructor (AUD-10) is red ✕ No instructor,
    every other conflict ⚠︎ Conflict, a check or a possible match ⓘ Check, what can't be checked yet the neutral ?."""
    if rule == "ski_aud_10":
        return "no_instructor", "✕", "No instructor"
    if rule == skiaudit.CANT_CHECK or severity == skiaudit.UNKNOWN:
        return "unknown", "?", "Can't check yet"
    if rule == skiaudit.POSSIBLE or severity != "conflict":
        return "check", "ⓘ", "Check"
    return "conflict", "\u26a0\ufe0e", "Conflict"


def rule_name(rule: str, label: str) -> str:
    """The catalog's name for an issue's rule ('Different time from Salesforce'); '' for a possible match or a
    can't-check, whose label says it."""
    if rule in (skiaudit.POSSIBLE, skiaudit.CANT_CHECK):
        return ""
    found = catalog.rule(rule)
    name = getattr(found, "name", "") or ""
    return "" if name == label else name


def _skipped(found: skiaudit.Audit, matching: bool) -> tuple[str, ...]:
    """Can't-checks left out of the list: with no ski bookings, every lesson can't be checked against Salesforce,
    which the Audit says once (NO_MATCHING) instead of once a lesson."""
    return () if matching else ("salesforce",)


def options(found: skiaudit.Audit, matching: bool = True) -> list[str]:
    """The counts shown, each a filter: every label with an issue in the window (AUD-01 first), then Possible match,
    then Can't check yet."""
    out = [label for label, n in found.counts.items() if n]
    if found.possible:
        out.append(skiaudit.POSSIBLE_LABEL)
    skip = _skipped(found, matching)
    if any(n for need, n in found.cant_check.items() if need not in skip):
        out.append(skiaudit.CANT_LABEL)
    return out


def rows_for(found: skiaudit.Audit, which: str | None, matching: bool = True) -> pd.DataFrame:
    """The issues a count lists (every issue when `which` is None), in the audit's order (day, half, start). Its
    length is the count beside it (count_for), so a count never says one thing and lists another."""
    issues = found.issues
    cant = issues["rule"] == skiaudit.CANT_CHECK
    left_out = cant & issues["needs"].isin(_skipped(found, matching))
    if which is None:
        return issues[~left_out].reset_index(drop=True)
    if which == skiaudit.CANT_LABEL:
        return issues[cant & ~left_out].reset_index(drop=True)
    return skiaudit.rows_for(found, which)


def count_for(found: skiaudit.Audit, which: str, matching: bool = True) -> int:
    """The count beside a filter: the number of rows it lists (rows_for)."""
    if which == skiaudit.CANT_LABEL:
        skip = _skipped(found, matching)
        return int(sum(n for need, n in found.cant_check.items() if need not in skip))
    return int(skiaudit.count_for(found, which))


def option_kind(found: skiaudit.Audit, which: str) -> tuple[str, str]:
    """(kind, mark) of a count, as its issues are marked."""
    if which == skiaudit.POSSIBLE_LABEL:
        return mark(skiaudit.POSSIBLE, "check")[:2]
    if which == skiaudit.CANT_LABEL:
        return mark(skiaudit.CANT_CHECK, skiaudit.UNKNOWN)[:2]
    rows = skiaudit.rows_for(found, which)
    if rows.empty:
        return "conflict", "\u26a0\ufe0e"
    return mark(str(rows["rule"].iloc[0]), str(rows["severity"].iloc[0]))[:2]


def _rule_of(label: str) -> str:
    """The rule id behind an AUD label ('AUD-05' -> 'ski_aud_05'); '' for Possible match and Can't check yet."""
    return next((r for r in skiaudit.RULES if skiaudit.label(r) == label), "")


def label_and_name(label: str, sep: str = " · ") -> str:
    """'AUD-05 · Different time from Salesforce' ('Possible match' stays as it is)."""
    rule = _rule_of(label)
    name = rule_name(rule, label) if rule else ""
    return f"{label}{sep}{name}" if name else label


def option_words(found: skiaudit.Audit, which: str, matching: bool = True) -> str:
    """A count's chip, words first and its label small after them: '⚠︎ Booked in Salesforce, not on the ski sheet ·
    AUD-01 · 6' (the label as Markdown's :small[...]), 'ⓘ Possible match · 10', '? Can't check yet · 3'. Each dot
    holds to the word before it, so no line of a wrapped chip starts with one."""
    _kind, sign = option_kind(found, which)
    rule = _rule_of(which)
    name = rule_name(rule, which) if rule else ""
    n = count_for(found, which, matching)
    if name:
        return f"{sign} {name}\u00a0· :small[{which}]\u00a0· {n}"
    return f"{sign} {which}\u00a0· {n}"


def sheet_link(tab: str) -> tuple[str, str]:
    """(address, words) of the link to an issue's tab on the ski sheet: config.SKI_SHEET_TAB_URL with the tab in it
    when set; else the whole sheet (SHEET_LINKS['ski']), the tab named in words; ('', '') when neither is set."""
    tab = str(tab or "").strip()
    if C.SKI_SHEET_TAB_URL and tab:
        return C.SKI_SHEET_TAB_URL.replace("{tab}", quote(tab, safe="")), ""
    whole = C.SHEET_LINKS.get("ski", "")
    if whole:
        return whole, (f"tab {tab}" if tab else "")
    return "", ""


def record_link(mode: str, record_id: str) -> str:
    """The Salesforce record's address (config.SKI_SF_RECORD_URL), real mode only: the sample's records are
    invented."""
    rid = str(record_id or "").strip()
    if mode != "real" or not rid or not C.SKI_SF_RECORD_URL:
        return ""
    return C.SKI_SF_RECORD_URL.replace("{id}", quote(rid, safe=""))


# ---------------------------------------------------------------------------
# One issue
# ---------------------------------------------------------------------------
def _clock(hhmm: str) -> str:
    """'13:00' -> '1:00 PM' ('' stays '')."""
    try:
        t = datetime.strptime(str(hhmm), "%H:%M")
    except ValueError:
        return ""
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"


def _day(value) -> date | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    try:
        return pd.Timestamp(value).date()
    except (ValueError, TypeError):
        return None


def when_words(r: dict) -> str:
    """'Tue Dec 8 · AM · 9:00 AM'."""
    d = _day(r.get("day"))
    bits = [f"{d:%a %b} {d.day}" if d else "", str(r.get("half") or ""), _clock(r.get("start") or "")]
    return " · ".join(b for b in bits if b)


def card_html(r: dict, times: dict, mode: str) -> str:
    """One issue, as a card: its mark and label, when, the initials (with the discipline beside them), the issue in
    words, what each source says with its "as of", how to fix it, and where (the sheet's tab; the record)."""
    rule, label = str(r["rule"]), str(r["label"])
    kind, sign, words = mark(rule, str(r["severity"]))
    name = rule_name(rule, label)
    title = html.escape(label + (f" · {name}" if name else ""))
    if kind == "no_instructor":
        head = f"<span class='rb-st rb-st-no_instructor'>{sign}\u00a0{words}</span> <b>{title}</b>"
        cls = "rb-attn rb-aud-no"
    elif kind == "unknown":
        head = f"<span class='rb-st rb-st-unknown'>{sign}\u00a0{words}</span>"
        cls = "rb-attn rb-aud-unknown"
    elif kind == "check":
        head = f"<span class='rb-kind'>{sign}\u00a0{words}:</span> <b>{title}</b>"
        cls = "rb-attn rb-attn-check"
    else:
        head = f"<span class='rb-kind'>{sign}\u00a0{words}:</span> <b>{title}</b>"
        cls = "rb-attn"
    who = str(r.get("initials") or "")
    discipline = str(r.get("discipline") or "")
    when = html.escape(ui.keep_together(when_words(r)))
    person = (f" · <b>{html.escape(who)}</b>" if who else "") + (
        f" <span class='rb-muted'>({html.escape(discipline)})</span>" if discipline else "")
    says = []
    for key, src, text in (("ski", "Ski sheet", r.get("sheet_says")), ("ski_bookings", "Salesforce",
                                                                         r.get("salesforce_says"))):
        if text:
            s = times.get(key)
            stamp = f", as of {ui.fmt_stamp(s.as_of)}" if s is not None and s.as_of else ""
            says.append(f"<div><span class='rb-aud-src'>{html.escape(ui.keep_together(src + stamp))}:</span> "
                        f"{html.escape(ui.keep_together(str(text)))}</div>")
    fix = str(r.get("fix") or "")
    fix_html = ""
    if fix:
        lead = "" if fix.startswith("Reminder") else "To fix: "
        fix_html = f"<span class='rb-fix'>{html.escape(ui.keep_together(lead + fix))}</span>"
    links = []
    url, tab_words = sheet_link(str(r.get("tab") or ""))
    if url:
        links.append(f"<a href=\"{html.escape(url, quote=True)}\" target=\"_blank\" rel=\"noopener noreferrer\">"
                     "Open the ski sheet</a>" + (f" ({html.escape(ui.keep_together(tab_words))})" if tab_words else ""))
    record = record_link(mode, str(r.get("record_id") or ""))
    if record:
        links.append(f"<a href=\"{html.escape(record, quote=True)}\" target=\"_blank\" rel=\"noopener noreferrer\">"
                     "Open the Salesforce record</a>")
    links_html = f"<span class='rb-aud-links'>{' · '.join(links)}</span>" if links else ""
    what = str(r.get("what") or "")
    if rule == skiaudit.POSSIBLE and what == skiaudit.POSSIBLE_WORDS:
        what = ""  # its heading says it ("ⓘ Check: Possible match"); its fix says what to check
    what_html = f"<div class='rb-aud-what'>{html.escape(ui.keep_together(what))}</div>" if what else ""
    return (f"<div class='{cls} rb-aud-card'><div>{head}</div>"
            f"<div class='rb-aud-when'>{when}{person}</div>{what_html}"
            f"<div class='rb-aud-says'>{''.join(says)}</div>{fix_html}{links_html}</div>")


def _heading(r: dict) -> str:
    who = str(r.get("initials") or "A lesson")
    return f"{who} · {when_words(r)}"


FIND = "Find someone"


def replaces_for(ctx: ui.Context, r: dict) -> str:
    """Whom Find someone replaces on an AUD-08 or AUD-09 card: the first instructor on the lesson the must-rule is
    about (skicover.must_staff); "" for AUD-10 (nobody teaches it, or the one on it is on time off: Fill this booking
    finds that itself) and when Roundup can't tell."""
    rule, eid = str(r.get("rule") or ""), str(r.get("event_id") or "")
    if rule not in ("ski_aud_08", "ski_aud_09") or not eid:
        return ""
    ski = skicover.inputs(ctx.snap)
    found = skicover.must_staff({"event_id": eid}, ctx.snap.events, ctx.snap.staff, ski, rule) if ski else []
    return found[0] if found else ""


def _action(ctx: ui.Context, r: dict, n: int) -> None:
    """Find someone under an issue it answers: AUD-08, AUD-09 and AUD-10 on a sheet lesson open Fill this booking on
    it (views/fill.open_fill: the lesson's Who could cover lists, best fit first, to assign right there; on AUD-08 and
    AUD-09 in the place of the instructor the rule is about); AUD-01, a booking not on the sheet, opens Open needs'
    Who could cover for it (?cover=). Anything else (AUD-11 is a reminder) has none. `n`: the card's place."""
    rule, eid, booking = str(r["rule"]), str(r.get("event_id") or ""), str(r.get("booking_key") or "")
    if rule in COVER_RULES and eid:
        from . import fill  # it imports views that import this module
        key = ui.wkey("skiaud-cover", rule, eid, n)
        repl = replaces_for(ctx, r)
        st.button(FIND, key=key, type="tertiary", icon=":material/person_search:", on_click=fill.open_fill,
                  args=(eid, "staff", repl, str(r.get("what") or "") if repl else ""), kwargs={"page": PAGE})
        ui.name_button(key, f"{FIND}: {_heading(r)}")
    elif rule == "ski_aud_01" and booking and "needs" in ui.PAGES:
        st.page_link(ui.PAGES["needs"], label=FIND, icon=":material/person_search:",
                     query_params={"cover": booking}, help=f"Open needs' Who could cover, for {_heading(r)}")


# ---------------------------------------------------------------------------
# The tab
# ---------------------------------------------------------------------------
def _picked_changed() -> None:
    st.session_state[PICKED_KEY] = st.session_state.get(FILTER_KEY)


def _show_all() -> None:
    st.session_state[PICKED_KEY] = None


def _show_more() -> None:
    st.session_state[MORE_KEY] = True


def _filter_css(kinds: list[str]) -> str:
    """The counts look like the statuses they count (Calendar's chips do the same), by their place in the row:
    Streamlit gives a pill no name of its own. Their words wrap between words, never inside one."""
    box = f".st-key-{FILTER_KEY}"
    out = [f"{box} button {{ height:auto !important; min-height:2.25rem; max-width:100%; text-align:left; "
           "font-weight:600 !important; }",
           f"{box} button p {{ color:inherit !important; font-weight:inherit !important; white-space:normal !important; "
           "overflow-wrap:normal !important; word-break:normal !important; }",
           f"{box} button[data-selected] {{ box-shadow:0 0 0 2px var(--rb-card), 0 0 0 4px var(--rb-heading) "
           "!important; font-weight:800 !important; }"]
    looks = {"no_instructor": "background:var(--st-no_instructor-fill) !important; color:var(--st-no_instructor-text) "
                              "!important; border:2px solid var(--st-no_instructor-border) !important;",
             "conflict": "background:var(--st-conflict-fill) !important; color:var(--st-conflict-text) !important; "
                         "border:2px dashed var(--st-conflict-border) !important;",
             "unknown": "background:var(--rb-card) !important; color:var(--rb-ink) !important; "
                        "border:2px dashed var(--st-unknown-border) !important;",
             "check": "background:var(--rb-card) !important; color:var(--rb-ink) !important; "
                      "border:2px dotted var(--rb-muted) !important;"}
    for i, kind in enumerate(kinds, start=1):
        out.append(f"{box} button:nth-of-type({i}) {{ {looks.get(kind, looks['check'])} }}")
    return "<style>" + "\n".join(out) + "</style>"


def _window(ctx: ui.Context, today: date) -> tuple[date, date, str, str]:
    """The Days to check: (first, last, the days in words for a heading, the days a count covers, scope_words)."""
    if st.session_state.get(WINDOW_KEY) not in WINDOWS:
        st.session_state[WINDOW_KEY] = "Next 14 days"
    custom = None
    with st.container(horizontal=True, vertical_alignment="bottom", gap="small", key="ski_aud_days"):
        st.segmented_control("Days to check", WINDOWS, key=WINDOW_KEY, required=True, label_visibility="collapsed")
        choice = st.session_state.get(WINDOW_KEY) or "Next 14 days"
        if choice == "Custom range":
            custom = ui.date_range_input("Days", ctx, default_days=14, key=RANGE_KEY)
    first, last = window_days(choice, today, custom)
    st.caption(f"{choice}: {ui.keep_together(span_words(first, last))}.")
    return first, last, _when_words(choice, first, last), scope_words(choice, first, last)


def _as_of_html(times: dict) -> str:
    boxes = []
    for key, name in (("ski", "Ski sheet"), ("ski_bookings", "Salesforce ski bookings")):
        s = times.get(key)
        if s is not None and s.as_of:
            body = (f"<span class='rb-aud-asof-label'>{html.escape(name)}, as of</span>"
                    f"<span class='rb-aud-asof-time'>{html.escape(ui.keep_together(ui.fmt_stamp(s.as_of)))}</span>")
        else:
            note = (s.note if s is not None else "") or ""
            body = (f"<span class='rb-aud-asof-label'>{html.escape(name)}</span>"
                    "<span class='rb-aud-asof-time'>No copy yet</span>"
                    + (f"<span class='rb-aud-asof-note'>{html.escape(note.rstrip('.'))}.</span>" if note else ""))
        boxes.append(f"<div class='rb-aud-asof-box'>{body}</div>")
    return f"<div class='rb-aud-asof'>{''.join(boxes)}</div>"


def _totals(ctx: ui.Context, first: date, last: date, when: str, days: list[date], today: date,
            open_: bool) -> None:
    """The half-day totals (Salesforce's sign-ups against the sheet's lessons, each half day), as the Salesforce
    match tab had them: open when they are all there is, else closed under the issues."""
    with st.expander("Half-day totals", expanded=open_, icon=":material/table_view:"):
        programs._ski_mismatches(ctx, first, (last - first).days + 1, when)
        if days:
            programs._ski_bookings_week(ctx, days, today)


def render_audit(ctx: ui.Context, days: list[date] | None = None) -> None:
    """The Audit tab (see the module's docstring). `days`: the week Program schedules shows, for the half-day
    totals' week."""
    st.html(AUDIT_CSS)
    ui.section("Do Salesforce and the schedule agree?")
    st.markdown(f"<p class='rb-aud-lead'>{html.escape(SOURCE_LINE)}</p>", unsafe_allow_html=True)
    snap = ctx.snap
    today = ui.today(ctx)
    days = list(days or [])
    first, last, when, scope = _window(ctx, today)
    times = source_times(snap)
    st.markdown(_as_of_html(times), unsafe_allow_html=True)
    line = stale_line(snap)
    if line:
        st.markdown(f"<div class='rb-banner rb-banner-warn' role='note'><strong>ⓘ {html.escape(line)}</strong></div>",
                    unsafe_allow_html=True)
    programs._stops_note(data.where_data_stops(snap, ("ski", "ski_bookings"), last))
    matching = matching_on(snap)
    if not matching:
        programs._stops_note(NO_MATCHING)
        _totals(ctx, first, last, when, days, today, open_=True)
    found = audit_for(ctx, first, last)
    if found.total == 0:
        st.info(f"No ski lessons on the sheet or booked in Salesforce for {span_words(first, last)}.")
    else:
        _issues(ctx, found, times, matching, scope)
    if matching:
        _totals(ctx, first, last, when, days, today, open_=False)
    _what_changed(ctx)


def _issues(ctx: ui.Context, found: skiaudit.Audit, times: dict, matching: bool, scope: str = "") -> None:
    """The match line and the counts, each saying the days it covers ("91 of 165 lessons match in the next 14 days"),
    then the issues."""
    after = f" {scope}" if scope else ""
    if matching:
        words = skiaudit.match_words(found.matched, found.total) + after
        st.markdown(f"<p class='rb-aud-match'>{html.escape(words)}</p>", unsafe_allow_html=True)
    shown = options(found, matching)
    none = [label for label, n in found.counts.items() if not n]
    if not shown:
        st.markdown(f"<span class='rb-st rb-st-ready'>✓ No issues found{html.escape(after or ' for these days')}."
                    "</span>", unsafe_allow_html=True)
    picked = st.session_state.get(PICKED_KEY)
    picked = picked if picked in shown else None
    if shown:
        st.session_state[FILTER_KEY] = picked  # the pills start from the remembered pick (the counts change by day)
        # Their look comes first, so they are drawn once at their size (bolder words wrap to more rows).
        st.html(_filter_css([option_kind(found, w)[0] for w in shown]))
        with st.container(horizontal=True, vertical_alignment="center", gap="small", key="ski_aud_counts"):
            st.pills("Show only", shown, selection_mode="single", key=FILTER_KEY, on_change=_picked_changed,
                     format_func=lambda w: option_words(found, w, matching), label_visibility="collapsed")
            if picked:
                st.button("Show all", key="ski_aud_show_all", on_click=_show_all, type="tertiary",
                          icon=":material/close:", help="List every issue again")
    if none:
        names = "; ".join(label_and_name(label) for label in none)
        st.markdown(f"<p class='rb-aud-none'>✓ None found: {html.escape(names)}.</p>", unsafe_allow_html=True)
    rows = rows_for(found, picked, matching)
    with st.container(key="ski_aud_list"):
        if rows.empty:
            return
        limit = len(rows) if picked or st.session_state.get(MORE_KEY) else FIRST_SHOWN
        on_day = rows["day"].map(_day).value_counts(dropna=False).to_dict()  # each day's whole count
        n = 0
        for day, group in _by_day(rows.iloc[:limit].to_dict("records")):
            many = ui.plural(int(on_day.get(day, len(group))), "issue")
            ui.subsection(f"{day:%a %b} {day.day} · {many}" if day else many)
            for r in group:
                st.markdown(card_html(r, times, ctx.snap.mode), unsafe_allow_html=True)
                _action(ctx, r, n)
                n += 1
        if len(rows) > limit:
            st.button(f"Show the other {ui.plural(len(rows) - limit, 'issue')}", key="ski_aud_more_btn",
                      on_click=_show_more, type="tertiary", icon=":material/expand_more:")


def _by_day(rows: list[dict]) -> list[tuple[date | None, list[dict]]]:
    out: list[tuple[date | None, list[dict]]] = []
    for r in rows:
        d = _day(r.get("day"))
        if out and out[-1][0] == d:
            out[-1][1].append(r)
        else:
            out.append((d, [r]))
    return out


# ---------------------------------------------------------------------------
# What changed
# ---------------------------------------------------------------------------
def all_changes(snap) -> tuple[pd.DataFrame, dict, datetime]:
    """Every change seen between two copies of the ski sheet and of the ski bookings, newest first; the time of each
    side's newest copy (for "Last refresh"); and the Audit's clock (skiaudit.clock)."""
    now, said = skiaudit.clock(snap), words_now()
    sheet, bookings = snapshots.load("ski", snap.folder), snapshots.load("ski_bookings", snap.folder)
    parts = [skiaudit.changes(sheet, "sheet", said), skiaudit.changes(bookings, "salesforce", said)]
    parts = [p for p in parts if not p.empty]
    found = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=list(skiaudit.CHANGE_COLUMNS))
    if not found.empty:
        found = found.assign(_t=pd.to_datetime(found["after_at"]))
        found = found.sort_values("_t", ascending=False, kind="stable").drop(columns="_t").reset_index(drop=True)
    return found, {"sheet": skiaudit.latest(sheet), "salesforce": skiaudit.latest(bookings)}, now


def change_html(r: dict) -> str:
    """One change: what kind, on which side, the lesson (initials only), in words, between which two copies, and
    "No one was alerted" for one more than a week out."""
    kind = str(r.get("kind") or "")
    head = " · ".join(b for b in (kind[:1].upper() + kind[1:], SIDE_WORDS.get(str(r.get("side")), ""),
                                  when_words(r), str(r.get("initials") or "")) if b)
    tag = (f"<span class='rb-aud-tag'>ⓘ {html.escape(str(r.get('note') or skiaudit.unalerted_note()))}</span>"
           if bool(r.get("unalerted")) else "")
    return (f"<li><b>{html.escape(ui.keep_together(head))}</b>"
            f"<div>{html.escape(ui.keep_together(str(r.get('what') or '')))}</div>"
            f"<div class='rb-muted'>{html.escape(ui.keep_together(str(r.get('between') or '')))}</div>{tag}</li>")


_SINCE_WORDS = {"Last refresh": "since the last refresh", "24 hours": "in the last 24 hours",
                "Since Monday": "since Monday", "Custom": "on the days picked"}


def _what_changed(ctx: ui.Context) -> None:
    ui.section("What changed")
    snap = ctx.snap
    found, last_refresh, now = all_changes(snap)
    if st.session_state.get(SINCE_KEY) not in skiaudit.SINCE:
        st.session_state[SINCE_KEY] = skiaudit.SINCE[0]
    custom = None
    with st.container(horizontal=True, vertical_alignment="bottom", gap="small", key="ski_aud_since_row"):
        st.segmented_control("Changes since", skiaudit.SINCE, key=SINCE_KEY, required=True,
                             label_visibility="collapsed")
        choice = st.session_state.get(SINCE_KEY) or skiaudit.SINCE[0]
        if choice == "Custom":
            end = pd.Timestamp(now).date()
            picked = st.date_input("Days", value=(end - timedelta(days=6), end), max_value=end, key=SINCE_RANGE_KEY,
                                   format="MM/DD/YYYY")
            if isinstance(picked, (list, tuple)) and picked:
                custom = (picked[0], picked[-1])
    shown = skiaudit.since(found, choice, now, last_refresh, custom)
    st.caption("Each change Roundup saw between two copies of the ski sheet or the ski bookings, newest first, with "
               "the two copies' times. Initials only.")
    if shown.empty:
        st.markdown(f"<p class='rb-aud-none'>No changes seen {_SINCE_WORDS.get(choice, '')}.</p>",
                    unsafe_allow_html=True)
        return
    st.markdown(f"<p><b>{html.escape(ui.plural(len(shown), 'change'))}</b> {_SINCE_WORDS.get(choice, '')}.</p>",
                unsafe_allow_html=True)
    items = "".join(change_html(r) for r in shown.to_dict("records"))
    st.markdown(f"<ul class='rb-aud-changes'>{items}</ul>", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Lesson coverage
# ---------------------------------------------------------------------------
def _who(ctx: ui.Context, staff_id) -> str:
    """A short name, or "Someone" for a row whose name matched nobody (never a blank or an id)."""
    sid = str(staff_id or "").strip()
    if not sid or sid.lower() == "nan":
        return "Someone"
    name = ui.name_or_someone(ctx, sid)
    return name[:1].upper() + name[1:]


def coverage_table(ctx: ui.Context, rows: pd.DataFrame, notice: dict) -> pd.DataFrame:
    """Lesson coverage rows as the tab lists them: day, AM/PM (or Full day), resort, section, instructor, sub, asked
    on, and the short-notice check. Never a reason."""
    out = []
    for r in rows.to_dict("records"):
        d, asked = _day(r.get("day")), _day(r.get("requested_on"))
        state = str(r.get("state") or "").strip().lower()
        sub = str(r.get("sub_staff_id") or "").strip()
        code = str(r.get("resort") or "").strip()
        out.append({
            "Day": f"{d:%a %b} {d.day}" if d else "",
            "AM/PM": str(r.get("half") or "").strip() or "Full day",
            "Resort": C.SKI_RESORTS.get(code, code) if code else "Home mountain",
            "Section": str(r.get("section") or "").strip(),
            "Instructor": _who(ctx, r.get("staff_id")),
            "Sub": _who(ctx, sub) if sub and sub.lower() != "nan" else ("No sub" if state == "approved" else "None yet"),
            "Asked on": f"{asked:%a %b} {asked.day}" if asked else "",
            "Check": f"ⓘ Check: {notice[r['request_id']]}" if r.get("request_id") in notice else "",
        })
    table = pd.DataFrame(out, columns=["Day", "AM/PM", "Resort", "Section", "Instructor", "Sub", "Asked on", "Check"])
    return table if table["Check"].ne("").any() else table.drop(columns="Check")


def sub_lessons(lessons: pd.DataFrame, request: dict) -> list[str]:
    """The ski sheet lessons a coverage request is for (skidays.lessons' rows: that day, that half, or both for a
    full-day request, with the person who asked teaching), soonest first: the event ids Find a sub opens."""
    sid = str(request.get("staff_id") or "").strip()
    day = _day(request.get("day"))
    if lessons is None or lessons.empty or not sid or sid.lower() == "nan" or day is None:
        return []
    half = str(request.get("half") or "").strip()
    days = lessons["day"].map(_day)
    mask = (days == day) & lessons["staff"].map(lambda s: sid in [str(x) for x in (s or [])])
    if half:
        mask &= lessons["half"].astype(str) == half
    return list(lessons[mask].sort_values("start", kind="stable")["event_id"].astype(str))


def _find_subs(ctx: ui.Context, part: pd.DataFrame) -> None:
    """Find a sub on each open request's lessons: Fill this booking on that lesson, in the place of the person who
    asked (views/fill.open_fill). Never a reason."""
    lessons = programs.ski_lessons(ctx)
    found = []
    for r in part.to_dict("records"):
        for eid in sub_lessons(lessons, r):
            ev = ctx.by_id.get(eid)
            if ev is not None:
                found.append((r, eid, ev))
    if not found:
        return
    from . import fill  # it imports views that import this module
    for r, eid, ev in found:
        who = _who(ctx, r.get("staff_id"))
        start = pd.Timestamp(ev["start"])
        said = ui.keep_together(f"{start:%a %b} {start.day} · {ev['title']} · {who} asked for a sub")
        key = ui.wkey("skicov-sub", r.get("request_id"), eid)
        with st.container(horizontal=True, vertical_alignment="center", gap="small", key=f"{key}-row"):
            st.markdown(html.escape(said), width="stretch")
            st.button("Find a sub", key=key, type="tertiary", icon=":material/person_search:",
                      on_click=fill.open_fill,
                      args=(eid, "staff", str(r.get("staff_id") or ""), f"{who} asked for a sub."),
                      kwargs={"page": PAGE})
        ui.name_button(key, f"Find a sub: {said}")


def render_coverage(ctx: ui.Context) -> None:
    """The Lesson coverage tab (see the module's docstring)."""
    ui.section("Lesson coverage requests")
    snap = ctx.snap
    cov = snap.ski_coverage
    s = next((x for x in data.source_times(snap) if x.key == "ski_coverage"), None)
    stamp = f", as of {ui.fmt_stamp(s.as_of)}" if s is not None and s.as_of else ""
    st.caption(f"From the lesson coverage sheet{stamp}. Roundup only reads it: a request is changed on the sheet.")
    link = C.SHEET_LINKS.get("ski_coverage", "")
    if link:
        st.link_button("Open the lesson coverage sheet", link, icon=":material/table_view:",
                       help="The Ski & Snowboard team's sheet, where requests are made. Opens in a new tab.")
    if cov is None or cov.empty:
        programs._needs_export("lesson coverage sheet", "ski-coverage",
                               "Ask the Ski & Snowboard team for the lesson coverage sheet, downloaded as Excel.",
                               kept="who asked, the day, the half day, the resort and the section are kept; never a "
                                    "reason")
        return
    flagged = skicover.short_notice(cov)
    notice = dict(zip(flagged["request_id"], flagged["words"])) if not flagged.empty else {}
    today = ui.today(ctx)
    days = cov["day"].map(_day)
    upcoming, earlier = cov[days.map(lambda d: d is not None and d >= today)], cov[days.map(
        lambda d: d is not None and d < today)]
    if not notice and catalog.state("ski_request_notice")["enabled"]:
        rule = skicover.notice_words(int(catalog.setting("ski_request_notice", "days", C.SKI_REQUEST_NOTICE_DAYS)))
        st.markdown(f"<span class='rb-st rb-st-ready'>✓ Every request was asked at least {html.escape(rule)} "
                    "ahead.</span>", unsafe_allow_html=True)
    if upcoming.empty:
        st.info("No requests from today on.")
    states = upcoming["state"].fillna("").astype(str).str.strip().str.lower()
    order = [x for x in STATES if (states == x).any()] + sorted(set(states) - set(STATES) - {""})
    for state in order:
        part = upcoming[(states == state).to_numpy()]
        part = part.assign(_d=part["day"].map(_day)).sort_values("_d", kind="stable").drop(columns="_d")
        ui.subsection(f"{state.capitalize()} ({len(part)})")
        st.markdown(ui.table_html(coverage_table(ctx, part, notice), f"{state.capitalize()} lesson coverage requests"),
                    unsafe_allow_html=True)
        if state == "open" and ctx.can("assignments"):
            _find_subs(ctx, part)
    if not earlier.empty:
        with st.expander(f"Earlier requests ({len(earlier)})", icon=":material/history:"):
            part = earlier.assign(_d=earlier["day"].map(_day)).sort_values("_d", kind="stable").drop(columns="_d")
            table = coverage_table(ctx, part, notice)
            table.insert(1, "State", part["state"].fillna("").astype(str).str.capitalize().to_list())
            st.markdown(ui.table_html(table, "Earlier lesson coverage requests"), unsafe_allow_html=True)
    st.caption("Who asked, and for which half day, resort and section: never a reason. A request asked fewer days "
               "ahead than the rule says is a check.")
