"""Brand colors must meet WCAG AA contrast wherever the app puts text on them."""
from __future__ import annotations

from roundup import config as C


def _lum(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    rgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_department_colors_meet_aa():
    for name, d in C.DEPARTMENTS.items():
        assert contrast(d["bg"], d["text"]) >= 4.5, (name, round(contrast(d["bg"], d["text"]), 2))


def test_core_text_pairs_meet_aa():
    assert contrast(C.NAVY, C.WHITE) >= 4.5
    assert contrast(C.INK, C.WHITE) >= 4.5
    assert contrast(C.GREY, C.WHITE) >= 4.5
    assert contrast(C.NAVY, C.NAVY_TINT_10) >= 4.5


def test_orange_never_used_for_small_text_on_white():
    # Moab Orange is an accent (borders, icons, stripes); white text on it is below AA.
    assert contrast(C.ORANGE, C.WHITE) < 4.5
    assert all(d["bg"].upper() != C.ORANGE.upper() for d in C.DEPARTMENTS.values())


def test_every_status_has_a_symbol_not_only_a_color():
    for key, s in C.STATUSES.items():
        assert s["icon"] and s["label"] and s["border"], key
