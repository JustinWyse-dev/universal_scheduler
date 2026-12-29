"""About the data: what was loaded, what couldn't be read, and what still needs a decision."""
from __future__ import annotations

import html
import os
import re
import tempfile
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

from .. import barncat, catalog, icons
from .. import config as C
from .. import data
from .. import help as page_help
from .. import rulesettings, sampleshift, skisync, ui

PAGE = "health"
# Where each thing on this page is set (setting names, files, folders, commands): one collapsed box at the end,
# for the roles that plan and an admin viewing as anyone (_admin_words). Everything else on the page is plain.
ADMIN = "For the Roundup administrator"


def _ski_sync(ctx: ui.Context) -> None:
    """How the ski sheet lines up with Salesforce, and how fresh each side is."""
    sync = ctx.snap.ski_sync
    if sync.empty:
        return
    ui.section("Ski & Snowboard: the sheet and Salesforce")
    both = sync[sync["on_sheet"] & (sync["offerings"] > 0)]
    levels = [skisync.compare(r)[0] for r in both.to_dict("records")]
    days = sorted(ctx.ski_sheet_days)
    c = st.columns(4)
    c[0].metric("Half days compared", len(both), help="Mornings and afternoons that are on the ski sheet and in "
                "Salesforce")
    c[1].metric("✔︎ Match", levels.count("ok"))
    c[2].metric("ⓘ Sheet has more", levels.count("note"), help="Make-ups and late bookings do this")
    c[3].metric("⚠︎ Not on the sheet", levels.count("alert"), help="Salesforce has more people booked than the "
                "sheet has in lessons. These are listed under Needs attention.")
    span = f"The ski sheet covers {days[0]:%b} {days[0].day} – {days[-1]:%b} {days[-1].day}" if days else \
        "No ski sheet has been imported"
    stamp = f", imported {ui.fmt_stamp(ctx.snap.ski_imported_at)}" if ctx.snap.ski_imported_at and days else ""
    st.caption(f"{span}{stamp}. Bookings come from Salesforce and instructors from the ski sheet. Nothing links one "
               "booking to one lesson, so the two are compared as totals per half day. The sheet is imported as a "
               "file: after it changes, the Roundup administrator imports it again.")


def _folder(folder) -> tuple[str, str]:
    """The data folder as the page shows it, and where that is in words: from the repo when it is inside it,
    from the temp folder when it is there (the sample's world around this week), so the page never shows this
    computer's user folder; otherwise in full (on Azure, a mounted share elsewhere)."""
    folder = Path(folder)
    if folder.is_relative_to(C.ROOT):
        return folder.relative_to(C.ROOT).as_posix(), ""
    temp = Path(tempfile.gettempdir())
    if folder.is_relative_to(temp):
        return folder.relative_to(temp).as_posix(), " in this computer's temp folder"
    return folder.as_posix(), ""


def path_html(path: str) -> str:
    """A path as code (for st.markdown with HTML on) that wraps only after a / or a \\, never inside a folder's
    name: <wbr> after each separator, each name escaped."""
    sep = {"/": "/<wbr>", "\\": "&#92;<wbr>"}
    return "<code>" + "".join(sep.get(part) or ui._md(part) for part in re.split(r"([/\\])", path)) + "</code>"


def folder_html(snap) -> str:
    """The data folder as the page shows it (HTML): the sample's world, its two weeks repeated around today
    (sampleshift), reads "data/sample, its two weeks repeated to follow today", never the world's temp folder."""
    if snap.mode == "sample" and Path(snap.folder).parent.name == sampleshift.COPIES:
        return f"{path_html(_folder(C.SAMPLE_DIR)[0])}, its two weeks repeated to follow today"
    folder, where = _folder(snap.folder)
    return f"{path_html(folder)}{where}"


# An inline block, so a name moves to the next line whole; 1em short of the line, so the "." or "," after one that
# had to wrap still fits beside it.
CODE = "<code style='display:inline-block;max-width:calc(100% - 1em)'>"


def code_html(text: str) -> str:
    """A setting's name, a file or a command as code (for st.markdown with HTML on), kept whole: it moves to the
    next line as one piece, and only one wider than the line wraps, after a "/" or a "_" between letters, never
    inside a word (SUBJECT_<wbr>DEPARTMENT_<wbr>KEYWORDS, roundup/<wbr>config.py)."""
    parts = re.split(r"(?<=[^\W_])([/_])(?=[^\W_])", text)
    return CODE + "".join(ui._md(p) + ("<wbr>" if i % 2 else "") for i, p in enumerate(parts)) + "</code>"


