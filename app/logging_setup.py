"""Structured JSON logs with a per-application correlation id."""
from __future__ import annotations

import json
import logging
import re
from contextvars import ContextVar
from datetime import datetime, timezone

correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)
_CNIC = re.compile(r"\b\d{5}-?\d{7}-?(\d)\b")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {"ts": datetime.now(timezone.utc).isoformat(), "level": record.levelname,
                 "logger": record.name, "correlation_id": correlation_id.get(),
                 "message": record.getMessage(), **getattr(record, "extra_fields", {})}
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return _CNIC.sub(r"*****-*******-\1", json.dumps(entry, default=str))


def setup_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("app")
    logger.handlers, logger.propagate = [handler], False
    logger.setLevel(logging.INFO)
