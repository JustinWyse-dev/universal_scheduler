"""Conflicts: every rule hit with its evidence, pending holds/requests and a meeting agenda."""
from __future__ import annotations

import html
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

from .. import catalog
from .. import config as C
from .. import reconcile, rules, ui
from . import assign

PAGE = "conflicts"


def _evidence(event_ids, ctx: ui.Context, key: str) -> None:
    for eid in event_ids:
        ev = ctx.event(eid)
        if ev is None:
            continue
        c1, c2 = st.columns([5, 1.4])
        c1.markdown(ui.event_line(ev, ctx) + f"<div class='rb-muted' style='font-size:.82rem'>"
                    f"{html.escape(ui.source_label(ev))}</div>", unsafe_allow_html=True)
        with c2.container(horizontal=True, gap="small"):
            where = "Outlook" if ev["source"] == "outlook" else "Salesforce"
            st.button("Details", key=ui.wkey("det", key, eid), on_click=ui.open_details, args=([eid], PAGE),
                      icon=":material/open_in_new:", help=f"Everything about “{ev['title']}”, and who needs to know")
            ui.name_button(ui.wkey("det", key, eid), f"Details: {ev['title']}")
            if ev["web_link"]:
                st.link_button(f"Open in {where}", ev["web_link"], key=ui.wkey("src", key, eid),
                               help=f"Open “{ev['title']}” in {where}")
                ui.name_button(ui.wkey("src", key, eid), f"Open {ev['title']} in {where}")


def _when(v: dict) -> str:
    """"Wed Dec 9", or "Week of Mon Dec 7" for the rules that judge a whole week."""
    day = f"{v['date']:%a %b} {v['date'].day}"
    return f"Week of {day}" if v.get("rule_id") in rules.WEEKLY_RULES else day


def _approval_id(ctx: ui.Context, key: str) -> int | None:
    ok = ctx.plans.overrides if ctx.plans is not None else pd.DataFrame()
    if ok.empty:
        return None
    hit = ok[(ok["violation_key"] == key) & (ok["status"] == "active")]
    return int(hit.iloc[0]["id"]) if not hit.empty else None


def _approve(ctx: ui.Context, v: dict) -> None:
    ctx.store.add("overrides", ctx.view.role, f"Approved an exception: {v['rule']} ({_when(v)})",
                  violation_key=v["key"], rule_id=v["rule_id"], details=v["message"][:300],
                  approved_by_role=ctx.view.role, status="active")
    assign.done(f"Approved as an exception: {v['rule']}. It stays listed under Approved.")


def _withdraw(ctx: ui.Context, rid: int, v: dict) -> None:
    ctx.store.update("overrides", rid, ctx.view.role, f"Withdrew the exception: {v['rule']} ({_when(v)})",
                     action="withdrawn", status="withdrawn")
    assign.done(f"Withdrawn: {v['rule']} counts as a conflict again.")


def _approval_controls(v: dict, ctx: ui.Context) -> None:
    """Who may approve an exception to this rule (the rules catalog says), and the button for that role."""
    r = catalog.rule(v["rule_id"])
    approver = r.exception_approver if r else ""
    if v["severity"] == "approved":
        rid = _approval_id(ctx, v["key"])
        if rid is not None and ctx.can("overrides"):
            k = ui.wkey("unapprove", v["key"])
            if st.button("Withdraw the approval", key=k, icon=":material/undo:", type="tertiary"):
                _withdraw(ctx, rid, v)
            ui.name_button(k, f"Withdraw the approval: {v['rule']}, {_when(v)}")
        return
    if v["severity"] != "conflict" or not approver:
        return
    if ctx.can("overrides") and approver == ctx.view.role:
        k = ui.wkey("approve", v["key"])
        if st.button("Approve as an exception", key=k, icon=":material/verified:",
                     help="It stays listed, marked Approved, and stops counting as a conflict. The change log keeps "
                          "who approved it. Nothing changes in Outlook or Salesforce."):
            _approve(ctx, v)
        ui.name_button(k, f"Approve as an exception: {v['rule']}, {_when(v)}")
    else:
        st.caption(f"An exception to this rule is approved by: {approver}.")


