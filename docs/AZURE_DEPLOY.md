# Putting Roundup on Microsoft Azure

For NAC's IT lead. This sets up NAC's **internal** copy of Roundup on Azure App Service: real data,
Microsoft sign-in with NAC accounts, and each person's view chosen by their Entra app role. Every
command is for Windows PowerShell with the Azure CLI (`az`), run from the repository folder.

The public demo is a different thing and stays where it is: Streamlit Community Cloud, sample data
only (invented names), at https://nac-roundup-demo.streamlit.app. Never point the public demo at real
data, and never give the Azure copy a public, sign-in-free address.

The owner's short asks for IT that go with this guide (the display account, guest sign-in for volunteers
after the staff pilot, and this setup) are in [ASKS.md](ASKS.md).

## What gets deployed

| Piece | What it is | Where it comes from |
|---|---|---|
| The app | Roundup, a Python (Streamlit) web app, listening on port 8000 | This repository: `Dockerfile` (a container image) or `startup.sh` (code deploy) |
| The data | The snapshot (`*.csv`, `refreshed_at.txt`) and Roundup's own planning store (`roundup.db`, SQLite) | An Azure Files share mounted into the app at `/mnt/roundup-data` |
| Sign-in | App Service Authentication with Microsoft Entra ID | Settings on the web app and an app registration in Entra |

What is **never** in the image or the repository: real data, `data/raw/`, `data_private/`, keys,
passwords or tokens. `.dockerignore` keeps them out of the image; `.gitignore` keeps them out of Git.
The GitHub repository is public.

How data reaches Azure: the refresh PC runs `/refresh-data` as today (see [RUNBOOK.md](RUNBOOK.md)),
then uploads the new snapshot files to the share (see "Uploading a refresh" below). The app notices new
files by itself. Roundup still writes nothing to Outlook, Salesforce, Metabase or any other system.

### The settings Roundup reads

| App setting | Value on Azure | What it does |
|---|---|---|
| `DATA_MODE` | `real` | Read the snapshot in the data folder. The image's default is `sample` |
| `ROUNDUP_DATA_DIR` | `/mnt/roundup-data` | Where the data folder is (the mounted share). Unset, it's `data/raw/` |
| `ROUNDUP_AUTH` | `azure` | Take who is signed in, and their role, from App Service Authentication. Off unless set |
| `ROUNDUP_ADMIN_VIEW_AS` | leave unset (on) | Lets admins (app role `Roundup.Admin`) pick any role or person under "View as". `off` locks admins to their own Roundup role like everyone else; anything but `on`, `1`, `true` or `yes` counts as off, so a typo locks rather than unlocks |
| `WEBSITES_PORT` | `8000` | Tells App Service which port the container listens on (Option A only) |
| `TZ` | `America/Denver` | NAC's clock for times the app stamps itself (the image sets it too) |
| `ROUNDUP_TV_HOME_ADDRESS` | optional, e.g. `roundup.example.org/home` | The short address the TV board's "Shifts to pick up" band shows. With sign-in on, the board uses the address it is open at; set this only if a proxy hides it |

Leave `SF_MODE` unset: Roundup then reads Salesforce from the Metabase copy in the snapshot. Reading
Salesforce live has its own checklist in [SALESFORCE_CONNECT.md](SALESFORCE_CONNECT.md).

## Two ways to run it

- **Option A, recommended: Web App for Containers.** GitHub builds the image from `Dockerfile`, pushes
  it to Azure Container Registry and points the web app at it (`.github/workflows/azure-deploy.yml`,
  started by hand). Every deploy is a tagged image, so rolling back is one command.
- **Option B: App Service code deploy.** App Service installs `requirements.txt` itself and starts the
  app with `startup.sh`. No registry, but rollback means redeploying an older commit.

Both use a **Linux** App Service plan, the same data share and the same sign-in.

## Before you start

- The Azure CLI (`winget install Microsoft.AzureCLI`), signed in with `az login`.
- Rights to create resources in the subscription, and in Entra ID to create app registrations and
  assign app roles (Application Administrator or Cloud Application Administrator).
- Assigning **groups** (not only people) to app roles needs Microsoft Entra ID P1, which comes with
  Microsoft 365 Business Premium. Without it, assign people one by one.
