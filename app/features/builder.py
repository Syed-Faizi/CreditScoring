"""Single source of truth for model features and their order."""
from __future__ import annotations

from datetime import date
from typing import Any, Mapping

import pandas as pd

from app.core_banking import CoreBankingProfile
from app.schemas.application import LoanApplication
from app.schemas.ecib import ECIBReport
from app.schemas.nadra import NadraRecord

NUMERIC_FEATURES: list[str] = [
    "age", "age_at_maturity", "job_length_years", "designation_grade",
    "net_monthly_income", "dependents", "account_vintage_years",
    "salary_credits_12m", "salary_variance_pct", "avg_balance_6m",
    "bounced_cheques_12m", "min_balance_breaches_12m", "existing_installments",
    "existing_dbr", "ecib_active_facilities", "ecib_total_outstanding",
    "ecib_clean_exposure", "ecib_max_dpd_12m", "ecib_dpd30_count",
    "ecib_dpd60_count", "ecib_dpd90_count", "ecib_writeoffs",
    "ecib_enquiries_6m", "no_hit", "requested_amount", "requested_tenure_months",
]
# Fixed codes: changing one silently changes predictions, so tests pin them.
CATEGORY_CODES: dict[str, dict[str, int]] = {
    "employer_type": {"federal": 0, "provincial": 1, "autonomous": 2, "semi_govt": 3},
    "employment_type": {"permanent": 0, "contractual": 1},
    "residence_status": {"owned": 0, "family": 1, "govt_provided": 2, "rented": 3},
}
FEATURE_ORDER: list[str] = NUMERIC_FEATURES + list(CATEGORY_CODES)
CATEGORICAL_INDICES: list[int] = [FEATURE_ORDER.index(c) for c in CATEGORY_CODES]

# Unknown (null) when the bureau has no file on the applicant.
BUREAU_FEATURES: list[str] = [f for f in FEATURE_ORDER if f.startswith("ecib_")]


def validate_features(features: Mapping[str, Any]) -> dict[str, Any]:
    """Return features in FEATURE_ORDER; raise if any is absent."""
    missing = [f for f in FEATURE_ORDER if f not in features]
    if missing:
        raise ValueError(f"missing features: {missing}")
    return {f: features[f] for f in FEATURE_ORDER}


def to_matrix(rows: pd.DataFrame | Mapping[str, Any]) -> pd.DataFrame:
    """Encode raw features to a float matrix with columns in FEATURE_ORDER."""
    df = rows if isinstance(rows, pd.DataFrame) else pd.DataFrame([validate_features(rows)])
    missing = [f for f in FEATURE_ORDER if f not in df.columns]
    if missing:
        raise ValueError(f"missing features: {missing}")
    out = df[FEATURE_ORDER].copy()
    for col, codes in CATEGORY_CODES.items():
        unknown = set(out[col].dropna().unique()) - set(codes)
        if unknown:
            raise ValueError(f"unknown {col} values: {sorted(unknown)}")
        out[col] = out[col].map(codes)
    return out.astype("float64")


def years_between(start: date, end: date) -> float:
    return round((end - start).days / 365.25, 2)


def build_facts(app: LoanApplication, core: CoreBankingProfile, nadra: NadraRecord,
                report: ECIBReport | None, income: float, installments: float,
                clean_exposure: float, today: date, default_dpd_days: int) -> dict[str, Any]:
    """Build model features plus the extra fields used by policy rules.

    No bureau file (`no_hit`): model features are null, because the history is
    unknown, while policy counts are 0, because nothing adverse is on record.
    No bureau report at all: both are null and policy sends the case to review.
    """
    age = years_between(app.date_of_birth, today)
    no_hit = report is not None and report.no_hit
    bureau: dict[str, Any] = {f: None for f in BUREAU_FEATURES}
    active_defaults = rescheduled = None
    if no_hit:
        active_defaults = rescheduled = policy_writeoffs = 0
    elif report is not None:
        open_ = [f for f in report.facilities if f.status.value != "closed"]
        grid = [d for f in report.facilities for d in f.dpd_12m]
        bureau.update(
            ecib_active_facilities=len(open_),
            ecib_total_outstanding=sum(f.outstanding for f in open_),
            ecib_clean_exposure=clean_exposure,
            ecib_max_dpd_12m=max(grid, default=0),
            ecib_dpd30_count=sum(d >= 30 for d in grid),
            ecib_dpd60_count=sum(d >= 60 for d in grid),
            ecib_dpd90_count=sum(d >= 90 for d in grid),
            ecib_writeoffs=report.writeoffs,
            ecib_enquiries_6m=report.enquiries_6m)
        active_defaults = sum(
            f.status.value == "default" or (bool(f.dpd_12m) and f.dpd_12m[-1] >= default_dpd_days)
            for f in open_)
        rescheduled, policy_writeoffs = report.rescheduled, report.writeoffs
    else:
        policy_writeoffs = None

    # The earlier of NADRA's record and the date printed on the card.
    expiry = min((d for d in (nadra.cnic_expiry, app.cnic_expiry) if d), default=None)
    return {
        **bureau,
        "age": age,
        "age_at_maturity": round(age + app.requested_tenure_months / 12, 2),
        "job_length_years": years_between(app.job_start_date, today),
        "employer_type": app.employer_type,
        "employment_type": app.employment_type,
        "designation_grade": app.designation_grade,
        "net_monthly_income": income,
        "dependents": app.dependents,
        "residence_status": app.residence_status,
        "account_vintage_years": core.account_vintage_years,
        "salary_credits_12m": core.salary_credits_12m,
        "salary_variance_pct": core.salary_variance_pct,
        "avg_balance_6m": core.avg_balance_6m,
        "bounced_cheques_12m": core.bounced_cheques_12m,
        "min_balance_breaches_12m": core.min_balance_breaches_12m,
        "existing_installments": round(installments, 2),
        "existing_dbr": round(100 * installments / income, 2),
        "no_hit": int(no_hit),
        "requested_amount": app.requested_amount,
        "requested_tenure_months": app.requested_tenure_months,
        # Policy-only fields
        "is_pep": app.is_pep or nadra.pep_hit,
        "nadra_verified": nadra.verified and (expiry is None or expiry >= today),
        "cnic_valid_months": None if expiry is None else int((expiry - today).days / 30.4375),
        "ecib_active_defaults": active_defaults,
        "ecib_rescheduled": rescheduled,
        "ecib_policy_writeoffs": policy_writeoffs,
    }
