# Demo script: four everyday tasks and a live TV board in 13 minutes

A route through Roundup for showing it to program managers, built on four tasks from
[UX_TASKS.md](UX_TASKS.md): the morning check (task 1), a call-out (task 2), tomorrow's ski grid (task 6)
and the big picture (task 8), then a shift offered, picked up and shown on the TV boards. It uses the
**sample data only** (invented names and groups), so it is safe on a projector and on the public copy at
https://nac-roundup-demo.streamlit.app. Everything below is planted in the sample, so it is there every time.

**This week or next?** The scenes are written for an A week: the week of Mon Dec 21, 2026 and every other week
after it (Jan 4, Jan 18, …). In a week between (Dec 28, Jan 11, …), go to next week with the arrow beside
**Today** and use the same weekdays there. **To do** still counts from today, so its numbers differ from the ones
below in those weeks.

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
header says where a sheet stops first. The days and numbers below hold in the week of Mon Dec 21, 2026 and every
other week after it (Jan 4, Jan 18, …); in the weeks between, the two weeks swap, so the scenes' days and numbers
differ. That week, Leadership, a staff member, a volunteer and the volunteer team see "the ski sheet ends Sun Jan
17" on that line, an Equestrian program manager "the session sheet ends Sun Jan 17", and a Recreation program
manager sees no sheet named. **To do** counts from today, not from the day on screen: its numbers below are
Wednesday Dec 23's. A link without `as=` opens as this browser
last left **View as** and My programs. Every page opens on today: a link or an earlier visit that had another day
open says so under the title ("You had Wed Dec 30 open.", with a button to go back to it).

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
- One line of chips answers the question at a glance: **Recreation: 9 lessons**, then **✕ 1 needs an
  instructor**, **⚠︎ 5 with a conflict** (bookings, not rules broken), **? 1 staffing unknown** and **✓ 7
  ready**, with "1 instructor on time off" under them; a count of 0 stays quiet. Each booking counts once: a session
  and its Salesforce offering are one booking. Pick a chip to see only those bookings (on the Team day the rest go
  pale). Click **Only problems** to pick every problem at once, and **Show all** to bring the rest back.
- **Team day** shows Recreation's staff as rows across the day under an **Open** row, **✕ 1 needs an
  instructor**: the 2:15 PM pickleball lesson, **✕ Pickleball · Q.G.** Each person's row starts with their role,
  level and hours as a small bar ("12.2 of 41 h in the week of Mon Dec 28": the week of the day shown), and past ten
  people the rest fold under one **Show** line. Every bar opens its **Details**, a name opens that person's
  schedule, and the line under the grid says what each look means (dotted: draft, grey: time off). Under the day,
  the week strip gives each day its marks in words (**Mon 28 · ⚠︎ 2 with a conflict**, **Tue 29 · ✓ All ready**,
  **Wed 30 · ✕ 1 needs an instructor**, **Thu 31 · ✕ 1 needs an instructor**), the day shown in navy; a click goes
  to that day.
- **Fix first**, beside the day (on a phone, under the chips): this day's problems that are yours to fix,
  numbered, each number also a pin on its bar in the Team day. **1 ✕ No instructor** is the pickleball lesson,
  with its best fit, **Indy T.** (Instructor · Lead · Working that day, free then), their hours bar, why ("Usually
  works then") and **Assign and publish** right there (**Other options** opens the choice of three). **2 ⚠︎
  Conflict** says what to do, **Move "Pickleball · Sample Community Club" inside its time block**, by when and that
  you decide; **Ways to fix it** opens it in Home's Conflicts pop-up, with **I'm on it** and **Fine as booked**.
  Under them, the next day in one line, **Thu Dec 31: ✕ 1 needs an instructor**, with **Open Thursday**. Then **To
  approve (3)**: what waits for your yes, with **Review**. Conflicts that wait on another team, such as van V12
  booked for a school field trip and a snowshoeing group at once, are in the chips' count, not in Fix first.
- **To do** is one click away under the day: **All of To do (4)** opens what's waiting for you, most urgent first,
  such as this week's conflicts that are yours to decide (**Decide 10 conflicts this week**, today to Sunday: a
  double-booked room waits on Lodge & operations, so it isn't counted here; its **Review** opens Conflicts on this
  week, with the same 10), a lesson whose instructor can't make it, availability answers to approve and a draft to
  publish. It counts from today, not from the day on screen, so its list changes from one day to the next: point it
  out and move on. The number beside **Conflicts** in the menu counts only what is yours to decide, over the next
  14 days. Under To do, **Vehicles & rooms: 2 double-booked Wed Dec 30** and **Team availability: 3 waiting for
  approval** say what each page holds before you open it.
