"""Evaluate both engines on held-out and out-of-time loans. Nothing is trained.

python tools/evaluate.py                  # metrics, calibration, PSI
python tools/evaluate.py --curve          # plus the TabPFN learning curve (slow on CPU)

TabPFN is slow on CPU, so each set keeps every default but only a sample of good
loans. Sample weights restore the true default rate in every metric.
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
import time
import warnings
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.metrics import roc_auc_score, roc_curve  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
warnings.filterwarnings("ignore", message=".*CPU.*")
from app.config import AppConfig, get_config, resolve_path  # noqa: E402
from app.features.builder import FEATURE_ORDER, to_matrix  # noqa: E402
from app.scoring.registry import ENGINES  # noqa: E402

TARGET = "default_flag"
COLOURS = {"tabpfn": "#1f5fa8", "scorecard": "#c2571a"}


def sample_set(df: pd.DataFrame, goods: int, seed: int) -> tuple[pd.DataFrame, np.ndarray]:
    bad, good = df[df[TARGET] == 1], df[df[TARGET] == 0]
    kept = good.sample(min(goods, len(good)), random_state=seed)
    out = pd.concat([bad, kept])
    return out, np.where(out[TARGET] == 1, 1.0, len(good) / len(kept))


def gini(y: np.ndarray, p: np.ndarray) -> float:
    return 2 * roc_auc_score(y, p) - 1  # case-control sampling leaves AUC unbiased


def gini_ci(y: np.ndarray, p: np.ndarray, seed: int, rounds: int = 300) -> list[float]:
    rng = np.random.default_rng(seed)
    bad, good = np.flatnonzero(y == 1), np.flatnonzero(y == 0)
    vals = []
    for _ in range(rounds):
        i = np.r_[rng.choice(bad, len(bad)), rng.choice(good, len(good))]
        vals.append(gini(y[i], p[i]))
    return [round(float(v), 4) for v in np.percentile(vals, [2.5, 97.5])]


def band_table(y: np.ndarray, p: np.ndarray, w: np.ndarray, cfg: AppConfig) -> list[dict[str, Any]]:
    bands = cfg.score_bands["bands"]
    idx = np.searchsorted([b["max_pd"] for b in bands], p, side="left")
    rows = []
    for i, b in enumerate(bands):
        m = idx == i
        if m.any():
            rows.append({"band": b["name"], "share": round(float(w[m].sum() / w.sum()), 4), "defaults": int(y[m].sum()),
                         "bad_rate": round(float(np.average(y[m], weights=w[m])), 4)})
    return rows


def calibration(y: np.ndarray, p: np.ndarray, w: np.ndarray, bins: int = 8) -> list[dict[str, float]]:
    order = np.argsort(p)
    groups = np.minimum((np.cumsum(w[order]) / w.sum() * bins).astype(int), bins - 1)
    return [{"predicted": float(np.average(p[order][groups == g], weights=w[order][groups == g])),
             "observed": float(np.average(y[order][groups == g], weights=w[order][groups == g]))}
            for g in np.unique(groups)]


def psi(expected: np.ndarray, actual: np.ndarray, bins: int = 10) -> float:
    """Population stability index; missing values get their own bin."""
    e, a = expected[~np.isnan(expected)], actual[~np.isnan(actual)]
    edges = np.unique(np.quantile(e, np.linspace(0, 1, bins + 1)))
    inner = edges[1:-1] if len(edges) > 2 else edges[:1]

    def share(x: np.ndarray, total: int) -> np.ndarray:
        counts = np.r_[np.bincount(np.searchsorted(inner, x, side="left"), minlength=len(inner) + 1), total - len(x)]
        return np.maximum(counts / total, 1e-4)
    pe, pa = share(e, len(expected)), share(a, len(actual))
    return float(np.sum((pa - pe) * np.log(pa / pe)))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--applicants", type=Path, default=Path("data/applicants.parquet"))
    ap.add_argument("--out", type=Path, default=Path("data/eval"))
    ap.add_argument("--goods", type=int, default=1500, help="good loans sampled per set")
    ap.add_argument("--curve", action="store_true")
    ap.add_argument("--curve-sizes", type=int, nargs="+", default=[500, 1000, 2000, 5000, 10000])
    ap.add_argument("--curve-repeats", type=int, default=3, help="context samples for sizes up to 2000")
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    cfg = get_config()
    df = pd.read_parquet(a.applicants)
    df = df[df["approved"] == 1]
    context = pd.read_parquet(resolve_path(cfg.settings["tabpfn"]["context_path"]))
    full = {"test": df[df["split"] == "test"], "oot": df[df["split"] == "oot"]}
    assert not set(context["applicant_id"]) & set(pd.concat(full.values())["applicant_id"]), "context leaks into test"
    sets = {k: sample_set(v, a.goods, a.seed) for k, v in full.items()}
    result: dict[str, Any] = {"config": {"tabpfn_context_rows": cfg.settings["tabpfn"]["context_rows"]}, "engines": {}}
    preds: dict[tuple[str, str], np.ndarray] = {}

    for name, cls in ENGINES.items():
        engine = cls(cfg)
        engine.load()
        result["engines"][name] = {"version": engine.version}
        for split, (d, w) in sets.items():
            y, p = d[TARGET].to_numpy(), engine.predict_pd(d)
            preds[name, split] = p
            fpr, tpr, _ = roc_curve(y, p)
            bands = band_table(y, p, w, cfg)
            rates = [b["bad_rate"] for b in bands]
            m = {"rows": len(d), "defaults": int(y.sum()), "auc": round(roc_auc_score(y, p), 4),
                 "gini": round(gini(y, p), 4), "gini_ci95": gini_ci(y, p, a.seed), "ks": round(float((tpr - fpr).max()), 4),
                 "mean_pd": round(float(np.average(p, weights=w)), 4), "observed_rate": round(float(np.average(y, weights=w)), 4),
                 "bands": bands, "bands_monotonic": rates == sorted(rates), "calibration": calibration(y, p, w)}
            result["engines"][name][split] = m
            print(f"{name:9} {split:4} gini={m['gini']:.3f} {m['gini_ci95']} ks={m['ks']:.3f} mean_pd={m['mean_pd']:.4f} "
                  f"observed={m['observed_rate']:.4f} monotonic={m['bands_monotonic']} "
                  + " ".join(f"{b['band']}:{100 * b['bad_rate']:.1f}%({b['share']:.0%})" for b in bands), flush=True)

    Xc = to_matrix(context)
    result["psi"] = {}
    for split, d in full.items():
        X = to_matrix(d)
        per = {f: round(psi(Xc[f].to_numpy(), X[f].to_numpy()), 4) for f in FEATURE_ORDER}
        card = ENGINES["scorecard"](cfg)
        card.load()
        overall = psi(card.predict_pd(context), card.predict_pd(d))
        result["psi"][split] = {"overall_scorecard_pd": round(overall, 4), "features": per}
        print(f"PSI context vs {split}: overall={overall:.4f}, largest feature={max(per.items(), key=lambda t: t[1])}", flush=True)

    def save() -> None:  # also called mid-curve, so an interrupted run keeps its results
        (a.out / "evaluation.json").write_text(json.dumps(result, indent=2), encoding="utf-8")

    save()
    fig, axes = plt.subplots(1, 3 if a.curve else 2, figsize=(16 if a.curve else 11, 4.5))
    for name in ENGINES:
        m = result["engines"][name]
        c = m["test"]["calibration"]
        axes[0].plot([100 * r["predicted"] for r in c], [100 * r["observed"] for r in c], "o-", color=COLOURS[name], label=name)
        axes[1].plot([b["band"] for b in m["test"]["bands"]], [100 * b["bad_rate"] for b in m["test"]["bands"]], "o-",
                     color=COLOURS[name], label=name)
    top = axes[0].get_xlim()[1]
    axes[0].plot([0, top], [0, top], "--", color="grey", label="perfect")
    axes[0].set(title="Calibration, test set", xlabel="predicted PD, %", ylabel="observed default rate, %")
    axes[1].set(title="Bad rate by band, test set", xlabel="band", ylabel="observed default rate, %")

    if a.curve:
        d, _ = sets["test"]
        y, curve = d[TARGET].to_numpy(), []
        for size in a.curve_sizes:
            ginis, started = [], time.time()
            for r in range(a.curve_repeats if size <= 2000 else 1):
                c2 = copy.deepcopy(cfg)
                c2.settings["tabpfn"].update(context_rows=size, max_rows=max(size, 10_000), seed=a.seed + r)
                e = ENGINES["tabpfn"](c2)
                e.load(cache=False)
                ginis.append(gini(y, e.predict_pd(d)))
            row = {"context_rows": size, "gini_mean": round(float(np.mean(ginis)), 4), "ginis": [round(g, 4) for g in ginis],
                   "seconds": round(time.time() - started, 1)}
            curve.append(row)
            result["learning_curve"] = curve
            save()
            print("curve", row, flush=True)
        axes[2].plot([r["context_rows"] for r in curve], [r["gini_mean"] for r in curve], "o-", color=COLOURS["tabpfn"], label="tabpfn")
        axes[2].axhline(result["engines"]["scorecard"]["test"]["gini"], ls="--", color=COLOURS["scorecard"], label="scorecard")
        axes[2].set(title="Gini by context size, test set", xlabel="context rows", ylabel="Gini", xscale="log")
    for ax in axes:
        ax.legend()
        ax.grid(alpha=.3)
    fig.tight_layout()
    fig.savefig(a.out / "evaluation.png", dpi=130)
    print(f"wrote {a.out / 'evaluation.json'} and evaluation.png")


if __name__ == "__main__":
    main()
