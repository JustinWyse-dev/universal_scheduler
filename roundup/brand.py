"""Roundup's own mark and the top bar that carries it beside NAC's logo.

The mark (assets/roundup-mark.svg, and assets/roundup-icon.png for the browser tab): a calendar in a
cowboy hat riding a bucking bronco and swinging a lasso, every program's schedule rounded up in one place.
NAC navy tile, a white horse with one plume of a tail, a white rope, an orange hat, today's dot in orange.
MARK_SVG is read from the file, so there is one copy; redraw the PNG from the SVG when the mark changes. In
the top bar the drawing has no tile and no border: it sits straight on the navy, as NAC's own logo does,
nearly as tall as the bar, so the horse, the calendar, the hat and the lasso can be seen.

The top bar (`bar_script`): one bar across the whole window, above the sidebar. At its left, always in the
same place, the menu button and the lockup "NAC logo | mark Roundup". The sidebar glides in under the bar
(CSS in ui.inject_css), so nothing in the bar moves when the menu opens or closes. The menu button works
Streamlit's own open and close buttons, which stay in the page out of sight.

The barn cat (`BARN_CAT_SVG`, `barn_cat_uri`): while a page loads, a black barn cat in a cowboy hat runs along
the orange line under the bar, drawing the line out behind it (ui._frame_css moves it). An original pixel drawing.
Its five still poses, each in one fixed spot, are roundup/barncat.py's.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import quote

from . import icons

MARK_FILE = Path(__file__).resolve().parent.parent / "assets" / "roundup-mark.svg"


# The drawing's bounds in the file's 128 x 128 grid (x, y, width, height), tile and ground shadow left out:
# the top bar's view box, so the picture fills its box. ui.py sizes the box from ART_RATIO. The drawing runs
# from about x 14.4 (the tail) to 112.4 (the muzzle) and y 4.1 (the top of the lasso's loop) to 113.8 (the front
# hooves); the box leaves a unit or more clear on every side, so no edge loses its soft rim.
ART_BOX = (13, 3, 101, 112)
ART_RATIO = ART_BOX[2] / ART_BOX[3]
# The roping arm is navy, drawn over the tile's lighter top; on the bar's own navy it would vanish, so there it
# takes the light blue of the calendar's top row. The rope (rb-rope) is white, so it shows there as it is.
BAR_ARM = "#CFDDEA"


def _inline_mark(svg: str) -> str:
    """The file's drawing for the top bar, beside the word "Roundup": no tile, no ground shadow, the roping arm
    light (the rope is white already), the view box cropped to the drawing. Decorative (the word says it), so no
    title, comments or label, and one line. Its own width and height hold its size until the page's styles
    arrive."""
    svg = re.sub(r"<!--.*?-->|<title>.*?</title>|<defs>.*?</defs>", "", svg, flags=re.S)
    svg = re.sub(r'<\w+ class="rb-(?:tile|ground)"[^>]*/>', "", svg)
    svg = re.sub(r'(<path class="rb-arm"[^>]*?) stroke="#003C69"', rf'\1 stroke="{BAR_ARM}"', svg)
    x, y, w, h = ART_BOX
    svg = re.sub(r"<svg\b[^>]*>", f'<svg class="rb-mark" viewBox="{x} {y} {w} {h}" width="{w // 2}" '
                                   f'height="{h // 2}" aria-hidden="true" focusable="false">', svg, count=1)
    return re.sub(r">\s+<", "><", svg).strip()


MARK_SVG = _inline_mark(MARK_FILE.read_text(encoding="utf-8"))

# The barn cat, seen from the side and running right, its face turned to us: black with a cream outline so it shows
# on the bar's navy, amber eyes, whiskers, a pink nose and inner ears, its tail up, and a tan cowboy hat whose band
# is the mark's own band color. Pixel art, one character per pixel ("." is clear), BARN_CAT_PX screen pixels to a
# pixel. The four steps of its run, two side by side in each block: A, legs stretched fore and aft and a puff of
# dust kicked up behind; B, legs passing under, tail swung back; C, legs gathered; D, passing again, tail forward.
BARN_CAT_COLORS = {
    "O": "#FDF3E1",  # the outline, cream
    "K": "#141414",  # the cat, black
    "Y": "#F7B32B",  # its eyes, amber
    "N": "#F29CB0",  # its nose and the inside of its ears
    "w": "#D9D4CC",  # its whiskers
    "T": "#D8AE74",  # the hat, tan
    "L": "#EDCB95",  # the crown's lit side
    "t": "#A8784A",  # the crown's crease and shade
    "B": "#8A3D0C",  # the band (the mark's)
    "d": "#E6DED2",  # dust
    "e": "#B8AE9F",  # the dust's shade
}
_BARN_CAT_ART = ((
    "......................TtT......... ......................TtT.........",
    "....OO...........OO..LTtTT..OO.... ...OO............OO..LTtTT..OO....",
    "...OKKO..........OKO.LTTTt.OKO.... ..OKKO...........OKO.LTTTt.OKO....",
    "...OKO.........TTOKNOBBBBBONKOTT.. ..OKO..........TTOKNOBBBBBONKOTT..",
    "...OKO.........TTTTTTTTTTTTTTTTT.. ...OKO.........TTTTTTTTTTTTTTTTT..",
    "....OKO..........OKKKKKKKKKKKO.... ....OKO..........OKKKKKKKKKKKO....",
    ".....OKO.........OKKKKKKKKKKKO.... .....OKO.........OKKKKKKKKKKKO....",
    "......OKOOOOOOOOOOKYYKKKKKYYKO.... ......OKOOOOOOOOOOKYYKKKKKYYKO....",
    ".......OKKKKKKKKKOKYKKKKKKYKKO.... .......OKKKKKKKKKOKYKKKKKKYKKO....",
    ".......OKKKKKKKKKOKKKKKNKKKKKOwww. .......OKKKKKKKKKOKKKKKNKKKKKOwww.",
    ".......OKKKKKKKKKOKKKKOKOKKKKO.... .......OKKKKKKKKKOKKKKOKOKKKKO....",
    ".......OKKKKKKKKKOKKKKKKKKKKKOwww. .......OKKKKKKKKKOKKKKKKKKKKKOwww.",
    ".......OKKKKKKKKKKOKKKKKKKKKO..... .......OKKKKKKKKKKOKKKKKKKKKO.....",
    "........OKKKKKKKKKKOOOOOOOOO...... ........OKKKKKKKKKKOOOOOOOOO......",
    "......OKKOKKOOOOOOOKKOKKO......... .......OKKOKKOOOOOKKOKKO..........",
    "......OKKOKKO.....OKKOKKO......... .......OKKOKKO...OKKOKKO..........",
    ".....dOKKOKKO.....OKKOKKO......... ...d...OKKOKKO...OKKOKKO..........",
    "....deeOO.OO.......OO.OO.......... ..ded...OO.OO.....OO.OO...........",
), (
    "......................TtT......... ......................TtT.........",
    "....OO...........OO..LTtTT..OO.... .....OO..........OO..LTtTT..OO....",
    "...OKKO..........OKO.LTTTt.OKO.... ....OKKO.........OKO.LTTTt.OKO....",
    "...OKO.........TTOKNOBBBBBONKOTT.. ....OKO........TTOKNOBBBBBONKOTT..",
    "...OKO.........TTTTTTTTTTTTTTTTT.. ....OKO........TTTTTTTTTTTTTTTTT..",
    "....OKO..........OKKKKKKKKKKKO.... ....OKO..........OKKKKKKKKKKKO....",
    ".....OKO.........OKKKKKKKKKKKO.... .....OKO.........OKKKKKKKKKKKO....",
    "......OKOOOOOOOOOOKYYKKKKKYYKO.... ......OKOOOOOOOOOOKYYKKKKKYYKO....",
    ".......OKKKKKKKKKOKYKKKKKKYKKO.... .......OKKKKKKKKKOKYKKKKKKYKKO....",
    ".......OKKKKKKKKKOKKKKKNKKKKKOwww. .......OKKKKKKKKKOKKKKKNKKKKKOwww.",
    ".......OKKKKKKKKKOKKKKOKOKKKKO.... .......OKKKKKKKKKOKKKKOKOKKKKO....",
    ".......OKKKKKKKKKOKKKKKKKKKKKOwww. .......OKKKKKKKKKOKKKKKKKKKKKOwww.",
    ".......OKKKKKKKKKKOKKKKKKKKKO..... .......OKKKKKKKKKKOKKKKKKKKKO.....",
    "........OKKKKKKKKKKOOOOOOOOO...... ........OKKKKKKKKKKOOOOOOOOO......",
    "........OKKOKKOOOKKOKKO........... .......OKKOKKOOOOOKKOKKO..........",
    "........OKKOKKO.OKKOKKO........... .......OKKOKKO...OKKOKKO..........",
    "........OKKOKKO.OKKOKKO........... .......OKKOKKO...OKKOKKO..........",
    ".dd......OO.OO...OO.OO............ ........OO.OO.....OO.OO...........",
))
BARN_CAT_FRAMES = tuple(tuple(row.split(" ")[k] for row in block) for block in _BARN_CAT_ART for k in (0, 1))
BARN_CAT_SIZE = (len(BARN_CAT_FRAMES[0][0]), len(BARN_CAT_FRAMES[0]))  # one frame, in pixels: 34 x 18
# Screen pixels to a pixel: a cat 51 x 27 pixels, standing in the bar on its line (owner, Dec 22: a touch smaller
# than 2's 68 x 36). Each frame and each step of the run comes out a whole number of screen pixels.
BARN_CAT_PX = 1.5
# Where the line ends under the cat, in pixels from the frame's left edge: just past its front paws in every step
# (they reach to x 24), so all four paws run on it.
BARN_CAT_PAWS = 25


def _strokes(rows) -> dict[str, str]:
    """Each color's runs of pixels as path data: a stroke one pixel wide along each run (the sprite's view box starts
    half a pixel up, so a stroke at y fills row y), moving to the next run absolutely or relatively, whichever is
    shorter. Commas, not spaces, so the data URI needs no escapes for them."""
    paths: dict[str, list[str]] = {}
    pen: dict[str, tuple[int, int]] = {}
    for y, row in enumerate(rows):
        for run in re.finditer(r"([^.])\1*", row):
            ch, x, n = run.group(1), run.start(), len(run.group(0))
            move = f"M{x},{y}"
            if ch in pen:
                move = min(move, f"m{x - pen[ch][0]},{y - pen[ch][1]}", key=len)
            paths.setdefault(ch, []).append(f"{move}h{n}")
            pen[ch] = (x + n, y)
    return {ch: "".join(parts) for ch, parts in paths.items()}


def _pixel_sprite(frames, colors: dict[str, str], px: float) -> str:
    """The frames side by side in one SVG, drawn crisp, one path per color: what every frame shares is drawn once
    and placed in each (<use>); what changes from step to step is drawn where it is. Its size is in whole screen
    pixels when px makes them whole ("204", never "204.0")."""
    w, h, n = len(frames[0][0]), len(frames[0]), len(frames)
    same = ["".join(c if all(f[y][x] == c for f in frames) else "." for x, c in enumerate(frames[0][y]))
            for y in range(h)]
    steps = ["".join("".join("." if s != "." else c for s, c in zip(same[y], f[y])) for f in frames)
             for y in range(h)]

    def paths(rows):
        return "".join(f"<path stroke='{colors[ch]}' d='{d}'/>" for ch, d in _strokes(rows).items())
    places = "".join(f"<use href='#c' x='{k * w}'/>" for k in range(n))
    return (f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 -.5 {w * n} {h}' width='{w * n * px:g}' "
            f"height='{h * px:g}' shape-rendering='crispEdges'><defs><g id='c'>{paths(same)}</g></defs>{places}"
            f"{paths(steps)}</svg>")


BARN_CAT_SVG = _pixel_sprite(BARN_CAT_FRAMES, BARN_CAT_COLORS, BARN_CAT_PX)


def svg_data_uri(svg: str) -> str:
    """An SVG as a data URI, for a CSS url("") or an <img>'s src: percent-encoded, so it holds no "#", quote, brace,
    semicolon or space that could end the rule or the attribute it sits in, or the URI itself."""
    return "data:image/svg+xml," + quote(svg, safe="/:=,")


def barn_cat_uri() -> str:
    """The barn cat's running sprite as a data URI (svg_data_uri). Its still poses are in roundup/barncat.py."""
    return svg_data_uri(BARN_CAT_SVG)