def _hit(v: dict, ctx: ui.Context, dismissed: bool) -> None:
    cls = {"conflict": "rb-alert", "approved": "rb-ok"}.get(v["severity"], "rb-check")
    tag = {"conflict": "⚠︎ Conflict", "approved": f"✔︎ Approved exception ({v.get('approved_by') or 'allowed'})"}.get(
        v["severity"], "ⓘ Check")
    if v["request_only"]:
        tag = "? Needs a request"
    draft = bool(ctx.draft_ids & set(v["event_ids"]))
    with st.container(border=True):
        st.markdown(f"<div class='{cls}'><strong>{tag} · {html.escape(v['rule'])}</strong> "
                    f"<span class='rb-muted'>· {_when(v)}</span>"
                    + (f" {ui.status_badge('draft')}<span class='rb-muted'> a Roundup draft is involved</span>"
                       if draft else "")
                    + f"<br>{html.escape(v['message'])}</div>", unsafe_allow_html=True)
        if draft and ui.PAGES.get("assign") is not None:
            st.page_link(ui.PAGES["assign"], label="Review the draft on Assignments", icon=":material/edit_note:")
        if v["recommendation"]:
            st.markdown(f"**Suggested fix:** {ui._md(v['recommendation'])}")
        r = catalog.rule(v["rule_id"])
        if r is not None:
            st.markdown(f"<div class='rb-muted' style='font-size:.82rem'>Rule from: {html.escape(r.source)}"
                        + (" · numbers TO CONFIRM" if r.status != "confirmed" else "") + "</div>",
                        unsafe_allow_html=True)
        if v["event_ids"]:
            _evidence(v["event_ids"], ctx, key=v["key"])
        _approval_controls(v, ctx)
        if dismissed:
            st.button("Restore", key=ui.wkey("restore", v["key"]), on_click=ui.restore, args=(v["key"],))
        else:
            st.button("Dismiss for this session", key=ui.wkey("dismiss", v["key"]), on_click=ui.dismiss, args=(v["key"],),
                      help="Hide a false positive until you close the browser tab. Nothing is changed in the source.")


def _pending(ctx: ui.Context, first, last, estimates: bool = False) -> pd.DataFrame:
    """Holds, requests and drafts (and, if asked, Salesforce group estimates) in the range."""
    ev = ui.in_range(ctx.events, first, last)
    wanted = [s for s in C.PENDING_STATUSES if estimates or s != "estimate"]
    return ev[ev["status"].isin(wanted)].sort_values("start")


def agenda_markdown(ctx: ui.Context, hits: pd.DataFrame, pending: pd.DataFrame, attention: pd.DataFrame,
                    first, last, include_checks: bool) -> str:
    lines = [f"# Scheduling meeting agenda: {first:%b} {first.day} – {last:%b} {last.day}, {last:%Y}", "",
             f"Generated {datetime.now():%b %d, %Y %I:%M %p} from {C.APP_NAME} "
             f"(data as of {ui.fmt_stamp(ctx.snap.refreshed_at)}; view: {ctx.view.label}).", ""]
    conflicts = hits[hits["severity"] == "conflict"]
    lines += [f"## 1. Conflicts to resolve ({len(conflicts)})", ""]
    for v in conflicts.to_dict("records"):
        lines.append(f"- **{_when(v)} · {v['rule']}:** {v['message']}"
                     + (f" *Suggested:* {v['recommendation']}" if v["recommendation"] else ""))
    if conflicts.empty:
        lines.append("- None.")
    lines += ["", f"## 2. Holds, requests and drafts awaiting a decision ({len(pending)})", ""]
    for e in pending.to_dict("records"):
        lines.append(f"- {ui.when_text(pd.Series(e))} · **{C.STATUSES[e['status']]['label']}** · {e['title']} "
                     f"({e['department']})")
    if pending.empty:
        lines.append("- None.")
    lines += ["", f"## 3. Needs attention ({len(attention)})", ""]
    for a in attention.to_dict("records"):
        lines.append(f"- {a['date']:%a %b} {a['date'].day} · {a['title']}: {a['reason']}")
    if attention.empty:
        lines.append("- None.")
    if include_checks:
        checks = hits[hits["severity"] == "check"]
        lines += ["", f"## 4. Checks (worth a look, {len(checks)})", ""]
        lines += [f"- {_when(v)} · {v['rule']}: {v['message']}" for v in checks.to_dict("records")]
    lines += ["", "---", f"{C.ORG_NAME} · {C.FOOTER_LINE}"]
    return "\n".join(lines)