def _admin_words(ctx: ui.Context) -> bool:
    """Setting names, files, folders and commands are for the roles that plan and an admin viewing as anyone; a
    staff member or volunteer reads only the plain words."""
    return ui.plans_here(ctx) or ctx.view.admin


def render(ctx: ui.Context) -> None:
    page_help.title(PAGE, "About the data")
    st.caption("Where the schedule comes from, when it was last refreshed, and anything the app couldn't read. "
               + page_help.NEVER_CHANGES_LINE)
    snap = ctx.snap
    ev = snap.events
    # Numbers only in the tiles (a word like "Sample data" ran out of room there); the mode is said in words below.
    m = st.columns(3)
    m[0].metric("Events", len(ev))
    m[1].metric("Staff seen", len(snap.staff))
    m[2].metric("Resources", len(snap.resources))
    window = window_words(snap.window)
    mode = "Real snapshot" if snap.mode == "real" else "Sample data"
    folder = f"{ui.keep_together(' · **Folder:** ')}{folder_html(snap)}" if _admin_words(ctx) else ""
    # No line starts with "·" (ui.keep_together), on a phone with extra-large text too; the window in plain dates
    # ("Dec 14 to Jan 18", window_words), never "2026-12-14".
    st.markdown(ui.keep_together(f"**Mode:** {mode} · **Last refresh:** {ui._md(ui.fmt_stamp(snap.refreshed_at))} · "
                                 f"**Window:** {ui._md(window)}") + folder,
                unsafe_allow_html=True)
    if snap.mode == "real":
        st.caption("Real data stays in its own folder, never in the code, and the app picks up each new copy of the "
                   "schedule by itself.")

    ui.section("When each source was read")
    st.caption("Roundup shows each source as of the last time it got a copy. “Out of date” marks a copy older than "
               f"{ui.plural(C.STALE_AFTER_HOURS, 'hour')}, or the last good copy kept after a read failed.")
    st.markdown(sources_html(data.source_times(snap)), unsafe_allow_html=True)
    sf_label = {"sample": "invented sample records", "snapshot": "the Metabase copy (read-only)",
                "live": "Salesforce itself, read-only"}.get(snap.sf_mode, snap.sf_mode)
    st.caption(f"Salesforce is read from {sf_label}. Live reading runs only on a computer NAC approves.")

    ui.section("Counts by source")
    by_source = ev.groupby("source").agg(Events=("event_id", "size"), First=("start", "min"), Last=("end", "max"))
    by_source.index = [C.SOURCES.get(s, s) for s in by_source.index]
    st.dataframe(by_source, column_config={"First": st.column_config.DatetimeColumn(format="MMM D, YYYY"),
                                           "Last": st.column_config.DatetimeColumn(format="MMM D, YYYY")})
    c1, c2 = st.columns(2)
    with c1:
        ui.subsection("By event type")
        st.dataframe(ev.groupby("event_type").size().rename("Events").sort_values(ascending=False)
                     .rename_axis("Type"))
    with c2:
        ui.subsection("By status")
        st.dataframe(ev["status"].map(ui.status_text).value_counts().rename("Events").rename_axis("Status"))

    ui.section("How well each event was read")
    conf = ev["parse_confidence"].value_counts()
    c = st.columns(3)
    c[0].metric("High confidence", int(conf.get("high", 0)))
    c[1].metric("Medium (check)", int(conf.get("medium", 0)), help="Read, but the time window, program or type "
                "was worked out from the wording. Their pop-up says “Please check”.")
    c[2].metric("Unparsed", int(conf.get("unparsed", 0)), help="Didn't match any subject convention; shown as "
                "meetings, never guessed")

    unparsed = ev[ev["parse_confidence"] == "unparsed"]
    with st.expander(f"Unparsed events ({len(unparsed)})", expanded=len(unparsed) > 0):
        if unparsed.empty:
            st.caption("None.")
        else:
            st.caption("These didn't follow a known subject pattern (HOLD -, REQUEST, GF -, B05-, MOD:, program "
                       "codes…). Rename them where they were booked, or ask the Roundup administrator to add the "
                       "pattern.")
            shown = filled_columns(pd.DataFrame({"Title": unparsed["title"], "Calendar": unparsed["calendar"],
                                                 "When": unparsed.apply(ui.when_text, axis=1),
                                                 "Link": unparsed["web_link"]}))
            links = {"Link": st.column_config.LinkColumn(display_text="Open")} if "Link" in shown.columns else None
            ui.event_table(shown, unparsed["event_id"], "health-unparsed", PAGE, column_config=links)

    unassigned = ev[ev["department"] == C.UNASSIGNED]
    with st.expander(f"Unassigned department ({len(unassigned)})", expanded=len(unassigned) > 0):
        if unassigned.empty:
            st.caption("None.")
        else:
            st.caption("No calendar, program code, category or subject keyword tied these to a department. The "
                       "Roundup administrator can add one.")
            ui.event_table(pd.DataFrame({"Title": unassigned["title"], "Source": unassigned["source"].map(C.SOURCES),
                                         "Type": unassigned["event_type"],
                                         "Tags": unassigned["tags"].apply("; ".join)}),
                           unassigned["event_id"], "health-unassigned", PAGE)

    with st.expander(f"Missing start or end times ({len(snap.missing_times)})"):
        if snap.missing_times.empty:
            st.caption("None.")
        else:
            st.caption("Skipped: these have no usable start or end time.")
            st.dataframe(snap.missing_times, hide_index=True)

    known = {r for rs in C.LOCATIONS.values() for r in rs} | set(C.ROOM_MAILBOXES.values())
    areas = snap.resources[(snap.resources["resource_type"] == "area") & ~snap.resources["name"].isin(known)]
    with st.expander(f"Rooms or places not on Roundup's list ({len(areas)})"):
        if areas.empty:
            st.caption("None.")
        else:
            st.caption("Seen in event locations but not on Roundup's list of rooms and places. They're treated as "
                       "shared areas (never double-booked).")
            st.dataframe(areas[["name"]].rename(columns={"name": "Name"}), hide_index=True)

    no_loc = ev[(ev["location"] == "") & ev["event_type"].isin(C.PROGRAM_EVENT_TYPES)]
    with st.expander(f"Programs without a location ({len(no_loc)})"):
        st.dataframe(pd.DataFrame({"Title": no_loc["title"], "Calendar": no_loc["calendar"]}), hide_index=True)

    _ski_sync(ctx)

    ui.section("Staff")
    staff = snap.staff
    st.caption("People come from calendar attendees. Their roles and departments are worked out from the calendars "
               "unless the Roundup administrator has set them.")
    st.dataframe(staff.groupby(["department", "role"]).size().rename("People").reset_index()
                 .rename(columns={"department": "Department", "role": "Role"}), hide_index=True)

    _rules_catalog(ctx)

    ui.section("Still to confirm")
    ski = ("- **Ski & Snowboard calendar** isn't connected to Roundup yet: instructors come from the ski sheet and "
           "bookings from Salesforce.\n") if not C.SKI_CALENDAR_SHARED else ""
    st.markdown(ui.keep_together(
        "- **Season boundaries** (max programs per block): Winter Nov 25 – Apr 15, Spring to May 31, Summer to "
        "Aug 31, Fall to Nov 24.\n"
        "- **Support ratios** used by Find a time: I = 6, II = 3, III = 1 participants per staff member.\n"
        "- **Park City Mountain Village** is mapped to McGrath Mountain Center, the home mountain.\n"
        "- **Park City Mountain:** a ski lesson the ski sheet marks as Park City Mountain counts as off site, at "
        "another resort, not at McGrath Mountain Center.\n"
        "- **Ski lesson location:** Salesforce lists ski lessons at the organization's name, so they are shown at "
        "McGrath Mountain Center.\n"
        "- **Cancelled offerings:** a Salesforce offering whose name starts with CXL is shown as cancelled.\n"
        "- **Ski lesson times:** mornings 9:00–11:30 AM, afternoons 12:30–3:00 PM.\n"
        f"{ski}"
        "- **HandsOn Connect** (volunteer shifts) isn't in Metabase: its shifts show once the volunteer team's export "
        "is loaded."))
    if _admin_words(ctx):
        _for_admin(ctx)
    barncat.draw("about_end")
    ui.board_clicks(PAGE)  # once: a person's day in the Assign pop-up (day_panel) opens Details
    ui.show_details(ctx, PAGE)


