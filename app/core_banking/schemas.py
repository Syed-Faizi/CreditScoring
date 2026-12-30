"""Data that enters and leaves the core banking step."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.ecib import FacilityType


class NBPLoan(BaseModel):
    facility_type: FacilityType
    outstanding: float = Field(ge=0)
    limit: float = Field(ge=0)
    monthly_installment: float = Field(ge=0)


class CoreBankingProfile(BaseModel):
    has_salary_account: bool
    account_vintage_years: float = Field(ge=0)
    avg_salary_credit: float = Field(ge=0)
    salary_credits_12m: int = Field(ge=0)
    salary_variance_pct: float = Field(ge=0)
    avg_balance_6m: float = Field(ge=0)
    bounced_cheques_12m: int = Field(ge=0)
    min_balance_breaches_12m: int = Field(ge=0)
    loans: list[NBPLoan] = Field(default_factory=list)


class CoreBankingResult(BaseModel):
    outcome: Literal["PASS", "REVIEW", "DECLINE"]
    reason_codes: list[str] = Field(default_factory=list)
    verified_income: float
    income_variance_pct: float | None = None

    @property
    def passed(self) -> bool:
        return self.outcome == "PASS"
