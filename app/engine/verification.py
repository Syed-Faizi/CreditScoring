"""Cross-checks the application against NADRA, the eCIB report and the documents."""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from app.schemas.application import LoanApplication
from app.schemas.decision import VerificationResult
from app.schemas.ecib import ECIBReport
from app.schemas.nadra import NadraRecord


def _digits(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def verify(app: LoanApplication, nadra: NadraRecord,
           report: ECIBReport | None, confidence: float | None,
           settings: dict[str, Any], today: date,
           document_flags: list[str] | None = None) -> VerificationResult:
    flags: list[str] = list(document_flags or [])
    reliable = True

    if nadra.date_of_birth and nadra.date_of_birth != app.date_of_birth:
        flags.append("DOB_MISMATCH")

    if report is None:
        flags.append("ECIB_MISSING")
        reliable = False
    else:
        if confidence is not None and confidence < settings["ecib"]["min_confidence"]:
            flags.append("LOW_EXTRACTION_CONFIDENCE")
            reliable = False
        if report.cnic is not None and _digits(report.cnic) != _digits(app.cnic):
            flags.append("ECIB_CNIC_MISMATCH")  # possibly someone else's report
            reliable = False
        if report.report_date is not None:
            age = (today - report.report_date).days
            if age < 0 or age > settings["verification"]["max_ecib_age_days"]:
                flags.append("ECIB_REPORT_STALE")

    return VerificationResult(
        passed=not flags, data_reliable=reliable, extraction_confidence=confidence, flags=flags)
