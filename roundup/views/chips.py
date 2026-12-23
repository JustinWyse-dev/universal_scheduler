"""The chip line under Home's title (the Dec 22 Home benchmark: "One line of counts under the date ... Each count is a
chip. Clicking one shows only those bookings on the picture, as the Calendar page's chips already do. This one line
replaces the five tiles and the program line").

"Recreation today: 6 lessons", then one chip per count above 0, in the order every card says it: "✕ 1 needs an
instructor", "! 1 needs people", "⚠︎ 1 conflict", "? 2 staffing unknown", "✓ 4 ready"; "Only problems" and "Show all";
and "1 instructor on time off" in words. Picking chips returns the bookings to keep (the picked kinds' ids joined), so
the picture draws only those; nothing picked draws everything. A new program or day clears the pick.

On a phone the chips are a mark and a number ("✕ 1") with one quiet key line under them that says the words.
`filter=False` (the ski board and the Equestrian Day sheet, which can't be filtered): each count is a button that opens
its bookings in Details, and the conflicts count opens Home's Conflicts pop-up. Each chip looks like the cards it counts
(the page's --st-* colors, roundup/theme.py), as the Calendar's do. Tests: tests/test_chips.py.
"""
from __future__ import annotations

from datetime import date

import streamlit as st

from .. import overview, ui

# The chips' kinds, in the order a card says them, with their marks; the first four are problems.
KINDS = ("no_instructor", "need_people", "conflicts", "staffing_unknown", "ready")
PROBLEMS = KINDS[:4]
MARKS = {"no_instructor": "✕", "need_people": "!", "conflicts": "\u26a0\ufe0e", "staffing_unknown": "?", "ready": "✓"}
_WORDS = {key: (one, many) for key, one, many in overview.PART_WORDS}
# Each chip's look (the --st-<name>-* colors, .rb-st-<name>): (name, edge, border style), as the Calendar's chips.
LOOK = {"no_instructor": ("no_instructor", "border", "solid"), "need_people": ("needs", "border", "solid"),
        "conflicts": ("conflict", "border", "dashed"), "staffing_unknown": ("unknown", "border", "dashed"),
        "ready": ("ready", "border", "solid")}
# Each mark stays with its words (no-break spaces inside a part; the line wraps only after a "·").
KEY_LINE = " · ".join(part.replace(" ", ui.NBSP) for part in (
    "✕ needs an instructor", "! needs people", "\u26a0\ufe0e conflict", "? staffing unknown", "✓ ready"))
BOX = "rb_hold_home_chips"
EMPTY = "Nothing on this day matches."


def label(kind: str, n: int, short: bool = False) -> str:
    """'✕ 1 needs an instructor', '! 3 need people', '⚠︎ 2 conflicts', '? 2 staffing unknown', '✓ 4 ready'; on a
    phone '✕ 1'. The mark keeps its number (no-break space)."""
    head = f"{MARKS[kind]}{ui.NBSP}{n}"
    if short:
        return head
    one, many = _WORDS[kind]
    return f"{head} {one if n == 1 else many}"


def head(row: dict, day: date, today: date) -> str:
    """'Recreation today: 6 lessons'; Whole center 'Center today: 26 lessons'; another day without 'today'."""
    from . import home
    name = "Center" if row.get("program") in ("Whole center", "", None) else str(row["program"])
    when = home.when_words(day, today)
    return f"{name} {when}".strip() + f": {ui.plural(int(row.get('lessons') or 0), 'lesson')}"


def kinds_of(row: dict) -> list[str]:
    """The chips a row has: each kind with a count above 0, in KINDS' order."""
    return [k for k in KINDS if int(row.get(k) or 0)]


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


def ids_for(row: dict, picked) -> frozenset[str] | None:
    """The bookings to keep for the chips picked: their kinds' ids joined (a conflict's, the bookings in it); None
    when nothing is picked."""
    picked = [k for k in (picked or ()) if k in KINDS]
    if not picked:
        return None
    return frozenset(str(i) for k in picked for i in (row.get("ids", {}).get(k) or ()))


def _pick_key(key: str) -> str:
    return f"{key}_pick"


def _only_problems(key: str, kinds: tuple[str, ...]) -> None:
    st.session_state[_pick_key(key)] = list(kinds)


def _show_all(key: str) -> None:
    st.session_state[_pick_key(key)] = []


