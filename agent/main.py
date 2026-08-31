"""FastAPI wrapper around the triage agent.

Exposes POST /triage (the endpoint n8n calls), plus /healthz and /stats.
"""

import logging
import os
import time
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException

from . import logging_store
from .models import TicketIn, TriageOut
from .triage_agent import TriageError, triage

load_dotenv()

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)-8s %(name)s | %(message)s"
)
logger = logging.getLogger("triage.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging_store.init_db()
    logger.info("Triage agent ready. Log store: %s", logging_store.db_path())
    yield


app = FastAPI(
    title="Lab Support Triage Agent",
    version="1.0.0",
    description="Classifies inbound lab support requests and drafts a reply for human review.",
    lifespan=lifespan,
)


@app.get("/healthz")
def healthz():
    """Liveness check that also reports whether a key is configured."""
    return {
        "status": "ok",
        "model": os.getenv("OPENAI_MODEL") or "gpt-4o-mini",
        "openai_key_configured": bool(os.getenv("OPENAI_API_KEY")),
    }


@app.post("/triage", response_model=TriageOut)
def triage_endpoint(ticket: TicketIn) -> TriageOut:
    """Classify, summarize, and draft a reply for one inbound ticket.

    Returns 502 on an upstream model failure so that n8n's error workflow
    fires -- we would rather alert a human than emit a confident-looking
    default classification.
    """
    started = time.perf_counter()
    try:
        result = triage(ticket)
    except TriageError as exc:
        logger.error("Triage failed for %s: %s", ticket.customer_email, exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    latency_ms = int((time.perf_counter() - started) * 1000)
    logger.info(
        "Triaged %s -> %s / %s (confidence %.2f, %d ms)",
        ticket.customer_email,
        result.category,
        result.urgency,
        result.confidence,
        latency_ms,
    )
    logging_store.log_triage(ticket, result, latency_ms)
    return result


@app.get("/stats")
def stats():
    """Counts by category and urgency over everything processed so far."""
    return logging_store.get_stats()