def _for_admin(ctx: ui.Context) -> None:
    """Where each thing on this page is set, in one collapsed box: setting names, files, folders and commands, and
    any messages from loading the data (a file added by hand that Roundup couldn't use, live Salesforce off)."""
    c = code_html
    config = c("roundup/config.py")

    def names(*each: str) -> str:
        # Side by side, with nothing after a long one that could be left on a line of its own once it wraps.
        return " ".join(c(n) for n in each)

    def on_off(flag) -> str:
        return "on" if flag else "off"

    def is_set(value) -> str:
        return "set" if str(value or "").strip() else "not set"

    # The ski switches: what each does and whether it is on, then its setting's name (words first, so a phone's
    # bullet sits beside them, not beside a long name broken over lines). ROUNDUP_MATCH_KEY is a secret kept where
    # Roundup runs: only whether it is set, never its value.
    switches = "".join(f"\n  - {words}: {state}{ui.NBSP}· {c(name)}" for words, state, name in (
        ("Matching each lesson to its booking", on_off(C.SKI_AUDIT_PARTICIPANTS), "ROUNDUP_SKI_AUDIT_PARTICIPANTS"),
        ("Each lesson's discipline, on the Audit only", on_off(C.SKI_AUDIT_DISCIPLINE),
         "ROUNDUP_SKI_AUDIT_DISCIPLINE"),
        ("The instructors' page with real data", on_off(C.SKI_INSTRUCTOR_VIEW_REAL), "ROUNDUP_SKI_INSTRUCTOR_VIEW"),
        ("The key that matches a lesson to its booking", is_set(os.environ.get("ROUNDUP_MATCH_KEY")),
         "ROUNDUP_MATCH_KEY"),
        ("The lesson coverage sheet's link", is_set(C.SHEET_LINKS.get("ski_coverage")), "ROUNDUP_SKI_COVERAGE_URL"),
        ("A link to one tab of the ski sheet", is_set(C.SKI_SHEET_TAB_URL), "ROUNDUP_SKI_SHEET_TAB_URL")))
    sample = (" (the sample data matches each lesson to its booking and shows disciplines either way)"
              if ctx.snap.mode == "sample" else "")

    lines = [
        f"**How Salesforce is read:** {c('docs/ARCHITECTURE.md')}",
        f"**Subject patterns** (unparsed events): {c('roundup/sources/outlook.py')}",
        f"**Departments** (unassigned events), in {config}: " + names(
            "CALENDAR_DEPARTMENTS", "CATEGORY_DEPARTMENTS", "SUBJECT_DEPARTMENT_KEYWORDS", "PORTAL_PROGRAM_DEPARTMENTS",
            "BUCKET_DEPARTMENTS"),
        f"**Rooms and places**, in {config}: {names('LOCATIONS', 'ROOM_MAILBOXES')}",
        f"**Vehicle seats by kind** (marked TO CONFIRM), in {config}: {names('VEHICLE_SEATS')}",
        f"**Staff roles and departments** set by hand, in the data folder: {c('staff_overrides.csv')}",
        "**The ski sheet:** the README has the command that imports it.",
        "**Ski check-offs, lesson coverage and Salesforce's ski bookings**, files in the data folder: "
        + names(C.SKI_CHECKOFFS_FILE, C.SKI_COVERAGE_FILE, C.SKI_BOOKINGS_FILE) + ", each imported with "
        + c("python -m roundup.import_schedule") + " and its kind: "
        + names("ski-checkoffs", "ski-coverage", "ski-bookings"),
        f"**Copies of the ski sheet and the ski bookings** that show what changed: {c('snapshots/')} in the data "
        f"folder, each kept {ui.plural(C.SNAPSHOT_KEEP_DAYS, 'day')}",
        f"**The check-offs each kind of ski lesson needs:** the {c('[[ski_checkoff]]')} tables in "
        f"{c('roundup/rules_catalog.toml')}",
        f"**Ski switches**, set where Roundup runs{sample}:{switches}",
        f"**Rules and their numbers:** {c('roundup/rules_catalog.toml')}",
        f"**Season boundaries, ski lesson times and support ratios** (marked TO CONFIRM), in {config}: "
        + names("SEASONS", "SKI_HALF_DAYS", "SUPPORT_RATIO"),
        f"**HandsOn Connect:** drop its export in {c('data/raw/manual/')}, with an entry for each file in "
        f"{c('MANUAL_SOURCES')}",
    ]
    if not C.SKI_CALENDAR_SHARED:
        lines.insert(-1, f"**Ski & Snowboard calendar:** {c('nac.skiboard@')} isn't shared with the account that runs "
                         f"{c('/refresh-data')} yet. Its settings, in {config}: "
                         + names("OUTLOOK_CALENDARS", "SKI_CALENDAR_SHARED"))
    # The barn cat easter eggs (roundup/barncat.py): on or off, then the setting's name, as the ski switches.
    lines.append(f"**Barn cat easter eggs:** {on_off(C.BARN_CAT_EGGS)}{ui.NBSP}· {c('ROUNDUP_BARN_CAT_EGGS')}, set "
                 f"to {c('0')} where Roundup runs to turn them off")
    if ctx.snap.mode == "real":
        lines.insert(0, f"**A new copy of the schedule:** run {c('/refresh-data')} in Claude Code. Real data stays in "
                        "its own folder, never in the code: git-ignored on a computer, a private file share on Azure.")
    with st.expander(ADMIN):
        st.markdown("\n".join(f"- {line}" for line in lines), unsafe_allow_html=True)
        if ctx.snap.messages:
            st.markdown("**Messages from loading the data:**\n"
                        + "\n".join(f"- {ui._md(msg)}" for msg in ctx.snap.messages))


