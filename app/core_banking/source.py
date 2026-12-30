"""Where the customer record comes from. This is a mock, deterministic per CNIC.

Replace the body of `fetch` with the real lookup:
  - return None when the bank has no record of the CNIC
  - raise any exception when the system cannot be reached; the case goes to review
  - `declared_income` exists only so the mock can invent plausible credits; a real
    lookup must ignore it
"""
from __future__ import annotations

import hashlib

import numpy as np

from app.core_banking.schemas import CoreBankingProfile

SOURCE = "mock"  # shown in the audit log


def fetch(cnic: str, declared_income: float = 100_000) -> CoreBankingProfile | None:
    rng = np.random.default_rng(int(hashlib.sha256(cnic.encode()).hexdigest()[:8], 16))
    return CoreBankingProfile(
        has_salary_account=True, account_vintage_years=round(float(rng.uniform(2, 14)), 1),
        avg_salary_credit=round(declared_income * float(rng.uniform(.97, 1.03)), 0),
        salary_credits_12m=12, salary_variance_pct=round(float(rng.uniform(.5, 6)), 1),
        avg_balance_6m=round(declared_income * float(rng.uniform(.2, .8)), -2),
        bounced_cheques_12m=int(rng.random() < .15), min_balance_breaches_12m=int(rng.integers(0, 2)))
