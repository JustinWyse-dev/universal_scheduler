"""The chip line under Home's title (the Dec 22 Home benchmark: "One line of counts under the date ... Each count is a
chip. Clicking one shows only those bookings on the picture, as the Calendar page's chips already do. This one line
replaces the five tiles and the program line"), and since Wave 16 the one chip look Home, the program week boards and
the Calendar share (words, css, ORDER).

"Recreation today: 6 lessons", then one chip per kind with something to show, in the order every card says it: "✕ 1
needs an instructor", "! 1 needs people", "⚠︎ 3 with a conflict", "? 2 staffing unknown", "✓ 4 ready"; "Only
problems" and "Show all"; and "1 instructor on time off" in words. Each chip's number is the bookings picking it leaves
on the picture: the conflicts chip counts bookings with a conflict (how many conflicts there are stays in the program
lines, the scoreboard and the Conflicts pop-up). A problem kind with nothing is drawn quiet after the pills ("✕ 0 need
an instructor"), never hidden and never pickable; Ready only above 0. Picking chips returns the bookings to keep (the
picked kinds' ids joined), so the picture draws only those; nothing picked draws everything. A new program or day
clears the pick, unless `preset` names kinds to pick the first time that key, program and day show this session
(Leadership's Whole center opens on its problems; Show all is one click).

On a phone the chips keep their words and wrap between chips (nothing scrolls sideways), and the key line isn't
drawn. `filter=False` (the ski board and the Equestrian Day sheet, which can't be filtered): each
count is a button that opens its bookings in Details, and the conflicts count opens Home's Conflicts pop-up. Each chip
looks like the cards it counts (the page's --st-* colors, roundup/theme.py), as the Calendar's do. Tests:
tests/test_chips.py, tests/test_home_align.py.
"""
from __future__ import annotations

from datetime import date

import streamlit as st

from .. import overview, ui

# The chips' kinds, in the order a card says them, with their marks; the first four are problems. ORDER is the one
# chip order: the program week boards and the Calendar map their own keys onto these.
KINDS = ("no_instructor", "need_people", "conflicts", "staffing_unknown", "ready")
ORDER = KINDS
PROBLEMS = KINDS[:4]
MARKS = {"no_instructor": "✕", "need_people": "!", "conflicts": "\u26a0\ufe0e", "staffing_unknown": "?", "ready": "✓"}
_WORDS = {key: (one, many) for key, one, many in overview.PART_WORDS}
# A chip counts bookings: the conflicts chip says how many bookings have a conflict ("⚠︎ 3 with a conflict"), as the
# Calendar's does.
CHIP_WORDS = {**_WORDS, "conflicts": ("with a conflict", "with a conflict")}
# Each chip's look (the --st-<name>-* colors, .rb-st-<name>): (name, edge, border style), as the Calendar's chips.
LOOK = {"no_instructor": ("no_instructor", "border", "solid"), "need_people": ("needs", "border", "solid"),
        "conflicts": ("conflict", "border", "dashed"), "staffing_unknown": ("unknown", "border", "dashed"),
        "ready": ("ready", "border", "solid")}
# Each mark stays with its words (no-break spaces inside a part; the line wraps only after a "·").
KEY_LINE = " · ".join(part.replace(" ", ui.NBSP) for part in (
    "✕ needs an instructor", "! needs people", "\u26a0\ufe0e conflict", "? staffing unknown", "✓ ready"))
BOX = "rb_hold_home_chips"
EMPTY = "Nothing on this day matches the chips picked."


def words(kind: str, n: int) -> str:
    """A chip's words alone: 'needs an instructor', 'need people', 'with a conflict', 'staffing unknown', 'ready'."""
    one, many = CHIP_WORDS[kind]
    return one if n == 1 else many


def label(kind: str, n: int, short: bool = False, row: dict | None = None) -> str:
    """'✕ 1 needs an instructor', '! 3 need people', '⚠︎ 2 with a conflict', '? 2 staffing unknown', '✓ 4 ready';
    `short` '✕ 1' (a compact button whose words are its spoken name). The mark keeps its number (no-break space).
    With the program line it counts (`row`), what the line adds in brackets too, as the program lines say it
    (overview.extra): '✕ 2 need an instructor (1 with a draft)', '! 3 need people (1 volunteer shift)'."""
    head = f"{MARKS[kind]}{ui.NBSP}{n}"
    if short:
        return head
    return f"{head} {words(kind, n)}" + (overview.extra(row, kind) if row and n else "")


