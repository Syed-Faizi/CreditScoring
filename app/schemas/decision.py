"""Decision response and intermediate result schemas."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from app.core_banking import CoreBankingResult


class Outcome(str, Enum):
    APPROVED = "APPROVED"
    APPROVED_WITH_MODIFICATION = "APPROVED_WITH_MODIFICATION"
    DECLINED = "DECLINED"
    HUMAN_REVIEW = "HUMAN_REVIEW"


class VerificationResult(BaseModel):
    passed: bool
    # False when bureau data is missing or untrusted: scoring must not run.
    data_reliable: bool
    extraction_confidence: float | None = None
    flags: list[str] = Field(default_factory=list)


class RuleResult(BaseModel):
    id: str
    description: str
    field: str
    actual: Any
    operator: str
    expected: Any
    passed: bool
    action: str
    reason_code: str


class PolicyResult(BaseModel):
    outcome: str  # PASS | WARN | REVIEW | DECLINE
    results: list[RuleResult]

    def failed(self, action: str) -> list[RuleResult]:
        return [r for r in self.results if not r.passed and r.action == action]


class ReasonCode(BaseModel):
    code: str
    feature: str
    value: Any = None
    # Scorecard: exact points. TabPFN: approximate PD change (percentage points).
    impact: float
    unit: str


class ScoreResult(BaseModel):
    score: float
    pd: float = Field(ge=0, le=1)
    band: str
    reason_codes: list[ReasonCode]
    engine_name: str
    engine_version: str
    feature_contributions: dict[str, float]
    approximate: bool
    flags: list[str] = Field(default_factory=list)


class DBRInfo(BaseModel):
    existing_pct: float
    resulting_pct: float
    cap_pct: float
    nbp_installments: float
    other_bank_installments: float
    estimated_installments: bool = False


class R8Info(BaseModel):
    existing_clean: float
    existing_total: float
    headroom: float
    cap: float
    total_cap: float
    breach: bool


class DecisionResponse(BaseModel):
    application_id: str
    decision: Outcome
    requested_amount: float
    approved_amount: float | None = None
    # Shown to the reviewing officer only; not an offer.
    indicative_amount: float | None = None
    tenure: int
    rate: float
    installment: float | None = None
    binding_constraint: str | None = None
    constraints: dict[str, float] = Field(default_factory=dict)
    reason_codes: list[str] = Field(default_factory=list)
    suggested_products: list[str] = Field(default_factory=list)
    core_banking: CoreBankingResult
    # The rest is None when core banking did not pass, because those stages never ran.
    dbr: DBRInfo | None = None
    r8: R8Info | None = None
    score: ScoreResult | None = None
    shadow_scores: list[ScoreResult] = Field(default_factory=list)
    policy_result: PolicyResult | None = None
    verification: VerificationResult | None = None
    credit_memo: str | None = None
    credit_memo_source: str | None = None
    advisory_only: bool = True
    versions: dict[str, str]
    decided_at: datetime
