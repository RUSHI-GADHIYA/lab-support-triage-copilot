# Architecture

## The problem

A lab informatics support inbox receives requests that differ enormously in
consequence. "Which pricing tier includes extra connectors?" can wait a week.
"Our QC pipeline hasn't flagged a failed batch in three days" means the customer
may have already shipped bad results to their own clients. Both arrive as plain
prose in the same inbox, and the second one does not necessarily shout.

Triage is the bottleneck: reading, classifying, routing, and writing a first
reply. That work is mechanical enough for a model to draft and consequential
enough that a human must sign it.

## The shape of the solution

```mermaid
flowchart LR
    A[Webhook: New Support Request] --> B[n8n: Validate and Normalize]
    B --> C[HTTP Request Node: Call Triage Agent]
    C --> D[FastAPI + OpenAI: Classify, Extract, Draft Reply]
    D --> C
    C --> E[n8n: Parse Agent Response]
    E --> F[HubSpot: Create/Update Contact + Ticket]
    F --> G[HubSpot: Assign Owner by Category]
    G --> H[Slack: Notify Rep with AI Draft for Approval]
    E -.on error.-> X[Error Trigger Workflow]
    X --> Y[Slack: Alert on Failure]
```

Three components, deliberately separable:

| Component | Responsibility | Why it is its own thing |
|---|---|---|
| **Triage agent** (FastAPI) | All reasoning: classify, summarize, draft | Testable offline, swappable, has no idea HubSpot exists |
| **n8n** | All plumbing: validation, routing, retries, CRM writes, approvals | Changing the workflow needs no redeploy |
| **Error workflow** | Making failure loud | Separate so a failure in the pipeline cannot silence its own alarm |

The agent knows nothing about HubSpot, Slack, or n8n. It takes a ticket and
returns a judgment. That boundary is what makes the whole thing testable: the
entire test suite runs with no network and no credentials.

---

## Walking one ticket through

Take sample ticket 4 — VerityDx Labs, whose QC pipeline has not flagged a failed
batch in three days.

### 1. Intake and validation

The ticket arrives at `POST /webhook/lab-support-intake`. A Code node checks
that `customer_email` and `message` are present and that the email is
well-formed, then normalizes the payload — trimming whitespace, defaulting a
missing `submitted_at` to now, coercing absent optional fields to `null`.

This node **never throws**. A malformed request from a client is a 400, not an
incident; only genuine failures should wake anyone up. Invalid payloads take a
branch to a Respond node that returns the specific errors:

```json
{"status":"rejected","error":"Invalid payload","details":["message is required"]}
```

### 2. Triage

An HTTP Request node calls the agent. On Windows the URL must be
`http://host.docker.internal:8000/triage` — inside the container, `localhost`
means the container itself.

The agent builds one OpenAI request: a system prompt defining the five
categories and four urgency levels, and a user turn rendering the ticket. The
response is constrained by **structured outputs** against a JSON schema
generated from a Pydantic model, so `category` and `urgency` cannot come back as
anything outside their enums. That is a stronger guarantee than parsing text and
hoping.