- Switch **Show the day as** to **List**. Each line names its program in words and says its status, with an icon:
  ✓ Ready, ⚠︎ Conflict or ? Staffing unknown. Color is never the only signal. The 2:15 PM pickleball lesson reads
  ✕ NO INSTRUCTOR · ⚠︎ Conflict · 1 instructor on time off: its only instructor is away, so it needs someone,
  and Roundup never says why. Its **Details** offers the same best fit, who takes the away instructor's place
  ("Indy takes Wren G.'s place"), with **Assign and publish**; the lesson is then ✓ Ready, and the time-off
  conflict settles with it. **Find someone to take Wren G.'s place** in the same **Details** opens that choice as
  a pop-up, **Fill this booking**: what the booking needs on one line, then the best three as cards (role, level, hours this week, what
  each settles and breaks), the one picked's day under them, and the buttons along the bottom.
- Click **Open Thursday** under Fix first (or **Thu 31** in the week strip): **Recreation: 7 lessons**, ✕ 1 needs
  an instructor and ✓ 6 ready. The Team day's **Open** row holds the 2:15 PM cycling club, **✕ Cycling · Sample
  Community Club**, whose instructor said they can't make it; Fix first lists it with the same words ("Hollis G.
  can't make it.") and its best fit.
- Click the cycling club's bar. Under its status line, **Details** opens on **What to do**, starting with **How to
  fix**: the best fit, why, and that adding them breaks no rule. Click **Assign and publish**: they're on the lesson at once and it says ✓ Ready, with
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
   On the **Team day**, the first row is one instructor's, with three bookings from 10:30 AM to 6:30 PM (each row
   starts with the person's role, level and hours this week; volunteers are counted under the grid, never named).
   Click the name of the instructor who is on three things that day (in the sample, Harper Cirque, an invented
   name). **Someone's schedule** opens on their day: a 10:30 AM Teambuilding group and a 12:45 PM Fat Tire Biking
   group, each with a second instructor, and a 5:15 PM Indoor Climbing lesson they teach alone.
2. Go back to **Home** (the menu, or the browser's Back). Under **On duty** beside the day, click **Who's free**:
   Open needs opens on its **Who's free** tab, on this Saturday (or, in the sidebar menu under **Fix**, open
   **Open needs**, then **Who's free**).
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
   only for that lesson (**Find someone else for Indoor Climbing · O.Y.**), and drops it once someone is on it.
   This changes the shared sample until it starts over (step 0). The same page opens from any of their bookings
   still to come: its **Details** has **Mark Harper C. out**, which opens Someone called out on Harper and that
   day.

Say: Roundup leaves out anyone it would put over their hours, short of their days off, in two places at
once, or on approved time off. It changes nothing in Outlook or Salesforce.

## 3. Tomorrow's ski grid (2 minutes)

"Who's short, who's on flex, and what's offsite?" For tomorrow, as a Ski & Snowboard program manager on
**this Friday**: tomorrow is this Saturday.

https://nac-roundup-demo.streamlit.app/programs?as=manager&programs=ski

- **Programs** opens on **Ski & Snowboard**, on its **Day** tab, on today. Pick Friday in the row of days. The
  lines at the top answer "what's short": **Short · Fri Dec 25** and **Short the day after · Sat Dec 26**. Friday
  has **✕ 2 lessons need an instructor** and its volunteer spots short by name (equipment fitting in the morning,
  the lift assist in the afternoon). Saturday has ✕ 2 lessons too, **ⓘ PM: 2 booked in Salesforce, not on the
  sheet**, and the check-in desk (1 short) and equipment fitting (2 short), both in the afternoon. Each count opens
  its bookings.
- Under them, **Need an instructor · Fri Dec 25** lists Friday's two lessons (9:30 AM Ski lesson · B.H. and 1:00 PM
  Ski lesson · B.G.), each with **Find someone**: it opens **Fill this booking** on that lesson, with only the
  people checked off for it, the same resort first, then a resort change and the call list.
