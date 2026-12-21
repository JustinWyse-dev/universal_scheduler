"""Roundup's own mark and the top bar that carries it beside NAC's logo.

The mark (assets/roundup-mark.svg, and assets/roundup-icon.png for the browser tab): a calendar in a
cowboy hat riding a bucking bronco, every program's schedule rounded up in one place. NAC navy tile, a
white horse, an orange hat, today's dot in orange. MARK_SVG is read from the file, so there is one copy;
redraw the PNG from the SVG when the mark changes. In the top bar the drawing has no tile and no border:
it sits straight on the navy, as NAC's own logo does, nearly as tall as the bar, so the horse, the
calendar and the hat can be seen.

The top bar (`bar_script`): one bar across the whole window, above the sidebar. At its left, always in the
same place, the menu button and the lockup "NAC logo | mark Roundup". The sidebar glides in under the bar
(CSS in ui.inject_css), so nothing in the bar moves when the menu opens or closes. The menu button works
Streamlit's own open and close buttons, which stay in the page out of sight.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

MARK_FILE = Path(__file__).resolve().parent.parent / "assets" / "roundup-mark.svg"


# The drawing's bounds in the file's 128 x 128 grid (x, y, width, height), tile and ground shadow left out:
# the top bar's view box, so the picture fills its box. ui.py sizes the box from ART_RATIO.
ART_BOX = (9, 1, 110, 113)
ART_RATIO = ART_BOX[2] / ART_BOX[3]
# The raised arm is navy, drawn over the tile's lighter top; on the bar's own navy it would vanish, so there it
# takes the light blue of the calendar's top row.
BAR_ARM = "#CFDDEA"


def _inline_mark(svg: str) -> str:
    """The file's drawing for the top bar, beside the word "Roundup": no tile, no ground shadow, the raised arm
    light, the view box cropped to the drawing. Decorative (the word says it), so no title, comments or
    label, and one line. Its own width and height hold its size until the page's styles arrive."""
    svg = re.sub(r"<!--.*?-->|<title>.*?</title>|<defs>.*?</defs>", "", svg, flags=re.S)
    svg = re.sub(r'<\w+ class="rb-(?:tile|ground)"[^>]*/>', "", svg)
    svg = re.sub(r'(<path class="rb-arm"[^>]*?) stroke="#003C69"', rf'\1 stroke="{BAR_ARM}"', svg)
    x, y, w, h = ART_BOX
    svg = re.sub(r"<svg\b[^>]*>", f'<svg class="rb-mark" viewBox="{x} {y} {w} {h}" width="{w // 2}" '
                                   f'height="{h // 2}" aria-hidden="true" focusable="false">', svg, count=1)
    return re.sub(r">\s+<", "><", svg).strip()


MARK_SVG = _inline_mark(MARK_FILE.read_text(encoding="utf-8"))

# A sidebar glyph (a window with its left pane), as on a Mac or an iPad: the pane fills in while the menu is open.
MENU_SVG = (
    '<svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true" focusable="false" fill="none" '
    'stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
    '<rect class="rb-pane" x="3.6" y="5.1" width="5.6" height="13.8" rx="1.2" fill="currentColor" stroke="none"/>'
    '<rect x="2.9" y="4.4" width="18.2" height="15.2" rx="3.6"/><path d="M9.6 4.6v14.8"/>'
    '<path class="rb-pane-lines" d="M5.4 8.6h1.9M5.4 11.4h1.9"/></svg>')

WORDMARK = "Roundup"


def bar_html(logo_alt: str) -> str:
    return (f'<button id="rb-menu" type="button" aria-controls="stSidebar" aria-expanded="false" '
            f'aria-label="Open the menu">{MENU_SVG}</button>'
            f'<div class="rb-lockup"><img class="rb-nac" alt="{logo_alt}" src="" hidden>'
            f'<span class="rb-rule" aria-hidden="true"></span>{MARK_SVG}'
            f'<span class="rb-word">{WORDMARK}</span></div>')


def bar_script(logo_alt: str) -> str:
    """JavaScript for ui._theme_marker: build the bar once (after "Skip to the page", so it is the next
    Tab stop), keep the NAC logo picture in step with st.logo's, and keep the button's state in words."""
    return """
  function rbBar() {
    var D = document, bar = D.getElementById('rb-brand');
    if (!bar) {
      // Only once the bar's sizes are in the page (ui._frame_css): built before, the logo showed at its full size.
      if (!getComputedStyle(D.documentElement).getPropertyValue('--rb-logo').trim()) return;
      bar = D.createElement('div'); bar.id = 'rb-brand'; bar.setAttribute('role', 'banner');
      bar.innerHTML = %s;
      var skip = D.getElementById('rb-skip');
      D.body.insertBefore(bar, skip ? skip.nextSibling : D.body.firstChild);
      D.getElementById('rb-menu').addEventListener('click', function () {
        var sb = D.querySelector('[data-testid="stSidebar"]');
        var open = !!sb && sb.getAttribute('data-collapsed') === 'false';
        var btn = open ? D.querySelector('[data-testid="stSidebarCollapseButton"] button')
                       : D.querySelector('[data-testid="stExpandSidebarButton"]');
        if (btn) { btn.click(); rbSync(!open); }
      });
      // On a phone the open menu covers the page: a tap beside it folds it away, as an app's menu does.
      D.addEventListener('click', function (e) {
        if (window.innerWidth >= 768) return;
        var sb = D.querySelector('[data-testid="stSidebar"]');
        if (!sb || sb.getAttribute('data-collapsed') !== 'false') return;
        if (e.target.closest('[data-testid="stSidebar"], #rb-brand, [role="dialog"]')) return;
        var close = D.querySelector('[data-testid="stSidebarCollapseButton"] button');
        if (close) { close.click(); rbSync(false); }
      }, true);
    }
    var pic = D.querySelector('[data-testid="stHeaderLogo"], [data-testid="stSidebarLogo"]');
    var img = bar.querySelector('img.rb-nac');
    if (pic && img && img.getAttribute('src') !== pic.getAttribute('src')) {
      img.setAttribute('src', pic.getAttribute('src')); img.hidden = false;
    }
    var sb = D.querySelector('[data-testid="stSidebar"]');
    if (sb) rbSync(sb.getAttribute('data-collapsed') === 'false');
  }
  function rbSync(open) {
    var m = document.getElementById('rb-menu');
    if (!m || m.getAttribute('aria-expanded') === String(open)) return;
    m.setAttribute('aria-expanded', String(open));
    m.setAttribute('aria-label', open ? 'Close the menu' : 'Open the menu');
    document.documentElement.dataset.rbMenu = open ? 'open' : 'closed';
  }
""" % script_string(bar_html(logo_alt))


def script_string(text: str) -> str:
    """A JavaScript string literal for `text` that is safe inside st.html's <script>.

    st.html cleans its body with DOMPurify, which deletes a whole <script> whose text looks like markup
    ("<" then a letter, "/" or "!"). A tag in a string would do that, and the script would never run.
    "\\u003c" is the same "<" to JavaScript without looking like a tag."""
    return json.dumps(text).replace("<", "\\u003c")
