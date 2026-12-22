# How easy is Roundup for program managers? Eight tasks, before the fixes

Tested on Wednesday, December 16, 2026, on the frozen "before" build (commit d01e61c) in sample mode.
Sample mode uses invented names and bookings. The header said "Data as of Mon Dec 7, 7:00 AM · covers
Nov 30 – Jan 4, 2027". The app's "today" was the real date, Wed Dec 16, not Mon Dec 7.

Two commits reached the branch after this build (c8894b0 "My programs" and d36ab34 "no yellow"). They
weren't tested here. The "After" sections will show what they changed.

Each task starts on Home from the role link (for example `?as=manager`), the way a manager would bookmark
it. Program managers then picked their program under "Your program" in the menu. Desktop runs were at
1440×900 in light mode. Tasks 1, 2, 6 and 8 were repeated at 375×812 in phone emulation (touch screen,
Android browser).

How things were counted:

- **Clicks**: every click, tap, option picked or value typed counts 1. Opening a drop-down and picking
  from it is 2. Scrolling doesn't count; long phone pages are given in screens of scrolling instead.
- **Screens**: the distinct pages, tabs, pop-ups and panels you have to look at, Home included.
- **Time**: an estimate for a manager using Roundup for the first time, including reading and
  hesitating. Nobody was timed. Treat these as rough.
- **Speed**: measured in the browser, from a click until the app finished updating. Other people may
  have been using the same server at the same time, so treat these as rough too.

Names below come from the sample data and are invented. Roles are used where possible.

## Summary

| # | Task | Role | Clicks (desktop) | Screens | Est. time | Phone clicks | Verdict |
|---|------|------|------------------|---------|-----------|--------------|---------|
| 1 | Morning check: today and tomorrow covered? | Program manager (Recreation) | 3 | 3 | 75 s | 2 | Slow: the cards say "covered" when it isn't clear |
| 2 | Call-out: lessons affected and who can cover | Program manager (Recreation), Sat Dec 12 | 9 for the first lesson, 17 for all three | 5 | 3 min | 10 for the first, 18 for all three | Slow: the target was under 1 minute and under 5 clicks |
| 3 | Next week: lessons that need staff, horses or volunteers | Program manager (Equestrian) | 4 (10 to check next week by hand) | 7 | 2 min | not tested | Can't do: the session sheet stops Sat Dec 19 and nothing says so |
| 4 | Short volunteer shifts, any program, next two weeks | Volunteer team | 4 | 5 | 2.5 min | not tested | Slow: the main list leaves out 13 short ski spots |
| 5 | Where a day group of 12 fits next month | Group reservations | 11 per program | 4 | 2.5 min per program | not tested | Can't do: only Jan 1–4 can be checked |
| 6 | Tomorrow's ski grid: who's short, on flex, offsite | Program manager (Ski & Snowboard) | 5 | 3 | 75 s | 6 | Slow: "short" is clear; flex and offsite you hunt for |
| 7 | Nights that turn over the whole lodge | Lodge & operations | 6 to 8 | 4 | 2 min | not tested | Can't do directly: you work it out week by week |
| 8 | The whole day, every program, one screen | Leadership | 0 (1 for Timeline) | 1, with 2 screens of scrolling | 60 s | 0 (5.5 screens of scrolling) | Slow: no one-screen view that also shows problems |

## Speed and broken things

Speed:

- Opening any link (a bookmark or a reload) took 5.4 to 9.7 seconds before the page could be used. The
  heading alone took 4.3 to 4.9 seconds. Most of that was waiting for the server's first answers (3.6
  to 4.9 seconds). Asked again while the server was idle, the same check answered in under 10 ms, so
  the wait comes from starting a visit, or from other visits on the same server.
- Moving between pages inside the app: Open needs 0.3–0.6 s, Home 0.4–0.9 s, Calendar 0.7 s, Booking
  0.8–0.9 s, Program schedules 0.8–1.0 s, Staff & hours 0.5–1.0 s, Team availability 0.4–1.0 s,
  Assignments 0.9–1.2 s, Conflicts 1.6–1.9 s.
- Over 2 seconds: every first load; Booking the first time as Group reservations (3.0 s); Program
  schedules the first time as Lodge & operations (2.1 s). Conflicts comes close every time.

Broken or wrong:

