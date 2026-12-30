import json
from datetime import date

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services import document_extractor as de
from app.services.ecib_extractor import ECIBExtractor
from app.services.ocr import OCRError, OCRResult, find_tesseract, read_document
from tools.gen_documents import loan, person, write_set

TODAY = date.today()
PERSON = person(np.random.default_rng(1), 7, name="Ayesha Khan", date_of_birth="1985-06-04", job_start_date="2010-03-09",
                employment_type="permanent", net_monthly_income=180_000, designation_grade=17, requested_amount=500_000,
                requested_tenure_months=36)


@pytest.fixture(scope="session")
def files(tmp_path_factory):
    folder = tmp_path_factory.mktemp("docs")
    write_set(folder, PERSON, [loan("Habib Bank Limited", "credit_card", 200_000, 40_000, 2_000)],
              np.random.default_rng(0), wear=.5)
    return {p.stem: (p.name, p.read_bytes()) for p in folder.iterdir() if p.suffix != ".json"} | {
        "truth": json.loads((folder / "truth.json").read_text())}


def llm_reply(files, **changes):
    """A model that reads perfectly, except for `changes` {document: {field: value}}."""
    p = files["truth"]["application"]
    month = TODAY.replace(day=1).isoformat()
    docs = {
        "cnic": {"name": p["name"], "father_name": None, "cnic": p["cnic"], "date_of_birth": p["date_of_birth"], "date_of_expiry": p["cnic_expiry"]},
        "salary_slip": {"employee_name": p["name"], "cnic": p["cnic"], "employer_name": None, "grade": 17, "net_salary": 180000, "pay_month": month},
        "employment_certificate": {"employee_name": p["name"], "cnic": p["cnic"], "date_of_joining": p["job_start_date"], "grade": 17,
                                   "employment_type": "permanent", "employer_type": p["employer_type"]},
        "application_form": {"applicant_name": p["name"], "cnic": p["cnic"], "requested_amount": 500000, "tenure_months": 36,
                             "dependents": p["dependents"], "residence_status": p["residence_status"]}}
    for key, values in changes.items():
        docs[key].update(values)
    prompts = []

    def handler(request):
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "m1"}]})
        user = json.loads(request.content)["messages"][1]["content"]
        prompts.append(user)
        answer = files["truth"]["ecib"] if "<report>" in user else {k: v for k, v in docs.items() if f"JSON key: {k}\n" in user}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(answer)}}]})
    return handler, prompts


@pytest.fixture
def client(cfg, make_llm, files):
    """Factory: client whose LLM reads the documents with the given mistakes."""
    opened = []

    def make(**changes):
        cfg.settings["verification"]["require_documents"] = True
        handler, prompts = llm_reply(files, **changes)
        c = TestClient(create_app(cfg, make_llm(handler)))
        c.__enter__()
        opened.append(c)
        c.prompts = prompts
        return c
    yield make
    for c in opened:
        c.__exit__(None, None, None)


def upload(c, files, skip=()):
    r = c.post("/api/v1/documents/extract", files=[(k, v) for k, v in files.items() if k != "truth" and k not in skip])
    assert r.status_code == 200, r.text
    return r.json()


