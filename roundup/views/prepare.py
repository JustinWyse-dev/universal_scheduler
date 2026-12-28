"""Prepare files: import files a person checks and uploads (Roundup never sends anything itself).

Each file goes the same four steps, numbered on screen: choose what goes in, preview it, check it
(sources not too old, no conflicts in its rows, every row fits the template), then make it. Making it
checks everything again first, then gives the CSV and its manifest (and, in real mode, saves both in
`data/raw/exports/`). The screen says to delete each file after upload and never to email it.

Each role gets tabs for the files it makes, then Files made (tabs_for), and opens on its own file (first_tab: the
volunteer team on Volunteer occurrences, a program manager with Equestrian on the GoMeddo schedule, other program
managers on Change requests, Leadership on Files made; ?tab= wins). The files other teams make are named under one
expander, with who makes each and no form.

The check is a review: "Ready 22 · Needs a look 3", then one line per problem with its day, the rows and who
decides ("Tue Dec 29: Bramble is on two lessons at once · the Equestrian program manager decides"), and "Leave Dec 29
out" (the file is built again without that day; "Put it back" undoes it). The preview reads like a schedule: the
lesson's name, the day and time in words, what the file says, record numbers last. Once made, one line says what was
made and what's next.

A change request moves on once a file carries it: it waits under Sent until the program manager marks it done in
Salesforce, turned down, or to send again. A program manager sees and sends only My programs' requests.
"""
from __future__ import annotations

import html
import json
import re
from datetime import date, datetime, time, timedelta
from typing import Callable

import pandas as pd
import streamlit as st

from .. import config as C
from .. import data
from .. import help as page_help
from .. import icons, planning, rules, ui
from ..exports import change_requests as crq
from ..exports import common, gomeddo, hoc
from ..salesforce import settings as sf_settings
from ..store import RIGHTS, NotAllowed
from . import assign

PAGE = "prepare"
TABS = ["Volunteer occurrences", "GoMeddo schedule", "Change requests", "Files made"]
# Each file's tab: the right that makes it, and what it is (for "Files other teams make").
FILES = {
    "Volunteer occurrences": ("exports", "occurrences in HandsOn Connect for the Equestrian lessons that need "
                                         "volunteers"),
    "GoMeddo schedule": ("export_gomeddo", "open lesson blocks for GoMeddo: a season set up, or a week copied "
                                           "forward"),
    "Change requests": ("change_requests", "changes to Salesforce bookings, such as a capacity drop or a staff "
                                           "swap, for Salesforce's admin to make"),
}
# The roles that make files, as a sentence names them.
ROLE_WORDS = {"Program manager": "program managers", "Volunteer team": "the volunteer team"}
# Column names in words, for the preview only: the file keeps the names its upload needs (and its SHA-256).
HEADERS = {"Type__c": "Type", "Target_Object__c": "What it changes", "Target_Record_Id__c": "Record ID",
           "Field__c": "Field", "Current_Value__c": "Current value", "Proposed_Value__c": "New value",
           "Reason__c": "Why", "Requested_By_Role__c": "Asked by", "Requested_At__c": "Asked at",
           "Status__c": "Status", "Source_As_Of__c": "Data as of", "B25__Title__c": "Title",
           "B25__Resource__c": "Resource ID", "B25__StartLocal__c": "Starts", "B25__EndLocal__c": "Ends",
           "Roundup_Key__c": "Roundup key"}
# And the values that are Salesforce's own names, in the preview too.
VALUES = {"Field__c": {f: w[:1].upper() + w[1:] for f, w in crq.FIELD_WORDS.items()},
          "Target_Object__c": {"Offering": "Salesforce offering", "B25__Reservation__c": "GoMeddo reservation"},
          "Status__c": {"Proposed": "Waiting to go", "Requested": "Requested", "Done": "Done in Salesforce",
                        "Rejected": "Turned down"}}
# Each file in words, and what a person does with it once it's made (the made line).
KIND_NAMES = {"hoc": "Volunteer occurrences", "gomeddo": "GoMeddo schedule", "change_requests": "Change requests"}
NEXT = {"hoc": "upload it to HandsOn Connect", "gomeddo": "give it to Salesforce's admin to import",
        "change_requests": "send it to Salesforce's admin"}
PILOT = "Pilot: a draft for the volunteer team to check before upload"
# ?tab= picks the tab (it wins over the role's own first file): its short names, and the tabs' own.
TAB_ADDRESS = {"hoc": "Volunteer occurrences", "occurrences": "Volunteer occurrences",
               "volunteers": "Volunteer occurrences", "gomeddo": "GoMeddo schedule", "requests": "Change requests",
               "cr": "Change requests", "change-requests": "Change requests", "made": "Files made",
               **{t: t for t in TABS}}
# The preview's rows shown before "Show all N rows".
PREVIEW_ROWS = 4
PREVIEW_ROWS_PHONE = 2
# A preview is a table only where every column fits beside the others at its longest word (fit_rem); in a
# narrower box (a phone, large text, a file with many columns) each row is a card whose fields wrap side by side,
# each under its column's name, so nothing is cut at the box's edge or scrolls sideways.
PREVIEW_CARD_CSS = """<style>@container rb-bd (max-width: {rem}rem) {{
  .{cls} {{ max-height:none !important; overflow:visible !important; border:none !important; border-radius:0; }}
  .{cls} .rb-board, .{cls} .rb-board tbody {{ display:block; width:100%; }}
  .{cls} .rb-board thead {{ display:none; }}
  .{cls} .rb-board tbody tr {{ display:flex !important; flex-wrap:wrap; column-gap:.4rem; width:100%;
    border:1px solid var(--rb-border); border-radius:8px; margin:0 0 .6rem; background:var(--rb-card);
    padding:.15rem 0 .25rem; box-sizing:border-box; }}
  .{cls} .rb-board tbody :is(td, th) {{ display:block; flex:1 1 9rem; width:auto !important; position:static;
    box-shadow:none; white-space:normal; border-bottom:none !important; padding:.3rem .6rem .35rem !important; }}
  .{cls} .rb-board tbody th[scope='row'] {{ flex-basis:100%; }}
  .{cls} .rb-board tbody :is(td, th)[data-label]::before {{ content:attr(data-label); display:block;
    font-size:.72rem; font-weight:700; color:var(--rb-muted); letter-spacing:.03em; margin-bottom:.15rem; }}
  .{cls} .rb-board tbody td:empty {{ display:none; }} }}</style>"""
# Columns that are times, in the preview: shown as "Tue Dec 29, 10:00 AM".
STAMPS = ("B25__StartLocal__c", "B25__EndLocal__c", "Requested_At__c", "Source_As_Of__c")
# A change request sent in a file, as a program manager marks it once Salesforce's admin says:
# button -> (key part, icon, status, audit action, the line said in its place).
MARKS = {"Done in Salesforce": ("done", ":material/task_alt:", "Done", "done", "Done in Salesforce"),
         "Turned down": ("no", ":material/block:", "Rejected", "rejected", "Turned down"),
         "Send again": ("again", ":material/schedule_send:", "Proposed", "reopened", "Back under Waiting to go")}


