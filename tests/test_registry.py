"""Champion/shadow wiring and TabPFN logic, with the model itself faked."""
import numpy as np
import pandas as pd
import pytest

from app.features.builder import FEATURE_ORDER, to_matrix
from app.scoring.registry import ScoringRegistry
from app.scoring.tabpfn_engine import TabPFNEngine, stratified_sample
from tests.test_scorecard import BASE


class FakeModel:
    """PD rises with days past due only."""
    classes_ = np.array([0, 1])

    def predict_proba(self, X):
        p = 0.01 + X[:, FEATURE_ORDER.index("ecib_max_dpd_12m")] / 1000
        return np.c_[1 - p, p]


@pytest.fixture
def fake_load(monkeypatch):
    import threading

    def load(self, cache=True):
        X = to_matrix(pd.DataFrame([BASE, BASE | {"ecib_max_dpd_12m": 60, "age": 60}]))
        self._clf, self._lock = FakeModel(), threading.Lock()
        self._min, self._max, self._reference = X.min(), X.max(), X.iloc[0]
        self.version = self.context_version = "fake"
        self.loaded = True
    monkeypatch.setattr(TabPFNEngine, "load", load)


def test_swapping_champion_and_shadow(cfg, fake_load):
    for champion, shadow in (("tabpfn", "scorecard"), ("scorecard", "tabpfn")):
        cfg.settings["scoring"].update(champion=champion, shadows=[shadow])
        registry = ScoringRegistry(cfg)
        registry.load()
        score, shadows = registry.score(BASE)
        assert score.engine_name == champion and [s.engine_name for s in shadows] == [shadow]


def test_broken_shadow_does_not_affect_champion(cfg, monkeypatch):
    monkeypatch.setattr(TabPFNEngine, "load", lambda self: (_ for _ in ()).throw(OSError("no weights")))
    cfg.settings["scoring"].update(champion="scorecard", shadows=["tabpfn"])
    registry = ScoringRegistry(cfg)
    registry.load()
    score, shadows = registry.score(BASE)
    assert score is not None and shadows == [] and "no weights" in registry.status()["tabpfn"]["error"]


def test_occlusion_and_out_of_range(cfg, fake_load):
    engine = TabPFNEngine(cfg)
    engine.load()
    r = engine.score(BASE | {"ecib_max_dpd_12m": 50})
    assert r.approximate and r.flags == []
    assert [(c.feature, c.impact) for c in r.reason_codes] == [("ecib_max_dpd_12m", pytest.approx(5.0))]
    assert "OUT_OF_RANGE:ecib_max_dpd_12m" in engine.score(BASE | {"ecib_max_dpd_12m": 90}).flags


def test_stratified_sample_keeps_default_rate():
    df = pd.DataFrame({"default_flag": [1] * 50 + [0] * 1950})
    s = stratified_sample(df, 400, seed=1)
    assert len(s) == 400 and s["default_flag"].sum() == 10
