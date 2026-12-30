"""Results of reading an applicant's uploaded documents."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.schemas.ecib import ECIBExtraction


class DocumentResult(BaseModel):
    document: str
    title: str
    files: list[str]
    sha256: list[str]
    ocr_method: str | None = None
    ocr_confidence: float | None = None
    text: str = ""
    fields: dict[str, Any] = Field(default_factory=dict)
    issues: list[str] = Field(default_factory=list)


class MergedField(BaseModel):
    value: Any
    source: str       # title of the document it came from
    evidence: bool    # False: the applicant may change it freely


class DocumentSet(BaseModel):
    document_set_id: str
    documents: list[DocumentResult]
    application: dict[str, MergedField]
    missing_fields: list[str]
    flags: list[str]
    needs_review: bool
    ecib: ECIBExtraction | None = None
    model: str | None = None
    prompt: str = ""
