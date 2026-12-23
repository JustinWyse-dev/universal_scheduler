# NAC branding notes

Sources: the NAC Brand Style Guide (rules from the project brief) and what nationalabilitycenter.org
actually uses, checked in the browser on Dec 7, 2026. Where they differ, the **style guide wins** and
the website is noted for reference.

## Colors

| Role | Value | Guide | Website |
|---|---|---|---|
| Primary | Navy `#003C69` | ✔ primary | Most-used color: header bar, headings, links |
| Secondary | Duct Tape Grey `#5F6063` | ✔ secondary | — |
| Accent | Moab Orange `#C75B12` | Accent only, sparingly, never a tint | Uses `#C75B23` for buttons (Register, Volunteer, Donate) and the second line of headlines |
| Secondary | Splore Green `#718F40` | Suits Adventure | — |
| Body text | `#1E1E1E` (site) / `#111111` (app) | — | Paragraphs |
| Tints | Navy and grey tints only | ✔ | Navy at 5% and 11% as backgrounds |

**Contrast note:** white on Moab Orange is about 4.3:1, which passes WCAG AA only for large text (24px,
or 18.7px bold). In this app orange is used for the borders, icons and stripes of what needs people (and the
thin rule under the top bar), not for small text or button labels.

## Calendar colors

Calendars share seven color families (`CALENDAR_FAMILIES` in `roundup/config.py`). The color says what
kind of thing an event is, and the calendar name, shown on every event, says which one. People can tell
about six or seven colors apart at a glance, so seventeen separate calendar colors stopped helping.

| Family | Calendars | Light | Dark |
|---|---|---|---|
| Rec | Rec | `#8E1B5C` | `#A44883` |
| Ski, snowboard & competition | Ski & Snowboard, Competition | `#015591` (navy, one step lighter) | `#1E66C2` |
| Adventure & rafting | Adventure, Moab Rafting | `#829E58` (Splore Green, one step lighter) | `#34893B` |
| Equestrian | Equestrian | `#804810` | `#B19F3C` |
| Camps, community & groups | Camps, Community, SLC School District, Groups & Military, Group estimates | `#7368D4` | `#9087F6` |
| Lodge, vehicles & people | Lodge, Vehicles, Volunteers, Interns, On duty & time off | `#028A9B` | `#38AAB3` |
| Other | Anything no rule places | Duct Tape Grey `#5F6063` | `#9A9B9E` |

How they were picked (and what `tests/test_branding.py` checks):

- **Any two families look different**, because any two calendars can sit side by side: at least 15 apart
  for full color vision and 8 apart for red- or green-blind vision (OKLab distance x100, color blindness
  simulated with Machado et al. 2009).
- **Nothing looks like Moab Orange**, which means "needs people" and nothing else (a conflict has its own
  look; today, the page you're on and something due are navy). That is why Equestrian turns from
  saddle brown to gold in dark mode: a brown light enough to see on a dark page looks orange.
- **Contrast:** stripes and checkboxes are at least 3:1 against the page; event text is at least 4.5:1 on
  the tint behind it.
- Dark mode has its own steps, checked against the dark page and card colors, not a flipped copy.
- Status never relies on color: holds and requests are striped and dashed, estimates dotted, cancelled
  struck through, and each carries a word or icon.
- **"✎ Changed in Roundup"** marks a booking a published Roundup plan changed (`theme.CHANGED`, `ui.CHANGED_LABEL`):
  navy words (the heading color, `--rb-heading`) on a navy tint, always the icon plus the words, never orange. On
  a red, orange or cancelled card it takes the card's own text color. A draft keeps its own look, dotted and
  "✎ Draft". `tests/test_branding.py` checks its contrast in light, dark and both high-contrast themes.

To add a calendar, give it an existing family. A new family needs a color that passes those tests in
both modes; past seven, fold into the nearest family instead.

## Accessibility settings

The **Accessibility & display** panel (Home and the sidebar) can change the look; the brand rules still
hold under every setting. What `tests/test_access.py` checks:

- **High contrast** swaps the page colors for `LIGHT_HC` / `DARK_HC` in `roundup/ui.py`: text at least
  7:1 against the page and cards (WCAG AAA), borders and accents at least 3:1. Light mode uses black text
  and a deeper navy (`#002A4A`) for headings and links; dark mode white text on black with a pale blue
  (`#CDE3F7`). Calendar events become white (or black) cards with black (or white) text, and the calendar
  color moves to a 2px border with a 6px stripe, so identity still never rests on a tint. Moab Orange
  stays the "needs people" color (`#E07A2E` on black, for 3:1). The same palette turns on by itself when the
  device asks for more contrast (`prefers-contrast: more`).
- **Windows contrast themes** (`forced-colors`): the browser picks every color; cards, chips and status
  labels keep a 1px border in the system text color so they stay visible.
- **Easier-to-read font** replaces Futura/Jost and Lato with Atkinson Hyperlegible (Google Fonts, free),
  drawn for low-vision readers, with wider letter, word and line spacing and no all-capitals
  (navigation and buttons drop their uppercase too). Icons keep their own font.
- **Text size** scales the page from the browser's own size (125% or 150%), so it adds to the reader's
  zoom instead of replacing it. Charts and the calendar frame scale with it.

## Type

| Use | Guide | Website | App |
|---|---|---|---|
| Headings | Futura Bold | Futura PT via Adobe Fonts (`futura-100`, 700) | `Futura PT` → `Futura` → **Jost** (Google Fonts) |
| Navigation, buttons | — | Futura PT 600–700, UPPERCASE | Same stack, uppercase, 600 |
| Body | Gandhi Sans | Georgia (serif) | `Gandhi Sans` → **Lato** |
| Headline accent | — | Georgia, orange, large ("long after you hang up the gear.") | Not used (keeps the app calm) |

Adobe Fonts (Typekit) needs an NAC license and kit, so the app falls back to Jost, a free
geometric font close to Futura.

## Components seen on the site

- **Header:** solid navy bar with the white logo at left (mountain mark plus stacked "NATIONAL ABILITY CENTER")
  and white, bold, uppercase menu words. The app's top bar follows it (see Logo).
- **Buttons:** orange fill, white uppercase Futura bold, 8px corner radius, no shadow.
- **Headlines:** two-line pairing, with a bold navy Futura line over a lighter serif line in orange.
- **Photography:** full-bleed, bright outdoor action shots (sit-skiing, Nordic, Park City mountains).
- **Voice:** warm, confident and active. Examples: "Experiences that stick with you long after you hang up
  the gear." "Explore 20+ Programs." "Join the Adaptive Nation." Footer: "1000 Ability Way, Park City, UT 84060".

## Logo

- From nationalabilitycenter.org (Dec 8, 2026): the header's white logo (SVG), rendered to
  `assets/nac-logo-white.png` at three times its display size, and the site's browser-tab icon,
  `assets/nac-icon.png` (192x192). Both are in the public repo, as they are on the public website.
- The app copies the website's header: a navy bar across the top in every mode (light, dark, high
  contrast) with the white logo at left, menu words in white bold capitals, and a thin Moab Orange rule
  under it. White on navy is about 11:1. The bar is sized in pixels (68px, 60px on phones) so larger
  text doesn't make it eat the screen; the menu words still grow. When the sidebar is open, the logo
  moves to its top strip, which is navy too.
