"""eCIB (credit bureau) report schemas."""
from __future__ import annotations

from datetime import date
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class FacilityType(str, Enum):
    PERSONAL_LOAN = "personal_loan"
    CREDIT_CARD = "credit_card"
    AUTO_FINANCE = "auto_finance"
    MORTGAGE = "mortgage"
    GOLD_LOAN = "gold_loan"
    LIEN_BACKED = "lien_backed"


class FacilityStatus(str, Enum):
    ACTIVE = "active"
    CLOSED = "closed"
    DEFAULT = "default"


class Facility(BaseModel):
    model_config = ConfigDict(extra="forbid")
    institution: str = Field(min_length=1)
    facility_type: FacilityType
    limit: float = Field(ge=0)
    outstanding: float = Field(ge=0)
    monthly_installment: float | None = Field(default=None, ge=0)
    status: FacilityStatus
    # Days past due per month, oldest first. Length is checked by the
    # confidence score, so a short grid routes to review instead of crashing.
    dpd_12m: list[int] = Field(default_factory=list)


class ECIBReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = None
    cnic: str | None = None
    report_date: date | None = None
    no_hit: bool = False
    facilities: list[Facility] = Field(default_factory=list)
    writeoffs: int | None = Field(default=None, ge=0)
    rescheduled: int | None = Field(default=None, ge=0)
    enquiries_6m: int | None = Field(default=None, ge=0)


class ECIBExtraction(BaseModel):
    extraction_id: str
    report: ECIBReport | None
    confidence: float = Field(ge=0, le=1)
    needs_review: bool
    issues: list[str] = Field(default_factory=list)
    raw_text: str = ""
    ocr_method: str | None = None
    ocr_confidence: float | None = None
    model: str | None = None
    attempts: int = 0
