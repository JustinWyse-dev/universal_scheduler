"""Prepare files: import files a person checks and uploads (Roundup never sends anything itself).

Each file goes the same four steps, numbered on screen: choose what goes in, preview it, check it
(sources not too old, no conflicts in its rows, every row fits the template), then make it. Making it
checks everything again first, then gives the CSV and its manifest (and, in real mode, saves both in
`data/raw/exports/`). The screen says to delete each file after upload and never to email it.
"""
from __future__ import annotations

import html
import json
from datetime import date, datetime, time, timedelta
from typing import Callable

import pandas as pd
import streamlit as st

from .. import config as C
from .. import data
from .. import help as page_help
from .. import icons, rules, ui
from ..exports import change_requests as crq
from ..exports import common, gomeddo, hoc
from ..salesforce import settings as sf_settings
from ..store import NotAllowed
from . import assign

PAGE = "prepare"
TABS = ["Volunteer occurrences", "GoMeddo schedule", "Change requests", "Files made"]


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
    """Now, for the age check only. Sample data has an invented clock: it's as fresh as its newest
    source, unless "pretend a day has passed" is on (to show what a refusal looks like). The file
    itself is always stamped with the real time."""
    if ctx.snap.mode == "real":
        return data.mountain_now()
    times = [pd.Timestamp(t) for t in sources.values() if t]
    times = [t.tz_convert(C.TIMEZONE).tz_localize(None) if t.tzinfo else t for t in times]
    base = max(times).to_pydatetime() if times else data.mountain_now()
    return base + timedelta(hours=C.EXPORT_MAX_AGE_HOURS + 2 if st.session_state.get("prep_pretend") else 0.5)


def _steps(n: int) -> None:
    names = ["Choose", "Preview", "Check", "Make the file"]
    parts = [f"<strong>{i}. {w}</strong>" if i == n else f"{i}. {w}" for i, w in enumerate(names, start=1)]
    st.markdown(f"<div class='rb-muted' role='list' aria-label='Steps'>{' → '.join(parts)}</div>",
                unsafe_allow_html=True)


def _sources_html(sources: dict[str, str], now: datetime) -> str:
    items = []
    for label, when in sources.items():
        age = common.age_hours(when, now)
        old = age is None or age > C.EXPORT_MAX_AGE_HOURS
        stamp = ui.fmt_stamp(when) if when else "never"
        items.append(f"<li>{'⚠︎ ' if old else '✔︎ '}{html.escape(label)}: as of {html.escape(stamp)}</li>")
    return f"<ul class='rb-srcs'>{''.join(items)}</ul>"


