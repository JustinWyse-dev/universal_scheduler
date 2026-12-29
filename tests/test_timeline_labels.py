"""Home's day timeline, and every line that says who is on a booking. The owner (Dec 21): "this is sloppy too",
over bars such as "Snowboard lesson · N.W. · Sawyer T. · N.W.": the lesson's initials came twice (the title has
them, and the people after it named the rider again), and each label ran right to its bar's end, touching it or
cut by it.

- Nobody the title already names (a lesson's initials, a group) is named again after it: Home's timeline (the
  label and its hover text), Conflicts' lines, the program week cards, the Calendar's boxes and hover text.
- A timeline label fits inside its bar with room to spare, at any chart width, text size and font: the longest
  that fits (everyone on it, fewer people, the title alone, the title without a lesson's initials, the program code
  and start, the code), never one cut to "…" and never one that touches the bar's end. A bar too short for any of them names itself just after its
  end, clear of it and of the next bar, or not at all; its hover text and Details still say everything.

Invented names and data only.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from roundup import calendars, data, readiness, rules, ui
from roundup.access import Settings
from roundup.views import calendar_view, programs

from .conftest import ev, events, person, staff_df

DAY = date(2026, 12, 9)
STAFF = staff_df(person("sawyer-tamarack", name="Sawyer Tamarack"), person("indy-talus", name="Indy Talus"),
                 person("rowan-sage", name="Rowan Sage"), person("blake-mesa", name="Blake Mesa"),
                 person("remy-aspen", "volunteer", name="Remy Aspen"),
                 person("hollis-birch", "volunteer", name="Hollis Birch"))


def _ctx(*rows: dict) -> ui.Context:
    snap = data.Snapshot("sample", Path("."), calendars.assign(events(*rows), STAFF), STAFF, pd.DataFrame())
    return ui.Context(snap, pd.DataFrame(columns=rules.VIOLATION_COLUMNS), pd.DataFrame(),
                      ui.View(role="Program manager"), DAY)


def _lesson(start="09:00", end="11:45", **kw) -> dict:
    """A ski lesson whose title carries the rider's initials, as the masking leaves them."""
    kw = {"title": "Ski lesson · W.D.", "event_type": "individual lesson", "department": "Ski & Snowboard",
          "code": "SS", "staff": ["sawyer-tamarack", "remy-aspen"], **kw}
    return ev(kw.pop("title"), f"2026-12-09 {start}", f"2026-12-09 {end}", **kw)


def _group(**kw) -> dict:
    return ev("AR - Sample Charter Academy", "2026-12-09 12:45", "2026-12-09 14:00", staff=["indy-talus"],
              booked=12, capacity=15, **kw)


def _record(ctx: ui.Context, event_id: str) -> dict:
    row = ctx.snap.events[ctx.snap.events["event_id"] == event_id].iloc[0].to_dict()
    row["s"], row["e"] = row["start"], row["end"]
    return row


# ---------------------------------------------------------------------------
# 1. Nobody the title names is named again after it
# ---------------------------------------------------------------------------
def test_a_lessons_initials_come_once_wherever_its_people_are_listed():
    lesson = _lesson(event_id="les-1")
    ctx = _ctx(lesson)
    rec = _record(ctx, "les-1")
    assert ui.glance(rec, ctx, limit=3) == "Sawyer T. · Vol: Remy A."
    bar = ui._single("ski", rec, ctx)
    assert bar["label"] == "✓ Ski lesson · W.D. · Sawyer T. · Vol: Remy A."  # its status mark leads (Wave 13)
    said = {
        "timeline label": bar["label"], "timeline hover": f"{bar['tip_title']} · {bar['tip_more']}",
        "Conflicts' line": ui.event_line(rec, ctx),
        "program week card": programs._card_label(rec, ctx),
        "Calendar box": " · ".join(x for part in calendar_view._card_parts(rec, ctx, True)
                                   for x in ([part] if isinstance(part, str) else part)),
        "Calendar hover": calendar_view.peek_text(rec, ctx),
    }
    for where, text in said.items():
        assert text.count("W.D.") == 1, (where, text)
    # Each shorter label too: the initials once, or (with no room for them) not at all.
    assert bar["fits"] == ["✓ Ski lesson · W.D. · Sawyer T. · Vol: Remy A.", "✓ Ski lesson · W.D. · Sawyer T.",
                           "✓ Ski lesson · W.D.", "✓ Ski lesson"]
    # The people after the title never carry the initials, in words, Markdown or HTML.
    for style in ("text", "md", "html"):
        after_title = ui.glance(rec, ctx, limit=3, style=style)
        assert "W.D." not in after_title and "Sawyer T." in after_title, style