def window_words(window) -> str:
    """The snapshot's window in plain dates, "Dec 14 to Jan 18" (never "2026-12-14 to 2027-01-18"); "unknown"
    without one. Either end that isn't a date is shown as it is."""
    first, last = (tuple(window) + ("", ""))[:2]
    if not first:
        return "unknown"

    def day(text) -> str:
        try:
            d = date.fromisoformat(str(text)[:10])
        except ValueError:
            return str(text)
        return f"{d:%b} {d.day}"
    return f"{day(first)} to {day(last)}" if last else day(first)


def filled_columns(table: pd.DataFrame) -> pd.DataFrame:
    """The table without a column that holds nothing in any row (the Unparsed events' Link, when no event has
    one): an empty column says nothing and takes the room the titles need."""
    def empty(col: pd.Series) -> bool:
        return bool(col.isna().all() or col.astype(str).str.strip().isin(["", "nan", "None"]).all())
    keep = [c for c in table.columns if not empty(table[c])]
    return table[keep] if keep else table


def source_line(s) -> str:
    """One source's line in "When each source was read". A copy Roundup couldn't read has its own look: the block
    icon and "Couldn't read: <source>", then the last good copy, if any (never only a colour or a word in grey)."""
    if s.ok:
        return ui.sources_html([s]).removeprefix("<ul class='rb-sources'>").removesuffix("</ul>")
    label = ui.keep_together(html.escape(f"Couldn't read: {s.label}")).replace("-", "-\u2060")
    if s.as_of:
        when = f"Using the last good copy, {ui.fmt_stamp(s.as_of)}"
    else:
        when = s.note or "No copy yet"
    return (f"<li class='rb-stale rb-unread'><span>{icons.icon('block')} {label}</span>"
            f"<span>{ui.keep_together(html.escape(when))}</span></li>")


