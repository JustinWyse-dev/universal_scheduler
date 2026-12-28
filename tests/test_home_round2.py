"""Home, round 2 (Wave 13): each role's Home opens on its own first parts, in order, on a computer (1366 px) and on a
phone (375 px: ui.is_phone faked, and ui.use_lists, as a phone's browser asks for lists), with one h1 and one Help.

- a program manager on one program, on Whole center, and Leadership (Wave 23: three parts): the day's picture, Needs
  you today, This week (on a phone Needs you today comes before the day: the problems first), and nothing under them;
- a staff member: Now and next and Today (side by side on a computer, Today on the left; on a phone Now and next
  first);
- a volunteer: Spots that need you, or the shift card;
- the volunteer team: Urgent spots to offer, then the coverage board, and no To do under them (Wave 23);
- Lodge & operations: the count line, then the grid (a list on a phone);
- Group reservations: the count line, then the groups table, then Holds to follow up.

The pages run in sample mode with data/raw/ pointed at an empty folder and the clock pinned (sample_only); the
sample's invented names are never written here."""
from __future__ import annotations

import pytest

from roundup import ui
from roundup.views import home, manager_home, my_day, volunteer_day

from .test_home import LEAD, PM, TODAY, VT, sample_only  # noqa: F401  (sample_only: sample data, the clock pinned)
from .test_manager_boards import _order
from .test_pages import errors, h1s, helps, open_as

STAFF, VOL, LODGE, GROUPS = "Staff member", "Volunteer", "Lodge & operations", "Group reservations"
WHOLE = manager_home.WHOLE


def key(name: str) -> str:
    """A box found by its own key (never by a style that names it): "|<key>|" in _order's "type|key|label|..."."""
    return f"|{name}|"


PICTURE, NEEDS, WEEK = key(home.DAY_BOX), key("home_ff_home"), key(manager_home.WEEK_BOX)
PLANNER = ([PICTURE, NEEDS, WEEK], [NEEDS, PICTURE, WEEK])
# (role, the program picked or None): (the first parts on a computer, on a phone), in the order drawn.
FIRST_PARTS = {
    (PM, "Recreation"): PLANNER,
    (PM, WHOLE): PLANNER,
    (LEAD, None): PLANNER,
    (STAFF, None): ([key(my_day.TODAY_BOX), key(my_day.NOW_BOX)], [key(my_day.NOW_BOX), key(my_day.TODAY_BOX)]),
    (VT, None): (["Urgent spots to offer (", ">Volunteer coverage<"],) * 2,
    (LODGE, None): ([key("rb_hold_lodge_counts"), PICTURE],) * 2,
    (GROUPS, None): ([key("rb_hold_groups_counts"), PICTURE, ">Holds to follow up<"],) * 2,
}
# What comes after the first parts on every planner's Home: To do (open, or folded under "All of To do (N)").
TODO = ("|All of To do (", ">To do<")


def _where(order: list[str], needle: str) -> int | None:
    return next((i for i, part in enumerate(order) if needle in part), None)


def _home(monkeypatch, role: str, program: str | None, phone: bool):
    if phone:
        monkeypatch.setattr(ui, "is_phone", lambda: True)
        monkeypatch.setattr(ui, "use_lists", lambda: True)
    depts = [program] if program and program != WHOLE else ["Recreation"] if role == PM else []
    at = open_as(monkeypatch, "home", role, {"day": TODAY.isoformat()}, **({"view_depts": depts} if depts else {}))
    assert errors(at) == [], (role, program)
    if program == WHOLE:  # one program at a time: Whole center is the switcher's last choice
        switch = ([s for s in at.selectbox if s.key == manager_home.KEY]
                  or [s for s in at.segmented_control if s.key == manager_home.KEY])
        switch[0].set_value(WHOLE).run()
        assert errors(at) == [], (role, program)
    return at


@pytest.mark.parametrize("phone", [False, True], ids=["1366", "375"])
@pytest.mark.parametrize("role, program", list(FIRST_PARTS))
def test_each_home_opens_on_its_own_first_parts_in_order(monkeypatch, role, program, phone):
    at = _home(monkeypatch, role, program, phone)
    assert len(h1s(at)) == 1 and helps(at) == 1, (role, program, phone)
    order = _order(at.main)
    parts = FIRST_PARTS[(role, program)][phone]
    found = [_where(order, p) for p in parts]
    assert None not in found, dict(zip(parts, found))
    assert found == sorted(found), dict(zip(parts, found))
    todo_at = [i for i in (_where(order, t) for t in TODO) if i is not None]
    if role in (PM, LEAD, VT):  # Wave 23: nothing under their parts, To do included (the menu holds it)
        assert not todo_at, (role, program, phone)
        assert "rb_kpi_0" not in {str(b.key) for b in at.button}
    else:  # To do comes after them (or isn't on the page at all), never before.
        assert todo_at and min(todo_at) > found[0], (role, program, phone)


@pytest.mark.parametrize("phone", [False, True], ids=["1366", "375"])
def test_a_volunteer_opens_on_their_spots_or_their_shift(monkeypatch, phone):
    at = _home(monkeypatch, VOL, None, phone)
    assert len(h1s(at)) == 1 and helps(at) == 1
    order = _order(at.main)
    spots, card = _where(order, ">Spots that need you<"), _where(order, key(volunteer_day.NEXT_BOX))
    assert spots is not None or card is not None
    first = min(i for i in (spots, card) if i is not None)
    # Nothing of the page's own comes before them but the toolbar: no tiles, no day, no To do.
    for later in (">Your shifts<", ">To do<", PICTURE):
        where = _where(order, later)
        assert where is None or where > first, later