def test_a_group_named_in_its_title_is_not_named_again_nor_called_group():
    group = _group(event_id="grp-1")
    ctx = _ctx(group)
    rec = _record(ctx, "grp-1")
    assert ui.glance(rec, ctx, limit=3) == "Indy T. · 12 of 15"  # the count still says how many
    for text in (ui._single("rec", rec, ctx)["label"], ui.event_line(rec, ctx), programs._card_label(rec, ctx),
                 calendar_view.peek_text(rec, ctx)):
        assert text.count("Sample Charter Academy") == 1, text
        assert not re.search(r"\bgroup\b", re.sub(r"<[^>]+>", "", text)), text


def test_two_riders_in_a_title_come_once_each_and_the_title_without_them_says_what_it_is():
    """"Ski lesson · K.M. & T.R.": the Calendar took only the first rider out of the title ("Ski lesson & T.R.") and
    then named both after the instructor, so T.R. came twice in its boxes and hover text."""
    ctx = _ctx(_lesson(event_id="les-1", title="Ski lesson · K.M. & T.R."))
    rec = _record(ctx, "les-1")
    assert readiness.program_and_people(rec, ui.who(rec, ctx)) == ("Ski lesson", ["K.M.", "T.R."])
    bar = ui._single("ski", rec, ctx)
    said = {
        "timeline label": bar["label"], "timeline hover": f"{bar['tip_what']} · {bar['tip_more']}",
        "Conflicts' line": ui.event_line(rec, ctx),
        "program week card": programs._card_label(rec, ctx),
        "Calendar box": " · ".join(x for part in calendar_view._card_parts(rec, ctx, True)
                                   for x in ([part] if isinstance(part, str) else part)),
        "Calendar hover": calendar_view.peek_text(rec, ctx),
    }
    for where, text in said.items():
        assert text.count("K.M.") == 1 and text.count("T.R.") == 1, (where, text)
    assert "Ski lesson" in said["Calendar hover"].splitlines()  # never "Ski lesson & T.R." left behind
    assert bar["fits"][-2:] == ["✓ Ski lesson · K.M. & T.R.", "✓ Ski lesson"]


def test_a_title_of_a_code_and_initials_steps_down_to_the_program_and_start():
    """"PB - Q.M." says its program in words, "Pickleball · Q.M." (Wave 13); without its initials it is "Pickleball",
    which says less than "Pickleball 9:00": the program and start come next, then its name, never the code (owner,
    Dec 23, 2026: names everywhere) and never its marks alone (Wave 23: a bar too narrow for its name is its color)."""
    ctx = _ctx(_lesson(event_id="les-1", title="PB - Q.M.", code="PB"))
    inside, after = ui.label_steps(ui._single("rec", _record(ctx, "les-1"), ctx))
    assert inside[-4:] == ["✓ Pickleball · Q.M.", "✓ Pickleball 9:00", "✓ Pickleball", "Pickleball"]
    assert after == inside[-4:]


def test_what_the_title_doesnt_say_still_shows():
    """A lesson with no initials in its title still says one person takes part; an open sheet lesson says nobody
    is booked yet."""
    ctx = _ctx(_lesson(event_id="les-2", title="Private lesson"),
               _lesson(event_id="les-3", title="Group lesson · open", staff=["sawyer-tamarack"], booked=0))
    assert ui.glance(_record(ctx, "les-2"), ctx, limit=3) == "Sawyer T. · Vol: Remy A. · 1 participant"
    assert ui.glance(_record(ctx, "les-3"), ctx, limit=3) == "Sawyer T. · nobody booked yet"


# ---------------------------------------------------------------------------
# 2. A label fits inside its bar
# ---------------------------------------------------------------------------
_SCALE = re.compile(r"scale\('x', toDate\(datum\.(\w+)\)\)")
_FIELD = re.compile(r"datum\.(\w+)")


def vega(expr: str, datum: dict, x) -> object:
    """One of the chart's Vega expressions worked out in Python for one bar, `x` mapping a time to pixels as the
    chart's own time scale does at the width it is drawn. Only what day_timeline writes: numbers, datum fields,
    scale('x', toDate(datum.…)), max(), >=, - and right-nested `a ? b : c`."""
    py = _FIELD.sub(lambda m: f"d[{m.group(1)!r}]", _SCALE.sub(lambda m: f"X(datum.{m.group(1)})", expr))
    parts = py.split(" : ")
    out = parts[-1]
    for part in reversed(parts[:-1]):
        cond, _, value = part.rpartition(" ? ")
        out = f"({value} if {cond} else {out})"
    return eval(out, {"X": x, "d": datum, "max": max})  # noqa: S307 - our own expression, read in a test


