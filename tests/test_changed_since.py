"""Changed since you looked (views/changed.py, roundup/seen.py): Roundup's own changes to a Home's bookings since this
browser last opened Home, every role's, newest first, each opening its booking in Details; the time this browser
last looked is kept in its rb_seen cookie, which holds only a Utah minute, never a name, a staff id, a role or a
page. A volunteer is never named.

Invented people and bookings; Utah's clock is pinned."""
from __future__ import annotations

import re
from datetime import datetime

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from roundup import changes, data, seen, ui
from roundup.views import assign, changed, changes_view

from .test_your_changes import LEAD, NOW, PM, at_time, context, fresh, sample_only, words  # noqa: F401

STATE: dict = {}  # what the AppTest script reads (it runs in this process)


def said(body: str) -> str:
    """The words a person reads (an icon's name is hidden from them)."""
    return words(re.sub(r'<span class="rb-ms[^"]*" aria-hidden="true">[^<]*</span>', "", body))


def _seed(monkeypatch):
    """Two changes on two bookings by two roles, one before 6:00 AM and one about a volunteer."""
    db = fresh()
    at_time(monkeypatch, datetime(2026, 12, 15, 16, 5))  # yesterday
    db.add("assignments", PM, "Yesterday's room", event_id="group", kind="room", value="MPR2", status="published",
           created_by_role=PM)
    at_time(monkeypatch, datetime(2026, 12, 16, 5, 0))
    db.add("assignments", LEAD, "Room changed early", event_id="group", kind="room", value="Board Room",
           status="published", created_by_role=LEAD)
    at_time(monkeypatch, datetime(2026, 12, 16, 6, 10))
    db.add("assignments", PM, "Bay Cedar on the open lesson", event_id="open", kind="staff", value="bay-cedar",
           status="published", created_by_role=PM)
    at_time(monkeypatch, datetime(2026, 12, 16, 6, 30))
    db.add("assignments", PM, "Dee Fern picked up a spot", event_id="vol", kind="volunteer", value="dee-fern",
           status="published", created_by_role=PM)
    at_time(monkeypatch, NOW)
    return db


# ---------------------------------------------------------------------------
# h. The cookie holds only a minute
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("raw", ["", "Pat Example", "2026-12-16", "2026-12-16T07:00:00", "2026-13-45T09:99",
                                 "manager", "2026-12-16T07:00; path=/", "staff-ash-ridge"])
def test_anything_but_a_minute_is_ignored(raw):
    assert seen.parse(raw) is None


def test_a_good_cookie_is_kept_for_the_session_and_mark_writes_only_the_minute(monkeypatch):
    state: dict = {}
    sent: list[str] = []
    monkeypatch.setattr(seen.st, "session_state", state)
    monkeypatch.setattr(seen.st, "html", lambda body, **kw: sent.append(body))
    cookie = {"value": "2026-12-16T05:30"}
    monkeypatch.setattr(seen, "_cookie", lambda: cookie["value"])
    assert seen.since() == pd.Timestamp("2026-12-16 05:30") and not seen.first_visit()
    cookie["value"] = "2026-12-16T06:45"  # the browser saved a newer one: this session keeps what it read
    assert seen.since() == pd.Timestamp("2026-12-16 05:30")
    seen.mark()
    seen.mark()  # at most once a minute per session
    assert sent == ["<script>document.cookie = 'rb_seen=2026-12-16T07:00; max-age=31536000; path=/; SameSite=Lax';"
                    "</script>"]
    with pytest.raises(ValueError):
        seen.cookie_js("Pat Example")
    # No cookie, or a bad one: a first visit, counted from midnight in Utah.
    for raw in ("", "Pat Example", "2026-12-17T08:00"):  # the last is after now
        state.clear()
        cookie["value"] = raw
        assert seen.since() == pd.Timestamp("2026-12-16 00:00") and seen.first_visit(), raw


# ---------------------------------------------------------------------------
# i. Every role's changes since a time
# ---------------------------------------------------------------------------
def test_your_changes_for_everyone_since_a_time(monkeypatch):
    db = _seed(monkeypatch)
    ctx = context(db)
    def since(when: str) -> list[str]:  # every role's lines from `when` on (changes.everyone)
        log = changes_view.read_log(ctx, pd.Timestamp(when))
        return [r["summary"] for r in changes.lines(changes.everyone(log, since=pd.Timestamp(when), now=NOW))]

    assert since("2026-12-16 04:00") == ["Dee Fern picked up a spot", "Bay Cedar on the open lesson",
                                         "Room changed early"]  # Leadership's too, and none before 4:00 AM
    assert "Room changed early" not in since("2026-12-16 05:30")
    # Your changes: this role's own, today.
    assert "Room changed early" not in [r["summary"] for r in changes_view.lines_for(ctx, "Today", NOW)]
    assert "Yesterday's room" in since("2026-12-15 00:00")


