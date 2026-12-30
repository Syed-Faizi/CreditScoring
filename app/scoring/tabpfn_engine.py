"""TabPFN engine. `fit()` only stores context in memory: nothing is trained."""
from __future__ import annotations

import hashlib
import logging
import math
import threading
from typing import Any, Mapping

import numpy as np
import pandas as pd

from app.config import resolve_path
from app.engine.decision import band_for
from app.features.builder import (
    BUREAU_FEATURES, CATEGORICAL_INDICES, CATEGORY_CODES, FEATURE_ORDER, to_matrix,
)
from app.schemas.decision import ReasonCode, ScoreResult
from app.scoring.base import ScoringEngine

log = logging.getLogger(__name__)
TARGET = "default_flag"
TOP_REASONS = 6


def stratified_sample(df: pd.DataFrame, n: int, seed: int) -> pd.DataFrame:
    """Sample n rows keeping the default rate, so predicted PDs stay calibrated."""
    if n >= len(df):
        return df
    bad = df[df[TARGET] == 1]
    good = df[df[TARGET] == 0]
    n_bad = max(1, round(n * len(bad) / len(df)))
    return pd.concat([bad.sample(n_bad, random_state=seed),
                      good.sample(n - n_bad, random_state=seed)]
                     ).sample(frac=1, random_state=seed)


class TabPFNEngine(ScoringEngine):
    name = "tabpfn"

    def load(self, cache: bool = True) -> None:
        from tabpfn import TabPFNClassifier
        from tabpfn.constants import ModelVersion

        s = self.cfg.settings["tabpfn"]
        path = resolve_path(s["context_path"])
        pool = pd.read_parquet(path)
        n = min(s["context_rows"], s["max_rows"])
        context = stratified_sample(pool, n, s["seed"])
        if len(context) < len(pool):
            log.info("context subsampled", extra={"extra_fields": {
                "pool_rows": len(pool), "context_rows": len(context),
                "context_defaults": int(context[TARGET].sum())}})
        X = to_matrix(context)
        # cache mode keeps the encoded context, so a request takes well under a
        # second on CPU instead of re-reading the whole context each time.
        # Without it, load is instant but every call pays that cost: fine offline.
        self._clf = TabPFNClassifier.create_default_for_version(
            ModelVersion(s["model_version"]), device=s["device"],
            n_estimators=s["n_estimators"], random_state=s["seed"],
            categorical_features_indices=CATEGORICAL_INDICES,
            fit_mode="fit_with_cache" if cache else "fit_preprocessors", ignore_pretraining_limits=True)
        self._clf.fit(X.to_numpy(), context[TARGET].to_numpy())
        self._min, self._max = X.min(), X.max()
        good = X[context[TARGET].to_numpy() == 0]
        self._reference = good.median()
        for c in CATEGORY_CODES:
            self._reference[c] = good[c].mode().iloc[0]
        self._reference["no_hit"] = 0.0
        self._lock = threading.Lock()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        self.context_version = f"{path.name}+{digest}/rows={len(context)}/seed={s['seed']}"
        self.version = f"tabpfn-{s['model_version']}/ctx={digest}/n={len(context)}"
        self.loaded = True

    def predict_pd(self, frame: pd.DataFrame) -> np.ndarray:
        return self._predict(to_matrix(frame))

    def _predict(self, X: pd.DataFrame) -> np.ndarray:
        with self._lock:
            proba = self._clf.predict_proba(X[FEATURE_ORDER].to_numpy())
        return proba[:, list(self._clf.classes_).index(1)].astype(float)

    def _out_of_range(self, x: pd.Series) -> list[str]:
        return [f for f in FEATURE_ORDER
                if not math.isnan(x[f]) and not self._min[f] <= x[f] <= self._max[f]]

    def score(self, features: Mapping[str, Any]) -> ScoreResult:
        x = to_matrix(features).iloc[0]
        # Occlusion: swap one feature at a time for the typical good customer's
        # value and see how PD moves. One batch, but ignores interactions,
        # hence approximate=True. A no-hit bureau block is swapped as a whole.
        swapped = [f for f in FEATURE_ORDER if not math.isnan(x[f]) and x[f] != self._reference[f]]
        rows = [x]
        for f in swapped:
            row = x.copy()
            row[f] = self._reference[f]
            if f == "no_hit":
                row[BUREAU_FEATURES] = self._reference[BUREAU_FEATURES]
            rows.append(row)
        pds = self._predict(pd.DataFrame(rows))
        pd_ = float(pds[0])
        contrib = {f: 0.0 for f in FEATURE_ORDER}
        contrib.update({f: round(100 * (pd_ - float(p)), 4) for f, p in zip(swapped, pds[1:])})

        top = sorted(contrib, key=lambda f: -abs(contrib[f]))[:TOP_REASONS]
        reasons = [ReasonCode(code=f"{f.upper()}_{'ADVERSE' if contrib[f] > 0 else 'FAVOURABLE'}",
                              feature=f, value=features[f], impact=contrib[f], unit="pd_pct_points")
                   for f in top if contrib[f] != 0]
        reasons.sort(key=lambda r: -r.impact)  # most adverse first
        outside = self._out_of_range(x)
        flags = (["OUT_OF_RANGE"] + [f"OUT_OF_RANGE:{f}" for f in outside]) if outside else []
        return ScoreResult(
            score=self.scaled_score(pd_), pd=pd_,
            band=band_for(pd_, self.cfg.score_bands)["name"], reason_codes=reasons,
            engine_name=self.name, engine_version=self.version,
            feature_contributions=contrib, approximate=True, flags=flags)