def _draw(monkeypatch, ctx: ui.Context, setting: Settings | None = None, now: str = "2026-12-01 09:00") -> dict:
    """Draw Home's timeline for DAY; returns the chart's spec."""
    drawn: dict = {}
    monkeypatch.setattr(ui.st, "session_state", {})
    monkeypatch.setattr(ui, "_allday_strip", lambda *a, **kw: None)
    monkeypatch.setattr(ui, "settings", lambda: setting or Settings())
    monkeypatch.setattr(data, "mountain_now", lambda: pd.Timestamp(now))
    monkeypatch.setattr(ui.st, "altair_chart", lambda chart, **kw: drawn.update(kw, chart=chart))
    ui.day_timeline(ctx.snap.events, DAY, ctx, "home")
    return drawn["chart"].to_dict()


SPARE = 8  # the least room a label keeps from its bar's edges, and from the next bar on its row, in pixels
CROWD = ["sawyer-tamarack", "indy-talus", "rowan-sage", "blake-mesa", "remy-aspen", "hollis-birch"]
EVERYONE = "✓ Ski lesson · W.D. · Sawyer T., Indy T., Rowan S. +1 · Vol: Remy A., Hollis B."


def _kind(layer: dict) -> str:
    return layer["mark"]["type"] if isinstance(layer["mark"], dict) else layer["mark"]


def _rows(spec: dict) -> list[dict]:
    return [r for d in spec["datasets"].values() for r in d if "key" in r and "s" in r and "e" in r]


def _placed(spec: dict, width: float, setting: Settings | None = None) -> list[dict]:
    """Each bar as the chart draws it `width` pixels wide: its pixels and every label drawn for it, from wherever
    its text layer puts it, as wide as the app's own guess (text_px; the browser check keeps that guess honest)."""
    lo, hi = (pd.Timestamp(t) for t in spec["layer"][0]["encoding"]["x"]["scale"]["domain"])

    def x(t) -> float:
        return (pd.Timestamp(t) - lo) / (hi - lo) * width

    out = []
    for d in _rows(spec):
        labels = []
        for layer in (lay for lay in spec["layer"] if _kind(lay) == "text"):
            text = vega(layer["mark"]["text"]["expr"], d, x)
            if text:
                start = x(d[layer["encoding"]["x"]["field"]]) + layer["mark"].get("dx", 0)
                w = ui.text_px(text, layer["mark"]["fontSize"], bool(setting and setting.readable))
                labels.append({"text": text, "start": start, "end": start + w, "w": w,
                               "limit": vega(layer["mark"]["limit"]["expr"], d, x)})
        s, e = x(d["s"]), x(d["e"])
        out.append({"row": d, "s": s, "e": e, "n": x(d["n"]), "labels": labels,
                    "inside": next((lab["text"] for lab in labels if lab["start"] < e), ""),
                    "after": next((lab["text"] for lab in labels if lab["start"] >= e), "")})
    return out


def _check(bars: list[dict]) -> None:
    """What every label keeps to, at any width."""
    for b in bars:
        what = b["row"]["What"]
        assert len(b["labels"]) <= 1, (what, b["labels"])  # one label a bar
        for lab in b["labels"]:
            if lab["start"] < b["e"]:  # in its bar, with room to spare at both ends
                assert b["s"] + SPARE <= lab["start"] and lab["end"] <= b["e"] - SPARE, (what, lab["text"], b)
                edge = b["e"]
            else:  # just after its bar, clear of it, and short of the next bar on its row (or the Now line)
                assert b["e"] + 5 <= lab["start"] and lab["end"] <= b["n"] - SPARE, (what, lab["text"], b)
                edge = b["n"]
            # Never cut to "…": its limit holds the whole guess, and even a wrong guess stops short of the edge.
            assert lab["w"] <= lab["limit"] and lab["start"] + lab["limit"] < edge, (what, lab["text"])


