"""NADRA response schema."""
from __future__ import annotations

from datetime import date

from pydantic import BaseModel


class NadraRecord(BaseModel):
    verified: bool
    name: str | None = None
    date_of_birth: date | None = None
    cnic_expiry: date | None = None
    pep_hit: bool = False
