# Lab Support Triage Copilot

An automation pipeline for inbound lab and instrument support requests. A ticket
arrives on a webhook, an OpenAI-powered agent classifies it and drafts a reply,
n8n writes a routed ticket into HubSpot, and a human rep approves the draft in
Slack before anything reaches the customer.

**Nothing is ever sent to a customer automatically.** The AI drafts; a person
decides.

---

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
  -d @sample-data/one_ticket.json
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

## Design decisions worth knowing

- **A failed triage returns 502, never a default classification.** Guessing
  "other / medium" when the model is unreachable would quietly mislabel real
  tickets. The pipeline would rather alert a human.
- **The webhook answers 502 when the agent is down**, not 200. An early live run
  returned 200 with an empty body on failure, which would have told a lab its
  ticket was accepted when it had been dropped.
- **Ticket creation uses the raw HubSpot CRM v3 API**, because n8n's HubSpot node
  cannot set the custom `category` / `urgency` / `ai_summary` properties.
- **The rep is asked to approve, not just notified.** Slack's approval buttons
  pause the workflow until someone decides.
- **Logging can never fail a triage.** The SQLite writer swallows its own errors.

## Requirements

- Python 3.11+ (built and tested on 3.13.7)
- Docker, for n8n 2.37.1
- An OpenAI API key
- HubSpot free CRM and a Slack workspace (optional — the mocks stand in)
