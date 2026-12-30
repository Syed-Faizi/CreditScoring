"""Append-only audit store on SQLite. Plain SQL, so Postgres needs few changes."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from pydantic import BaseModel

TABLES = ("audit_events", "decisions", "config_snapshots", "ecib_extractions", "document_sets")
SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_events (
  id INTEGER PRIMARY KEY, application_id TEXT NOT NULL, seq INTEGER NOT NULL, stage TEXT NOT NULL,
  input TEXT NOT NULL, output TEXT NOT NULL, duration_ms REAL NOT NULL, created_at TEXT NOT NULL,
  UNIQUE (application_id, seq));
CREATE TABLE IF NOT EXISTS decisions (
  application_id TEXT PRIMARY KEY, response TEXT NOT NULL, config_hashes TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS config_snapshots (
  hash TEXT PRIMARY KEY, name TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ecib_extractions (
  extraction_id TEXT PRIMARY KEY, result TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS document_sets (
  document_set_id TEXT PRIMARY KEY, result TEXT NOT NULL, created_at TEXT NOT NULL);
""" + "".join(
    f"CREATE TRIGGER IF NOT EXISTS {t}_no_{op.lower()} BEFORE {op} ON {t} "
    f"BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;\n"
    for t in TABLES for op in ("UPDATE", "DELETE"))


def _json(value: Any) -> str:
    def default(o: Any) -> Any:
        return o.model_dump(mode="json") if isinstance(o, BaseModel) else str(o)
    return json.dumps(value, default=default)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AuditLog:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(SCHEMA)

    def close(self) -> None:
        self._db.close()

    def _write(self, sql: str, args: tuple[Any, ...]) -> None:
        with self._lock, self._db:
            self._db.execute(sql, args)

    def _rows(self, sql: str, args: tuple[Any, ...]) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def snapshot_config(self, name: str, digest: str, content: dict[str, Any]) -> None:
        self._write("INSERT OR IGNORE INTO config_snapshots VALUES (?,?,?,?)",
                    (digest, name, _json(content), _now()))

    def save_extraction(self, extraction_id: str, result: BaseModel) -> None:
        self._write("INSERT INTO ecib_extractions VALUES (?,?,?)",
                    (extraction_id, result.model_dump_json(), _now()))

    def get_extraction(self, extraction_id: str) -> str | None:
        rows = self._rows("SELECT result FROM ecib_extractions WHERE extraction_id=?", (extraction_id,))
        return rows[0]["result"] if rows else None

    def save_document_set(self, document_set_id: str, result: BaseModel) -> None:
        self._write("INSERT INTO document_sets VALUES (?,?,?)",
                    (document_set_id, result.model_dump_json(), _now()))

    def get_document_set(self, document_set_id: str) -> str | None:
        rows = self._rows("SELECT result FROM document_sets WHERE document_set_id=?", (document_set_id,))
        return rows[0]["result"] if rows else None

    def save_decision(self, application_id: str, response: BaseModel, hashes: dict[str, str]) -> None:
        self._write("INSERT INTO decisions VALUES (?,?,?,?)",
                    (application_id, response.model_dump_json(), _json(hashes), _now()))

    def get_application(self, application_id: str) -> dict[str, Any] | None:
        dec = self._rows("SELECT * FROM decisions WHERE application_id=?", (application_id,))
        events = self._rows("SELECT * FROM audit_events WHERE application_id=? ORDER BY seq", (application_id,))
        if not dec and not events:
            return None
        return {"decision": json.loads(dec[0]["response"]) if dec else None,
                "config_hashes": json.loads(dec[0]["config_hashes"]) if dec else None,
                "audit_trail": [{"seq": e["seq"], "stage": e["stage"], "input": json.loads(e["input"]),
                                 "output": json.loads(e["output"]), "duration_ms": e["duration_ms"],
                                 "created_at": e["created_at"]} for e in events]}

    def get_config(self, digest: str) -> dict[str, Any] | None:
        rows = self._rows("SELECT content FROM config_snapshots WHERE hash=?", (digest,))
        return json.loads(rows[0]["content"]) if rows else None

    def trail(self, application_id: str) -> "Trail":
        return Trail(self, application_id)


class Trail:
    """Records one application's stages in order, including failed ones."""

    def __init__(self, log: AuditLog, application_id: str) -> None:
        self._log, self._id, self._seq = log, application_id, 0

    @contextmanager
    def stage(self, name: str, inputs: Any) -> Iterator[dict[str, Any]]:
        out: dict[str, Any] = {}
        started = time.perf_counter()
        try:
            yield out
        except Exception as exc:
            out["error"] = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            self._seq += 1
            self._log._write(
                "INSERT INTO audit_events (application_id, seq, stage, input, output, duration_ms, created_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (self._id, self._seq, name, _json(inputs), _json(out),
                 round(1000 * (time.perf_counter() - started), 2), _now()))