- The logo is never shown on a light background: it's white. Don't stretch it, add effects, box it or
  redraw it. For a full-color version on white, ask NAC marketing.
- Roundup's own mark (`assets/roundup-mark.svg`: a calendar in a cowboy hat riding a bucking bronco and
  swinging a lasso overhead) follows NAC's logo after a thin white rule, then the word "Roundup". In the bar
  it is the drawing alone, with no tile and no border, straight on the navy as NAC's logo is, 58px tall
  (50px on phones) so the horse, the calendar, the hat and the lasso can be seen. Under 400px both logos and
  the word get smaller (NAC's logo 34px, 28px under 340px); NAC's logo is never left out (it used to be hidden
  at 380px and under). The roping arm, navy on the
  tile, is light blue there; the rope is white on both. The horse's tail is one plume, so at bar size it
  can't be taken for a hand (the owner's ask, Dec 21, 2026). The browser tab's Roundup icon
  (`assets/roundup-icon.png`, 192px) keeps the navy tile; redraw it from the SVG when the mark changes.
- After the logos, a thin rule and a live corner: the time over the date (on Utah's clock), then Park City's
  weather, an icon and the temperature over "Park City", from the National Weather Service's hourly forecast.
  White on the navy, in pixels like the word "Roundup". Under 1100px only the time and the temperature; on a
  phone none of it, as the phone's own status bar has the time.
- The browser tab uses the icon (`page_icon`). If a logo file is missing, the page header shows
  "National Ability Center" in navy text instead.

## Barn cat easter eggs

- While a page loads, the barn cat (a black pixel-art cat in a tan cowboy hat, `brand.BARN_CAT_SVG`) runs along
  the orange line under the top bar. With less motion, and on paper, the line stays still and the cat stays away.
- It also sits still in five places (`roundup/barncat.py`). Each place always shows the same pose:
  - Home's To do with nothing left in it: napping, its hat slid over its eyes.
  - Find when nothing matches: nose to the ground, paw prints ahead.
  - A page closed to the role: sitting up, tipping its hat.
  - A page that couldn't load: standing, with its lasso.
  - The end of About the data: curled up asleep.
- At most one a page, on a line of its own, centered under the words, at most 48 x 27 pixels. Its colors are
  the running cat's own, inside the drawing; the page's styles add none, and no orange. It never moves, can't be
  clicked or selected, and says nothing to a screen reader (`alt=""`, `aria-hidden`).
- Never on the TV boards, the sign-in refusals, Prepare files, exports, import files or a printed page.
- On for every role in both modes. `ROUNDUP_BARN_CAT_EGGS=0` where Roundup runs turns them off; About the data's
  "For the Roundup administrator" box says whether they're on.
- The barn cat's name is never written: in every file, comment, commit and test it is "the barn cat".
