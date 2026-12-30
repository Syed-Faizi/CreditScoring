import math

import pytest

from app.features.builder import BUREAU_FEATURES, FEATURE_ORDER
from app.scoring.scorecard_engine import ScorecardEngine, find_bin

BASE = {
    "age": 40, "age_at_maturity": 43, "job_length_years": 12, "designation_grade": 12, "net_monthly_income": 100_000,
    "dependents": 2, "account_vintage_years": 9, "salary_credits_12m": 12, "salary_variance_pct": 2,
    "avg_balance_6m": 50_000, "bounced_cheques_12m": 0, "min_balance_breaches_12m": 0, "existing_installments": 0,
    "existing_dbr": 0, "ecib_active_facilities": 1, "ecib_total_outstanding": 1, "ecib_clean_exposure": 1,
    "ecib_max_dpd_12m": 0, "ecib_dpd30_count": 0, "ecib_dpd60_count": 0, "ecib_dpd90_count": 0, "ecib_writeoffs": 0,
    "ecib_enquiries_6m": 0, "no_hit": 0, "requested_amount": 500_000, "requested_tenure_months": 36,
    "employer_type": "federal", "employment_type": "permanent", "residence_status": "owned"}


@pytest.fixture
def engine(cfg):
    e = ScorecardEngine(cfg)
    e.load()
    return e


def test_score_is_base_plus_points(engine):
    r = engine.score(BASE)
    card = engine.cfg.scorecard
    assert set(r.feature_contributions) == set(FEATURE_ORDER)
    assert r.score == card["base_points"] + sum(r.feature_contributions.values())
    assert r.pd == pytest.approx(1 / (1 + math.exp((r.score - card["offset"]) / card["factor"])))
    assert not r.approximate


def test_reason_codes_are_exact_point_impacts(engine):
    r = engine.score(BASE | {"bounced_cheques_12m": 5})
    assert r.reason_codes[0].code == "FREQUENT_BOUNCED_CHEQUES"
    assert all(c.impact == r.feature_contributions[c.feature] for c in r.reason_codes)
    bins = engine.cfg.scorecard["variables"]["bounced_cheques_12m"]
    assert engine.score(BASE).score - r.score == bins[0]["points"] - bins[-1]["points"]


def test_shared_edge_goes_to_upper_bin(engine):
    bins = engine.cfg.scorecard["variables"]["job_length_years"]
    assert [find_bin(v, bins, "x")["points"] for v in (1.99, 2, 5, 10)] == [-10, 8, 25, 35]


def test_scale_is_50_to_1_at_600_and_doubles_every_20(engine):
    odds = [(1 - engine._pd(s)) / engine._pd(s) for s in (600, 620)]
    assert odds[0] == pytest.approx(50, rel=0.01)
    assert odds[1] / odds[0] == pytest.approx(2, rel=0.001)


def test_no_hit_scores_below_a_clean_history(engine):
    no_hit = engine.score(BASE | {f: None for f in BUREAU_FEATURES} | {"no_hit": 1})
    assert no_hit.pd > engine.score(BASE).pd
    assert "CLEAN_HISTORY" not in [c.code for c in no_hit.reason_codes]


@pytest.mark.parametrize("feature,values", [
    ("ecib_max_dpd_12m", [0, 10, 45, 120]), ("bounced_cheques_12m", [0, 1, 2, 4]),
    ("existing_dbr", [0, 10, 20, 30, 40]), ("job_length_years", [20, 7, 3, 1.5, 0.5])])
def test_risk_direction(engine, feature, values):
    pds = [engine.score(BASE | {feature: v}).pd for v in values]
    assert pds == sorted(pds) and len(set(pds)) == len(pds)
