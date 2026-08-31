# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

Windows + Git Bash. Always use the venv interpreter explicitly — `python` on PATH is the system 3.13, not the venv.

```bash
# setup
python -m venv venv
./venv/Scripts/python.exe -m pip install -r agent/requirements.txt

# run the triage agent (reads .env at startup only — restart after editing .env)
./venv/Scripts/python.exe -m uvicorn agent.main:app --port 8000

# run the mock HubSpot/Slack services
./venv/Scripts/python.exe -m uvicorn tools.mock_services:app --port 8010

# tests
./venv/Scripts/python.exe -m pytest                    # 15 mocked, no API key needed
./venv/Scripts/python.exe -m pytest -m live            # 4 real OpenAI calls, costs cents
./venv/Scripts/python.exe -m pytest agent/tests/test_triage_agent.py::test_confidence_is_clamped_into_range
```

`pytest.ini` sets `addopts = -m "not live"`, so live tests are excluded by default and must be opted into.

There is no linter or formatter configured.

## Architecture

Three deliberately separable pieces:

| Piece | Responsibility |
|---|---|
| `agent/` (FastAPI) | All reasoning: classify, summarize, draft. Knows nothing about HubSpot, Slack, or n8n. |
| `n8n/*.json` | All plumbing: validation, routing, retries, CRM writes, the approval gate. |
| `n8n/error-handling-workflow.json` | Separate workflow so a pipeline failure cannot silence its own alarm. |

That boundary is why the whole test suite runs with no network and no credentials. Keep it: do not teach the agent about HubSpot, and do not put prompt logic in a Code node.

**Request path:** webhook → validate → `POST /triage` → shape → respond 202 → HubSpot contact → ticket → association → Slack approval (pauses) → approve/reject branch.

### `agent/` specifics

- **`models.py` has three Pydantic models on purpose.** OpenAI strict structured outputs reject `minimum`/`maximum`, so `TriageLLMOut` (sent to the API) carries no numeric bounds, and `TriageOut.from_llm()` clamps `confidence` into `[0,1]`. Adding a `Field(ge=…)` to the model passed as `response_format` will break the API call. Verify with `openai.lib._pydantic.to_strict_json_schema`.
- **A failed triage raises `TriageError` → HTTP 502.** Never return a default classification on failure; the pipeline is designed to wake a human instead of silently mislabelling.
- **`logging_store.py` swallows all its own exceptions** by design — logging must never fail a triage.
- The OpenAI client is created lazily so tests can import the module without a key. `triage()` accepts an injectable `client` for stubbing.

## Working on the n8n workflows

The fiddly part of this repo. Workflows are pinned to **n8n 2.37.1**; node `typeVersion`s were read from the running container, not guessed. They will not import into 1.x.

```bash
docker run -d --name n8n -p 5678:5678 -v n8n_data:/home/node/.n8n \
  -e N8N_WEBHOOK_URL=http://localhost:5678/ n8nio/n8n:2.37.1

# edit -> import -> reactivate -> restart  (all four steps are required)
docker cp n8n/main-workflow.json n8n:/tmp/main.json
MSYS_NO_PATHCONV=1 docker exec n8n n8n import:workflow --input=/tmp/main.json
MSYS_NO_PATHCONV=1 docker exec n8n n8n update:workflow --id=LabTriageMain001 --active=true
docker restart n8n
```

Traps, all hit during the build:

- **`MSYS_NO_PATHCONV=1` is required** for any `docker exec` with an absolute container path — Git Bash rewrites `/tmp/main.json` into a Windows path first.
- **Re-importing deactivates the workflow.** The webhook then 404s until you reactivate *and* restart.
- **Activation changes need a container restart** to take effect; the CLI says so and means it.
- **The CLI importer requires a top-level `id`** in the workflow JSON (`LabTriageMain001` / `LabTriageErr0001`), or it fails with `NOT NULL constraint failed: workflow_entity.id`. The UI importer does not.
- **The error workflow must itself be Active**, or n8n logs `Workflow ... is not active and cannot be executed` and the alert is silently lost.
- **From inside the container, the agent is `http://host.docker.internal:8000`**, never `localhost`.
- Do not set `N8N_RUNNERS_ENABLED` (deprecated in 2.x); use `N8N_WEBHOOK_URL`, not `WEBHOOK_URL`.

**To inspect a failed run**, read n8n's SQLite directly — copy `database.sqlite` *and* `database.sqlite-wal` out of the container, or recent executions will be missing:

```bash
docker cp n8n:/home/node/.n8n/database.sqlite     /tmp/n8ndb.sqlite
docker cp n8n:/home/node/.n8n/database.sqlite-wal /tmp/n8ndb.sqlite-wal
# then query execution_entity / execution_data
```

This is how the `vid` bug below was found. Node parameter schemas can be read the same way, out of
`/usr/local/lib/node_modules/n8n/node_modules/n8n-nodes-base/dist/nodes/...` — do that rather than guessing when editing workflow JSON.

## HubSpot integration facts

- **The category property is `hs_ticket_category`, not `category`.** HubSpot ships a built-in ticket property labelled "Category"; a user-created "Category" maps onto it. `urgency` and `ai_summary` are genuine custom properties.
- **n8n's HubSpot node uses HubSpot's legacy v1 contacts API and returns `vid`, not `id`.** Reading `.id` yields `undefined`, which interpolates into the association URL as empty and produces a 400 that looks like an auth failure. The workflow uses `vid` with an `id` fallback.
- **Tickets are created via raw CRM v3 HTTP Request nodes**, not the HubSpot node, because the node cannot set custom properties. Both share one `hubspotAppToken` credential via *Predefined Credential Type*.
- Association uses the v4 **default** endpoint (`PUT /crm/v4/objects/tickets/{id}/associations/default/contacts/{id}`) so no `associationTypeId` is hardcoded.
- Owner ids in the `OWNER_BY_CATEGORY` map inside the `Shape for HubSpot` node are **portal-specific**; re-read `GET /crm/v3/owners` for a different portal.

## Sample data

`sample_tickets.json` / `one_ticket.json` use `.example` addresses and are what the **tests** consume. HubSpot rejects that TLD with `INVALID_EMAIL`, so anything hitting **real HubSpot** must use the `*_crm.json` variants, which use `@<company>.example.com`.

## Configuration

Runtime knobs live in the **Config** node at the head of the main workflow (base URLs, pipeline/stage ids, default owner) — change those rather than editing downstream nodes. Point `hubspotBase` at `http://host.docker.internal:8010/hubspot` to run against the local mocks.

Secrets are in `.env` (gitignored) for the agent; n8n keeps HubSpot and Slack credentials in its own encrypted store. The committed workflow JSON contains credential **ids and names only** — verify no secret strings leak into it before committing.

## Known gaps

- The Slack gate implements approve/reject only. The spec's definition of done says approve/**edit**/reject; `responseType: customForm` with a `textarea` `defaultValue` would close it.
- The reject branch has never been exercised end to end.
- The mock path works per-endpoint but has not been run as a full pipeline.
