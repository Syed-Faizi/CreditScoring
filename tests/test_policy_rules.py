import pytest

from app.policy import evaluate_policy

GOOD = {"age_at_maturity": 45, "job_length_years": 10,
        "employment_type": "permanent", "ecib_active_defaults": 0, "ecib_policy_writeoffs": 0,
        "ecib_rescheduled": 0, "is_pep": False, "cnic_valid_months": 90, "nadra_verified": True,
        "requested_tenure_months": 36}
BREACHES = {
    "PR01": ("age_at_maturity", 59.6, "DECLINE"), "PR02": ("job_length_years", 0.9, "DECLINE"),
    "PR04": ("employment_type", "daily_wage", "DECLINE"),
    "PR05": ("employment_type", "contractual", "WARN"), "PR06": ("ecib_active_defaults", 1, "DECLINE"),
    "PR07": ("ecib_policy_writeoffs", 1, "DECLINE"), "PR08": ("ecib_rescheduled", 1, "REVIEW"),
    "PR09": ("is_pep", True, "REVIEW"), "PR10": ("cnic_valid_months", 35, "REVIEW"),
    "PR11": ("nadra_verified", False, "DECLINE"), "PR12": ("requested_tenure_months", 49, "DECLINE")}


def run(cfg, **changes):
    return evaluate_policy({**GOOD, **changes}, cfg.policy_rules, cfg.regulatory)


def test_every_configured_rule_has_a_breach_case(cfg):
    assert {r["id"] for r in cfg.policy_rules["rules"]} == set(BREACHES)


def test_clean_applicant_passes(cfg):
    assert run(cfg).outcome == "PASS"


@pytest.mark.parametrize("rule_id", BREACHES)
def test_each_rule_fires_alone(cfg, rule_id):
    field, value, action = BREACHES[rule_id]
    result = run(cfg, **{field: value})
    assert [r.id for r in result.results if not r.passed] == [rule_id]
    assert result.outcome == action


def test_limits_are_inclusive(cfg):
    assert run(cfg, age_at_maturity=59.5, job_length_years=1, cnic_valid_months=36).outcome == "PASS"


def test_no_short_circuit(cfg):
    result = run(cfg, age_at_maturity=70, is_pep=True, ecib_policy_writeoffs=2)
    assert len(result.results) == len(cfg.policy_rules["rules"])
    assert {r.id for r in result.results if not r.passed} == {"PR01", "PR07", "PR09"}


def test_missing_value_goes_to_review_not_pass(cfg):
    result = run(cfg, ecib_rescheduled=None, ecib_active_defaults=None)
    assert result.outcome == "REVIEW"
    assert "MISSING_ECIB_RESCHEDULED" in [r.reason_code for r in result.failed("REVIEW")]


def test_default_days_come_from_config(application, core, facility):
    from datetime import date

    from app.features.builder import build_facts
    from app.schemas.ecib import ECIBReport
    app = application(ecib=ECIBReport(facilities=[facility(dpd_12m=[0] * 11 + [70])]))
    count = lambda days: build_facts(app, core, app.nadra, app.ecib, 1, 0, 0, date.today(), days)  # noqa: E731
    assert (count(90)["ecib_active_defaults"], count(60)["ecib_active_defaults"]) == (0, 1)
