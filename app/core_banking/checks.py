"""Checks on the core banking record. Deterministic; values come from rules.yaml.

Only a clear answer from the bank's own record may decline. Anything uncertain
(no record, system down, salary that does not match) goes to human review.
"""
from __future__ import annotations

from typing import Any

from app.core_banking.schemas import CoreBankingProfile, CoreBankingResult


def run_checks(profile: CoreBankingProfile | None, declared_income: float, rules: dict[str, Any],
               identity_confirmed: bool = True, available: bool = True) -> CoreBankingResult:
    """Return PASS, REVIEW or DECLINE. Only PASS lets the application continue.

    `identity_confirmed` is False when the CNIC itself is in doubt. The record may
    then be someone else's, so it cannot decline the applicant.
    """
    if profile is None:
        reason = "CORE_BANKING_NO_RECORD" if available else "CORE_BANKING_UNAVAILABLE"
        return CoreBankingResult(outcome="REVIEW", reason_codes=[reason], verified_income=declared_income)

    if rules["require_salary_account"] and not profile.has_salary_account:
        return CoreBankingResult(outcome="DECLINE" if identity_confirmed else "REVIEW",
                                 reason_codes=["NO_NBP_SALARY_ACCOUNT"], verified_income=declared_income)

    credited = profile.avg_salary_credit
    if credited <= 0:
        return CoreBankingResult(outcome="REVIEW", reason_codes=["INCOME_UNVERIFIED"],
                                 verified_income=declared_income)
    # Use the lower of declared and credited; a large gap needs a person.
    variance = 100 * (declared_income - credited) / credited
    mismatch = abs(variance) > rules["income_tolerance_pct"]
    return CoreBankingResult(
        outcome="REVIEW" if mismatch else "PASS", reason_codes=["INCOME_MISMATCH"] if mismatch else [],
        verified_income=min(declared_income, credited), income_variance_pct=round(variance, 2))
