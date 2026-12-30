"""Core banking step: does the bank's own record support this application?

Everything about core banking lives in this folder:
  source.py    where the customer record comes from (a mock today)
  checks.py    pass / review / decline checks on that record
  rules.yaml   the values those checks use
  schemas.py   the data that enters and leaves this step

To connect the real system, rewrite `fetch` in source.py and keep its signature.
The rest of the service imports only the names below.
"""
from app.core_banking.checks import run_checks
from app.core_banking.schemas import CoreBankingProfile, CoreBankingResult, NBPLoan
from app.core_banking.source import fetch

__all__ = ["CoreBankingProfile", "CoreBankingResult", "NBPLoan", "fetch", "run_checks"]