- Names for the pieces. Set them once per PowerShell window; the commands below use them:

```powershell
$rg    = "rg-roundup"              # resource group
$loc   = "westus3"                 # an Azure region near Utah
$plan  = "asp-roundup"             # App Service plan
$app   = "nac-roundup-internal"    # web app; must be unique across Azure
$acr   = "nacroundupacr"           # container registry: letters and numbers only, unique
$sa    = "nacroundupdata"          # storage account: lowercase letters and numbers, 3 to 24, unique
$share = "roundup-data"            # file share for the data
az account set --subscription "<subscription name or ID>"
```

## Option A: Web App for Containers (recommended)

The order is deliberate: the app first runs **sample data with sign-in off and no address shared**,
then sign-in goes on, and only then real data, once Roundup has the code listed under "Before real data"
in [AZURE_READINESS.md](AZURE_READINESS.md).

### A1. Resource group, registry, plan and web app

```powershell
az group create --name $rg --location $loc
az acr create --resource-group $rg --name $acr --sku Basic
az appservice plan create --resource-group $rg --name $plan --is-linux --sku B2 --number-of-workers 1
az webapp create --resource-group $rg --plan $plan --name $app --container-image-name mcr.microsoft.com/appsvc/staticsite:latest
```

The placeholder image is replaced by Roundup's on the first deploy. Basic B2 is enough to start;
Always On needs Basic or higher.

### A2. Let the web app pull from the registry with its own identity (no registry password)

```powershell
az webapp identity assign --resource-group $rg --name $app
$principalId = az webapp identity show --resource-group $rg --name $app --query principalId --output tsv
$acrId = az acr show --name $acr --query id --output tsv
az role assignment create --assignee-object-id $principalId --assignee-principal-type ServicePrincipal --role AcrPull --scope $acrId
'{"acrUseManagedIdentityCreds": true, "healthCheckPath": "/_stcore/health"}' | Set-Content -Encoding ascii site-config.json
az webapp config set --resource-group $rg --name $app --generic-configurations "@site-config.json"
Remove-Item site-config.json
```

That also sets the health check path to Streamlit's own `/_stcore/health`.

### A3. Web app settings Streamlit needs

```powershell
az webapp config set --resource-group $rg --name $app --web-sockets-enabled true --always-on true --ftps-state Disabled
az webapp update --resource-group $rg --name $app --client-affinity-enabled true --https-only true
az webapp config appsettings set --resource-group $rg --name $app --settings DATA_MODE=sample WEBSITES_PORT=8000 TZ=America/Denver
```

- **WebSockets ON.** Streamlit talks to the browser over a WebSocket. Without it the page never
  finishes loading.
- **Always On ON.** Otherwise the app sleeps when idle and the first visitor waits.
- **ARR affinity ON** (session affinity). Each browser tab's session lives in one running copy of the
  app; affinity keeps a person on that copy.
- **One instance.** Keep the plan at one instance and don't turn on autoscale. Roundup's planning store
  is one SQLite file, which only one copy of the app may write; and a second instance is only safe once
  sticky sessions have been tested. Check with
  `az appservice plan show --resource-group $rg --name $plan --query sku.capacity` (should be `1`).

### A4. The data share

```powershell
az storage account create --resource-group $rg --name $sa --location $loc --sku Standard_LRS --kind StorageV2 --min-tls-version TLS1_2 --allow-blob-public-access false
az storage share-rm create --resource-group $rg --storage-account $sa --name $share --quota 5
$key = az storage account keys list --resource-group $rg --account-name $sa --query "[0].value" --output tsv
az webapp config storage-account add --resource-group $rg --name $app --custom-id roundupdata --storage-type AzureFiles --account-name $sa --share-name $share --access-key $key --mount-path /mnt/roundup-data
Remove-Variable key
```

App Service mounts the share with the storage account's shared key (`--access-key` above). For an SMB
share like this one it accepts nothing else, not Entra ID or Azure roles, and the upload from the refresh
PC (below) uses the key too. (An NFS share needs no key, but it needs a Premium file share on the app's
virtual network.) If NAC's security baseline turns shared-key access off on storage accounts, this one
has to keep it on, or the mount fails. The key stays in this PowerShell window only; don't paste it into
a file, a ticket or chat. The app setting `ROUNDUP_DATA_DIR` is added in step A7, once sign-in is on.

