# n8n Workflows

Two workflows, both authored and verified against **n8n 2.37.1**. Node
`typeVersion`s were read out of a running container rather than guessed, so
these files import cleanly on that version. Older 1.x n8n will not accept them.

| File | Workflow id | What it does |
|---|---|---|
| `main-workflow.json` | `LabTriageMain001` | intake → triage → HubSpot → Slack approval |
| `error-handling-workflow.json` | `LabTriageErr0001` | catches failures from the above, alerts Slack |

Import instructions are in [`../docs/setup-guide.md`](../docs/setup-guide.md)
section 5. Read that first — there are two traps (both workflows must be Active,
and re-importing deactivates them).

---

## Credentials

These files reference two credentials **by name and id**. They contain no secret
values — only pointers — so they are safe to commit, but the credentials
themselves must exist in your n8n instance with matching ids:

| Credential type | n8n internal name | id referenced | Used by |
|---|---|---|---|
| HubSpot App Token | `hubspotAppToken` | `hubspotLabSupp01` | `HubSpot: Upsert Contact` and every HubSpot HTTP Request node |
| Slack API | `slackApi` | `slackLabSupport1` | `Slack: Request Approval`, `Slack: Alert on Failure` |

If you create the credentials through the n8n UI they will get random ids
instead, and the nodes will show "credential not found" — just re-select yours
from each node's dropdown once.

The HTTP Request nodes use **Predefined Credential Type → HubSpot App Token**,
so the *same* HubSpot credential serves both them and the native HubSpot node.
You do not need two.

The Slack credential needs the bot token. The **Signing Secret is optional for
this setup** — it is only required for n8n's "Capture Who Responded" mode, which
resolves buttons inside Slack and needs public HTTPS. Verified working here with
the access token alone.

---

## Main pipeline, node by node

| # | Node | Type / version | Notes |
|---|---|---|---|
| 1 | Webhook: Support Request | `webhook` 2.1 | `POST /webhook/lab-support-intake`, response mode "Using Respond to Webhook node" |
| 2 | Config | `set` 3.5 | **The only node you should need to edit.** Base URLs, pipeline/stage ids, default owner |
| 3 | Validate & Normalize | `code` 2 | Checks `customer_email` and `message`; never throws — a bad payload is a 400, not an incident |
| 4 | If: Payload Valid? | `if` 2.3 | true → triage, false → 400 |
| 5 | Respond 400: Invalid Payload | `respondToWebhook` 1.5 | Returns the specific validation errors |
| 6 | Call Triage Agent | `httpRequest` 4.5 | `POST http://host.docker.internal:8000/triage`, 60s timeout, 2 tries |
| 7 | Respond 502: Triage Failed | `respondToWebhook` 1.5 | Error branch of #6 — see "Why 502" below |
| 8 | Stop and Error | `stopAndError` 1 | Marks the execution failed so the error workflow fires |
| 9 | Shape for HubSpot | `code` 2 | Builds the ticket properties, the contact fields, and the Slack message. **Owner routing table lives here** |
| 10 | Respond 202: Accepted | `respondToWebhook` 1.5 | Answers the caller before the human approval step |
| 11 | HubSpot: Upsert Contact | `hubspot` 2.2 | Create-or-update by email |
| 12 | HubSpot: Create Ticket | `httpRequest` 4.5 | Raw CRM v3 — see "Why not the HubSpot node" below |
| 13 | HubSpot: Associate Ticket to Contact | `httpRequest` 4.5 | v4 *default* association endpoint; contact id comes from `vid` |
| 14 | Slack: Request Approval | `slack` 2.7 | `sendAndWait`, response type Approval — execution pauses here |
| 15 | If: Approved? | `if` 2.3 | Branches on `$json.data.approved` |
| 16 / 17 | HubSpot: Mark Approved / Flag for Manual Handling | `httpRequest` 4.5 | Moves the ticket stage and records the decision |

### Configuration

Everything tunable is in the **Config** node:

| Field | Default | Change it to |
|---|---|---|
| `hubspotBase` | `https://api.hubapi.com` | `http://host.docker.internal:8010/hubspot` to run against the local mocks |
| `agentUrl` | `http://host.docker.internal:8000/triage` | your agent, if not on the host |
| `slackChannel` | `lab-support-alerts` | your channel |
| `ticketPipelineId` / `ticketStageId` | `0` / `1` | your real ids (setup guide 3.4) |
| `stageAfterApproval` / `stageAfterRejection` | `2` / `3` | your real stage ids |
| `defaultOwnerId` | `98177135` | your owner id — fallback when a category is not in the routing map |

> The Slack channel name is also set on the two Slack nodes directly — the
> Config value documents intent, but n8n resource locators cannot be driven from
> another node's field without an expression, so change it in both places if you
> rename the channel.

### Owner routing

Spec Phase 4 suggests "a Switch node on `category` → hardcoded owner IDs is fine
for a demo". This implementation puts the routing table in the **Shape for
HubSpot** Code node instead:

```js
const OWNER_BY_CATEGORY = {
  instrument_integration: '98177135',
  data_pipeline: '98177135',
  workflow_config: '98177135',
  billing: '98177135',
  other: '98177135',
};
```