- "Assign someone or something to this" in a lesson's Details opens Assignments, which says "Nothing
  needs a person or a horse Dec 12 – Dec 25". For a lesson whose instructor just called out, that's a
  dead end.
- Moving to another page drops `as=` from the address. Reloading or bookmarking that page then opens
  as Leadership.
- "Your program" isn't kept. Every visit to `?as=manager` opens as Recreation, and adding
  `&programs=equestrian` to the address doesn't change it.
- Typing a date straight into Find a time's date box garbled it ("1012027 / 16 / 2026"). The calendar
  picker works.
- Changing the week on the Equestrian page jumps back to the Day sheet tab. The Lodge page sometimes
  did the same.
- Seen once: after closing a pop-up, Home's date box went blank ("mm/dd/yyyy").
- Phone: the heading "Open needs · Saturday, December 12" runs off the right edge. On Home, the table's
  tool buttons sit on top of the "Vehicles & rooms" tab name.
- Plurals: "1 availability answers to approve" (Home), "1 vehicles in use" (Lodge Home).

## Task 1. Morning check (Program manager, Recreation)

"Is my program covered today and tomorrow? What's red or orange?"

### Before

**Path (desktop)**

1. Open `?as=manager`. Home opens on today for Recreation. Read the five cards: 11 programs, groups &
   lessons · 1 availability answers to approve · 0 have no instructor · 0 need more people · 8
   conflicts. (0 clicks)
2. The Needs attention panel shows 3 conflicts. Click "5 more on this day" for the rest. (1)
3. The timeline shows no status, so switch "Show the day as" to List. Each line now says ✓ Ready,
   ⚠︎ Conflict or ? Staffing unknown. (1)
4. The Tomorrow tab only says "Rec 7". Click "Open Thursday" to see tomorrow's cards: 7 · 0 · 0 · 0
   conflicts. (1)