### A5. Let GitHub deploy without a stored password (OIDC)

The deploy workflow signs in to Azure with a federated credential: GitHub proves which repository and
environment it is running for, and Azure trusts exactly that. Make a separate app registration for it
(not the sign-in one in A6, and not the calendar-reading one in [PHASE_1.md](PHASE_1.md)).

```powershell
$sub    = az account show --query id --output tsv
$tenant = az account show --query tenantId --output tsv
$deployAppId = az ad app create --display-name "NAC Roundup deploy (GitHub)" --query appId --output tsv
az ad sp create --id $deployAppId
'{"name": "github-production", "issuer": "https://token.actions.githubusercontent.com", "subject": "repo:<github-owner>/<repo>:environment:production", "audiences": ["api://AzureADTokenExchange"]}' | Set-Content -Encoding ascii federated.json
az ad app federated-credential create --id $deployAppId --parameters "@federated.json"
Remove-Item federated.json
az role assignment create --assignee $deployAppId --role AcrPush --scope $acrId
az role assignment create --assignee $deployAppId --role Reader --scope $acrId
$appResId = az webapp show --resource-group $rg --name $app --query id --output tsv
az role assignment create --assignee $deployAppId --role "Website Contributor" --scope $appResId
```

Replace `<github-owner>/<repo>` with the repository's path on GitHub. If a role assignment says the
principal doesn't exist yet, wait a minute and run it again. If a deploy later stops with
`AuthorizationFailed`, give the same identity Website Contributor on the resource group instead. Then,
in the GitHub repository
(Settings > Secrets and variables > Actions):

| Kind | Name | Value |
|---|---|---|
| Secret | `AZURE_CLIENT_ID` | `$deployAppId` |
| Secret | `AZURE_TENANT_ID` | `$tenant` |
| Secret | `AZURE_SUBSCRIPTION_ID` | `$sub` |
| Variable | `ACR_NAME` | `$acr` |
| Variable | `AZURE_WEBAPP_NAME` | `$app` |
| Variable | `AZURE_RESOURCE_GROUP` | `$rg` |

None of these is a password; they are kept as secrets so the public repository's logs don't show
them. Also create the environment **production** (Settings > Environments) and add required
reviewers, so a person approves every deploy.

Deploy: Actions tab > **Deploy to Azure** > Run workflow. It runs the tests, builds the image, pushes
it tagged with the commit, points the web app at it and checks the site asks visitors to sign in (that
last check fails until A6 is done; the first run may show that). It never runs on a push.

No GitHub? Build in Azure instead: `az acr build --registry $acr --image "nac-roundup:<commit>" .`, then
`az webapp config container set --resource-group $rg --name $app --container-image-name "$acr.azurecr.io/nac-roundup:<commit>"`.

At this point the app runs with sample data. Open `https://<default domain>` (from
`az webapp show --resource-group $rg --name $app --query defaultHostName --output tsv`) and check that
every page loads, then turn on sign-in before going further.

### A6. Sign-in: App Service Authentication with Microsoft Entra ID

In the Azure portal: App Services > *your app* > Authentication > **Add identity provider**:

1. Identity provider: **Microsoft**. App registration: **Create new**, name "NAC Roundup sign-in",
   supported account types **Current tenant only**.
2. Restrict access: **Require authentication**. Unauthenticated requests: **HTTP 302 Found redirect**.
3. Token store: Roundup doesn't use tokens, so it can be off.
4. Add. App Service creates the app registration and keeps its secret as an app setting.

Then define Roundup's app roles on that registration (Entra admin center > App registrations > NAC
Roundup sign-in > **App roles** > Create app role), one per row, allowed member types **Users/Groups**:

