# Ski shift pick-up: how it could work

A design note for the Ski & Snowboard team's ask (S47, S48 in the ski handoff): instructors hand a
lesson to each other, and a manager says yes before the schedule changes. Nothing here is built. It
describes the flow in terms of who does what, how it differs from what Roundup does today, and two
places it could live. It recommends neither; the owner, Leadership and the ski team decide.

## The flow, step by step

1. **An instructor gives up a lesson.** Either they ask for time off at least 14 days ahead, or they
   offer one of their shifts to the other instructors. No reason is asked for or kept.
2. **It shows under "Shifts to pick up".** The other ski instructors see the lesson: the day, morning or
   afternoon, the resort and the kind of lesson. Never the participant's name or support needs.
3. **Another instructor taps "Pick up".** They say they will teach it. Until a manager answers, the
   first instructor stays on the lesson.
4. **A missing check-off warns, and doesn't block.** If the instructor who picked it up isn't checked off
   for that kind of lesson, the pick-up still goes through, with a plain warning for both the instructor
   and the managers. A manager may reshuffle the day's lessons so it works.
5. **The managers approve or decline.** A Ski & Snowboard program manager, or Leadership, says yes or
   no. Declining leaves the first instructor on the lesson, and the shift goes back to the list.
6. **On approval the schedule changes, and both instructors are told.** The lesson now shows the new
   instructor, and both get a message: the one who gave it up and the one who picked it up.

## How it differs from what Roundup has today

| What Roundup has | Who starts it | What happens next | How the ski pick-up differs |
|---|---|---|---|
| **Offered shifts** (Open needs > Offer this shift; "Pick it up" on Home) | A program manager, for a shift that already needs someone | The first person to confirm is put on it, once Roundup checks they're still free. No approval after the pick-up: offering it was the manager's yes | The instructor starts it, for their own lesson, and a manager approves after the pick-up |
| **Confirm / Can't make it** (Home, My schedule) | The person on the shift | "Can't make it" takes them off at once, and the shift needs someone again | The first instructor stays on until the swap is approved, so the lesson is never left with nobody |
| **Time off** (My availability, My schedule's Ask for time off) | The instructor | A program manager approves it. Nobody is found to cover: the lessons then need an instructor | Time off and its cover travel together, with a named instructor ready to take the lesson |
| **"I can take this"** (Open needs, W3) | A staff member free for an open need | The managers see the raised hand on Home's To do and assign the person | It starts from an instructor's own lesson, not from a need that is already open |
| **Lesson coverage tab** (the coverage sheet's requests, read-only) | The ski team, on its own sheet | Roundup lists open, pending and approved requests, and marks one asked for fewer than 14 days ahead "ⓘ Check" | The request, the pick-up and the approval would all happen in one place instead of the sheet |

## Where it could live

Two places, side by side. Each needs the same five things: a sign-in for every instructor, a way to
write the change, a way to tell the two instructors (email or text), the IT Lead's approval for any new
tool, and a record of who did what.

### In Roundup's own store

- **Sign-in.** Roundup's planned Microsoft sign-in (Entra ID) for staff. Instructors Roundup can't yet
  match to a schedule (those only on the ski sheet) need the People list first.
- **Writing the change.** Roundup writes only to its own store (ground rule 3). The approved swap would
  be a Roundup assignment. While the ski sheet is still the master (decision 8 in
  [DECISIONS.md](../DECISIONS.md)), a person copies the change to the sheet, as with every Roundup plan
  today.
- **Telling the instructors.** Roundup has no email or text today; Home's To do is the only notice. Email
  or text means a new sending service, which needs the IT Lead's approval.
- **Record.** Roundup's change log already records every write, with the role and the time.

### In GoMeddo's instructor portal

- **Sign-in.** Each instructor needs a portal account.
- **Writing the change.** The approved swap would change the lesson's instructor in Salesforce through
  GoMeddo, and Roundup would read it like any other booking. The ski sheet still needs to follow, or be
  retired.
- **Telling the instructors.** Email or text from Salesforce or GoMeddo, set up by Salesforce's admin; a
  text service needs the IT Lead's approval.
- **Record.** Salesforce's own field history, if it is turned on for the fields involved.

## Not part of this

- **Automatic approval.** A manager says yes or no to every swap.
- **Automatic assignment.** Nothing puts an instructor on a lesson without a person choosing it.
- **Reasons.** No reason for time off or for giving up a lesson is asked for, kept or shown.

## Open questions

- Two "Shifts to pick up" lists exist today: the coverage sheet's open requests (read-only on the Ski
  lessons page) and Roundup's own offered shifts (Home and the TV board). How should they combine?
- Which of the two places above, and when? Both need sign-in for every instructor first.