- Pick Saturday in the row of days (the **Tomorrow** button beside it goes to the day after today). The **Flex
  and offsite** line says **2 flex instructors, 2 on call** (on call: free to cover) and **1 offsite lesson at
  Canyons**; each opens its list. The numbers above the board sum the day up: 13 lessons, 2 team and training
  blocks, 7 instructors on shift, 2 flex, 2 on call, 8 volunteers, 2 off, ✕ 2 need an instructor and 2 booked in
  Salesforce but not on the sheet.
- The **Audit** tab, first in the row (program managers and Leadership have it), says whether Salesforce and the
  ski sheet agree, lesson by lesson, over the next 14 days: how many lessons match, a count for each kind of
  issue, and what to fix and where ("To fix: …"). Point it out and move on.
- Lessons show the participant's initials only. If there's time, **Open the TV board** (beside the row of days)
  shows the ski team's TV: today's lessons and, in red, the days ahead that still need an instructor.

Say: The ski sheet stays the team's own. Roundup reads it, checks it against Salesforce lesson by lesson,
and says what's short before the morning starts.

## 4. The big picture (2 minutes)

"The whole day, every program, on one screen." As Leadership, on **next Wednesday**.

https://nac-roundup-demo.streamlit.app/?as=leadership

- Home opens on **Whole center**, on today (the **Program** switcher, a drop-down, lists the week's programs, busiest
  first, each with its worst count, then Whole center), showing only what has a problem: Leadership's chips start with every
  problem picked, and **Show all** is one click. The line under the header says "the ski sheet ends Sun Jan 17
  · Viewing as Leadership". Go to next Wednesday (the arrow beside **Today**, or the date box's calendar).
- The chips sum up the center: **Center: 29 lessons**, ✕ 2 need an instructor, ! 2 need people, ⚠︎ 8 with a
  conflict, ? 4 staffing unknown and ✓ 21 ready, with "1 instructor on time off" under them. The two with no
  instructor are the pickleball lesson whose instructor is away and a snowboard lesson whose instructor can't make
  it.
- **Programs on Wed Dec 30, worst first** (on today, **Programs today, worst first**): a row per program with
  lessons that day, each count a button that opens what it counts. Recreation (9 lessons · ✕ 1 · ⚠︎ 8 · ? 1 ·
  ✓ 7), Ski & Snowboard (9 · ✕ 1 · ✓ 8), Equestrian (6 · ! 2 · ✓ 4) and Camps/Community/Education (4 · ⚠︎ 6 · ? 2 ·
  ✓ 2), then Adventure and Equipment, with no lessons that day but a conflict each, then Competition (1 · ? 1), and
  the **Whole center** row (29 · ✕ 2 · ! 2 · ⚠︎ 9 · ? 4 · ✓ 21). A conflict between two programs' bookings counts in
  both their rows and once in the Whole center row. Click Recreation's **⚠︎ 8**: its eight conflicts open in Home's Conflicts pop-up, each
  as the Conflicts page shows it: what to do, by when and who decides, the clash drawn, **Ways to fix it**, **I'm
  on it** and **Fine as booked**. One of them is van V12, from a program manager's draft: Leadership sees drafts,
  because it can publish them. A program's name opens that program's own day, as the switcher does.