**Counts**: 3 clicks, 3 screens, about 75 seconds (estimate). The fastest answer is 1 click ("Open
Thursday"), but it gives a false "all covered".

**Phone**: 2 taps ("5 more on this day", "Open Thursday"). List is already the default. Home is 3.7
screens long, and tomorrow's link is on the third screen. About 90 seconds.

**What's red or orange**: nothing on Home is red. Orange marks three things: the "1 availability
answers to approve" card (the loudest thing on the page, and the least urgent), the left edge of each
conflict in Needs attention, and a line on the timeline that marks "now" with no label. The 8
conflicts card only has a dashed outline. In the list, "⚠︎ Conflict" is a pale yellow tag. Timeline bars
are colored by calendar, not by status.

**Where I hesitated**

- "0 have no instructor" sits next to three lessons marked "? Staffing unknown" in the list. Which is
  true?
- The same session shows twice with different answers: "PB - Winter Session 1 · ✓ Ready" (from
  Outlook) and "Pickleball - Winter Session 1 · ? Staffing unknown · 6 of 8" (from Salesforce).
  Tomorrow has the same pair for Indoor Climbing.
- Needs attention says an instructor on today's Snowshoeing group ("SS - Sample Transition Program") has
  time off. The coverage cards don't count it, and the On duty panel says "Time off: No one".
- Are the 8 conflicts mine? Five are double-bookings of one room (MPR3), one is a van (V12) booked
  twice, one is that time off, and one is a Pickleball club in the evening block.

**Confusing, hidden or missing**

- Codes everywhere: SS (Snowshoeing), PB (Pickleball), IC (Indoor Climbing), PC ALL, MPR2, MPR3, V12,
  and "Rec" as a row name. The code key only appears inside a lesson's Details ("Teambuilding (TB)")
  and in the Program lists on Open needs and Booking.
- Timeline labels are cut to a few letters: "Ope…", "SS - Sampl…", "IC - Sampl…", "PB - Q.G.…".
- "Calendars · 1 of 3" today (Rec, Group estimates, On duty) but "1 of 1" tomorrow.
- Three conflict counts: 8 on the card, "Conflicts (37)" in the menu, and 12 conflicts plus 2 checks on
  the Conflicts page (today to Jan 4). None says what it counts.
- Home says 1 availability answer to approve; Team availability and Assignments say 3.

**Fix**

- Put a one-line answer at the top for today and for tomorrow: "Recreation today: 10 lessons · 7 ready
  · 3 staffing unknown · 1 instructor on time off · 8 conflicts." Each part opens its list.
- Show each session once. Fold a Salesforce offering into its Outlook event, as the ski sheet already
  does, and keep the more cautious status.
- Count "staffing unknown" and "instructor on time off" in the coverage cards.
- Make conflicts the loudest card (red edge, icon and the word "conflicts"). Make approvals plain.
- For managers, default to List, or put the status icon and word on each timeline bar. Label the "now"
  line.
- Say the scope with every count: "8 conflicts today in Recreation", "Conflicts (12 from today)".

### After

To be measured after the fixes.

## Task 2. Call-out (Program manager, Recreation, Sat Dec 12)

"An instructor calls out at 7:30 AM. Find the lessons affected and who could cover them." Target:
under a minute and fewer than 5 clicks.

Test case: the sample's instructor with three lessons that Saturday (Harper Cirque): a 10:30 AM
Teambuilding group with a second instructor, a 12:45 PM Fat Tire Biking group with a second instructor,
and a 5:15 PM Indoor Climbing lesson alone.

### Before

**Path (desktop), the shortest found**

1. Home on Sat Dec 12 (`&day=2026-12-12`, standing in for "today"). Click the "Who's working" tab. (1)
2. Tick the instructor's row. A pop-up lists their three lessons. (1)
3. Close the pop-up. (1)
4. Click Open needs in the menu, then its second tab, "Who's free". (2)
5. Time block: open the list and pick 10:30–11:45 AM. (2)
6. Program: open the list and pick Teambuilding (TB). The list shows 10 people who can teach it and
   are free then, with their hours this week. (2)
7. Repeat steps 5 and 6 for 12:45–2:00 PM / Fat Tire Biking and 5:15–6:30 PM / Indoor Climbing. (4
   each)

**Counts**: 9 clicks to the first cover list, 17 for all three lessons. 5 screens. About 3 minutes
(estimate), most of it spent finding "Who's free".

**Phone**: 10 taps to the first list (the menu hides behind the » button), 18 for all three. "Who's
working" is about 2.5 screens down Home. Tables show Name, Role and Department; the rest needs a
sideways swipe. About 4 minutes.

**Where I hesitated**

- Nothing on Home says "someone called out". The tool is the second tab of Open needs, and that page's
  first tab says nothing is open.
- The natural first tries fail:
  - A lesson's Details offers "Assign someone or something to this". It opens Assignments, which says
    nothing needs a person (dead end).
  - Staff & hours ignores the chosen day and shows the week of Dec 14.
  - Team availability → Coverage gives counts only (7, 6 and 0 free that Saturday), with no names and
    nothing to click.
- Who's free doesn't ask who called out. You look up their lessons on Home, then copy each time and
  program across by hand.

**Confusing, hidden or missing**

- Program starts as "Any program", so Ski & Snowboard instructors top the list for a Teambuilding group
  until you change it.
- The list has no "assign" button. Under it, the page tells this program manager that program managers
  "can assign someone in Roundup", but not where.
- Columns run off the right edge ("Just before" is cut off). One person shows with a first name only.
- On the Recreation view, On duty lists "On call: 2 ski flex instructors", which doesn't help here.
- On a phone, the page heading runs off the screen.

**Fix**

- Add "Someone called out" to Home and to each person's pop-up. Pick the person (or start from their
  row). Show each of their lessons that day, and beside each the qualified people free then, with the
  time and program already filled in, "already at work" first, and an "Assign (draft)" button.
- Make "Assign someone or something to this" open that same list for a staffed lesson.
- Link "Who's free" from Home's "Who's working" tab.

### After

To be measured after the fixes.

## Task 3. Next week (Program manager, Equestrian)

"Which lessons still need staff, horses or volunteers next week (Dec 21–27)?"

### Before

**Path (desktop)**

1. `?as=manager` opens as Recreation. "Your program": open the list, pick Equestrian. (2)
2. Open needs. It opens on "Next 7 days", which ends partway through next week. Pick "Next 14 days".
   (2)
   The list: 10 bookings need volunteers and 1 needs staff (a draft horse-schooling duty), all Dec
   16–19. 0 need a horse. Nothing after Sat Dec 19.