def head(row: dict, day: date, today: date) -> str:
    """'Recreation today: 6 lessons'; Whole center 'Center today: 26 lessons'; another day without 'today'."""
    from . import home
    name = "Center" if row.get("program") in ("Whole center", "", None) else str(row["program"])
    when = home.when_words(day, today)
    return f"{name} {when}".strip() + f": {ui.plural(int(row.get('lessons') or 0), 'lesson')}"


def count_of(row: dict, kind: str, on_picture=None) -> int:
    """A chip's number: the bookings picking it leaves on the picture. The conflicts chip counts the bookings with a
    conflict (row['ids']['conflicts'], each once; with `on_picture`, only those on it); every other kind is the row's
    own count."""
    if kind == "conflicts":
        ids = [str(i) for i in dict.fromkeys((row.get("ids") or {}).get("conflicts") or ())]
        if on_picture is not None:
            ids = [i for i in ids if i in on_picture]
        return len(ids)
    return int(row.get(kind) or 0)


def kinds_of(row: dict, on_picture=None) -> list[str]:
    """The chips a row has: each kind with a count above 0, in KINDS' order."""
    return [k for k in KINDS if count_of(row, k, on_picture)]


def quiet_of(row: dict, on_picture=None) -> list[str]:
    """The problem kinds with nothing to show: drawn quiet after the pills, never picked."""
    return [k for k in PROBLEMS if not count_of(row, k, on_picture)]


def summed(rows: list[dict], program: str = "Whole center", conflicts=()) -> dict:
    """The day's program lines as one (Whole center's chips): each count summed, the ids joined, conflicts the number
    of distinct conflicts (one two programs share counts once). `conflicts`: every conflict that day
    (overview.day_conflicts), so a conflict no line counts (its bookings have no program) counts too, its bookings
    opening with the rest: the chip then says what the conflicts tile always said, every conflict open that day."""
    keys = ("lessons", *KINDS, "on_time_off")
    out = {"program": program, **{k: 0 for k in keys}, "ids": {k: [] for k in (*keys, "lessons")},
           "conflict_keys": []}
    for r in rows:
        for k in keys:
            if k != "conflicts":
                out[k] += int(r.get(k) or 0)
            out["ids"][k] = list(dict.fromkeys([*out["ids"][k], *(r.get("ids", {}).get(k) or [])]))
        out["conflict_keys"] = list(dict.fromkeys([*out["conflict_keys"], *(r.get("conflict_keys") or [])]))
    for v in conflicts:
        if v["key"] not in out["conflict_keys"]:
            out["conflict_keys"].append(v["key"])
            out["ids"]["conflicts"] = list(dict.fromkeys([*out["ids"]["conflicts"], *v["event_ids"]]))
    out["conflicts"] = len(out["conflict_keys"])
    return out


def ids_for(row: dict, picked, on_picture=None) -> frozenset[str] | None:
    """The bookings to keep for the chips picked: their kinds' ids joined (a conflict's, the bookings in it; with
    `on_picture`, only those of them on it, as count_of counts them); None when nothing is picked."""
    picked = [k for k in (picked or ()) if k in KINDS]
    if not picked:
        return None
    found: set[str] = set()
    for k in picked:
        ids = {str(i) for i in (row.get("ids", {}).get(k) or ())}
        found |= ids & frozenset(on_picture) if (k == "conflicts" and on_picture is not None) else ids
    return frozenset(found)


def _pick_key(key: str) -> str:
    return f"{key}_pick"


def _only_problems(key: str, kinds: tuple[str, ...]) -> None:
    st.session_state[_pick_key(key)] = list(kinds)


def _show_all(key: str) -> None:
    st.session_state[_pick_key(key)] = []


