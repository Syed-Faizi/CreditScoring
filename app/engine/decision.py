"""Offer assembly and final outcome. Deterministic: no model calls here."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.core_banking import CoreBankingResult
from app.policy import floor_to_step
from app.schemas.decision import Outcome, PolicyResult, ScoreResult, VerificationResult


@dataclass(frozen=True)
class Offer:
    amount: float
    binding_constraint: str
    constraints: dict[str, float]


@dataclass
class Verdict:
    outcome: Outcome
    approved_amount: float | None
    indicative_amount: float | None
    reason_codes: list[str] = field(default_factory=list)
    suggested_products: list[str] = field(default_factory=list)


def assemble_offer(requested: float, dbr_max: float, r8_headroom: float,
                   product_cap: float, multiplier: float,
                   offer_cfg: dict[str, Any]) -> Offer:
    """min(all caps) * band multiplier, floored. Reports what bound the offer."""
    if not 0 <= multiplier <= 1:
        raise ValueError("band multiplier must be within [0, 1]")
    constraints = {"REQUESTED": requested, "DBR_CAP": dbr_max,
                   "R8_HEADROOM": r8_headroom, "PRODUCT_CAP": product_cap}
    binding = min(constraints, key=constraints.__getitem__)  # ties go to REQUESTED
    base = max(0.0, constraints[binding])
    amount = floor_to_step(round(base * multiplier, 2), offer_cfg["rounding_step"])
    if binding == "REQUESTED" and amount < requested:
        binding = "SCORE_BAND" if multiplier < 1 else "ROUNDING"
    return Offer(amount, binding, {k: round(v, 2) for k, v in constraints.items()})


def band_for(pd: float, bands_cfg: dict[str, Any]) -> dict[str, Any]:
    return next(b for b in bands_cfg["bands"] if pd <= b["max_pd"])


def policy_blocks_scoring(policy: PolicyResult, verification: VerificationResult) -> bool:
    return policy.outcome == "DECLINE" or not verification.data_reliable


def stopped_at_core_banking(core: CoreBankingResult, document_flags: list[str]) -> Verdict:
    """Core banking did not pass, so policy and scoring never run."""
    if core.outcome == "DECLINE":
        return Verdict(Outcome.DECLINED, None, None, list(core.reason_codes))
    return Verdict(Outcome.HUMAN_REVIEW, None, None, [*core.reason_codes, *document_flags])


def decide(requested: float, offer: Offer, policy: PolicyResult,
           verification: VerificationResult, score: ScoreResult | None,
           band: dict[str, Any] | None, cfg_reg: dict[str, Any]) -> Verdict:
    declines = policy.failed("DECLINE")
    if not verification.data_reliable:
        # Untrusted bureau data must not decline anyone, only other rules may.
        declines = [r for r in declines if not r.field.startswith("ecib_")]
    warns = [r.reason_code for r in policy.failed("WARN")]
    if declines:
        return Verdict(Outcome.DECLINED, None, None, [r.reason_code for r in declines] + warns)

    review = list(verification.flags) + [r.reason_code for r in policy.failed("REVIEW")]
    if not verification.data_reliable:
        return Verdict(Outcome.HUMAN_REVIEW, None, None, review + warns)
    minimum = cfg_reg["offer"]["min_amount"]
    secured = list(cfg_reg["r8_clean_limits"]["secured_alternatives"])
    exhausted = [c for c in ("R8_HEADROOM", "DBR_CAP") if offer.constraints[c] < minimum]
    if exhausted and verification.passed:
        # No reviewer may lend past a regulatory cap, so do not refer the case.
        return Verdict(Outcome.DECLINED, None, None, exhausted + ["NO_ELIGIBLE_AMOUNT"] + warns,
                       secured if "R8_HEADROOM" in exhausted else [])
    if score is None or band is None:
        return Verdict(Outcome.HUMAN_REVIEW, None, offer.amount or None,
                       review + ["SCORING_UNAVAILABLE"] + warns)

    if band["action"] == "DECLINE" and "OUT_OF_RANGE" not in score.flags:
        return Verdict(Outcome.DECLINED, None, None, ["SCORE_BELOW_CUTOFF"] + warns)
    if band["action"] != "APPROVE":
        review.append(f"SCORE_BAND_{band['name']}_REVIEW")
    review += score.flags

    limits: list[str] = []
    suggested: list[str] = []
    if offer.amount < requested:
        limits.append(offer.binding_constraint)
        if band["multiplier"] < 1 and offer.binding_constraint != "SCORE_BAND":
            limits.append("SCORE_BAND")
    if offer.constraints["R8_HEADROOM"] < requested:
        suggested = secured

    if review:
        return Verdict(Outcome.HUMAN_REVIEW, None, offer.amount or None,
                       review + limits + warns, suggested)
    if offer.amount < minimum:
        return Verdict(Outcome.DECLINED, None, None, limits + ["NO_ELIGIBLE_AMOUNT"] + warns, suggested)
    outcome = Outcome.APPROVED if offer.amount >= requested else Outcome.APPROVED_WITH_MODIFICATION
    return Verdict(outcome, offer.amount, None, limits + warns, suggested)
