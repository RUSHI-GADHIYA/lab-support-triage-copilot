# Lab Support Triage Copilot

**An AI triage pipeline for lab and instrument support requests, built with n8n, HubSpot, and the OpenAI API.**

A diagnostics lab emails support: *"Our HPLC stopped syncing runs to LIMS after last night's update and samples are backing up."* Within seconds this pipeline has classified it, judged its urgency, written a routed ticket into HubSpot, and put a drafted reply in front of a human rep in Slack — who approves or rejects it before anything reaches the customer.

**Nothing is ever sent to a customer automatically.** The AI drafts; a person decides.

> **Status:** built, running, and verified end to end against a real HubSpot portal and Slack workspace — not a mockup. All four sample tickets have been through the live pipeline. 15 mocked tests + 4 live API tests, all green.

<!--
  Recording a walkthrough? docs/demo-script.md is a word-for-word 2:45 script.
  Add the link here when you have one:
  **Demo video:** https://...
-->

---

## What it looks like

The screenshots below are from a live run against a real HubSpot portal and Slack workspace.

| | |
|---|---|
| ![n8n pipeline canvas](docs/images/n8n-canvas.jpg) | **The pipeline in n8n.** Intake → validate → AI triage → HubSpot contact, ticket and association → Slack approval gate. The lower branch off the triage call is the failure path. |
| ![Ticket in HubSpot](docs/images/hubspot-ticket.jpg) | **The result in HubSpot.** The subject and summary were written by the agent, the contact was created and associated automatically, and the status advanced from *New* to *Waiting on contact* the moment the rep approved the draft in Slack. |
| ![Slack approval request](docs/images/slack-approval.jpg) | **The human gate.** The rep gets the customer's message, the classification with a confidence score, and the proposed reply — with Approve and Reject buttons. The workflow pauses here until someone decides. |
| ![n8n execution history](docs/images/n8n-execution.jpg) | **Execution history.** Every run is inspectable node by node — which is how the bugs below were found. |

---

## What this demonstrates

Built to exercise the exact toolchain of an AI automation engineering role:

| Capability | Where to see it |
|---|---|
| **Build and maintain n8n workflows** | [`n8n/main-workflow.json`](n8n/main-workflow.json) — 17 nodes, plus a separate error-handler workflow. Authored against n8n 2.37.1 node schemas read from the running container, not guessed. |
| **HubSpot CRM processes** — properties, pipelines, routing, notifications | Custom ticket properties, create-or-update contacts, v4 associations, owner routing by category, pipeline stage transitions on approval |
| **JavaScript, API requests, data transformations** | Code nodes for validation and payload shaping ([`Validate & Normalize`, `Shape for HubSpot`](n8n/main-workflow.json)); raw HubSpot CRM v3/v4 calls; Slack Web API |
| **APIs, webhooks, integrations** | Webhook intake, HubSpot REST, Slack API, OpenAI structured outputs — four systems joined |
| **Python service development** | [`agent/`](agent/) — FastAPI, Pydantic schemas, SQLite logging, pytest suite |
| **Documentation** | [Setup guide](docs/setup-guide.md) (click-by-click for HubSpot, Slack, n8n), [architecture walkthrough](docs/architecture.md), [node-by-node notes](n8n/README.md) |
| **Monitoring and troubleshooting** | A dedicated error workflow, and the three real bugs below |

**Domain:** the sample tickets are drawn from real lab informatics problems — instrument-to-LIMS connectivity, QC pipelines silently passing failed batches, sample-intake approval steps, connector licensing. The classification taxonomy is built around them.

---

## What broke, and how I found it

Everything below was found by *running* the pipeline, not by reading documentation. This is the part I'd most want to talk through.

**1. A failed workflow told the customer their ticket was accepted.**
When the triage agent was down, n8n's webhook still answered **HTTP 200 with an empty body**. A lab submitting a ticket would have believed it was received when it had been dropped — the worst possible failure mode for a support system. Fixed by giving the triage call an error output that responds **502 with the real reason** *and then* hits Stop and Error, so the caller is told the truth and the alert still fires. Either half alone leaves a hole.

**2. Every ticket-to-contact association failed with HubSpot 400.**
The ticket and contact were created fine, but never linked. The n8n logs only showed a 400. I pulled the stored execution data out of n8n's SQLite database and looked at the resolved URL: it ended `/contacts/` with no id. Cause: n8n's HubSpot node talks to HubSpot's **legacy v1 contacts API**, which returns the contact as `vid` — there is no `id` field, so `.id` silently interpolated as empty. Reads like an auth problem; isn't. Fixed with a `vid` fallback.

