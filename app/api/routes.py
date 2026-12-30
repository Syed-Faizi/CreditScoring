"""HTTP endpoints. Sync handlers run in FastAPI's thread pool."""
from __future__ import annotations

from typing import Any

import pandas as pd
from fastapi import APIRouter, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app import core_banking
from app.config import resolve_path
from app.core_banking import CoreBankingProfile
from app.engine.simulation import simulate_cutoff
from app.pipeline import UnknownReference
from app.schemas.application import LoanApplication
from app.schemas.decision import DecisionResponse
from app.schemas.documents import DocumentSet
from app.schemas.ecib import ECIBExtraction
from app.schemas.nadra import NadraRecord
from app.services import nadra_mock
from app.services.document_extractor import UnknownDocument

router = APIRouter()
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILES = 12
CNIC = r"^\d{5}-\d{7}-\d$"


class MockLookup(BaseModel):
    cnic: str = Field(pattern=CNIC)
    net_monthly_income: float = Field(default=100_000, gt=0)


class CutoffRequest(BaseModel):
    cutoff_pd: float = Field(ge=0, le=1)
    engine: str | None = None  # default: the champion
    lgd: float | None = Field(default=None, ge=0, le=1)
    annual_margin_pct: float | None = Field(default=None, ge=0, le=100)


@router.post("/api/v1/applications", response_model=DecisionResponse)
def submit(app: LoanApplication, request: Request) -> DecisionResponse:
    try:
        return request.app.state.pipeline.run(app)
    except UnknownReference as exc:
        raise HTTPException(404, f"unknown {exc}") from exc


@router.get("/api/v1/applications/{application_id}")
def get_application(application_id: str, request: Request) -> dict[str, Any]:
    found = request.app.state.audit.get_application(application_id)
    if found is None:
        raise HTTPException(404, "application not found")
    return found


def _checked(content: bytes, name: str | None) -> bytes:
    if len(content) > MAX_FILE_BYTES:
        raise HTTPException(413, f"{name}: larger than {MAX_FILE_BYTES // 1024 ** 2} MB")
    if not content.startswith((b"%PDF", b"\x89PNG", b"\xff\xd8\xff")):
        raise HTTPException(415, f"{name}: upload a PDF, JPG or PNG")
    return content


@router.post("/api/v1/documents/extract", response_model=DocumentSet, openapi_extra={"requestBody": {"content": {
    "multipart/form-data": {"schema": {"type": "object", "description":
        "One part per document, named as in config/documents.yaml. Repeat a name to send several files."}}}}})
async def extract_documents(request: Request) -> DocumentSet:
    """Read the applicant's documents and return the application they describe."""
    uploads: dict[str, list[tuple[str, bytes]]] = {}
    async with request.form(max_files=MAX_FILES) as form:
        for key, item in form.multi_items():
            if hasattr(item, "read") and item.filename:
                content = _checked(await item.read(MAX_FILE_BYTES + 1), item.filename)
                uploads.setdefault(key, []).append((item.filename, content))
    if not uploads:
        raise HTTPException(422, "no documents were uploaded")
    state = request.app.state
    try:
        result = await run_in_threadpool(state.documents.extract, uploads)
    except UnknownDocument as exc:
        raise HTTPException(422, str(exc)) from exc
    if result.ecib:
        state.audit.save_extraction(result.ecib.extraction_id, result.ecib)
    state.audit.save_document_set(result.document_set_id, result)
    return result


@router.post("/api/v1/ecib/extract", response_model=ECIBExtraction)
def extract(file: UploadFile, request: Request) -> ECIBExtraction:
    result = request.app.state.extractor.extract(_checked(file.file.read(MAX_FILE_BYTES + 1), file.filename))
    request.app.state.audit.save_extraction(result.extraction_id, result)
    return result


@router.post("/api/v1/simulate/cutoff")
def cutoff(body: CutoffRequest, request: Request) -> dict[str, Any]:
    state = request.app.state
    sim = state.cfg.settings["simulation"]
    if state.portfolio is None:
        path = resolve_path(sim["portfolio_path"])
        if not path.exists():
            raise HTTPException(503, "no scored portfolio: run tools/score_portfolio.py")
        state.portfolio = pd.read_parquet(path)
    engine = body.engine or state.registry.champion_name
    column = f"pd_{engine}"
    if column not in state.portfolio:
        raise HTTPException(422, f"portfolio was not scored with engine {engine!r}")
    lgd = sim["lgd"] if body.lgd is None else body.lgd
    margin = sim["annual_margin_pct"] if body.annual_margin_pct is None else body.annual_margin_pct
    return {"engine": engine, "lgd": lgd, "annual_margin_pct": margin,
            **simulate_cutoff(state.portfolio, column, body.cutoff_pd, lgd, margin)}


@router.get("/api/v1/config")
def config(request: Request) -> dict[str, Any]:
    state = request.app.state
    return {"versions": state.pipeline.versions(), "engines": state.registry.status(),
            "regulatory_verified": state.cfg.regulatory["verified"], "config": state.cfg.as_dict()}


@router.get("/health")
def health(request: Request) -> dict[str, Any]:
    state = request.app.state
    champion_ok = state.registry.champion.loaded
    llm = state.llm.health()
    status = "unhealthy" if not champion_ok else "degraded" if llm["reachable"] is False else "ok"
    return {"status": status, "engines": state.registry.status(), "llm": llm}


# Mock upstream systems, exposed so n8n can call them as separate steps.
@router.post("/api/v1/mock/nadra", response_model=NadraRecord)
def mock_nadra(body: MockLookup) -> NadraRecord:
    return nadra_mock.lookup(body.cnic)


@router.post("/api/v1/mock/core-banking", response_model=CoreBankingProfile)
def mock_core_banking(body: MockLookup) -> CoreBankingProfile:
    profile = core_banking.fetch(body.cnic, body.net_monthly_income)
    if profile is None:
        raise HTTPException(404, "no core banking record for this CNIC")
    return profile
