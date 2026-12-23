"""What staff, volunteers and downloads may show (the cp2 review's privacy findings, Wave 15).

- A signed-in staff member Roundup can't match sees nothing of the center, as a volunteer doesn't: never every
  booking on Calendar nor every hit on Conflicts (View.scope).
- A download (CSV or .ics) never names a volunteer, in any mode, and never names back on someone who said they
  can't make a booking (ui.export_frame, ics.to_ics).
- A board's hover text is the note lines Details shows (people.shown_notes), never the raw notes.

Invented data only: the sample's invented people, or people made up here. The clock is pinned.
"""
from __future__ import annotations

import html
import io
import re
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from roundup import config as C
from roundup import data, ics, people, planning, ui
from roundup.views import programs

from .conftest import ev, events, person, staff_df

NOW = datetime(2026, 12, 15, 9, 0)  # Tue Dec 15, 2026: inside the sample's committed weeks
WEEK = [date(2026, 12, 14) + timedelta(days=i) for i in range(7)]


@pytest.fixture(autouse=True)
def sample_only(monkeypatch, tmp_path):
    """Never real data (data/raw/ is an empty folder), and one fixed "now"."""
    monkeypatch.setattr(C, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(C, "DATA_MODE", "sample")
    monkeypatch.setattr(C, "SF_MODE", "")
    monkeypatch.setattr(data, "mountain_now", lambda: NOW)


def _team() -> pd.DataFrame:
    return staff_df(person("hollis-gale", name="Hollis Gale"), person("pat-ember", name="Pat Ember"),
                    person("wren-vale", role="volunteer", name="Wren Vale", hourly=False, department="Volunteers"),
                    person("rue-aster", role="volunteer", name="Rue Aster", hourly=False, department="Volunteers"))


def _ctx(mode: str, rows: list[dict], role: str = "Leadership", staff_id: str = "") -> ui.Context:
    evs = events(*rows)
    evs["cal"] = [r.get("cal", "rec") for r in rows]
    evs["cals"] = [[c] for c in evs["cal"]]
    snap = data.Snapshot(mode, ".", evs, _team(), pd.DataFrame())
    return ui.Context(snap, pd.DataFrame(), pd.DataFrame(), ui.View(role=role, staff_id=staff_id), date(2026, 12, 15))


# Hollis said in Roundup she can't make it, so the schedule took her off it (planning._apply_declines leaves the tag),
# but the note line written before still names her. Wren is on it (invited) and Rue is on its "Interns/Volunteer:"
# line; Pat teaches.
DECLINED = ev("CY - Sample Community Club", "2026-12-17 14:15", "2026-12-17 15:30", event_id="club",
              staff=["pat-ember", "wren-vale"], tags=[f"{planning.DECLINED_TAG}:hollis-gale"],
              notes="Lesson Time: 2:15pm - 3:30pm | Staff: Hollis, Pat | Interns/Volunteer: Rue, 1 needed")
VOLUNTEER_WORDS = ("Wren", "Vale", "Rue", "Aster")


def _captured(monkeypatch) -> list:
    """Everything a download button would hand over: (label, bytes or text)."""
    from streamlit.elements.widgets.button import ButtonMixin
    got: list = []
    original = ButtonMixin.download_button

    def spy(self, label, data, *args, **kwargs):
        got.append((label, data() if callable(data) else data))
        return original(self, label, data, *args, **kwargs)

    monkeypatch.setattr(ButtonMixin, "download_button", spy)
    return got


def _files(monkeypatch, ctx: ui.Context, evs: pd.DataFrame) -> tuple[str, str]:
    got = _captured(monkeypatch)
    ui.downloads(evs, ctx, "test", key="t")
    files = {label: (body.decode("utf-8") if isinstance(body, bytes) else str(body)) for label, body in got}
    return files["Download CSV"], files["Download .ics"].replace("\r\n ", "")  # .ics lines unfolded


# ---------------------------------------------------------------------------
# 1. A staff member Roundup can't match sees nothing of the center
# ---------------------------------------------------------------------------
def test_an_unmatched_staff_members_scope_is_empty_as_a_volunteers_is(sample_snapshot):
    evs, staff = sample_snapshot.events, sample_snapshot.staff
    assert len(evs)
    for role in ("Staff member", "Volunteer"):
        assert ui.View(role=role).scope(evs, staff).empty, role
        assert list(ui.View(role=role).scope(evs, staff).columns) == list(evs.columns)
    # Matched, they see their own bookings (and the manager on duty), never the whole center.
    sid = next(s for ids in evs["staff"] for s in ids if s in set(staff.loc[staff["role"] != "volunteer", "staff_id"]))
    own = ui.View(role="Staff member", staff_id=sid).scope(evs, staff)
    assert 0 < len(own) < len(evs)
    assert ui.View(role="Staff member").scope(evs.iloc[0:0], staff).empty


# ---------------------------------------------------------------------------
# 2. Downloads never name a volunteer, nor someone who said they can't make it
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("mode,names_on", [("sample", False), ("real", False), ("real", True)])
def test_a_download_names_no_volunteer_and_nobody_who_cant_make_it(monkeypatch, mode, names_on):
    monkeypatch.setattr(C, "SHOW_VOLUNTEER_NAMES", names_on)
    ctx = _ctx(mode, [DECLINED])
    csv, cal = _files(monkeypatch, ctx, ctx.snap.events)
    for text in (csv, cal):
        assert not any(w in text for w in VOLUNTEER_WORDS), text
        assert "Hollis" not in text, text
    rows = pd.read_csv(io.StringIO(csv))
    [row] = rows.to_dict("records")
    assert row["staff"] == "Pat Ember"  # staff by name, as before
    # Counted as its cards count them (people.who: Wren, on it; a note line that asks for people is read as asking).
    assert row["volunteers"] == 1
    assert "Staff: Pat" in row["notes"] and "Interns/Volunteer: 1 needed" in row["notes"]
    assert "Staff: Pat" in cal and "Interns/Volunteer: 1 needed" in cal
    # Every column a download had, in the same order, with the count after the staff.
    assert list(rows.columns) == ui.EXPORT_COLUMNS
    assert ui.EXPORT_COLUMNS.index("volunteers") == ui.EXPORT_COLUMNS.index("staff") + 1


def test_a_volunteer_who_picked_up_a_spot_is_counted_never_named(monkeypatch):
    row = ev("Sample Desk Help", "2026-12-17 13:00", "2026-12-17 16:00", event_id="desk",
             tags=[f"{planning.VOL_ADDED_TAG}:rue-aster"], notes="Volunteers: Rue")
    ctx = _ctx("sample", [row])
    csv, cal = _files(monkeypatch, ctx, ctx.snap.events)
    assert not any(w in csv + cal for w in VOLUNTEER_WORDS)
    assert pd.read_csv(io.StringIO(csv))["volunteers"].tolist() == [1]  # counted once, not twice


def test_an_empty_download_still_has_every_column(monkeypatch):
    ctx = _ctx("sample", [DECLINED])
    csv, cal = _files(monkeypatch, ctx, ctx.snap.events.iloc[0:0])
    assert pd.read_csv(io.StringIO(csv)).columns.tolist() == ui.EXPORT_COLUMNS
    assert "BEGIN:VEVENT" not in cal


def test_the_sample_calendar_download_names_no_sample_volunteer(monkeypatch, sample_snapshot):
    """The review's repro: Leadership's download of every booking held six invented volunteers by full name. No
    part of a volunteer's name reaches either file now, full or first name and initial."""
    snap = sample_snapshot
    vols = snap.staff[snap.staff["role"] == "volunteer"]
    vol_ids = set(vols["staff_id"])
    evs = snap.events[snap.events["staff"].apply(lambda s: bool(vol_ids & set(s)))]
    assert len(evs) > 20  # lessons and shifts with volunteers on them
    ctx = ui.Context(snap, pd.DataFrame(), pd.DataFrame(), ui.View(role="Leadership"), date(2026, 12, 15))
    csv, cal = _files(monkeypatch, ctx, evs)
    for name in vols["name"]:
        for words in (name, people.short_name(name)):
            assert words not in csv and words not in cal, words
    assert pd.read_csv(io.StringIO(csv))["volunteers"].sum() >= len(evs)


def test_an_ics_file_alone_never_names_a_volunteer_from_a_note_line():
    """ics.to_ics without a staff list (My schedule's own file) still keeps a volunteer's name out."""
    text = ics.to_ics(events(ev("AR - Sample Group", notes="Lesson Time: 9am | Interns/Volunteer: Rue, Wren")))
    text = text.replace("\r\n ", "")  # long lines unfolded
    assert "Rue" not in text and "Wren" not in text and "Lesson Time: 9am" in text


# ---------------------------------------------------------------------------
# 4. A board's hover text is the note lines Details shows
# ---------------------------------------------------------------------------
def _helps(monkeypatch, ctx: ui.Context, cal: str = "rec") -> list[str]:
    """The hover text of every card on a Program schedules week board."""
    got: list[str] = []
    original = programs.st.button

    def button(label, *a, **k):
        if k.get("help"):
            got.append(str(k["help"]))
        return original(label, *a, **k)

    monkeypatch.setattr(programs.st, "button", button)
    monkeypatch.setattr(ui, "downloads", lambda *a, **k: None)
    programs._week_board(ctx, cal, WEEK, date(2026, 12, 15), ())
    return got


@pytest.mark.parametrize("mode,names_on", [("sample", False), ("real", False)])
def test_a_week_boards_hover_names_nobody_who_cant_make_it(monkeypatch, mode, names_on):
    monkeypatch.setattr(C, "SHOW_VOLUNTEER_NAMES", names_on)
    ctx = _ctx(mode, [DECLINED])
    [tip] = [h for h in _helps(monkeypatch, ctx) if "Sample Community Club" in h]
    assert "Hollis" not in tip and "Staff: Pat" in tip
    if mode == "real":  # volunteer names off: the note line says only what it asks for
        assert "Rue" not in tip and "Interns/Volunteer: 1 needed" in tip
    else:  # the invented sample names may show (Details shows them too)
        assert "Rue" in tip


def test_a_ski_cells_hover_names_nobody_who_cant_make_it(monkeypatch):
    monkeypatch.setattr(C, "SHOW_VOLUNTEER_NAMES", False)
    lesson = ev("BI SKI · A.B.", "2026-12-15 09:00", "2026-12-15 12:00", event_id="ski-1", source="ski_schedule",
                event_type="individual lesson", department="Ski & Snowboard", code="", cal="ski",
                staff=["pat-ember"], tags=[f"{planning.DECLINED_TAG}:hollis-gale"],
                notes="Staff: Hollis, Pat | Interns/Volunteer: Rue")
    ctx = _ctx("real", [lesson])
    cell = html.unescape(programs._ski_cell(ctx.snap.events.to_dict("records")[0], ctx, {"wren-vale", "rue-aster"}))
    assert "Hollis" not in cell and "Rue" not in cell
    assert re.search(r"Staff:\s+Pat", cell.replace("\u00a0", " "))
