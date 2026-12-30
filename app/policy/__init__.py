"""Policy step: the bank's rules and SBP limits.

Everything about policy lives in this folder:
  policy_rules.yaml    eligibility rules (PR01, PR02, ...)
  regulatory.yaml      DBR, R-8, product and offer limits
  rules_engine.py      evaluates policy_rules.yaml
  regulatory_caps.py   DBR and R-8 arithmetic
  limit_calc.py        installment and present-value arithmetic

To change a number or a rule, edit the YAML. To connect another policy system,
keep the functions below with the same inputs and outputs. The rest of the
service imports only these names.
"""
from app.policy.limit_calc import emi, floor_to_step
from app.policy.regulatory_caps import compute_dbr, compute_r8, dbr_max_amount, existing_installments
from app.policy.rules_engine import evaluate_policy

__all__ = ["compute_dbr", "compute_r8", "dbr_max_amount", "emi", "evaluate_policy",
           "existing_installments", "floor_to_step"]
