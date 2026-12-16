# Backlog (after Dec 16, 2026)

What the Dec 16 review and audits found but did not reach. Highest value first. Phase 4 and 5 items
need writes to other systems and the owner's approval before any work starts.

## Next (read-only, no approvals needed)
1. **Needs strip by status:** color its counts by each event's status (red when nobody is teaching),
   not by the kind of need. (REVIEW #5)
2. **CE roster importer:** read the Continuing Ed Sign Up workbook into `ski_ce_trainings.csv` (date,
   time, place, how many signed up; counts only) and the Training Schedule workbook into training
   events with their leads. (WORKFLOW step 5)
3. **Front-of-house and back-of-house importers** once the team shares Excel copies (counts only).
4. **First-open speed:** warm the cache after `/refresh-data`, or save rule results in the snapshot.
   (REVIEW #6)
5. **Faster tests:** share one sample snapshot across page tests. (REVIEW #7)
6. **Phone Home:** one "Filters" popover; tiles in a single scrolling row. (MOBILE_AUDIT #5, #6)
7. **Ski Today on a phone:** day picker as one row (select box or scrolling chips). (MOBILE_AUDIT #8)
8. **Split `roundup/ui.py`** into cards, details, strip and CSS modules; one module per program in
   `views/programs/`. (REVIEW #8, #9)
9. **Agenda conflict rows:** a lighter conflict mark than the full-width dashed outline. (MOBILE_AUDIT #4)
10. **Calendar toolbar:** keep Problems only and Key on the same row as the views at 1440px.
11. **Ski & Snowboard Outlook calendar:** turn on once it is shared (`OUTLOOK_CALENDARS`,
    `SKI_CALENDAR_SHARED`).
12. **Parking:** spots taken per day (N of 18), counts only, if the ski team wants it. Never names or
    plates.

## Phase 4: edit in Roundup (needs approval)
- Assign an instructor from Roundup and write it back to the ski sheet.
- Instructor and volunteer availability written to their own sheet or store (exists in Roundup's
  store today; the sheets don't see it).
- CE sign-ups and parking sign-ups in Roundup instead of the sheets.
- Send the two-week schedule to instructors from Roundup (outbound mail).

## Phase 5: other systems (needs approval and IT)
- Salesforce writes (move a booking between half days), with an approval step.
- HandsOn Connect import file for volunteer shifts.
- Azure: create the App Service, Entra app roles and file share (see AZURE_READINESS.md).