# A sidebar glyph (a window with its left pane), as on a Mac or an iPad: the pane fills in while the menu is open.
MENU_SVG = (
    '<svg viewBox="0 0 24 24" width="24" height="24" aria-hidden="true" focusable="false" fill="none" '
    'stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
    '<rect class="rb-pane" x="3.6" y="5.1" width="5.6" height="13.8" rx="1.2" fill="currentColor" stroke="none"/>'
    '<rect x="2.9" y="4.4" width="18.2" height="15.2" rx="3.6"/><path d="M9.6 4.6v14.8"/>'
    '<path class="rb-pane-lines" d="M5.4 8.6h1.9M5.4 11.4h1.9"/></svg>')

WORDMARK = "Roundup"

# The bar's live corner, after the two logos: the date and time on Utah's clock, and the weather in Park City.
# The weather is the National Weather Service's hourly forecast for Park City (api.weather.gov: free, no key,
# open to any site), looked up once (Dec 21, 2026) from https://api.weather.gov/points/40.6461,-111.4980.
# Each browser asks for it itself and keeps a reading WEATHER_MINUTES in its own storage, so Roundup's server
# still reads only files, and the request carries nothing about the person.
TIME_ZONE = "America/Denver"
WEATHER_PLACE = "Park City"
WEATHER_URL = "https://api.weather.gov/gridpoints/SLC/113,169/forecast/hourly"
WEATHER_PAGE = "https://forecast.weather.gov/MapClick.php?lat=40.6461&lon=-111.498"
WEATHER_MINUTES = 15
# The forecast's words -> an icon (icons.ICONS). The first match wins, so storms, snow and rain come before
# clouds, and "partly" before "cloud". Words that match nothing show a thermometer.
WEATHER_WORDS = (("thunder", "wx-storm"), ("snow", "wx-snow"), ("flurr", "wx-snow"), ("blizzard", "wx-snow"),
                 ("sleet", "wx-snow"), ("rain", "wx-rain"), ("shower", "wx-rain"), ("drizzle", "wx-rain"),
                 ("fog", "wx-fog"), ("haze", "wx-fog"), ("smoke", "wx-fog"), ("partly", "wx-partly"),
                 ("mostly sunny", "wx-partly"), ("mostly clear", "wx-partly"), ("cloud", "wx-cloud"),
                 ("overcast", "wx-cloud"), ("wind", "wx-wind"), ("breez", "wx-wind"), ("sunny", "wx-clear"),
                 ("clear", "wx-clear"), ("fair", "wx-clear"))


