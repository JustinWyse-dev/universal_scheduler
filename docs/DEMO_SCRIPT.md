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
effect once you click away from it), with the week strip under one program's day on Home, or with the row of
days on a program's page. The sample runs from last week to three weeks after this one, and the line under the
header says where a sheet stops first ("the ski sheet ends Sun Jan 17"). The days and numbers below hold in the
week of Mon Dec 21, 2026 and every other week
after it (Jan 4, Jan 18, …); in the weeks between, the two weeks swap, so the scenes' days and numbers differ.
On that line, Leadership, a staff member and a volunteer see "the session sheet ends Sat Jan 16", and a
Recreation program manager sees no sheet named. **To do** counts from today, not from the day on screen: its
numbers below are Wednesday Dec 23's (step 5's are Tuesday Dec 22's). A link without `as=` opens as this browser
last left **View as** and My programs.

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
- Home opens on the day, one program at a time: the title names it (**Recreation · Wednesday, …**) and the
  **Program** switcher sits under it (Recreation, then **Whole center**; beside a program, its worst count, such
  as **✕ 1 needs an instructor**). A Ski & Snowboard program manager opens on the ski board and an Equestrian one
  on the Day sheet; a staff member opens on their own day.
- The line under the header says **Data as of** (how fresh the picture is: the sample is as of 12:00 AM
  today, as a copy refreshed overnight would be) and **Viewing as Program manager · Recreation**.
- One line of chips answers the question at a glance: **Recreation: 8 lessons**, then **✕ 1 needs an
  instructor**, **⚠︎ 8 conflicts**, **? 1 staffing unknown** and **✓ 6 ready**, with "1 instructor on time off"
  under them. Each booking counts once: a session and its Salesforce offering are one booking. Pick a chip to see
  only those bookings (on the Team day the rest go pale); **Only problems** picks every problem at once, and **Show
  all** brings the rest back.
- **Team day** shows Recreation's staff as rows across the day, people on a booking with a problem first, under a
  row of its own, **✕ Needs an instructor**: the 2:15 PM pickleball lesson, **✕ Pickleball · Q.G.** Every bar
  opens its **Details**, and the line under the grid says what each look means (dotted: draft, grey: time off).
  Under the day, the week strip gives each day of the week its marks (**Tue 29 · ✓ All ready**, **Wed 30 · ✕ 1 ·
  ⚠︎ 8**, **Thu 31 · ✕ 1**), the day shown in navy; a click goes to that day.
- **Fix first**, beside the day (on a phone, under the chips): this day's problems that are yours to fix,
  numbered, each number also a pin on its bar in the Team day. **1 ✕ No instructor** is the pickleball lesson,
  with its best fit, **Emery P.**, and **Assign and publish** right there (**Other options** lists more). **2 ⚠︎
  Conflict** is a pickleball club in an evening block meant for overnight groups, with **Ways to fix it**. Under
  them, the next day in one line, **Thu Dec 31: ✕ 1 needs an instructor**, with **Open Thursday**. Then **To
  approve (3)**: what waits for your yes, with **Review**. Conflicts that wait on another team, such as van V12
  booked for a school field trip and a snowshoeing group at once, are in the chips' count, not in Fix first.
- **To do** is one click away under the day: **All of To do (4)** opens what's waiting for you, most urgent first,
  such as this week's conflicts that are yours to decide (**Decide 11 conflicts this week**: a double-booked room
  waits on Lodge & operations, so it isn't counted here; its **Review** opens Conflicts on this week, with the same
  11), a lesson whose instructor can't make it and availability answers to approve. It counts from today, not from
  the day on screen, so its list changes from one day to the next: point it out and move on. The number beside
  **Conflicts** in the menu counts only what is yours to decide, too.
- Switch **Show the day as** to **List**. Each line names its program in words and says its status, with an icon:
  ✓ Ready, ⚠︎ Conflict or ? Staffing unknown. Color is never the only signal. The 2:15 PM pickleball lesson reads
  ✕ NO INSTRUCTOR · ⚠︎ Conflict · 1 instructor on time off: its only instructor is away, so it needs someone,
  and Roundup never says why. Its **Details** offers the same best fit, who takes the away instructor's place
  ("Emery takes Wren G.'s place"), with **Assign and publish**; the lesson is then ✓ Ready, and the time-off
  conflict settles with it. **Find someone to take Wren G.'s place** in the same **Details** opens that choice as
  a pop-up: the best three, each with what it settles and breaks, and the one picked's day beside them.
