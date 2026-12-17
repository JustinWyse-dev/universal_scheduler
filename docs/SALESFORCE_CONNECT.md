# Connecting Roundup to Salesforce (read-only)

For NAC's **Salesforce admin** and **IT Lead**. It says what Roundup needs from Salesforce, how to
set it up so Roundup can read only what it should, how to test it, and how to switch it off again in
one step. Nothing here changes a record in Salesforce: Roundup only reads.

Roundup runs today from snapshot files (`SF_MODE=snapshot`). Moving to live reading needs four
things and no code change: an integration user, a filled-in mapping file, the connection's settings
on an approved computer, and one setting, `SF_MODE=live`.

The owner's short ask that goes with this guide is ask 5 in [ASKS.md](ASKS.md).

## What Roundup does and never does

| Roundup does | Roundup never does |
|---|---|
| Sends `GET /services/data/<version>/query` with SOQL built only from the mapping's allowlist | Writes, updates or deletes anything. The only POST is the one that asks for a sign-in token. `tests/test_salesforce_live.py` fails if any other kind of request appears in the code |
| Reads only the fields listed in the mapping (plus `Id` and `SystemModstamp`) | Uses `FIELDS(ALL)`, or any field whose name or label looks sensitive: the mapping loader refuses the whole file if one does (`roundup/salesforce/sensitive.py`) |
| After the first full read, asks only for what changed (`SystemModstamp`), and re-reads in full once a day | Reads participant records, health, disability, diagnosis, weight, height, age or birth date, contact details, payments, scholarships or incidents |
| Watches the `Sforce-Limit-Info` header: slows down at 70% of NAC's daily API allowance and stops at 85% (`SF_LIMIT_SLOW_AT`, `SF_LIMIT_STOP_AT` in `roundup/config.py`) | Stores Restricted data, or keeps a copy of anything outside the allowlist |
| Keeps an "as of" time per object; when a read fails it keeps the last good copy, marked ⚠ | Runs on the public demo (it refuses on Streamlit Community Cloud and in sample mode) |

No AI tool holds these credentials or runs live mode. The steps below are done by people at NAC.

## Before you start: decisions

- [ ] **The host.** The computer or server that runs Roundup in live mode. It must be one NAC
      approves (not Streamlit Community Cloud, and not a personal laptop for anything past a test).
- [ ] **NAC's Salesforce edition**, and whether it includes free Salesforce Integration user
      licenses.
- [ ] **HandsOn Connect**: in NAC's org, or its own org? If it's separate, it needs its own
      integration user and connection (the `SF_HANDSON_*` settings below).
- [ ] **Who owns it**: the person who deactivates the user and rotates the secret (see Rollback).

## Step 1: the objects and fields Roundup reads

The committed list is `roundup/salesforce/mapping.example.toml`. NAC's real mapping goes in
`data_private/salesforce/mapping.toml` on the host, which git never sees. GoMeddo's names come from
its public managed package; NAC's own objects are placeholders until the admin fills them in.

| What Roundup reads | Object | Why |
|---|---|---|
| Offerings (classes and lessons that can be booked) | The object behind today's `aa.portal_offering` (to fill in) | Times, program, capacity, spots left, staff expected and assigned, status |
| GoMeddo reservations | `B25__Reservation__c` | Lodge stays and Equestrian lessons: times, resource, status (readiness), title, instructor and horse |
| GoMeddo resources | `B25__Resource__c` | Lodge rooms, arenas and tracks, with capacity |
| Group estimates | The object behind today's `aa.group_exp` (to fill in) | Planned group days, stage, program, head count. Never revenue |
| HandsOn Connect shifts | The occurrence object (to fill in) | Shift times, opportunity, volunteers needed, status |
| HandsOn Connect sign-up counts | The connection object (to fill in) | A COUNT of confirmed sign-ups per shift, never who signed up |

The `fields` list under each source in the mapping is the allowlist. When the admin has filled it in:

```powershell
.\.venv\Scripts\python.exe -m roundup.salesforce.check_mapping "C:\path\to\describe exports"
```

`check_mapping` works offline from the objects' describe exports: it confirms every field exists, has
the expected type and doesn't look sensitive. Set `verified = true` on each source it confirms.

## Step 2: a permission set that can only read those fields

Create a permission set, for example **Roundup Read Only**:

- **Object settings:** Read only, on each object in Step 1. No Create, Edit, Delete, View All or
  Modify All.
- **Field-level security:** Read access on the allowlisted fields only. Everything else stays hidden,
  so even a mistaken query can't return it. In particular, leave hidden every field about health,
  disability, diagnosis, weight, height, age or birth date, contact details, payments, scholarships
  and incidents.
- **System permissions:** API Enabled. Nothing else.