@st.cache_resource(show_spinner=False, max_entries=4)
def _reader(mode: str, stamp: float):
    snap = data.load_snapshot(mode)
    reader, _ = sf_settings.get_reader(mode, snap.folder, snap.refreshed_at)
    return reader


def reader(ctx: ui.Context):
    return _reader(ctx.snap.mode, data.snapshot_stamp(ctx.snap.mode))


def as_of(ctx: ui.Context, key: str) -> str:
    s = reader(ctx).status().get(key)
    return s.as_of if s is not None else ""


def check_clock(ctx: ui.Context, sources: dict[str, str]) -> datetime:
    """Now, for the age check: Utah's clock in both modes (the sample is as of midnight today, so it goes out of
    date by the same rule as real data). The file itself is stamped with the same time."""
    return data.mountain_now()


def _steps(n: int) -> None:
    """The four steps, the one in hand in bold: on one line, or stacked one under another on a phone."""
    names = ["Choose", "Preview", "Check", "Make the file"]
    parts = [f"<strong>{i}. {w}</strong>" if i == n else f"{i}. {w}" for i, w in enumerate(names, start=1)]
    joined = "<br>".join(parts) if ui.is_phone() else " → ".join(parts)
    st.markdown(f"<div class='rb-muted' role='list' aria-label='Steps'>{joined}</div>", unsafe_allow_html=True)


def _sources_html(sources: dict[str, str], now: datetime) -> str:
    items = []
    for label, when in sources.items():
        age = common.age_hours(when, now)
        old = age is None or age > C.EXPORT_MAX_AGE_HOURS
        stamp = ui.keep_together(ui.fmt_stamp(when)) if when else "never"  # never "Tue / Dec 22, 12:00 AM"
        items.append(f"<li>{'⚠︎ ' if old else '✔︎ '}{html.escape(label)}: as of {html.escape(stamp)}</li>")
    return f"<ul class='rb-srcs'>{''.join(items)}</ul>"


def header_words(name: str) -> str:
    """A file's column name in words for the preview (HEADERS; else the API name without its prefix, its
    "__c" and its underscores). Names already in words stay as they are."""
    if name in HEADERS:
        return HEADERS[name]
    words = re.sub(r"\s+", " ", re.sub(r"^B25__|__c$", "", str(name)).replace("_", " ")).strip()
    return words[:1].upper() + words[1:] if words else str(name)


def _when(day, at=None) -> str:
    """"Tue Dec 29, 10:00 AM" (or "Tue Dec 29" with no time); "" for nothing that reads as a date."""
    try:
        ts = pd.Timestamp(f"{str(day)[:10]} {at}" if at not in (None, "") else str(day))
    except (ValueError, TypeError):
        return str(day or "")
    if pd.isna(ts):
        return ""
    if ts.tzinfo is not None:
        ts = ts.tz_convert(C.TIMEZONE).tz_localize(None)
    return f"{ts:%a %b} {ts.day}" + (f", {rules.fmt_time(ts)}" if at not in (None, "") or ts.time() != time(0) else "")


def _clock(at) -> str:
    """"10:50 AM" from "10:50"."""
    try:
        return rules.fmt_time(pd.Timestamp(f"2000-01-01 {at}"))
    except (ValueError, TypeError):
        return str(at or "")


def _is_record(name: str) -> bool:
    """A column of record numbers (IDs and keys), which the preview puts last."""
    low = name.lower()
    return low.endswith(" id") or low == "id" or low.endswith(" key") or low == "key" or low.startswith("id ")


def preview_frame(rows: pd.DataFrame, titles: list[str] | None = None, title_name: str = "Lesson") -> pd.DataFrame:
    """The preview's copy of a file, in words, read like a schedule: the lesson's name first (`titles`, one per
    row, under `title_name`; else the file's own Title), then the day and time in words ("Tue Dec 29, 10:00 AM"),
    then what the file says, with its column names (header_words) and Salesforce's own names (VALUES) in words,
    and the record numbers (IDs and keys) last. For the screen only: the file itself, and its SHA-256, never
    change."""
    shown = rows.copy()
    for col, words in VALUES.items():
        if col in shown.columns:
            shown[col] = shown[col].map(lambda v, w=words: w.get(v, v))
    times: list[str] = []
    for col in STAMPS:
        if col in shown.columns:
            shown[col] = shown[col].map(lambda v: _when(v) if not planning.blank(v) else "")
            if col.startswith("B25__"):  # a block's own start and end come right after its name
                times.append(col)
    if "B25__StartLocal__c" in shown.columns and "B25__EndLocal__c" in shown.columns:
        same = rows["B25__StartLocal__c"].astype(str).str[:10] == rows["B25__EndLocal__c"].astype(str).str[:10]
        ends = rows["B25__EndLocal__c"].map(lambda v: _clock(str(v)[11:16]) if len(str(v)) >= 16 else "")
        shown["B25__EndLocal__c"] = shown["B25__EndLocal__c"].where(~same, ends)
    fields, _ = hoc.column_map([str(c) for c in rows.columns])
    if titles is not None and "name" in fields and len(titles) == len(rows):
        # "Leader; Sidewalker · Private lesson · J.W.": the lesson's name is the first column, so its roles alone.
        col = fields["name"]
        roles = [str(n)[: -len(f" · {t}")] if t and str(n).endswith(f" · {t}") else str(n)
                 for n, t in zip(rows[col], titles)]
        shown[col] = roles
        shown = shown.rename(columns={col: "Volunteer roles"})
    if "start_date" in fields and "start_time" in fields:  # the volunteer file's own date and time columns
        sd, stt = fields["start_date"], fields["start_time"]
        when = [_when(d, t) for d, t in zip(rows[sd], rows[stt])]
        shown = shown.drop(columns=[sd, stt])
        if "end_date" in fields and (rows[fields["end_date"]].astype(str) == rows[sd].astype(str)).all():
            shown = shown.drop(columns=[fields["end_date"]])  # the same day: said once
        if "end_time" in fields:
            shown[fields["end_time"]] = rows[fields["end_time"]].map(_clock)
            shown = shown.rename(columns={fields["end_time"]: "Until"})
        shown.insert(0, "When", when)
        times = ["When", "Until"]
    names: list[str] = []
    for col in shown.columns:
        name = header_words(col)
        names.append(name if name not in names else f"{name} ({len(names) + 1})")  # never two of one name
    shown = shown.set_axis(names, axis=1)
    first = []
    if titles is not None and len(titles) == len(shown):
        shown.insert(0, title_name if title_name not in names else f"{title_name} (booking)", list(titles))
        first = [shown.columns[0]]
    elif "Title" in shown.columns:
        first = ["Title"]
    timed = [header_words(c) if c in rows.columns else c for c in times]
    timed = [c for c in timed if c in shown.columns and c not in first]
    rest = [c for c in shown.columns if c not in first and c not in timed]
    return shown[first + timed + [c for c in rest if not _is_record(c)] + [c for c in rest if _is_record(c)]]