| App role value | Roundup view | Example group to assign |
|---|---|---|
| `Roundup.Leadership` | Leadership | Roundup - Leadership |
| `Roundup.ProgramManager` | Program manager | Roundup - Program managers |
| `Roundup.Groups` | Group reservations | Roundup - Group reservations |
| `Roundup.Lodge` | Lodge & operations | Roundup - Lodge and operations |
| `Roundup.VolunteerTeam` | Volunteer team | Roundup - Volunteer team |
| `Roundup.Staff` | Staff member | Roundup - Staff |
| `Roundup.Volunteer` | Volunteer | Guest accounts for volunteers (they have no NAC accounts), after the staff pilot (ask 3 in [ASKS.md](ASKS.md)) |
| `Roundup.Display` | Display (TV board) | One display account for the TV screens, holding this role only (ask 2 in [ASKS.md](ASKS.md)) |
| `Roundup.Admin` | Admin: picks any view under "View as" (see "Admins" below) | None: assign it to named people, not a group |

Or create all nine from PowerShell (the role IDs are new GUIDs; run it once, on a registration that
has no Roundup roles yet: `az ad app update --app-roles` replaces every role the registration has, so to
add one later, such as Admin, use the portal as in "Admins" below):

```powershell
$signinAppId = "<Application (client) ID of NAC Roundup sign-in>"
$roles = @(@("Roundup.Leadership","Leadership"), @("Roundup.ProgramManager","Program manager"),
           @("Roundup.Groups","Group reservations"), @("Roundup.Lodge","Lodge & operations"),
           @("Roundup.VolunteerTeam","Volunteer team"), @("Roundup.Staff","Staff member"),
           @("Roundup.Volunteer","Volunteer"), @("Roundup.Display","Display (TV board)"),
           @("Roundup.Admin","Admin")) | ForEach-Object {
    [ordered]@{ allowedMemberTypes = @("User"); description = "Roundup view: $($_[1])"; displayName = $_[1]
                id = [guid]::NewGuid().ToString(); isEnabled = $true; value = $_[0] } }
ConvertTo-Json -InputObject @($roles) -Depth 3 | Set-Content -Encoding ascii app-roles.json
az ad app update --id $signinAppId --app-roles "@app-roles.json"
Remove-Item app-roles.json
```

Finally, in Entra admin center > **Enterprise applications** > NAC Roundup sign-in:

- Properties > **Assignment required? Yes**, so only people with a Roundup role can sign in at all.
- Users and groups > **Add user/group**: assign each group its role.

**How a role reaches Roundup.** A person signs in with their NAC account. Entra puts the app roles
assigned to them (directly or through a group) in the sign-in token's `roles` claim. App Service checks
the token, keeps the session, and on every request, including Streamlit's WebSocket, adds two headers:
`X-MS-CLIENT-PRINCIPAL-NAME` (their user name) and `X-MS-CLIENT-PRINCIPAL` (base64-encoded JSON of their
claims). With `ROUNDUP_AUTH=azure`, `roundup/auth.py` reads those headers and picks the person's highest
Roundup role, in this order: Leadership, Program manager, Group reservations, Lodge & operations,
Volunteer team, Staff member, Volunteer, Display (TV board). Roundup never logs these headers or any
token. A role change reaches Roundup the next time the person signs in (or after `/.auth/logout`).

> **Important.** With `ROUNDUP_AUTH=azure`, Roundup trusts those headers. App Service sets them itself
> only while Authentication is on, so the app must never be reachable any other way: keep
> Authentication on with "Require authentication", don't run this image with `ROUNDUP_AUTH=azure` on
> any other host, and don't add another route to the container. If Authentication ever has to go off,
> stop the app first (`az webapp stop --resource-group $rg --name $app`).

Once a private browser window asks for a NAC sign-in, turn on Roundup's side of sign-in, still on sample
data, so each test person gets the role Entra gives them:

```powershell
az webapp config appsettings set --resource-group $rg --name $app --settings ROUNDUP_AUTH=azure DATA_MODE=sample
```

#### Admins: viewing Roundup as anyone

