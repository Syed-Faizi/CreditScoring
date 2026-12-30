"""Config-driven policy rules. Evaluates every rule, never short-circuits."""
from __future__ import annotations

import operator as op
from typing import Any, Callable, Mapping

from app.schemas.decision import PolicyResult, RuleResult

OPERATORS: dict[str, Callable[[Any, Any], bool]] = {
    "eq": op.eq, "ne": op.ne, "lte": op.le, "gte": op.ge, "lt": op.lt, "gt": op.gt,
    "in": lambda a, b: a in b, "not_in": lambda a, b: a not in b,
}
SEVERITY = ("DECLINE", "REVIEW", "WARN")


def _resolve(value: Any, facts: Mapping[str, Any], regulatory: Mapping[str, Any]) -> Any:
    if not (isinstance(value, str) and value.startswith("$")):
        return value
    scope, _, path = value[1:].partition(".")
    if scope == "field":
        return facts[path]
    if scope != "regulatory":
        raise ValueError(f"unknown reference: {value}")
    node: Any = regulatory
    for part in path.split("."):
        node = node[part]
    return node


def evaluate_policy(facts: Mapping[str, Any], rules: Mapping[str, Any],
                    regulatory: Mapping[str, Any]) -> PolicyResult:
    results: list[RuleResult] = []
    for rule in rules["rules"]:
        if rule["action"] not in SEVERITY:
            raise ValueError(f"{rule['id']}: unknown action {rule['action']}")
        if rule["field"] not in facts:
            raise ValueError(f"{rule['id']}: unknown field {rule['field']}")
        actual = facts[rule["field"]]
        expected = _resolve(rule["value"], facts, regulatory)
        action, reason = rule["action"], rule["reason_code"]
        if actual is None or expected is None:
            passed, action, reason = False, "REVIEW", f"MISSING_{rule['field'].upper()}"
        else:
            passed = bool(OPERATORS[rule["operator"]](actual, expected))
        results.append(RuleResult(
            id=rule["id"], description=rule["description"], field=rule["field"],
            actual=actual, operator=rule["operator"], expected=expected,
            passed=passed, action=action, reason_code=reason))
    fired = {r.action for r in results if not r.passed}
    return PolicyResult(outcome=next((a for a in SEVERITY if a in fired), "PASS"),
                        results=results)
