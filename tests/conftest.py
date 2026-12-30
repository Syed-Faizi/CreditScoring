"""Shared fixtures. Tests use the scorecard champion so they stay fast."""
from __future__ import annotations

import copy
from datetime import date, timedelta
from typing import Any, Callable

import httpx
import pytest

from app.config import AppConfig, load_config
from app.schemas.application import LoanApplication
from app.core_banking import CoreBankingProfile
from app.schemas.ecib import ECIBReport, Facility
from app.schemas.nadra import NadraRecord
from app.services.llm_client import LLMClient


def years_ago(years: float) -> date:
    return date.today() - timedelta(days=round(years * 365.25))


@pytest.fixture
def cfg(tmp_path) -> AppConfig:
    c = copy.deepcopy(load_config())
    c.settings["scoring"].update(champion="scorecard", shadows=[])
    c.settings["audit"]["db_path"] = str(tmp_path / "audit.db")
    c.settings["llm"].update(
        provider="test", model=None, backoff_seconds=0, base_url="http://llm.test/v1", api_key_env=None,
        health_path="models", json_schema=True)
    c.settings["verification"]["require_documents"] = False
    return c


@pytest.fixture
def make_llm(cfg) -> Callable[..., LLMClient]:
    def make(handler: Callable[[httpx.Request], httpx.Response]) -> LLMClient:
        return LLMClient(cfg.settings["llm"], transport=httpx.MockTransport(handler))
    return make


@pytest.fixture
def dead_llm(make_llm) -> LLMClient:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")
    return make_llm(refuse)


@pytest.fixture
def facility() -> Callable[..., Facility]:
    def make(kind: str = "personal_loan", outstanding: float = 100_000, **kw: Any) -> Facility:
        return Facility(**{"institution": "Habib Bank Limited", "facility_type": kind,
                           "limit": outstanding * 2, "outstanding": outstanding, "monthly_installment": 5_000,
                           "status": "active", "dpd_12m": [0] * 12, **kw})
    return make


@pytest.fixture
def core() -> CoreBankingProfile:
    return CoreBankingProfile(
        has_salary_account=True, account_vintage_years=9, avg_salary_credit=150_000, salary_credits_12m=12,
        salary_variance_pct=2, avg_balance_6m=90_000, bounced_cheques_12m=0, min_balance_breaches_12m=0)


@pytest.fixture
def application(core) -> Callable[..., LoanApplication]:
    def make(**kw: Any) -> LoanApplication:
        return LoanApplication(**{
            "name": "Test Applicant", "cnic": "00000-0000001-1", "date_of_birth": years_ago(40),
            "employer_type": "federal", "employment_type": "permanent", "designation_grade": 17,
            "job_start_date": years_ago(12), "net_monthly_income": 150_000, "dependents": 2,
            "residence_status": "owned", "requested_amount": 500_000, "requested_tenure_months": 36,
            "core_banking": core, "nadra": NadraRecord(verified=True, cnic_expiry=years_ago(-8)),
            "ecib": ECIBReport(name="Test Applicant", cnic="00000-0000001-1", report_date=date.today(),
                               facilities=[], writeoffs=0, rescheduled=0, enquiries_6m=0), **kw})
    return make