def test_a_narrow_bar_with_a_long_label_shows_a_shorter_one_inside_it(monkeypatch):
    """The screenshot's case: a lesson with several people on it, the next bar on its row hours later. Its label
    was picked for the time up to the next bar, so it ran past its own bar's end; now it fits inside the bar."""
    ctx = _ctx(_lesson("09:00", "10:00", event_id="les-1", staff=CROWD), _lesson("16:00", "17:00", event_id="les-2"))
    spec = _draw(monkeypatch, ctx)
    key = next(r["key"] for r in _rows(spec) if r["s"].endswith("09:00:00"))
    for width in (320, 560, 700, 900, 1100, 1400, 1900, 2600):
        _check(_placed(spec, width))
    # At 700 px the hour-long bar is about 64 px: no words fit inside it, and never its mark alone (Wave 23), so it
    # names itself just after its end, in the hours before the next bar; a little wider, the title without the
    # rider's initials inside it.
    one = next(b for b in _placed(spec, 700) if b["row"]["key"] == key)
    assert (one["inside"], one["after"]) == ("", "✓ Ski lesson · W.D.")
    assert next(b for b in _placed(spec, 1100) if b["row"]["key"] == key)["inside"] == "✓ Ski lesson"
    # Where the bar has the room, everyone on it.
    wide = (ui.text_px(EVERYONE) + 2 * SPARE + 20) * 11
    assert next(b for b in _placed(spec, wide) if b["row"]["key"] == key)["inside"] == EVERYONE


def test_a_wider_chart_shows_more_and_each_shorter_label_in_turn(monkeypatch):
    """Everyone, then fewer people, then the title alone, then without the rider's initials (as the Calendar's
    boxes call it), then the program and start: each one in turn as the chart narrows, and never a longer one at a
    narrower width; never its marks alone (Wave 23)."""
    spec = _draw(monkeypatch, _ctx(_lesson("09:00", "12:00", event_id="les-1", staff=CROWD)))
    # The program's name and start ("✓ Snowshoeing 9:00", the code in this test) is longer than "✓ Ski lesson" here,
    # so it never comes up; narrower than "✓ Ski lesson", nothing inside (never a code, never the mark alone).
    order = [EVERYONE, "✓ Ski lesson · W.D. · Sawyer T., Indy T. +2 · Vol: Remy A., Hollis B.",
             "✓ Ski lesson · W.D. · Sawyer T. +3 · Vol: Remy A. +1", "✓ Ski lesson · W.D. · Sawyer T. +3",
             "✓ Ski lesson · W.D.", "✓ Ski lesson"]
    seen: list[str] = []
    for width in range(60, 4000, 5):
        b = _placed(spec, width)[0]
        _check([b])
        if b["inside"] and (not seen or seen[-1] != b["inside"]):
            seen.append(b["inside"])
    assert seen == list(reversed(order))  # each in turn, and none again once a longer one showed


@pytest.mark.parametrize("setting", [Settings(), Settings(text="large"), Settings(text="xlarge"),
                                     Settings(readable=True), Settings(text="xlarge", readable=True),
                                     Settings(contrast=True)],
                         ids=["default", "large", "xlarge", "readable", "xlarge-readable", "contrast"])
def test_every_label_fits_its_bar_at_every_width_and_setting(monkeypatch, setting):
    rows = [_lesson("07:45", "08:00", event_id="open", title="Open the building", code="", event_type="duty",
                    staff=["blake-mesa"]),
            _lesson("08:00", "08:30", event_id="early", staff=["indy-talus"]),
            _lesson("09:00", "11:45", event_id="les-1"),
            _lesson("12:45", "14:00", event_id="les-2", title="Snowboard lesson · N.W.", staff=["rowan-sage"]),
            _lesson("14:15", "14:45", event_id="les-3", status="hold"),
            _group(event_id="grp-1"),
            ev("Sample Climbing Night", "2026-12-09 17:00", "2026-12-09 17:20", event_id="climb", code="",
               staff=["indy-talus", "remy-aspen"])]
    spec = _draw(monkeypatch, _ctx(*rows), setting)
    font = round(12 * setting.scale)
    assert {layer["mark"]["fontSize"] for layer in spec["layer"] if _kind(layer) == "text"} == {font}
    for row in _rows(spec):  # each width the chart is sent is the generous guess for this text size and font
        for f in (f for f in row if re.fullmatch(r"[ta]\d+", f)):
            assert row[f"w{f}"] == ui.text_px(row[f], font, setting.readable)
    for width in (240, 320, 420, 560, 700, 840, 1000, 1200, 1400, 1700, 1900, 2500):
        _check(_placed(spec, width, setting))