def fit_rem(shown: pd.DataFrame) -> int:
    """About how wide (in rem) the preview's table must be for every column to sit beside the others at its longest
    word, which never breaks (times, dates and names are kept together, ui.keep_together), with its padding; a box
    narrower than this draws the rows as cards (PREVIEW_CARD_CSS). Generous on purpose: a card is better than a cut."""
    def longest(values) -> int:
        words = [w for v in values for w in re.split(r"[ \t\n]+", ui.keep_together(str(v)))]
        return max((len(w) for w in words), default=0)
    need = 0.0
    for col in shown.columns:
        need += max(longest([col]), longest(shown[col].fillna("").tolist()), 4) * 0.62 + 1.6
    return int(need * 1.15) + 2


def made_parts(kind: str, rows: int, span: tuple[date, date] | None = None, left_out=()) -> list[str]:
    """What the made line says, piece by piece: "✓ Made: Volunteer occurrences, Dec 28 – Jan 3", "22 rows", "Dec 29
    left out", "Next: upload it to HandsOn Connect"."""
    name = KIND_NAMES.get(kind, kind)
    if span is not None:
        a, b = span
        name += f", {common.short_day(a)}" + (f" – {common.short_day(b)}" if b != a else "")
    parts = [f"✓ Made: {name}", ui.plural(int(rows), "row")]
    days = [common.short_day(d) for d in sorted(left_out)]
    if days:
        parts.append((", ".join(days[:-1]) + " and " + days[-1] if len(days) > 1 else days[0]) + " left out")
    parts.append(f"Next: {NEXT.get(kind, 'upload it')}")
    return parts


def made_line(kind: str, rows: int, span: tuple[date, date] | None = None, left_out=()) -> str:
    """"✓ Made: Volunteer occurrences, Dec 28 – Jan 3 · 22 rows · Dec 29 left out · Next: upload it to HandsOn
    Connect"."""
    return " · ".join(made_parts(kind, rows, span, left_out))


def leave_key(key: str) -> str:
    return f"_rb_leave_{key}"


def left_days(key: str) -> frozenset[str]:
    """The days this browser left out of one file (ISO), for its builder's `leave_out`."""
    return frozenset(st.session_state.get(leave_key(key)) or ())


def _leave_day(key: str, day: str, out: bool) -> None:
    """Leave this day out of the file, or Put it back (a callback): the file is built again in this run."""
    days = set(st.session_state.get(leave_key(key)) or ())
    (days.add if out else days.discard)(day)
    st.session_state[leave_key(key)] = sorted(days)


def _want_file(key: str, token: str) -> None:
    """Check again and make the file (a callback): the file is made in this run, once the page has read the
    choices on screen (review). `token`: the preview the click was on (its file's SHA-256 and the store's
    version), so the second click of a double click makes nothing new."""
    st.session_state[f"_rb_make_{key}"] = token


def _make(ctx: ui.Context, key: str, make: Callable[[datetime], common.Built],
          after_make: Callable[[common.Built, dict], str | None] | None, wanted: str) -> None:
    """Make the file asked for: every check again with the latest data, then the CSV and its manifest (saved
    in real mode, listed under Files made). Said under the button (assign.note)."""
    made_key, where = f"_rb_made_{key}", f"{key}-make"
    made = st.session_state.get(made_key)
    if made and made.get("token") == wanted:  # a second click on the preview this file was made from
        assign.note("That file is made: download it below.", where)
        return
    again = make(check_clock(ctx, make(None).sources))  # right before download, as the brief asks
    if not again.ok:
        st.session_state.pop(made_key, None)
        assign.note("Something changed since the preview, and the file can't be made now. See the check above.",
                    where, ok=False)
        return
    meta = common.manifest(again, ctx.view.role, data.mountain_now(), ctx.snap.mode)
    if ctx.snap.mode == "real":
        common.save(again, meta)
    ctx.store.add("export_batches", ctx.view.role, f"Made {meta['file']} ({meta['rows']} rows)",
                  kind=again.kind, built_at=meta["built_at"], built_by_role=ctx.view.role, rows=meta["rows"],
                  sha256=meta["sha256"], expires_at=meta["expires_at"], file=meta["file"],
                  sources=json.dumps(again.sources))
    said = after_make(again, meta) if after_make is not None else None
    st.session_state[made_key] = {"csv": again.csv_bytes(), "meta": meta, "token": wanted,
                                  "line": made_parts(again.kind, meta["rows"], again.span, again.left_out)}
    if said:
        assign.note(said, where)


def _problem_line(p: common.Problem, told: bool = False) -> str:
    """One problem in words: ⚠︎ on a conflict (ⓘ on anything else that needs a look), its day and what it is, who
    decides, then its rows in small type: "⚠︎ Tue Dec 29: Bramble is on two lessons at once · the Equestrian program
    manager decides (rows 23 to 25)". `told`: the decider has it in their To do too, said under it."""
    mark = "⚠︎" if p.hit else "ⓘ"
    words = p.message + (f" · {p.decider} decides" if p.decider else "")
    rows = common.rows_words(p.all_rows)
    small = f" <span class='rb-muted'><small>({html.escape(rows)})</small></span>" if rows else ""
    cls = "rb-attn" if p.hit else "rb-attn rb-attn-check"
    todo_line = "<span class='rb-fix'>It's in their To do too.</span>" if told else ""
    return f"<div class='{cls}'>{mark} {html.escape(ui.keep_together(words))}{small}{todo_line}</div>"


def _grouped(problems: list[common.Problem]) -> list[common.Problem]:
    """Problems with rows, each said once: a conflict per hit as it is; the same message on several rows (an empty
    cell, say) as one line listing its rows."""
    out: list[common.Problem] = []
    same: dict[tuple[str, str], common.Problem] = {}
    for p in problems:
        if p.hit or p.day is not None:
            out.append(p)
            continue
        k = (p.level, p.message)
        if k in same:
            same[k].rows = sorted(set(same[k].all_rows) | set(p.all_rows))
        else:
            same[k] = common.Problem(p.level, p.message, rows=list(p.all_rows))
            out.append(same[k])
    return out


def _in_their_todo(p: common.Problem, today: date) -> bool:
    """Is this conflict in its decider's To do too? A program manager's (and Leadership's) on an Equestrian
    session-sheet lesson in the next 14 days (todo.file_waits)."""
    from .. import rulesettings, todo
    if not p.hit or p.day is None or not (today <= p.day < today + timedelta(days=todo.FILE_DAYS)):
        return False
    return p.decider.endswith("program manager") or p.decider == rulesettings.LEADERSHIP


