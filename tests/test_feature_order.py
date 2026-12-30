import pandas as pd
import pytest

from app.features.builder import CATEGORY_CODES, FEATURE_ORDER, to_matrix

EXPECTED = [
    "age", "age_at_maturity", "job_length_years", "designation_grade", "net_monthly_income", "dependents",
    "account_vintage_years", "salary_credits_12m", "salary_variance_pct", "avg_balance_6m",
    "bounced_cheques_12m", "min_balance_breaches_12m", "existing_installments", "existing_dbr",
    "ecib_active_facilities", "ecib_total_outstanding", "ecib_clean_exposure", "ecib_max_dpd_12m",
    "ecib_dpd30_count", "ecib_dpd60_count", "ecib_dpd90_count", "ecib_writeoffs", "ecib_enquiries_6m",
    "no_hit", "requested_amount", "requested_tenure_months", "employer_type", "employment_type",
    "residence_status"]


def row():
    return {f: 1 for f in FEATURE_ORDER} | {c: next(iter(v)) for c, v in CATEGORY_CODES.items()}


def test_order_and_length_are_pinned():
    # Changing this list invalidates existing context data. Do it on purpose.
    assert FEATURE_ORDER == EXPECTED
    assert len(FEATURE_ORDER) == len(set(FEATURE_ORDER)) == 29


def test_category_codes_are_pinned():
    assert CATEGORY_CODES["employment_type"] == {"permanent": 0, "contractual": 1}
    assert list(CATEGORY_CODES["employer_type"].values()) == [0, 1, 2, 3]


def test_input_order_does_not_matter():
    shuffled = dict(reversed(row().items()))
    assert list(to_matrix(shuffled).columns) == FEATURE_ORDER
    pd.testing.assert_frame_equal(to_matrix(shuffled), to_matrix(row()))


def test_missing_and_unknown_are_rejected():
    r = row()
    del r["age"]
    with pytest.raises(ValueError, match="age"):
        to_matrix(r)
    with pytest.raises(ValueError, match="employer_type"):
        to_matrix(row() | {"employer_type": "martian"})