def review(ctx: ui.Context, key: str, make: Callable[[datetime], common.Built], allowed: bool,
           who_cant: str) -> None:
    """Preview, check and make one file. `make(now)` builds it with every check run as of `now`."""
    first = make(None)
    now = check_clock(ctx, first.sources)
    built = make(now)
    ui.subsection("2. Preview")
    if built.draft:
        st.markdown("<div class='rb-attn rb-attn-check'><strong>Pilot: draft only.</strong> HandsOn Connect takes "
                    "imported occurrences only on date-and-time opportunities, and NAC's are recurring. Review this "
                    "file with the volunteer team and the Salesforce admin; don't upload it until they confirm how the "
                    "two fit. Sign-ups are never imported: volunteers sign themselves up.</div>",
                    unsafe_allow_html=True)
    if built.rows.empty:
        st.caption("Nothing to preview yet.")
    else:
        st.dataframe(built.rows.head(300), hide_index=True, key=f"{key}-preview")
        st.caption(f"{ui.plural(len(built.rows), 'row')}. " + " ".join(built.notes))
    ui.subsection("3. Check")
    st.markdown(_sources_html(built.sources, now), unsafe_allow_html=True)
    if built.stops:
        items = "".join(f"<li>{'Row ' + str(p.row) + ': ' if p.row else ''}{html.escape(p.message)}</li>"
                        for p in built.stops[:40])
        more = f"<li>…and {len(built.stops) - 40} more</li>" if len(built.stops) > 40 else ""
        st.markdown(f"<div class='rb-attn'><strong>{icons.icon('block')} Can't make this file yet</strong> "
                    f"({ui.plural(len(built.stops), 'problem')})<ul>{items}{more}</ul></div>", unsafe_allow_html=True)
    else:
        st.markdown("<div class='rb-ok'>✔︎ Every source is recent enough, no row has a conflict, and every row fits "
                    "the template.</div>", unsafe_allow_html=True)
    for p in built.warnings:
        st.markdown(f"<div class='rb-attn rb-attn-check'>ⓘ {'Row ' + str(p.row) + ': ' if p.row else ''}"
                    f"{html.escape(p.message)}</div>", unsafe_allow_html=True)
    ui.subsection("4. Make the file")
    if not allowed:
        st.caption(who_cant)
        return
    made_key = f"_rb_made_{key}"
    if st.button("Check again and make the file", key=f"{key}-make", type="primary", disabled=not built.ok,
                 icon=":material/fact_check:",
                 help="Runs every check again with the latest data, then makes the CSV and its manifest."):
        again = make(check_clock(ctx, built.sources))  # right before download, as the brief asks
        if not again.ok:
            st.session_state.pop(made_key, None)
            st.error("Something changed since the preview, and the file can't be made now. See the check above.")
        else:
            meta = common.manifest(again, ctx.view.role, data.mountain_now(), ctx.snap.mode)
            if ctx.snap.mode == "real":
                common.save(again, meta)
            ctx.store.add("export_batches", ctx.view.role, f"Made {meta['file']} ({meta['rows']} rows)",
                          kind=again.kind, built_at=meta["built_at"], built_by_role=ctx.view.role, rows=meta["rows"],
                          sha256=meta["sha256"], expires_at=meta["expires_at"], file=meta["file"],
                          sources=json.dumps(again.sources))
            st.session_state[made_key] = {"csv": again.csv_bytes(), "meta": meta}
    made = st.session_state.get(made_key)
    if made:
        meta = made["meta"]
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
               "never named.")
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
                          hoc.opportunities(ctx.snap.mode))
        if now is not None:
            built.problems = common.stale_problems(sources, now) + built.problems
        return built

    if cols is None:
        st.info("No HandsOn Connect import template yet. Ask the volunteer team for theirs and save it as "
                "data_private/salesforce/hoc_import_template.csv (it stays on this computer).")
    review(ctx, "hoc", make, ctx.can("exports"),
           f"Viewing as {ctx.view.role}: the volunteer team and program managers make this file.")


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
        rid = c1.selectbox("Resource", list(labels), format_func=labels.get, key="gm_res")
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
        blocks = gomeddo.season(rid, names[rid], title, program, [gomeddo.WEEKDAYS.index(w) for w in wds or []],
                                t1, t2, first, last, blackout, int(cap))
    else:
        c1, c2 = st.columns([2, 1])
        rids = c1.multiselect("Resources", list(labels), format_func=labels.get, key="gm_cres",
                              default=list(res.loc[res["type"].isin(C.GOMEDDO_EQ_RESOURCE_TYPES), "id"])[:3])
        week = c2.date_input("Copy the week of", value=day - timedelta(days=day.weekday()), key="gm_week",
                             format="MM/DD/YYYY")
        c1, c2 = st.columns(2)
        first = c1.date_input("Into the weeks from", value=week + timedelta(days=7), key="gm_cfirst", format="MM/DD/YYYY")
        last = c2.date_input("Until", value=first + timedelta(days=27), min_value=first, key="gm_clast",
                             format="MM/DD/YYYY")
        blackout = _blackout(first, last, "gm_cblack")
        blocks = gomeddo.clone_week(existing, names, rids, week, first, last, blackout, "Equestrian")
        st.caption("Each booking that week becomes an open block on the same weekday and time; riders' initials are "
                   "left out.")
    fmt = C.GOMEDDO_IMPORT_FORMAT

    def make(now):
        sources = {"GoMeddo reservations": as_of(ctx, "gomeddo_reservations"),
                   "GoMeddo resources": as_of(ctx, "gomeddo_resources")}
        built = gomeddo.build(blocks, fmt, res, existing, sources)
        if now is not None:
            built.problems = common.stale_problems(sources, now) + built.problems
        return built

    review(ctx, f"gm-{how}", make, ctx.can("export_gomeddo"),
           f"Viewing as {ctx.view.role}: program managers make GoMeddo files.")


def _blackout(first: date, last: date, key: str) -> set[date]:
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    picked = st.multiselect("Blackout days (no blocks)", days, key=key, format_func=lambda d: f"{d:%a %b} {d.day}",
                            help="Holidays, closures, horse rest weeks: nothing is made on these days.")
    return set(picked)


# ---------------------------------------------------------------------------
# Tab: Change requests
# ---------------------------------------------------------------------------
def _ask_form(ctx: ui.Context, day: date) -> None:
    asked = st.query_params.get("cr")
    events = ui.in_range(ctx.snap.events, day, day + timedelta(days=13))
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
    assign.note(f"Added: {kind.lower()} on {assign.full_stop(ev['title'])} It shows as “Requested” in the booking's "
                "details.", "cr-add")