# ---------------------------------------------------------------------------
# j. The rail part
# ---------------------------------------------------------------------------
def test_the_part_lists_the_newest_first_each_opening_its_booking(monkeypatch):
    db = _seed(monkeypatch)
    ctx = context(db)
    body = changed.body_html(ctx, NOW.date(), since=pd.Timestamp("2026-12-16 05:30"), first=False, now=NOW)
    text = said(body)
    assert text.startswith("Changed since you looked (2)")
    assert text.index("6:30 AM A volunteer picked up a spot.") < text.index("6:10 AM Bay Cedar on the open lesson.")
    assert "Dee Fern" not in body and "Dee F." not in body  # a volunteer is never named
    assert ui.open_attr(["vol"], "Helped Group · 6:30 AM") in body  # "HR": a code Roundup doesn't know, dropped
    assert ui.open_attr(["open"], "Teambuilding · Open Lesson · 6:10 AM") in body  # named in words (cp3a)
    assert "TB - Open Lesson" not in body
    # scope_ids keeps only that Home's bookings.
    one = changed.body_html(ctx, NOW.date(), since=pd.Timestamp("2026-12-16 05:30"), first=False, now=NOW,
                            scope_ids=["open"])
    assert "data-rb-open" in one and said(one).startswith("Changed since you looked (1)") and "volunteer" not in one
    # A first visit counts from midnight; more than the limit says how many more; yesterday's says so.
    first = changed.body_html(ctx, NOW.date(), since=pd.Timestamp("2026-12-15 00:00"), first=True, now=NOW, limit=2)
    assert said(first).startswith("Changed today (4)") and "and 2 more" in said(first)
    assert changed.when_words(pd.Timestamp("2026-12-15 16:05"), NOW.date()) == "Yesterday 4:05 PM"


def test_with_nothing_changed_it_says_so_and_when_roundup_read_the_schedules(monkeypatch):
    ctx = context(fresh())
    ctx.snap.refreshed_at = "2026-12-16T06:00:00"
    body = changed.body_html(ctx, NOW.date(), since=pd.Timestamp("2026-12-16 05:00"), first=False, now=NOW)
    assert said(body) == ("Changed since you looked (0) Roundup read the schedules again at 6:00 AM. "
                           "✓ Nothing changed in Roundup since 5:00 AM.")
    first = changed.body_html(ctx, NOW.date(), since=pd.Timestamp("2026-12-16 00:00"), first=True, now=NOW)
    assert said(first).endswith("✓ Nothing changed in Roundup since midnight.")
    assert "<h2" not in body
    # The schedules' "as of" says its zone (refreshed_at.txt, "2026-12-16T06:00-07:00"): read on Utah's clock.
    ctx.snap.refreshed_at = "2026-12-16T06:00-07:00"
    zoned = changed.body_html(ctx, NOW.date(), since=pd.Timestamp("2026-12-16 05:00"), first=False, now=NOW)
    assert said(zoned) == said(body)
    ctx.snap.refreshed_at = "2026-12-16T13:00:00Z"  # the same time, said in UTC
    assert said(changed.body_html(ctx, NOW.date(), since=pd.Timestamp("2026-12-16 05:00"), first=False,
                                  now=NOW)) == said(body)


def _script():
    import tests.test_changed_since as T
    from roundup.views import changed as ch
    ch.changed_since(T.STATE["ctx"], T.STATE["day"], key="home", scope_ids=T.STATE.get("scope"))


def test_the_part_draws_in_its_own_box_and_saves_the_look_last(monkeypatch):
    db = _seed(monkeypatch)
    STATE.update(ctx=context(db), day=NOW.date(), scope=None)
    at = AppTest.from_function(_script)
    at.run()
    assert not at.exception
    md = " ".join(m.value for m in at.markdown)
    assert "Changed today (3)" in md  # a first visit (no cookie): today's, from midnight
    assert md.index("A volunteer picked up a spot.") < md.index("Bay Cedar on the open lesson.")
    assert "Dee Fern" not in md and "data-rb-open" in md
    assert at.session_state[seen.MARKED_KEY] == "2026-12-16T07:00"
    STATE.clear()
