"""Roundup's own mark and the top bar that carries it beside NAC's logo.

The mark (assets/roundup-mark.svg, and assets/roundup-icon.png for the browser tab): one calendar with a
loop thrown around it, every program's schedule rounded up in one place. NAC navy tile, an orange loop,
a white calendar with today's dot in orange. Keep MARK_SVG and the file the same.

The top bar (`bar_script`): one bar across the whole window, above the sidebar. At its left, always in the
same place, the menu button and the lockup "NAC logo | mark Roundup". The sidebar glides in under the bar
(CSS in ui.inject_css), so nothing in the bar moves when the menu opens or closes. The menu button works
Streamlit's own open and close buttons, which stay in the page out of sight.
"""
from __future__ import annotations

import json

MARK_SVG = (
    '<svg class="rb-mark" viewBox="0 0 64 64" aria-hidden="true" focusable="false">'
    '<defs><linearGradient id="rbMarkBg" x1="0" y1="0" x2="0" y2="1">'
    '<stop offset="0" stop-color="#1B6098"/><stop offset="1" stop-color="#003C69"/></linearGradient></defs>'
    '<path d="M32 0C54.4 0 64 9.6 64 32S54.4 64 32 64 0 54.4 0 32 9.6 0 32 0Z" fill="url(#rbMarkBg)"/>'
    '<path d="M8.5 33A23.5 9.5 0 0 1 55.5 33" transform="rotate(-18 32 33)" fill="none" stroke="#E8782E" '
    'stroke-width="3.4" stroke-linecap="round"/>'
    '<rect x="19.5" y="17.5" width="25" height="25" rx="5" fill="#FFFFFF"/>'
    '<path d="M19.5 22.5a5 5 0 0 1 5-5h15a5 5 0 0 1 5 5v3h-25z" fill="#CFDDEA"/>'
    '<circle cx="26.25" cy="30.5" r="1.6" fill="#5C7A96"/><circle cx="32" cy="30.5" r="1.6" fill="#5C7A96"/>'
    '<circle cx="37.75" cy="30.5" r="1.6" fill="#E8782E"/><circle cx="26.25" cy="36.75" r="1.6" fill="#5C7A96"/>'
    '<circle cx="32" cy="36.75" r="1.6" fill="#5C7A96"/><circle cx="37.75" cy="36.75" r="1.6" fill="#5C7A96"/>'
    '<path d="M55.5 33A23.5 9.5 0 0 1 8.5 33" transform="rotate(-18 32 33)" fill="none" stroke="#E8782E" '
    'stroke-width="3.4" stroke-linecap="round"/></svg>')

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
