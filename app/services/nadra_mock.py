"""Mock NADRA Verisys lookup, deterministic per CNIC."""
from __future__ import annotations

import hashlib
from datetime import date

from app.schemas.nadra import NadraRecord


def cnic_seed(cnic: str) -> int:
    return int(hashlib.sha256(cnic.encode()).hexdigest()[:8], 16)


def lookup(cnic: str) -> NadraRecord:
    years = 5 + cnic_seed(cnic) % 5
    return NadraRecord(verified=True, cnic_expiry=date(date.today().year + years, 6, 30))
