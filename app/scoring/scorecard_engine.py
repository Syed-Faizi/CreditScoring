"""Expert scorecard: bin lookup and sum. Every reason code is exact."""
from __future__ import annotations

import math
from typing import Any, Mapping

import numpy as np
import pandas as pd

from app.engine.decision import band_for
from app.features.builder import FEATURE_ORDER, validate_features
from app.schemas.decision import ReasonCode, ScoreResult
from app.scoring.base import ScoringEngine


def is_missing(value: Any) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value))


def find_bin(value: Any, bins: list[dict[str, Any]], variable: str) -> dict[str, Any]:
    if is_missing(value):
        match = next((b for b in bins if b.get("missing")), None)
    elif isinstance(value, str):
        match = next((b for b in bins if value in b.get("in", [])), None)
    else:
        match = next((b for b in bins if "eq" in b and b["eq"] == value), None)
        if match is None:
            ranged = [b for b in bins if "min" in b and value >= b["min"]]
            match = max(ranged, key=lambda b: b["min"], default=None)
    if match is None:
        raise ValueError(f"scorecard: no bin for {variable}={value!r}")
    return match



class ScorecardEngine(ScoringEngine):
    name = "scorecard"

    def load(self) -> None:
        card = self.cfg.scorecard
        if set(card["variables"]) != set(FEATURE_ORDER):
            diff = set(card["variables"]) ^ set(FEATURE_ORDER)
            raise ValueError(f"scorecard variables do not match FEATURE_ORDER: {sorted(diff)}")
        self.version = self.cfg.version("scorecard")
        self.loaded = True

    def _points(self, features: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
        return {v: find_bin(features[v], bins, v)
                for v, bins in self.cfg.scorecard["variables"].items()}

    def _pd(self, score: float) -> float:
        card = self.cfg.scorecard
        return 1 / (1 + math.exp((score - card["offset"]) / card["factor"]))

    def score(self, features: Mapping[str, Any]) -> ScoreResult:
        feats = validate_features(features)
        hits = self._points(feats)
        total = self.cfg.scorecard["base_points"] + sum(b["points"] for b in hits.values())
        pd_ = self._pd(total)
        reasons = [ReasonCode(code=b["reason"], feature=v, value=feats[v],
                              impact=b["points"], unit="points")
                   for v, b in hits.items() if b.get("reason") and b["points"] != 0]
        reasons.sort(key=lambda r: r.impact)  # most adverse first
        return ScoreResult(
            score=total, pd=pd_, band=band_for(pd_, self.cfg.score_bands)["name"],
            reason_codes=reasons, engine_name=self.name, engine_version=self.version,
            feature_contributions={v: float(b["points"]) for v, b in hits.items()},
            approximate=False)

    def predict_pd(self, frame: pd.DataFrame) -> np.ndarray:
        base = self.cfg.scorecard["base_points"]
        return np.array([self._pd(base + sum(b["points"] for b in self._points(r).values()))
                         for r in frame[FEATURE_ORDER].to_dict("records")])
