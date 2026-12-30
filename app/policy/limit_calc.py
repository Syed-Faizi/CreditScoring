"""EMI and present-value arithmetic."""
from __future__ import annotations

import math


def monthly_rate(annual_rate_pct: float) -> float:
    return annual_rate_pct / 1200.0


def emi(principal: float, annual_rate_pct: float, months: int) -> float:
    """Equal monthly installment that amortises `principal` over `months`."""
    if months <= 0:
        raise ValueError("months must be positive")
    if principal <= 0:
        return 0.0
    r = monthly_rate(annual_rate_pct)
    if r == 0:
        return principal / months
    return principal * r / (1 - (1 + r) ** -months)


def present_value(installment: float, annual_rate_pct: float, months: int) -> float:
    """Largest principal that `installment` can amortise over `months`."""
    if months <= 0:
        raise ValueError("months must be positive")
    if installment <= 0:
        return 0.0
    r = monthly_rate(annual_rate_pct)
    if r == 0:
        return installment * months
    return installment * (1 - (1 + r) ** -months) / r


def floor_to_step(amount: float, step: float) -> float:
    """Round down to a multiple of `step`, tolerating float noise."""
    if amount <= 0:
        return 0.0
    return math.floor(amount / step + 1e-9) * float(step)
