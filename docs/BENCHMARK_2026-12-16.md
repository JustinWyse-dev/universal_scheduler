# Scheduling software benchmark for NAC Roundup

Prepared December 16, 2026, for NAC's Associate Program Director.

This report compares Roundup with the scheduling tools that do each of NAC's jobs best, and says what Roundup should borrow. The findings went through a second, independent check, mostly against the vendors' own help pages. Anything that check couldn't confirm is in section 6, not in the body. Numbers in brackets point to the sources in section 7.

Effort: **S** is a small change on one page. **M** is a new view or flow across two or three pages. **L** also needs new equipment or new data.

## 1. In one minute

1. **No product does NAC's whole job.** We reviewed more than 40 scheduling products in six areas: disability care, recreation departments and camps, lesson schools, staff and volunteer shifts, calendars, and operations boards. The staff-shift tools we reviewed don't handle volunteers or horses, and the volunteer tools don't handle lessons or instructors. The one scheduler we found that is built for therapeutic riding, Wranglr, covers riding only. Peer programs (Adaptive Sports Connection, the Adaptive Sports Center in Crested Butte, Charleston Area Therapeutic Riding) each run a general volunteer tool beside their other systems, as NAC does [1, 2, 3]. Roundup reads all of NAC's sources in one place and changes none of them. Nobody sells that.

2. **The best tools share one layout: people down the side, open work in its own lane.** Jackrabbit, ShiftCare, AlayaCare, Jobber and RoomBoss show one row or column per person, and keep the work nobody has yet in its own row, column or list [4, 5, 6, 7, 8]. Classic Outlook has a similar Schedule view; new Outlook doesn't have it yet [9]. Roundup should add a People view to Calendar next. The calendar software inside Roundup (FullCalendar) already includes this kind of view. NAC should first confirm it qualifies for FullCalendar's free license for registered nonprofits [10].

3. **Call-outs are the job the best tools make fastest.** In Jackrabbit, entering someone's time off creates a cover item for each of their classes, and an alert stays red until each one has a substitute or is marked not needed [11, 12]. Deputy lists recommended replacements first and shows why the others aren't recommended [13]. Roundup already has "Who could cover". It still needs a "someone's out" starting point and a reason beside each name.

4. **Look two weeks ahead, not only at today.** ServiceTitan, RoomBoss and BeebeeSki show how many people are still free after bookings in each time window [14, 15, 16]. flaik sets a staffing target for each day of the ski season [17]. Roundup can compare lessons booked with instructors available for each morning and afternoon of the next 14 days. Then "Saturday morning: 3 instructors short" shows up while there is still time to act.

5. **Match Outlook's basics, then do what Outlook can't.** Roundup's Calendar already follows Outlook's Day, Work week, Week and Month layout. The remaining basics are a checklist (section 4): a choice of time scale, print layouts, keyboard shortcuts, saved views and screen-reader support. Outlook can't tell anyone whether a lesson is ready to run. Roundup's cards can: red for no instructor, orange for people still needed, quiet when ready, each with an icon and words.

## 2. The best tools for each of NAC's jobs

| NAC's job | Best tools | What they do best | What Roundup should borrow |
|---|---|---|---|
| Adaptive lesson matching | ShiftCare and AlayaCare (disability and home care); flaik (ski schools) | ShiftCare ranks replacements by continuity, availability and hours ("worked with [client] 6 times"), and flags clashes, overtime and expired checks before a roster goes out [18]. AlayaCare's Visit Optimizer scores caregivers on skills, continuity, hours and distance, against goals the agency sets [19]. flaik's daily board filters staff by certification and shows the guest-to-class ratio for each lesson type [20]. | A ranked "Who could cover" with a plain reason for each person, including how often they have taught that lesson before (from past events, never participant records). Qualifications as a filter. |
| Therapeutic riding | Wranglr; Volunteer Scheduler Pro (at Charleston Area Therapeutic Riding) | Wranglr is built for therapeutic riding centers. It sets usage limits for the whole herd or for one horse, prevents overbooking of horses, spaces and people, and lets volunteers sign up only for the roles and horses they are approved for [21, 22, 23]. At Charleston Area Therapeutic Riding, with about 150 volunteers, Volunteer Scheduler Pro keeps the same volunteers on the same lesson for a 6- or 12-week session, and the coordinator approves volunteers' sub requests [3]. | Each horse's load against its limits on the Day sheet and Horses tab, a session view that flags only weeks with a gap, and a barn printout. Leave out rider weight, which Wranglr matches to horses and NAC never collects. |
| Volunteer shifts | VolunteerHub; Better Impact; Planning Center Services | VolunteerHub moves the first person on a waitlist in when someone cancels. It can hold slots for a group, such as trained volunteers, and release them to everyone after a set number of days [24, 25]. Adaptive Sports Connection runs its snow-sports volunteer scheduling on it [1]. Better Impact marks every shift Vacant, Signed Up, Assigned or Confirmed, and warns before double-booking someone [26]. Planning Center lists people with no conflicts first, shows badges such as preferred time, already booked or blocked out, and warns but never blocks [27]. | Open volunteer spots as counts on every day ("Vols 18 of 24"), the same plain status words, and labels in the cover list that warn rather than hide. |
| Staff shifts and call-outs | Deputy; When I Work; Jackrabbit Class; Microsoft Shifts | Deputy's "Find replacement" puts recommended staff first: trained, available and not on leave [13]. When I Work keeps open shifts in their own row at the top, shows who is eligible, and gathers requests in one list with a count [28, 29]. Jackrabbit turns time off into a cover item for each class [11]. Microsoft Shifts, part of Teams, has a teammate accept a swap or offer before a manager approves it, and flags overlapping shifts, time off and availability conflicts [30, 31]. | A "someone's out" flow, an "I can't make it" button, and one approvals list with a count. |
| Facility and resource booking (rooms, vans, horses, equipment, lodge) | CivicPlus Recreation Management; Jane App; Resource Guru | CivicPlus marks each facility on each day as Available, Partly booked, Full or Closed, and opens that day's time slots in a side panel [32]. Jane offers a booking only at times when every room and piece of equipment it needs is free, and can take any free unit from a pool [33]. When a booking clashes, Resource Guru asks whether to waitlist it, add it as overtime or extend availability [34]. | A Free, Part, Full or Closed grid for lodge rooms, meeting rooms, the climbing wall, vans and horses, so group reservations can answer "can we take 30 people on the 14th?" at a glance. |
| Whole-day overview | Salesforce Field Service; ServiceTitan; Jobber; Jackrabbit's dashboard | Salesforce Field Service filters to work that is unscheduled or "in jeopardy", and puts a warning icon on any appointment that breaks a rule, naming the rule on hover [35]. ServiceTitan's new board (in early access) groups technicians by team, opens on unassigned jobs and, once alerts are set up, outlines late appointments in red [36, 37]. Jobber puts unassigned work in the same column as the team [7]. Jackrabbit's dashboard groups alerts as Critical, Mild or No Alerts, and each alert opens a report [12]. | Home sorted into "Act now", "Review soon" and "All clear"; lessons with no instructor that get louder as the start nears; a two-week shortage forecast. |
| Calendar look and feel | Microsoft Outlook; Google Calendar; Teamup | Outlook is the grid NAC staff know: Day, Work week, Week and Month, shared calendars side by side (Split view) or overlaid, a time scale from 5 to 60 minutes, and color categories that pair a name with a color [38, 39, 40]. Google adds single-key shortcuts, three density settings and a schedule view it recommends for screen readers [41, 42, 43]. Teamup shows the same events as one column per calendar (hiding empty ones) or as rows on a timeline [44, 45]. | A People view, a choice of time scale, hours fitted to the day, shortcuts, print layouts and saved views (section 4). |

