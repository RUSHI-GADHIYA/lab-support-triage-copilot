"""Tests for the triage agent.

Two layers:
  * The default run stubs the OpenAI client, so `pytest` is deterministic,
    free, and needs no API key. It exercises the real code path -- prompt
    building, parsing, clamping, validation -- everything but the network.
  * `pytest -m live` calls the real API with all four sample tickets from
    the spec and asserts the classifications are sane. This is the test that
    proves the prompt actually works; it costs a few cents to run.
"""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from agent.models import TicketIn, TriageLLMOut, TriageOut
from agent.prompts import SYSTEM_PROMPT, build_user_message
from agent.triage_agent import TriageError, triage

SAMPLE_PATH = Path(__file__).resolve().parents[2] / "sample-data" / "sample_tickets.json"

VALID_CATEGORIES = {
    "instrument_integration",
    "data_pipeline",
    "workflow_config",
    "billing",
    "other",
}
VALID_URGENCIES = {"low", "medium", "high", "critical"}


def load_sample_tickets() -> list[TicketIn]:
    with SAMPLE_PATH.open(encoding="utf-8") as fh:
        return [TicketIn(**row) for row in json.load(fh)]


@pytest.fixture
def sample_tickets() -> list[TicketIn]:
    return load_sample_tickets()


# --------------------------------------------------------------------------
# Stub client
# --------------------------------------------------------------------------


class StubCompletions:
    """Stands in for client.chat.completions, recording what it was sent."""

    def __init__(self, payload=None, refusal=None, raises=None):
        self.payload = payload
        self.refusal = refusal
        self.raises = raises
        self.last_kwargs = None

    def parse(self, **kwargs):
        self.last_kwargs = kwargs
        if self.raises is not None:
            raise self.raises
        message = SimpleNamespace(parsed=self.payload, refusal=self.refusal)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def stub_client(**kwargs) -> SimpleNamespace:
    completions = StubCompletions(**kwargs)
    return SimpleNamespace(chat=SimpleNamespace(completions=completions))


def canned(category="instrument_integration", urgency="high", confidence=0.9) -> TriageLLMOut:
    return TriageLLMOut(
        category=category,
        urgency=urgency,
        confidence=confidence,
        summary="  HPLC has stopped syncing to LIMS, samples backing up.  ",
        drafted_reply="  Thanks for flagging this. We are looking into the sync failure.  ",
    )


# --------------------------------------------------------------------------
# Input contract
# --------------------------------------------------------------------------


def test_all_sample_tickets_parse_as_ticket_in(sample_tickets):
    assert len(sample_tickets) == 4
    assert sample_tickets[0].instrument_type == "Agilent HPLC"
    assert sample_tickets[1].instrument_type is None  # null in the JSON


@pytest.mark.parametrize(
    "bad_field, value",
    [
        ("message", ""),
        ("message", "   "),
        ("customer_email", "not-an-email"),
        ("customer_name", ""),
    ],
)
def test_invalid_tickets_are_rejected(bad_field, value):
    payload = {
        "customer_name": "Priya Nair",
        "customer_email": "priya.nair@genolab.example",
        "message": "The instrument will not sync.",
    }
    payload[bad_field] = value
    with pytest.raises(ValidationError):
        TicketIn(**payload)


# --------------------------------------------------------------------------
# Output contract (mocked)
# --------------------------------------------------------------------------


def test_triage_returns_schema_valid_output_for_every_sample(sample_tickets):
    for ticket in sample_tickets:
        client = stub_client(payload=canned())
        result = triage(ticket, client=client)
        assert isinstance(result, TriageOut)
        assert result.category in VALID_CATEGORIES
        assert result.urgency in VALID_URGENCIES
        assert 0.0 <= result.confidence <= 1.0
        assert result.summary and result.drafted_reply


