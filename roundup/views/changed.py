"""Changed since you looked: a rail part for Home listing Roundup's own changes to a Home's bookings since this
browser last opened Home (roundup/seen.py keeps that time, only a minute, in the browser's rb_seen cookie).

The changes are the audit log's lines about bookings, every role's (roundup/changes.py: everyone, then lines, one
line per click), newest first, each in the log's own words with its bookings named as Home names them ("Archery ·
Morning Group", never "AR - Morning Group": changes.named_summary; a volunteer is "A volunteer", never named, and no
reason is ever kept) and each opening its booking in Details, whose History in Roundup lists them too. Never an Undo here:
that is Your changes' (views/changes_view.py). Check-ins at the front desk are no change (store.QUIET_TABLES). When
Roundup read the schedules again after then, one line says so. Nothing here writes to Roundup's store: seen.mark
saves the time in the browser, last.

It imports nothing from home.py, which calls it: the volunteer team's Home (home._changed) and the rail of a program
manager's and Leadership's Home (manager_home._changed).
Tests: tests/test_changed_since.py.
"""
from __future__ import annotations

import html
from datetime import date, timedelta

import pandas as pd
import streamlit as st

from .. import changes as log_lines
from .. import config as C
from .. import data, icons, people, rules, seen
from .. import ui
from . import assign, changes_view

LIMIT = 5  # the newest changes listed; the rest are "and N more" (styles: ui.py, ".rb-chg")


def local(at) -> pd.Timestamp | None:
    """A time on Utah's clock with no zone, as `since` and now are (the schedules' "as of" says its zone:
    "2026-12-07T07:00-07:00"); None for no time."""
    try:
        ts = pd.Timestamp(at)
    except (ValueError, TypeError):
        return None
    if pd.isna(ts):
        return None
    return ts.tz_convert(C.TIMEZONE).tz_localize(None) if ts.tzinfo is not None else ts


def when_words(at, today: date) -> str:
    """'10:12 AM' today, 'Yesterday 4:05 PM', else 'Mon Dec 21, 4:05 PM'."""
    at = pd.Timestamp(at)
    t = rules.fmt_time(at)
    if at.date() == today:
        return t
    if at.date() == today - timedelta(days=1):
        return f"Yesterday {t}"
    return f"{at:%a %b} {at.day}, {t}"


def since_words(since, today: date, first: bool) -> str:
    """'midnight' on a first visit (or since today's midnight), else when_words of the time ('8:00 AM')."""
    since = pd.Timestamp(since)
    if first or (since.date() == today and since.hour == 0 and since.minute == 0):
        return "midnight"
    words = when_words(since, today)
    return words[:1].lower() + words[1:] if words.startswith("Yesterday") else words


def _volunteer_free(text: str, ctx: ui.Context) -> str:
    """The log's words never name a volunteer; a guard all the same: any volunteer's name becomes "A volunteer"."""
    out = str(text or "")
    staff = ctx.snap.staff
    if staff is None or staff.empty or not out:
        return out
    vols = staff[staff["staff_id"].isin(set(ctx.volunteer_ids))]
    for name in vols["name"].astype(str):
        for said in dict.fromkeys((name, people.short_name(name))):
            if said and said in out:
                out = out.replace(said, "A volunteer")
    return out


def changes(ctx: ui.Context, since, *, scope_ids=None, now=None) -> list[dict]:
    """Roundup's changes to bookings at or after `since` (and not after `now`), every role's, newest first, one line
    per click (changes.everyone, changes.lines): each with "at", "summary" (the log's own words) and "event_id", the
    first booking Roundup still has that it is about. `scope_ids`: only those bookings (None: every one)."""
    if ctx.store is None:
        return []
    now = now if now is not None else data.mountain_now()
    keep = None if scope_ids is None else {str(i) for i in scope_ids}
    out = []
    for line in log_lines.lines(log_lines.everyone(changes_view.read_log(ctx, since), since=since, now=now),
                                events_by_id=ctx.by_id, title_of=lambda ev: ui.title_words(ev, ctx)):
        ids = [i for i in (line.get("event_ids") or []) if i in ctx.by_id and (keep is None or i in keep)]
        if not ids:
            continue
        # The saved words name each booking as Home does ("Pickleball · Q.G.", never "PB - Q.G.").
        said = changes_view.named(ctx, _volunteer_free(line.get("summary"), ctx), line.get("event_ids") or ())
        out.append({"at": pd.Timestamp(line["at"]), "summary": said, "event_id": ids[0]})
    return out


def body_html(ctx: ui.Context, day: date, *, since, first: bool, scope_ids=None, limit: int = LIMIT,
              now=None) -> str:
    """The part's HTML (no h2): its rail head, the newest `limit` changes, "and N more", the line saying Roundup read
    the schedules again, or the all-clear."""
    now = local(now if now is not None else data.mountain_now())
    today = now.date()
    found = changes(ctx, since, scope_ids=scope_ids, now=now.to_pydatetime())
    head = "Changed today" if first else "Changed since you looked"
    out = [f"<div class='rb-rail-head'>{icons.icon('time')}{html.escape(head)} ({len(found)})</div>"]
    if found:
        items = []
        for c in found[:limit]:
            ev = ctx.by_id.get(c["event_id"])
            title = (ui.title_words(ev, ctx) or str(ev.get("title") or "")) if ev is not None else ""
            heading = f"{title} · {when_words(c['at'], today)}" if title else when_words(c["at"], today)
            summary = assign.full_stop(c["summary"]) if c["summary"] else (title or "A booking changed")
            items.append(f"<li><span class='rb-chg-when'>{html.escape(ui.keep_together(when_words(c['at'], today)))}"
                         f"</span><button type='button' class='rb-chg'{ui.open_attr([c['event_id']], heading)}>"
                         f"{html.escape(summary)}</button></li>")
        out.append(f"<ul class='rb-chg-list'>{''.join(items)}</ul>")
        if len(found) > limit:
            out.append(f"<p class='rb-chg-note'>and {len(found) - limit} more</p>")
    read_at, since_at = local(getattr(ctx.snap, "refreshed_at", None) or None), local(since)
    if read_at is not None and since_at is not None and since_at < read_at <= now:
        out.append(f"<p class='rb-chg-note'>Roundup read the schedules again at "
                   f"{html.escape(ui.keep_together(when_words(read_at, today)))}.</p>")
    if not found:
        words = since_words(since, today, first)
        out.append(f"<p class='rb-chg-note'>✓ Nothing changed in Roundup since "
                   f"{html.escape(ui.keep_together(words))}.</p>")
    return "".join(out)


def changed_since(ctx: ui.Context, day: date, *, key: str, scope_ids=None, limit: int = LIMIT) -> None:
    """Draw Changed since you looked for a Home's rail, in one box that keeps its height while drawn again
    (rb_hold_changed_<key>). Each line opens its booking in Details (the page's ui.board_clicks hands the click on).
    Saves this browser's look (seen.mark) last."""
    since = seen.since(ctx)
    first = seen.first_visit()
    with st.container(key=f"rb_hold_changed_{key}"):
        st.markdown(body_html(ctx, day, since=since, first=first, scope_ids=scope_ids, limit=limit),
                    unsafe_allow_html=True)
        seen.mark(ctx)