def now_html(show_date: bool = True) -> str:
    """The bar's live corner, filled in by the page script (bar_script). The weather stays hidden until a
    reading arrives, and its link opens the forecast in a new tab. Then the header's words (Data as of, Viewing as:
    ui.header), copied into rb-meta-slot from the page on every run (rbMeta). `show_date`: False leaves the clock's
    date out (rb-no-date), on a page whose h1 names the day; the page script keeps it in step with each page."""
    cls = "rb-now" if show_date else "rb-now rb-no-date"
    return (f'<div class="{cls}"><span class="rb-rule" aria-hidden="true"></span>'
            '<span class="rb-clock"><span class="rb-time"></span><span class="rb-date"></span></span>'
            f'<a class="rb-wx" href="{WEATHER_PAGE}" target="_blank" rel="noopener noreferrer" hidden>'
            '<span class="rb-ms" aria-hidden="true"></span><span class="rb-wx-text"><span class="rb-temp"></span>'
            f'<span class="rb-place">{WEATHER_PLACE}</span></span></a><span class="rb-meta-slot"></span></div>')


def bar_html(logo_alt: str) -> str:
    return (f'<button id="rb-menu" type="button" aria-controls="stSidebar" aria-expanded="false" '
            f'aria-label="Open the menu">{MENU_SVG}</button>'
            f'<div class="rb-lockup"><img class="rb-nac" alt="{logo_alt}" src="" hidden>'
            f'<span class="rb-rule" aria-hidden="true"></span>{MARK_SVG}'
            f'<span class="rb-word">{WORDMARK}</span></div>{now_html()}')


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
    rbNow();
    rbMeta();
  }
  // The header's words (ui.header): the page's hidden copy (rb-meta-src) into the corner, when they change; and the
  // clock's date left out on a page whose h1 names the day (its data-date, or a day_in_title mark in the page).
  function rbMeta() {
    var D = document, bar = D.getElementById('rb-brand');
    if (!bar) return;
    var slot = bar.querySelector('.rb-meta-slot'), box = bar.querySelector('.rb-now');
    var src = D.getElementById('rb-meta-src');
    var words = src ? (src.getAttribute('data-corner') || '') : '';
    if (slot && slot.rbWords !== words) { slot.innerHTML = words; slot.rbWords = words; }
    var main = D.querySelector('[data-testid="stMain"]');
    var noDate = (!!src && src.getAttribute('data-date') === '0') || !!(main && main.querySelector('.rb-day-in-title'));
    if (box && box.classList.contains('rb-no-date') !== noDate) box.classList.toggle('rb-no-date', noDate);
  }
  function rbSync(open) {
    var m = document.getElementById('rb-menu');
    if (!m || m.getAttribute('aria-expanded') === String(open)) return;
    m.setAttribute('aria-expanded', String(open));
    m.setAttribute('aria-label', open ? 'Close the menu' : 'Open the menu');
    document.documentElement.dataset.rbMenu = open ? 'open' : 'closed';
  }