def submit(c, docs, **edits):
    body = {k: f["value"] for k, f in docs["application"].items()} | {
        "document_set_id": docs["document_set_id"], "ecib_extraction_id": docs["ecib"]["extraction_id"]} | edits
    r = c.post("/api/v1/applications", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def has_tesseract(cfg):
    try:
        return bool(find_tesseract(cfg.documents["ocr"]))
    except OCRError:
        return False


def test_documents_to_approval(client, cfg, files):
    if not has_tesseract(cfg):
        pytest.skip("Tesseract is not installed")
    c = client()
    docs = upload(c, files)
    assert docs["flags"] == [] and docs["missing_fields"] == [] and not docs["needs_review"], docs
    want = files["truth"]["application"]
    assert {k: f["value"] for k, f in docs["application"].items()} == want
    prompt = next(p for p in c.prompts if "**** CNIC ****" in p)
    assert "**** SALARY SLIP ****" in prompt and "- net_salary (number): Net pay" in prompt and "180,000" in prompt
    assert submit(c, docs)["decision"] == "APPROVED"
    # The applicant may choose a different amount, but not a different salary.
    assert submit(c, docs, requested_amount=400_000)["decision"] == "APPROVED"
    edited = submit(c, docs, net_monthly_income=250_000)
    assert edited["decision"] == "HUMAN_REVIEW" and "DOCUMENT_VALUE_CHANGED:net_monthly_income" in edited["reason_codes"]
    assert edited["core_banking"]["verified_income"] < 190_000


@pytest.fixture
def fast_ocr(monkeypatch, files):
    """Replaces Tesseract with the printed values, for tests about later steps."""
    p = files["truth"]["application"]
    text = " ".join(str(v) for v in p.values()) + " 17 180000 " + TODAY.isoformat() + " " + p["cnic"]
    monkeypatch.setattr(de, "read_document", lambda content, cfg: OCRResult(text, "tesseract", 95.0))


def test_invented_value_is_dropped(client, files, fast_ocr):
    c = client(salary_slip={"net_salary": 999999})
    docs = upload(c, files)
    assert "net_monthly_income" in docs["missing_fields"]
    typed = submit(c, docs, net_monthly_income=180_000)
    assert typed["decision"] == "HUMAN_REVIEW" and "NOT_IN_DOCUMENTS:net_monthly_income" in typed["reason_codes"]


def test_conflicting_documents_go_to_review(client, files, fast_ocr):
    c = client(salary_slip={"employee_name": "17 180000"}, employment_certificate={"grade": 36})
    docs = upload(c, files)
    assert {"DOCUMENT_CONFLICT:name", "DOCUMENT_CONFLICT:designation_grade"} <= set(docs["flags"])
    assert submit(c, docs)["decision"] == "HUMAN_REVIEW"


def test_missing_document_is_flagged(client, files, fast_ocr):
    docs = upload(client(), files, skip=("salary_slip",))
    assert "DOCUMENT_MISSING:salary_slip" in docs["flags"] and "net_monthly_income" in docs["missing_fields"]


def test_dead_llm_still_returns_ocr_text(cfg, dead_llm, files, fast_ocr):
    extractor = de.DocumentExtractor(dead_llm, ECIBExtractor(dead_llm, .85), cfg.documents)
    docs = extractor.extract({"cnic": [files["cnic"]]})
    assert "DOCUMENT_READER_UNAVAILABLE" in docs.flags and docs.documents[0].text and docs.application == {}


def test_typed_application_without_documents_goes_to_review(client, application):
    r = client().post("/api/v1/applications", json=application().model_dump(mode="json")).json()
    assert r["decision"] == "HUMAN_REVIEW" and "DOCUMENTS_NOT_PROVIDED" in r["reason_codes"]


def test_upload_errors(client):
    c = client()
    post = lambda **f: c.post("/api/v1/documents/extract", files=f).status_code  # noqa: E731
    assert post(cnic=("a.exe", b"MZ")) == 415
    assert post(passport=("a.png", b"\x89PNG")) == 422
    assert c.post("/api/v1/documents/extract", data={"x": "1"}).status_code == 422


def test_damaged_file_is_reported(cfg):
    with pytest.raises(OCRError):
        read_document(b"\x89PNG broken", cfg.documents["ocr"])


@pytest.mark.parametrize("value,text,ok", [
    (180000.0, "Net Pay Rs. 180,000", True), (180000.0, "Net Pay Rs. 130,000", False), (48, "4 years", True),
    (date(1985, 6, 4), "04.06.1985", True), (date(1985, 6, 4), "04.06.1986", False),
    ("Ayesha Khan", "Name AYESHA KHAN", True), ("Sana Khan", "Name Ayesha Khan", False),
    ("00000-0000001-1", "00000 0000001 1", True)])
def test_grounding(value, text, ok):
    assert de.is_grounded(value, text) is ok


def test_audit_keeps_document_sets_append_only(client, files, fast_ocr):
    c = client()
    docs = upload(c, files)
    audit = c.app.state.audit
    assert json.loads(audit.get_document_set(docs["document_set_id"])) == docs
    with pytest.raises(Exception, match="append-only"):
        audit._write("DELETE FROM document_sets", ())
