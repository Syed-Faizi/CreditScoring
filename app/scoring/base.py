"""Scoring engine interface."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Mapping

import numpy as np
import pandas as pd

from app.config import AppConfig
from app.schemas.decision import ScoreResult


class ScoringEngine(ABC):
    name: str
    version: str

    def __init__(self, cfg: AppConfig) -> None:
        self.cfg = cfg
        self.loaded = False

    @abstractmethod
    def load(self) -> None:
        """Load whatever the engine needs into memory. No training."""

    @abstractmethod
    def score(self, features: Mapping[str, Any]) -> ScoreResult:
        """Score one applicant."""

    @abstractmethod
    def predict_pd(self, frame: pd.DataFrame) -> np.ndarray:
        """PD for many applicants (offline evaluation and simulation)."""

    def scaled_score(self, pd_: float) -> float:
        """Put any PD on the scorecard's points scale so engines compare."""
        p = min(max(pd_, 1e-6), 1 - 1e-6)
        sc = self.cfg.scorecard
        return round(sc["offset"] + sc["factor"] * float(np.log((1 - p) / p)), 1)