def _reconcile(ctx: ui.Context, found: pd.DataFrame) -> None:
    """Recreation's classes in Salesforce against the Adventure Schedule, both ways."""
    st.caption("Recreation sells classes in Salesforce and staffs them on the Adventure Schedule. Each class "
               "should be in both, at the same time. Ski lessons are matched on the Ski & Snowboard schedule, "
               "by half day. Day groups and individual lessons are booked other ways and aren't expected in "
               "Salesforce.")
    if found.empty:
        st.markdown("<div class='rb-ok'>✔︎ Every Recreation class in Salesforce is on the Adventure Schedule, and "
                    "every session on the calendar is in Salesforce, in this range.</div>", unsafe_allow_html=True)
        return
    s = reconcile.summary(found)
    pills = [f'<span class="rb-stat rb-stat-alert"><b>{s["sf_only_booked"]}</b> with sign-ups and no staff planned</span>'
             if s["sf_only_booked"] else "",
             f'<span class="rb-stat"><b>{s["sf_only"]}</b> in Salesforce only</span>',
             f'<span class="rb-stat"><b>{s["cal_only"]}</b> on the calendar only</span>']
    st.markdown(f'<div class="rb-stats">{"".join(pills)}</div>', unsafe_allow_html=True)
    for i, r in enumerate(found.to_dict("records")):
        urgent = r["kind"] == reconcile.SF_ONLY and r["booked"]
        icon, cls = ("⚠︎", "rb-attn") if urgent else ("ⓘ", "rb-attn rb-attn-check")
        when = f"{r['start']:%a %b} {r['start'].day}, {rules.fmt_time(r['start'])}"
        c1, c2 = st.columns([6, 1.3], vertical_alignment="center", gap="small")
        c1.markdown(f"<div class='{cls}'><span class='rb-kind'>{icon} {html.escape(r['kind'])}:</span> "
                    f"{html.escape(r['title'])} · {html.escape(when)}. {html.escape(r['message'])}"
                    f"<span class='rb-fix'>Suggested fix: {html.escape(r['fix'])}</span></div>", unsafe_allow_html=True)
        key = ui.wkey("sfcal", r["event_id"], i)
        c2.button("Details", key=key, type="tertiary", icon=":material/open_in_new:",
                  on_click=ui.open_details, args=([r["event_id"]], PAGE, r["title"]))
        ui.name_button(key, f"Details: {r['title']}")


