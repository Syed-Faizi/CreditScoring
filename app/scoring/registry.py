"""Champion / shadow registry. Only the champion feeds the decision."""
from __future__ import annotations

import logging
from typing import Any, Mapping

from app.config import AppConfig
from app.schemas.decision import ScoreResult
from app.scoring.base import ScoringEngine
from app.scoring.scorecard_engine import ScorecardEngine
from app.scoring.tabpfn_engine import TabPFNEngine

log = logging.getLogger(__name__)
ENGINES: dict[str, type[ScoringEngine]] = {
    ScorecardEngine.name: ScorecardEngine, TabPFNEngine.name: TabPFNEngine}


class ScoringRegistry:
    def __init__(self, cfg: AppConfig) -> None:
        s = cfg.settings["scoring"]
        self.champion_name: str = s["champion"]
        self.shadow_names: list[str] = list(s["shadows"])
        unknown = {self.champion_name, *self.shadow_names} - set(ENGINES)
        if unknown:
            raise ValueError(f"unknown scoring engines: {sorted(unknown)}")
        self.engines = {n: ENGINES[n](cfg) for n in [self.champion_name, *self.shadow_names]}
        self.errors: dict[str, str] = {}

    def load(self) -> None:
        for name, engine in self.engines.items():
            try:
                engine.load()
            except Exception as exc:  # the API must start and report it
                log.exception("engine failed to load: %s", name)
                self.errors[name] = f"{type(exc).__name__}: {exc}"

    @property
    def champion(self) -> ScoringEngine:
        return self.engines[self.champion_name]

    def _try(self, name: str, features: Mapping[str, Any]) -> ScoreResult | None:
        engine = self.engines[name]
        if not engine.loaded:
            return None
        try:
            return engine.score(features)
        except Exception:
            log.exception("scoring failed: %s", name)
            return None

    def score(self, features: Mapping[str, Any]) -> tuple[ScoreResult | None, list[ScoreResult]]:
        """Champion result (None if it failed) and shadow results.

        A failed champion is never replaced by a shadow: the case goes to review.
        """
        champion = self._try(self.champion_name, features)
        shadows = [r for n in self.shadow_names if (r := self._try(n, features))]
        return champion, shadows

    def status(self) -> dict[str, Any]:
        return {n: {"role": "champion" if n == self.champion_name else "shadow",
                    "loaded": e.loaded, "version": getattr(e, "version", None),
                    "error": self.errors.get(n)} for n, e in self.engines.items()}