def css(key: str, kinds: list[str], phone: bool = False) -> str:
    """The chips' looks: each pill in its cards' look by its place in the row (a pill has no key of its own), picked
    ones with a navy ring as well as Streamlit's own pressed state; the quiet zeros muted; on a phone the pills wrap
    between chips, each keeping its words (nothing scrolls sideways)."""
    box = f".st-key-{_pick_key(key)}"
    out = [f"{box} button {{ font-weight:600 !important; }}",
           f"{box} button p {{ color:inherit !important; font-weight:inherit !important; }}",
           f"{box} button:hover {{ filter:brightness(.95); }}",
           f"{box} button[data-selected], {box} button[aria-checked='true'], {box} button[aria-pressed='true'] "
           "{ box-shadow:0 0 0 2px var(--rb-card), 0 0 0 4px var(--rb-heading) !important; font-weight:800 !important; }",
           f".st-key-{BOX} p.rb-chips-head {{ margin:0; font-weight:700; color:var(--rb-heading); }}",
           f".st-key-{BOX} p.rb-chips-key, .st-key-{BOX} p.rb-chips-off {{ margin:0; font-size:.9rem; }}",
           f".st-key-{BOX} p.rb-chips-zero {{ margin:0; font-size:.9rem; line-height:1.6; }}",
           f".st-key-{BOX} span.rb-chip-zero {{ display:inline-block; white-space:nowrap; color:var(--rb-muted); "
           "border:1px solid var(--rb-border); border-radius:1rem; padding:.05rem .6rem; margin:.1rem .35rem .1rem 0; }"]
    if phone:
        # The pills wrap between chips, each keeping its words whole; nothing scrolls sideways (a row swiped sideways
        # hides chips a person doesn't know are there).
        out += [f".st-key-{key}_row {{ flex-wrap:wrap; }}",
                f"{box} {{ flex:1 1 100%; min-width:0; max-width:100%; }}",
                f"{box} [data-testid='stButtonGroup'] {{ min-width:0; max-width:100%; }}",
                f"{box} [data-testid='stButtonGroup'] > div {{ flex-wrap:wrap !important; }}",
                # A chip whose words take two lines grows to hold them (Streamlit gives a pill one line's height).
                f"{box} [data-testid='stButtonGroup'] button {{ max-width:100%; height:auto !important; }}",
                f"{box} [data-testid='stButtonGroup'] button p {{ white-space:normal; overflow:visible; "
                "text-overflow:clip; }"]
    for i, kind in enumerate(kinds, start=1):
        name, edge, style = LOOK[kind]
        out.append(f"{box} button:nth-of-type({i}) {{ background:var(--st-{name}-fill) !important; "
                   f"color:var(--st-{name}-text) !important; border:2px {style} var(--st-{name}-{edge}) !important; }}")
    return "<style>" + "\n".join(out) + "</style>"


_css = css  # the name Wave 13 gave it


def _opened_heading(row: dict, kind: str, day: date, n: int) -> str:
    return f"{row.get('program') or 'Center'} · {n} {words(kind, n)} · {day:%a %b} {day.day}"


def zeros_html(kinds: list[str]) -> str:
    """The problem kinds with nothing, quiet: '✕ 0 need an instructor' (words, never a button)."""
    if not kinds:
        return ""
    return "<p class='rb-chips-zero'>" + "".join(
        f"<span class='rb-chip-zero'>{label(k, 0)}</span>" for k in kinds) + "</p>"


def _preset(key: str, stamp: tuple, kinds: list[str], preset) -> list[str]:
    """What a new program or day starts with picked: the kinds in `preset` the first time this key, program and day
    show in this session; nothing after that (Show all stays shown)."""
    if not preset:
        return []
    done = st.session_state.setdefault(f"{key}_preset_done", [])
    tag = "|".join(stamp)
    if tag in done:
        return []
    done.append(tag)
    return [k for k in preset if k in kinds]


