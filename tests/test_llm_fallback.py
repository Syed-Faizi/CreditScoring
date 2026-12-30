import io
import json

import httpx
import pytest
from reportlab.pdfgen import canvas

from app.schemas.ecib import ECIBReport
from app.services.credit_memo import template_memo, validate_memo, write_memo
from app.services.ecib_extractor import ECIBExtractor, assess, llm_schema
from app.services.llm_client import LLMUnavailable
from tests.test_decision import pipeline  # noqa: F401  (fixture)

GOOD = {"name": "A B", "cnic": "00000-0000001-1", "report_date": "2026-12-01", "no_hit": False,
        "facilities": [{"institution": "HBL", "facility_type": "personal_loan", "limit": 200000, "outstanding": 150000,
                        "monthly_installment": None, "status": "active", "dpd_12m": [0] * 12}],
        "writeoffs": 0, "rescheduled": 0, "enquiries_6m": None}
TEXT = "A B HBL 00000-0000001-1 limit 200,000 outstanding 150,000"


def pdf(text: str = TEXT) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(40, 700, text)
    c.save()
    return buf.getvalue()


def replying(*answers):
    """Fake server; records requests and repeats the last answer."""
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "m1"}]})
        calls.append(json.loads(request.content))
        text = answers[min(len(calls), len(answers)) - 1]
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})
    return handler, calls


def test_good_extraction(make_llm):
    handler, calls = replying("<think>hmm</think>```json\n" + json.dumps(GOOD) + "\n```")
    r = ECIBExtractor(make_llm(handler), 0.85).extract(pdf())
    assert not r.needs_review and r.confidence == 1.0 and r.model == "m1"
    assert calls[0]["stream"] is False


def test_retries_once_with_the_error(make_llm):
    handler, calls = replying('{"facilities": "none"}', json.dumps(GOOD))
    r = ECIBExtractor(make_llm(handler), 0.85).extract(pdf())
    assert r.attempts == 2 and not r.needs_review
    assert "invalid" in calls[1]["messages"][-1]["content"]


def test_gives_up_after_one_retry(make_llm):
    handler, calls = replying("sorry, no")
    r = ECIBExtractor(make_llm(handler), 0.85).extract(pdf())
    assert len(calls) == 2 and r.needs_review and r.report is None


@pytest.mark.parametrize("change", [{"limit": 100000}, {"dpd_12m": [0] * 11}, {"outstanding": 123456},
                                    {"institution": "National Bank House"}])
def test_bad_values_drop_confidence(change):
    data = json.loads(json.dumps(GOOD))
    data["facilities"][0].update(change)
    confidence, issues = assess(ECIBReport.model_validate(data), TEXT)
    assert confidence <= 0.5 and issues


def test_dead_llm_degrades_and_opens_circuit(cfg, dead_llm):
    r = ECIBExtractor(dead_llm, 0.85).extract(pdf())
    assert r.needs_review and "LLM unavailable" in r.issues[0]
    for _ in range(cfg.settings["llm"]["circuit_failures"]):
        with pytest.raises(LLMUnavailable):
            dead_llm.chat([])
    with pytest.raises(LLMUnavailable, match="circuit open"):
        dead_llm.chat([])


def test_unreadable_pdf(dead_llm):
    assert "unreadable" in ECIBExtractor(dead_llm, 0.85).extract(b"%PDF-garbage").issues[0]


def test_memo_validation(pipeline, application, make_llm):  # noqa: F811
    d = pipeline.run(application(requested_amount=3_000_000))
    assert d.credit_memo_source == "template"  # the fixture's LLM is dead
    assert validate_memo(template_memo(d), d) == []
    assert validate_memo("Approved for PKR 9,999,999.", d)
    assert validate_memo("Requested PKR 3,000,000.", d) == ["memo does not state the outcome"]
    assert validate_memo("Approved against 3 million.", d)
    assert validate_memo("Approved against \u20b93,000,000.", d) == ["memo uses the wrong currency"]
    assert validate_memo(f"Approved. Debt burden ratio is PKR {d.dbr.resulting_pct}.", d)[0].startswith("wrong unit")

    handler, _ = replying("Approved for PKR 1,234.")
    assert write_memo(d, make_llm(handler))[1] == "template"
    handler, _ = replying(f"Approved for PKR {d.approved_amount:,.0f} under R-8 and DBR limits.")
    assert write_memo(d, make_llm(handler))[1] == "llm"


def test_printed_installment_must_be_extracted():
    report = ECIBReport.model_validate(GOOD)
    assert assess(report, TEXT)[1] == []
    assert "installment printed" in assess(report, TEXT + " installment 9,000")[1][0]


def test_every_field_is_required_of_the_llm():
    schema = llm_schema()
    assert "monthly_installment" in schema["$defs"]["Facility"]["required"]
    assert "enquiries_6m" in schema["required"]


def test_memo_cannot_contradict_a_referral(pipeline, application):  # noqa: F811
    d = pipeline.run(application(is_pep=True))
    assert d.decision.value == "HUMAN_REVIEW" and validate_memo(d.credit_memo, d) == []
    assert validate_memo("Credit approved for PKR 500,000 after review.", d) == ["memo contradicts the outcome"]


def test_stub_memo_passes_validation(pipeline, application):  # noqa: F811
    from tools.stub_llm import answer
    from app.services.credit_memo import memo_facts
    d = pipeline.run(application())
    assert validate_memo(answer([{}, {"content": json.dumps(memo_facts(d))}]), d) == []