def _review_lines(ctx: ui.Context, key: str, built: common.Built, leaves: bool) -> None:
    """The check as a review: "Ready 22 · Needs a look 3", the days left out (Put it back), a stop with the whole
    file in its own box (an old source, in today's words), then one line per problem with Leave this day out."""
    phone = ui.is_phone()
    if not built.rows.empty or built.left_out:
        ready, look = common.review_counts(built)
        st.markdown(f"<p><strong>Ready {ready}</strong> · Needs a look {look}</p>", unsafe_allow_html=True)
    for d in built.left_out:
        words = html.escape(ui.keep_together(f"Left out: {common.short_day(d)}"))
        acts = ui.decision_row(f"<div class='rb-muted'>{words}</div>", ui.wkey("leave-back", key, d))
        with acts:
            k = ui.wkey("leave-put", key, d)
            st.button("Put it back", key=k, type="tertiary", icon=":material/undo:", on_click=_leave_day,
                      args=(key, d.isoformat(), False), width="stretch" if phone else "content")
            ui.name_button(k, f"Put {common.day_words(d)} back in the file")
    whole = [p for p in built.stops if not p.all_rows and not p.hit]
    if whole:
        items = "".join(f"<li>{html.escape(p.message)}</li>" for p in whole[:40])
        st.markdown(f"<div class='rb-attn'><strong>{icons.icon('block')} Can't make this file yet</strong> "
                    f"({ui.plural(len(whole), 'problem')})<ul>{items}</ul></div>", unsafe_allow_html=True)
    lines = _grouped([p for p in built.problems if p.all_rows or p.hit])
    today = ui.today(ctx)
    offered: set[date] = set()
    for n, p in enumerate(lines[:40]):
        acts = ui.decision_row(_problem_line(p, _in_their_todo(p, today)),
                               ui.wkey("look", key, p.hit or p.message, n))
        if leaves and p.day is not None and p.day not in offered:  # one Leave a day, on its first line
            offered.add(p.day)
            with acts:
                k = ui.wkey("leave", key, p.day, n)
                st.button(f"Leave {common.short_day(p.day)} out", key=k, type="secondary",
                          icon=":material/event_busy:", on_click=_leave_day, args=(key, p.day.isoformat(), True),
                          width="stretch" if phone else "content")
                ui.name_button(k, f"Leave {common.day_words(p.day)} out of the file")
    if len(lines) > 40:
        st.caption(f"…and {len(lines) - 40} more.")
    if not built.stops:
        st.markdown("<div class='rb-ok'>✔︎ Every source is recent enough, no row has a conflict, and every row fits "
                    "the template.</div>", unsafe_allow_html=True)
    for p in built.warnings:
        if not p.all_rows:
            st.markdown(f"<div class='rb-attn rb-attn-check'>ⓘ {html.escape(p.message)}</div>",
                        unsafe_allow_html=True)


def _preview(ctx: ui.Context, key: str, built: common.Built) -> None:
    """The file as a schedule (preview_frame), in a table whose words wrap (a card per row on a phone)."""
    if built.rows.empty:
        st.caption("Nothing to preview yet.")
        return
    titles, title_name = (built.titles or None), "Lesson"
    if built.kind == "change_requests" and "Target_Record_Id__c" in built.rows.columns:
        by_sid = dict(zip(ctx.snap.events["source_id"], ctx.snap.events["title"])) if not ctx.snap.events.empty else {}
        titles, title_name = [str(by_sid.get(r, "")) for r in built.rows["Target_Record_Id__c"]], "Booking"
    shown = preview_frame(built.rows.head(300), titles[:300] if titles else None, title_name)
    name = KIND_NAMES.get(built.kind, built.label)
    # The first few rows, the rest folded under them: the check (step 3) stays near the top of the page.
    first = PREVIEW_ROWS_PHONE if ui.is_phone() else PREVIEW_ROWS  # a phone's cards are tall
    rem = fit_rem(shown)
    cls = f"rb-prep-fit-{rem}"
    css = PREVIEW_CARD_CSS.format(rem=rem, cls=cls)
    st.markdown(css + ui.table_html(shown.head(first), f"Preview of {name}", f"rb-prep-preview {cls}"),
                unsafe_allow_html=True)
    if len(shown) > first:
        with st.expander(f"Show all {ui.plural(len(built.rows), 'row')}", icon=":material/table_rows:"):
            st.markdown(css + ui.table_html(shown.iloc[first:], f"Preview of {name}, the rest of the rows",
                                            f"rb-prep-preview {cls}"), unsafe_allow_html=True)
    more = " The first 300 are shown." if len(built.rows) > 300 else ""
    st.caption(f"{ui.plural(len(built.rows), 'row')}.{more} " + " ".join(built.notes)
               + " Names, days and times are in words here, record numbers last; the file keeps the names and order "
               "its upload needs.")