## 3. What Roundup should improve, ranked

Highest value for a program manager first. None of these writes to Outlook, Salesforce, GoMeddo, HandsOn Connect or the sheets: requests, statuses and drafts stay inside Roundup.

1. **Add a People view to Calendar:** one row or column per instructor, horse, van or room, with a "Needs an instructor" lane first, so each gap sits next to the people who are free. *(Effort: M)*
   - Where: Calendar (Day, Work week and Week); later the program boards.
   - Who does it: Jackrabbit's Instructor View (white where hours are on file, tinted for time off, grey stripes where nothing is entered) [4, 46]. ShiftCare's Team view, where a declined shift moves to a vacant section [5]. AlayaCare's vacant-shift view [6]. Jobber, which puts unassigned work in the same column as the team [7]. Classic Outlook's Schedule view [9].
   - Note: It is the layout most of the best tools are built around. FullCalendar has no pinned row, but it can sort the "Needs an instructor" lane first. Confirm the nonprofit license before turning it on [10].

2. **Make "someone's out" one step:** pick the person and the dates, and Roundup lists every lesson and shift they were on, with "Who could cover" beside each and a status (Covered by a named person, Assign later, Not needed), while Home stays red until each one is covered or marked not needed. *(Effort: M)*
   - Where: Needs, started from Home and from a person's pop-up.
   - Who does it: Jackrabbit creates a substitute record for each class when time off is entered; "Assign Later" keeps a red Critical alert, and only a substitute or "Not Needed" clears it [11, 12]. iClassPro marks an instructor absent for a date range, shows conflicts and offers "No Substitute" [47]. Salesforce Field Service has dispatchers log the absence first, then reschedule each appointment it flags [48].
   - Note: No reason is stored. The person shows as "Time off".

3. **Make "Who could cover" rank and explain:** keep people already at work first, give each person a plain reason ("taught this Tuesday 4 PM lesson 3 times", "18 h this week"), and list the people it leaves out with the reason ("would reach 42 h", "Archery until 1:15", "free 9–11:30 of 9–12"). *(Effort: M)*
   - Where: Needs (Who could cover) and Assignments.
   - Who does it: Deputy shows recommended staff first and gives reasons such as "Not trained" or "on leave" for the others, who can still be picked [13]. Planning Center lists people with no conflicts first and never blocks [27]. ShiftCare ranks by continuity, availability and hours [18]. AlayaCare ranks by skills, continuity, hours and distance [19]. When I Work folds people who can cover only part of a shift behind "+n requestors can take part of the shift" [29].
   - Note: Continuity comes from past events with the same program and time, never from participant records. Add a "Message in Teams" button that opens a group chat (NAC work accounts only) with the lesson already typed in. The manager presses Send, so Roundup itself still sends nothing [49].

4. **Forecast shortages two weeks out:** for each morning and afternoon of the next 14 days, compare lessons booked (Salesforce, the ski and equestrian sheets) with instructors available (availability answers, staff calendars), by program, to show lines like "Sat AM: 3 instructors short". *(Effort: M)*
   - Where: Needs (a new "Next two weeks" tab), a Home tile, and Team availability > Coverage. Sales and group reservations read the same numbers before selling more spots.
   - Who does it: ServiceTitan shows booked and available hours and capacity for each time window, with a skills mode [14]. RoomBoss counts bookings, instructors in use and instructors free by lesson type [15]. BeebeeSki counts free instructors each hour [16]. Deputy marks an area red when it has fewer staff than a count the manager sets [50].
   - Note: Roundup already flags "More lessons than staff to teach them" on Conflicts, one moment at a time. This turns it into a forward view. Half days and 14 days are Roundup's choices.