3. To check next week by hand: Program schedules (it opens on Equestrian), Week tab, next week. The
   page jumps back to Day sheet, so click Week again. (4)
   Next week shows only a team huddle and three Equine Assisted Learning groups.
4. Horses tab: all zeros. Volunteer spots tab: "The session sheet asks for no volunteers this week."
   (2)

**Counts**: 4 clicks to the needs list, 10 to check next week by hand. 7 screens. About 2 minutes
(estimate).

**Phone**: not tested.

**Why it can't be done**: the Equestrian session sheet in the sample covers Dec 8–19. Every view of
next week reads as "all covered" because there's nothing on it to check. Only the Day sheet hints at
it: "Nothing on the session sheet for Wednesday, December 23."

**Where I hesitated**

- Picking Equestrian again on every visit.
- "Next 7 days" doesn't reach the end of next week.
- Is next week really covered, or just empty?

**Confusing, hidden or missing**

- No note that the session sheet ends Dec 19.
- Changing the week resets the tab.
- "Volunteer spots" says "this week" while showing next week.
- The Day sheet's Volunteers column is cut off ("1 of 2 filled · Leader…").

**Fix**

- Say where the sheet stops, wherever an answer depends on it: "The session sheet ends Sat Dec 19.
  Later lessons, horses and volunteers aren't checked yet."
- Remember the program, in the address and in the browser.
- Add "Next week" as a range on Open needs. Keep the chosen tab when the week changes.

### After

To be measured after the fixes.

## Task 4. Volunteer coverage (Volunteer team)

"Which shifts in any program are short over the next two weeks?"

### Before

**Path (desktop)**

1. `?as=volunteers`. Home's "3 need more volunteers" card only opens a pop-up for today. Click Open
   needs instead. (1)
2. It opens on the Volunteers tab: "10 bookings need volunteers · 13 spots to fill · 10 within 3
   days". All ten are Equestrian lessons, Dec 16–19.
3. Ski & Snowboard's volunteer shifts aren't in that list. Open Program schedules (it opens on Ski &
   Snowboard). Its first tab mentions "4 volunteer spots short" tomorrow. (1)
4. Front of house tab: "11 spots short in the next two weeks" (3 on Thu Dec 17, 4 on Fri, 2 on Sat, 2
   on Sun). (1)
5. Back of house tab: "2 spots short" (lodge set-up on Thu Dec 17, equipment tuning on Mon Dec 21). (1)

**Counts**: 4 clicks, 5 screens, about 2.5 minutes (estimate), if you know the ski tabs exist. A
first-timer would likely stop at step 2 and miss 13 short ski spots.

**Phone**: not tested.

**Where I hesitated**

- The Volunteers list doesn't say what dates it covers.
- Where are the ski shifts? The Volunteers program page lists people, not gaps.

**Confusing, hidden or missing**

- Short volunteer spots live in three places: Open needs (lessons), Ski → Front of house, Ski → Back
  of house.
- Nothing after Dec 19 for Equestrian (the sheet ends), and the list doesn't say so.
- Abbreviations: "Needs 1 vol", "Vols 0/1".

**Fix**

- One list on Open needs → Volunteers: every short volunteer spot in every program for the next 14
  days, grouped by day, with the dates in its title. Include the ski front- and back-of-house shifts.
- Write "volunteer" and "volunteers" in full.

### After

To be measured after the fixes.

## Task 5. Find a time (Group reservations)

"Where can a day group of 12 fit next month without breaking a rule?"

### Before

**Path (desktop)**

1. `?as=groups`, then Booking. It opens on "Build a group schedule", with a sample draft already
   built. (1)
2. "Find a time" tab. (1)
3. Dates: open the calendar, go to January, pick Jan 1, pick Jan 4. (4)
4. Group size: click the box, type 12. (2)
5. Program: open the list, pick one. It starts on Indoor Climbing. (2)
6. "Find open times". (1)
   For Indoor Climbing, Jan 1–4: 22 open blocks, 2 blocked (each with a reason), 2 staff needed.

**Counts**: 11 clicks, 4 screens, about 2.5 minutes per program (estimate). It searches one program at
a time, so a group that wants three activities means three searches.

**Phone**: not tested.

**What the data's end does**: the data covers Nov 30 – Jan 4, so "next month" shrinks to four days,
Jan 1–4. The calendar greys out Jan 5–31 without saying why. It looks as if January is closed.