def _css(key: str, kinds: list[str]) -> str:
    """Each chip in its cards' look, by its place in the row (a pill has no key of its own), picked ones with a navy
    ring as well as Streamlit's own pressed state."""
    box = f".st-key-{_pick_key(key)}"
    out = [f"{box} button {{ font-weight:600 !important; }}",
           f"{box} button p {{ color:inherit !important; font-weight:inherit !important; }}",
           f"{box} button:hover {{ filter:brightness(.95); }}",
           f"{box} button[data-selected], {box} button[aria-checked='true'], {box} button[aria-pressed='true'] "
           "{ box-shadow:0 0 0 2px var(--rb-card), 0 0 0 4px var(--rb-heading) !important; font-weight:800 !important; }",
           f".st-key-{BOX} p.rb-chips-head {{ margin:0; font-weight:700; color:var(--rb-heading); }}",
           f".st-key-{BOX} p.rb-chips-key, .st-key-{BOX} p.rb-chips-off {{ margin:0; font-size:.9rem; }}"]
    for i, kind in enumerate(kinds, start=1):
        name, edge, style = LOOK[kind]
        out.append(f"{box} button:nth-of-type({i}) {{ background:var(--st-{name}-fill) !important; "
                   f"color:var(--st-{name}-text) !important; border:2px {style} var(--st-{name}-{edge}) !important; }}")
    return "<style>" + "\n".join(out) + "</style>"


def _opened_heading(row: dict, kind: str, day: date) -> str:
    n = int(row.get(kind) or 0)
    one, many = _WORDS[kind]
    words = one if n == 1 else many
    return f"{row.get('program') or 'Center'} · {n} {words} · {day:%a %b} {day.day}"


def line(ctx: ui.Context, row: dict, *, day: date, today: date, key: str = "home_chips",
         filter: bool = True) -> frozenset[str] | None:  # noqa: A002 - the brief's name
    """The chip line for `row` (a program line, todo.program_lines' dict, or summed()). Returns the bookings to keep,
    or None when nothing is picked (or `filter` is False)."""
    from . import home
    phone = ui.is_phone()
    kinds = kinds_of(row)
    pick = _pick_key(key)
    # A new program or day starts with nothing picked.
    stamp = (str(row.get("program") or ""), day.isoformat())
    if st.session_state.get(f"{key}_for") != stamp:
        st.session_state[f"{key}_for"] = stamp
        st.session_state[pick] = []
    # Only chips on screen may stay picked (a count that went to 0 since).
    st.session_state[pick] = [k for k in (st.session_state.get(pick) or []) if k in kinds]
    with st.container(key=BOX):
        with st.container(horizontal=True, vertical_alignment="center", gap="small", key=f"{key}_row"):
            st.markdown(f"<p class='rb-chips-head'>{home._words(head(row, day, today))}</p>", unsafe_allow_html=True,
                        width="content")
            if filter and kinds:
                st.pills("Show only", kinds, selection_mode="multi", key=pick, label_visibility="collapsed",
                         format_func=lambda k: label(k, int(row.get(k) or 0), short=phone))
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
                    n = int(row.get(kind) or 0)
                    k = f"{key}_open_{kind}"
                    if kind == "conflicts":
                        st.button(label(kind, n, short=phone), key=k, type="tertiary",
                                  on_click=home._open_conflicts,
                                  args=(day.isoformat(), list(dict.fromkeys(row.get("conflict_keys") or [])),
                                        str(row.get("program") or "")))
                    else:
                        ids = [str(i) for i in dict.fromkeys(row.get("ids", {}).get(kind) or [])]
                        st.button(label(kind, n, short=phone), key=k, type="tertiary", on_click=ui.open_details,
                                  args=(ids, home.PAGE, _opened_heading(row, kind, day)), disabled=not ids)
                    ui.name_button(k, label(kind, n))
        off = int(row.get("on_time_off") or 0)
        lines = []
        if phone and kinds:
            lines.append(f"<p class='rb-chips-key rb-muted'>{home._words(KEY_LINE)}</p>")
        if off:
            one, many = _WORDS["on_time_off"]
            lines.append(f"<p class='rb-chips-off rb-muted'>{home._words(f'{off} {one if off == 1 else many}')}</p>")
        if lines:
            st.markdown("".join(lines), unsafe_allow_html=True)
        else:
            st.empty()
    # The head's and the key line's look always; the chips' own looks only where they are pills.
    st.html(_css(key, kinds if filter else []))
    return ids_for(row, st.session_state.get(pick)) if filter else None


def nothing_matches(key: str = "home_chips") -> None:
    """The picture's place when the chips picked leave nothing on the day: says so, with Show all."""
    from .. import icons
    st.markdown(f"<div class='rb-empty-state'>{icons.icon('ok')}<span>{EMPTY}</span></div>", unsafe_allow_html=True)
    st.button("Show all", key=f"{key}_all_empty", type="tertiary", on_click=_show_all, args=(key,),
              icon=":material/close:")
