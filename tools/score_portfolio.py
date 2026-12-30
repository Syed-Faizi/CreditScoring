"""Score a held-out portfolio once, so the cut-off simulator answers instantly."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.config import get_config, resolve_path  # noqa: E402
from app.scoring.registry import ENGINES  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--applicants", type=Path, default=Path("data/applicants.parquet"))
    p.add_argument("--rows", type=int, default=3000)
    p.add_argument("--seed", type=int, default=42)
    a = p.parse_args()
    cfg = get_config()
    df = pd.read_parquet(a.applicants)
    df = df[(df["split"] == "test") & (df["approved"] == 1)]
    df = df.sample(min(a.rows, len(df)), random_state=a.seed)
    out = df[["applicant_id", "requested_amount", "requested_tenure_months", "default_flag"]].copy()
    for name, cls in ENGINES.items():
        engine = cls(cfg)
        engine.load()
        out[f"pd_{name}"] = engine.predict_pd(df)
        print(f"{name}: mean PD {out[f'pd_{name}'].mean():.4f}, observed {out.default_flag.mean():.4f}", flush=True)
    path = resolve_path(cfg.settings["simulation"]["portfolio_path"])
    out.to_parquet(path, index=False)
    print(f"wrote {len(out)} rows to {path}")


if __name__ == "__main__":
    main()