- Click **Open Thursday** under Fix first (or **Thu 31** in the week strip): **Recreation: 5 lessons**, ✕ 1 needs
  an instructor and ✓ 4 ready. The Team day's ✕ row holds the 2:15 PM cycling club, **✕ Cycling · Sample Community
  Club**, whose instructor said they can't make it; Fix first lists it with the same words ("Hollis G. can't make
  it.") and its best fit.
- Click the cycling club's bar. **Details** opens on **How to fix**: the best fit, why, and that adding them
  breaks no rule. Click **Assign and publish**: they're on the lesson at once and it says ✓ Ready, with
  **Undo** beside what it did and links to where it shows: **See it on the Calendar (Thu Dec 31)**, where the
  lesson's card now says **✎ Changed in Roundup** (a chip above the calendar counts them), and the instructor's
  week. Click **Undo** to leave the lesson as it was, and close the pop-up. Fix first's own **Assign and publish**
  does the same in one click, without opening **Details**.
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

1. Go to this Saturday (the arrows beside **Today**, the date box's calendar, or **Sat 26** in the week strip).
   On the **Team day**, one instructor's row holds three bookings, 10:30 AM to 6:30 PM. Open the **Who's working**
   tab under To do: everyone on staff on the calendars that day, their hours and each booking with its start time
   (volunteers are counted under the list, never named). Click the name of the instructor who is on three things
   that day (in the sample, Harper Cirque, an invented name). Their day opens: a 10:30 AM Teambuilding group and a
   12:45 PM Fat Tire Biking group, each with a second instructor, and a 5:15 PM Indoor Climbing lesson they teach
   alone.
2. Close it. Under **On duty** beside the day, click **Who's free**: Open needs opens on its **Who's free**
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

- Home opens on **Whole center**, on today (the **Program** switcher lists the week's programs, busiest first, each
  with its worst count, then Whole center). The line under the header says "the session sheet ends Sat Jan 16 ·
  Viewing as Leadership". Go to next Wednesday (the arrow beside **Today**, or the date box's calendar).
- The chips sum up the center: **Center: 27 lessons**, ✕ 2 need an instructor, ! 3 need people, ⚠︎ 9 conflicts,
  ? 3 staffing unknown and ✓ 19 ready, with "1 instructor on time off" under them. The two with no instructor are
  the pickleball lesson whose instructor is away and a snowboard lesson whose instructor can't make it.
- **Programs on Wed Dec 30, worst first** (on today, **Programs today, worst first**): a row per program with
  lessons that day, each count a button that opens what it counts. Recreation (8 lessons · ✕ 1 · ⚠︎ 8 · ? 1 ·
  ✓ 6), Ski & Snowboard (9 · ✕ 1 · ✓ 8), Equestrian (6 · ! 3 · ✓ 3) and Camps/Community/Education (4 · ⚠︎ 6 · ? 2 ·
  ✓ 2). A conflict between two programs' bookings counts in both rows and once in the chips. Click Recreation's
  **⚠︎ 8**: its eight conflicts open in a pop-up, each with a suggested fix and **Details**. One of them is van
  V12, from a program manager's draft: Leadership sees drafts, because it can publish them. A program's name
  opens that program's own day, as the switcher does.
- The day shows **By program**: a row per program across the day, the bookings that overlap as one block, each
  opening its bookings. Beside it, the rail: **Only Leadership decides (5)** (exceptions only Leadership can
  approve, such as fewer than 2 days off), **To approve (3)** ("Also waiting: 4 drafts to publish · 2 shifts
  someone can't make", with **Review**), what changed in Roundup today, and **On duty**.
- Switch **Show the day as** to **Time blocks**: a row per calendar (Rec, Ski & Snowboard, Equestrian, Camps,
  SLC School District) and a column per time block. Ski & Snowboard's afternoon lessons start at 12:30 PM, over
  lunch, so they sit in the 12:45–2:00 PM block ("6 lessons"). Each cell names its program in words and says
  what's wrong, with its mark: "⚠︎ Conflict" and a dashed outline on Recreation's snowshoeing and pickleball
  bookings and on the Camps Winter Club; the 2:15 PM pickleball lesson is filled red, "✕ Pickleball · Q.G.", and
  says "needs an instructor", as does the 9:00 AM snowboard lesson, "✕ Snowboard lesson · A.R."; three Equestrian
  lessons have "!" and an orange fill and say "needs 1 volunteer" or "needs 2 volunteers". Beside the rail not
  every block fits: the later blocks are one click away with **Later →**.
- Click **Only problems** above the scoreboard: only the bookings with a problem stay (no instructor, needs
  people, a conflict or staffing unknown), and the scoreboard keeps every program's counts.
- Click **Show all** and switch **Show the day as** to **By program** again: every program across the day on one
  screen.
- **Next 14 days**, under the day: the programs with most problems, a row each, and a column per day from the day
  shown, each cell its marks (Recreation: **✕ 1 ⚠︎ 8 ? 1** on Wednesday, **✕ 1** on Thursday) and each opening its
  bookings.
- **To do** is one click away under it: **All of To do (7)** opens with "You have 7 things to do. First: decide 19
  conflicts this week, first one today." and five rows: **Decide 19 conflicts this week** (Recreation 8 ·
  Adventure 3 · Ski & Snowboard 3 · Groups & Military 2 · 2 more programs), **Decide on 5 exceptions only
  Leadership can approve**, two bookings whose instructor can't make it (next Wednesday's 9:00 AM Snowboard
  lesson · A.R. and next Thursday's CY - Sample Community Club), each with **Find someone**, and **Find an
  instructor for 3 lessons**. **Show all 7** opens the rest.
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
     yet, and the program manager's Home lists it under **Shifts you offered**, under To do: "Asked · waiting for
     the volunteer team".
   - As the volunteer team: https://nac-roundup-demo.streamlit.app/?as=volunteers. Home opens on **Urgent spots
     to offer**: the lesson says "Asked by a program manager" (the soonest five are on Home; the rest under **N
     more on Open needs**). Under it, **Volunteer coverage** lists every spot still short in the next 3 days, a row
     per booking with its seats and the next step: **Offer a spot**, "Asked by a program manager" on this one.
     Click **Approve**: "Offered to 6 volunteers: Private lesson · J.J., …. It's at the top of their Home now; the
     first to confirm gets it.", and its row on the board says "Offered". The same yes is **Offer it to 6
     volunteers** in the spot's pop-up on Open needs.
2. **The board.** Within 15 seconds the lesson in **Shifts to pick up** carries "! 1 volunteer spot",
   "Offered on Home" and "↻ Just updated", then "Tomorrow 3:00 PM Private lesson", on three lines, whole. It
   never says to whom.
3. **Pick it up.** As the volunteer Lark S.: https://nac-roundup-demo.streamlit.app/?as=volunteer (it opens on
   Lark S.; otherwise pick Lark S. under **View as**). Home opens on **Spots that need you**: the lesson, "!
   Urgent · The volunteer team asks for help with this one.", with **Pick it up** and **No thanks**; then **Your
   next shift**, a card with who leads it, whether it's confirmed, **Confirm**, **Add to my calendar** and
   **Details**; then **Your shifts**, the next two weeks. Click **Pick it up**, then **Confirm** in **Take this
   shift?**: "It's yours: Private lesson · J.J., Wed Dec 23, 3:00 PM–3:50 PM. It's on your schedule, confirmed."
   **Your next shift** is now that lesson, ✓ Confirmed, and Lark's six other shifts wait under **Your shifts**,
   with **Confirm all 6 shifts**. On the day of a shift, its card comes first.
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
   Powder's working day. **Today**: their shift, each booking with **Confirm** and **Can't make it** on the
   booking itself, the free time between and a navy now line; under it, who else is working in their program
   today, the manager on duty and **Coming up**. Beside it, **Now and next** (what they're on now and next, and
   who's with them), **This week** (a button a day with its hours, and **Confirm all**), **Could you take one?**
   (open shifts in their program they're free for, each with **I can take this**) and To do, with only what the
   page doesn't already show.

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