def line(ctx: ui.Context, row: dict, *, day: date, today: date, key: str = "home_chips",
         filter: bool = True, preset=(), on_picture=None) -> frozenset[str] | None:  # noqa: A002 - the brief's name
    """The chip line for `row` (a program line, todo.program_lines' dict, or summed()). Returns the bookings to keep,
    or None when nothing is picked (or `filter` is False). `on_picture`: the ids of the bookings the picture shows, so
    each chip's number is the bookings picking it leaves there. `preset`: kinds picked the first time this key,
    program and day show (Leadership's Whole center: PROBLEMS)."""
    from . import home
    phone = ui.is_phone()
    pictured = None if on_picture is None else frozenset(str(i) for i in on_picture)
    kinds = kinds_of(row, pictured)
    zeros = quiet_of(row, pictured)
    pick = _pick_key(key)
    # A new program or day starts with nothing picked (or its preset, once).
    stamp = (str(row.get("program") or ""), day.isoformat())
    if st.session_state.get(f"{key}_for") != stamp:
        st.session_state[f"{key}_for"] = stamp
        st.session_state[pick] = _preset(key, stamp, kinds, preset)
    # Only chips on screen may stay picked (a count that went to 0 since).
    st.session_state[pick] = [k for k in (st.session_state.get(pick) or []) if k in kinds]
    with st.container(key=BOX):
        with st.container(horizontal=True, vertical_alignment="center", gap="small", key=f"{key}_row"):
            st.markdown(f"<p class='rb-chips-head'>{home._words(head(row, day, today))}</p>", unsafe_allow_html=True,
                        width="content")
            if filter:  # drawn even with nothing to pick, so the line keeps its parts from day to day
                st.pills("Show only", kinds, selection_mode="multi", key=pick, label_visibility="collapsed",
                         format_func=lambda k: label(k, count_of(row, k, pictured), row=row))
                problems = tuple(k for k in kinds if k in PROBLEMS)
                if problems and set(st.session_state.get(pick) or []) != set(problems):
                    st.button("Only problems", key=f"{key}_only", type="tertiary", on_click=_only_problems,
                              args=(key, problems), icon=":material/filter_alt:",
                              help="Show only the bookings with a problem.")
                if st.session_state.get(pick):
                    st.button("Show all", key=f"{key}_all", type="tertiary", on_click=_show_all, args=(key,),
                              icon=":material/close:", help="Show every booking again.")
            elif kinds:
                for kind in kinds:
                    n = count_of(row, kind, pictured)
                    k = f"{key}_open_{kind}"
                    if kind == "conflicts":
                        st.button(label(kind, n, row=row), key=k, type="tertiary",
                                  on_click=home._open_conflicts,
                                  args=(day.isoformat(), list(dict.fromkeys(row.get("conflict_keys") or [])),
                                        str(row.get("program") or "")))
                    else:
                        ids = [str(i) for i in dict.fromkeys(row.get("ids", {}).get(kind) or [])]
                        st.button(label(kind, n, row=row), key=k, type="tertiary", on_click=ui.open_details,
                                  args=(ids, home.PAGE, _opened_heading(row, kind, day, n)), disabled=not ids)
                    ui.name_button(k, label(kind, n, row=row))
            if zeros:
                st.markdown(zeros_html(zeros), unsafe_allow_html=True, width="content")
        off = int(row.get("on_time_off") or 0)
        lines = []  # every chip says its words, so no key line (KEY_LINE stays for pages that use marks alone)
        if off:
            one, many = _WORDS["on_time_off"]
            lines.append(f"<p class='rb-chips-off rb-muted'>{home._words(f'{off} {one if off == 1 else many}')}</p>")
        if lines:
            st.markdown("".join(lines), unsafe_allow_html=True)
        else:
            st.empty()
    # The head's and the key line's look always; the chips' own looks only where they are pills.
    st.html(css(key, kinds if filter else [], phone=phone))
    return ids_for(row, st.session_state.get(pick), pictured) if filter else None


def nothing_matches(key: str = "home_chips") -> None:
    """The picture's place when the chips picked leave nothing on the day: says so, and how to widen it (Show all)."""
    from .. import icons
    st.markdown(f"<div class='rb-empty-state'>{icons.icon('ok')}<span>{EMPTY}</span></div>", unsafe_allow_html=True)
    st.button("Show all", key=f"{key}_all_empty", type="tertiary", on_click=_show_all, args=(key,),
              icon=":material/close:")
