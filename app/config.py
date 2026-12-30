"""Loads YAML configuration, applies env overrides and fingerprints it."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
# Core banking and policy keep their YAML in their own folder, so each can be replaced whole.
FILES = {
    "settings": ROOT / "config" / "settings.yaml",
    "core_banking": ROOT / "app" / "core_banking" / "rules.yaml",
    "policy_rules": ROOT / "app" / "policy" / "policy_rules.yaml",
    "regulatory": ROOT / "app" / "policy" / "regulatory.yaml",
    "score_bands": ROOT / "config" / "score_bands.yaml",
    "scorecard": ROOT / "config" / "scorecard.yaml",
    "documents": ROOT / "config" / "documents.yaml",
}
NAMES = tuple(FILES)


def _load_dotenv() -> None:
    path = ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


@dataclass(frozen=True)
class AppConfig:
    settings: dict[str, Any]
    core_banking: dict[str, Any]
    policy_rules: dict[str, Any]
    regulatory: dict[str, Any]
    score_bands: dict[str, Any]
    scorecard: dict[str, Any]
    documents: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {n: getattr(self, n) for n in NAMES}

    def fingerprint(self, name: str) -> str:
        blob = json.dumps(getattr(self, name), sort_keys=True, default=str)
        return hashlib.sha256(blob.encode()).hexdigest()[:12]

    def version(self, name: str) -> str:
        """Declared version plus content hash, so unbumped edits still show."""
        doc = getattr(self, name)
        return f"{doc.get('version') or doc.get('scorecard_id')}+{self.fingerprint(name)}"


def _validate(cfg: AppConfig) -> None:
    bands = cfg.score_bands["bands"]
    pds = [b["max_pd"] for b in bands]
    if pds != sorted(pds) or pds[-1] < 1.0:
        raise ValueError("score_bands: max_pd must ascend and end at 1.0")
    for b in bands:
        if not 0 <= b["multiplier"] <= 1:
            raise ValueError(f"score_bands: band {b['name']} multiplier outside [0, 1]")
    ids = [r["id"] for r in cfg.policy_rules["rules"]]
    if len(ids) != len(set(ids)):
        raise ValueError("policy_rules: duplicate rule id")


def _active_llm(llm: dict[str, Any]) -> dict[str, Any]:
    """Merge the chosen provider's block into the shared LLM settings."""
    name = os.getenv("LLM_PROVIDER") or llm["provider"]
    if name not in llm["providers"]:
        raise ValueError(f"unknown LLM provider {name!r}, choose from {sorted(llm['providers'])}")
    active = {k: v for k, v in llm.items() if k != "providers"} | llm["providers"][name] | {"provider": name}
    if name == "lmstudio":
        active["base_url"] = os.getenv("LLM_BASE_URL") or active["base_url"]
    active["model"] = os.getenv("LLM_MODEL") or active["model"]
    return active


def load_config() -> AppConfig:
    _load_dotenv()
    docs = {n: yaml.safe_load(path.read_text(encoding="utf-8")) for n, path in FILES.items()}
    s = docs["settings"]
    s["llm"] = _active_llm(s["llm"])
    s["scoring"]["champion"] = os.getenv("SCORING_CHAMPION", s["scoring"]["champion"])
    s["audit"]["db_path"] = os.getenv("AUDIT_DB_PATH", s["audit"]["db_path"])
    champion = s["scoring"]["champion"]
    s["scoring"]["shadows"] = [x for x in s["scoring"]["shadows"] if x != champion]
    cfg = AppConfig(**docs)
    _validate(cfg)
    return cfg


@lru_cache
def get_config() -> AppConfig:
    return load_config()


def resolve_path(path: str) -> Path:
    p = Path(path)
    return p if p.is_absolute() else ROOT / p