Testers sign in with their own accounts and get one role each. The project owner, and anyone else who must
check every view, also gets the app role **Roundup.Admin**. It unlocks the sidebar's **View as** for them
alone: any role, or one staff member or volunteer, starting as Leadership. The header then says so ("Admin
viewing as Staff member · …"). Nobody else can switch: their role comes only from their sign-in, and `?as=`
in the address is ignored on Azure, for admins too.

- **What an admin changes** is saved as the role they're viewing as, with that role's rights, and
  Assignments > Change log marks it **(admin)**. The log keeps no admin's name or address. The words are a
  hint (a note someone types can end "(admin)" too); the log's own column, `by_admin`, records it for certain.
- **Volunteers stay unnamed.** With real data and volunteer names off (`ROUNDUP_SHOW_VOLUNTEER_NAMES`
  unset, the default), View as lists volunteers as "Volunteer 1", "Volunteer 2" and so on, and the header
  says only "Volunteer".
- **Shared computers.** Sign out (`/.auth/logout`) and close every Roundup tab when you're done. An
  admin's open tab checks its sign-in every 30 seconds and whenever it comes back into view, and reloads
  once the sign-in has ended or someone else opens Roundup in that browser, but a tab left open between
  those checks still shows what you were viewing.

To add the role to a registration that already has the other eight: Entra admin center > App registrations >
NAC Roundup sign-in > **App roles** > **Create app role**.

| Field | Value |
|---|---|
| Display name | Admin |
| Allowed member types | Users/Groups |
| Value | `Roundup.Admin` |
| Description | Roundup admin: can view Roundup as any role or person |
| Enable this app role | Checked |

Then Enterprise applications > NAC Roundup sign-in > Users and groups > **Add user/group**: choose the
person, select the role **Admin**, then **Assign**. Assign it to named people, not a group, and keep the list
short. An admin needs no other Roundup role. Like any role change, it reaches Roundup the next time the
person signs in.

To lock admins to their own role (for example once Roundup is in daily use):

```powershell
az webapp config appsettings set --resource-group $rg --name $app --settings ROUNDUP_ADMIN_VIEW_AS=off
```

### A7. Switch to real data

Only after A6 works (a private browser window asks for a NAC sign-in) and the owner confirms that the
deployed code has everything listed under "Before real data" in [AZURE_READINESS.md](AZURE_READINESS.md):

```powershell
az webapp config appsettings set --resource-group $rg --name $app --settings ROUNDUP_AUTH=azure ROUNDUP_DATA_DIR=/mnt/roundup-data DATA_MODE=real
```

Upload the first snapshot (next section), then open the app. The header's **Data as of** shows the
refresh time and the About the data page shows "Real snapshot". Until a snapshot is on the share,
Roundup falls back to sample data and says so.

Azure's planning store starts empty: Roundup creates a new `roundup.db` on the share the first time it
opens it. Nothing kept in the refresh PC's own `roundup.db` moves over (such as availability and time
off, duties, assignments, instructor levels, shift answers and offered shifts, the horse roster, decisions
and rule changes made on Conflicts, the change log); the upload below never sends it.

## Option B: App Service code deploy (no container)

Same settings, share, sign-in and real-data steps (A3, A4, A6, A7; `WEBSITES_PORT` does nothing
here); instead of A1, A2 and A5:

```powershell
az appservice plan create --resource-group $rg --name $plan --is-linux --sku B2 --number-of-workers 1
az webapp create --resource-group $rg --plan $plan --name $app --runtime "PYTHON:3.12"
az webapp config set --resource-group $rg --name $app --startup-file "bash startup.sh"
az webapp config set --resource-group $rg --name $app --generic-configurations healthCheckPath=/_stcore/health
az webapp config appsettings set --resource-group $rg --name $app --settings SCM_DO_BUILD_DURING_DEPLOYMENT=true
```

Python apps on App Service listen on port 8000, which `startup.sh` uses. Deploy only committed files,
so nothing from `data/raw/` or `data_private/` can go along:

```powershell
$env:Path = "$env:LOCALAPPDATA\Programs\Git\cmd;$env:Path"
git archive --format=zip --output roundup.zip HEAD
az webapp deploy --resource-group $rg --name $app --src-path roundup.zip --type zip
Remove-Item roundup.zip
```

## The data share

### Uploading a refresh (on the refresh PC, after `/refresh-data`)

Upload the snapshot files only. Never upload the refresh PC's own `roundup.db`: it would replace the
planning store on Azure. Set `$rg`, `$sa` and `$share` first (see "Before you start") and sign in with
`az login`.

