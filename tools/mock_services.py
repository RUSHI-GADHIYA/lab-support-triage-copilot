"""Local stand-ins for HubSpot and Slack, so the whole pipeline runs today.

The build spec (section 11) asks that missing external services be stubbed
behind an interface. These routes deliberately mirror the real URL paths:

    real HubSpot  https://api.hubapi.com/crm/v3/objects/tickets
    mock HubSpot  http://localhost:8010/hubspot/crm/v3/objects/tickets

    real Slack    https://slack.com/api/chat.postMessage
    mock Slack    http://localhost:8010/slack/api/chat.postMessage

so switching the n8n workflow between mock and real is a base-URL change and
nothing else. Everything is held in memory and printed to stdout; restart the
process to reset.

Run:  python -m uvicorn tools.mock_services:app --port 8010
"""

import itertools
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import FastAPI, Request

logging.basicConfig(level=logging.INFO, format="%(asctime)s | MOCK | %(message)s")
logger = logging.getLogger("mock")

app = FastAPI(title="Mock HubSpot + Slack", version="1.0.0")

_contact_ids = itertools.count(9000001)
_ticket_ids = itertools.count(5000001)

STATE: Dict[str, List[Dict[str, Any]]] = {
    "contacts": [],
    "tickets": [],
    "associations": [],
    "slack_messages": [],
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _banner(title: str, body: str) -> None:
    logger.info("%s\n%s\n%s", title, body, "-" * 72)


# ---------------------------------------------------------------- HubSpot


@app.post("/hubspot/crm/v3/objects/contacts")
async def create_contact(request: Request):
    """Create-or-update a contact, deduplicating on email like HubSpot does."""
    payload = await request.json()
    props = payload.get("properties", {})
    email = props.get("email", "")

    for existing in STATE["contacts"]:
        if existing["properties"].get("email") == email:
            existing["properties"].update(props)
            existing["updatedAt"] = _now()
            _banner(f"HubSpot contact UPDATED  id={existing['id']}  {email}", json.dumps(props, indent=2))
            return existing

    contact = {
        "id": str(next(_contact_ids)),
        "properties": props,
        "createdAt": _now(),
        "updatedAt": _now(),
    }
    STATE["contacts"].append(contact)
    _banner(f"HubSpot contact CREATED  id={contact['id']}  {email}", json.dumps(props, indent=2))
    return contact


@app.post("/hubspot/crm/v3/objects/tickets")
async def create_ticket(request: Request):
    payload = await request.json()
    props = payload.get("properties", {})
    ticket = {
        "id": str(next(_ticket_ids)),
        "properties": props,
        "createdAt": _now(),
        "updatedAt": _now(),
    }
    STATE["tickets"].append(ticket)
    _banner(
        f"HubSpot ticket CREATED  id={ticket['id']}  "
        f"category={props.get('category')}  urgency={props.get('urgency')}  "
        f"owner={props.get('hubspot_owner_id')}",
        json.dumps(props, indent=2),
    )
    return ticket


@app.put("/hubspot/crm/v4/objects/tickets/{ticket_id}/associations/default/contacts/{contact_id}")
async def associate(ticket_id: str, contact_id: str):
    link = {"ticket_id": ticket_id, "contact_id": contact_id, "at": _now()}
    STATE["associations"].append(link)
    _banner(f"HubSpot association  ticket {ticket_id} <-> contact {contact_id}", "default association")
    return {"status": "COMPLETE", **link}


@app.get("/hubspot/crm/v3/pipelines/tickets")
async def pipelines():
    """Mirrors the default HubSpot support pipeline so the setup path matches."""
    return {
        "results": [
            {
                "id": "0",
                "label": "Support Pipeline",
                "stages": [
                    {"id": "1", "label": "New"},
                    {"id": "2", "label": "Waiting on contact"},
                    {"id": "3", "label": "Waiting on us"},
                    {"id": "4", "label": "Closed"},
                ],
            }
        ]
    }


@app.get("/hubspot/crm/v3/owners")
async def owners():
    return {
        "results": [
            {"id": "111111", "email": "integrations-rep@example.com", "firstName": "Ivy"},
            {"id": "222222", "email": "data-rep@example.com", "firstName": "Dan"},
            {"id": "333333", "email": "billing-rep@example.com", "firstName": "Bea"},
        ]
    }


# ------------------------------------------------------------------ Slack


@app.post("/slack/api/chat.postMessage")
async def post_message(request: Request):
    payload = await request.json()
    message = {
        "channel": payload.get("channel"),
        "text": payload.get("text"),
        "blocks": payload.get("blocks"),
        "ts": f"{datetime.now(timezone.utc).timestamp():.6f}",
    }
    STATE["slack_messages"].append(message)
    _banner(
        f"SLACK -> {message['channel']}",
        payload.get("text") or json.dumps(payload.get("blocks"), indent=2),
    )
    return {"ok": True, "channel": message["channel"], "ts": message["ts"]}


# ------------------------------------------------------------- Inspection


@app.get("/mock/state")
async def state():
    """Everything captured so far -- the assertion surface for the mock run."""
    return {
        "counts": {k: len(v) for k, v in STATE.items()},
        **STATE,
    }


@app.post("/mock/reset")
async def reset():
    for value in STATE.values():
        value.clear()
    logger.info("mock state reset")
    return {"ok": True}


@app.get("/healthz")
async def healthz():
    return {"status": "ok", "service": "mock-hubspot-slack"}
