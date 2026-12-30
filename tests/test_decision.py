import pytest

from app.engine.decision import assemble_offer
from app.schemas.decision import Outcome
from app.schemas.ecib import ECIBReport
from app.audit.logger import AuditLog
from app.config import resolve_path
from app.pipeline import Pipeline
from app.scoring.registry import ScoringRegistry

OFFER = {"rounding_step": 50_000, "min_amount": 50_000}


@pytest.mark.parametrize("caps,binding,amount", [
    ((500_000, 9e6, 9e6, 3e6), "REQUESTED", 500_000), ((2e6, 730_000, 9e6, 3e6), "DBR_CAP", 700_000),
    ((2e6, 9e6, 480_000, 3e6), "R8_HEADROOM", 450_000), ((4e6, 9e6, 9e6, 3e6), "PRODUCT_CAP", 3_000_000)])
def test_offer_is_min_of_caps(caps, binding, amount):
    offer = assemble_offer(*caps, 1.0, OFFER)
    assert (offer.binding_constraint, offer.amount) == (binding, amount)


def test_band_multiplier_shrinks_and_never_raises():
    offer = assemble_offer(1_000_000, 9e6, 9e6, 3e6, 0.8, OFFER)
    assert (offer.amount, offer.binding_constraint) == (800_000, "SCORE_BAND")
    with pytest.raises(ValueError):
        assemble_offer(1_000_000, 9e6, 9e6, 3e6, 1.1, OFFER)


def test_rounding_is_reported():
    offer = assemble_offer(520_000, 9e6, 9e6, 3e6, 1.0, OFFER)
    assert (offer.amount, offer.binding_constraint) == (500_000, "ROUNDING")


@pytest.fixture
def pipeline(cfg, dead_llm):
    registry = ScoringRegistry(cfg)
    registry.load()
    audit = AuditLog(resolve_path(cfg.settings["audit"]["db_path"]))
    yield Pipeline(cfg, registry, dead_llm, audit)
    audit.close()


def test_clean_approval(pipeline, application):
    d = pipeline.run(application())
    assert (d.decision, d.approved_amount) == (Outcome.APPROVED, 500_000)
    assert d.dbr.resulting_pct <= d.dbr.cap_pct


def test_dbr_counter_offer(pipeline, application):
    d = pipeline.run(application(requested_amount=3_000_000))
    assert d.decision == Outcome.APPROVED_WITH_MODIFICATION
    assert d.binding_constraint == "DBR_CAP" and d.dbr.resulting_pct <= 40


def test_r8_breach_routes_to_secured(pipeline, application, facility):
    report = ECIBReport(facilities=[facility("credit_card", 100_000, limit=3_000_000)],
                        writeoffs=0, rescheduled=0, enquiries_6m=0)
    d = pipeline.run(application(ecib=report))
    assert d.decision == Outcome.DECLINED and "R8_HEADROOM" in d.reason_codes
    assert d.suggested_products == ["gold_loan", "lien_backed"]


def test_policy_decline_never_scores(pipeline, application, monkeypatch):
    monkeypatch.setattr(pipeline.registry, "score", lambda f: pytest.fail("scoring was called"))
    d = pipeline.run(application(employment_type="daily_wage"))
    assert d.decision == Outcome.DECLINED and d.score is None and d.shadow_scores == []


def test_missing_bureau_goes_to_review_unscored(pipeline, application):
    d = pipeline.run(application(ecib=None))
    assert d.decision == Outcome.HUMAN_REVIEW and d.score is None
    assert "ECIB_MISSING" in d.reason_codes


def test_someone_elses_report_cannot_decline(pipeline, application):
    d = pipeline.run(application(ecib=ECIBReport(cnic="00000-9999999-9", no_hit=True, writeoffs=3, rescheduled=0)))
    assert d.decision == Outcome.HUMAN_REVIEW and "ECIB_CNIC_MISMATCH" in d.reason_codes


def test_income_uses_lower_figure_and_flags(pipeline, application):
    d = pipeline.run(application(net_monthly_income=300_000))
    assert d.core_banking.verified_income == 150_000
    assert d.decision == Outcome.HUMAN_REVIEW and d.approved_amount is None


def test_failed_champion_goes_to_review(pipeline, application, monkeypatch):
    def boom(features):
        raise RuntimeError("model crashed")
    monkeypatch.setattr(pipeline.registry.champion, "score", boom)
    d = pipeline.run(application())
    assert d.decision == Outcome.HUMAN_REVIEW and "SCORING_UNAVAILABLE" in d.reason_codes


def test_audit_reconstructs_and_is_append_only(pipeline, application):
    d = pipeline.run(application())
    record = pipeline.audit.get_application(d.application_id)
    assert [e["stage"] for e in record["audit_trail"]] == [
        "data_collection", "core_banking", "verification", "feature_build", "policy_rules", "scoring", "limits", "decision",
        "credit_memo"]
    for name, digest in record["config_hashes"].items():
        assert pipeline.audit.get_config(digest) is not None, name
    with pytest.raises(Exception, match="append-only"):
        pipeline.audit._write("UPDATE decisions SET response='{}'", ())
    with pytest.raises(Exception, match="append-only"):
        pipeline.audit._write("DELETE FROM audit_events", ())