For this ticket the model should return `data_pipeline` (data moves but is
silently wrong — no specific instrument connection is at fault) and `critical`
(bad results may already have reached the customer's own clients).

Three Pydantic models are involved, which looks redundant until you hit the
reason. OpenAI's strict schema mode rejects `minimum` and `maximum`, so the
model handed to the API (`TriageLLMOut`) carries no numeric bounds, and
`confidence` is clamped into `[0,1]` when converting to the public `TriageOut`.
Enums are enforced by the API; the numeric range is enforced by us.

### 3. Failure is a first-class path

If the agent is unreachable, times out, or the model refuses, the agent raises
and FastAPI returns **502** with the real reason. The pipeline does *not*
fall back to a default classification — quietly labelling an unreachable ticket
"other / medium" would mislabel exactly the tickets nobody looked at.

In n8n the HTTP node retries once, then takes its error output to:

1. **Respond 502** — the caller learns the ticket was not accepted, and why.
2. **Stop and Error** — the execution is marked failed, so the Error Trigger
   workflow fires.

Both are needed. Responding without failing hides the incident; failing without
responding tells the customer's system the ticket was accepted. The first live
run of this pipeline did exactly the latter — returning HTTP 200 and an empty
body on failure — which is why this branch exists.

### 4. Shaping

A Code node merges ticket and triage into the exact payloads the downstream
nodes send: HubSpot ticket properties, contact fields, and the Slack message
text. The HTTP nodes stay dumb; there is one place to change a field name.

The owner routing table lives here — a category-to-owner-id map. Left blank, a
ticket is created **unassigned** rather than assigned to the wrong person.

### 5. Answer the caller, then keep working

A Respond node returns **202 Accepted** with the triage result and a note that
approval is pending. This happens *before* the approval step on purpose: the
execution is about to pause for however long a human takes to click a button,
and no HTTP client should be held open for that.

### 6. HubSpot

Three calls:

1. **Upsert contact** by email (native HubSpot node — its Create/Update
   operation handles deduplication).
2. **Create ticket** via raw `POST /crm/v3/objects/tickets`. This uses the API
   directly because n8n's HubSpot node cannot set user-defined custom
   properties, and `category`, `urgency`, and `ai_summary` are exactly that.
3. **Associate** ticket to contact via the v4 *default* association endpoint,
   so no `associationTypeId` magic number can go stale.

All three share one HubSpot App Token credential — the HTTP nodes use n8n's
"Predefined Credential Type" option rather than a separate header credential.

### 7. The human gate

A Slack node using **Send and Wait for Response** posts the draft with Approve
and Reject buttons and **pauses the execution**. The message carries everything
needed to decide without opening HubSpot: who wrote in, their company and
instrument, the assigned category and urgency with a confidence percentage, the
original message quoted, the internal summary, and the proposed reply.

The prompt constrains the draft hard: never state a root cause it was not told,
never promise a resolution time or an escalation, never invent ticket numbers or
prices. The live test suite asserts these — a draft containing "within 24 hours"
fails the build.

Approve moves the ticket forward a stage; Reject flags it for manual handling.
Neither branch emails the customer. Sending stays a human action, deliberately.

### 8. When something breaks

Any failure in the main workflow triggers the error workflow. Its Code node
reads n8n's error payload defensively — the shape differs between a node failure
and a trigger failure, and an alert that throws while reporting an error is
worse than none — then posts the workflow name, failed node, error message, the
first three stack lines, and a link to the execution.

The alert says plainly that the ticket was **not** written to HubSpot and no rep
was notified, so whoever reads it knows there is a customer waiting.

---

## Trade-offs

**Why n8n rather than code?** The plumbing changes far more often than the
reasoning does. Adding a Teams notification or a second CRM field should not
require a redeploy. The cost is that workflow JSON is version-sensitive — these
files are pinned to n8n 2.37.1 and will not import into 1.x.

**Why a separate FastAPI service rather than n8n's own AI nodes?** Testability.
The agent has a real test suite, deterministic mocked runs, and version-pinned
dependencies. Prompt logic in a workflow node is difficult to test and diff.

**Why SQLite rather than a real database?** The logging requirement is a
"tickets processed" view for a demo. SQLite needs no service and no credential.
It is the wrong choice the moment more than one process writes to it.

**Why `gpt-4o-mini`?** Classification against a fixed taxonomy plus short
drafting is not a frontier-model task, and cost matters at ticket volume. The
model is configurable via `OPENAI_MODEL`.

## Known limits

- **Approval buttons open a browser page.** n8n's in-Slack button variant
  ("Capture Who Responded") needs n8n reachable from Slack over public HTTPS.
  Left off so the demo works against `localhost`; the upgrade path is documented
  in the setup guide.
- **No deduplication of repeat tickets.** The same customer emailing twice
  creates two tickets against one contact.
- **The owner map is static.** No load balancing, no availability awareness.
- **No retry queue.** A failed ticket alerts a human; it is not automatically
  reprocessed.
- **Single-tenant.** One HubSpot account, one Slack channel, one owner map.