5. **Track qualifications and use them as a filter:** keep a staff-only list of what each person is cleared for (for example bi-ski, mono-ski, guiding blind or low-vision skiers, PATH Intl. instructor, CPR and first aid, van driver), with expiry dates where they apply. *(Effort: M)*
   - Where: Staff & hours (the list, and what expires in the next 30 days), Needs ("Who could cover" lists only cleared people) and Conflicts (a lesson whose instructor isn't cleared).
   - Who does it: ShiftCare marks qualifications Current or Expiring, flags them 30 days out and filters open shifts by qualification [5]. Jackrabbit alerts on certifications due in 30 days and shows skills when picking a substitute [11, 12]. Amilia filters its staff schedule by skill tags [51]. Salesforce Field Service drops anyone who fails a work rule before ranking the rest [52]. Wranglr and Volunteer Scheduler Pro let volunteers sign up only for roles they are approved for, with no expiry dates [3, 23]. Main Stay Therapeutic Farm tracks qualifications in Better Impact and prints who is qualified for each role [53].
   - Note: Today Roundup knows each person's role, department and level. The list would stay on NAC's machines with the rest of the real data.

6. **Put counts in every day header:** under each day in Day, Work week and Week, show one line such as "14 lessons · 2 no instructor · 3 need people · Vols 18 of 24", where each count shows only those cards. *(Effort: S)*
   - Where: Calendar; the same line on the program boards and the TV board.
   - Who does it: When I Work keeps a collapsible open-shifts row at the top and a daily counter row [28]. Microsoft Shifts has an "Open shifts" row [30]. Better Impact shows each date's counts of Vacant, Signed Up, Assigned and Confirmed on hover [26]. CareMaster sums each day's booked hours at the top of its roster [54].
   - Note: No product in this review puts all of this in each day header, and counts that open a list are Roundup's own step. Month already has its "N to fix" chips.

7. **Sort Home into "Act now", "Review soon" and "All clear":** "Act now" holds lessons with no instructor in the next 7 days and call-outs still set to "Assign later", "Review soon" holds volunteer gaps 8 to 14 days out and availability requests past due, and each line opens a filtered list. *(Effort: S)*
   - Where: Home, with the same lines on Needs and the TV board.
   - Who does it: Jackrabbit groups its dashboard alerts as Critical, Mild or No Alerts, and each alert opens a related report [12]. Salesforce Field Service has an "In Jeopardy" filter for work at risk [35]. ServiceTitan, once alerts are set up, outlines late appointments in red and lists them on an Alert tab [36, 37].
   - Note: A lesson with no instructor that starts soon should read "Starts in 1 h 20 min", then "Started with no instructor". The countdown is Roundup's own idea.

8. **Gather approvals in one list with a count:** availability answers, time off, drafts, cover requests and pickups go in one list for the approver's programs, with a count on Home and in the top menu, and the statuses Waiting, Approved, Declined, Withdrawn and Expired. *(Effort: S)*
   - Where: Team availability > To approve; the count on Home and in the top menu.
   - Who does it: When I Work has "Requests I Can Approve", a count on the bell and an "Expired" status for requests whose day has passed [29]. Microsoft Shifts splits requests into In progress and Completed [30]. Better Impact puts pending sign-ups on the admin dashboard [26].

9. **Add "I can't make it" to My schedule:** an instructor taps it on a lesson, the card shows "Cover requested" with an icon, the lesson moves to the top of Needs, and it stays the instructor's until a manager approves a replacement. *(Effort: M)*
   - Where: My schedule, Needs and the Calendar card.
   - Who does it: In Sling and 7shifts the person stays responsible until someone takes the shift and a manager approves [55, 56]. When I Work's "Get Shift Covered" disappears once the shift has started [57]. At Charleston Area Therapeutic Riding, volunteers send sub requests that the coordinator approves [3]. Since May 2026, Planning Center lets a volunteer hand a spot to an eligible teammate [58].

10. **List open spots people can claim:** My schedule shows "Open spots you could take" (matching the person's programs, level and availability), "I can take it" becomes a pending request, the manager picks one, and the others see "Filled". *(Effort: M)*
    - Where: My schedule and Needs.
    - Who does it: Daxko's GroupEx PRO sub board lists requests soonest first; instructors press "I CAN SUB IT!", the manager picks one, and the others are told the class was filled [59]. When I Work shows an open shift only to people who are qualified, free and not on time off [28]. AlayaCare lists each caregiver's reply to an offer [60]. Wranglr gives the spot to the first volunteer to respond [23].
    - Note: Some YMCAs leave GroupEx PRO's sub board switched off, so let each program choose.

11. **Show each horse's load where the day is planned:** each day cell on the Horses tab reads "2 of 3", the week column "9 of 12", and the Day sheet shows the same beside each horse; add checks for back-to-back lessons with no rest and for a week with no day off; print a weekly barn sheet. *(Effort: S)*
    - Where: Equestrian (Day sheet and Horses), Conflicts and the TV board.
    - Who does it: Wranglr sets usage limits for the whole herd or for one horse [21]. At a 2026 PATH Intl. regional conference, We Can Ride, a PATH Intl. member center, showed a "Weekly Horse Goes" chart that counts each horse's sessions by kind of work, and a session overview posted in the barn for all to see. It is a member's talk, not PATH guidance [61]. USHJA's guidance on rest between lessons and days off is written for hunter/jumper lesson horses [62].
    - Note: Roundup already checks lessons per horse per day and per week, on Conflicts. Never use rider weight. The limits are still to be confirmed with Equestrian; USU Extension cites PATH Intl. at no more than 3 working hours a day [63].

12. **Work out staff needed from ratios:** for Recreation, camps and Groups & Military, Needs works out staff needed from Salesforce's booked count and the program's ratio ("9 booked at 1:3 needs 3; 2 on it, 1 short") and recounts when bookings change. *(Effort: M)*
    - Where: Needs and Conflicts.
    - Who does it: Astalty's group ratios, from 1:2 to 2:5, adjust automatically when attendance changes [64]. Special Olympics Ontario's coaching policy sets ratios by sport (3:1 for alpine and Nordic skiing) and doesn't count lifeguards in swimming ratios [65].
    - Note: Roundup's Booking page already uses support ratios for new groups, and the ratios still need NAC sign-off. A ratio belongs to the program, never to a person's support needs.

13. **Print day sheets:** a Print panel on the boards and Calendar with one page per instructor (ski lineup) or per horse (barn sheet), the key on or off, "Hide names" for copies posted on a wall, "Include free people", and a stamp such as "Printed 7:42 AM. Check Roundup for changes." *(Effort: S)*
    - Where: Program boards; Calendar (Day, Week and Agenda).
    - Who does it: iClassPro prints roll sheets one per instructor, with the legend on or off [66]. ACTIVE Net prints a day grid of rooms and resources, with an option to leave out customer details [67]. Jackrabbit prints its calendar views and can include instructors with no classes [4]. DaySmart prints each group on its own page [68]. Outlook for desktop has Weekly Agenda and Calendar Details print styles [69].
    - Note: No tool we found stamps the print time. BeebeeSki warns that a printout is only a snapshot [16]; the stamp says so on the paper.

14. **Save and share views:** save a set such as "Equestrian · Week · Problems only" as a named button above the calendar, share it with a role, and keep it in the web address so a bookmark or a Teams message opens the same view. *(Effort: S)*
    - Where: Calendar and program boards.
    - Who does it: ACTIVE Net's Quick Views (up to 300 personal and 300 shared) [70]. CivicPlus saved views, shared with up to 50 staff [71]. Resource Guru, which saves every setting in the web address [72]. Float's personal and shared views [73].
    - Note: Roundup already keeps the day and the chosen programs in the address.

15. **Show places as Free, Part, Full or Closed:** rows for lodge rooms, meeting rooms, the climbing wall, vans and horses, columns for days or half days, each cell saying Free, Part, Full or Closed with an icon, and trips reading "Out · due back 4:30" from calendar times. *(Effort: M)*
    - Where: Vehicles & rooms (or a Places choice in Calendar) and the TV board.
    - Who does it: CivicPlus marks each facility on each day Available, Partly booked, Full or Closed [32]. Jackrabbit's Room View has a "No Room Assigned" column [4]. Jane's Rooms view has an "Other" column for work with no room [74]. BeebeeSki records ski areas and meeting points and blocks out transfer time [16].
    - Note: Never GPS. Times come from the calendars.

16. **Add a session view to Equestrian:** one row per weekly lesson slot and one column per week of the session, showing instructor, horse and volunteer count, marked only on weeks where something changes or a volunteer spot is open. *(Effort: M)*
    - Where: Equestrian (Volunteer spots, or a new Series tab); later weekly ski and Recreation series.
    - Who does it: Volunteer Scheduler Pro's "Repeats" keeps the same volunteers on a lesson for a 6- or 12-week session [3]. AlayaCare offers one visit or the whole series to a caregiver [60].
    - Note: No product we found shows weeks across like this; the grid is Roundup's own. Volunteers are counted, never named.

17. **Set staffing targets in availability requests:** when a ski or equestrian availability request goes out, give day types (holiday weeks, Saturdays) a needed count and each person a minimum number of days, so Requests shows "12 offered of 18 needed" and lists people under their minimum. *(Effort: M)*
    - Where: Team availability > Requests.
    - Who does it: flaik sets Required Staff and a Daily Limit for each day, tracks minimum commitments, and warns when a group can no longer meet them [17, 75]. POWDR, whose resorts include Snowbird and Woodward Park City, partnered with flaik in 2020 [76].
    - Note: flaik sets targets per day; half days would be Roundup's choice.

18. **Make availability answers sharper:** add "prefer" to My availability, lock answers after the due date (later changes go to To approve), remind only people who haven't answered, and let managers mark days when time off can't be requested. *(Effort: M)*
    - Where: My availability and Team availability.
    - Who does it: When I Work marks preferred and unavailable times on the schedule, and can require days of notice for time off [77, 78]. Shiftbase has an editing deadline and reminds only people who haven't answered [79]. Quinyx locks availability automatically [80]. Sling can mark days with "time off requests not allowed" [81].
    - Note: Roundup already has due dates and a list of who hasn't answered.

19. **Show each person's load beside their name:** "5.5 of 8 h today · 31 of 40 h this week" as a bar and a word (Light, Full, Over), using the same hour limits as Conflicts. *(Effort: S)*
    - Where: Program boards, the People view, Needs and Staff & hours.
    - Who does it: Zoho FSM shows each person's utilization, from Underutilized to Overbooked [82]. Float turns the background red when someone is over capacity [83]. Resource Guru shows an availability bar for each person [34].

20. **Add day-of check-in:** a tablet in the lodge or barn lets instructors tap in, and Home and the TV board flag a lesson starting within 15 minutes whose instructor hasn't checked in, with volunteers shown as a count ("6 of 8 in"). *(Effort: L)*
    - Where: Home and the TV board, plus a tablet.
    - Who does it: ShiftCare alerts when someone clocks in late [84]. Volgistics has a sign-in kiosk (VicTouch) [85]. VolunteerHub checks volunteers in by kiosk, QR code or daily code [86]. RoomBoss runs roll-call on a tablet [87].
    - Note: Check-ins would be stored only in Roundup, and adding them needs the same sign-off as any new data Roundup keeps. No GPS.

Also worth doing, but lower for program managers: an alert on Sales when a spot opens on a waitlisted lesson, as Jackrabbit has [88]; an office board with one tile per program, like the patient-tracking boards used in health care, which show only initials on large screens [89]; and a rotation grid for group days. The rotation grid is Roundup's own idea: DaySmart and CampBrain split a group into teams, but no source we checked shows teams rotating through stations [68, 90].

## 4. Calendar: an Outlook-grade checklist

Each item says what to build. "Today" says what Roundup's Calendar already does.

**Header**

1. **Toolbar in Outlook's order.** One row: Today, back, forward, the date range ("December 14–18, 2026"), then Day, Work week, Week, Month and Agenda. Add "Split by" beside the views (None, Program, Person, Horse, Place) for Day, Work week and Week. Leave it out of Month: Google's side-by-side view works in Day only [91], and Outlook users reported in 2023 and 2024 that Split view didn't work in Month [92]. Today: everything but Split.
2. **Day headers that count.** Weekday and date, left-aligned ("Mon 14"), with today marked by a bar across the top and its name in the heading color. Under each name, one small line of counts that work as buttons: "14 lessons · 2 no instructor · 3 need people · Vols 18 of 24". Hide counts of zero, and show "All ready" with a check when nothing is wrong. Cue: When I Work's daily counter row [28]. Today: the date and today's bar.
3. **Legend chips in place of the Key note.** Swap the text in the Key pop-up for a row of chips that count what is on screen: "No instructor 3 · Needs people 5 · Hold 2 · Conflict 1 · Draft 1". One click fades every other card, which stays readable; a second click hides them. This replaces the "Problems only" switch. Cue: Resource Guru's Action Drawer lists what needs action and jumps to each booking [72]; the counts and the fading are Roundup's own design.
4. **Saved views.** A row of named buttons under the toolbar ("Barn week", "Lodge and vans", "Weekend problems"), each also a link that reopens the same view, calendars, filters and day [70, 71, 72].

**Cards**

5. **Card anatomy.** Top to bottom: (1) a status line, only when something is wrong, with an icon and words ("No instructor", "Needs 2 volunteers", "Conflict"); (2) the program in small capitals, then the title; (3) the instructor, or "NO INSTRUCTOR"; (4) riders, volunteers, horse and place. Write volunteers as "Vols 2 of 3", not "Vols 2/3", which can read as a date. Week cards leave out the time, because the grid shows it; Day and Agenda show start and end. Today: all of this except the "2 of 3" wording.
6. **Short cards.** When a card is too short for everything (a 30-minute lesson in Week), keep the status line and the program, and move the rest to the peek (item 16) and the spoken name. Never cut a word in half. Today: titles wrap between words, and a long program name ends in "…".
7. **Color plus a word, always.** The calendar's own color is a bar on the left of every card, as each calendar keeps its own color in Outlook [38]. Red or orange fills only cards with a problem. Every color comes with an icon and a word: holds and requests are hatched and labeled, drafts are dotted and labeled, cancelled events are struck through. Outlook's color categories also pair each color with a name [40]. Every state must meet the contrast level of the web accessibility standard (WCAG AA) in light, dark and high contrast; Roundup's branding tests check this. Today: done.
8. **Overlaps.** At most 2 cards side by side in Week and 4 or 5 in Day, then a "+2 more" button that opens a list. Several lessons at the same time on one calendar fold into one counted block ("6 ski lessons · 2 no instructor") that opens a list. Problems sort first in every stack. Today: done.

**Grid**

9. **Now line.** A dashed 2-pixel line across today's column with a dot at the time axis, in the one accent color, and the view opens an hour before now. Give the line a spoken label ("Now, 10:42 AM"). Cue: Jackrabbit draws a red current-time line in its Day and Room views [4]. Today: everything but the label.
10. **Time scale and hours.** Offer 15, 30 or 60 minutes per row; Outlook offers 5 to 60 [39]. Fit the hours to what is on screen, from half an hour before the first event to half an hour after the last, with an "All hours" switch. Keep the shading outside business hours; Jobber, too, leaves business hours white and mutes the rest [7]. Today: always 6 AM to 10 PM in 30-minute rows.
11. **Density.** Keep Roomy and Compact, and add "Fit to screen", which grows cards on large monitors so a whole ski or barn day fits without scrolling. Google added Responsive, Comfortable and Compact settings in July 2026 [42].
12. **All-day row.** Lodge nights, time off and trips sit in a short row above the grid. Time off reads "Time off", never a reason. Past three items, the row shows "+N more".

**Views**

13. **People view.** With Split by Person, Horse or Place: one column per person in Day and one row per person across Week; a "Needs an instructor" lane first; empty columns hidden; white where hours are on file, tinted and labeled "Time off" when the person is off, striped where nothing is on file. A lesson with two instructors, or with a horse, shows in each of their lanes. On a phone it becomes a list grouped by person. Cue: Jackrabbit's Instructor View, and the "No Room Assigned" column in its Room View [4, 46]; Teamup hides empty columns [44]; desktop Outlook's Scheduling Assistant shows each person's busy, tentative and outside-working-hours time as a row [93].
14. **Month.** One chip per day with problems ("3 to fix"), red with a cross when any lesson has no instructor; click a day to open it. No Split in Month. Today: done.
15. **Agenda.** Each line starts with the calendar's name and the status words. Point screen-reader users to Agenda, as Google points them to its schedule view [43]. Today: done, except the pointer.

**Interaction and accessibility**

16. **Peek on hover or keyboard focus.** Pointing at a card, or tabbing to it, shows who is on it, what is missing and which rule it breaks, with "Who could cover" and "Open details" buttons. It stays open while the pointer is on it and closes with Esc, as the web accessibility standard asks of pop-ups (WCAG 1.4.13). Cue: Salesforce's scheduling console shows details and quick actions on hover, and ServiceTitan shows details on hover [94, 95]. Opening it on keyboard focus is Roundup's own addition. The calendar part Roundup uses today doesn't pass hover to the app, so this is easier after the move to Azure.
17. **Keyboard.** Tab reaches every card and Enter opens it. Add shortcuts, off until switched on in Accessibility & display: t for today; d, w, m and a for the views; j or n forward; k or p back; g to go to a date; / to search; ? for the list. Google uses most of these letters and has a setting to turn them on; Outlook on the web opens its list with Shift+? [41, 96]. "k" and "p" for back, and starting switched off, are Roundup's choices. Today: Tab and Enter.
18. **Screen readers.** Each card's spoken name gives status, program, time, instructor and what is missing, in that order. Days are read as dates and cards in time order, and the date picker and the scrolling grid can be reached by keyboard. Test with NVDA, a free screen reader, against the problems Teamup's own January 2025 accessibility report lists: dates read as plain text, events read out of order, and a date picker and scroll area the keyboard can't reach [97]. Google reads an event's details aloud with Alt+1 to 7 [43].

**Print and phone**

19. **Print.** A Print button for Day, Week and Agenda: portrait or landscape, one day per page, the key at the foot, and an icon and words on every status so the page reads in black and white. Stamp each page "Printed 7:42 AM. Check Roundup for changes." Cue: Outlook's desktop print styles and Google's print options (orientation, font size, hide weekends) [69, 98]. Black and white, one day per page and the stamp are Roundup's additions. Today: print styles for the boards.
20. **Phone.** Under 640 pixels wide the calendar opens as Agenda, with Today, back, forward and a view menu on one line, rows at least 2.5rem tall that react to a tap anywhere on the row, and the "Bigger buttons" setting for larger targets. My schedule should open on today on a phone and on the week on a computer, as flaik's My Schedule does [20]. Today: Agenda on phones, the folded filter panel and the Bigger buttons setting.

## 5. Where Roundup is already ahead

- **One view across systems that don't talk to each other.** Roundup reads Salesforce bookings, Outlook shared calendars, the ski and equestrian Google Sheets, lodge reservations, group bookings and volunteer shifts (a HandsOn Connect file). Each product in this review covers one slice. Even city recreation departments on ACTIVE Net add inclusion support on the side: Kitchener offers one-to-one support as a separate program, and Columbus uses a request form after registration [99, 100].
- **Readiness, not just booking status.** Tools such as ACTIVE Net color a booking by its booking status: green for confirmed, orange or yellow for pending, grey for closed [70]. Roundup colors each lesson by whether it is ready to run, with instructor, volunteers and horse taken together. It never relies on color alone: every state has an icon and words.
- **Rules checked before anyone acts.** Roundup checks 24 scheduling rules, including double-booked people, vans, rooms and horses, hour limits and days off, horse work limits, equipment pools and lodge turnovers. Each hit comes with a plain message and a suggested fix. Assignments shows what a draft would break before it is added, the way ShiftCare checks a roster before it goes out and Salesforce Field Service drops anyone who fails a work rule [18, 52].
- **"Who could cover" already applies NAC's rules.** It lists people already at work first (no extra hours), shows each person's hours this week and what they have just before and after, and leaves out anyone who would break an hours, days-off or double-booking rule. iClassPro shows conflicts when you pick a substitute [47], and Deputy filters by training, availability and leave [13]. Roundup's list also applies NAC's hour limits and days off.
- **Read-only, so it is safe to try.** Roundup never creates, changes or deletes anything in Outlook, Salesforce, GoMeddo or HandsOn Connect. Plans stay drafts inside Roundup, and anything meant for another system leaves as a file a person checks first. Staff keep the tools they use now.
- **Built for a schedule that lives in several places.** Roundup compares the ski sheet with Salesforce by half day, and the Equestrian sheet with the Outlook calendar and GoMeddo, so a mismatch shows up before it becomes a missed lesson.
- **Privacy by design.** Roundup keeps no medical details, weight, age, contact details or payment fields. Riders appear as initials, volunteers are counted rather than named where the rules require it, and time off never asks why. Some tools in this review match rider weight to horses (Wranglr) or track instructors by GPS (flaik's Mountain View) [22, 101]. Roundup leaves both out on purpose.
- **Built for the screens NAC uses.** The ski lodge's TV board refreshes its schedule every 15 seconds without reloading the page, lists the shifts still to pick up in the coming days (what still needs an instructor, staff or volunteers), and warns when the data behind it is more than 90 minutes old. CivicPlus added a full-screen front-desk view only in April 2026 [102]. Roundup has a phone layout and settings for text size, high contrast, an easier-to-read font, bigger buttons, reduced motion, dark mode, and lists in place of timelines. Teamup's own accessibility report shows how easy this is to get wrong [97].
- **Buying instead wouldn't close the gap.** Lumary, a disability-care product built on Salesforce, is made for Australian disability and aged care; on ProductReview it has 2.4 out of 5 from 17 reviews, with complaints about cost and change requests [103, 104]. Salesforce's own dispatch product, Field Service, needs Service Cloud plus dispatcher licenses and is built around mobile technicians and travel [35, 105]. Microsoft Shifts comes with Teams and handles staff swaps and offers [30, 31], but it has no lessons, volunteers or horses.

**Say plainly**

- Roundup shows the latest data pull, and the header says when it was taken ("Data as of ..."). The TV board can only be as fresh as that pull.
- This draft has no sign-in. "View as" stands in for roles until the Azure version adds Microsoft sign-in.
- Several rule limits, such as horse limits, support ratios and sales settings, still need NAC sign-off.
- The biggest gaps against the best tools are in section 3: a People view, a call-out flow, reasons in the cover list, and a two-week forecast.
- HandsOn Connect has a new owner. Better Impact bought Galaxy Digital in March 2026 and now lists HandsOn Connect as its Salesforce product [106, 107]. Ask about its plans and data exports. Because Roundup reads a file, a change of volunteer tool would mean a new reader in Roundup, not a new system.

## 6. Unconfirmed

These came up in the research but the second check couldn't confirm them. None of them is relied on above.

- **Lumary's matching features:** a suitability percentage for each worker, a list of rule breaks against the roster, and a dashboard of workers' "Interested" or "Not interested" replies. Lumary's help centers refused access, so these rest only on search-engine text.
- **Humanity (TCP Software) at Waterville Valley Adaptive Sports:** couldn't be checked.
- **NSCD (Winter Park) on Volgistics:** the page saying NSCD volunteers sign in with Volgistics now returns "not found", and NSCD's volunteer sign-up now points to what looks like a Salesforce portal.
- **BOEC keeping volunteer and ski-lesson data in Salesforce:** seen only in a search summary of a 2024 job posting.
- **Special Olympics Colorado on TeamSnap, and Renew Therapeutic Riding Center on Bloomerang Volunteer:** not confirmed.
- **SimplePractice's calendar:** coloring by status, service or clinician, a thin location stripe, and fading appointments that don't match a filter. Its help pages refused access. The fading idea in section 4 is treated as Roundup's own design.
- **Rock Gym Pro:** a minimum number of instructors per class, a report of classes still needing instructors, and understaffed classes shown in red on its calendar. Its help pages refused access; only search text supports these.
- **Daxko Operations "sub-rosters"** for splitting camp groups: the page needs a login.
- **iClassPro:** an asterisk on roll sheets for dates with a substitute.
- **Deputy:** offers sent by push notification, a list of who declined, and a reviewer's complaint that managers can't approve everything on a phone (Deputy's release notes say managers can now approve swaps on a phone).
- **When I Work:** a reviewer's complaint that its month view is hard to customize.
- **VolunteerHub:** a setting that allows check-in only in the hour before a start.
- **Better Impact:** the meaning of its volunteer icons (for example, a circle for an open shift).
- **GE HealthCare Command Center:** a 30-second refresh. It appears in a footnote of a 2021 article whose main text says the Oregon system updated every five minutes.
- **PATH Intl. horse hours:** USU Extension cites PATH Intl. at no more than 3 working hours a day, which was confirmed. A 2020 survey summary on madbarn.com gives 6 hours a day; that wasn't checked. Ask PATH Intl. before changing Roundup's horse limits.
- **Outlook for Mac colors:** users reported in June 2026 that Busy, Tentative and Working Elsewhere had become nearly the same color. Not checked, but it shows why Roundup never signals by color alone.
- **HandsOn Connect's ratings** (G2: 3.8 from 10 reviews; Capterra: 4.1 from 23): not checked.
- **Microsoft Shifts as a future read-only source for Roundup:** whether NAC's Microsoft 365 setup allows it is unconfirmed.
- **The waitlist alert** in section 3 depends on whether NAC's Salesforce data keeps a waitlist count for each session after a cancellation.
- **Siriusware's "preferred or required" qualifications:** from a 2015 manual read only through a search index.

## 7. Sources

1. Adaptive Sports Connection: 2026 snow sports volunteer handbook: https://adaptivesportsconnection.org/vol/2026_ASC_SnowSports_Volunteer-Handbook-web.pdf
2. Adaptive Sports Center (Crested Butte): volunteer hub: https://www.adaptivesports.org/volunteer
3. Volunteer Scheduler Pro: Charleston Area Therapeutic Riding: https://volunteerschedulerpro.com/blog/vsp-spotlight-charleston-area-therapeutic-riding
4. Jackrabbit Class: calendar views: https://help.jackrabbitclass.com/help/choose-activity-calendar-view
5. ShiftCare: scheduling software (Team view, vacant shifts, Job Board, qualifications): https://shiftcare.com/ca/platform/scheduling-software
6. AlayaCare: aged and disability care rostering: https://alayacare.com/en-au/aged-and-disability-care-rostering-software/
7. Jobber: day view of the schedule: https://help.getjobber.com/en/articles/day-view-of-the-schedule-new-schedule/
8. RoomBoss SSMS: allocating lessons to instructors: https://docs.roomboss.com/docs/ssms/operations-processes/instructors/allocate-lessons-to-instructors
9. Microsoft Q&A: Schedule view in new Outlook (April 2026): https://learn.microsoft.com/en-us/answers/questions/5874644/new-outlook-calendar
10. FullCalendar: license: https://fullcalendar.io/license
11. Jackrabbit Class: substitutes: https://help.jackrabbitclass.com/help/substitutes
12. Jackrabbit Class: dashboard alerts: https://help.jackrabbitclass.com/help/dashboard-alerts
13. Deputy: last-minute changes and Find replacement: https://help.deputy.com/hc/en-au/articles/5943784368655-How-do-I-manage-last-minute-changes-to-the-schedule
14. ServiceTitan: Adjustable Capacity Planning: https://help.servicetitan.com/docs/adjustable-capacity-planning-acp-overview
15. RoomBoss SSMS: checking availability: https://docs.roomboss.com/docs/ssms/sales-processes/how-to-check-availability
16. BeebeeSki: instructors' board: https://beebeeboard.com/beebeeski/en/tabellone-maestri
17. flaik knowledge base: creating an availability calendar: https://knowledgebase.flaik.com/flaik-knowledge-base/for-sups-managers/availability/creating-a-calendar/creating-a-calendar-2
18. ShiftCare: AI features (Replace a carer, Roster Signals): https://shiftcare.com/platform/ai
19. AlayaCare: Visit Optimizer: https://alayacare.com/visit-optimizer/
20. flaik: scheduling: https://flaik.com/en/product/scheduling
21. Wranglr: FAQs (horse usage limits): https://wranglr.app/wranglr-faqs/
22. Wranglr: features: https://wranglr.app/features/
23. Wranglr: volunteer roles and sign-up: https://wranglr.app/beta/
24. VolunteerHub: waitlists: https://support.volunteerhub.com/support/solutions/articles/60000610976-applying-waitlists-to-your-events
25. VolunteerHub: expirations: https://support.volunteerhub.com/support/solutions/articles/60000610975-3-ways-to-use-expirations
26. Better Impact: guide to scheduling: https://implementation.betterimpact.com/en/articles/18325829-comprehensive-guide-to-scheduling
27. Planning Center: scheduling conflicts and blockouts: https://help.planningcenter.com/en/142878-scheduling-conflicts-and-blockouts.html
28. When I Work: how OpenShifts work: https://help.wheniwork.com/articles/how-openshifts-work/
29. When I Work: processing OpenShift requests: https://help.wheniwork.com/articles/process-openshift-requests
30. Microsoft Shifts: open shifts, swaps and offers: https://support.microsoft.com/en-au/teams/shifts/request-open-shifts-swap-or-offer-shifts-in-shifts
31. Microsoft Learn: managing the Shifts app: https://learn.microsoft.com/microsoftteams/expand-teams-across-your-org/shifts/manage-the-shifts-app-for-your-organization-in-teams
32. CivicPlus Recreation Management: facility schedule Day View: https://www.civicplus.help/recreation-management/docs/facility-schedule-day-view
33. Jane: resource booking: https://jane.app/guide/resource-booking
34. Resource Guru: clashes and availability: https://help.resourceguruapp.com/en/articles/1955778
35. Salesforce Trailhead: manage service appointments: https://trailhead.salesforce.com/content/learn/modules/field-service-dispatcher-console-for-dispatchers/manage-service-appointments
36. ServiceTitan: new daily and weekly dispatch board: https://help.servicetitan.com/docs/use-the-new-daily-and-weekly-dispatch-board
37. ServiceTitan: job tray: https://help.servicetitan.com/docs/use-the-job-tray-on-the-new-daily-and-weekly-dispatch-board
38. Outlook: view multiple calendars at the same time: https://support.microsoft.com/en-us/outlook/calendar/view-multiple-calendars-at-the-same-time-in-outlook
39. Outlook: change the calendar time scale: https://support.microsoft.com/en-US/outlook/calendar/change-the-calendar-time-scale-in-outlook
40. Outlook: color categories: https://support.microsoft.com/en-US/outlook/calendar/assign-a-color-category-to-a-calendar-event-in-outlook
41. Google Calendar: keyboard shortcuts: https://support.google.com/calendar/answer/37034?hl=en
42. Google Workspace Updates: Calendar on large monitors (July 2026): https://workspaceupdates.googleblog.com/2026/07/updated-options-to-better-view-google-Calendar-on-large-monitors.html
43. Google Calendar: using a screen reader: https://support.google.com/calendar/answer/6101541?hl=en
44. Teamup: Scheduler view: https://calendar.teamup.com/kb/scheduler-view/
45. Teamup: Timeline view: https://calendar.teamup.com/kb/the-timeline-view/
46. Jackrabbit Class: staff availability: https://help.jackrabbitclass.com/help/staff-availability
47. iClassPro: marking an instructor absent and assigning a substitute: https://support.iclasspro.com/hc/en-us/articles/4420528113815
48. Salesforce Trailhead: handle the unexpected: https://trailhead.salesforce.com/content/learn/modules/field-service-dispatcher-console-for-dispatchers/handle-the-unexpected
49. Microsoft Learn: Teams deep links: https://learn.microsoft.com/en-us/microsoftteams/platform/concepts/build-and-test/deep-link-teams
50. Deputy: staff coverage: https://help.deputy.com/hc/en-au/articles/4688843118223
51. Amilia SmartRec: staff management: https://help.amilia.com/en/articles/3433604-staff-management
52. Salesforce Trailhead: scheduling policies: https://trailhead.salesforce.com/content/learn/modules/field-service-lightning-scheduling-basics/examine-scheduling-policies
53. Better Impact: Main Stay Therapeutic Farm case study: https://www.betterimpact.com/case-studies/main-stay-therapeutic-farm
54. CareMaster: NDIS rostering: https://caremaster.com.au/ndis-rostering-software
55. Sling: available shifts, swaps and offers: https://support.toasttab.com/en/article/Sling-by-Toast-Available-Shifts-Shift-Swaps-and-Shift-Offers
56. 7shifts: offering a shift: https://kb.7shifts.com/hc/en-us/articles/4417505264787
57. When I Work: processing absences: https://help.wheniwork.com/articles/processing-absences-computer
58. Planning Center: volunteer replacements (May 2026): https://www.planningcenter.com/changelog/services/new-volunteer-replacements-for-your-teams
59. GroupEx PRO: instructor guide: https://groupexpro.com/docs/InstructorGuide.pdf
60. AlayaCare: shift offers: https://alayacare.com/blog/feature-highlight-shift-offers/
61. PATH Intl. 2026 Region 6 conference: equine tracking systems: https://pathintl.org/wp-content/uploads/2026/03/2026-PATH-Intl.-R6-Conf.-H1-Equine-Tracking-Systems.pdf
62. USHJA: lesson horse workload: https://www.ushja.org/application/files/6216/5531/9296/LessonHorseWorkload.pdf
63. USU Extension: starting an equine-assisted services program: https://extension.usu.edu/ceas/research/starting-an-equine-assisted-services-program
64. Astalty: group activities and ratios: https://astalty.com.au/features/group-activities
65. Special Olympics Ontario: coach ratio policy 7000-209: https://www1.specialolympicsontario.com/resources/wp-content/uploads/sites/39/2019/03/7000-209-2.pdf
66. iClassPro: roll sheets report: https://support.iclasspro.com/hc/en-us/articles/218570338-Roll-Sheets-Report
67. ACTIVE Net: daily multi-resource calendar report: https://help.aw.active.com/ActiveNet/standard/en_US/report_Calendar-Daily_Multi-Resource.htm
68. DaySmart Recreation: activity groups: https://help.daysmartrecreation.com/en/articles/9301420-generate-activity-groups
69. Outlook: print a calendar: https://support.microsoft.com/topic/ad03c408-1607-4a24-8b35-2c9f46930760
70. ACTIVE Net: resource calendar: https://help.aw.active.com/ActiveNet/standard/en_US/New_Resource_Calendar.htm
71. CivicPlus Recreation Management: saved views: https://www.civicplus.help/recreation-management/docs/create-and-share-saved-views-for-facility-schedule
72. Resource Guru: schedule, Action Drawer and saved views: https://help.resourceguruapp.com/en/articles/1957762
73. Float: Views: https://support.float.com/en/articles/8282472-views
74. Jane: room booking: https://jane.app/guide/room-booking
75. flaik knowledge base: creating a group: https://knowledgebase.flaik.com/flaik-knowledge-base/for-sups-managers/availability/creating-your-group/creating-your-group-1
76. snowsports.org: flaik and POWDR partnership (2020): https://snowsports.org/flaik-and-powdr-partner-to-enhance-ski-school-experience
77. When I Work: scheduler reference guide: https://help.wheniwork.com/articles/scheduler-reference-guide-computer
78. When I Work: setting availability: https://help.wheniwork.com/articles/setting-your-availability-computer
79. Shiftbase: availability rules: https://help.shiftbase.com/availability-rules
80. Quinyx: auto-lock and reminders: https://quinyx.helpdocs.io/l/en/article/wrjkxkdmkf-auto-lock-and-reminders
81. Sling: unavailability and time off: https://support.toasttab.com/en/article/Sling-by-Toast-Unavailability-and-Time-Off
82. Zoho FSM: agent utilization: https://help.zoho.com/portal/en/kb/fsm/schedule-and-dispatch/articles/agent-utilization
83. Float: get to know your schedule: https://support.float.com/en/articles/10629132-get-to-know-your-schedule
84. ShiftCare: rostering software (late clock-in alerts): https://shiftcare.com/platform/rostering-software
85. Volgistics: volunteer scheduling: https://www.volgistics.com/volunteer-scheduling.htm
86. VolunteerHub: volunteer check-in: https://volunteerhub.com/platform/volunteer-check-in
87. RoomBoss: Snowsports School Management System: https://www.roomboss.com/ssms/
88. Jackrabbit Class: waitlists: https://help.jackrabbitclass.com/help/waitlist-enrollments
89. HST Pathways: patient tracking boards: https://www.hstpathways.com/blog/what-are-patient-tracking-boards/
90. CampBrain: special-needs camps: https://campbrain.com/special-needs/
91. Google Calendar: see calendars side by side: https://support.google.com/calendar/answer/37189
92. Microsoft Q&A: calendars side by side in new Outlook: https://learn.microsoft.com/en-us/answers/questions/1245691/new-outlook-how-to-view-multiple-calendars-side-by?page=2
93. Outlook: Scheduling Assistant: https://support.microsoft.com/en-us/outlook/use-the-scheduling-assistant-and-room-finder-for-meetings-in-outlook
94. Salesforce Trailhead: modify appointments in the Gantt: https://trailhead.salesforce.com/content/learn/modules/scheduling-console-basics/modify-appointments-in-the-gantt
95. ServiceTitan: daily dispatch board: https://help.servicetitan.com/docs/use-the-daily-dispatch-board
96. Outlook: keyboard shortcuts: https://support.microsoft.com/en-us/office/keyboard-shortcuts-for-outlook-3cdeb221-7ae5-4c1d-8c1d-9e63216c1efd
97. Teamup: accessibility conformance report (January 2025): https://www.teamup.com/wp-content/uploads/2025/01/2025-01-03_Teamup_Accessibility_Conformance_Report_VPAT.pdf
98. Google Calendar: print your calendar: https://support.google.com/calendar/answer/41067?hl=en
99. City of Kitchener: inclusion support: https://www.kitchener.ca/en/recreation-and-sports/how-to-request-inclusion-support.aspx
100. Columbus Recreation and Parks: accommodation requests: https://columbusrecparks.com/?p=4682
101. flaik: Mountain View: https://flaik.com/en/product/mountain-view
102. CivicPlus Recreation Management: release notes (April 2026): https://www.civicplus.help/recreation-management/docs/release-notes-17
103. Lumary (built on Salesforce): https://lumary.com.au
104. ProductReview.com.au: Lumary reviews: https://www.productreview.com.au/listings/lumary
105. Salesforce: Field Service pricing: https://www.salesforce.com/service/field-service-management/pricing/
106. Better Impact acquires Galaxy Digital (March 2026): https://www.prweb.com/releases/better-impact-acquires-galaxy-digital-to-form-the-definitive-technology-platform-dedicated-to-volunteerism-302709167.html
107. Better Impact: products: https://www.betterimpact.com/products
