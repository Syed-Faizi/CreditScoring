"""Runs one application through every stage and audits each one."""
from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timezone
from typing import Any

from app import core_banking, policy
from app.audit.logger import AuditLog, Trail
from app.config import NAMES, AppConfig
from app.core_banking import CoreBankingProfile, CoreBankingResult
from app.engine.decision import (
    Verdict, assemble_offer, band_for, decide, policy_blocks_scoring, stopped_at_core_banking,
)
from app.engine.verification import verify
from app.features.builder import FEATURE_ORDER, build_facts
from app.logging_setup import correlation_id
from app.schemas.application import LoanApplication
from app.schemas.decision import DecisionResponse
from app.schemas.documents import DocumentSet
from app.schemas.ecib import ECIBExtraction
from app.scoring.registry import ScoringRegistry
from app.services import nadra_mock
from app.services.credit_memo import memo_facts, write_memo
from app.services.document_extractor import review_flags
from app.services.llm_client import LLMClient

log = logging.getLogger(__name__)
# No document backs up the CNIC, so a core banking record may be someone else's.
UNREAD_DOCUMENTS = ("DOCUMENTS_NOT_PROVIDED", "DOCUMENT_READER_UNAVAILABLE")


class UnknownReference(LookupError):
    pass


class Pipeline:
    def __init__(self, cfg: AppConfig, registry: ScoringRegistry, llm: LLMClient, audit: AuditLog) -> None:
        self.cfg, self.registry, self.llm, self.audit = cfg, registry, llm, audit
        self.hashes = {n: cfg.fingerprint(n) for n in NAMES}
        for n in NAMES:
            audit.snapshot_config(n, self.hashes[n], getattr(cfg, n))

    def versions(self) -> dict[str, str]:
        champion = self.registry.champion
        tab = self.registry.engines.get("tabpfn")
        return {"core_banking": self.cfg.version("core_banking"),
                "policy": self.cfg.version("policy_rules"), "regulatory": self.cfg.version("regulatory"),
                "score_bands": self.cfg.version("score_bands"), "settings": self.cfg.version("settings"),
                "champion": getattr(champion, "version", f"{champion.name} (not loaded)"),
                "context_data": getattr(tab, "context_version", "n/a")}

    def run(self, app: LoanApplication) -> DecisionResponse:
        extraction: ECIBExtraction | None = None
        if app.ecib_extraction_id:
            stored = self.audit.get_extraction(app.ecib_extraction_id)
            if stored is None:
                raise UnknownReference(f"ecib_extraction_id {app.ecib_extraction_id}")
            extraction = ECIBExtraction.model_validate_json(stored)
        documents: DocumentSet | None = None
        if app.document_set_id:
            stored = self.audit.get_document_set(app.document_set_id)
            if stored is None:
                raise UnknownReference(f"document_set_id {app.document_set_id}")
            documents = DocumentSet.model_validate_json(stored)
        application_id = str(uuid.uuid4())
        token = correlation_id.set(application_id)
        try:
            result = self._run(application_id, app, extraction, documents)
            log.info("decision made", extra={"extra_fields": {
                "decision": result.decision.value, "reason_codes": result.reason_codes}})
            return result
        finally:
            correlation_id.reset(token)

    def _run(self, application_id: str, app: LoanApplication,
             extraction: ECIBExtraction | None, documents: DocumentSet | None) -> DecisionResponse:
        cfg, reg, today = self.cfg, self.cfg.regulatory, date.today()
        product = reg["products"][app.product]
        trail = self.audit.trail(application_id)
        requested, tenure, rate = app.requested_amount, app.requested_tenure_months, product["rate_pct"]

        with trail.stage("data_collection", {"application": app, "as_of": today}) as out:
            nadra = app.nadra or nadra_mock.lookup(app.cnic)
            report = extraction.report if extraction else app.ecib
            confidence = extraction.confidence if extraction else None
            document_flags = self._document_flags(app, documents)
            out.update(nadra=nadra, ecib=report, document_flags=document_flags, extraction_confidence=confidence,
                       sources={"nadra": "request" if app.nadra else "mock",
                                "application": "documents" if documents else "typed",
                                "ecib": "pdf_extraction" if extraction else "request" if app.ecib else "missing"})

        with trail.stage("core_banking", {"cnic": app.cnic, "declared_income": app.net_monthly_income,
                                          "rules": cfg.core_banking}) as out:
            core, source = self._core_banking_record(app, documents)
            checked = core_banking.run_checks(
                core, app.net_monthly_income, cfg.core_banking,
                identity_confirmed=not any(f.endswith(":cnic") or f in UNREAD_DOCUMENTS for f in document_flags),
                available=source != "unavailable")
            out.update(record=core, source=source, result=checked)

        if core is None or not checked.passed:
            # Core banking is a gate: nothing after it runs.
            with trail.stage("decision", {"core_banking": checked}) as out:
                verdict = stopped_at_core_banking(checked, document_flags)
                response = self._response(application_id, app, rate, verdict, checked)
                out.update(outcome=verdict.outcome, approved_amount=None, reason_codes=response.reason_codes)
            return self._finish(trail, response)

        income = checked.verified_income
        with trail.stage("verification", {"confidence": confidence, "document_flags": document_flags}) as out:
            verification = verify(app, nadra, report, confidence, cfg.settings, today, document_flags)
            out.update(result=verification)

        with trail.stage("feature_build", {"verified_income": income}) as out:
            inst = policy.existing_installments(core, report, reg)
            r8 = policy.compute_r8(core, report, requested, app.customer_segment, reg)
            facts = build_facts(app, core, nadra, report, income, inst.total, r8.existing_clean, today,
                                reg["default_dpd_days"])
            features = {f: facts[f] for f in FEATURE_ORDER}
            out.update(facts=facts)

        with trail.stage("policy_rules", {"rules_version": cfg.version("policy_rules")}) as out:
            policy_result = policy.evaluate_policy(facts, cfg.policy_rules, reg)
            out.update(result=policy_result)

        score, shadows, band = None, [], None
        if not policy_blocks_scoring(policy_result, verification):
            with trail.stage("scoring", {"features": features}) as out:
                score, shadows = self.registry.score(features)
                band = band_for(score.pd, cfg.score_bands) if score else None
                out.update(champion=score, shadows=shadows, band=band)

        cap_pct = reg["dbr"]["max_pct"]
        with trail.stage("limits", {"income": income, "installments": inst.__dict__, "requested": requested}) as out:
            dbr_max = policy.dbr_max_amount(income, inst.total, tenure, rate, cap_pct)
            offer = assemble_offer(requested, dbr_max, r8.headroom, product["max_amount"],
                                   band["multiplier"] if band else 1.0, reg["offer"])
            out.update(offer=offer.__dict__, r8=r8)

        with trail.stage("decision", {"offer": offer.__dict__, "policy": policy_result.outcome,
                                      "band": band}) as out:
            verdict = decide(requested, offer, policy_result, verification, score, band, reg)
            shown = verdict.approved_amount or verdict.indicative_amount
            response = self._response(
                application_id, app, rate, verdict, checked,
                installment=round(policy.emi(shown, rate, tenure), 2) if shown else None,
                binding_constraint=offer.binding_constraint, constraints=offer.constraints,
                dbr=policy.compute_dbr(income, inst, shown or 0, tenure, rate, cap_pct), r8=r8,
                score=score, shadow_scores=shadows, policy_result=policy_result, verification=verification)
            out.update(outcome=verdict.outcome, approved_amount=verdict.approved_amount,
                       reason_codes=response.reason_codes)

        return self._finish(trail, response)

    def _document_flags(self, app: LoanApplication, documents: DocumentSet | None) -> list[str]:
        if documents:
            return review_flags(app, documents)
        return ["DOCUMENTS_NOT_PROVIDED"] if self.cfg.settings["verification"]["require_documents"] else []

    @staticmethod
    def _core_banking_record(app: LoanApplication,
                             documents: DocumentSet | None) -> tuple[CoreBankingProfile | None, str]:
        """Return (record, source). A failing system must not fail the application."""
        if app.core_banking:
            return app.core_banking, "request"
        # The mock invents salary credits near a given income. Use the one on
        # the salary slip, so an edited figure cannot confirm itself.
        slip = documents.application.get("net_monthly_income") if documents else None
        try:
            record = core_banking.fetch(app.cnic, float(slip.value) if slip else app.net_monthly_income)
        except Exception:
            log.exception("core banking lookup failed")
            return None, "unavailable"
        return record, core_banking.source.SOURCE

    def _response(self, application_id: str, app: LoanApplication, rate: float, verdict: Verdict,
                  checked: CoreBankingResult, **details: Any) -> DecisionResponse:
        return DecisionResponse(
            application_id=application_id, decision=verdict.outcome, requested_amount=app.requested_amount,
            approved_amount=verdict.approved_amount, indicative_amount=verdict.indicative_amount,
            tenure=app.requested_tenure_months, rate=rate,
            reason_codes=list(dict.fromkeys(verdict.reason_codes)),
            suggested_products=verdict.suggested_products, core_banking=checked,
            versions=self.versions(), decided_at=datetime.now(timezone.utc), **details)

    def _finish(self, trail: Trail, response: DecisionResponse) -> DecisionResponse:
        with trail.stage("credit_memo", memo_facts(response)) as out:
            response.credit_memo, response.credit_memo_source = write_memo(response, self.llm)
            out.update(memo=response.credit_memo, source=response.credit_memo_source)
        self.audit.save_decision(response.application_id, response, self.hashes)
        return response
