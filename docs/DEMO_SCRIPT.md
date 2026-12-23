# Demo script: four everyday tasks and a live TV board in 13 minutes

A route through Roundup for showing it to program managers, built on four tasks from
[UX_TASKS.md](UX_TASKS.md): the morning check (task 1), a call-out (task 2), tomorrow's ski grid (task 6)
and the big picture (task 8), then a shift offered, picked up and shown on the TV boards. It uses the
**sample data only** (invented names and groups), so it is safe on a projector and on the public copy at
https://nac-roundup-demo.streamlit.app. Everything below is planted in the sample, so it is there every time.

**One shared copy.** As the sidebar's **Sample data** box says, everyone using this sample data sees the
same changes: it's one invented schedule, so what someone sends (availability, an assignment, an approval)
reaches the next person and the TV board. Type only invented names and text: whatever you type shows to
every visitor until the sample data starts over. Step 0 puts it back to its starting point. It also starts
over by itself each night and whenever Roundup is updated or restarts. After some hours without a visitor
the public copy goes to sleep, and the first visitor wakes it, so open the link a few minutes before you
present.

**Each scene starts from a link and a day.** `as=` picks the role under **View as**, and `programs=` a
program manager's programs (`rec`, `ski`, `equestrian`). The invented schedule follows today: its two weeks take turns,
week after week, so each scene names its day by the weekday: **this week** is the current week, Monday to
Sunday, and **next week** is the one after. Go to the day with the arrows beside **Today** at the top of
Home, or pick it from the calendar that opens under the date box beside them (a date typed into the box takes
effect once you click away from it), or with the row of days on a program's page. The sample runs from last
week to three weeks after this one, and the line under the header says where a sheet stops first ("the ski
sheet ends Sun Jan 17"). The days and numbers below hold in the week of Mon Dec 21, 2026 and every other week
after it (Jan 4, Jan 18, …); in the weeks between, the two weeks swap, so the scenes' days and numbers differ.
On that line, Leadership, a staff member and a volunteer see "the session sheet ends Sat Jan 16", and a
Recreation program manager sees no sheet named. **To do** counts from today, not from the day on screen: its
numbers below are Tuesday Dec 22's. A link without `as=` opens as this browser last left **View as** and My
programs.

| Step | Task | Role | Time |
|---|---|---|---|
| 0 | Start the sample data over | Any | 30 seconds |
| 1 | Morning check | Program manager, Recreation | 2.5 minutes |
| 2 | Someone calls out | Program manager, Recreation | 2.5 minutes |
| 3 | Tomorrow's ski grid | Program manager, Ski & Snowboard | 2 minutes |
| 4 | The big picture | Leadership | 2 minutes |
| 5 | Live on the TV boards | Program manager, Equestrian; the volunteer team; a volunteer; Leadership | 3 minutes |
| Close | What it takes to go live | | 30 seconds |

---

## 0. Start the sample data over (30 seconds)

https://nac-roundup-demo.streamlit.app

- If the page says the app is asleep, wake it with the button there and wait for it to load. Waking
  restarts it, so it is already at its starting point: go on to step 1.
- Otherwise, in the sidebar (behind the menu button on a phone), open **Sample data**, choose **Start the
  sample data over**, type the **Reset code** (the owner holds it) and choose **Clear everyone's changes**.
  A note says the sample data is back to its starting schedule. Where no code is set, the button isn't
  there.
- This clears everyone's changes, not just yours. If a colleague is in the middle of a test on the public
  copy, tell them first. Without the code, skip this step: the sample data started over last night, so
  only today's testing can change what you see.
- Step 5 offers a shift and assigns a lesson: run it last, or start the sample over again before you show
  steps 1 to 4 a second time.

Say: Everything here is invented. Roundup reads NAC's systems and never changes them.

## 1. Morning check (2.5 minutes)

"Is my program covered today and tomorrow? What's red or orange?" As a Recreation program manager, on
**next Wednesday**.

https://nac-roundup-demo.streamlit.app/?as=manager&programs=rec

- Home opens on today. Go to next Wednesday with the arrow beside **Today** (or the date box's calendar).
- Home opens on the day, one program at a time: the title names it (**Recreation · Wednesday, …**), the
  **Program** switcher sits under it (Recreation, then **Whole center**; beside a program, its worst count, such
  as **✕ 1 needs an instructor**), then the week strip (a button a day), the row of numbers and **Team day**:
  Recreation's staff as rows across the day, with **✕ Needs an instructor:** above them and how many are on time
  off under them. **To do** is under the day. A Ski & Snowboard program manager opens on the ski board and an
  Equestrian one on the Day sheet; a staff member opens on **Now and next**.
- The line under the header says **Data as of** (how fresh the picture is: the sample is as of 12:00 AM
  today, as a copy refreshed overnight would be) and **Viewing as Program manager · Recreation**.
- **To do**, under the day: what's waiting for you, most urgent first, such as a lesson whose instructor
  can't make it, availability answers to approve, and this week's conflicts that are yours to decide
  (**Decide 12 conflicts this week**: a double-booked room waits on Lodge & operations, so it isn't
  counted here; its **Review** opens Conflicts on this week, with the same 12). It counts from today, not
  from the day on screen, so its list changes from one day to the next: point it out and move on. The number
  beside **Conflicts** in the menu counts only what is yours to decide, too.
- Pick **Whole center** under **Program**: under To do, a line per program sums up the day, Recreation's among
  them: **Recreation: 8 lessons · ✕ 1 needs an instructor ·
  ✓ 6 ready · ? 1 staffing unknown · 1 instructor on time off · ⚠︎ 8 conflicts**. Each count opens what it
  counts: the lessons in **Details**, the conflicts in a pop-up. Pick **Recreation** again.
- The row of numbers above the day answers the question at a glance: 1 with no instructor ("1 on time off" under
  it), 0 that need people, 8 conflicts, 1 staff unknown and 3 to approve, each opening as many as it says.
  Each booking counts once: a session and its Salesforce offering are one booking.
- **Needs attention**, beside the schedule (on a smaller screen, below it and its tabs), puts the most serious
  first: van V12 is booked for a school field trip and a snowshoeing group at the same time, and room MPR3 is
  double-booked. Each has a **Details** button.
  Click **5 more on this day**: the rest open in a pop-up, each with a suggested fix and its own **Details**,
  including an instructor on time off who is still on the 2:15 PM pickleball lesson (PB - Q.G.), and a
  pickleball club in an evening block meant for overnight groups. Close it.
- Switch **Show the day as** to **List**. Each line says its status in words, with an icon: ✓ Ready,
  ⚠︎ Conflict or ? Staffing unknown. Color is never the only signal. The 2:15 PM pickleball lesson reads
  ✕ No instructor · ⚠︎ Conflict · 1 instructor on time off: its only instructor is away, so it needs someone,
  and Roundup never says why. Its **Details** offers the best fit, who takes the away instructor's place
  ("Emery takes Wren G.'s place"), with **Assign and publish**; the lesson is then ✓ Ready, and the time-off
  conflict settles with it. **Find someone to take Wren G.'s place** in the same **Details** opens that choice as
  a pop-up: the best three, each with what it settles and breaks, and the one picked's day beside them.
- Open the **Next day** tab under the schedule (on today it reads **Tomorrow**): Thursday counted as the
  numbers count (1 no instructor, 0 need people, 0 conflicts, 0 staffing unknown), then Recreation: 5
  lessons · ✕ 1 needs an instructor · ✓ 4 ready. Click **Open Thursday**: ✕ 1 lesson has no instructor. It's the 2:15 PM cycling
  club, whose instructor said they can't make it. The other four say ✓ Ready.
- Click the cycling club. **Details** opens on **How to fix**: the best fit, why, and that adding them
  breaks no rule. Click **Assign and publish**: they're on the lesson at once and it says ✓ Ready, with
  **Undo** beside what it did and links to where it shows: **See it on the Calendar (Thu Dec 31)**, where the
  lesson's card now says **✎ Changed in Roundup** (a chip above the calendar counts them), and the instructor's
  week. Click **Undo** to leave the lesson as it was, and close the pop-up.
- If there's time, change a booking. In the same **Details**, click **When**: the day and times open right there,
  on the quarter hour. Move it 30 minutes: Roundup says what it would fix and **What it would break**. **Publish**
  says "Changed: … Change it in Outlook too.", since Roundup never changes Outlook. **Change this booking** opens
  every field at once beside the scheduling assistant (everyone on it, on a quarter-hour grid, and up to three
  times when they're all free); on a computer, dragging a card on the Calendar's Day, Work week or Week opens it
  with the new time filled in, and nothing is saved until you click. **Cancel** leaves it as it was.

Say: Today's answer, tomorrow's gap and what to fix first, in one place, without opening Outlook or a
spreadsheet.

## 2. Someone calls out (2.5 minutes)

"An instructor calls out at 7:30 AM. Find the lessons affected and who could cover them." As a Recreation
program manager, on **this Saturday**.

https://nac-roundup-demo.streamlit.app/?as=manager&programs=rec

1. Go to this Saturday (the arrows beside **Today**, or the date box's calendar). Open the **Who's working**
   tab under the schedule: everyone on staff on the calendars that day, their hours and each booking with its
   start time (volunteers are counted under the list, never named). Click the name of the instructor who is on three things that day, 10:30 AM to 6:30 PM (in the sample,
   Harper Cirque, an invented name). Their day opens: a 10:30 AM Teambuilding group and a 12:45 PM Fat Tire
   Biking group, each with a second instructor, and a 5:15 PM Indoor Climbing lesson they teach alone.
2. Close it. Under **On duty** beside the schedule, click **Who's free**: Open needs opens on its **Who's free**
   tab, on this Saturday (or, in the sidebar menu under **Fix**, open **Open needs**, then **Who's free**).
3. Pick **Program** Indoor Climbing (IC), the lesson with nobody else on it, and **Time block** 5:15–6:30 PM:
   11 people on the Recreation and Adventure teams are free then. Each row says whether asking them adds hours,
   their hours this week, what they have just before and after, and their level.
4. Pick Fat Tire Biking (FTB) and 12:45–2:00 PM: 9 people are free, and the first is already at work and
   free then, so asking them adds no hours.
5. If there's time: under **Fix**, open **Someone called out** (Who's free and On duty link to it too), pick Harper
   Cirque and this Saturday, and click **Mark Harper C. out of 3 shifts** (nobody is asked why): "Marked Harper
   C. out of 3 shifts. 1 needs someone: find cover below. 2 still have someone on them." The two groups are
   covered by their second instructor; the 5:15 PM Indoor Climbing lesson lists the 11 people free then, the best
   fit first, and why the others can't. **Assign** beside a name shows, right under it, their day with the lesson
   dotted in and what putting them on it breaks; then **Assign and publish**. Home's To do asks
   only for that lesson (**Find someone else for IC - O.Y.**), and drops it once someone is on it.
   This changes the shared sample until it starts over (step 0). The same page opens from any of their bookings
   still to come: its **Details** has **Mark Harper C. out**, which opens Someone called out on Harper and that
   day.

Say: Roundup leaves out anyone it would put over their hours, short of their days off, in two places at
once, or on approved time off. It changes nothing in Outlook or Salesforce.

## 3. Tomorrow's ski grid (2 minutes)

"Who's short, who's on flex, and what's offsite?" For tomorrow, as a Ski & Snowboard program manager on
**this Friday**: tomorrow is this Saturday.

https://nac-roundup-demo.streamlit.app/programs?as=manager&programs=ski

- **Programs** opens on **Ski & Snowboard**, on its **Audit** tab: whether Salesforce and the ski sheet
  agree, lesson by lesson, over the next 14 days. A line says how many lessons match, then each kind of issue
  has a count, and each issue says what to fix and where ("To fix: …"); a lesson with no instructor has
  **Who could cover** beside it. Point it out and move on.
- Open the **Day** tab and pick Friday in the row of days. The two lines at the top answer "what's short":
  **Short** for Friday and **Short the day after** for Saturday. Saturday has ✕ 2 lessons with no
  instructor, ! 2 afternoon bookings in Salesforce that aren't on the sheet, and ! 3 volunteer spots short.
  Each count opens its list: the volunteer one names the spots (the check-in desk and equipment fitting,
  both in the afternoon).
- Pick Saturday in the row of days (the **Tomorrow** button under it goes to the day after today). The
  **Flex and offsite** line says 2 flex instructors, both on call (free to cover), and 1 offsite lesson at
  Canyons; each opens its list. The numbers above the board sum the day up: 13 lessons, 2 team and training
  blocks, 7 instructors on shift, 2 flex, 2 on call, 4 volunteers, 2 off, 2 that need an instructor and 2
  booked in Salesforce but not on the sheet. The two lessons with no instructor have a row of their own,
  ✕ No instructor, just under what's booked in Salesforce, each with **Who could cover** under it: click one
  for who could take it, the same resort first, then a resort change and the call list.
- Lessons show the participant's initials only. If there's time, **Open the TV board** (above the board)
  shows the ski team's TV: today's lessons and, in red, the days ahead that still need an instructor.

Say: The ski sheet stays the team's own. Roundup reads it, checks it against Salesforce lesson by lesson,
and says what's short before the morning starts.

## 4. The big picture (2 minutes)

"The whole day, every program, on one screen." As Leadership, on **next Wednesday**.

https://nac-roundup-demo.streamlit.app/?as=leadership

- Home opens on **Whole center** (the **Program** switcher lists the week's programs, busiest first, then
  Whole center): the week strip, the row of numbers and **Time blocks** come first, and **To do** is under the
  day. On a computer it shows its first two rows: "You have 7
  things to do. First: find an instructor for 3 lessons, first one today, 9:00 AM." Then **Find an
  instructor for 3 lessons** and **Decide 18 conflicts this week** (Recreation 7 · Adventure 5 · Ski &
  Snowboard 3 · Groups & Military 2 · 1 more program). **Show all 7** opens the other five, among them
  **Decide on 5 exceptions only Leadership can approve** and two bookings whose instructor can't make it
  (next Wednesday's 9:00 AM Snowboard lesson · A.R. and next Thursday's CY - Sample Community Club), each
  with **Find someone**. The line under the header says "the session sheet ends Sat Jan 16 · Viewing as
  Leadership".
- Go to next Wednesday (the arrow beside **Today**, or the date box's calendar). Under To do, a line per
  program: Recreation (8 lessons · ✕ 1 needs an instructor · ✓ 6 ready · ? 1 staffing unknown · 1 instructor
  on time off · ⚠︎ 8 conflicts), Ski & Snowboard (9 lessons · ✕ 1 needs an instructor · ✓ 8 ready),
  Equestrian (6 lessons · ! 3 need people · ✓ 3 ready) and Camps/Community/Education (4 lessons · ✓ 2 ready ·
  ? 2 staffing unknown · ⚠︎ 6 conflicts). A conflict between two programs' bookings counts in both lines.
- The row of numbers for the day: 2 with no instructor ("1 on time off" under it: the pickleball lesson whose
  instructor is away; the other is a snowboard lesson whose instructor can't make it), 3 that need people,
  9 conflicts, 3 staff unknown and 3 to approve. Click **9 conflicts**: all nine open in a pop-up, each with
  a suggested fix and **Details**. One of them is van V12, from a program manager's draft: Leadership sees
  drafts, because it can publish them.
- Home shows **Time blocks** across the page's width: a row per calendar (Rec, Ski & Snowboard, Equestrian,
  Camps, SLC School District) and a column per time block, on the first screen, above To do. Ski & Snowboard's
  afternoon lessons start at 12:30 PM,
  over lunch, so they sit in the 12:45–2:00 PM block ("6 lessons"). Each cell says what's wrong in words, with its
  mark: "⚠︎ Conflict" and a dashed outline on Recreation's snowshoeing and pickleball bookings and on the Camps
  Winter Club; the 2:15 PM pickleball lesson is filled red, "✕ PB · Q.G.", and says "needs an instructor",
  as does the 9:00 AM snowboard lesson, "✕ Snowboard lesson · A.R."; three Equestrian lessons have "!" and an
  orange fill and say "needs 1 volunteer" or "needs 2 volunteers". At
  1366 px or narrower the later blocks are one click away with **Later →**. Needs attention, On duty and
  Availability sit side by side under the grid.
- Turn on **Only what needs attention**: only the programs with a conflict or a need stay (Rec, Ski &
  Snowboard, Equestrian and Camps).
- Turn **Only what needs attention** off again and switch **Show the day as** to **Timeline**: every program
  across the day on one screen.
- The **Next day** tab counts Thursday as the numbers count (4 no instructor, 1 of them on time off,
  4 need people, 2 conflicts, 3 staff unknown), then each program's line.
- Colors say one thing each: red is a lesson with no instructor, orange only ever means something needs
  people, a conflict has its own dashed outline, and today and what's due are navy.
- If there's time, open the lobby board, https://nac-roundup-demo.streamlit.app/?board=tv, in another tab.
  Its **Shifts to pick up** band counts what still needs someone, the ski team's front- and back-of-house
  volunteer shifts included (**Needs 1 volunteer**, Today morning, Ski front of house: Check-in desk), never
  naming anyone. Change something in Roundup and, within 15 seconds, the board marks it for a few minutes: "Just
  updated" on a lesson or shift, "Just filled" on a shift someone picked up, or a line under the header for a
  lesson that was cancelled or moved ("Moved: …, now Tomorrow 10:00 AM"), never who changed it.

Say: Leadership sees the whole center and its problems in one place, and can fix any of them as a program
manager would: what Leadership assigns or approves takes effect at once, with nothing left to approve.

## 5. Live on the TV boards (3 minutes)

"Someone offers a shift, a volunteer picks it up, and the board in the lobby says so." Run it on a Tuesday
(the shift is this Wednesday's, so it is "Tomorrow" on the board) and keep two tabs or windows side by side:
the TV board and the person using Roundup.

**The lobby board.** Open https://nac-roundup-demo.streamlit.app/?board=tv and leave it open: it refreshes
itself every 15 seconds and compares each refresh with the last, as a TV on the wall does. Today it shows
every program's lessons (26, on 5 pages that turn by themselves), a red band "✕ 3 lessons have no instructor"
naming them, and **Shifts to pick up**: "20 shifts in the next 7 days · 4 soonest shown", "Can you help? Ask
the volunteer team or a program manager." The band starts tomorrow; a booking on today's board that someone
fills says "↻ Just updated" on its own row instead.

1. **Ask, then approve.** As an Equestrian program manager, ask the volunteer team to offer a spot; then as the
   volunteer team, approve it on Home. A program manager's (or Leadership's) offer of volunteer spots always
   waits for the volunteer team, who decide what goes out to volunteers.
   - https://nac-roundup-demo.streamlit.app/needs?as=manager&programs=equestrian. Open the **Volunteers** tab
     (39 spots to fill, 28 bookings need volunteers, 21 spots within 3 days). Under the table, in **Ask the
     volunteer team to offer a spot**, pick "Private lesson · J.J. · Wed Dec 23, 3:00 PM–3:50 PM" and click **Ask
     the volunteer team**. In the pop-up, click **Ask the volunteer team to offer it**: "Asked the volunteer team
     to offer it. It's on their Home now; they decide whether it goes out." Close it. Nothing reaches volunteers
     yet, and the program manager's Home lists it under **Shifts you offered**: "Asked · waiting for the
     volunteer team".
   - As the volunteer team: https://nac-roundup-demo.streamlit.app/?as=volunteers. Home opens on **Urgent spots
     to offer**: the lesson says "Asked by a program manager" (the soonest five are on Home; the rest under **N
     more on Open needs**). Click **Approve**: "Offered to 6 volunteers: Private lesson · J.J., …. It's at the top
     of their Home now; the first to confirm gets it." The same yes is **Offer it to 6 volunteers** in the
     spot's pop-up on Open needs.
2. **The board.** Within 15 seconds the lesson in **Shifts to pick up** carries "! 1 volunteer spot",
   "Offered on Home" and "↻ Just updated", then "Tomorrow 3:00 PM Private lesson", on three lines, whole. It
   never says to whom.
3. **Pick it up.** As the volunteer Lark S.: https://nac-roundup-demo.streamlit.app/?as=volunteer (it opens on
   Lark S.; otherwise pick Lark S. under **View as**). Home opens on **Spots that need you**: the lesson, "!
   Urgent · The volunteer team asks for help with this one.", then **Your next shift**, then To do. Click **Pick it
   up**, then **Confirm** in **Take this shift?**: "It's yours:
   Private lesson · J.J., Wed Dec 23, 3:00 PM–3:50 PM. It's on your schedule, confirmed." Lark's other two
   things to do are shifts to confirm: two this weekend (**Confirm both**) and four next week.
4. **The board again.** Within 15 seconds: "✓ Just filled: Private lesson, Tomorrow 3:00 PM", never by whom,
   and the band says 19 shifts.
5. **The ski board.** Open https://nac-roundup-demo.streamlit.app/?board=ski-tv in a second TV tab: Ski &
   Snowboard's lessons today on 2 pages, under a red band of the days that need an instructor (**Fri Dec 25 · 2
   lessons need an instructor · AM 1, PM 1**). As Leadership, open **Assignments**
   (https://nac-roundup-demo.streamlit.app/assign?as=leadership): it opens on **Your changes**, so click **Needs
   someone** ("28 bookings still need someone"). Under **Friday, December 25**, click **Assign** beside
   "Ski lesson · B.H.": the **Assign** pop-up lists the best three, each with what it settles and breaks (the
   first, Alpine Powder, is marked "Best fit"), with the picked one's day beside them. Click **Pick** beside Isle
   Sitzmark (at work and free), then **Assign and publish**: "✓ Filled",
   "Assigned: Isle S. on Ski lesson · B.H., Fri Dec 25, 9:00 AM.", with **See it on the Calendar (Fri Dec 25)**,
   **Isle S.'s week** and **Undo**. Leadership's yes is final: nothing waits for approval. Within 15 seconds the
   ski board's Fri Dec 25 line says 1 lesson (PM 1) and "Last change in Roundup", and the lobby board says
   "✓ Just filled: Ski lesson, Fri Dec 25 9:00 AM". Close the pop-up: **Your changes** lists it,
   "Published: Isle Sitzmark on Ski lesson · B.H.", with **Undo**.
6. If there's time, a staff member's Home: https://nac-roundup-demo.streamlit.app/?as=staff opens on Alpine
   Powder. On a day they work it opens on **Now and next** (what they're on now and next, and who's with them),
   then To do: "You have 5 things to do. First: confirm Ski & Snowboard shift · supervisor AM/PM, tomorrow.",
   each with **Confirm**, and their availability for Jan 18 – Feb 14 to send. Under their day, who else is
   working in their program today and the manager on duty.

Say: Everyone signs in and sees their own To do. A shift offered in Roundup reaches the right people, the
first to confirm gets it, and the board on the wall says so without naming anyone.

## Close: what it takes to go live (30 seconds)

To go live, Roundup would read Salesforce through a read-only integration user that NAC's Salesforce admin
creates and controls, and NAC's own copy would run on Azure behind Microsoft sign-in. Until both are in
place it runs on snapshot files, and the public copy stays on sample data.

- The asks for IT and the Salesforce admin, ready to send: [ASKS.md](ASKS.md).
- The go / no-go list for the Salesforce connection: the last section of
  [SALESFORCE_CONNECT.md](SALESFORCE_CONNECT.md).
- The decisions still open, each with what Roundup does until then: [DECISIONS.md](DECISIONS.md).

The "three doors" picture in [ARCHITECTURE.md](ARCHITECTURE.md) (GoMeddo for bookings, HandsOn Connect
for volunteers, Roundup for the whole picture) is a **proposal**, not an agreed plan.

**If a number differs from this script,** someone has probably changed the sample data since step 0: start
it over and reload the link.