""" % script_string(bar_html(logo_alt)) + now_script()


def now_script() -> str:
    """JavaScript for the bar's live corner: the clock every ten seconds, on Utah's clock wherever the screen is,
    and the weather every five minutes from the browser's own copy, asking the forecast again only when that
    copy is WEATHER_MINUTES old. If the forecast can't be had, the last reading stays up to three hours; after
    that the weather hides rather than show something stale."""
    glyphs = {k: v for k, v in icons.ICONS.items() if k.startswith("wx-")}
    return """
  function rbNow() {
    var box = document.querySelector('#rb-brand .rb-now');
    if (!box || box.dataset.on) return;
    box.dataset.on = '1';
    var tz = __TZ__, time = box.querySelector('.rb-time'), date = box.querySelector('.rb-date');
    var fTime = new Intl.DateTimeFormat('en-US', {timeZone: tz, hour: 'numeric', minute: '2-digit'});
    var fDate = new Intl.DateTimeFormat('en-US', {timeZone: tz, weekday: 'short', month: 'short', day: 'numeric'});
    var fSay = new Intl.DateTimeFormat('en-US', {timeZone: tz, weekday: 'long', month: 'long', day: 'numeric'});
    function tick() {
      var d = new Date(), t = fTime.format(d), day = fDate.format(d);
      if (time.textContent !== t) time.textContent = t;
      if (date.textContent !== day) { date.textContent = day; box.querySelector('.rb-clock').title = fSay.format(d); }
    }
    tick(); setInterval(tick, 10000);
    rbWeather(); setInterval(rbWeather, 300000);
  }
  function rbWeather() {
    var box = document.querySelector('#rb-brand .rb-wx');
    if (!box || window.__rbWx) return;
    var key = 'rb-weather', fresh = __MINUTES__ * 60000, saved = null;
    try { saved = JSON.parse(localStorage.getItem(key) || 'null'); } catch (e) { saved = null; }
    if (saved && Date.now() - saved.at < fresh) { rbShowWeather(box, saved); return; }
    window.__rbWx = true;
    fetch(__URL__).then(function (r) {
      if (!r.ok) throw new Error('weather ' + r.status);
      return r.json();
    }).then(function (j) {
      var now = Date.now(), ps = (j.properties || {}).periods || [], p = null;
      for (var i = 0; i < ps.length && !p; i++) if (Date.parse(ps[i].endTime) > now) p = ps[i];
      if (!p || typeof p.temperature !== 'number') throw new Error('no forecast');
      var w = {at: now, temp: p.temperature, unit: p.temperatureUnit || 'F', words: p.shortForecast || '', day: !!p.isDaytime};
      try { localStorage.setItem(key, JSON.stringify(w)); } catch (e) {}
      rbShowWeather(box, w);
    }).catch(function () {
      if (saved && Date.now() - saved.at < 3 * 3600000) rbShowWeather(box, saved); else box.hidden = true;
    }).then(function () { window.__rbWx = false; });
  }
  function rbShowWeather(box, w) {
    var words = String(w.words), low = words.toLowerCase(), pick = 'wx-temp', map = __WORDS__, glyph = __GLYPHS__;
    for (var i = 0; i < map.length; i++) if (low.indexOf(map[i][0]) !== -1) { pick = map[i][1]; break; }
    if (!w.day && glyph[pick + '-night']) pick += '-night';
    var temp = Math.round(w.temp) + '\u00b0' + w.unit;
    box.querySelector('.rb-ms').textContent = glyph[pick];
    box.querySelector('.rb-temp').textContent = temp;
    box.setAttribute('aria-label', __PLACE__ + ' weather: ' + temp + (words ? ', ' + words : '') +
      '. The National Weather Service forecast opens in a new tab.');
    box.title = __PLACE__ + (words ? ': ' + words : '') + ' (National Weather Service)';
    box.hidden = false;
  }
""".replace("__TZ__", script_string(TIME_ZONE)).replace("__MINUTES__", str(WEATHER_MINUTES)) \
        .replace("__URL__", script_string(WEATHER_URL)).replace("__PLACE__", script_string(WEATHER_PLACE)) \
        .replace("__WORDS__", script_string(WEATHER_WORDS)).replace("__GLYPHS__", script_string(glyphs))


def script_string(text) -> str:
    """A JavaScript literal for `text` (a string, or a list or dict of them) that is safe inside st.html's <script>.

    st.html cleans its body with DOMPurify, which deletes a whole <script> whose text looks like markup
    ("<" then a letter, "/" or "!"). A tag in a string would do that, and the script would never run.
    "\\u003c" is the same "<" to JavaScript without looking like a tag."""
    return json.dumps(text).replace("<", "\\u003c")