A Switch would need five branches re-converging into the same ticket-creation
node — five extra nodes to express one lookup. The map is one editable place and
routes identically. Swap in a Switch if you would rather see the branching on
the canvas.

**These ids are portal-specific.** They come from `GET /crm/v3/owners` and mean
nothing in another HubSpot account — if you point this at a different portal,
re-run that call and replace them. All five currently resolve to the same person
because this portal has one owner; the per-category shape is kept so splitting
the queues later is a one-line edit per row.

A category missing from the map falls back to `Config.defaultOwnerId`. If both
are empty the ticket is created **unassigned** — deliberately, rather than
assigned to the wrong person.

### Why 502, not 200

The first live run of this pipeline exposed a real defect: when the triage agent
was down, the workflow failed but the webhook still answered **HTTP 200 with an
empty body**. A lab submitting a ticket would have been told it was accepted
when it had been dropped.

Node #6 now has an error output wired to Respond 502 → Stop and Error. The
caller gets a 502 carrying the actual reason, and the execution is still marked
failed so the Error Trigger workflow fires. Both things have to happen; either
one alone leaves a hole.

### Why not the HubSpot node for tickets

n8n's HubSpot node does not expose user-defined custom properties on the ticket
operation, and this pipeline must write `hs_ticket_category`, `urgency`, and
`ai_summary`. So ticket creation goes through the raw CRM v3 API on an HTTP
Request node.
Contacts still use the native node, whose Create/Update operation handles
email deduplication for us.

The association uses HubSpot's v4 **default** association endpoint
(`PUT /crm/v4/objects/tickets/{id}/associations/default/contacts/{id}`) rather
than posting an explicit `associationTypeId`, so there is no magic number to go
stale.

### The `vid` trap

n8n's HubSpot node talks to HubSpot's **legacy v1 contacts API**, which returns
the contact as `vid` — there is no `id` field. Reading `.id` yields `undefined`,
which interpolates into the association URL as an empty string, so the request
goes to `.../associations/default/contacts/` and HubSpot answers 400. That reads
like an auth or permissions problem and is not.

The node therefore uses `vid` with an `id` fallback:

```
{{ $('HubSpot: Upsert Contact').first().json.vid || $('HubSpot: Upsert Contact').first().json.id }}
```

Found by inspecting a real failed execution, not by reading docs.

### Category is `hs_ticket_category`

HubSpot ships a built-in ticket property labelled "Category" whose internal name
is `hs_ticket_category`. A property you create labelled "Category" lands on that
built-in field rather than creating a custom `category`. The workflow writes
`hs_ticket_category`, which is the better target anyway — it shows up in
HubSpot's native ticket UI and reporting. `urgency` and `ai_summary` are genuine
custom properties.

---

## Error workflow

`Error Trigger` → `Format Alert` (Code) → `Slack: Alert on Failure`.

The Code node reads every field defensively, because n8n's error payload differs
between a node failure and a trigger failure, and an alert that throws while
reporting an error is worse than no alert. The Slack message carries the
workflow name, the failed node, the error message, the first three stack lines,
and a link to the execution.

It is already wired as the main workflow's error workflow via
`settings.errorWorkflow`, so there is nothing to configure — but it **must be
Active** or n8n will refuse to run it.

### Testing it

Point the **Call Triage Agent** node at a bad URL (or just stop the agent), post
a ticket, and an alert should land in Slack within seconds. Confirmed working
during the build: with the agent returning 502, n8n logged
`Calling Error Workflow for "LabTriageMain001"` and the handler ran through to
the Slack node.

---

## Running against the mocks

No HubSpot or Slack account needed:

```bash
python -m uvicorn tools.mock_services:app --port 8010
```

Then set `hubspotBase` in the Config node to
`http://host.docker.internal:8010/hubspot` and run a ticket through. Inspect
what was captured at <http://localhost:8010/mock/state>.

The Slack nodes still need a real credential — Slack has no mock equivalent that
n8n's node will accept. To exercise the pipeline without Slack at all, disable
the two Slack nodes (select, then `D`) and connect
`HubSpot: Associate Ticket to Contact` straight to `If: Approved?`.

---

## CLI reference

Useful during development; the UI is easier for day-to-day work.

```bash
# import (deactivates the workflow!)
docker cp n8n/main-workflow.json n8n:/tmp/main.json
MSYS_NO_PATHCONV=1 docker exec n8n n8n import:workflow --input=/tmp/main.json

# re-activate
MSYS_NO_PATHCONV=1 docker exec n8n n8n update:workflow --id=LabTriageMain001 --active=true
docker restart n8n     # required for activation changes to take effect

# export whatever you edited in the UI, back to these files
MSYS_NO_PATHCONV=1 docker exec n8n n8n export:workflow --id=LabTriageMain001 --output=/tmp/out.json
docker cp n8n:/tmp/out.json n8n/main-workflow.json
```

`MSYS_NO_PATHCONV=1` is needed in Git Bash on Windows, which otherwise rewrites
`/tmp/main.json` into a Windows path before Docker sees it.

The workflow JSON files each carry a top-level `id`. The CLI importer requires
one (it fails with `NOT NULL constraint failed: workflow_entity.id` without it);
the UI importer does not care.
