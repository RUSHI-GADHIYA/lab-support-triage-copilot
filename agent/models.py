"""Pydantic schemas for the triage agent.

The two public contracts are defined in the build spec, section 6:
`TicketIn` is what arrives from the n8n intake webhook, `TriageOut` is what
`POST /triage` returns.

`TriageLLMOut` exists as a deliberate third model. OpenAI's strict structured
outputs reject several JSON Schema keywords -- notably `minimum`/`maximum` --
so the model we hand to the API must carry no numeric bounds. We bound
`confidence` ourselves when converting to the public `TriageOut`.
"""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, EmailStr, Field, field_validator

Category = Literal[
    "instrument_integration",
    "data_pipeline",
    "workflow_config",
    "billing",
    "other",
]

Urgency = Literal["low", "medium", "high", "critical"]


class TicketIn(BaseModel):
    """An inbound support request, as posted to the n8n intake webhook."""

    customer_name: str = Field(..., min_length=1)
    customer_email: EmailStr
    company: Optional[str] = None
    instrument_type: Optional[str] = None
    message: str = Field(..., min_length=1)
    submitted_at: Optional[datetime] = None

    @field_validator("message", "customer_name")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("must not be blank or whitespace-only")
        return v.strip()


class TriageLLMOut(BaseModel):
    """Exactly what we ask the model to produce.

    Kept free of unsupported schema keywords so it can be passed straight to
    OpenAI structured outputs. Field descriptions are supported and are used
    by the model, so they carry real instruction weight.
    """

    category: Category = Field(
        ..., description="The single best-fitting support category."
    )
    urgency: Urgency = Field(
        ..., description="How fast a human must respond, judged on customer impact."
    )
    summary: str = Field(
        ...,
        description="One sentence, for internal eyes only. State the problem and its impact.",
    )
    drafted_reply: str = Field(
        ...,
        description=(
            "A customer-facing draft reply. No promised fix times, no invented "
            "root causes, no claims about what engineering will do."
        ),
    )
    confidence: float = Field(
        ...,
        description="Confidence in the category assignment, from 0.0 to 1.0.",
    )


class TriageOut(BaseModel):
    """The validated triage result returned by `POST /triage`."""

    category: Category
    urgency: Urgency
    summary: str
    drafted_reply: str
    confidence: float = Field(..., ge=0.0, le=1.0)

    @classmethod
    def from_llm(cls, raw: TriageLLMOut) -> "TriageOut":
        """Clamp the unbounded model output into the bounded public contract."""
        return cls(
            category=raw.category,
            urgency=raw.urgency,
            summary=raw.summary.strip(),
            drafted_reply=raw.drafted_reply.strip(),
            confidence=min(1.0, max(0.0, raw.confidence)),
        )