def review(ctx: ui.Context, key: str, make: Callable[[datetime], common.Built], allowed: bool,
           who_cant: str, after_make: Callable[[common.Built, dict], str | None] | None = None, *,
           leaves: bool = False) -> None:
    """Preview, check and make one file. `make(now)` builds it with every check run as of `now`. A file made
    is made first, so everything drawn below is as it now stands; `after_make(built, meta)` runs right after
    it's listed under Files made and may return a line to say under the button. `leaves`: the file can leave a
    day out (its builder reads left_days(key)), so a problem on one day offers "Leave Dec 29 out"."""
    wanted = st.session_state.pop(f"_rb_make_{key}", None)
    if wanted and allowed:
        _make(ctx, key, make, after_make, wanted)
    first = make(None)
    now = check_clock(ctx, first.sources)
    built = make(now)
    name = KIND_NAMES.get(built.kind, built.label)
    pilot = f" <span class='rb-muted'><small>· {html.escape(PILOT)}</small></span>" if built.draft else ""
    st.markdown(f"<p><strong>{html.escape(name)}</strong>{pilot}</p>", unsafe_allow_html=True)
    ui.subsection("2. Preview")
    _preview(ctx, key, built)
    ui.subsection("3. Check")
    st.markdown(_sources_html(built.sources, now), unsafe_allow_html=True)
    _review_lines(ctx, key, built, leaves)
    ui.subsection("4. Make the file")
    if not allowed:
        st.caption(who_cant)
        return
    made_key = f"_rb_made_{key}"
    st.button("Check again and make the file", key=f"{key}-make", type="primary", disabled=not built.ok,
              icon=":material/fact_check:", on_click=_want_file,
              args=(key, f"{built.sha256()}-{ctx.store.version()}"),
              help="Runs every check again with the latest data, then makes the CSV and its manifest.")
    assign.show_done(f"{key}-make")
    made = st.session_state.get(made_key)
    if made:
        meta = made["meta"]
        parts = made.get("line") or made_parts(meta.get("type", ""), meta.get("rows", 0))
        st.markdown(f"<div class='rb-ok'>{html.escape(ui.keep_together(' · '.join(parts)))}</div>",
                    unsafe_allow_html=True)
        c1, c2 = st.columns(2)
        c1.download_button(f"Download {meta['file']}", made["csv"], file_name=meta["file"], mime="text/csv",
                           key=f"{key}-csv", on_click="ignore", icon=":material/download:", type="primary")
        c2.download_button("Download its manifest (.json)", json.dumps(meta, indent=2).encode("utf-8"),
                           file_name=meta["file"].replace(".csv", ".json"), mime="application/json",
                           key=f"{key}-json", on_click="ignore", icon=":material/description:")
        exp = pd.Timestamp(meta["expires_at"])
        where = ("Saved in data/raw/exports/ on this computer too. " if ctx.snap.mode == "real" else "")
        st.markdown(f"<div class='rb-attn rb-attn-check'><strong>Upload it by {exp:%a %b} {exp.day}, "
                    f"{rules.fmt_time(exp)}, then delete it.</strong> Never email it. {where}SHA-256 "
                    f"<code>{meta['sha256'][:16]}…</code> (the full one is in the manifest).</div>",
                    unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Tab: HandsOn Connect volunteer occurrences (Equestrian pilot)
# ---------------------------------------------------------------------------
def _hoc_tab(ctx: ui.Context, day: date) -> None:
    _steps(1)
    st.caption("Occurrences for each Equestrian lesson that needs volunteers, on the opportunity for its kind of "
               "lesson: roles and how many, with the volunteer times. Riders appear as initials; volunteers are "
               "never named. HandsOn Connect takes imported occurrences only on date-and-time opportunities, and NAC's "
               "are recurring, so check the file with the volunteer team and Salesforce's admin before you upload it. "
               "Sign-ups are never imported: volunteers sign themselves up.")
    c1, c2 = st.columns(2)
    first = c1.date_input("From", value=day, key="hoc_from", format="MM/DD/YYYY")
    last = c2.date_input("To", value=first + timedelta(days=6), min_value=first, key="hoc_to", format="MM/DD/YYYY")
    cols = hoc.template_columns(ctx.snap.mode)
    occ = reader(ctx).volunteer_occurrences()
    sheet_as_of = ctx.snap.eq_imported_at or ctx.snap.refreshed_at

    def make(now):
        sources = {"Equestrian session sheet": sheet_as_of,
                   "HandsOn Connect occurrences": as_of(ctx, "volunteer_occurrences")}
        built = hoc.build(ctx.snap.eq_rows, occ, first, last, cols, ctx.violations, sources,
                          hoc.opportunities(ctx.snap.mode), left_days("hoc"), events=ctx.by_id, staff=ctx.snap.staff)
        if now is not None:
            built.problems = common.stale_problems(sources, now) + built.problems
        return built

    if cols is None:
        st.info("No HandsOn Connect import template yet. Ask the volunteer team for theirs and save it as "
                "data_private/salesforce/hoc_import_template.csv (it stays on this computer).")
    review(ctx, "hoc", make, ctx.can("exports"),
           f"Viewing as {ctx.view.role}: the volunteer team and program managers make this file.", leaves=True)


# ---------------------------------------------------------------------------
# Tab: GoMeddo schedule
# ---------------------------------------------------------------------------
def _gomeddo_tab(ctx: ui.Context, day: date) -> None:
    _steps(1)
    rd = reader(ctx)
    res = gomeddo.resources(rd.gomeddo_resources())
    existing = gomeddo.reservations(rd.gomeddo_reservations())
    if res.empty:
        st.info("Roundup has no list of GoMeddo resources in this mode yet: it comes from Salesforce (live mode) or "
                "an export of B25__Resource__c. Until then it can't make this file.")
        return
    how = st.segmented_control("Make", ["Set up a season", "Clone a week"], default="Set up a season",
                               key="gm_how", required=True) or "Set up a season"
    names = dict(zip(res["id"], res["name"]))
    labels = {r["id"]: f"{r['name']} · {r['type']}" for r in res.to_dict("records")}
    blocks: list[gomeddo.Block] = []
    if how == "Set up a season":
        c1, c2 = st.columns([1.4, 1])
        # Starts empty: no lodge room is paired with Equestrian until someone picks one.
        rid = c1.selectbox("Resource", list(labels), format_func=labels.get, key="gm_res", index=None,
                           placeholder="Pick a resource")
        picked = [rid] if rid is not None else []
        title = c2.text_input("Title on each block", value="Open lesson block", max_chars=60, key="gm_title")
        c1, c2, c3, c4 = st.columns(4)
        first = c1.date_input("First day", value=day, key="gm_first", format="MM/DD/YYYY")
        last = c2.date_input("Last day", value=first + timedelta(days=55), min_value=first, key="gm_last",
                             format="MM/DD/YYYY")
        t1 = c3.time_input("From", value=time(15, 0), step=900, key="gm_t1")
        t2 = c4.time_input("To", value=time(15, 50), step=900, key="gm_t2")
        c1, c2 = st.columns([2.2, 1])
        wds = c1.pills("Days", gomeddo.WEEKDAYS, selection_mode="multi", default=["Tuesday", "Thursday"], key="gm_days")
        cap = c2.number_input("Capacity", 1, 40, 1, key="gm_cap")
        program = st.text_input("Program (as GoMeddo names it)", value="Equestrian", max_chars=60, key="gm_prog")
        blackout = _blackout(first, last, "gm_black")
        if rid is not None:
            blocks = gomeddo.season(rid, names[rid], title, program, [gomeddo.WEEKDAYS.index(w) for w in wds or []],
                                    t1, t2, first, last, blackout, int(cap))
    else:
        c1, c2 = st.columns([2, 1])
        rids = c1.multiselect("Resources", list(labels), format_func=labels.get, key="gm_cres", select_all=False,
                              default=list(res.loc[res["type"].isin(C.GOMEDDO_EQ_RESOURCE_TYPES), "id"])[:3])
        week = c2.date_input("Copy the week of", value=day - timedelta(days=day.weekday()), key="gm_week",
                             format="MM/DD/YYYY")
        c1, c2 = st.columns(2)
        first = c1.date_input("Into the weeks from", value=week + timedelta(days=7), key="gm_cfirst", format="MM/DD/YYYY")
        last = c2.date_input("Until", value=first + timedelta(days=27), min_value=first, key="gm_clast",
                             format="MM/DD/YYYY")
        blackout = _blackout(first, last, "gm_cblack")
        blocks = gomeddo.clone_week(existing, names, rids, week, first, last, blackout, "Equestrian")
        picked = list(rids or [])
        st.caption("Each booking that week becomes an open block on the same weekday and time; riders' initials are "
                   "left out.")
    fmt = C.GOMEDDO_IMPORT_FORMAT

    def make(now):
        sources = {"GoMeddo reservations": as_of(ctx, "gomeddo_reservations"),
                   "GoMeddo resources": as_of(ctx, "gomeddo_resources")}
        built = gomeddo.build(blocks, fmt, res, existing, sources)
        if blocks:
            built.span = (min(b.start for b in blocks).date(), max(b.start for b in blocks).date())
        if not picked:  # nothing to make blocks on yet, so the file waits (its Make button too)
            built.problems = [common.Problem(common.STOP, "Pick a resource first.")]
        if now is not None:
            built.problems = common.stale_problems(sources, now) + built.problems
        return built

    review(ctx, f"gm-{how}", make, ctx.can("export_gomeddo"),
           f"Viewing as {ctx.view.role}: program managers make GoMeddo files.")


def _blackout(first: date, last: date, key: str) -> set[date]:
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    picked = st.multiselect("Blackout days (no blocks)", days, key=key, format_func=lambda d: f"{d:%a %b} {d.day}",
                            select_all=False,
                            help="Holidays, closures, horse rest weeks: nothing is made on these days.")
    return set(picked)


# ---------------------------------------------------------------------------
# Tab: Change requests
# ---------------------------------------------------------------------------
def _ask_form(ctx: ui.Context, day: date) -> None:
    asked = st.query_params.get("cr")
    events = ui.in_range(ctx.snap.events, day, day + timedelta(days=13))
    if ctx.view.programs and not events.empty:  # a program manager asks about My programs' bookings
        events = events[events["department"].isin(ctx.view.programs)]
    events = events[events.apply(lambda e: crq.target_of(e) is not None, axis=1)] if not events.empty else events
    if events.empty:
        st.caption("No Salesforce bookings in the next two weeks to ask about.")
        return
    events = events.sort_values("start")
    labels = {e["event_id"]: f"{e['title']} · {assign.when(e)}" for e in events.to_dict("records")}
    ids = list(labels)
    idx = ids.index(asked) if asked in ids else 0
    eid = st.selectbox("Booking", ids, index=idx, format_func=labels.get, key="cr_event")
    ev = ctx.event(eid)
    c1, c2 = st.columns(2)
    kind = c1.selectbox("Change", list(crq.KINDS), key="cr_kind", format_func=lambda k: f"{k}: {crq.KINDS[k][0]}")
    reason = c2.selectbox("Why", crq.REASONS, key="cr_reason", help="Picked from a list, so nothing personal ends up "
                                                                    "in Salesforce.")
    _, field, ask = crq.KINDS[kind]
    current, proposed = "", ""
    if ask == "number":
        current = str(int(ev["capacity"])) if kind == "Capacity drop" and pd.notna(ev["capacity"]) else ""
        top = int(ev["capacity"]) if pd.notna(ev["capacity"]) else 40
        low = int(ev["booked"]) if kind == "Capacity drop" and pd.notna(ev["booked"]) else 0
        value = st.number_input("New capacity" if kind == "Capacity drop" else "How many came", min_value=low,
                                max_value=max(top, low), value=max(low, top - 1 if kind == "Capacity drop" else low),
                                key=f"cr_num-{kind}")
        proposed = str(int(value))
        if kind == "Capacity drop":
            st.caption(f"Can't go below the {low} already signed up.")
    elif ask == "person":
        staff = ctx.snap.staff[ctx.snap.staff["role"] != "volunteer"].sort_values("name")
        sid = st.selectbox("Give it to", list(staff["staff_id"]), key="cr_person",
                           format_func=dict(zip(staff["staff_id"], staff["name"])).get)
        proposed = _initials(ctx.staff_name(sid))
        current = ", ".join(_initials(ctx.staff_name(s)) for s in ev["staff"])
        st.caption(f"The file carries initials ({proposed}), not names: the Salesforce admin matches the instructor.")
    else:
        horses = sorted(ctx.snap.resources.loc[ctx.snap.resources["resource_type"] == "horse", "name"])
        proposed = st.selectbox("Horse", horses, key="cr_horse") if horses else ""
        current = ", ".join(ev["equipment"])
    st.button("Add to the requests", key="cr_add", type="primary", icon=":material/add:", disabled=not proposed,
              on_click=_add_request, args=(ctx, eid, kind, reason, field, current, proposed))
    assign.show_done("cr-add")


def _add_request(ctx: ui.Context, eid: str, kind: str, reason: str, field: str, current: str, proposed: str) -> None:
    """Add to the requests (a callback): what the form holds at the click (a number typed and the button clicked
    at once arrive together); said under the button."""
    ss = st.session_state
    _, _, ask = crq.KINDS[kind]
    if ask == "number" and ss.get(f"cr_num-{kind}") is not None:
        proposed = str(int(ss[f"cr_num-{kind}"]))
    elif ask == "person" and ss.get("cr_person"):
        proposed = _initials(ctx.staff_name(ss["cr_person"]))
    elif ask not in ("number", "person") and ss.get("cr_horse"):
        proposed = str(ss["cr_horse"])
    reason = ss.get("cr_reason") or reason
    ev = ctx.event(eid)
    if ev is None or not proposed:
        assign.note("Pick the booking and the change first.", "cr-add", ok=False)
        return
    obj, rid = crq.target_of(ev)
    try:
        ctx.store.add("change_requests", ctx.view.role,
                      f"Asked for a {kind.lower()} on {ev['title']} ({assign.when(ev)})",
                      type=kind, target_object=obj, target_record_id=rid, field=field, current_value=current,
                      proposed_value=proposed, reason=reason, requested_by_role=ctx.view.role,
                      requested_at=crq.now_iso(), status="Proposed",
                      source_as_of=as_of(ctx, "offerings") or ctx.snap.refreshed_at)
    except NotAllowed as e:
        assign.note(str(e), "cr-add", ok=False)
        return
    assign.note(f"{added_words(ctx, ev, kind, ask, proposed, ss.get('cr_person'))} It waits under Waiting to go "
                "until the change-request file is made.", "cr-add")


def added_words(ctx: ui.Context, ev, kind: str, ask: str, proposed: str, person=None) -> str:
    """The line after Add to the requests, naming the booking in words (ui.title_words, never a code): "Added: Pat E.
    on Archery · Morning Group.", "Added: Bramble on Equestrian · Private Lesson.", "Added: capacity drop to 6 on
    Archery · Morning Group."."""
    title = ui.title_words(ev, ctx) or str(ev.get("title") or "")
    if ask == "person" and person:
        what = ui.name_or_someone(ctx, person)
    elif ask == "number":
        what = f"{kind.lower()} to {proposed}"
    else:
        what = str(proposed or kind.lower())
    return f"Added: {what} on {assign.full_stop(title)}"


def _withdraw_request(ctx: ui.Context, row_id: int, kind: str, what: str, where: str) -> None:
    """Withdraw (a callback): said where its row was."""
    try:
        ctx.store.update("change_requests", row_id, ctx.view.role, f"Withdrew the {kind.lower()} on {what}",
                         action="withdrawn", status="Withdrawn")
    except NotAllowed as e:
        assign.note(str(e), where, ok=False)
        return
    assign.note(f"Withdrawn: {kind.lower()} on {assign.full_stop(what)}", where)


def _mark_request(ctx: ui.Context, row_id: int, mark: str, kind: str, what: str, where: str) -> None:
    """Done in Salesforce, Turned down or Send again on a request sent in a file (a callback; MARKS): Roundup's
    own record of what Salesforce's admin said, said where its row was. Send again puts it back under Waiting
    to go, for the next file (one never uploaded, say)."""
    _, _, status, action, said = MARKS[mark]
    try:
        ctx.store.update("change_requests", row_id, ctx.view.role, f"{said}: the {kind.lower()} on {what}",
                         action=action, status=status)
    except NotAllowed as e:
        assign.note(str(e), where, ok=False)
        return
    assign.note(f"{said}: {kind.lower()} on {assign.full_stop(what)}", where)


def _sent_in(ctx: ui.Context, record_ids: list[int], meta: dict) -> str:
    """After the change-request file is made (review's after_make): each request it carries is sent, waiting on
    Salesforce's admin, so the next file never carries it again. Said under the button."""
    reqs = _requests_table(ctx)
    what = dict(zip(reqs["id"].astype(int), reqs["What"])) if not reqs.empty else {}
    sent = 0
    for rid in record_ids:
        row = ctx.store.get("change_requests", rid)
        if row is None or row["status"] not in crq.TO_SEND:  # sent meanwhile, from another page or browser
            continue
        ctx.store.update("change_requests", rid, ctx.view.role,
                         f"Sent in {meta['file']}: {row['type']} on {what.get(rid, row['target_record_id'])}",
                         action="sent", status=crq.SENT)
        sent += 1
    if not sent:
        return ""
    them = "The change request in this file is" if sent == 1 else f"The {sent} change requests in this file are"
    return f"{them} now under “Sent, waiting on Salesforce's admin”."


def _request_html(r: dict, tail: str) -> str:
    """One change request in words: what, on which booking, the field from and to (one piece on a line: "5 → 3"),
    and why; `tail` under it. An empty current value reads "none" (Instructor: none → A.P.)."""
    def text(v) -> str:
        return "" if planning.blank(v) else str(v)
    field = crq.FIELD_WORDS.get(text(r["field"]), text(r["field"]))
    words = (f"{html.escape(text(r['type']))}</strong> on {html.escape(text(r['What']))} · "
             f"{html.escape(field[:1].upper() + field[1:])}: {html.escape(text(r['current_value']) or 'none')}"
             f"{ui.NBSP}→{ui.NBSP}{html.escape(text(r['proposed_value']))} · {html.escape(text(r['reason']))}")
    return (f"<div class='rb-attn rb-attn-check'>{ui.status_badge('request')} <strong>{ui.keep_together(words)}"
            f"<span class='rb-fix'>{html.escape(ui.keep_together(tail))}</span></div>")


def _initials(name: str) -> str:
    return "".join(f"{p[0].upper()}." for p in str(name).split() if p[:1].isalpha())


def in_my_programs(reqs: pd.DataFrame, events: pd.DataFrame, programs) -> pd.DataFrame:
    """The change requests on My programs' bookings (by the department of the booking each one targets); every one
    when no program is picked (a program manager with none, or any other role)."""
    if not programs or reqs.empty:
        return reqs
    dept = dict(zip(events["source_id"], events["department"])) if not events.empty else {}
    keep = set(programs)
    return reqs[reqs["target_record_id"].map(lambda r: dept.get(r) in keep).astype(bool)]


def _requests_table(ctx: ui.Context) -> pd.DataFrame:
    """The change requests this person sees and sends: My programs' (in_my_programs), each with its booking's
    title (What)."""
    reqs = in_my_programs(ctx.store.rows("change_requests"), ctx.snap.events, ctx.view.programs)
    if reqs.empty:
        return reqs
    by_sid = dict(zip(ctx.snap.events["source_id"], ctx.snap.events["title"]))
    return reqs.assign(What=reqs["target_record_id"].map(lambda r: by_sid.get(r, r)))


def _sent_times(ctx: ui.Context) -> dict[int, str]:
    """When each change request was last sent in a file (the audit log's "sent" lines), by its id."""
    sent = ctx.store.rows("audit_log", table_name="change_requests", action="sent")
    return {int(r): str(at) for r, at in zip(sent["record_id"], sent["at"]) if not planning.blank(r)}


def _request_lists(ctx: ui.Context) -> None:
    """Waiting to go (no file has carried them yet; Withdraw) and Sent, waiting on Salesforce's admin (in a file
    made; Done in Salesforce, Turned down, Send again). What a click did is said in its row's place."""
    reqs = _requests_table(ctx)
    may = ctx.can("change_requests")
    waiting = reqs[reqs["status"].isin(crq.TO_SEND)] if not reqs.empty else reqs
    ui.subsection("Waiting to go")
    if waiting.empty:
        assign.show_rest("cr-w", 0)  # the last one, just withdrawn
        st.caption("No change requests waiting to go.")
    else:
        for n, r in enumerate(waiting.to_dict("records")):
            assign.show_done(f"cr-w-{n}")  # one just withdrawn: said where its row was
            acts = ui.decision_row(_request_html(r, f"Waiting to go · Asked by {r['requested_by_role'] or ''}"),
                                   ui.wkey("cr-w-row", r["id"], n))
            if may:
                with acts:
                    ui.action_button("undo", "Withdraw", ui.wkey("cr-w", r["id"], n),
                                     f"Withdraw: {r['type']} on {r['What']}", on_click=_withdraw_request,
                                     args=(ctx, int(r["id"]), r["type"], r["What"], f"cr-w-{n}"))
        assign.show_rest("cr-w", len(waiting))
    sent = reqs[reqs["status"] == crq.SENT] if not reqs.empty else reqs
    ui.subsection("Sent, waiting on Salesforce's admin")
    if sent.empty:
        assign.show_rest("cr-s", 0)  # the last one, just marked
        st.caption("Nothing sent is waiting on Salesforce's admin.")
        return
    when = _sent_times(ctx)
    for n, r in enumerate(sent.to_dict("records")):
        assign.show_done(f"cr-s-{n}")  # one just marked: said where its row was
        stamp = when.get(int(r["id"]))
        # The badge says "Requested" (ui.status_badge): the line under it says when it went and who asked.
        tail = (f"Sent {ui.fmt_stamp(stamp)} · " if stamp else "Sent · ") + f"Asked by {r['requested_by_role'] or ''}"
        acts = ui.decision_row(_request_html(r, tail), ui.wkey("cr-s-row", r["id"], n))
        if not may:
            continue
        with acts:
            for label, (part, icon, *_rest) in MARKS.items():
                k = ui.wkey("cr-s", part, r["id"], n)
                st.button(label, key=k, type="tertiary", icon=icon, on_click=_mark_request,
                          args=(ctx, int(r["id"]), label, r["type"], r["What"], f"cr-s-{n}"))
                ui.name_button(k, f"{label}: {r['type']} on {r['What']}")
    assign.show_rest("cr-s", len(sent))


def _requests_tab(ctx: ui.Context, day: date) -> None:
    # Filled last, so a file just made has moved its requests on (review makes it first); one keyed box, as its
    # rows come and go.
    lists = st.container(key="rb_cr_lists")
    if ctx.can("change_requests"):
        with st.expander("1. Ask Salesforce for a change", icon=":material/edit_note:",
                         expanded=bool(st.query_params.get("cr"))):
            _ask_form(ctx, day)
    else:
        _steps(1)

    def make(now):
        sources = {"Salesforce offerings": as_of(ctx, "offerings") or ctx.snap.refreshed_at}
        built = crq.build(in_my_programs(ctx.store.rows("change_requests"), ctx.snap.events, ctx.view.programs),
                          sources)
        if now is not None:
            built.problems = common.stale_problems(sources, now) + built.problems
        return built

    review(ctx, "cr", make, ctx.can("change_requests"),
           f"Viewing as {ctx.view.role}: program managers send change requests.",
           after_make=lambda built, meta: _sent_in(ctx, built.record_ids, meta))
    st.caption("Roundup never applies a change: Salesforce's admin does, from this file. When they say how it went, "
               "mark each request under Sent, waiting on Salesforce's admin.")
    with lists:
        _request_lists(ctx)


# ---------------------------------------------------------------------------
# Tab: Files made
# ---------------------------------------------------------------------------
def _made_tab(ctx: ui.Context) -> None:
    made = ctx.store.rows("export_batches")
    if made.empty:
        st.caption("No files made yet.")
        return
    made = made.sort_values("id", ascending=False)
    words = {"hoc": "HandsOn Connect occurrences", "gomeddo": "GoMeddo schedule", "change_requests": "Change requests"}
    table = pd.DataFrame({
        "Made": pd.to_datetime(made["built_at"]).apply(lambda t: f"{t:%a %b} {t.day}, {rules.fmt_time(t)}"),
        "File": made["file"], "What": made["kind"].map(lambda k: words.get(k, k)), "Rows": made["rows"],
        "By": made["built_by_role"],
        "Upload by": pd.to_datetime(made["expires_at"]).apply(lambda t: f"{t:%a %b} {t.day}, {rules.fmt_time(t)}"),
        "SHA-256": made["sha256"].str[:12] + "…"})
    st.dataframe(table, hide_index=True, key="made_tbl")
    st.caption("Each file's manifest has the full SHA-256 and each source's “as of”. "
               + ("Files are in data/raw/exports/: delete each one after it's uploaded. " if ctx.snap.mode == "real"
                  else "Sample mode saves nothing on disk. ")
               + "Never email them.")


def makers(rights: tuple[str, ...]) -> str:
    """Who makes these files, in words, from store.RIGHTS: "program managers and the volunteer team"."""
    who = [ROLE_WORDS.get(role, role) for role, has in RIGHTS.items() if has & set(rights)]
    return (who[0] if len(who) == 1 else ", ".join(who[:-1]) + " and " + who[-1]) if who else "nobody yet"


def tabs_for(ctx: ui.Context) -> list[str]:
    """The role's tabs: the files it makes, in TABS order, then Files made. The same for the role every time."""
    return [t for t in TABS if t not in FILES or ctx.can(FILES[t][0])]


def first_tab(role: str, programs, shown: list[str], asked: str | None = None) -> str:
    """The tab Prepare files opens on: ?tab= when it names one of the role's tabs (TAB_ADDRESS), else the role's own
    file: the volunteer team Volunteer occurrences, a program manager with Equestrian in My programs the GoMeddo
    schedule, other program managers Change requests, Leadership Files made."""
    want = TAB_ADDRESS.get(str(asked or "").strip().lower()) or TAB_ADDRESS.get(str(asked or "").strip())
    if want in shown:
        return want
    own = {"Volunteer team": "Volunteer occurrences", "Leadership": "Files made"}.get(role, "")
    if role == "Program manager":
        own = "GoMeddo schedule" if "Equestrian" in set(programs or ()) else "Change requests"
    return own if own in shown else shown[0]


def _others(ctx: ui.Context, shown: list[str]) -> None:
    """The files this role doesn't make, under one expander: what each is and who makes it, with no form."""
    others = [t for t in FILES if t not in shown]
    if not others:
        return
    with st.expander("Files other teams make", icon=":material/groups:"):
        items = "".join(f"<li><strong>{html.escape(t)}</strong>: {html.escape(FILES[t][1])}. Made by "
                        f"{html.escape(makers((FILES[t][0],)))}.</li>" for t in others)
        st.markdown(f"<ul>{items}</ul>", unsafe_allow_html=True)


def render(ctx: ui.Context) -> None:
    assign.show_done()
    day = ui.current_day(ctx)
    page_help.title(PAGE, "Prepare files")
    st.caption("Import files a person checks and uploads: Roundup never sends anything to another system. Each "
               "one is previewed, checked (sources not too old, no conflicts, every row fits the template), then "
               "made as a CSV with a manifest. IDs and initials only. Delete each file after you upload it, and never "
               "email it.")
    shown = tabs_for(ctx)
    if not any(t in FILES for t in shown):
        who = makers(tuple(right for right, _ in FILES.values()))
        st.markdown(f"<div class='rb-attn rb-attn-check'>You're viewing as <strong>{html.escape(ctx.view.role)}"
                    f"</strong>: you can look at the files made; {html.escape(who)} make them.</div>",
                    unsafe_allow_html=True)
    asked = st.query_params.get("tab") or ("Change requests" if st.query_params.get("cr") else None)
    default = first_tab(ctx.view.role, ctx.view.programs, shown, asked)
    draw = {"Volunteer occurrences": lambda: _hoc_tab(ctx, day), "GoMeddo schedule": lambda: _gomeddo_tab(ctx, day),
            "Change requests": lambda: _requests_tab(ctx, day), "Files made": lambda: _made_tab(ctx)}
    for name, tab in zip(shown, st.tabs(shown, default=default, key="prep_tabs")):
        with tab:
            draw[name]()
    _others(ctx, shown)
    for k in [k for k in st.session_state.keys() if str(k).startswith("_rb_make_")]:
        del st.session_state[k]  # a make asked for in a tab not drawn this run: never made later by surprise
    ui.board_clicks(PAGE)  # once: a person's day in the Assign pop-up (day_panel) opens Details
    ui.show_details(ctx, PAGE)