**Where I hesitated**

- The page opens on the other tab, with a "New group" draft that looks like a real booking.
- Why can't I pick January 15?

**Confusing, hidden or missing**

- New Year's Day and Sunday Jan 3 show as open, with 12 or more qualified staff free. Team
  availability says nobody is free on Sundays.
- "Build a group schedule" placed Pickleball on Fri Dec 25.
- The reasons are cut off, and Status shows "✕ Blocke…".
- "Challenge Course isn't offered in Winter (config)": "(config)" means nothing to a coordinator. (Done
  Dec 21, 2026: it reads "Challenge Course runs in Spring, Summer and Fall only.", and a group schedule
  leaves out an activity that doesn't run on its dates, with that line; Find a time and Sales say it in
  one line too.)
- Booking took 3.0 s to open the first time.

**Fix**

- For Group reservations, open Booking on Find a time.
- Add "Any program" and show the best open blocks across programs.
- Next to the dates: "Data ends Mon Jan 4. Later dates can't be checked yet."
- Mark holidays and closed days as closed, with the reason.
- Show each reason in full.

### After

To be measured after the fixes.

## Task 6. Tomorrow's ski grid (Program manager, Ski & Snowboard)

"Who's short, who's on flex, and what's offsite?"

### Before

**Path (desktop)**

1. `?as=manager`, then "Your program": open the list, pick Ski & Snowboard. (2)
2. Program schedules. The ski board opens on today and already says "Short the day after · Thu Dec 17:
   ! 4 volunteer spots short". (1)
3. Click "Thu 12/17". The board shows 6 lessons, 7 instructors on shift, 0 need an instructor, and
   Salesforce totals that match the sheet. (1)
4. Click "4 volunteer spots short" to see which: lift assist (AM), lodge set-up (all day), check-in
   desk (PM), equipment fitting (PM). (1)
5. Flex: a "Flex instructors" section at the bottom of the board, only on days that have flex.
   Thursday has none, and nothing says so. Offsite: only small text inside a lesson ("at Canyons" on
   Sat Dec 12). There is no count or filter.

**Counts**: 5 clicks, 3 screens, about 75 seconds (estimate). On a busy day like Sat Dec 12 (2 lessons
with no instructor, 2 instructors on call, 1 lesson at Canyons), finding flex and offsite means scanning
every cell.

**Phone**: 6 taps (the program choice is in the » menu). The board becomes stacked cards, 4.1 screens
long. About 2 minutes.

**Where I hesitated**

- The first tab is called "Today" while it shows Thursday.
- Is anyone on flex tomorrow? Is anything offsite?

**Confusing, hidden or missing**

- No summary of flex or offsite.
- Week at a glance uses letter codes (L, T, S, F, ·), with a key.
- The program has to be picked again on every visit.

**Fix**

- Add flex and offsite to the "Short" strip at the top: "On call: 2 (names)", "Offsite: 1 lesson at
  Canyons", or "No one on flex · nothing offsite".
- Rename the "Today" tab "Day". Add a "Tomorrow" button next to the day buttons.

### After

To be measured after the fixes.

## Task 7. Lodge turnovers (Lodge & operations)

"Which nights turn over the whole lodge?"

### Before

**Path (desktop)**

1. `?as=lodge`, then Program schedules. It opens on Ski & Snowboard (2.1 s). (1)
2. Click Lodge in the program list. (1)
3. Turnovers tab: this week, 2 rooms check out, no same-day turns, and housekeeping can turn 4 rooms a
   day. (1)
4. Next week, then Turnovers again if the page jumps back to Rooms by night, then next week again, to
   reach Jan 3. (3 to 5)

**Counts**: 6 to 8 clicks, 4 screens, about 2 minutes (estimate).

**Phone**: not tested.

**Answer in the sample**: no night turns over the whole lodge. This week 2 of the 9 rooms are booked
and 2 check out; the next weeks have 1 checkout each. The page never says "whole lodge". You compare
"Checking out" on Turnovers with "Booked 2 of 9" on Rooms by night, one week at a time.

**Confusing, hidden or missing**

- Program schedules opens on Ski & Snowboard for this role.
- The week arrows go past Jan 4, where the data ends, with no note.
- Lodge Home says "1 vehicles in use".