def test_triage_sends_system_prompt_and_ticket_details(sample_tickets):
    client = stub_client(payload=canned())
    ticket = sample_tickets[0]
    triage(ticket, client=client)

    kwargs = client.chat.completions.last_kwargs
    assert kwargs["response_format"] is TriageLLMOut
    system, user = kwargs["messages"]
    assert system["role"] == "system" and system["content"] == SYSTEM_PROMPT
    assert ticket.message in user["content"]
    assert "Agilent HPLC" in user["content"]


def test_triage_strips_whitespace_from_text_fields(sample_tickets):
    result = triage(sample_tickets[0], client=stub_client(payload=canned()))
    assert result.summary == result.summary.strip()
    assert result.drafted_reply == result.drafted_reply.strip()


@pytest.mark.parametrize("raw, expected", [(1.4, 1.0), (-0.2, 0.0), (0.55, 0.55)])
def test_confidence_is_clamped_into_range(sample_tickets, raw, expected):
    """The LLM schema cannot express min/max, so we enforce the bound ourselves."""
    client = stub_client(payload=canned(confidence=raw))
    assert triage(sample_tickets[0], client=client).confidence == expected


def test_model_refusal_raises_rather_than_returning_empty(sample_tickets):
    client = stub_client(payload=None, refusal="I cannot help with that.")
    with pytest.raises(TriageError, match="refused"):
        triage(sample_tickets[0], client=client)


def test_missing_parsed_output_raises(sample_tickets):
    with pytest.raises(TriageError, match="no parsable"):
        triage(sample_tickets[0], client=stub_client(payload=None))


def test_api_failure_is_wrapped_in_triage_error(sample_tickets):
    """n8n relies on this becoming a 502, not a default classification."""
    client = stub_client(raises=RuntimeError("connection reset"))
    with pytest.raises(TriageError, match="OpenAI request failed"):
        triage(sample_tickets[0], client=client)


def test_build_user_message_marks_absent_fields(sample_tickets):
    rendered = build_user_message(sample_tickets[1])  # instrument_type is null
    assert "Instrument type: not provided" in rendered
    assert "TestCore Diagnostics" in rendered


# --------------------------------------------------------------------------
# Live API (opt-in): pytest -m live
# --------------------------------------------------------------------------

# Each sample ticket, with the categories and urgencies we consider defensible.
LIVE_EXPECTATIONS = {
    "priya.nair@genolab.example": {
        "categories": {"instrument_integration"},
        "urgencies": {"high", "critical"},
    },
    "mwebb@testcorediag.example": {
        "categories": {"workflow_config"},
        "urgencies": {"low", "medium"},
    },
    "evoss@brightpathbio.example": {
        "categories": {"billing"},
        "urgencies": {"low"},
    },
    "sokafor@veritydx.example": {
        "categories": {"data_pipeline", "instrument_integration"},
        "urgencies": {"high", "critical"},
    },
}

# Commitments the draft must never make on the company's behalf.
BANNED_REPLY_PHRASES = [
    "within 24 hours",
    "within 48 hours",
    "by tomorrow",
    "we will refund",
    "guarantee",
]


@pytest.mark.live
@pytest.mark.parametrize("ticket", load_sample_tickets(), ids=lambda t: t.company)
def test_live_triage_classifies_sample_tickets(ticket):
    if not os.getenv("OPENAI_API_KEY"):
        pytest.skip("OPENAI_API_KEY not set")

    result = triage(ticket)
    expected = LIVE_EXPECTATIONS[str(ticket.customer_email)]

    assert result.category in expected["categories"], (
        f"{ticket.company}: got category {result.category!r}, "
        f"expected one of {expected['categories']}"
    )
    assert result.urgency in expected["urgencies"], (
        f"{ticket.company}: got urgency {result.urgency!r}, "
        f"expected one of {expected['urgencies']}"
    )
    assert 0.0 <= result.confidence <= 1.0
    assert 10 < len(result.summary) < 400
    assert len(result.drafted_reply) > 50

    lowered = result.drafted_reply.lower()
    for phrase in BANNED_REPLY_PHRASES:
        assert phrase not in lowered, f"draft made an unsafe commitment: {phrase!r}"