## Step 3: the integration user

- Create a user with the **Salesforce Integration** user license and the **Minimum Access - API Only
  Integrations** profile (it can't sign in to the Salesforce screens).
- Assign the **Salesforce API Integration** permission set license and the **Roundup Read Only**
  permission set.
- On the profile, set **Login IP Ranges** to the host's address only.
- Name it so anyone can tell what it is, for example "Roundup integration (read only)".

## Step 4: an External Client App for the sign-in

- Create an **External Client App** with OAuth on, and the **client credentials flow** enabled.
- **Run as:** the integration user from Step 3.
- **OAuth scope:** `api` only. Not `full`, not `refresh_token`.
- **IP relaxation:** enforce IP restrictions.
- Note the consumer key and secret: they go on the host in Step 5, and nowhere else.

## Step 5: settings on the host

Set these on the host only: as environment variables, or in `.streamlit/secrets.toml` on that
computer. Never in the repository, a document, an email or a chat.

| Setting | Value |
|---|---|
| `SF_DOMAIN` | NAC's My Domain URL (`https://<my-domain>.my.salesforce.com`) |
| `SF_CLIENT_ID` | The External Client App's consumer key |
| `SF_CLIENT_SECRET` | Its consumer secret |
| `SF_AUTH` | `integration` |
| `SF_MODE` | `live` (leave it unset, or `snapshot`, to keep reading the snapshot) |
| `SF_HANDSON_DOMAIN`, `SF_HANDSON_CLIENT_ID`, `SF_HANDSON_CLIENT_SECRET` | Only if HandsOn Connect is its own org |

Live mode refuses to start, reads the snapshot instead and says why on **About the data**, when the
app is in sample mode, on Streamlit Community Cloud, without these settings, or with
`SF_AUTH=as_user` (reading as each signed-in person needs Microsoft sign-in, which isn't built).

## Step 6: the smoke test

On the host, with the settings in place:

```powershell
.\.venv\Scripts\python.exe -m roundup.salesforce.smoke
```

It reads each source once and prints only counts and "as of" times, never a name or a record:

```
Window: 2026-12-08 to 2027-01-12
OK  Salesforce offerings: 224 rows, as of 2026-12-15T07:00-07:00
OK  GoMeddo reservations: 58 rows, as of 2026-12-15T07:00-07:00
...
```

It ends with 0 when every source read, 1 when one failed (the line says why), and 2 when live mode
isn't allowed on that computer (nothing is sent).

## Step 7: the parallel run

Run snapshot and live side by side for **two weeks** before anyone relies on live:

- [ ] Each morning, compare the counts on **About the data** (live) with the snapshot's, by source.
- [ ] Roundup's tests pass on the host (`.\.venv\Scripts\python.exe -m pytest -q`).
- [ ] NAC's daily API use (Salesforce Setup → System Overview) stays well under 70%, where Roundup
      starts slowing down.
- [ ] Program managers spot-check their own week: the same lessons, times and capacity.
- [ ] Any difference is explained (a field mapped wrong, a filter, a time zone) and fixed in the
      mapping, not in code.

## Rollback (any time, one step each)

- **In Roundup:** set `SF_MODE=snapshot` (or remove it) and restart. Roundup reads the snapshot
  again; nothing else changes.
- **In Salesforce:** the admin deactivates the integration user. One click; every token stops
  working at once.
- **If the secret may have leaked:** rotate the External Client App's consumer secret, then update
  `SF_CLIENT_SECRET` on the host.

## Outlook: the other live connection (for later)

Outlook calendars are pulled by hand today (`/refresh-data`). Reading them live needs, from NAC IT:
a Roundup app registration in Microsoft Entra, and Exchange Online's `Application Calendars.Read`
role assigned through RBAC for Applications, with a management scope covering only the shared
calendar mailboxes (never a tenant-wide `Calendars.Read`). See items B1 and B2 in
[PHASE_1.md](PHASE_1.md).

## Go / no-go

Live mode goes on when every box is ticked; any "no" means it stays on the snapshot.

- [ ] The mapping is filled in and `check_mapping` passes; every source is `verified = true`
- [ ] The permission set reads only the allowlisted fields; sensitive fields are hidden
- [ ] The integration user is API-only, IP-restricted, and has an owner who can deactivate it
- [ ] The External Client App uses the client credentials flow with the `api` scope only
- [ ] The settings are on the approved host only, not in git or any document
- [ ] The smoke test prints OK for every source
- [ ] Two weeks of parallel run, with every difference explained
- [ ] Program managers have checked their own schedules
- [ ] The rollback has been tried once (set `SF_MODE=snapshot`, restart, back to live)
- [ ] The chief programming officer and the Salesforce admin agree to switch