- The day shows **By program**: a row per program across the day, the bookings that overlap as one block, each
  opening its bookings. Beside it, the rail: **Only Leadership decides (3)** (exceptions only Leadership can
  approve, such as fewer than 2 days off, each with **Decide**), **To approve (3)** ("Also waiting: 4 drafts to
  publish · 2 shifts someone can't make", with **Review**), what changed in Roundup today, and **On duty**.
- Switch **Show the day as** to **Time blocks**: a row per calendar (Recreation, Ski & Snowboard, Competition,
  Equestrian, Camps, SLC School District) and a column per time block. Each cell names its program in words and says what's
  wrong, with its mark: "⚠︎ Conflict" and a dashed outline on Recreation's snowshoeing and pickleball bookings and
  on the Camps Winter Club; the 2:15 PM pickleball lesson is filled red, "✕ Pickleball · Q.G.", and says "needs an
  instructor", as does the 9:00 AM snowboard lesson, "✕ Snowboard lesson · A.R."; two Equestrian lessons have "!"
  and an orange fill and say "needs 1 volunteer" or "needs 2 volunteers". Beside the rail not every block
  fits: the later blocks are one click away with **Later →**.
- Click **Show all** and switch **Show the day as** to **By program** again: every program across the day on one
  screen, the ready bookings too.
- **Next 14 days**, under the day: a column per day from the day shown and a row per program, each cell its marks
  and each opening its bookings. A program with more than five problems over those days is one line above the
  table (**Recreation · 2 need an instructor · 28 conflicts · 3 staffing unknown · Show**); **Show** puts its row
  back in the table.
- **To do** is one click away under it: **All of To do (7)** opens with "You have 7 things to do. First: decide 16
  conflicts this week, first one today." and five rows: **Decide 16 conflicts this week** (today to Sunday:
  Recreation 6 · Adventure 4 · Ski & Snowboard 3 · Groups & Military 2 · 1 more program), **Decide on 3 exceptions
  only Leadership can approve**, two bookings whose instructor can't make it (next Wednesday's 9:00 AM Snowboard
  lesson · A.R. and next Thursday's Cycling · Sample Community Club), each with **Find someone**, and **Find an
  instructor for 3 lessons**. **Show all 7** opens the rest.
- If there's time, open **Conflicts** from the menu: the list by kind on the left (People on two bookings, Too
  many in one time block, Rooms and vehicles, …), the one picked on the right with its clash drawn, **Ways to fix
  it**, **I'm on it** and **Fine as booked** (Planned this way, They share it or The data is wrong). **Print for the
  meeting** gives a page with each conflict on one line. Holds and requests are on Groups & Military's **Holds**,
  and Does it match? is on each program's own page.
