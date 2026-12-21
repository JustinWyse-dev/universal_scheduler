# Azure readiness: a one-page summary for NAC's IT Lead

Roundup is a Python (Streamlit) web app that only **reads** schedule files. It never writes to
Outlook, Metabase or Salesforce. Today a sample-data demo runs on Streamlit Community Cloud; the plan
is to move it to Azure App Service behind Microsoft Entra ID sign-in. Nothing in Azure has been
created yet. The step-by-step guide is [AZURE_DEPLOY.md](AZURE_DEPLOY.md); this page is the summary
to review first.

## Where it stands (Dec 21, 2026)

| Item | Ready? | Where |
|------|--------|-------|
| Container image | Written, never built or run | `Dockerfile` (Python 3.12 slim, non-root user, port 8000) |
| Health check | Yes | `/_stcore/health` (Docker `HEALTHCHECK`; App Service health check path) |
| Reproducible builds | Partly | `constraints.txt` pins the exact package versions tested on the owner's PC, and the image installs with it; CI's tests and Option B's code deploy (App Service's own build) install from `requirements.txt`'s ranges instead |
| Settings by environment variable | Yes | Table below; no secrets in the code or the repository |
| Sign-in seam (Entra ID) | Yes, off by default | `roundup/auth.py` reads App Service Authentication headers when `ROUNDUP_AUTH=azure` |
| Roles from Entra app roles | Yes | Nine: `Roundup.Leadership`, `Roundup.ProgramManager`, `Roundup.Staff`, `Roundup.VolunteerTeam`, `Roundup.Lodge`, `Roundup.Groups`, `Roundup.Display`, `Roundup.Volunteer`, and `Roundup.Admin` (an admin may view Roundup as any role or person) |
| Data location | Yes, for the pilot | An Azure Files share mounted at `ROUNDUP_DATA_DIR` (refreshed from the refresh PC). App Service mounts it with the storage account's shared key, so shared-key access has to stay on for that account. Roundup's planning store, one SQLite file, is on the same share. Microsoft advises against databases on a storage mount, so the guide runs one instance and backs the share up daily (AZURE_DEPLOY.md) |
| Deploy without stored passwords | Documented | GitHub Actions with OIDC (AZURE_DEPLOY.md A5) |
| Live Salesforce reading | Off | Optional, separate checklist: SALESFORCE_CONNECT.md |

## Before real data

Still to be built in Roundup before the Azure copy shows real data:

1. **The TV board's sign-in check.** With sign-in on, the board's address (`?board=tv`, `?board=ski-tv`)
   opens before Roundup checks who is signed in or their role, so anyone App Service lets in sees the
   board, with or without a Roundup role.
2. **Sign out.** There's no Sign out on screen, and only an admin's tab notices when its sign-in has
   ended. On a shared computer, the next person keeps the last person's role and rights.
3. **A People list.** Roundup links a sign-in to a schedule only through an address it has seen on the
   shared Outlook calendars. A staff member or volunteer it can't match (instructors only on the ski or
   Equestrian sheets, anyone who signs in with another address, and every volunteer) sees "We couldn't
   match you to a schedule yet", and the administrator has no way to link them yet.
4. **Store rights by program** (the owner's open decision 4 in [DECISIONS.md](DECISIONS.md)). Roundup's
   store checks a person's role, not their programs. A program manager picks their own programs under My
   programs (left empty, it means every program), so they can approve and change items in any program.
5. **A check that App Service sign-in is on.** With `ROUNDUP_AUTH=azure`, Roundup trusts the sign-in
   headers without checking that Authentication is on. Until it does, stop the app before turning
   Authentication off.
6. **Import times kept with the sheets.** Roundup dates the ski and Equestrian sheets, and the other
   imported files, by the file's own time, which every upload resets. On Azure an old sheet then looks
   fresh, and Prepare files' age check on the volunteer file passes.
7. **Real mode that never falls back to the sample.** With `DATA_MODE=real` and no snapshot in the data
   folder (the share not mounted, say), Roundup shows the invented sample data and keeps what people save
   in memory only, so it's lost at the next restart.
8. **Import files kept off the share.** Prepare files saves each file it makes, with its manifest, in an
   `exports` folder in the data folder, which on Azure is the share. Roundup never deletes them, and the
   page says they're saved "on this computer".
9. **A TV board that reloads itself.** The board updates over its open connection and never reloads the
   page. If that connection drops after its sign-in has lapsed, the board stops updating, and its clock
   keeps running.

## Settings (App Service → Configuration)

| Setting | Value | Notes |
|---------|-------|-------|
| `DATA_MODE` | `real` | `sample` shows invented data (the image's default) |
| `ROUNDUP_DATA_DIR` | `/mnt/roundup-data` | The mounted share with the snapshot |
| `ROUNDUP_AUTH` | `azure` | Turns on sign-in from App Service Authentication |
| `WEBSITES_PORT` | `8000` | The container's port |
| `TZ` | `America/Denver` | NAC's clock |
| `ROUNDUP_SHOW_VOLUNTEER_NAMES` | unset (off) | `1` shows confirmed volunteers as "Sam R." in day views (approved Dec 16, 2026; never on the TV) |
| `ROUNDUP_SKI_SHEET_URL` | the ski sheet's link | Optional: adds "Open the ski sheet" on Ski & Snowboard |
| `ROUNDUP_EQ_SHEET_URL` | the Equestrian sheet's link | Optional: the same for Equestrian |
| `SF_MODE` | unset | Leave unset: Salesforce comes from the Metabase copy |

## Security notes for review
1. **Sign-in must be enforced by App Service Authentication** ("Require authentication", Entra ID
   provider). Roundup trusts the `X-MS-CLIENT-PRINCIPAL` headers that App Service adds, so the app
   must not be reachable any other way (no public access to the container port; access restrictions
   if a front door is added).
2. **Least privilege:** each person gets one app role; a person with none sees nothing beyond the
   sign-in notice, except the TV board until its sign-in check is built (see "Before real data").
3. **Data:** real schedule files live only on the file share. The repository is public and holds
   sample data only; a pre-commit name scan checks every change for real names.
4. **No secrets** are needed for the default setup. The optional live Salesforce reader needs its own
   secret in Key Vault (see SALESFORCE_CONNECT.md).
5. **Logging:** turn on App Service logs (stdout) for troubleshooting. A page that fails logs its error
   in full, which can mention schedule details: keep the logs within IT.

## Decisions for IT
1. App Service plan size (the guide creates B2, enough for a pilot of about 30 people; P1v3 for the
   season, with B2's two cores and more memory). Avoid Premium v4: it has no fixed outbound addresses,
   which the Salesforce integration user's login IP ranges need (ask 5 in [ASKS.md](ASKS.md)).
2. Who maintains the Entra app registration and assigns app roles.
3. Whether the TV upstairs signs in with a dedicated display account (`Roundup.Display` sees only the
   TV board).
4. Where the refresh PC runs `/refresh-data` and uploads to the share, and who uploads: they need the
   Azure CLI on that PC and a role that can list the storage account's keys, such as Reader and Data
   Access. Any such role can read and change every file in the account, the planning store included.

The owner's asks for IT, ready to send (the display account in 2 among them), are in
[ASKS.md](ASKS.md).
