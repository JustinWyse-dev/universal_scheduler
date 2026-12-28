# Asks: what Roundup needs from NAC IT, the Salesforce admin and others

For the associate program director who owns Roundup (the owner). Live data and the Azure pilot wait on
other people's setup, which takes longer than the code. Each ask below is a short paragraph to paste into
an email or a ticket as it stands: what to do, why, and how to check it's done. The last one is the
owner's own, and goes to nobody. The asks name roles, never people, and hold no secrets.

**The owner sends these; Roundup sends nothing.** Roundup has no email or Teams of its own, and it never
writes to Outlook, Salesforce, GoMeddo, HandsOn Connect, Google or Metabase. If an answer comes with a
key or a secret, it goes straight onto the approved host: never into an email, a chat, a ticket or this
repository, which is public.

The owner's own open questions are in [DECISIONS.md](DECISIONS.md).

## Where each ask stands

Fill in the dates as you go.

| Ask | To | Sent | Done |
|---|---|---|---|
| 1. Share the Ski & Snowboard calendar | NAC IT, or the calendar's owner | | |
| 2. A display account for the TV boards | NAC IT | | |
| 3. Guest sign-in for volunteers | NAC IT, after the staff pilot | | |
| 4. Azure and Microsoft sign-in for Roundup | NAC IT | | |
| 5. A read-only integration user | Salesforce admin | | |
| 6. Plans and data exports | HandsOn Connect's account contact | | |
| 7. The ski volunteer and CE sheets | Ski & Snowboard team | | |
| 8. The Big Picture workbook | Groups & Military and Adventure | | |
| 9. A reset code for the public demo | The owner | Nothing to send | |

## NAC IT

### 1. Share the Ski & Snowboard Outlook calendar

**To:** NAC IT, or the calendar's owner.

> Please give the account that runs Roundup's data refresh **Can view all details** on the Ski &
> Snowboard shared calendar (`nac.skiboard@nationalabilitycenter.org`). Roundup already reads NAC's other
> shared program calendars this way, but this one was never shared, so ski session dates and first group
> bookings are missing from what the ski program managers see. Roundup only reads the calendar; it never
> changes it. To check: signed in as that account, Outlook on the web opens the calendar and shows each
> event's details, not just "Busy".

**Then (owner):** in `roundup/config.py`, uncomment the `"nac.skiboard"` line in `OUTLOOK_CALENDARS`, set
`SKI_CALENDAR_SHARED = True` and run `/refresh-data`. The Ski & Snowboard page's **Calendar** tab then
shows the calendar's events, and its "isn't shared with Roundup yet" note goes away.

### 2. A display account for the TV boards

**To:** NAC IT, together with ask 4.

> When Roundup moves to Azure behind Microsoft sign-in, the TV screens (the ski lodge screen upstairs and
> any lobby screen) will need to sign in too. Please create one display account for them that holds only
> the `Roundup.Display` app role on "NAC Roundup sign-in", and agree with the owner how long its sign-in
> lasts before someone has to sign the screens in again (App Service Authentication's session length, and
> any Conditional Access sign-in frequency that covers the account). A screen on a wall runs unattended:
> signed in as a person, it would offer that person's access to anyone walking past, while
> `Roundup.Display` sees the board and nothing else, with no menus and nothing to click. To check: signed in
> with that account, the TV shows the board (the Roundup address ending in `?board=ski-tv`, or `?board=tv`
> for every program) and no menu or other page opens; the session length, and who signs the screens in
> again when it runs out, are written down.

### 3. Guest sign-in for volunteers

**To:** NAC IT, once ask 4 works for staff.

> Volunteers will use Roundup too: each sees their own shifts and the spots offered to them, and picks a
> spot up there. Volunteers have no NAC Microsoft accounts, so please turn on guest sign-in for them: each
> active volunteer is invited as a guest in Microsoft Entra, signs in with their own email address and a
> one-time code (no new password), and holds the `Roundup.Volunteer` app role on "NAC Roundup sign-in".
> Please agree with the owner and the volunteer team who invites a volunteer, who removes one who stops
> volunteering, and how each guest is linked to their HandsOn Connect volunteer ID (for example, an ID the
> volunteer team fills in on the guest account), so Roundup can match people by that ID and never reads
> their contact details. To check: a test guest signs in with a one-time code and opens Roundup's Home as
> a volunteer.

