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
or 18.7px bold). In this app orange is used for borders, icons and alert stripes, not for small text
or button labels.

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

- **Header:** solid navy bar with the white logo at left (mountain mark plus stacked "NATIONAL ABILITY CENTER").
- **Buttons:** orange fill, white uppercase Futura bold, 8px corner radius, no shadow.
- **Headlines:** two-line pairing, with a bold navy Futura line over a lighter serif line in orange.
- **Photography:** full-bleed, bright outdoor action shots (sit-skiing, Nordic, Park City mountains).
- **Voice:** warm, confident and active. Examples: "Experiences that stick with you long after you hang up
  the gear." "Explore 20+ Programs." "Join the Adaptive Nation." Footer: "1000 Ability Way, Park City, UT 84060".

## Logo

- The app shows `assets/nac_logo.png` on white. Don't stretch it, add effects, box it or redraw it.
- The website header uses a white (reversed) SVG for the navy bar. For this app's white header you need
  the full-color version from NAC marketing. If the file is missing, the header shows "National Ability
  Center" in navy text.