```powershell
$key = az storage account keys list --resource-group $rg --account-name $sa --query "[0].value" --output tsv
$out = ".\data\raw\to-azure"
if (Test-Path $out) { Remove-Item $out -Recurse -Force }
New-Item -ItemType Directory -Force $out | Out-Null
Copy-Item -Path .\data\raw\*.csv, .\data\raw\refreshed_at.txt -Destination $out
az storage file upload-batch --account-name $sa --account-key $key --destination $share --source $out
if (Test-Path .\data\raw\manual) { az storage file upload-batch --account-name $sa --account-key $key --destination $share --destination-path manual --source .\data\raw\manual }
Remove-Item $out -Recurse -Force
Remove-Variable key
```

The copy folder sits inside `data\raw\`, which Git ignores, and is deleted at the end. The person who
uploads needs the Azure CLI on the refresh PC and a role on the storage account that can list its keys
(for example Reader and Data Access, which can't change or delete the account; ask 4 in
[ASKS.md](ASKS.md) asks IT for it). That role can still read and change every file in the storage
account, the planning store `roundup.db` included. Within a minute the app shows the new **Data as of**
time.

The upload never deletes. A file you remove from `data\raw\manual\` on the refresh PC, or rename there,
stays on the share under its old name, and Roundup still reads it, so delete it on the share too (Storage
account > File shares > `roundup-data` > `manual`). The same goes for a file you delete from `data\raw\`.

Don't set `ROUNDUP_DATA_DIR` on the refresh PC: there, real data belongs in `data\raw\`, which Git ignores
and the upload above copies from. The refresh and import commands don't check a folder outside the
repository. Inside it, they stop at a folder Git doesn't ignore only when Git is on PATH. Without Git,
they only check that `.gitignore` lists `data/raw/`.

### The planning store (SQLite) on the share

Roundup keeps its own plans (assignments, duties, time off, the horse roster, the change log) in
`roundup.db` in the data folder, created on first use. On a network share:

- **Against Microsoft's advice.** Microsoft's guide to storage mounts says not to use one for a database
  such as SQLite. Roundup does for the pilot, with the rules below.
- **One instance only.** SQLite has one writer; two copies of the app writing the same file over a
  share can corrupt it.
- **No WAL.** Roundup uses SQLite's default journal, which is right for a network share. Never switch
  the file to WAL mode; WAL needs shared memory, which a network share can't provide.
- **Back it up.** In the portal: Storage account > File shares > `roundup-data` > **Backup**, daily,
  keeping 30 days. For a one-off copy kept on the refresh PC:
  `az storage file download --account-name $sa --account-key $key --share-name $share --path roundup.db --dest .\data\raw\roundup-azure-backup.db`
- **Check it at the first start on real data (A7):** save a test assignment as a draft, restart the app
  (`az webapp restart --resource-group $rg --name $app`), check it's still there, then discard it. On
  sample data this can't pass: the sample store is held in memory and starts over at every restart, by
  design. If the app ever reports "database is locked" or can't create the file, tell the developer.

## Go-live checklist

- [ ] Tests pass on the commit being deployed (the deploy workflow runs them first).
- [ ] Plan is Linux, one instance, no autoscale; WebSockets, Always On, ARR affinity and HTTPS only are
      on; FTP is off; health check path is `/_stcore/health` and the instance shows healthy.
- [ ] Authentication is on with **Require authentication**; a private browser window is sent to the NAC
      sign-in; `curl.exe -s -o NUL -w "%{http_code}" "https://<default domain>/"` answers 302, not 200.
- [ ] App roles exist; **Assignment required** is Yes; each group has its role.
- [ ] One test person per view (each role but Admin; for Volunteer, a test guest once ask 3 in
      [ASKS.md](ASKS.md) is on) signs in and sees the right view (the role comes from Entra; "View as" is
      locked, and `?as=` in the address is ignored). Someone with no role is refused at
      Microsoft's sign-in (Assignment required); if that setting is ever off, Roundup shows only "doesn't
      have a Roundup role yet", on the TV board's address (`?board=tv`, `?board=ski-tv`) too. A staff
      member sees their own schedule when their sign-in address is
      one of the addresses on the shared calendars; a program manager opens on the program their address
      belongs to.
- [ ] The TV screens' browser signs in with the display account (`Roundup.Display`, ask 2 in
      [ASKS.md](ASKS.md)) and shows the board at `?board=ski-tv` (or `?board=tv`). A private window at that
      address goes to the NAC sign-in. If Assignment required is ever off, someone without a Roundup role
      sees only "doesn't have a Roundup role yet" there. A board that can't reload says "Not refreshed
      since <time>" under its clock; name who signs the screens back in when their sign-in runs out.
- [ ] Admins: `Roundup.Admin` is assigned only to named people, never a group. An admin can switch
      "View as" and the header says "Admin viewing as …"; with names off, volunteers are "Volunteer 1",
      "Volunteer 2" and so on; a change they save shows "(admin)" in Assignments > Change log. With
      `ROUNDUP_ADMIN_VIEW_AS=off` (if chosen) an admin is locked to their own role. Admins know to sign out
      and close Roundup tabs on a shared computer.
- [ ] App settings: `DATA_MODE=real`, `ROUNDUP_DATA_DIR=/mnt/roundup-data`, `ROUNDUP_AUTH=azure`,
      `WEBSITES_PORT=8000` (Option A), `TZ=America/Denver`. No secrets in the repository or the image.
- [ ] The share is mounted; a refresh has been uploaded; the header's **Data as of** is today's;
      every page opens, About the data included.
- [ ] At the first start on real data, the planning store survives a restart (save a test assignment as
      a draft, restart the app, check it's still there, then discard it; on sample data the store starts
      over at every restart, by design). Daily backup of the share is on.
- [ ] Logs on, for troubleshooting:
      `az webapp log config --resource-group $rg --name $app --docker-container-logging filesystem`,
      then `az webapp log tail --resource-group $rg --name $app`. Logs can mention schedule details:
      don't share them outside IT.
- [ ] The public demo is unchanged: sample mode on Streamlit Community Cloud, and no `ROUNDUP_*` setting
      there but the demo's own: `ROUNDUP_DEMO_RESET_CODE` (ask 9 in [ASKS.md](ASKS.md)) and, only if the
      owner chooses a private demo, `ROUNDUP_DEMO_STORE` (decision 3 in [DECISIONS.md](DECISIONS.md)).
- [ ] The Roundup code listed under "Before real data" in [AZURE_READINESS.md](AZURE_READINESS.md) is
      deployed (the owner confirms).
- [ ] The project owner has signed off.

## Rollback

- **A bad release (Option A).** Point the app back at the previous image. List recent ones:
  `az acr repository show-tags --name $acr --repository nac-roundup --orderby time_desc --top 5 --output table`
  (the tags are commit IDs), then
  `az webapp config container set --resource-group $rg --name $app --container-image-name "$acr.azurecr.io/nac-roundup:<previous tag>"`.
- **A bad release (Option B).** Check out the previous good commit, make the zip again with
  `git archive` and redeploy it.
- **Bad data.** Run the refresh again and re-upload, or restore yesterday's files from the share's backup.
- **A damaged planning store.** Stop the app, restore `roundup.db` from the backup, start the app.
- **Sign-in problems.** Don't turn Authentication off while `ROUNDUP_AUTH=azure` is set. Stop the app
  instead (`az webapp stop --resource-group $rg --name $app`), fix the app registration or role
  assignments, then start it (`az webapp start ...`).
- **Taking it down entirely.** `az webapp stop --resource-group $rg --name $app`. The data stays on the share.

## Not covered yet

- Files kept in `data_private/` on the refresh PC (NAC's own volunteer import template and opportunity
  names for Prepare files, the Salesforce mapping) aren't on Azure; Prepare files' volunteer file needs
  them in real mode.
- Running more than one instance (needs the planning store off SQLite, and sticky sessions tested). Even
  several workers on one SQLite file would need picking up a shift (`Store.take_offer`) to start with
  `BEGIN IMMEDIATE`: today its re-checks and its write are one transaction within one process only.
- Roundup code still to be built before real data (see "Before real data" in
  [AZURE_READINESS.md](AZURE_READINESS.md)):
  - a way to sign out
  - a People list that links each sign-in to a schedule
  - store rights by program (the owner's open decision 4 in [DECISIONS.md](DECISIONS.md))
  - a check that App Service sign-in is on
  - import times kept with the sheets, since every upload resets a file's time on the share
  - real mode that never falls back to the sample
  - import files kept off the share
  - a TV board that reloads itself
