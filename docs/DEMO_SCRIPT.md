# Demo script: a 15-minute walk-through

A route through Roundup for showing it to a team. It uses the **sample data only** (invented names,
invented groups), so it is safe on a projector and on the public demo at
https://nac-roundup-demo.streamlit.app. Every stop below is planted in the sample on purpose, so it is
there every time.

The sample's "today" is **Tue Dec 15, 2026**; its data covers Nov 30, 2026 to Jan 4, 2027.

**Switching roles.** There is no login in this draft. Pick a role under **View as** in the sidebar, or
add `?as=` to the address: `leadership`, `manager`, `staff`, `volunteers`, `lodge`, `groups` or
`display`. Each stop names the role to use.

**Picking a day.** Every page shares one day. Change it in the date box at the top of a page, or add
`&day=2026-12-12` to the address.

---

## 1. Home, as Leadership (2 minutes)

`/?as=leadership`

- The menu is in the sidebar, with each role's own pages first; everything else is under **More pages**.
- Point out **Data as of** in the line at the top: Roundup always says how fresh its picture is.
- Four numbers for the day: programs, people working, what still needs someone, conflicts.
- Beside the schedule, the three things that most need attention, each with a suggested fix: a horse
  that's out with the vet or farrier is still booked for a 3:00 PM lesson.
- The day is laid out in NAC's time blocks, so "is the 12:45 block full?" is one glance. An orange
  edge says in words what a block still needs. **Only what needs attention** hides everything else.
- **Tomorrow**, **Who's working** and **Vehicles & rooms** are tabs under the schedule: there when you
  want them, out of the way when you don't.

Say: Leadership sees the whole center and the problems, but changes nothing.

## 1b. Availability: asking, answering, approving (3 minutes)

`/team?as=manager`

- **Requests**: "Winter session availability" went to Recreation's instructors. The bar shows how many
  have sent theirs, how many wait for approval and how many haven't answered; **Who has answered** names
  them. **Ask for availability** sends a new request (dates and a due date); people see it on Home.
- **To approve**: an instructor's week waiting for a program manager. **Coverage** shows how many are
  free each morning, afternoon and evening, with gaps marked.
- Switch **Who** to **Volunteers**: the same, but volunteers are counted, never named, and the reminder
  list holds HandsOn Connect IDs only.
- Now `/my-availability?as=volunteer`: what a volunteer sees. Tick mornings, afternoons and evenings,
  add dates they can't make it, and send. A volunteer's answer needs no approval.

## 2. Equestrian: the sheet and GoMeddo side by side (3 minutes)

`/programs?cal=equestrian&as=manager&day=2026-12-08`

- **Day sheet** is the lesson sheet the barn already works from: instructor, rider initials, horse,
  arena. Riders are always initials, and volunteers are a count, never names.
- The **GoMeddo** column shows how each lesson reads in GoMeddo, with a word and an icon:
  ✓ Ready, ◐ Partly ready, ⚠ Needs work, ○ Open, ■ Unavailable.
- Open the **Sheet and GoMeddo** tab. On Dec 8 one lesson's end time differs by 15 minutes, there is
  an open slot in the evening (○ Open) and the arena is blocked early for footing (■ Unavailable).
- Change the day to **Dec 15** and open **Horses**: the horse that's out that day says "Out · vet or
  farrier", and the lesson it's still booked for is marked ⚠ "needs another horse".
- The same day, Conflicts lists 7 horses working in the Indoor Arena at 5:00 PM, over the arena's
  limit.

Say: Roundup doesn't replace the sheet or GoMeddo. It reads both and says where they disagree.

## 3. Conflicts, and approving an exception (3 minutes)

`/conflicts?as=manager`

- **Show** splits conflicts (must fix), checks (worth a look) and approved exceptions. Each item
  says what's wrong, the suggested fix, which rule it comes from and who may approve an exception.
- Set **Dates** to start on Dec 7 and pick **Approved**: on Dec 9, **Ellis Heron** is on
  *GF - Sample Veterans Retreat* and helps with *IC - Sample Scout Troop*. The rules catalog allows
  that, so it is listed as approved and never counted as a conflict.
- Back on **Conflicts**, find the Dec 16 evening program outside its time blocks and click
  **Approve as an exception**, with a reason. It moves to Approved and the count drops by one.
  **Withdraw** it to put it back. Every approval is logged.
- Switch to `?as=leadership`: the same list, with no Approve buttons. Only the role named as approver
  sees one.

Say: Some overlaps are fine. Saying so once, with a reason, keeps the list honest.

## 4. Open needs and volunteers, as the Volunteer team (2 minutes)

`/needs?as=volunteers`

- The page opens on the **Volunteers** tab for this role: bookings that still need volunteers, how
  many spots are open and how many fall within the next 3 days. Volunteers are counted, never named.
- Follow the link to **Prepare files**: Roundup drafts the HandsOn Connect file for a person to check
  and upload. It never posts anything itself.

## 5. Groups & Military: the plan against what's booked (2 minutes)

`/programs?cal=groups&as=groups`, then the **Plan vs reserved** tab.

- **Demo Adaptive Ski Week** needs more lodge rooms than are reserved.
- **Sample Military Family Camp** is in the plan but not booked in Salesforce yet.
- **Demo Adult Day Program** reads "Plan says 16, Salesforce's estimate 12".
- The **Lodge rooms by night** tab shows the same stays as rooms per night.

Say: The plan and the booking system usually drift apart quietly. Here the gap has a name and a date.

## 6. Lodge turnovers and shared equipment (1 minute)

- `/programs?cal=lodge&as=lodge&day=2026-12-12`, **Turnovers** tab: on **Sat Dec 12**, 5 rooms check
  out and housekeeping can turn 4. The cell says "1 over" with ⚠, not just a color.
- `/resources?as=manager&day=2026-12-12`, the **Shared equipment** section: on Dec 12, fat tire bikes
  are 8 needed at 12:45 PM, and there are 6.

## 7. The ski TV board (1 minute)

`/?board=ski-tv&day=2026-12-12`

- The upstairs screen: no menus, nothing to click, large type for reading across the room.
- Instructor names and rider initials only.

## 8. About the data (1 minute)

`/health?as=manager`

- **Rules Roundup checks**: every rule in plain words with its numbers (horses per arena, rooms
  housekeeping can turn, bikes in each pool), the overlaps that are allowed, and who approves an
  exception. The numbers live in one file (`roundup/rules_catalog.toml`), so changing one is a
  one-line edit.
- Values marked **TO CONFIRM** still need NAC sign-off. This is the list to agree on.

## Close: what it takes to go live

End on the go/no-go list in [SALESFORCE_CONNECT.md](SALESFORCE_CONNECT.md). Roundup reads
Salesforce with a read-only integration user that the Salesforce admin creates and controls. Until
that is set up, it runs on the snapshot files, and the public demo stays on sample data.

The "three doors" picture in [ARCHITECTURE.md](ARCHITECTURE.md) (GoMeddo for bookings, HandsOn Connect
for volunteers, Roundup for the whole picture) is a **proposal**, not an agreed plan.
