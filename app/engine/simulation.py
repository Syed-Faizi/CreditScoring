"""Cut-off simulation over a pre-scored portfolio with known outcomes."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


def simulate_cutoff(df: pd.DataFrame, pd_column: str, cutoff_pd: float, lgd: float,
                    annual_margin_pct: float) -> dict[str, Any]:
    """Approve every loan with PD <= cutoff.

    Loss = amount * LGD * PD. Margin accrues on the average balance of an
    amortising loan, about half the principal, and only on loans that perform.
    """
    ok = df[df[pd_column] <= cutoff_pd]
    amount, p = ok["requested_amount"].to_numpy(float), ok[pd_column].to_numpy(float)
    years = ok["requested_tenure_months"].to_numpy(float) / 12
    margin = float(np.sum(amount / 2 * annual_margin_pct / 100 * years * (1 - p)))
    loss = float(np.sum(amount * lgd * p))
    bad = ok["default_flag"].to_numpy(float)
    return {"cutoff_pd": cutoff_pd, "applications": len(df), "approved": len(ok),
            "approval_rate": len(ok) / len(df) if len(df) else 0.0,
            "bad_rate": float(bad.mean()) if len(ok) else None,
            "predicted_bad_rate": float(p.mean()) if len(ok) else None,
            "approved_volume": float(amount.sum()), "expected_loss": loss,
            "observed_loss": float(np.sum(amount * lgd * bad)),
            "expected_margin": margin, "expected_profit": margin - loss}