def sources_html(times: list) -> str:
    """Each source's "as of" (ui.sources_html's list), a source Roundup couldn't read in its own look
    (source_line)."""
    return f"<ul class='rb-sources'>{''.join(source_line(s) for s in times)}</ul>"


def own_rules(ctx: ui.Context, rules_: dict) -> list[str]:
    """The rules this role answers for, listed first on About the data: Lodge & operations' (ui.LODGE_RULES), the
    volunteer team's (those whose exceptions it approves, volunteer_unfilled among them) and a program manager's
    for My programs (its own rules for every program or one of them). Empty for every other role, and for a program
    manager with no programs picked: they see one list."""
    role = ctx.view.role
    if role == "Lodge & operations":
        return [k for k in rules_ if k in ui.LODGE_RULES]
    if role == "Volunteer team":
        return [k for k, r in rules_.items() if r.exception_approver == "Volunteer team"]
    mine = set(getattr(ctx.view, "departments", None) or [])
    if role == "Program manager" and mine:
        out = []
        for k, r in rules_.items():
            covers = rulesettings.rule_departments(r)
            if r.exception_approver == "Program manager" and (covers is None or covers & mine):
                out.append(k)
        return out
    return []


def _rules_table(rules_: list) -> pd.DataFrame:
    sev = {"conflict": "⚠︎ Conflict", "check": "ⓘ To check"}
    return pd.DataFrame([{
        # The rule's name first and a ski rule's label after it ("Booked in Salesforce, not on the ski sheet ·
        # AUD-01"), as Conflicts' Rules tab and the Audit's chips put them.
        "Rule": f"{r.name} · {r.label}" if r.label else r.name, "What it checks": r.description,
        "Kind": sev.get(r.severity, r.severity),
        "Programs": ui.program_words(r.programs) or "All",
        "Numbers": ", ".join(f"{k.replace('_', ' ')} {ui.program_words(v) if k == 'codes' else _fmt(v)}"
                             for k, v in r.settings.items()),
        "Source": _source_words(r.source), "Exception approved by": r.exception_approver or "—",
        "Status": ("✔︎ " if r.status == "confirmed" else "⚠︎ ") + _status_words(r.status)} for r in rules_])


