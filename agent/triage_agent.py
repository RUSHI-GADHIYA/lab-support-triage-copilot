"""The triage call itself: one OpenAI request, strictly typed in and out."""

import logging
import os
from typing import Optional

from openai import OpenAI

from .models import TicketIn, TriageLLMOut, TriageOut
from .prompts import SYSTEM_PROMPT, build_user_message

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gpt-4o-mini"

_client: Optional[OpenAI] = None


class TriageError(RuntimeError):
    """Raised when the model could not produce a usable triage result.

    Surfaced by the API as a 502 so that a failure here trips n8n's error
    workflow rather than being swallowed into a plausible-looking default.
    """


def get_client() -> OpenAI:
    """Build the OpenAI client lazily.

    Deliberately not created at import time: the mocked tests import this
    module without a key present, and a missing key should fail at call time
    with a clear message rather than at import.
    """
    global _client
    if _client is None:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise TriageError(
                "OPENAI_API_KEY is not set. Copy .env.example to .env and add your key."
            )
        _client = OpenAI(api_key=api_key)
    return _client


def reset_client() -> None:
    """Drop the cached client. Used by tests that swap the key."""
    global _client
    _client = None


def triage(ticket: TicketIn, client: Optional[OpenAI] = None) -> TriageOut:
    """Classify a ticket, summarize it, and draft a reply.

    `client` is injectable so the test suite can run the full code path
    against a stub without touching the network.
    """
    client = client or get_client()
    model = os.getenv("OPENAI_MODEL") or DEFAULT_MODEL

    try:
        completion = client.chat.completions.parse(
            model=model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": build_user_message(ticket)},
            ],
            response_format=TriageLLMOut,
            temperature=0.2,
        )
    except Exception as exc:  # network, auth, rate limit, bad model name
        raise TriageError(f"OpenAI request failed: {exc}") from exc

    message = completion.choices[0].message

    # A refusal is a successful API call with no parsed content, so it has to
    # be checked explicitly -- otherwise it reads as a silent empty result.
    if getattr(message, "refusal", None):
        raise TriageError(f"Model refused to triage this ticket: {message.refusal}")

    parsed = message.parsed
    if parsed is None:
        raise TriageError("Model returned no parsable structured output.")

    return TriageOut.from_llm(parsed)