**3. The `category` property didn't exist — and no one had noticed.**
HubSpot ships a **built-in** ticket property labelled "Category" whose internal name is `hs_ticket_category`. Creating a property labelled "Category" quietly lands on that built-in field instead of making a custom `category`. Writing to `category` would have 400'd on every ticket. Caught by verifying the property list over the API before trusting it. Writing the built-in field turned out to be the better choice anyway — it appears in HubSpot's native ticket UI and reporting.

A fourth, smaller one: HubSpot's email validation rejects the `.example` addresses used in the test data outright, so the CRM-facing samples use `@<company>.example.com` — still IANA-reserved, but with a TLD HubSpot accepts.

---

## Design decisions worth knowing

- **A failed triage returns 502, never a default classification.** Guessing "other / medium" when the model is unreachable would quietly mislabel exactly the tickets nobody looked at. The pipeline would rather wake a human.
- **Category and urgency are enforced by OpenAI's structured outputs**, not by parsing text, so a downstream node can never receive a value outside the enums.
- **Ticket creation uses the raw HubSpot CRM v3 API**, because n8n's HubSpot node cannot set custom properties.
- **The rep is asked to approve, not merely notified.** Slack's approval buttons pause the workflow until a person decides.
- **Urgency is judged on impact, not tone.** A calm message describing undetected bad results outranks an angry one about a cosmetic issue — and the live tests assert this holds.
- **Logging can never fail a triage.** The SQLite writer swallows its own errors.

## How this was built

Written with **Claude Code** as the AI pair — used to author the n8n workflow JSON against schemas read from the running container, to write the FastAPI service and its tests, and to diagnose the three bugs above. The n8n workflows were verified by importing and executing them against a live instance rather than by inspection.

---
---

# Technical reference

## Architecture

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

A written walkthrough is in [`docs/architecture.md`](docs/architecture.md).

## What's in here

```
agent/          FastAPI triage service (the only part with any AI in it)
n8n/            Two importable workflows: the pipeline and the error handler
tools/          Local mock HubSpot + Slack, so the pipeline runs without accounts
docs/           Setup guide, architecture walkthrough, demo script
sample-data/    The four test tickets
```

## Quickstart

Full click-by-click instructions, including creating the HubSpot and Slack
accounts, are in **[`docs/setup-guide.md`](docs/setup-guide.md)**. The short
version:

```bash
# 1. Agent
cp .env.example .env            # then add your OPENAI_API_KEY
python -m venv venv
./venv/Scripts/python.exe -m pip install -r agent/requirements.txt
./venv/Scripts/python.exe -m uvicorn agent.main:app --port 8000

# 2. n8n
docker run -d --name n8n -p 5678:5678 -v n8n_data:/home/node/.n8n \
  -e N8N_WEBHOOK_URL=http://localhost:5678/ n8nio/n8n:2.37.1
# then import n8n/*.json and add credentials (setup guide section 5)

# 3. Send a ticket
curl -X POST http://localhost:5678/webhook/lab-support-intake \
  -H "Content-Type: application/json" \
  -d @sample-data/one_ticket_crm.json
```

### Trying it without HubSpot or Slack

You do not need any external account to see the pipeline work:

```bash
./venv/Scripts/python.exe -m uvicorn tools.mock_services:app --port 8010
```

Point the **Config** node's `hubspotBase` at
`http://host.docker.internal:8010/hubspot`, post a ticket, and read what was
captured at <http://localhost:8010/mock/state>.

The agent alone is also useful on its own:

```bash
curl -X POST http://localhost:8000/triage \
  -H "Content-Type: application/json" \
  -d @sample-data/one_ticket.json
```

## The triage agent

`POST /triage` takes a ticket and returns:

```json
{
  "category": "instrument_integration | data_pipeline | workflow_config | billing | other",
  "urgency": "low | medium | high | critical",
  "summary": "one-sentence internal summary",
  "drafted_reply": "customer-facing draft response",
  "confidence": 0.0
}
```

`category` and `urgency` are enforced by OpenAI's structured outputs, not by
parsing text, so a downstream node can never receive a value outside those
enums.

Also exposed: `GET /healthz`, and `GET /stats` for counts by category and
urgency across everything processed (backed by a local SQLite file).

### Tests

```bash
./venv/Scripts/python.exe -m pytest           # 15 mocked tests, no API key needed
./venv/Scripts/python.exe -m pytest -m live   # 4 real API calls, a few cents
```

The mocked suite exercises the whole code path except the network. The live
suite runs all four sample tickets through the real model and asserts the
classifications are sane *and* that the drafted reply makes no commitment the
company cannot keep.

## Requirements

- Python 3.11+ (built and tested on 3.13.7)
- Docker, for n8n 2.37.1
- An OpenAI API key
- HubSpot free CRM and a Slack workspace (optional — the mocks stand in)