- If there's time, as Lodge & operations (https://nac-roundup-demo.streamlit.app/resources?as=lodge): **Vehicles &
  rooms** opens on **To fix this week**, each double-booked van or room with its clash drawn and **Find another
  vehicle** (or room). The pop-up, **Another room or vehicle**, lists the free ones best first (the same kind, then
  seats), and **Move it to …** saves at once, with **Undo**: Lodge & operations moves rooms and vehicles itself, never
  a person or a time. As Group reservations (https://nac-roundup-demo.streamlit.app/programs?as=groups), **Groups &
  Military** opens on **Holds**: the next 60 days' holds and requests, most urgent first, each "◐ On hold … · starts
  in …" with its next step; two holds on one room are a check (ⓘ), not a conflict.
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

"Someone offers a shift, a volunteer picks it up, and the board in the lobby says so." Run it on a Wednesday
(the shift is this Thursday's, so it is "Tomorrow" on the board) and keep two tabs or windows side by side:
the TV board and the person using Roundup.

**The lobby board.** Open https://nac-roundup-demo.streamlit.app/?board=tv and leave it open (or, under **View
as**, pick **Display (TV board)**: **Open the lobby board** and **Open the ski board** open each in a tab of its own,
with their addresses to copy for the TV). It refreshes itself every 15 seconds and compares each refresh with the
last, as a TV on the wall does. Today it shows every program's lessons, at most 3 pages that turn by themselves, the
last page ending with a line that counts what didn't fit ("Later today: … more lessons"); every row is two lines,
each program, resort and title in words, and **Shifts to pick up**: "28 shifts in the next 7 days · 4 soonest
shown", "Can you help? Ask the volunteer team or a program manager." A lesson today with no instructor would get
a red band above the lessons; this Wednesday every lesson has one. The band leaves out what today's lessons already
show: a booking on today's board that someone fills says "↻ Just updated" on its own row instead.

1. **Ask, then approve.** As an Equestrian program manager, ask the volunteer team to offer a spot; then as the
   volunteer team, approve it on Home. A program manager's (or Leadership's) offer of volunteer spots always
   waits for the volunteer team, who decide what goes out to volunteers.
   - https://nac-roundup-demo.streamlit.app/needs?as=manager&programs=equestrian. Open the **Volunteers** tab:
     **How soon** opens on Today and Tomorrow, then a row for each spot still short, by day, with its seats, where it
     stands and your next step. Under **Thu Dec 24**, the row "4:00 PM–4:50 PM · Private lesson · L.N." has **Ask the
     volunteer team**. In the pop-up, click **Ask the volunteer team to offer it**: "Asked the volunteer team to
     offer it. It's on their Home now; they decide whether it goes out." Close it: the row says who asked, with
     **Withdraw the ask**. Nothing reaches volunteers yet, and the program manager's Home lists it under **Shifts
     you offered**, under To do: "Asked · waiting for the volunteer team".
   - As the volunteer team: https://nac-roundup-demo.streamlit.app/?as=volunteers. Home opens on **Urgent spots
     to offer (5)**, "10 spots on 5 bookings", by day: the lesson, under **Tomorrow**, says "Asked by a program
     manager" (the soonest five are on Home, the rest on Open needs). Under it, **Volunteer coverage** counts every
     spot still short in the next 14 days ("47 spots on 11 bookings and 28 ski shifts") and opens on **Today** and
     **Tomorrow**: a row per booking or ski shift with its seats and the next step (**Offer it**; "Asked: see Urgent
     spots to offer" on this one, whose **Approve** is up there; "Change it on the ski sheet" for a ski shift).
     Click **Approve: offer to 14 volunteers** (Approve says how many it goes to): "Offered to 14 volunteers:
     Private lesson · L.N., …. It's at the top of their Home now; the first to confirm gets it.", and its row on the
     board says "Offered". The same yes is **Offer it to 14
     volunteers** in the spot's pop-up on Open needs.
2. **The board.** Within 15 seconds the lesson in **Shifts to pick up** carries "! Needs 1 volunteer", "Offered
   on Home" and "↻ Just updated", then "Tomorrow 4:00 PM Private lesson", on three lines, whole. It never says to
   whom.
3. **Pick it up.** As the volunteer Lark S.: https://nac-roundup-demo.streamlit.app/?as=volunteer (it opens on
   Lark S.; otherwise pick Lark S. under **View as**). Home opens on **Your next shift**, a card with who leads it,
   whether it's confirmed, **Confirm**, **Add to my calendar** and **Details**; right under it, **Spots that need
   you**: the lesson, "! Urgent · The volunteer team asks for help with this one.", with **Pick it up** and **No
   thanks**; then **Your shifts**, the next two weeks. Click **Pick it up**, then **Confirm** in **Take this
   shift?**: "It's yours: Private lesson · L.N. It's on your schedule, confirmed." The list stays where you
   clicked. **Your next shift** is now that lesson, tomorrow at 4:00 PM, ✓ Confirmed, and Lark's six other shifts
   wait under **Your shifts**, with **Confirm all 6 shifts**. On the day of a shift, its card comes first.