**Fix**

- Open Program schedules on Lodge for Lodge & operations.
- Flag a full turnover on the Turnovers row, and list the next turnover days across all dates, not
  week by week.
- Keep the chosen tab when the week changes.

### After

To be measured after the fixes.

## Task 8. The big picture (Leadership)

"The whole day, every program, on one screen."

### Before

**Path (desktop)**

1. `?as=leadership`. Home opens on "Time blocks": a grid with a row per calendar (Rec, Ski & Snowboard,
   Equestrian, Camps, SLC School District) and a column per time block. Problems are written in the
   cells ("Conflict:", "Needs 1 vol"). (0)
2. The grid is 1,237 px tall inside a 638 px scroll box, on a page 1,836 px tall: about 2 screens,
   plus a scroll inside a scroll. Each column is about 85 px wide, so words break mid-word ("Transiti
   on Progra m").
3. Timeline (1 click) fits every program on one screen, but bars are cut to a few letters and show no
   problems.

**Counts**: 0 clicks (1 for Timeline), 1 screen with 2 screens of scrolling, about 60 seconds
(estimate).

**Phone**: 0 taps. List is the default: 31 items, 5.5 screens. "Only what needs attention" (1 tap) cuts
it to 10 items and 3.8 screens, but hides the "Staffing unknown" items. Time blocks is 4.9 screens.
About 90 seconds.

**Where I hesitated**

- Which view is "the whole day"? Time blocks shows the problems; Timeline fits.
- The Needs attention panel takes the right third of the page and lists 9 items under a card that says
  8 conflicts (one is a "To check"). The menu says "Conflicts (47)".

**Confusing, hidden or missing**

- Group estimates start switched off ("Calendars · 8 of 10"), so likely group days aren't in the
  picture unless you turn them on.
- The orange card is "3 need more people"; conflicts get a dashed outline.
- Codes: SS, PB, IC, EAL, NS/SSH, PC ALL.

**Fix**

- Above the grid, one row per program in words and numbers ("Equestrian: 7 lessons · 3 need
  volunteers"), each opening its list. That row is the one screen.
- Give the grid the full width on the leadership view (move Needs attention below it), and stop
  breaking words.
- On the timeline, put the status icon and word in each bar's label.
- On a phone, show the per-program summary before the list.

### After

To be measured after the fixes.

## Friction to fix, most costly first

Cost = how often a week the friction is met × time lost each time. Both numbers are estimates. "Time
lost" is time beyond what a clear screen would take. The risk of a gap nobody sees is noted but not
priced.

Assumptions: 10 program managers each do a morning check on 5 days (50 checks a week). Nine of them
run a program other than Recreation, the default, and open Roundup about 1.5 times a day (about 70
visits that need the program picked again). 3 leaders look at the day on 5 days (15). Volunteer gaps
are checked about 10 times a week. A group coordinator runs about 5 searches a week and a lodge lead
checks turnovers about 5 times. The ski board is opened 7 days a week. About 1 call-out a day, 7 days
a week. About 100 visits a week start by opening a link.

| # | Friction | Page | Tasks | Times a week | Lost each time | Cost a week | Fix |
|---|----------|------|-------|--------------|----------------|-------------|-----|
| 1 | A call-out takes three pages, one lesson at a time, and nothing asks who called out. The Details "Assign" link is a dead end. | Home → Open needs → Who's free | 2 | 7 | 2.5 min | about 18 min, with lessons starting within hours | "Someone called out" on Home and in each person's pop-up: their lessons that day, each with the qualified people free then and an "Assign (draft)" button |
| 2 | Cards say "0 have no instructor" while lessons say "Staffing unknown". The same session shows twice (Outlook "Ready", Salesforce "Staffing unknown"). An instructor on time off only shows in the conflict list. | Home | 1, 8 | 65 | 15 s | about 16 min, plus missed gaps | Show each session once; count "staffing unknown" and "on time off" in the cards; one sentence per program. Done Dec 21, 2026: a "staff unknown" tile, "1 on time off" under No instructor, and one line per program under To do |
| 3 | Short volunteer spots live in three places. Open needs → Volunteers leaves out 13 short ski spots. | Open needs → Volunteers; Ski → Front of house, Back of house | 4 | 10 | 90 s | 15 min, plus missed shifts | One list of every short volunteer spot, every program, next 14 days, with the dates in its title |
| 4 | Tomorrow takes a second page. The Tomorrow tab only shows "Rec 7". | Home → Tomorrow tab | 1 | 50 | 15 s | about 13 min | Show tomorrow's coverage counts in the tab, or today and tomorrow side by side. Done Dec 21, 2026: the tab counts the next day as the tiles count today, then each program's line |
| 5 | "Your program" isn't kept, and page changes drop the role from the address, so a reload or bookmark opens as Leadership. | Menu, every page | 1, 3, 6 | 70 | 10 s | about 12 min, plus wrong views | Keep role and program in the address on every page (`?as=manager&program=equestrian`) and remember the last choice |
| 6 | "All clear" when the data simply stops: the Equestrian sheet ends Dec 19, Find a time greys out Jan 5–31 without a reason, Lodge weeks run past Jan 4. | Open needs, Equestrian, Booking, Lodge | 3, 4, 5, 7 | 15 | 45 s | about 11 min, plus wrong decisions | Say where each source stops, next to the answer: "The session sheet ends Sat Dec 19." |
| 7 | Every link takes 5.4–9.7 s to open. Conflicts takes 1.6–1.9 s; Booking 3.0 s the first time. | All | all | 100 | 5 s | about 8 min | Find why the server's first answers wait 3.6–4.9 s; load the data once for everyone; aim for under 2 s |
| 8 | Codes, abbreviations and cut-off labels: SS, PB, IC, AR, CY, FTB, SH, TB, EAL, NS/SSH, PC ALL, MPR3, V12, "Rec", "vol", "(config)"; timeline bars cut to "Ope…". | Home, Conflicts, Needs attention, Booking | 1, 2, 4, 8 | 100 | 5 s (more for new staff) | about 8 min | Program names in full with the code once in brackets ("Snowshoeing (SS)"); rooms and vans by name; labels that wrap instead of being cut |
| 9 | No one-screen day with problems. The time-block grid needs 2 screens and a scroll inside a scroll, and breaks words. Timeline fits but shows no problems. 4.9–5.5 screens on a phone. | Home (Leadership) | 8 | 15 | 30 s | about 7.5 min | A row per program in words above the grid; full width for the grid; no broken words. Done Dec 21, 2026, except the fit: at 1920x1080 the grid's last rows still need a scroll |
| 10 | Find a time opens on the other tab, searches one program at a time, cuts off its reasons and shows holidays and Sundays as open. Typed dates can garble. | Booking | 5 | 5 | 90 s | about 7.5 min | Open on Find a time; add "Any program"; show reasons in full; mark closed days |
| 11 | Signals and counts that disagree: orange goes to approvals and "need more people" while conflicts get a dashed outline; conflicts counted as 8, 9, 12, 37 or 47; approvals as 1 or 3. | Home, menu | 1, 8 | 65 | 5 s | about 5 min | Make conflicts the loudest; say the scope with every number |
| 12 | Lodge: no "whole lodge" answer; Program schedules opens on Ski & Snowboard; the tab can reset when the week changes. | Program schedules → Lodge | 7 | 5 | 60 s | 5 min | Open on Lodge; flag full turnovers; list the next ones across weeks |
| 13 | Ski board: no flex or offsite summary; the "Today" tab shows other days. | Program schedules → Ski & Snowboard | 6 | 7 | 20 s | about 2 min | Flex and offsite in the "Short" strip; rename the tab "Day" |
| 14 | Phone: headings run off the edge, tables need sideways swipes, the table tools cover a tab name, and tomorrow's link is on the third screen of Home. | Home, Open needs | 1, 2, 6, 8 | daily on phones | 10–20 s | not priced | Wrap headings; put the key columns first; summaries before long lists |
| 15 | Wording: "1 availability answers", "1 vehicles in use", and a "Tomorrow" tab on a day that isn't tomorrow. | Home | 1, 7 | daily | small | small | Real plurals; say "Next day" when the shown day isn't today. Done Dec 21, 2026 |

Worth keeping: the List view says each lesson's status in words; Details spells out a program code
("Teambuilding (TB)"); Who's free gives a good, rule-checked list once you find it; the ski board's
"Short" and "Short the day after" lines answer the first question at a glance; and every conflict comes
with a suggested fix.
