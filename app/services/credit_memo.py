"""Advisory credit memo. The LLM only rewords facts; numbers are checked."""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.schemas.decision import DecisionResponse, Outcome
from app.services.llm_client import LLMClient, LLMUnavailable

log = logging.getLogger(__name__)
SYSTEM = """You write one short paragraph for a bank's approving officer, summarising a credit decision
that has already been made. Use only facts in the JSON. Do not add, estimate, round, convert or
calculate any number. Copy every figure exactly as written, with its PKR or % (no
currency symbols, no "million" or "lakh"). Do not recommend a
different decision. Open with the outcome exactly as decision_meaning gives it. Then state the amount, the binding constraint and the debt burden ratio, each only if given,
where the process stopped if given, and the main reasons, in plain words. Plain text, no headings, under 120 words."""
KEYWORD = {Outcome.APPROVED: "approv", Outcome.APPROVED_WITH_MODIFICATION: "approv",
           Outcome.DECLINED: "declin", Outcome.HUMAN_REVIEW: "review"}

CONTRADICTS = {Outcome.APPROVED: r"\b(declined|rejected)\b",
               Outcome.APPROVED_WITH_MODIFICATION: r"\b(declined|rejected)\b",
               Outcome.DECLINED: r"\bapproved\b", Outcome.HUMAN_REVIEW: r"\b(approved|declined|rejected)\b"}
MEANING = {Outcome.APPROVED: "Approved as requested.",
           Outcome.APPROVED_WITH_MODIFICATION: "Approved for less than requested.",
           Outcome.DECLINED: "Declined.",
           Outcome.HUMAN_REVIEW: "Referred for human review. No decision has been made and nothing is granted; "
                                 "indicative_amount is only what the caps would allow."}

STOPPED = "core banking check, so policy rules, risk score and limits were not run"


def _pkr(value: float | None) -> str | None:
    return None if value is None else f"PKR {value:,.0f}"


def _pct(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".") + "%"


def memo_facts(d: DecisionResponse) -> dict[str, Any]:
    """The subset sent to the LLM, preformatted so it only has to copy.

    No name or CNIC. Empty values are left out.
    """
    facts: dict[str, Any] = {
        "decision": d.decision.value, "decision_meaning": MEANING[d.decision],
        "requested_amount": _pkr(d.requested_amount), "approved_amount": _pkr(d.approved_amount),
        "indicative_amount": _pkr(d.indicative_amount), "monthly_installment": _pkr(d.installment),
        "tenure": f"{d.tenure} months", "annual_rate": _pct(d.rate),
        "binding_constraint": "none: the full request fits every cap" if d.binding_constraint == "REQUESTED"
        else d.binding_constraint,
        "reason_codes": d.reason_codes, "suggested_products": d.suggested_products}
    if not d.core_banking.passed:
        facts["process_stopped_at"] = STOPPED
        if d.decision == Outcome.HUMAN_REVIEW:
            facts["decision_meaning"] = "Referred for human review. No decision has been made and nothing is granted."
    if d.dbr and d.r8:
        facts["debt_burden_ratio"] = {"before": _pct(d.dbr.existing_pct), "after": _pct(d.dbr.resulting_pct),
                                      "cap": _pct(d.dbr.cap_pct)}
        facts["r8_clean_lending_limit"] = {"already_used": _pkr(d.r8.existing_clean),
                                           "headroom": _pkr(d.r8.headroom), "cap": _pkr(d.r8.cap)}
    if d.score:
        facts["risk_score"] = {"band": d.score.band, "probability_of_default": _pct(100 * d.score.pd),
                               "score": round(d.score.score)}
    return {k: v for k, v in facts.items() if v not in (None, [])}


def _numbers(text: str) -> set[float]:
    text = re.sub(r"\bR-?8\b", "", text, flags=re.I)  # a rule name, not a figure
    return {float(m.replace(",", "")) for m in re.findall(r"\d[\d,]*(?:\.\d+)?", text)}


def _with_unit(text: str) -> tuple[set[float], set[float]]:
    """Figures written as PKR amounts, and figures written as percentages."""
    number = r"\d[\d,]*(?:\.\d+)?"
    return (_numbers(" ".join(re.findall(rf"PKR\s*({number})", text))),
            _numbers(" ".join(re.findall(rf"({number})\s*%", text))))


def validate_memo(text: str, d: DecisionResponse) -> list[str]:
    """Return the problems found; an empty list means the memo is usable."""
    source = json.dumps(memo_facts(d))
    allowed = _numbers(source)
    problems = [f"number not in decision: {n:g}" for n in sorted(_numbers(text) - allowed)]
    for unit, got, valid in zip(("PKR", "%"), _with_unit(text), _with_unit(source)):
        problems += [f"wrong unit: {n:g} is not a {unit} figure" for n in sorted((got - valid) & allowed)]
    if KEYWORD[d.decision] not in text.lower():
        problems.append("memo does not state the outcome")
    if re.search(CONTRADICTS[d.decision], text, re.I):
        problems.append("memo contradicts the outcome")
    if re.search(r"\b(million|lakh|crore|billion)\b", text, re.I):
        problems.append("memo converts amounts")
    if re.search(r"[\u20b9$\u20ac\u00a3]|\b(INR|USD)\b", text):
        problems.append("memo uses the wrong currency")
    return problems


def template_memo(d: DecisionResponse) -> str:
    amount = f"{d.requested_amount:,.0f}"
    lead = {
        Outcome.APPROVED: f"Approved for PKR {d.approved_amount or 0:,.0f} as requested",
        Outcome.APPROVED_WITH_MODIFICATION:
            f"Approved with modification: PKR {d.approved_amount or 0:,.0f} against PKR {amount} requested",
        Outcome.DECLINED: f"Declined: request for PKR {amount}",
        Outcome.HUMAN_REVIEW: f"Referred for human review: request for PKR {amount}"}[d.decision]
    parts = [f"{lead}, over {d.tenure} months at {_pct(d.rate)}."]
    if not d.core_banking.passed:
        parts.append(f"Stopped at {STOPPED}.")
    if d.installment and d.dbr:
        parts.append(f"Installment PKR {d.installment:,.0f}; DBR moves from {_pct(d.dbr.existing_pct)} to "
                     f"{_pct(d.dbr.resulting_pct)} against a cap of {_pct(d.dbr.cap_pct)}.")
    if d.binding_constraint and d.binding_constraint != "REQUESTED":
        parts.append(f"Binding constraint: {d.binding_constraint}.")
    if d.score:
        parts.append(f"Score band {d.score.band}, PD {_pct(100 * d.score.pd)}.")
    if d.reason_codes:
        parts.append(f"Reasons: {', '.join(d.reason_codes)}.")
    if d.suggested_products:
        parts.append(f"Secured alternatives: {', '.join(d.suggested_products)}.")
    return " ".join(parts)


def write_memo(d: DecisionResponse, llm: LLMClient) -> tuple[str, str]:
    """Return (memo, source) where source is 'llm' or 'template'."""
    try:
        text = llm.chat([{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": json.dumps(memo_facts(d))}])
    except LLMUnavailable as exc:
        log.info("memo fell back to template: %s", exc)
        return template_memo(d), "template"
    problems = validate_memo(text, d)
    if problems:
        log.warning("memo rejected: %s", problems)
        return template_memo(d), "template"
    return " ".join(text.split()), "llm"