4. **The board again.** Within 15 seconds: "✓ Just filled: Private lesson, Tomorrow 4:00 PM", never by whom,
   and the band counts one fewer (27 shifts).
5. **The ski board.** Open https://nac-roundup-demo.streamlit.app/?board=ski-tv in a second TV tab: Ski &
   Snowboard's lessons today as a lineup, grouped by start time and meeting place, the ones with no instructor
   first, under a red band of the days that need an instructor, each resort by name (**Thu Dec 24 · 3 lessons need
   an instructor · AM 1, PM 2 · Canyons 1**, then **Fri Dec 25 · 2 lessons need an instructor · AM 1, PM 1**), and a
   quieter line, **Lessons requested (waitlist):**, of the days with lessons requested. As Leadership, open **Open
   needs** (https://nac-roundup-demo.streamlit.app/needs?as=leadership): **What needs people** groups the needs
   by program, and a program with many folds to one line, "Ski & Snowboard · 24 need an instructor · Show". Click
   **Show**, then **Assign** on the card "Ski lesson · B.H., Fri Dec 25, 9:00 AM–11:30 AM": the pop-up, **Fill this
   booking**, says what it needs on one line ("✕ No instructor: No instructor on the ski sheet."), then who could
   take it as cards, each with its list (Same resort), role, level, hours this week and what it settles and
   breaks. The first, Alpine Powder, is marked "Best fit" and "✓ Picked", with their day under the cards. Click
   **Pick** on Isle Sitzmark's card (already at work), then **Assign and publish** at the bottom: "✓ Done: Isle S.
   teaches B.H.'s lesson, Fri Dec 25, 9:00 AM. Write it on the ski sheet too.", with **See it on the Calendar (Fri
   Dec 25)**, **Isle S.'s week** and **Undo**. Leadership's yes is final: nothing waits for approval. Within 15
   seconds the ski board's Fri Dec 25 line says 1 lesson (PM 1) and "Last change in Roundup", and the lobby board
   says "✓ Just filled: Ski lesson, Fri Dec 25 9:00 AM". Close the pop-up and open **Assignments**
   (https://nac-roundup-demo.streamlit.app/assign?as=leadership; it opens on **Drafts (4)**, what waits to be
   published): its **Your changes** tab lists it, "Published: Isle Sitzmark on Ski lesson · B.H. (Fri Dec 25,
   9:00 AM–11:30 AM)", with **See it** and **Undo**.
6. If there's time, a staff member's Home: https://nac-roundup-demo.streamlit.app/?as=staff opens on Alpine
   Powder's working day (as a Ski & Snowboard staff member, with **My day | Front desk** under the title). **Today**:
   their shift, each booking with **Can't make it** on the booking itself and one **Confirm the day** for all of
   them while they wait, the free time between and a navy now line; under it, who else is working in their program
   today, the manager on duty and **Coming up**. Beside it, **Now and next** (what they're on now and next, and
   who's with them), **This week** (a button a day with its hours, and **Confirm all**), **Could you take one?**
   (open shifts in their program they're free for, each with **I can take this**) and To do, with only what the
   page doesn't already show: one row a day to confirm ("Confirm Wed Dec 30: your shift and 1 lesson").
7. If there's time, as the volunteer team, **Prepare files** (https://nac-roundup-demo.streamlit.app/prepare?as=volunteers)
   opens on the volunteer occurrences file for HandsOn Connect. Its check is a review, "Ready … · Needs a look …",
   one line per problem with its day and who decides; **Leave … out** builds the file again without that day (**Put
   it back** undoes it), so one day's conflict never holds up the rest. Roundup only makes the file: a person checks
   it and uploads it.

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
