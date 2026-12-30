"""Loan application request schema."""
from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core_banking import CoreBankingProfile
from app.schemas.ecib import ECIBReport
from app.schemas.nadra import NadraRecord


class LoanApplication(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=2, max_length=120)
    cnic: str = Field(pattern=r"^\d{5}-\d{7}-\d$")
    date_of_birth: date
    employer_type: Literal["federal", "provincial", "autonomous", "semi_govt"]
    employment_type: Literal["permanent", "contractual", "daily_wage"]
    designation_grade: int = Field(ge=1, le=22)
    job_start_date: date
    net_monthly_income: float = Field(gt=0, le=10_000_000)
    dependents: int = Field(ge=0, le=20)
    residence_status: Literal["owned", "family", "govt_provided", "rented"]
    cnic_expiry: date | None = None
    is_pep: bool = False
    customer_segment: Literal["standard", "prime_customer"] = "standard"
    product: Literal["advance_salary"] = "advance_salary"
    requested_amount: float = Field(gt=0, le=100_000_000)
    requested_tenure_months: int = Field(ge=1, le=360)

    # Set of uploaded documents these values were read from.
    document_set_id: str | None = None

    # Bureau data: the id of a stored PDF extraction, or a structured report.
    ecib_extraction_id: str | None = None
    ecib: ECIBReport | None = None

    # POC only: lets the demo and n8n pass upstream results in. A production
    # service must fetch these itself instead of trusting the caller.
    core_banking: CoreBankingProfile | None = None
    nadra: NadraRecord | None = None

    @model_validator(mode="after")
    def _check(self) -> "LoanApplication":
        if self.ecib is not None and self.ecib_extraction_id is not None:
            raise ValueError("send either ecib or ecib_extraction_id, not both")
        today = date.today()
        if self.date_of_birth >= today or self.job_start_date > today:
            raise ValueError("date_of_birth and job_start_date must be in the past")
        if self.job_start_date <= self.date_of_birth:
            raise ValueError("job_start_date must be after date_of_birth")
        return self