**Then (owner):** volunteers come after the staff pilot. A signed-in volunteer sees their own shifts once
HandsOn Connect's shifts come in by volunteer ID (ask 6) and Roundup can link a guest's sign-in to that
ID, which isn't built yet (the People list under "Before real data" in
[AZURE_READINESS.md](AZURE_READINESS.md)). Until then Roundup tells them "We couldn't match you to a
schedule yet; the Roundup administrator can link you." The volunteer team keeps its own role,
`Roundup.VolunteerTeam`. (Owner's decision, Dec 21, 2026: everyone uses Roundup, volunteers included.)

### 4. Azure and Microsoft sign-in for Roundup

**To:** NAC IT. The step-by-step guide is [AZURE_DEPLOY.md](AZURE_DEPLOY.md); send it with the ask.

> Please set up NAC's internal copy of Roundup on Azure App Service as the attached guide (AZURE_DEPLOY.md)
> sets out in steps A1 to A6, with sample data (invented names) first: a resource group, a Linux App
> Service plan with one instance, a container registry, a storage account with a file share and daily
> backup (the app mounts the share with the account's shared key, so shared-key access has to stay on),
> a deploy identity for GitHub that stores no password (or IT deploys by hand), and the "NAC Roundup
> sign-in" app registration with Require authentication, Roundup's nine app roles (eight views, and
> `Roundup.Admin` for the owner), Assignment required set to Yes and one test person per view (for
> `Roundup.Volunteer`, a test guest once ask 3 is on). Once A6 works, please also set the app setting
> `ROUNDUP_AUTH=azure` and keep `DATA_MODE=sample`, so Roundup takes each person's role from Entra while
> it still shows invented data; step A7 later adds `ROUNDUP_DATA_DIR` and `DATA_MODE=real`. From A7 on,
> the refresh PC uploads each refresh to the share, so please also put the Azure CLI on that PC and give
> whoever uploads a role on the storage account that can list its keys (for example Reader and Data
> Access, which can't change or delete the account). That role can still read and change every file in
> the account, Roundup's planning store included. Please also tell us which IT role will look after the
> registration and assign roles. Today the only copy several people can open is the public demo, where
> anyone can pick any role; on Azure everyone signs in with their NAC account and Entra decides their
> role. Real data comes later (step A7), only after sign-in works and the owner signs off.
> To check, on sample data, the sign-in items of the guide's go-live checklist: the address answers with a
> redirect (302) to the NAC sign-in page, and a private browser window is sent there; each test person
> sees their own role's view, with no "View as" selector; and an account with no Roundup role is refused
> at Microsoft's sign-in. On sample data a staff or volunteer tester sees "We couldn't match you to a
> schedule yet", since the sample's people are invented: that's expected.

Later asks for IT come with later steps;
[FUNCTIONAL_REVIEW_2026-12-16.md](FUNCTIONAL_REVIEW_2026-12-16.md) has the detail ("Asks for IT" 4 to 8
in section 5, and section 4 for the Google account; its count of app roles is out of date: Roundup has
nine). With ask 5: for the Salesforce admin, every outbound IP address the app may use
(`possibleOutboundIpAddresses`), not only the ones it uses today, which can change when the plan moves
to another tier (B2 to P1v3, for one); and a Key Vault for the Salesforce secret.
For live calendars: a calendar-reading app limited to the shared calendar mailboxes. For a staff list:
reading names, emails and departments from the directory. For the program sheets: a Google account that
can view the ski and Equestrian sheets, from NAC's Google Workspace admin.

## The Salesforce admin

### 5. A read-only integration user

**To:** NAC's Salesforce admin. The step-by-step guide is [SALESFORCE_CONNECT.md](SALESFORCE_CONNECT.md);
send it with the ask. Live reading runs only on a host NAC approves, such as the Azure copy in ask 4.

> Please set up read-only access for Roundup as the attached guide (SALESFORCE_CONNECT.md) sets out, in a
> sandbox first, then in production for the smoke test and the two-week parallel run: a **Roundup Read
> Only** permission set (Read on the objects it lists, field-level security
> on the listed fields only, API Enabled, nothing else); an integration user with the Salesforce
> Integration license and the Minimum Access - API Only Integrations profile, its login IP ranges limited
> to Roundup's host (the Azure app's outbound addresses, which NAC IT lists; they can change when the
> app's plan moves to another tier, so allow every address it may use); and an External Client App using
> the client credentials flow with the `api` scope
> only, running as that user. Please also name the objects and fields behind the offerings and group
> estimates Roundup reads today from the Metabase copy, include Equestrian GoMeddo reservations and
> resources, and tell us whether HandsOn Connect is in NAC's org or its own. Today Roundup's Salesforce
> data is a copy pulled by hand, only as fresh as the last pull. Roundup only reads: apart from the one
> request for a sign-in token, every request is a GET for the listed fields, and it stops the moment you
> deactivate the user. The consumer key and secret go straight onto the approved host, never into an
> email or a chat. To check: every box on the guide's go / no-go list is ticked, including the smoke
> test, a two-week parallel run and one practice rollback.

## HandsOn Connect's new owner

### 6. Plans and data exports

**To:** HandsOn Connect's account contact. The owner or the volunteer team sends it.

> NAC uses HandsOn Connect for volunteer shifts. We understand that Better Impact, which bought Galaxy
> Digital in March 2026, now offers HandsOn Connect. Could you tell us your plans for it over the next
> year, especially anything that changes how it runs on Salesforce or what it can export? We would also
> like to know how NAC can get a regular export of shifts (date and time, opportunity, place, volunteers
> needed and signed up, and which volunteers hold each shift by HandsOn Connect volunteer ID, so each
> volunteer can see their own shifts), as a scheduled report or through a read-only API user, and whether
> NAC's HandsOn Connect is its own Salesforce org. We need counts and volunteer IDs only, never volunteers'
> names or contact details. A short written answer and the export's list of columns would be all we need.

**Why (for the owner):** Roundup reads volunteer shifts from a HandsOn Connect file dropped in by hand
(`roundup/sources/manual.py`). If the tool or its export changes, Roundup needs a new reader, not a new
system; knowing early keeps the volunteer views working. **Done when** the answer is in hand (kept off
the repository, for example in `data_private/` or the owner's mail: a reply carries a person's name and
contact details, and this repository is public) and the column list is confirmed. Record only the date in
the table above.

## Files NAC still owes

Real files hold names. Keep them in `data/raw/` on the owner's PC only (Git ignores that folder), and
confirm each file's layout before anyone changes the reader for it.

### 7. The ski volunteer and CE sheets

**To:** the Ski & Snowboard team.

> Please download one copy each of the ski volunteer-shift sheets (front and back of house) and the CE
> training sheet, as Excel, and give them to the owner. On NAC's own copy of Roundup, the Front of house,
> Back of house and CE trainings tabs still say what they need instead of showing counts, because Roundup
> has never seen a real copy and their columns aren't confirmed. Roundup keeps only dates, shifts, roles
> and how many spots are needed and filled (for CE: each training's time, title, seats and sign-ups), and
> drops every name as it reads them. To check: once the owner has read them in, the three tabs show this
> week's counts.

**Then (owner):** check the columns against `roundup/sources/ski_extra.py` with the team, then run the
first command once for each volunteer sheet (front of house, then back of house):

```powershell
.\.venv\Scripts\python.exe -m roundup.import_schedule ski-volunteers "<path to the volunteer sheet>"
```

```powershell
.\.venv\Scripts\python.exe -m roundup.import_schedule ski-ce "<path to the CE sheet>"
```

### 8. The Big Picture workbook

**To:** Groups & Military and Adventure.

> Please send the owner a copy of the Big Picture planning workbook, as Excel, and say where the team keeps
> the live one. The bottom rows of **Rooms by night** on Roundup's Groups & Military page compare that plan
> with what's reserved in GoMeddo and Salesforce; with real data they are empty, because Roundup has never
> seen the workbook and its layout isn't confirmed. Roundup keeps only group names, dates, head counts and
> room counts, never a person's name, a contact or a note. To check: once the owner has read it in, Rooms by
> night lists the team's groups against the plan.

**Then (owner):** check the layout against `roundup/sources/bigpicture.py` with the team, then:

```powershell
.\.venv\Scripts\python.exe -m roundup.import_schedule bigpicture "<path to the workbook>"
```

## The owner

### 9. A reset code for the public demo

**To:** the owner. Nothing to send: it's done in Streamlit Community Cloud.

Everyone using the public demo (https://nac-roundup-demo.streamlit.app) shares one invented schedule, and
**Start the sample data over** clears every tester's changes at once. So that only someone with a code can do
that, choose a reset code and add it to the live copy's secrets: sign in at share.streamlit.io, click ⋮
beside the app, choose **Settings**, then **Secrets**, add this line under `DATA_MODE = "sample"`, and
save.

```toml
ROUNDUP_DEMO_RESET_CODE = "<the code you chose>"
```

Until it is set, the live demo doesn't offer to clear everyone's changes; it still starts over each night
and whenever it is updated. Keep the code out of the repository, email, chat and tickets, and tell it in
person to whoever runs a demo ([DEMO_SCRIPT.md](DEMO_SCRIPT.md), step 0). To check: on the live demo, open
**Sample data** in the sidebar and choose **Start the sample data over**. It asks for the code; a wrong code clears
nothing, and the right one puts the sample data back to its starting schedule.