def _draw_rules(rules_: list, key: str) -> None:
    st.dataframe(_rules_table(rules_), hide_index=True, width="stretch", key=key,
                 column_config={"What it checks": st.column_config.TextColumn(width="large"),
                                "Source": st.column_config.TextColumn(width="medium")})


def _rules_catalog(ctx: ui.Context) -> None:
    """Every rule Roundup checks, where it comes from and who may approve an exception (rules_catalog.toml). A role
    with rules of its own (own_rules) sees them first and the rest folded under "Other rules (N)"."""
    ui.section("Rules Roundup checks")
    rules_ = catalog.rules()
    st.caption(f"{ui.plural(len(rules_), 'rule')}: each one's source, whether it is "
               "a conflict or something to check, and the role that may approve an exception on Conflicts. "
               "“To confirm” means NAC hasn't signed off on the numbers yet.")
    own = own_rules(ctx, rules_)
    if not own:
        _draw_rules(list(rules_.values()), "health_rules")
    else:
        ui.subsection("Your rules" if ctx.view.role != "Program manager" else "Rules for My programs")
        _draw_rules([rules_[k] for k in own], "health_rules")
        rest = [r for k, r in rules_.items() if k not in own]
        if rest:
            with st.expander(f"Other rules ({len(rest)})"):
                _draw_rules(rest, "health_rules_other")
    allowed = catalog.allowed()
    pools = catalog.pools()
    pilots = catalog.pilots()
    if allowed:
        ui.subsection("Allowed overlaps")
        st.markdown("\n".join(f"- **{ui._md(a.description)}** Shown as an approved exception, never a conflict "
                               f"(approved by {a.approver}; {_status_words(a.status).lower()})." for a in allowed))
    if pools:
        ui.subsection("Shared equipment")
        st.markdown("\n".join(f"- **{ui._md(p.name)}**: {p.count}, shared by {ui.program_words(p.programs)} "
                               f"({_status_words(p.status).lower()})." for p in pools))
    if pilots:
        ui.subsection("Pilot programs")
        st.markdown("\n".join(f"- **{ui._md(p.department)}**: {ui._md(p.goal)}"
                               + (f" Checks off while piloting: {', '.join(p.checks_off)}." if p.checks_off
                                  else " Every check is on.") for p in pilots))


def _status_words(status: str) -> str:
    """A catalog status in words: "Confirmed", else "To confirm" (as Conflicts says it). The catalog's own marker,
    TO CONFIRM, never shows."""
    return "Confirmed" if status == "confirmed" else "To confirm"


def _source_words(source: str) -> str:
    """A rule's source, with the catalog's marker in words: "NAC staffing rules (which document: not confirmed
    yet)"."""
    return re.sub(r"TO CONFIRM", "not confirmed yet", source, flags=re.IGNORECASE)


def _fmt(v) -> str:
    if isinstance(v, dict):  # "Summer 6, Winter 4", never a Python dict
        return ", ".join(f"{k} {_fmt(x)}" for k, x in v.items())
    if isinstance(v, (list, tuple)):
        return "–".join(str(x) for x in v) if len(v) == 2 and all(isinstance(x, (int, float)) for x in v) \
            else ", ".join(str(x) for x in v)
    return str(v)