def test_a_bar_too_short_for_any_label_names_itself_just_after_it(monkeypatch):
    """A 15-minute "Open the building" has no room inside: its title goes just after its end when the time up to
    the next bar holds it, and nothing goes there when it doesn't."""
    rows = [_lesson("07:45", "08:00", event_id="open", title="Open the building", code="", event_type="duty",
                    staff=["blake-mesa"]),
            _lesson("10:00", "11:00", event_id="les-1", staff=["indy-talus"]),
            _lesson("07:00", "07:10", event_id="tiny", title="Unlock the barn", code="", event_type="duty",
                    staff=["rowan-sage"]),
            _lesson("07:12", "08:30", event_id="les-2", staff=["sawyer-tamarack"])]
    spec = _draw(monkeypatch, _ctx(*rows))
    bars = {b["row"]["What"]: b for b in _placed(spec, 900)}
    opened = bars["Open the building"]
    assert opened["inside"] == "" and opened["after"] == "Open the building"
    assert opened["row"]["More"].startswith("The Ranch · Blake M.")  # the hover text says the rest
    # The barn's 10 minutes sit 2 minutes before the next bar on its row: nothing inside, nothing after.
    barn = bars["Unlock the barn"]
    assert (barn["inside"], barn["after"]) == ("", "")
    _check(list(bars.values()))


def test_a_bar_with_no_program_code_is_called_by_a_whole_word_never_one_cut_short(monkeypatch):
    """A bar without a program code is called by its title's first word that names something, whole. It was cut to
    ten letters, so a short "Orientation for new staff" read "Orientatio 9:00": a word broken mid-word. Where the
    whole word doesn't fit, the bar shows a shorter label or none; its hover text and Details say it all."""
    assert ui._code({"title": "Orientation for new staff"}) == "Orientation"
    assert ui._code({"title": "Administrivia"}) == "Administrivia"
    ctx = _ctx(_lesson("09:00", "09:30", event_id="ori", title="Orientation for new staff", code="",
                       event_type="meeting", staff=["indy-talus"]))
    spec = _draw(monkeypatch, ctx)
    words = {*"Orientation for new staff · Indy T. 9:00".split()}
    seen = set()
    for width in range(160, 3000, 10):
        bars = _placed(spec, width)
        _check(bars)
        for lab in (lab for b in bars for lab in b["labels"]):
            assert set(lab["text"].split()) <= words, (width, lab["text"])  # whole words only
            seen.add(lab["text"])
    assert {"Orientation 9:00", "Orientation"} <= seen


def test_a_bar_whose_title_starts_with_a_code_roundup_doesnt_know_is_never_called_by_it(monkeypatch):
    """Research F1 / L3: "PC ALL - Winter Club" on the Camps row read "✓ PC" where its title didn't fit. Its short forms
    come from the named title (words.no_code drops the code), so a narrow bar reads "Winter Club", never "PC"."""
    assert ui._called("Winter Club") == "Winter Club" and ui._called("Orientation for new staff") == "Orientation"
    assert ui._called("Sample Climbing Night") == "Climbing Night"
    ctx = _ctx(_lesson("15:30", "17:00", event_id="wc", title="PC ALL - Winter Club", code="", event_type="camp",
                       department="Camps", staff=["indy-talus"]))
    spec = _draw(monkeypatch, ctx)
    seen = set()
    for width in range(160, 3000, 10):
        for lab in (lab for b in _placed(spec, width) for lab in b["labels"]):
            assert "PC" not in lab["text"].split(), (width, lab["text"])
            seen.add(lab["text"])
    assert any("Winter Club" in s for s in seen)


def test_the_now_line_runs_under_the_words(monkeypatch):
    """The "Now" line crosses the bars under their labels: a word is drawn over it, never under it."""
    spec = _draw(monkeypatch, _ctx(_lesson("09:00", "11:45", event_id="les-1")), now="2026-12-09 10:30")
    assert [_kind(layer) for layer in spec["layer"]] == ["bar", "tick", "rule", "text", "text"]


def test_the_hover_text_keeps_what_a_shorter_label_leaves_out(monkeypatch):
    ctx = _ctx(_lesson("09:00", "10:00", event_id="les-1", status="hold"))
    spec = _draw(monkeypatch, ctx)
    row = _rows(spec)[0]
    assert row["What"] == f"{ui.status_text('hold')} · Ski lesson · W.D."
    assert row["More"] == "The Ranch · Sawyer T. · Vol: Remy A."
    # The label says its program and status after the hold's words; the hover text keeps the booking's own title.
    assert row["t0"] == f"{ui.status_text('hold')} · ✓ Ski lesson · W.D. · Sawyer T. · Vol: Remy A."
    assert row["Status"] == "✓ Ready"  # the hover text's first line: the status in words
