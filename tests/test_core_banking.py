"""The core banking step is a gate: only PASS lets policy and scoring run."""
import pytest

from app import core_banking
from app.core_banking import run_checks
from app.schemas.decision import Outcome
from tests.test_decision import pipeline  # noqa: F401  (fixture)

RULES = {"require_salary_account": True, "income_tolerance_pct": 15}


def test_pass_uses_the_lower_income(core):
    r = run_checks(core, 160_000, RULES)
    assert (r.outcome, r.reason_codes, r.verified_income) == ("PASS", [], 150_000)
    assert run_checks(core, 140_000, RULES).verified_income == 140_000


@pytest.mark.parametrize("declared,outcome", [(172_500, "PASS"), (172_600, "REVIEW"), (127_400, "REVIEW")])
def test_income_tolerance(core, declared, outcome):
    assert run_checks(core, declared, RULES).outcome == outcome


def test_no_salary_account_declines_only_a_confirmed_identity(core):
    core.has_salary_account = False
    assert run_checks(core, 150_000, RULES).outcome == "DECLINE"
    assert run_checks(core, 150_000, RULES, identity_confirmed=False).outcome == "REVIEW"
    assert run_checks(core, 150_000, RULES | {"require_salary_account": False}).outcome == "PASS"


def test_uncertain_records_go_to_review(core):
    assert run_checks(None, 1, RULES).reason_codes == ["CORE_BANKING_NO_RECORD"]
    assert run_checks(None, 1, RULES, available=False).reason_codes == ["CORE_BANKING_UNAVAILABLE"]
    core.avg_salary_credit = 0
    r = run_checks(core, 150_000, RULES)
    assert (r.outcome, r.reason_codes) == ("REVIEW", ["INCOME_UNVERIFIED"])


def _raise(*_):
    raise ConnectionError("down")


@pytest.mark.parametrize("case,outcome,reason", [
    ("no_account", Outcome.DECLINED, "NO_NBP_SALARY_ACCOUNT"), ("mismatch", Outcome.HUMAN_REVIEW, "INCOME_MISMATCH"),
    ("no_record", Outcome.HUMAN_REVIEW, "CORE_BANKING_NO_RECORD"), ("down", Outcome.HUMAN_REVIEW, "CORE_BANKING_UNAVAILABLE")])
def test_failure_stops_before_policy_and_scoring(pipeline, application, core, monkeypatch, case, outcome, reason):  # noqa: F811
    monkeypatch.setattr(pipeline.registry, "score", lambda f: pytest.fail("scoring was called"))
    monkeypatch.setattr("app.policy.evaluate_policy", lambda *a: pytest.fail("policy was called"))
    change = {}
    if case == "no_account":
        change["core_banking"] = core.model_copy(update={"has_salary_account": False})
    elif case == "mismatch":
        change["net_monthly_income"] = 300_000
    else:
        change["core_banking"] = None
        monkeypatch.setattr(core_banking, "fetch", _raise if case == "down" else lambda *a: None)
    d = pipeline.run(application(**change))
    assert (d.decision, d.reason_codes) == (outcome, [reason])
    assert d.score is d.policy_result is d.dbr is d.approved_amount is d.indicative_amount is None
    assert "core banking" in d.credit_memo
    trail = pipeline.audit.get_application(d.application_id)["audit_trail"]
    assert [e["stage"] for e in trail] == ["data_collection", "core_banking", "decision", "credit_memo"]


def test_unconfirmed_cnic_cannot_be_declined(pipeline, application, core):  # noqa: F811
    pipeline.cfg.settings["verification"]["require_documents"] = True  # and none were uploaded
    d = pipeline.run(application(core_banking=core.model_copy(update={"has_salary_account": False})))
    assert d.decision == Outcome.HUMAN_REVIEW
    assert d.reason_codes == ["NO_NBP_SALARY_ACCOUNT", "DOCUMENTS_NOT_PROVIDED"]
