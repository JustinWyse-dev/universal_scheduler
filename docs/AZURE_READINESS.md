# Azure readiness: a one-page summary for NAC's IT Lead

Roundup is a Python (Streamlit) web app that only **reads** schedule files. It never writes to
Outlook, Metabase or Salesforce. Today a sample-data demo runs on Streamlit Community Cloud; the plan
is to move it to Azure App Service behind Microsoft Entra ID sign-in. Nothing in Azure has been
created yet. The step-by-step guide is [AZURE_DEPLOY.md](AZURE_DEPLOY.md); this page is the summary
to review first.

## Where it stands (Dec 16, 2026)

| Item | Ready? | Where |
|------|--------|-------|
| Container image | Yes | `Dockerfile` (Python 3.12 slim, non-root user, port 8000) |
| Health check | Yes | `/_stcore/health` (Docker `HEALTHCHECK`; App Service health check path) |
| Reproducible builds | Yes | `constraints.txt` pins every package version tested; the image installs with it |
| Settings by environment variable | Yes | Table below; no secrets in the code or the repository |
| Sign-in seam (Entra ID) | Yes, off by default | `roundup/auth.py` reads App Service Authentication headers when `ROUNDUP_AUTH=azure` |
| Roles from Entra app roles | Yes | `Roundup.Leadership`, `Roundup.ProgramManager`, `Roundup.Staff`, `Roundup.VolunteerTeam`, `Roundup.Lodge`, `Roundup.Groups`, `Roundup.Display`, `Roundup.Volunteer` |
| Data location | Yes | An Azure Files share mounted at `ROUNDUP_DATA_DIR` (refreshed from the refresh PC) |
| Deploy without stored passwords | Documented | GitHub Actions with OIDC (AZURE_DEPLOY.md A5) |
| Live Salesforce reading | Off | Optional, separate checklist: SALESFORCE_CONNECT.md |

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
   sign-in notice.
3. **Data:** real schedule files live only on the file share. The repository is public and holds
   sample data only; a pre-commit name scan checks every change for real names.
4. **No secrets** are needed for the default setup. The optional live Salesforce reader needs its own
   secret in Key Vault (see SALESFORCE_CONNECT.md).
5. **Logging:** turn on App Service logs (stdout) for troubleshooting; Roundup logs no personal data.

## Decisions for IT
1. App Service plan size (B1 is enough for a pilot of about 30 people; P0v3 for the season).
2. Who maintains the Entra app registration and assigns app roles.
3. Whether the TV upstairs signs in with a dedicated display account (`Roundup.Display` sees only the
   TV board).
4. Where the refresh PC runs `/refresh-data` and uploads to the share.

The owner's asks for IT, ready to send (the display account in 3 among them), are in
[ASKS.md](ASKS.md).