def _withdraw_request(ctx: ui.Context, row_id: int, kind: str, what: str, where: str) -> None:
    """Withdraw (a callback): said where its row was."""
    try:
        ctx.store.update("change_requests", row_id, ctx.view.role, f"Withdrew the {kind.lower()} on {what}",
                         action="withdrawn", status="Withdrawn")
    except NotAllowed as e:
        assign.note(str(e), where, ok=False)
        return
    assign.note(f"Withdrawn: {kind.lower()} on {assign.full_stop(what)}", where)


def _initials(name: str) -> str:
    return "".join(f"{p[0].upper()}." for p in str(name).split() if p[:1].isalpha())


def _requests_table(ctx: ui.Context) -> pd.DataFrame:
    reqs = ctx.store.rows("change_requests")
    if reqs.empty:
        return reqs
    by_sid = dict(zip(ctx.snap.events["source_id"], ctx.snap.events["title"]))
    return reqs.assign(What=reqs["target_record_id"].map(lambda r: by_sid.get(r, r)))


def _requests_tab(ctx: ui.Context, day: date) -> None:
    reqs = _requests_table(ctx)
    open_ = reqs[reqs["status"].isin(crq.OPEN)] if not reqs.empty else reqs
    ui.subsection("Waiting to go")
    if open_.empty:
        assign.show_rest("cr-w", 0)  # the last one, just withdrawn
        st.caption("No change requests waiting.")
    else:
        for n, r in enumerate(open_.to_dict("records")):
            assign.show_done(f"cr-w-{n}")  # one just withdrawn: said where its row was
            c1, c2 = st.columns([6, 1.3], vertical_alignment="center")
            c1.markdown(f"<div class='rb-attn rb-attn-check'>{ui.status_badge('request')} <strong>"
                        f"{html.escape(r['type'])}</strong> on {html.escape(r['What'])} · "
                        f"{html.escape(crq.FIELD_WORDS.get(r['field'], r['field'] or ''))} "
                        f"{html.escape(r['current_value'] or '–')} → "
                        f"{html.escape(r['proposed_value'] or '')} · {html.escape(r['reason'] or '')}"
                        f"<span class='rb-fix'>Asked by {html.escape(r['requested_by_role'] or '')}</span></div>",
                        unsafe_allow_html=True)
            if ctx.can("change_requests"):
                with c2:
                    ui.action_button("undo", "Withdraw", ui.wkey("cr-w", r["id"], n),
                                     f"Withdraw: {r['type']} on {r['What']}", on_click=_withdraw_request,
                                     args=(ctx, int(r["id"]), r["type"], r["What"], f"cr-w-{n}"))
        assign.show_rest("cr-w", len(open_))
    if ctx.can("change_requests"):
        with st.expander("1. Ask Salesforce for a change", icon=":material/edit_note:",
                         expanded=bool(st.query_params.get("cr"))):
            _ask_form(ctx, day)
    else:
        _steps(1)

    def make(now):
        sources = {"Salesforce offerings": as_of(ctx, "offerings") or ctx.snap.refreshed_at}
        built = crq.build(ctx.store.rows("change_requests"), sources)
        if now is not None:
            built.problems = common.stale_problems(sources, now) + built.problems
        return built

    review(ctx, "cr", make, ctx.can("change_requests"),
           f"Viewing as {ctx.view.role}: program managers send change requests.")
    st.caption("Roundup never applies a change: the Salesforce admin does, from this file. The staging object "
               "Roundup_Change_Request__c is a proposal for the Salesforce admin to own.")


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


def render(ctx: ui.Context) -> None:
    assign.show_done()
    day = ui.current_day(ctx)
    page_help.title(PAGE, "Prepare files")
    st.caption("Import files a person checks and uploads: Roundup never sends anything to another system. Each "
               "one is previewed, checked (sources not too old, no conflicts, every row fits the template), then "
               "made as a CSV with a manifest. IDs and initials only. Delete each file after you upload it, and never "
               "email it.")
    if not any(ctx.can(r) for r in ("exports", "export_gomeddo", "change_requests")):
        st.markdown(f"<div class='rb-attn rb-attn-check'>You're viewing as <strong>{html.escape(ctx.view.role)}"
                    "</strong>: you can look, but program managers and the volunteer team make these files."
                    "</div>", unsafe_allow_html=True)
    if ctx.snap.mode == "sample":
        st.toggle("Pretend a day has passed (to see a file refused for old data)", key="prep_pretend",
                  help=f"Files are refused when a source is more than {C.EXPORT_MAX_AGE_HOURS} hours old.")
    default = TABS[2] if st.query_params.get("cr") else TABS[0]
    tabs = st.tabs(TABS, default=default, key="prep_tabs")
    with tabs[0]:
        _hoc_tab(ctx, day)
    with tabs[1]:
        _gomeddo_tab(ctx, day)
    with tabs[2]:
        _requests_tab(ctx, day)
    with tabs[3]:
        _made_tab(ctx)
    ui.show_details(ctx, PAGE)