def render(ctx: ui.Context) -> None:
    st.title("Conflicts", anchor=False)
    st.caption("Rule breaks to fix and softer checks, each with a suggested fix. Dismissing only hides an item in "
               "this browser tab: nothing changes in Outlook or Salesforce.")
    c = st.columns([2, 2, 2])
    with c[0]:
        first, last = ui.date_range_input("Dates", ctx, default_days=28, key="conf_dates")
    show = c[1].segmented_control("Show", ["Conflicts", "Checks", "Approved"], selection_mode="multi",
                                  default=["Conflicts"], key="conf_show",
                                  help="Checks are softer: unconfirmed times, tight turnarounds, custom group times. "
                                       "Approved: exceptions a role approved, or ones the rules catalog allows "
                                       "(still listed, never counted as conflicts).") or ["Conflicts"]
    all_v = ctx.scoped_violations
    rule_names = sorted(set(all_v["rule"])) if not all_v.empty else []
    picked = c[2].multiselect("Rules", rule_names, key="conf_rules")
    show_dismissed = st.toggle(f"Show items I dismissed ({len(ui.dismissed())})", key="conf_dismissed",
                               help="Dismissed items stay hidden in this browser tab until you show them again")

    v = all_v.copy()
    if not v.empty:
        # A weekly rule's hit is dated on its Monday: keep it while any day of that week is in the range,
        # so this week's hours and days off still show when the range starts mid-week.
        weekly = v["rule_id"].isin(rules.WEEKLY_RULES)
        reach = v["date"].where(~weekly, v["date"].apply(lambda d: d + timedelta(days=6)))
        v = v[(reach >= first) & (v["date"] <= last)]
        wanted = {"Conflicts": "conflict", "Checks": "check", "Approved": "approved"}
        v = v[v["severity"].isin([wanted[s] for s in show])]
        if picked:
            v = v[v["rule"].isin(picked)]
    gone = ui.dismissed()
    live = v[~v["key"].isin(gone)] if not v.empty else v
    hidden = v[v["key"].isin(gone)] if not v.empty else v
    with_estimates = st.session_state.get("conf_estimates", False)
    pending = _pending(ctx, first, last, with_estimates)
    attention = ctx.attention[(ctx.attention["date"] >= first) & (ctx.attention["date"] <= last)]
    attention = attention[attention["event_id"].isin(ctx.events["event_id"])]

    in_range = all_v.copy()
    if not in_range.empty:
        in_range = in_range[(in_range["date"] >= first) & (in_range["date"] <= last)]
        in_range = in_range[~in_range["key"].isin(gone)]

    def n(sev: str) -> int:
        return int((in_range["severity"] == sev).sum()) if not in_range.empty else 0
    m = st.columns(4)
    m[0].metric("Conflicts", n("conflict"))
    m[1].metric("Checks", n("check"))
    m[2].metric("Approved exceptions", n("approved"), help="Still listed under Show → Approved; not counted as "
                                                           "conflicts anywhere.")
    m[3].metric("Pending holds & requests", len(pending))

    found = reconcile.build(ctx.snap.events, (first, last))
    if not found.empty and ctx.view.role != "Leadership":
        found = found[found["event_id"].isin(ctx.events["event_id"])]
    sf_tab = f"Salesforce vs calendar ({len(found)})" if len(found) else "Salesforce vs calendar"
    tabs = st.tabs(["Conflicts & checks", "Pending holds & requests", "Needs attention", sf_tab, "Meeting agenda"])
    with tabs[0]:
        assign.show_done()
        if live.empty:
            st.success("✔︎ Nothing to resolve in this range and view.")
        by_rule = live.groupby("rule").size().sort_values(ascending=False) if not live.empty else pd.Series(dtype=int)
        if not by_rule.empty:
            st.caption(" · ".join(f"{r}: {n}" for r, n in by_rule.items()))
        for v_ in live.head(200).to_dict("records"):
            _hit(v_, ctx, dismissed=False)
        if len(live) > 200:
            st.caption(f"Showing 200 of {len(live)}. Narrow the dates or rules.")
        if show_dismissed and not hidden.empty:
            ui.section("Dismissed this session")
            for v_ in hidden.to_dict("records"):
                _hit(v_, ctx, dismissed=True)
    with tabs[1]:
        st.toggle("Include Salesforce group estimates", key="conf_estimates",
                  help="Future group opportunities from Salesforce (estimated from group size × days), not bookings.")
        if pending.empty:
            st.info("No holds, requests or drafts in this range.")
        else:
            st.caption("Booking priority: 1 sessions · 2 camps, community, overnight and adventure groups · "
                       "3 day groups · 4 individual lessons.")
            table = pd.DataFrame({
                "Status": pending["status"].map(ui.status_text),
                "When": pending.apply(ui.when_text, axis=1),
                "Title": pending["title"], "Department": pending["department"],
                "Priority": pending.apply(lambda e: rules.booking_priority(e) or "", axis=1).astype(str),
                "Source": pending.apply(ui.source_label, axis=1), "Link": pending["web_link"],
            })
            state = st.dataframe(table, hide_index=True, on_select="rerun", selection_mode="single-row",
                                 key=f"pending-{ui.nonce('pending')}", column_config={
                                     "Link": st.column_config.LinkColumn("Link", display_text="Open")})
            st.caption("Tick a row to open it.")
            picked = state.selection.rows if state and state.selection else []
            if picked:
                ui.open_details([pending.iloc[picked[0]]["event_id"]], PAGE)
                ui.bump("pending")
                st.rerun()
            ui.downloads(pending, ctx, "pending", key="pending")
    with tabs[2]:
        if attention.empty:
            st.info("Nothing is flagged as not staffed, overbooked or missing from the ski sheet in this range.")
        else:
            for a in attention.to_dict("records"):
                ev = ctx.event(a["event_id"])
                with st.expander(f"ⓘ {a['date']:%a %b} {a['date'].day} · {a['title']}: {a['reason']}"):
                    if ev is not None:
                        ui.event_detail(ev, ctx, key="attn")
    with tabs[3]:
        _reconcile(ctx, found)
    with tabs[4]:
        include_checks = st.checkbox("Include checks in the agenda", key="agenda_checks")
        md = agenda_markdown(ctx, live, pending, attention, first, last, include_checks)
        st.download_button("Download agenda (.md)", md.encode("utf-8"),
                           file_name=f"scheduling-agenda-{first:%Y%m%d}.md", mime="text/markdown",
                           key="agenda_dl", on_click="ignore")
        with st.container(border=True):
            # On the page the agenda sits under the page's own title, so its headings move down a level.
            shown = "\n".join(("#" + line) if line.startswith("#") else line for line in md.splitlines())
            st.markdown(shown.replace("$", "\\$"))
    ui.show_details(ctx, PAGE)
