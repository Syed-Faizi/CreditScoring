"""FastAPI application. Run: uvicorn app.main:app"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.routes import router
from app.audit.logger import AuditLog
from app.config import ROOT, AppConfig, get_config, resolve_path
from app.logging_setup import setup_logging
from app.pipeline import Pipeline
from app.scoring.registry import ScoringRegistry
from app.services.document_extractor import DocumentExtractor
from app.services.ecib_extractor import ECIBExtractor
from app.services.llm_client import LLMClient


def create_app(cfg: AppConfig | None = None, llm: LLMClient | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        setup_logging()
        state = app.state
        state.cfg = cfg or get_config()
        state.llm = llm or LLMClient(state.cfg.settings["llm"])
        state.audit = AuditLog(resolve_path(state.cfg.settings["audit"]["db_path"]))
        state.registry = ScoringRegistry(state.cfg)
        state.registry.load()
        state.pipeline = Pipeline(state.cfg, state.registry, state.llm, state.audit)
        state.extractor = ECIBExtractor(state.llm, state.cfg.settings["ecib"]["min_confidence"],
                                        state.cfg.documents["ocr"])
        state.documents = DocumentExtractor(state.llm, state.extractor, state.cfg.documents)
        state.portfolio = None
        yield
        state.audit.close()

    app = FastAPI(title="Credit Scoring Decision Engine (POC)", version="0.1.0", lifespan=lifespan)
    app.include_router(router)
    # Sample documents for the demo, made by tools/gen_documents.py
    app.mount("/samples", StaticFiles(directory=ROOT / "data" / "samples", check_dir=False), name="samples")
    app.mount("/", StaticFiles(directory=ROOT / "ui", html=True), name="ui")
    return app


app = create_app()
