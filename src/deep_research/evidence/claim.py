"""
Claim domain model.
"""

import re
from datetime import UTC, datetime
from typing import Any, List
from uuid import UUID, uuid4, uuid5

from pydantic import BaseModel, Field

# P5-04: one namespace for every claim identity in the system (domain claims,
# report claims, extracted report claims and claim-evidence mappings).
CLAIM_ID_NAMESPACE = UUID("b1f4c2a6-9d37-4e18-8c05-7a2e6f3d9b41")


def normalize_claim_text(text: Any) -> str:
    """Deterministic, display-free claim text used as the identity key."""
    if not isinstance(text, str):
        return ""
    cleaned = re.sub(r"\[[^\]]*\]", " ", text)
    cleaned = cleaned.replace("**", "").replace("__", "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip().casefold()
    return cleaned.strip(" .,;:!?\"'()[]-")


def claim_id(run_id: UUID | str, text: str, section: str = "") -> UUID:
    """Stable UUID5 claim identity: run context + section context + normalized text.

    Sentence/citation numbering is deliberately excluded, so re-numbering or
    reordering claims cannot change their identity.
    """
    return uuid5(CLAIM_ID_NAMESPACE, f"{run_id}|{section}|{normalize_claim_text(text)}")


class Claim(BaseModel):
    """
    Represents a statement or assertion that is supported by evidence.
    """

    id: UUID = Field(default_factory=uuid4, description="Unique identifier for the claim")
    text: str = Field(..., description="The claim text")
    supported_by: List[UUID] = Field(default_factory=list, description="List of evidence IDs that support this claim")
    confidence: float = Field(default=1.0, ge=0.0, le=1.0, description="Confidence score for the claim")
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        description="When the claim was made",
    )
    metadata: dict[str, Any] = Field(default_factory=dict, description="Additional metadata")
