import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.engine.simulation import simulate_cutoff
from app.main import create_app


@pytest.fixture
def client(cfg, dead_llm):
    with TestClient(create_app(cfg, dead_llm)) as c:
        yield c


def test_submit_then_fetch(client, application):
    r = client.post("/api/v1/applications", json=application().model_dump(mode="json"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["decision"] == "APPROVED" and body["advisory_only"] is True
    assert set(body["versions"]) >= {"policy", "regulatory", "champion", "context_data"}
    found = client.get(f"/api/v1/applications/{body['application_id']}").json()
    assert found["decision"] == body and len(found["audit_trail"]) == 9


def test_errors(client, application):
    assert client.get("/api/v1/applications/nope").status_code == 404
    bad = application().model_dump(mode="json") | {"cnic": "123"}
    assert client.post("/api/v1/applications", json=bad).status_code == 422
    unknown = application(ecib=None).model_dump(mode="json") | {"ecib_extraction_id": "nope"}
    assert client.post("/api/v1/applications", json=unknown).status_code == 404
    assert client.post("/api/v1/ecib/extract", files={"file": ("x.pdf", b"hello")}).status_code == 415


def test_failed_extraction_forces_review(client, application):
    from tests.test_llm_fallback import pdf
    r = client.post("/api/v1/ecib/extract", files={"file": ("x.pdf", pdf())}).json()
    assert r["needs_review"]
    body = application(ecib=None).model_dump(mode="json") | {"ecib_extraction_id": r["extraction_id"]}
    assert client.post("/api/v1/applications", json=body).json()["decision"] == "HUMAN_REVIEW"


def test_health_is_degraded_without_llm(client):
    h = client.get("/health").json()
    assert h["status"] == "degraded" and h["engines"]["scorecard"]["loaded"]


def test_config_and_mocks(client):
    assert client.get("/api/v1/config").json()["regulatory_verified"] is False
    q = {"cnic": "00000-0000001-1"}
    assert client.post("/api/v1/mock/nadra", json=q).json()["verified"]
    a, b = (client.post("/api/v1/mock/core-banking", json=q).json() for _ in range(2))
    assert a == b


def test_simulation_math():
    df = pd.DataFrame({"requested_amount": [100, 100, 100], "requested_tenure_months": [12, 12, 12],
                       "default_flag": [0, 1, 1], "pd_x": [0.0, 0.1, 0.9]})
    r = simulate_cutoff(df, "pd_x", 0.1, lgd=0.5, annual_margin_pct=10)
    assert r["approval_rate"] == pytest.approx(2 / 3) and r["bad_rate"] == 0.5
    assert r["expected_loss"] == pytest.approx(5) and r["observed_loss"] == pytest.approx(50)
    assert r["expected_margin"] == pytest.approx(5 + 4.5)
    assert simulate_cutoff(df, "pd_x", -1, 0.5, 10)["bad_rate"] is None
